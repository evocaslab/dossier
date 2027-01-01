//! Run a command the repo declares: argv without a shell, in the repo root, with a timeout.

use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, ExitStatus, Stdio};
use std::sync::mpsc::{self, Receiver, RecvTimeoutError};
use std::thread;
use std::time::{Duration, Instant};

use needs_core::py;

use crate::error::{Failure, Result};

/// What a finished command printed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Output {
    /// The exit code (`-1` when a signal ended it).
    pub code: i32,
    /// Standard output as text.
    pub stdout: String,
    /// Standard error as text.
    pub stderr: String,
}

/// `subprocess`'s `returncode`: the exit code, or minus the signal that ended the command.
fn exit_code(status: ExitStatus) -> i32 {
    #[cfg(unix)]
    if let Some(signal) = std::os::unix::process::ExitStatusExt::signal(&status) {
        return -signal;
    }
    status.code().unwrap_or(-1)
}

/// `shutil.which(name)`: the executable a bare name or a path names.
#[must_use]
pub fn which(name: &str) -> Option<PathBuf> {
    which::which(name).ok()
}

/// `shutil.which` for a command run in `root`: one with a folder in it is looked up there.
#[must_use]
pub fn which_in(root: &Path, command: &str) -> Option<PathBuf> {
    if command.contains('/') {
        let resolved = crate::pyfs::resolve(root).join(command);
        which(&crate::pyfs::show(&resolved))
    } else {
        which(command)
    }
}

fn drain<R: Read + Send + 'static>(mut stream: R) -> Receiver<String> {
    let (tx, rx) = mpsc::sync_channel(1);
    thread::spawn(move || {
        let mut bytes = Vec::new();
        drop(stream.read_to_end(&mut bytes));
        drop(tx.send(py::universal_newlines(&String::from_utf8_lossy(&bytes))));
    });
    rx
}

fn recv_output(rx: Option<Receiver<String>>, deadline: Instant) -> Option<String> {
    let Some(receiver) = rx else {
        return Some(String::new());
    };
    let wait = deadline
        .saturating_duration_since(Instant::now())
        .max(Duration::from_millis(50));
    match receiver.recv_timeout(wait) {
        Ok(text) => Some(text),
        Err(RecvTimeoutError::Disconnected) => Some(String::new()),
        Err(RecvTimeoutError::Timeout) => None,
    }
}

/// Run `exe args` in `cwd`; `None` when it did not finish within `timeout` (it is killed then).
///
/// # Errors
///
/// The command could not start (Python raises `OSError` there).
pub fn run(exe: &Path, args: &[String], cwd: &Path, timeout: Duration) -> Result<Option<Output>> {
    run_with_env(exe, args, cwd, None, &[], timeout)
}

/// Run `exe args` in `cwd` with optional `stdin` text; `None` when it did not finish within `timeout`.
///
/// # Errors
///
/// The command could not start (Python raises `OSError` there).
pub fn run_with_input(
    exe: &Path,
    args: &[String],
    cwd: &Path,
    input: Option<&str>,
    timeout: Duration,
) -> Result<Option<Output>> {
    run_with_env(exe, args, cwd, input, &[], timeout)
}

/// Run `exe args` in `cwd` with `GIT_DIR`/`GIT_WORK_TREE` or other `remove_env` keys cleared.
///
/// # Errors
///
/// The command could not start (Python raises `OSError` there).
pub fn run_with_env(
    exe: &Path,
    args: &[String],
    cwd: &Path,
    input: Option<&str>,
    remove_env: &[&str],
    timeout: Duration,
) -> Result<Option<Output>> {
    let mut cmd = Command::new(exe);
    cmd.args(args)
        .current_dir(cwd)
        .stdin(if input.is_some() {
            Stdio::piped()
        } else {
            Stdio::null()
        })
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    for key in remove_env {
        cmd.env_remove(key);
    }
    let mut child = cmd
        .spawn()
        .map_err(|e| Failure::crash(format!("cannot run {}: {e}", exe.display())))?;
    if let Some(text) = input
        && let Some(mut stdin) = child.stdin.take()
    {
        let bytes = text.as_bytes().to_vec();
        thread::spawn(move || {
            drop(stdin.write_all(&bytes));
        });
    }
    let out = child.stdout.take().map(drain);
    let err = child.stderr.take().map(drain);
    let started = Instant::now();
    let deadline = started + timeout;
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break Some(status),
            Ok(None) if started.elapsed() >= timeout => {
                drop(child.kill());
                drop(child.wait());
                break None;
            }
            Ok(None) => thread::sleep(Duration::from_millis(5)),
            Err(e) => {
                return Err(Failure::crash(format!(
                    "cannot wait for {}: {e}",
                    exe.display()
                )));
            }
        }
    };
    let Some(status) = status else {
        return Ok(None);
    };
    let Some(stdout) = recv_output(out, deadline) else {
        return Ok(None);
    };
    let Some(stderr) = recv_output(err, deadline) else {
        return Ok(None);
    };
    Ok(Some(Output {
        code: exit_code(status),
        stdout,
        stderr,
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn captures_output_and_code() {
        let sh = which("sh").expect("sh must be on PATH");
        let args = ["-c".to_owned(), "echo out; echo err >&2; exit 3".to_owned()];
        let done = run(&sh, &args, Path::new("."), Duration::from_secs(10));
        assert_eq!(
            done.ok().flatten(),
            Some(Output {
                code: 3,
                stdout: "out\n".to_owned(),
                stderr: "err\n".to_owned()
            })
        );
    }

    #[test]
    fn a_slow_command_times_out() {
        let sh = which("sh").expect("sh must be on PATH");
        let args = ["-c".to_owned(), "sleep 5".to_owned()];
        let done = run(&sh, &args, Path::new("."), Duration::from_millis(100));
        assert!(matches!(done, Ok(None)));
    }
}
