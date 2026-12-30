//! `links`: relative links (and `#fragments`) in README, ARCHITECTURE and `docs/` resolve.

use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::LazyLock;
use std::time::Duration;

use fancy_regex::Regex as Fancy;
use needs_core::py;
use regex::Regex;

use crate::error::Result;
use crate::model::CheckResult;
use crate::pat::{fancy, re};
use crate::{proc, pyfs, text};

const NAME: &str = "links";
const README_MAX_LINES: usize = 150;
const MIN_SECTIONS: usize = 3;
const LONG_SECTION_LINES: usize = 40;
const MAX_TAG: usize = 10_000;
const GIT_TIMEOUT: Duration = Duration::from_secs(30);

const ROOT_PAGES: [&str; 6] = [
    "README.md",
    "ARCHITECTURE.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "CHANGELOG.md",
    "WHY.md",
];

static SCHEME: LazyLock<Regex> = LazyLock::new(|| re(r"^[A-Za-z][A-Za-z0-9+.-]*:"));
static EMPHASIS: LazyLock<Fancy> =
    LazyLock::new(|| fancy(r"(`[^`]*`)|(?<!\w)(_{1,3})(?=[^\s_])(.+?)(?<=[^\s_])\2(?!\w)"));
static NON_WORD: LazyLock<Regex> = LazyLock::new(|| re(r"[^\w\- ]"));
static TAG_START: LazyLock<Regex> = LazyLock::new(|| re(r"<([A-Za-z][A-Za-z0-9-]*)"));
static TAG_ATTRIBUTE: LazyLock<Regex> = LazyLock::new(|| {
    re(r#"\A\s+([^\s"'<>/=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?"#)
});
static TAG_END: LazyLock<Regex> = LazyLock::new(|| re(r"\A\s*/?>"));

/// GitHub-style anchor for a heading.
fn slug(heading: &str) -> String {
    let lower = heading.to_lowercase();
    let stripped = EMPHASIS.replace_all(&lower, |caps: &fancy_regex::Captures<'_, str>| {
        caps.get(1)
            .or_else(|| caps.get(3))
            .map_or("", |m| m.as_str())
            .to_owned()
    });
    let cleaned = NON_WORD.replace_all(&stripped, "");
    py::strip(&cleaned).replace(' ', "-")
}

/// Anchors written as HTML: any opening tag's `id`, and the older `<a name="x">`.
fn html_anchors(source: &str) -> HashSet<String> {
    let mut found = HashSet::new();
    let mut at = 0;
    while let Some(tag) = TAG_START.captures_at(source, at) {
        let Some(whole) = tag.get(0) else { break };
        let Some(tag_name) = tag.get(1) else { break };
        at = whole.end();
        let limit = source.floor_char_boundary((whole.start() + MAX_TAG).min(source.len()));
        let is_a = tag_name.as_str().eq_ignore_ascii_case("a");
        let mut values = HashSet::new();
        let mut end = at;
        while let Some(slice) = source.get(end..limit)
            && let Some(item) = TAG_ATTRIBUTE.captures(slice)
        {
            let Some(item_whole) = item.get(0) else {
                break;
            };
            end += item_whole.end();
            let attr_name = item.get(1).map_or("", |m| m.as_str());
            let wanted = attr_name.eq_ignore_ascii_case("id")
                || (is_a && attr_name.eq_ignore_ascii_case("name"));
            if wanted {
                let raw = item
                    .get(2)
                    .or_else(|| item.get(3))
                    .or_else(|| item.get(4))
                    .map_or("", |m| m.as_str());
                values.insert(text::unescape_html(raw).to_lowercase());
            }
        }
        if let Some(slice) = source.get(end..limit)
            && let Some(close) = TAG_END.find(slice)
        {
            at = end + close.end();
            found.extend(values);
        }
    }
    found.remove("");
    found
}

fn anchors(path: &Path) -> Result<HashSet<String>> {
    let content = pyfs::read_text(path)?;
    let mut seen: HashMap<String, usize> = HashMap::new();
    let mut found = html_anchors(&text::html_source(&content));
    for line in text::strip_fences(&content) {
        if let Some((_, title)) = text::heading(&line) {
            let base = slug(&title);
            let n = seen.get(&base).copied().unwrap_or(0);
            seen.insert(base.clone(), n + 1);
            found.insert(if n == 0 { base } else { format!("{base}-{n}") });
        }
    }
    Ok(found)
}

fn size_warning(readme: &Path) -> Result<String> {
    let content = pyfs::read_text(readme)?;
    let lines = py::splitlines(&content);
    if lines.len() > README_MAX_LINES {
        return Ok(format!(
            "README.md has {} lines (over {README_MAX_LINES}): move detail to docs/ pages",
            lines.len()
        ));
    }
    let mut sizes: Vec<usize> = Vec::new();
    for line in text::strip_fences(&lines.join("\n")) {
        if line.starts_with("## ") {
            sizes.push(0);
        } else if let Some(last) = sizes.last_mut() {
            *last += 1;
        }
    }
    let max_size = sizes.iter().copied().max().unwrap_or(0);
    let total: usize = sizes.iter().sum();
    if sizes.len() >= MIN_SECTIONS && max_size >= LONG_SECTION_LINES && max_size > total - max_size
    {
        return Ok(format!(
            "one README.md section has {max_size} lines, more than all the others together: split it"
        ));
    }
    Ok(String::new())
}

