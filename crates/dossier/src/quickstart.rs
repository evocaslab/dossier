//! `dossier quickstart`: run the README blocks marked `<!-- dossier:run -->` (CI).

use std::path::Path;
use std::time::Duration;

use needs_core::py;

use crate::model::CheckResult;
use crate::text::{Fence, closes_fence, fence_marker};
use crate::{proc, pyfs};

const NAME: &str = "quickstart";
const MARKER: &str = "<!-- dossier:run -->";
const README: &str = "README.md";
const TIMEOUT_SECS: u64 = 300;
const SHELLS: [&str; 6] = ["", "bash", "sh", "shell", "console", "zsh"];
const TAIL_LINES: usize = 40;

struct Block {
    line: usize,
    commands: Vec<String>,
}

fn collect_commands(body: &[&str]) -> Vec<String> {
    let mut out = Vec::new();
    let mut pending = String::new();
    for raw in body {
        let mut text = py::strip(raw);
        if pending.is_empty() && (text.is_empty() || text.starts_with('#')) {
            continue;
        }
        if pending.is_empty()
            && let Some(rest) = text.strip_prefix("$ ")
        {
            text = py::strip(rest);
        }
        if let Some(before) = text.strip_suffix('\\') {
            pending.push_str(py::strip(before));
            pending.push(' ');
            continue;
        }
        let combined = format!("{pending}{text}");
        out.push(py::strip(&combined).to_owned());
        pending.clear();
    }
    if !py::strip(&pending).is_empty() {
        out.push(py::strip(&pending).to_owned());
    }
    out
}

fn fence_after<'a>(lines: &[&'a str], start: usize) -> Result<(usize, &'a str), String> {
    let mut idx = start + 1;
    while idx < lines.len() && py::strip(lines[idx]).is_empty() {
        idx += 1;
    }
    let Some(mark) = lines.get(idx).copied().and_then(fence_marker) else {
        return Err(format!(
            "line {}: {MARKER} is not followed by a fenced code block",
            start + 1
        ));
    };
    Ok((idx, mark))
}

fn parse(text: &str) -> Result<Vec<Block>, String> {
    let lines = py::splitlines(text);
    let mut blocks = Vec::new();
    let mut fence = Fence::default();
    let mut idx = 0;
    while idx < lines.len() {
        let stripped = py::strip(lines[idx]);
        if !fence.contains(lines[idx]) && stripped == MARKER {
            let marker = idx;
            let (open_at, mark) = fence_after(&lines, marker)?;
            let opener = py::strip(lines[open_at]);
            let after = py::strip(opener.strip_prefix(mark).unwrap_or(opener));
            let lang = after.split_whitespace().next().unwrap_or("");
            if !SHELLS.contains(&lang) {
                return Err(format!(
                    "line {}: the marked block is `{lang}`, not a shell block",
                    marker + 1
                ));
            }
            let close = (open_at + 1..lines.len()).find(|&j| closes_fence(lines[j], mark));
            let Some(close) = close else {
                return Err(format!(
                    "line {}: the marked block is never closed",
                    marker + 1
                ));
            };
            blocks.push(Block {
                line: marker + 1,
                commands: collect_commands(&lines[open_at + 1..close]),
            });
            idx = close;
        }
        idx += 1;
    }
    Ok(blocks)
}

fn tail(text: &str) -> String {
    let trimmed = text.trim_end_matches(|c: char| c.is_whitespace());
    let lines = py::splitlines(trimmed);
    let start = lines.len().saturating_sub(TAIL_LINES);
    lines[start..].join("\n")
}

fn fail_block(block: &Block, command: &str, why: &str, output: &str) -> CheckResult {
    let mut message = format!("README line {}: `{command}` {why}", block.line);
    if !py::strip(output).is_empty() {
        message.push('\n');
        message.push_str(&tail(output));
    }
    CheckResult::fail(NAME, message)
}

/// Run every marked block of `root/README.md`; stop at the first failing line and print it.
#[must_use]
pub fn run(root: &Path) -> CheckResult {
    run_with_timeout(root, Duration::from_secs(TIMEOUT_SECS))
}

