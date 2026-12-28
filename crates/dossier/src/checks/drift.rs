//! `drift`: hand-written pages whose `rests_on:` globs saw later git commits.

use std::collections::{BTreeSet, HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::LazyLock;
use std::time::Duration;

use needs_core::py;
use needs_core::yaml::Value;
use regex::Regex;

use crate::error::Result;
use crate::model::{CheckResult, Finding, Status};
use crate::pat::re;
use crate::{config, proc, pyfs, text, yv};

const NAME: &str = "drift";
const TIMEOUT_S: u64 = 30;

static COMMENT_RESTS_ON: LazyLock<Regex> =
    LazyLock::new(|| re(r"(?i)<!--\s*rests_on\s*:\s*(.*?)\s*-->"));
static WILDCARD: LazyLock<Regex> = LazyLock::new(|| re(r"[*?]"));

struct GitError(String);

struct PageDrift {
    path: String,
    count: usize,
    newest_sha: String,
    newest_subject: String,
}

struct Commit {
    full: String,
    sha: String,
    subject: String,
    paths: Vec<String>,
}

fn normalize_path(value: &str) -> String {
    let mut text = py::strip(value).replace('\\', "/");
    while let Some(rest) = text.strip_prefix("./") {
        text = rest.to_owned();
    }
    text.trim_start_matches('/').to_owned()
}

fn glob_to_regex(pattern: &str) -> Option<Regex> {
    let mut norm = normalize_path(pattern);
    if norm.ends_with('/') {
        norm.push_str("**");
    }
    let mut out = String::from(r"\A(?s:");
    let mut rest = norm.as_str();
    while !rest.is_empty() {
        if let Some(tail) = rest.strip_prefix("**/") {
            out.push_str("(?:.*/)?");
            rest = tail;
        } else if let Some(tail) = rest.strip_prefix("**") {
            out.push_str(".*");
            rest = tail;
        } else if let Some(tail) = rest.strip_prefix('*') {
            out.push_str("[^/]*");
            rest = tail;
        } else if let Some(tail) = rest.strip_prefix('?') {
            out.push_str("[^/]");
            rest = tail;
        } else if let Some(ch) = rest.chars().next() {
            let mut buf = [0_u8; 4];
            out.push_str(&regex::escape(ch.encode_utf8(&mut buf)));
            rest = rest.get(ch.len_utf8()..).unwrap_or_default();
        }
    }
    out.push_str(r")\z");
    Regex::new(&out).ok()
}

fn parse_rests_on(content: &str) -> Vec<String> {
    let mut found: Vec<String> = Vec::new();
    let (meta, _) = text::front_matter(content);
    if let Some(map) = meta
        && let Some(value) = map.get("rests_on")
    {
        match value {
            Value::Str(s) => found.push(s.clone()),
            Value::Seq(items) => {
                for item in items {
                    if let Some(s) = yv::text(Some(item)) {
                        found.push(s.to_owned());
                    }
                }
            }
            _ => {}
        }
    }
    for line in text::strip_fences(content) {
        for caps in COMMENT_RESTS_ON.captures_iter(&line) {
            if let Some(m) = caps.get(1) {
                for item in m.as_str().split(',') {
                    found.push(item.to_owned());
                }
            }
        }
    }
    let mut seen = HashSet::new();
    let mut out = Vec::new();
    for raw in found {
        let item = py::strip(&raw).to_owned();
        if !item.is_empty() && seen.insert(item.clone()) {
            out.push(item);
        }
    }
    out
}

fn pages(root: &Path) -> Vec<PathBuf> {
    let mut files: Vec<PathBuf> = ["README.md", "WHY.md", "ARCHITECTURE.md"]
        .into_iter()
        .map(|name| root.join(name))
        .filter(|path| path.is_file())
        .collect();
    let docs = root.join("docs");
    if docs.is_dir() {
        files.extend(pyfs::rglob_md(&docs));
    }
    files
}

fn git_bin() -> std::result::Result<PathBuf, GitError> {
    proc::which("git").ok_or_else(|| GitError("git not installed".to_owned()))
}

fn git(
    root: &Path,
    git_exe: &Path,
    args: &[&str],
    no_match: bool,
) -> Result<std::result::Result<String, GitError>> {
    let owned: Vec<String> = args.iter().map(|s| (*s).to_owned()).collect();
    let Some(done) = proc::run(git_exe, &owned, root, Duration::from_secs(TIMEOUT_S))? else {
        let sub = args.first().copied().unwrap_or_default();
        return Ok(Err(GitError(format!(
            "git {sub} timed out after {TIMEOUT_S} s"
        ))));
    };
    if no_match && done.code == 1 && py::strip(&done.stderr).is_empty() {
        return Ok(Ok(String::new()));
    }
    if done.code != 0 {
        let raw = if py::strip(&done.stderr).is_empty() {
            &done.stdout
        } else {
            &done.stderr
        };
        let first = py::splitlines(py::strip(raw))
            .into_iter()
            .next()
            .unwrap_or_default();
        let sub = args.first().copied().unwrap_or_default();
        let msg = if first.is_empty() {
            format!("git {sub} exited {}", done.code)
        } else {
            first.to_owned()
        };
        return Ok(Err(GitError(msg)));
    }
    Ok(Ok(done.stdout))
}

fn watched(glob: &str) -> String {
    let norm = normalize_path(glob);
    let Some(wild) = WILDCARD.find(&norm) else {
        return norm.trim_end_matches('/').to_owned();
    };
    norm.get(..wild.start())
        .unwrap_or_default()
        .rsplit_once('/')
        .map_or("", |(head, _)| head)
        .to_owned()
}

fn parse_commits(output: &str, prefix: &str) -> Vec<Commit> {
    let mut commits = Vec::new();
    let mut fields = output.split('\0').skip(1);
    while let Some(full) = fields.next() {
        if full.is_empty() {
            break;
        }
        let sha = fields.next().unwrap_or_default().to_owned();
        let subject = fields.next().unwrap_or_default().to_owned();
        let mut names = Vec::new();
        for name in &mut fields {
            if name.is_empty() {
                break;
            }
            names.push(name);
        }
        if let Some(first) = names.first_mut() {
            *first = first.strip_prefix('\n').unwrap_or(first);
        }
        let paths = names
            .into_iter()
            .filter_map(|name| name.strip_prefix(prefix).map(str::to_owned))
            .collect();
        commits.push(Commit {
            full: full.to_owned(),
            sha,
            subject,
            paths,
        });
    }
    commits
}

fn read_commits(
    root: &Path,
    git_exe: &Path,
    prefix: &str,
    bases: &[String],
    globs: &BTreeSet<String>,
) -> Result<std::result::Result<Vec<Commit>, GitError>> {
    let mut merge_args = vec!["merge-base", "--octopus"];
    merge_args.extend(bases.iter().map(String::as_str));
    let common = match git(root, git_exe, &merge_args, true)? {
        Ok(out) => py::strip(&out).to_owned(),
        Err(err) => return Ok(Err(err)),
    };
    let revisions = if common.is_empty() {
        "HEAD".to_owned()
    } else {
        format!("{common}..HEAD")
    };
    let watched_dirs: BTreeSet<String> = globs.iter().map(|g| watched(g)).collect();
    let specs: Vec<String> = if watched_dirs.contains("") {
        Vec::new()
    } else {
        watched_dirs
            .iter()
            .map(|path| format!(":(top,literal){prefix}{path}"))
            .collect()
    };
    let mut log_args = vec![
        "log",
        "-z",
        &revisions,
        "--format=%x00%H%x00%h%x00%s",
        "--name-only",
        "--full-history",
        "--no-merges",
        "--no-renames",
        "--",
    ];
    log_args.extend(specs.iter().map(String::as_str));
    let output = match git(root, git_exe, &log_args, false)? {
        Ok(out) => out,
        Err(err) => return Ok(Err(err)),
    };
    Ok(Ok(parse_commits(&output, prefix)))
}

fn drift_of(
    root: &Path,
    git_exe: &Path,
    prefix: &str,
    declared: &[(PathBuf, Vec<String>)],
) -> Result<std::result::Result<Vec<PageDrift>, GitError>> {
    let mut committed = Vec::new();
    for (page, globs) in declared {
        let page_rel = normalize_path(&text::rel(root, page));
        let base = match git(
            root,
            git_exe,
            &["log", "-1", "--format=%H", "--", &page_rel],
            false,
        )? {
            Ok(out) => py::strip(&out).to_owned(),
            Err(err) => return Ok(Err(err)),
        };
        if !base.is_empty() {
            committed.push((page_rel, globs.as_slice(), base));
        }
    }
    if committed.is_empty() {
        return Ok(Ok(Vec::new()));
    }
    let mut bases = Vec::new();
    for (_, _, base) in &committed {
        if !bases.contains(base) {
            bases.push(base.clone());
        }
    }
    let all_globs: BTreeSet<String> = committed
        .iter()
        .flat_map(|(_, globs, _)| globs.iter().cloned())
        .collect();
    let commits = match read_commits(root, git_exe, prefix, &bases, &all_globs)? {
        Ok(commits) => commits,
        Err(err) => return Ok(Err(err)),
    };
    let mut after: HashMap<String, HashSet<String>> = HashMap::new();
    for base in &bases {
        let range = format!("{base}..HEAD");
        let list = match git(root, git_exe, &["rev-list", &range], false)? {
            Ok(out) => py::split_words(&out).map(str::to_owned).collect(),
            Err(err) => return Ok(Err(err)),
        };
        after.insert(base.clone(), list);
    }
    let mut found = Vec::new();
    for (page_rel, globs, base) in committed {
        let regexes: Vec<Regex> = globs.iter().filter_map(|g| glob_to_regex(g)).collect();
        let in_range = after.get(&base);
        let hits: Vec<&Commit> = commits
            .iter()
            .filter(|commit| {
                in_range.is_some_and(|set| set.contains(&commit.full))
                    && commit
                        .paths
                        .iter()
                        .any(|path| regexes.iter().any(|rx| rx.is_match(path)))
            })
            .collect();
        found.push(PageDrift {
            path: page_rel,
            count: hits.len(),
            newest_sha: hits.first().map_or_else(String::new, |c| c.sha.clone()),
            newest_subject: hits.first().map_or_else(String::new, |c| c.subject.clone()),
        });
    }
    Ok(Ok(found))
}

fn format_drift(item: &PageDrift) -> String {
    let label = format!("{} {}", item.newest_sha, item.newest_subject);
    let label = py::strip(&label);
    format!("{}: {} commit(s) (newest {label})", item.path, item.count)
}

fn report(checked: &[PageDrift], threshold: Option<i128>) -> CheckResult {
    let drifted: Vec<&PageDrift> = checked.iter().filter(|item| item.count > 0).collect();
    if let Some(limit) = threshold {
        let over: Vec<&PageDrift> = drifted
            .iter()
            .copied()
            .filter(|item| i128::try_from(item.count).unwrap_or(i128::MAX) > limit)
            .collect();
        if !over.is_empty() {
            let findings = over
                .iter()
                .map(|d| Finding {
                    rule: NAME.to_owned(),
                    part: d.path.clone(),
                    message: format_drift(d),
                })
                .collect();
            let detail = over
                .iter()
                .map(|d| format_drift(d))
                .collect::<Vec<_>>()
                .join("; ");
            return CheckResult {
                check: NAME.to_owned(),
                status: Status::Fail,
                message: format!(
                    "{} page(s) drifted past max_commits {limit}: {detail}",
                    over.len()
                ),
                findings,
            };
        }
    }
    if !drifted.is_empty() {
        let detail = drifted
            .iter()
            .map(|d| format_drift(d))
            .collect::<Vec<_>>()
            .join("; ");
        return CheckResult::ok(
            NAME,
            format!(
                "{} page(s) checked; warning: {} drifted: {detail}",
                checked.len(),
                drifted.len()
            ),
        );
    }
    CheckResult::ok(NAME, format!("{} page(s) checked; no drift", checked.len()))
}

pub(super) fn check(root: &Path) -> Result<CheckResult> {
    let threshold = match config::load(root) {
        Ok(loaded) => loaded.drift.and_then(|d| d.max_commits),
        Err(exc) => {
            if root.join(config::FILE_NAME).is_file() {
                return Ok(CheckResult::fail(
                    NAME,
                    format!("{}: {exc}", config::FILE_NAME),
                ));
            }
            None
        }
    };
    let mut declared = Vec::new();
    for page in pages(root) {
        let globs = parse_rests_on(&pyfs::read_text(&page)?);
        if !globs.is_empty() {
            declared.push((page, globs));
        }
    }
    if declared.is_empty() {
        return Ok(CheckResult::not_applicable(
            NAME,
            "no pages declare rests_on:",
        ));
    }
    let exe = match git_bin() {
        Ok(exe) => exe,
        Err(GitError(msg)) => return Ok(CheckResult::unknown(NAME, msg)),
    };
    let prefix = match git(root, &exe, &["rev-parse", "--show-prefix"], false)? {
        Ok(out) => py::strip(&out).to_owned(),
        Err(GitError(msg)) => return Ok(CheckResult::unknown(NAME, msg)),
    };
    let checked = match drift_of(root, &exe, &prefix, &declared)? {
        Ok(checked) => checked,
        Err(GitError(msg)) => return Ok(CheckResult::unknown(NAME, msg)),
    };
    if checked.is_empty() {
        return Ok(CheckResult::not_applicable(
            NAME,
            format!(
                "{} page(s) declare rests_on:, none is committed yet",
                declared.len()
            ),
        ));
    }
    Ok(report(&checked, threshold))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_rests_on_front_matter_and_comment_skips_fences() {
        let text = "---\nrests_on:\n  - src/a.py\n  - src/**/*.py\n---\n# Arch\n<!-- rests_on: pyproject.toml, src/a.py -->\n```markdown\n<!-- rests_on: ignored.py -->\n```\n";
        assert_eq!(
            parse_rests_on(text),
            vec!["src/a.py", "src/**/*.py", "pyproject.toml"]
        );
    }

    #[test]
    fn parse_rests_on_single_string_and_absent() {
        assert_eq!(
            parse_rests_on("---\nrests_on: src/app.py\n---\n# A\n"),
            vec!["src/app.py"]
        );
        assert_eq!(
            parse_rests_on("# No declaration here\n"),
            Vec::<String>::new()
        );
    }

    #[test]
    fn matches_glob_cases() {
        let cases = [
            ("src/a.py", "src/**/*.py", true),
            ("src/pkg/sub/a.py", "src/**/*.py", true),
            ("src/a.py", "src/*.py", true),
            ("src/pkg/a.py", "src/*.py", false),
            ("src/pkg/a.py", "src/", true),
            ("./src/a.py", "src/a.py", true),
            ("other/a.py", "src/**", false),
        ];
        for (path, pattern, expected) in cases {
            let matched =
                glob_to_regex(pattern).is_some_and(|rx| rx.is_match(&normalize_path(path)));
            assert_eq!(matched, expected, "{path} vs {pattern}");
        }
    }
}
