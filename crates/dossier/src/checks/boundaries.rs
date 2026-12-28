//! `boundaries`: the layering rules the repo declares hold.
//!
//! Runs `boundaries: {cmd: [...]}` of `dossier.yaml`, else `lint-imports` when import-linter is configured.

use std::path::Path;
use std::time::Duration;

use needs_core::py;

use crate::error::Result;
use crate::model::CheckResult;
use crate::{config, proc, pyfs};

const NAME: &str = "boundaries";
const TIMEOUT_S: u64 = 300;
const TAIL_LINES: usize = 3;

/// Whether import-linter is configured; the reason when `pyproject.toml` cannot be read.
fn import_linter(root: &Path) -> Result<bool, String> {
    if root.join(".importlinter").is_file() {
        return Ok(true);
    }
    let pyproject = root.join("pyproject.toml");
    if !pyproject.is_file() {
        return Ok(false);
    }
    let content = pyfs::read_text(&pyproject).map_err(|e| e.to_string())?;
    let table: toml::Table = toml::from_str(&content).map_err(|e| e.to_string())?;
    Ok(table
        .get("tool")
        .and_then(|tool| tool.get("importlinter"))
        .is_some())
}

/// The boundary command of this repo, `None` when none is declared.
fn command(root: &Path) -> Result<Option<Vec<String>>, String> {
    let declared = config::load(root).map_or_else(|_| Vec::new(), |doc| doc.boundaries);
    if !declared.is_empty() {
        return Ok(Some(declared));
    }
    Ok(import_linter(root)?.then(|| vec!["lint-imports".to_owned()]))
}

pub(super) fn check(root: &Path) -> Result<CheckResult> {
    let cmd = match command(root) {
        Ok(cmd) => cmd,
        Err(error) => {
            return Ok(CheckResult::unknown(
                NAME,
                format!("pyproject.toml cannot be read: {error}"),
            ));
        }
    };
    let Some((program, args, cmd)) = cmd.as_deref().and_then(|cmd| {
        let (program, args) = cmd.split_first()?;
        Some((program, args, cmd.join(" ")))
    }) else {
        return Ok(CheckResult::unknown(
            NAME,
            "no boundary rules: add `boundaries: {cmd: [...]}` to dossier.yaml or import-linter",
        ));
    };
    // a command with a folder in it is looked up in the repo root
    let wanted = if program.contains('/') {
        pyfs::show(&pyfs::resolve(root).join(program))
    } else {
        program.clone()
    };
    let Some(exe) = proc::which(&wanted) else {
        return Ok(CheckResult::unknown(
            NAME,
            format!("{program} not installed"),
        ));
    };
    let Some(done) = proc::run(&exe, args, root, Duration::from_secs(TIMEOUT_S))? else {
        return Ok(CheckResult::unknown(
            NAME,
            format!("{cmd} timed out after {TIMEOUT_S} s"),
        ));
    };
    if done.code == 0 {
        return Ok(CheckResult::ok(NAME, format!("{cmd} passed")));
    }
    let output = format!("{}{}", done.stdout, done.stderr);
    let lines = py::splitlines(py::strip(&output));
    let tail = lines
        .get(lines.len().saturating_sub(TAIL_LINES)..)
        .unwrap_or_default()
        .join(" | ");
    Ok(CheckResult::fail(
        NAME,
        format!("{cmd} exited {}: {tail}", done.code),
    ))
}