pub(crate) fn run_with_timeout(root: &Path, timeout: Duration) -> CheckResult {
    let readme = root.join(README);
    if !readme.is_file() {
        return CheckResult::unknown(NAME, format!("no {README}"));
    }
    let text = match pyfs::read_text(&readme) {
        Ok(text) => text,
        Err(error) => return CheckResult::unknown(NAME, format!("cannot read {README}: {error}")),
    };
    let blocks = match parse(&text) {
        Ok(blocks) => blocks,
        Err(message) => return CheckResult::unknown(NAME, message),
    };
    let bash = proc::which("bash").unwrap_or_else(|| Path::new("bash").to_path_buf());
    let mut count = 0_usize;
    for block in &blocks {
        for command in &block.commands {
            count += 1;
            let args = vec!["-c".to_owned(), command.clone()];
            let done = match proc::run(&bash, &args, root, timeout) {
                Ok(Some(output)) => output,
                Ok(None) => {
                    let secs = timeout.as_secs_f64();
                    let label = if timeout.subsec_nanos() == 0 {
                        format!("{}s", timeout.as_secs())
                    } else {
                        format!("{secs}s")
                    };
                    return fail_block(block, command, &format!("timed out after {label}"), "");
                }
                Err(error) => {
                    return CheckResult::unknown(NAME, error.to_string());
                }
            };
            if done.code != 0 {
                let combined = format!("{}{}", done.stdout, done.stderr);
                return fail_block(
                    block,
                    command,
                    &format!("failed with exit {}", done.code),
                    &combined,
                );
            }
        }
    }
    if count == 0 {
        return CheckResult::unknown(
            NAME,
            format!("no {MARKER} block with a command in {README}"),
        );
    }
    CheckResult::ok(
        NAME,
        format!("{count} command(s) in {} marked block(s) ran", blocks.len()),
    )
}

#[cfg(test)]
mod tests {
    use std::fs;

    use super::*;
    use crate::model::Status;

    #[test]
    fn inline_backticks_do_not_hide_a_marked_block() {
        let md = "```inline```\n<!-- dossier:run -->\n```sh\necho hi\n```";
        assert_eq!(parse(md).unwrap()[0].commands, ["echo hi"]);
    }

    #[test]
    fn skips_marker_inside_fence() {
        let md = "```markdown\n<!-- dossier:run -->\n```\n\n<!-- dossier:run -->\n```bash\n$ echo hi \\\n  there\n```\n";
        let blocks = parse(md).unwrap();
        assert_eq!(blocks.len(), 1);
        assert_eq!(blocks[0].line, 5);
        assert_eq!(blocks[0].commands, vec!["echo hi there"]);
    }

    #[test]
    fn skips_marker_inside_four_backtick_fence() {
        let md = concat!(
            "````markdown\n",
            "<!-- dossier:run -->\n",
            "```bash\n",
            "echo inner\n",
            "```\n",
            "<!-- dossier:run -->\n",
            "```bash\n",
            "echo still-inner\n",
            "```\n",
            "````\n",
            "\n",
            "<!-- dossier:run -->\n",
            "```bash\n",
            "echo outer\n",
            "```\n",
        );
        let blocks = parse(md).unwrap();
        assert_eq!(blocks.len(), 1);
        assert_eq!(blocks[0].line, 12);
        assert_eq!(blocks[0].commands, vec!["echo outer"]);
    }

    #[test]
    fn rejects_non_shell_language() {
        let md = "<!-- dossier:run -->\n```python\nprint(1)\n```\n";
        let err = parse(md).err().unwrap();
        assert!(err.contains("not a shell block"));
    }

    #[test]
    fn marked_and_unmarked_blocks() {
        let text = format!("# T\n\n{MARKER}\n```bash\necho one\necho two\n```\n");
        let blocks = parse(&text).unwrap();
        assert_eq!(blocks.len(), 1);
        assert_eq!(blocks[0].line, 3);
        assert_eq!(blocks[0].commands, vec!["echo one", "echo two"]);
        assert!(parse("```bash\nrm -rf /\n```\n").unwrap().is_empty());
    }

    #[test]
    fn comments_blanks_prompts_and_continuations() {
        let text = format!("{MARKER}\n```sh\n# a comment\n\n$ echo a\necho b \\\n  c\n```\n");
        assert_eq!(
            parse(&text).unwrap()[0].commands,
            vec!["echo a", "echo b c"]
        );
        let spaced = format!("{MARKER}\n\n```bash\ntrue\n```\n");
        assert_eq!(parse(&spaced).unwrap()[0].commands, vec!["true"]);
    }

    #[test]
    fn parse_errors_name_line_or_unclosed() {
        let no_block = parse(&format!("{MARKER}\nplain text\n")).err().unwrap();
        assert!(no_block.contains("line 1"));
        let unclosed = parse(&format!("{MARKER}\n```bash\ntrue\n")).err().unwrap();
        assert!(unclosed.contains("never closed"));
    }

    #[test]
    fn timeout_fails() {
        let tmp = tempfile::tempdir().unwrap();
        fs::write(
            tmp.path().join(README),
            format!("{MARKER}\n```bash\nsleep 5\n```\n"),
        )
        .unwrap();
        let result = run_with_timeout(tmp.path(), Duration::from_millis(200));
        assert_eq!(result.status, Status::Fail);
        assert!(result.message.contains("timed out"));
    }
}
