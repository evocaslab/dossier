//! `contracts`: what a user relies on matches the code.

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;
use std::time::Duration;

use needs_core::py;
use regex::Regex;

use crate::config::{self, Generated};
use crate::error::Result;
use crate::model::CheckResult;
use crate::pat::full;
use crate::{proc, pyfs, text};

pub(crate) const NAME: &str = "contracts";
const TIMEOUT_S: u64 = 60;
const MAX_DEPTH: usize = 2;
const SKIP_DIRS: [&str; 7] = [
    "node_modules",
    "target",
    "venv",
    "vendor",
    "dist",
    "build",
    "site-packages",
];

static SEMVER_TAG: LazyLock<Regex> =
    LazyLock::new(|| full(r"v?((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))"));

pub(crate) enum Render {
    Output(String),
    Problem(String),
    Unknown(String),
}

fn folder_version(folder: &Path) -> std::result::Result<Option<(String, &'static str)>, String> {
    let py = folder.join("pyproject.toml");
    if py.is_file() {
        let content = pyfs::read_text(&py).map_err(|e| e.to_string())?;
        let table: toml::Table = toml::from_str(&content).map_err(|e| e.to_string())?;
        if let Some(version) = table
            .get("project")
            .and_then(|p| p.get("version"))
            .and_then(toml::Value::as_str)
        {
            return Ok(Some((version.to_owned(), "pyproject.toml")));
        }
    }
    let cargo = folder.join("Cargo.toml");
    if cargo.is_file() {
        let content = pyfs::read_text(&cargo).map_err(|e| e.to_string())?;
        let table: toml::Table = toml::from_str(&content).map_err(|e| e.to_string())?;
        let version = table
            .get("package")
            .and_then(|p| p.get("version"))
            .and_then(toml::Value::as_str)
            .filter(|s| !s.is_empty())
            .or_else(|| {
                table
                    .get("workspace")
                    .and_then(|w| w.get("package"))
                    .and_then(|p| p.get("version"))
                    .and_then(toml::Value::as_str)
            });
        if let Some(version) = version {
            return Ok(Some((version.to_owned(), "Cargo.toml")));
        }
    }
    let pkg = folder.join("package.json");
    if pkg.is_file() {
        let content = pyfs::read_text(&pkg).map_err(|e| e.to_string())?;
        let data: serde_json::Value = serde_json::from_str(&content).map_err(|e| e.to_string())?;
        if let Some(version) = data.get("version").and_then(serde_json::Value::as_str) {
            return Ok(Some((version.to_owned(), "package.json")));
        }
    }
    Ok(None)
}

fn subfolders(folder: &Path) -> std::result::Result<Vec<PathBuf>, String> {
    let entries = fs::read_dir(folder).map_err(|e| e.to_string())?;
    let mut dirs = Vec::new();
    for entry in entries {
        let entry = entry.map_err(|e| e.to_string())?;
        let path = entry.path();
        let name = entry.file_name().to_string_lossy().into_owned();
        if path.is_dir() && !name.starts_with('.') && !SKIP_DIRS.contains(&name.as_str()) {
            dirs.push(path);
        }
    }
    dirs.sort();
    Ok(dirs)
}

fn semver_key(version: &str) -> (u64, u64, u64) {
    let mut parts = version.split('.').filter_map(|p| p.parse::<u64>().ok());
    (
        parts.next().unwrap_or(0),
        parts.next().unwrap_or(0),
        parts.next().unwrap_or(0),
    )
}

fn tag_version(root: &Path) -> Option<(String, String)> {
    let git = proc::which("git")?;
    let args = ["tag", "--list", "--merged", "HEAD"].map(str::to_owned);
    let done = proc::run_with_env(
        &git,
        &args,
        root,
        None,
        &["GIT_DIR", "GIT_WORK_TREE"],
        Duration::from_secs(TIMEOUT_S),
    )
    .ok()
    .flatten()?;
    if done.code != 0 {
        return None;
    }
    let best = py::split_words(&done.stdout)
        .filter_map(|tag| {
            let ver = SEMVER_TAG.captures(tag)?.get(1)?.as_str();
            Some((semver_key(ver), ver.to_owned(), tag.to_owned()))
        })
        .max_by_key(|(key, _, _)| *key);
    best.map(|(_, ver, tag)| (ver, format!("git tag {tag}")))
}

fn takes_tag(root: &Path) -> bool {
    config::load(root).is_ok_and(|doc| doc.version == config::TAG_VERSION)
}

