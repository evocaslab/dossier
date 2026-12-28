//! `reachable`: every file listed under `parts` is at most two links away from README.md.

use std::collections::{BTreeSet, HashSet};
use std::path::{Path, PathBuf};

use crate::error::Result;
use crate::model::CheckResult;
use crate::{config, pyfs, text};

const NAME: &str = "reachable";
const MAX_HOPS: usize = 2;
const PAGE_SUFFIXES: [&str; 3] = [".md", ".html", ".htm"];
const EXEMPT_PREFIXES: [&str; 2] = ["AGENTS.md", "LICENSE"];

/// Paths inside `root` that `page` links to (fragments and queries dropped, URLs skipped).
fn targets(root: &Path, page: &Path) -> HashSet<PathBuf> {
    let mut found = HashSet::new();
    let Ok(content) = pyfs::read_text(page) else {
        return found;
    };
    let root_resolved = pyfs::resolve(root);
    for line in text::strip_fences(&content) {
        for target in text::link_targets(&line) {
            let path = target.split(['#', '?']).next().unwrap_or_default();
            let path = text::unquote(path);
            let scheme = path.split('/').next().is_some_and(|s| s.contains(':'));
            if path.is_empty() || path.contains("://") || path.starts_with("//") || scheme {
                continue;
            }
            let dest = if path.starts_with('/') {
                root.join(path.trim_start_matches('/'))
            } else {
                page.parent().unwrap_or(root).join(&path)
            };
            let dest = pyfs::resolve(&dest);
            if dest.starts_with(&root_resolved) && dest.exists() {
                found.insert(dest);
            }
        }
    }
    found
}

/// The resolved paths README.md reaches in at most [`MAX_HOPS`] links (README itself included).
fn reached(root: &Path) -> HashSet<PathBuf> {
    let start = pyfs::resolve(&root.join("README.md"));
    let mut seen = HashSet::from([start.clone()]);
    let mut frontier = vec![start];
    for _ in 0..MAX_HOPS {
        let mut step = HashSet::new();
        for page in &frontier {
            let suffix = pyfs::suffix(page).to_lowercase();
            if page.is_file() && PAGE_SUFFIXES.contains(&suffix.as_str()) {
                step.extend(targets(root, page));
            }
        }
        frontier = step.difference(&seen).cloned().collect();
        seen.extend(step);
    }
    seen
}

fn is_reached(root: &Path, rel: &str, reached: &HashSet<PathBuf>) -> bool {
    let path = pyfs::resolve(&root.join(rel));
    // A folder part counts when the folder or one of its files is linked.
    reached.contains(&path) || (path.is_dir() && reached.iter().any(|r| r.starts_with(&path)))
}

pub(super) fn check(root: &Path) -> Result<CheckResult> {
    if !root.join("README.md").is_file() {
        return Ok(CheckResult::unknown(NAME, "no README.md to start from"));
    }
    let doc = match config::load(root) {
        Ok(doc) => doc,
        Err(error) => return Ok(CheckResult::unknown(NAME, error.to_string())),
    };
    let reached = reached(root);
    let paths: BTreeSet<&String> = doc.parts.iter().flat_map(|p| &p.present).collect();
    let checked: Vec<&str> = paths
        .into_iter()
        .map(String::as_str)
        .filter(|p| {
            let name = pyfs::name(Path::new(p.trim_end_matches('/')));
            *p != "README.md" && !EXEMPT_PREFIXES.iter().any(|e| name.starts_with(e))
        })
        .collect();
    let missing: Vec<&str> = checked
        .iter()
        .copied()
        .filter(|p| !is_reached(root, p, &reached))
        .collect();
    Ok(if !missing.is_empty() {
        CheckResult::fail(
            NAME,
            format!(
                "{} part file(s) not reached from README.md in {MAX_HOPS} links: {}",
                missing.len(),
                missing.join(", ")
            ),
        )
    } else if checked.is_empty() {
        CheckResult::not_applicable(
            NAME,
            "dossier.yaml lists no part file that README.md has to reach",
        )
    } else {
        CheckResult::ok(
            NAME,
            format!(
                "{} part file(s) reached from README.md in at most {MAX_HOPS} links",
                checked.len()
            ),
        )
    })
}