fn not_ignored(root: &Path, paths: Vec<PathBuf>) -> Vec<PathBuf> {
    if paths.is_empty() {
        return paths;
    }
    let Some(git) = proc::which("git") else {
        return paths;
    };
    let mut input = paths
        .iter()
        .map(|p| pyfs::show(p))
        .collect::<Vec<_>>()
        .join("\0");
    input.push('\0');
    let args = [
        "-C".to_owned(),
        pyfs::show(root),
        "check-ignore".to_owned(),
        "--stdin".to_owned(),
        "-z".to_owned(),
    ];
    let Ok(Some(done)) = proc::run_with_input(&git, &args, root, Some(&input), GIT_TIMEOUT) else {
        return paths;
    };
    if done.code != 0 && done.code != 1 {
        return paths;
    }
    let ignored: HashSet<&str> = done.stdout.split('\0').filter(|s| !s.is_empty()).collect();
    paths
        .into_iter()
        .filter(|p| !ignored.contains(pyfs::show(p).as_str()))
        .collect()
}

fn markdown_files(root: &Path) -> Vec<PathBuf> {
    let mut files: Vec<PathBuf> = ROOT_PAGES
        .iter()
        .map(|name| root.join(name))
        .filter(|p| p.is_file())
        .collect();
    let docs = root.join("docs");
    if docs.is_dir() {
        files.extend(not_ignored(root, pyfs::rglob_md(&docs)));
    }
    files
}

fn repo_top(root: &Path) -> PathBuf {
    let here = pyfs::resolve(root);
    here.ancestors()
        .find(|folder| folder.join(".git").exists())
        .map_or_else(|| here.clone(), Path::to_path_buf)
}

fn check_target(
    root: &Path,
    top: &Path,
    source: &Path,
    target: &str,
    known: &mut HashMap<PathBuf, HashSet<String>>,
) -> Result<String> {
    let (path_part, fragment) = target.split_once('#').unwrap_or((target, ""));
    let path_part = path_part.split('?').next().unwrap_or_default();
    let path_part = text::unquote(path_part);
    let dest = if let Some(rest) = path_part.strip_prefix('/') {
        root.join(rest.trim_start_matches('/'))
    } else if path_part.is_empty() {
        source.to_path_buf()
    } else {
        source.parent().unwrap_or(root).join(&path_part)
    };
    if !dest.exists() {
        return Ok("file not found".to_owned());
    }
    let resolved = pyfs::resolve(&dest);
    if !resolved.starts_with(top) {
        return Ok("outside the repo".to_owned());
    }
    if !fragment.is_empty() && pyfs::suffix(&dest) == ".md" && dest.is_file() {
        if !known.contains_key(&resolved) {
            known.insert(resolved.clone(), anchors(&resolved)?);
        }
        if known
            .get(&resolved)
            .is_some_and(|set| !set.contains(&fragment.to_lowercase()))
        {
            return Ok("heading not found".to_owned());
        }
    }
    Ok(String::new())
}

pub(super) fn check(root: &Path) -> Result<CheckResult> {
    let files = markdown_files(root);
    if files.is_empty() {
        return Ok(CheckResult::unknown(
            NAME,
            "no README.md, ARCHITECTURE.md or docs/*.md to check",
        ));
    }
    let top = repo_top(root);
    let mut broken = Vec::new();
    let mut known: HashMap<PathBuf, HashSet<String>> = HashMap::new();
    let mut count: usize = 0;
    for md in &files {
        let content = pyfs::read_text(md)?;
        let lines = text::without_code(&content);
        for (index, line) in lines.iter().enumerate() {
            let number = index + 1;
            for target in text::link_targets(line) {
                if SCHEME.is_match(&target) || target.starts_with("//") {
                    continue;
                }
                count += 1;
                let problem = check_target(root, &top, md, &target, &mut known)?;
                if !problem.is_empty() {
                    broken.push(format!(
                        "{}:{number}: {target} ({problem})",
                        text::rel(root, md)
                    ));
                }
            }
        }
    }
    if !broken.is_empty() {
        return Ok(CheckResult::fail(
            NAME,
            format!("{} broken: {}", broken.len(), broken.join("; ")),
        ));
    }
    let message = format!(
        "{count} relative link(s) in {} file(s) resolve",
        files.len()
    );
    let readme = root.join("README.md");
    let warning = if readme.is_file() {
        size_warning(&readme)?
    } else {
        String::new()
    };
    Ok(CheckResult::ok(
        NAME,
        if warning.is_empty() {
            message
        } else {
            format!("{message}; warning: {warning}")
        },
    ))
}