pub(crate) fn declared_version(
    root: &Path,
) -> std::result::Result<Option<(String, String)>, String> {
    if takes_tag(root) {
        return Ok(tag_version(root));
    }
    let mut level = vec![root.to_path_buf()];
    for depth in 0..=MAX_DEPTH {
        for folder in &level {
            if let Some((version, name)) = folder_version(folder)? {
                let source = if folder == root {
                    name.to_owned()
                } else {
                    text::rel(root, &folder.join(name))
                };
                return Ok(Some((version, source)));
            }
        }
        if depth < MAX_DEPTH {
            let mut next = Vec::new();
            for folder in &level {
                next.extend(subfolders(folder)?);
            }
            level = next;
        }
    }
    Ok(None)
}

fn version_or_reason(root: &Path) -> std::result::Result<(String, String), String> {
    let found =
        declared_version(root).map_err(|e| format!("cannot read a version manifest: {e}"))?;
    if let Some(pair) = found {
        return Ok(pair);
    }
    if takes_tag(root) {
        return Err(
            "version: tag, but no vX.Y.Z tag is merged into HEAD (fetch the tags)".to_owned(),
        );
    }
    let manifests =
        "no version in pyproject.toml, Cargo.toml or package.json (root or two levels down)";
    Err(format!(
        "{manifests}; set `version: tag` in dossier.yaml when the tag is the only source"
    ))
}

/// Whether `line` holds `version` as a whole: `1.0.0` is neither `11.0.0` nor `1.0.0-rc.1`.
fn names_version(line: &str, version: &str) -> bool {
    line.match_indices(version).any(|(at, _)| {
        let mut before = line.get(..at).unwrap_or_default().chars().rev();
        let starts = match before.next() {
            Some('v') => !before.next().is_some_and(char::is_alphanumeric),
            Some(c) => !(c.is_alphanumeric() || c == '.'),
            None => true,
        };
        let mut after = line.get(at + version.len()..).unwrap_or_default().chars();
        let ends = match after.next() {
            Some('.') => !after.next().is_some_and(char::is_alphanumeric),
            Some(c) => !(c.is_alphanumeric() || c == '-' || c == '+'),
            None => true,
        };
        starts && ends
    })
}

fn changelog(root: &Path) -> Result<(Vec<String>, Vec<String>)> {
    let log = root.join("CHANGELOG.md");
    if !log.is_file() && config::is_internal(root) {
        return Ok((Vec::new(), Vec::new()));
    }
    let (version, source) = match version_or_reason(root) {
        Ok(pair) => pair,
        Err(why) => return Ok((Vec::new(), vec![why])),
    };
    if !log.is_file() {
        return Ok((
            vec![format!(
                "CHANGELOG.md not found (version {version} in {source})"
            )],
            Vec::new(),
        ));
    }
    let text = pyfs::read_text(&log)?;
    let has_heading = text::strip_fences(&text)
        .iter()
        .any(|ln| ln.starts_with("## ") && names_version(ln, &version));
    if !has_heading {
        return Ok((
            vec![format!(
                "CHANGELOG.md has no '## ' heading for {version} ({source})"
            )],
            Vec::new(),
        ));
    }
    Ok((Vec::new(), Vec::new()))
}

pub(crate) fn render(root: &Path, entry: &Generated) -> Result<Render> {
    let Some(program) = entry.cmd.first() else {
        return Ok(Render::Unknown(format!(
            "{}: command  not installed",
            entry.path
        )));
    };
    let Some(exe) = proc::which_in(root, program) else {
        return Ok(Render::Unknown(format!(
            "{}: command {program} not installed",
            entry.path
        )));
    };
    let args = entry.cmd.get(1..).unwrap_or_default();
    let Some(done) = proc::run(&exe, args, root, Duration::from_secs(TIMEOUT_S))? else {
        return Ok(Render::Unknown(format!(
            "{}: {} timed out",
            entry.path,
            entry.cmd.join(" ")
        )));
    };
    if done.code != 0 {
        return Ok(Render::Problem(format!(
            "{}: {} exited {}",
            entry.path,
            entry.cmd.join(" "),
            done.code
        )));
    }
    Ok(Render::Output(done.stdout))
}

fn span(lines: &[&str], name: &str) -> Option<(usize, usize)> {
    let pattern = format!(
        r"\A<!-- dossier:{}:(start|end)\b.*-->\z",
        regex::escape(name)
    );
    let marker = Regex::new(&pattern).ok()?;
    let mut found = Vec::new();
    for (idx, &ln) in lines.iter().enumerate() {
        if let Some(caps) = marker.captures(py::strip(ln))
            && let Some(kind) = caps.get(1).map(|m| m.as_str())
        {
            found.push((kind, idx));
        }
    }
    match found.as_slice() {
        [("start", start), ("end", end)] => Some((*start, *end)),
        _ => None,
    }
}

fn block(text: &str, name: &str) -> Option<String> {
    let lines = py::splitlines(text);
    let (start, end) = span(&lines, name)?;
    Some(lines.get(start + 1..end)?.join("\n"))
}

pub(crate) fn with_block(text: &str, name: &str, rendered: &str) -> String {
    let lines: Vec<&str> = text.split_inclusive('\n').collect();
    let Some((start, end)) = span(&lines, name) else {
        return text.to_owned();
    };
    let body = rendered.trim_matches('\n');
    let Some(old) = block(text, name) else {
        return text.to_owned();
    };
    if py::strip(body).is_empty() || old.trim_matches('\n') == body {
        return text.to_owned();
    }
    let inner = lines.get(start + 1..end).unwrap_or_default();
    let filled: Vec<usize> = inner
        .iter()
        .enumerate()
        .filter(|(_, ln)| !py::strip(ln).is_empty())
        .map(|(i, _)| i)
        .collect();
    let before = filled.first().copied().unwrap_or(1);
    let after = filled.last().map_or(1, |last| inner.len() - last - 1);
    let prefix = lines.get(..=start).unwrap_or_default().concat();
    let suffix = lines.get(end..).unwrap_or_default().concat();
    let new = format!(
        "{prefix}{}{body}\n{}{suffix}",
        "\n".repeat(before),
        "\n".repeat(after)
    );
    let written = block(&new, name);
    if written.as_deref().map(|w| w.trim_matches('\n')) == Some(body) {
        new
    } else {
        text.to_owned()
    }
}

fn compare(root: &Path, entry: &Generated, rendered: &str) -> Result<String> {
    let where_str = if entry.block.is_empty() {
        entry.path.clone()
    } else {
        format!("{} block {}", entry.path, entry.block)
    };
    let command = entry.cmd.join(" ");
    let target = root.join(&entry.path);
    if !target.is_file() {
        return Ok(format!(
            "{where_str}: not found (regenerate with {command})"
        ));
    }
    let current = pyfs::read_text(&target)?;
    if entry.block.is_empty() {
        return Ok(
            if current.trim_end_matches(py::is_space) == rendered.trim_end_matches(py::is_space) {
                String::new()
            } else {
                format!("{where_str}: differs from {command}")
            },
        );
    }
    let Some(committed) = block(&current, &entry.block) else {
        return Ok(format!(
            "{where_str}: needs one `<!-- dossier:{}:start -->` line followed by one `<!-- dossier:{}:end -->` line",
            entry.block, entry.block
        ));
    };
    // blank lines around the content are Markdown spacing, not a difference
    Ok(
        if committed.trim_matches('\n') == rendered.trim_matches('\n') {
            String::new()
        } else {
            format!("{where_str}: differs from {command}")
        },
    )
}

fn generated(root: &Path, entries: &[Generated]) -> Result<(Vec<String>, Vec<String>)> {
    let mut problems = Vec::new();
    let mut unknowns = Vec::new();
    for entry in entries {
        let problem = match render(root, entry)? {
            Render::Output(output) => compare(root, entry, &output)?,
            Render::Problem(problem) => problem,
            Render::Unknown(reason) => {
                unknowns.push(reason);
                String::new()
            }
        };
        if !problem.is_empty() {
            problems.push(problem);
        }
    }
    Ok((problems, unknowns))
}

pub(super) fn check(root: &Path) -> Result<CheckResult> {
    let entries = match config::load(root) {
        Ok(doc) => doc.generated,
        Err(exc) => {
            if root.join(config::FILE_NAME).is_file() {
                return Ok(CheckResult::fail(
                    NAME,
                    format!("{}: {exc}", config::FILE_NAME),
                ));
            }
            Vec::new()
        }
    };
    let (mut problems, log_unknowns) = changelog(root)?;
    let (gen_problems, gen_unknowns) = generated(root, &entries)?;
    problems.extend(gen_problems);
    let mut unknowns = log_unknowns;
    unknowns.extend(gen_unknowns);
    if !problems.is_empty() {
        problems.extend(unknowns);
        return Ok(CheckResult::fail(NAME, problems.join("; ")));
    }
    if !unknowns.is_empty() {
        return Ok(CheckResult::unknown(NAME, unknowns.join("; ")));
    }
    let has_changelog = root.join("CHANGELOG.md").is_file();
    if entries.is_empty() && !has_changelog {
        return Ok(CheckResult::not_applicable(
            NAME,
            "no CHANGELOG.md or generated files: optional in the internal profile",
        ));
    }
    let log_note = if has_changelog {
        "changelog names the version"
    } else {
        "no CHANGELOG.md (optional in the internal profile)"
    };
    Ok(CheckResult::ok(
        NAME,
        format!("{log_note}; {} generated file(s) current", entries.len()),
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn with_block_refuses_blank_or_breaking_output() {
        let readme =
            "# demo\n\n<!-- dossier:cmds:start -->\n\nold commands\n\n<!-- dossier:cmds:end -->\n";
        for output in ["", "\n\n", "<!-- dossier:cmds:end -->\n"] {
            assert_eq!(with_block(readme, "cmds", output), readme);
        }
    }
}
