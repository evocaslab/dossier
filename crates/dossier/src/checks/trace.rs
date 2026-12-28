//! `index` and `trace`: deterministic story/feature index and item traceability.

use std::collections::HashSet;
use std::path::Path;
use std::sync::LazyLock;
use std::time::Duration;

use needs_core::py;
use regex::Regex;
use serde::{Deserialize, Serialize};

use super::features::{self, FeatureIndexEntry};
use super::stories::{self, RetiredIndexEntry, StoryIndexEntry};
use crate::model::{CheckResult, Finding, Status};
use crate::pat::re;
use crate::{proc, pyfs};

const NAME: &str = "trace";
const STORIES_PAGE: &str = "docs/user-stories.md";
const TIMEOUT_S: u64 = 30;

static STORY_ID: LazyLock<Regex> = LazyLock::new(|| re(r"[A-Z]{2,4}-[0-9]+"));

/// One story entry in `dossier index --json`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub(crate) struct IndexStory {
    pub(crate) id: String,
    pub(crate) status: String,
    pub(crate) file: String,
    pub(crate) line: usize,
}

/// One retired story entry in `dossier index --json`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub(crate) struct IndexRetired {
    pub(crate) id: String,
    pub(crate) file: String,
    pub(crate) line: usize,
}

/// One feature entry in `dossier index --json`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub(crate) struct IndexFeature {
    pub(crate) id: String,
    pub(crate) status: String,
    pub(crate) file: String,
    pub(crate) line: usize,
}

/// Combined story, retired and feature index.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct IndexData {
    pub(crate) stories: Vec<IndexStory>,
    pub(crate) retired: Vec<IndexRetired>,
    pub(crate) features: Vec<IndexFeature>,
}

impl From<StoryIndexEntry> for IndexStory {
    fn from(entry: StoryIndexEntry) -> Self {
        Self {
            id: entry.id,
            status: entry.status,
            file: entry.file,
            line: entry.line,
        }
    }
}

impl From<RetiredIndexEntry> for IndexRetired {
    fn from(entry: RetiredIndexEntry) -> Self {
        Self {
            id: entry.id,
            file: entry.file,
            line: entry.line,
        }
    }
}

impl From<FeatureIndexEntry> for IndexFeature {
    fn from(entry: FeatureIndexEntry) -> Self {
        Self {
            id: entry.id,
            status: entry.status,
            file: entry.file,
            line: entry.line,
        }
    }
}

/// Build the story, retired and feature index for `root`.
pub(crate) fn build_index(root: &Path) -> std::result::Result<IndexData, String> {
    let story_idx =
        stories::index(root).map_err(|err| format!("cannot read {STORIES_PAGE}: {err}"))?;
    let (stories, retired) = match story_idx {
        Some(idx) => (
            idx.stories.into_iter().map(IndexStory::from).collect(),
            idx.retired.into_iter().map(IndexRetired::from).collect(),
        ),
        None => (Vec::new(), Vec::new()),
    };
    let features = features::index(root)?
        .unwrap_or_default()
        .into_iter()
        .map(IndexFeature::from)
        .collect();
    Ok(IndexData {
        stories,
        retired,
        features,
    })
}

#[derive(Debug, Deserialize)]
struct TraceItem {
    #[serde(default)]
    id: Option<String>,
    #[serde(default)]
    affects: Option<Vec<String>>,
    #[serde(default)]
    feature: Option<String>,
    #[serde(default, rename = "open")]
    _open: Option<bool>,
}

struct DiffContext {
    range: String,
    changed_stories: HashSet<String>,
    unchanged_trailers: HashSet<String>,
}

fn git_run(root: &Path, git_exe: &Path, args: &[&str]) -> std::result::Result<String, String> {
    let owned: Vec<String> = args.iter().map(|s| (*s).to_owned()).collect();
    let done = proc::run(git_exe, &owned, root, Duration::from_secs(TIMEOUT_S))
        .map_err(|err| format!("cannot run git: {err}"))?;
    let Some(done) = done else {
        let sub = args.first().copied().unwrap_or_default();
        return Err(format!("git {sub} timed out after {TIMEOUT_S} s"));
    };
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
        return Err(msg);
    }
    Ok(done.stdout)
}

fn parse_unchanged_trailers(log_output: &str) -> HashSet<String> {
    let mut ids = HashSet::new();
    for msg in log_output.split('\0') {
        for line in py::splitlines(msg) {
            let trimmed = line.trim_start();
            let Some((key, value)) = trimmed.split_once(':') else {
                continue;
            };
            if key.eq_ignore_ascii_case("story-unchanged") {
                for m in STORY_ID.find_iter(value) {
                    ids.insert(m.as_str().to_owned());
                }
            }
        }
    }
    ids
}

fn resolve_endpoints(
    root: &Path,
    git_exe: &Path,
    range: &str,
) -> std::result::Result<(String, String), String> {
    if let Some((left, right)) = range.split_once("...") {
        let base = if left.is_empty() { "HEAD" } else { left };
        let head = if right.is_empty() { "HEAD" } else { right };
        if base.starts_with('-') || head.starts_with('-') {
            return Err(format!(
                "invalid diff range '{range}': must not start with '-'"
            ));
        }
        let merge_base = git_run(
            root,
            git_exe,
            &["merge-base", "--end-of-options", base, head],
        )?;
        return Ok((py::strip(&merge_base).to_owned(), head.to_owned()));
    }
    if let Some((left, right)) = range.split_once("..") {
        let base = if left.is_empty() { "HEAD" } else { left };
        let head = if right.is_empty() { "HEAD" } else { right };
        if base.starts_with('-') || head.starts_with('-') {
            return Err(format!(
                "invalid diff range '{range}': must not start with '-'"
            ));
        }
        return Ok((base.to_owned(), head.to_owned()));
    }
    Err(format!("invalid diff range '{range}': expected BASE..HEAD"))
}

fn show_stories_at(root: &Path, git_exe: &Path, rev: &str) -> std::result::Result<String, String> {
    let commit_ref = format!("{rev}^{{commit}}");
    git_run(
        root,
        git_exe,
        &["rev-parse", "--verify", "--end-of-options", &commit_ref],
    )?;
    // `./` makes git resolve the path from `--root`, which may be below the repository root.
    let spec = format!("{rev}:./{STORIES_PAGE}");
    Ok(git_run(root, git_exe, &["show", "--end-of-options", &spec]).unwrap_or_default())
}

fn read_diff_context(root: &Path, range: &str) -> std::result::Result<DiffContext, String> {
    if range.is_empty() || range.starts_with('-') || range.contains('\0') {
        return Err(format!(
            "invalid diff range '{range}': must be non-empty and not start with '-'"
        ));
    }
    let git_exe = proc::which("git").ok_or_else(|| "git not installed".to_owned())?;
    let (base, head) = resolve_endpoints(root, &git_exe, range)?;
    let old_content = show_stories_at(root, &git_exe, &base)?;
    let new_content = show_stories_at(root, &git_exe, &head)?;
    // The commits the two compared versions differ by; for `A...B` not those only on A.
    let commits = format!("{base}..{head}");
    let log_out = git_run(
        root,
        &git_exe,
        &["log", "--format=%B", "-z", "--end-of-options", &commits],
    )?;
    let unchanged_trailers = parse_unchanged_trailers(&log_out);
    let old_blocks = stories::blocks(&old_content);
    let new_blocks = stories::blocks(&new_content);
    let mut changed_stories = HashSet::new();
    for (sid, new_block) in new_blocks {
        if old_blocks.get(&sid) != Some(&new_block) {
            changed_stories.insert(sid);
        }
    }
    Ok(DiffContext {
        range: range.to_owned(),
        changed_stories,
        unchanged_trailers,
    })
}

fn check_item(
    idx: usize,
    item: &TraceItem,
    items_part: &str,
    active_stories: &HashSet<&str>,
    retired_stories: &HashSet<&str>,
    feature_ids: &HashSet<&str>,
    diff_ctx: Option<&DiffContext>,
) -> CheckResult {
    let label = item
        .id
        .as_deref()
        .map(py::strip)
        .filter(|s| !s.is_empty())
        .map_or_else(|| format!("item #{}", idx + 1), str::to_owned);

    let mut failures: Vec<(&str, String)> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    let mut valid_ids: Vec<&str> = Vec::new();

    if let Some(affects) = item.affects.as_deref() {
        for sid in affects {
            let sid = py::strip(sid);
            if sid.is_empty() {
                continue;
            }
            if active_stories.contains(sid) {
                valid_ids.push(sid);
                if let Some(diff) = diff_ctx
                    && !diff.changed_stories.contains(sid)
                    && !diff.unchanged_trailers.contains(sid)
                {
                    warnings.push(format!(
                        "affected story {sid} unchanged in {} without Story-unchanged: trailer",
                        diff.range
                    ));
                }
            } else if retired_stories.contains(sid) {
                warnings.push(format!("retired story {sid}"));
            } else {
                failures.push(("unknown-story", format!("unknown story {sid}")));
            }
        }
    }

    if let Some(fid) = item
        .feature
        .as_deref()
        .map(py::strip)
        .filter(|s| !s.is_empty())
    {
        if feature_ids.contains(fid) {
            valid_ids.push(fid);
        } else {
            failures.push(("unknown-feature", format!("unknown feature {fid}")));
        }
    }

    if !failures.is_empty() {
        let mut all_msgs: Vec<String> = failures.iter().map(|(_, m)| m.clone()).collect();
        for w in &warnings {
            all_msgs.push(format!("warning: {w}"));
        }
        let findings = failures
            .into_iter()
            .map(|(rule, msg)| Finding {
                rule: rule.to_owned(),
                part: items_part.to_owned(),
                message: format!("{label}: {msg}"),
            })
            .collect();
        return CheckResult {
            check: NAME.to_owned(),
            status: Status::Fail,
            message: format!("{label}: {}", all_msgs.join("; ")),
            findings,
        };
    }

    if !warnings.is_empty() {
        return CheckResult::ok(NAME, format!("{label}: warning: {}", warnings.join("; ")));
    }

    let detail = if valid_ids.is_empty() {
        "no references".to_owned()
    } else {
        valid_ids.join(", ")
    };
    CheckResult::ok(NAME, format!("{label}: valid ({detail})"))
}

/// Trace `items_path` against the story/feature index and optional `--diff` range.
pub(crate) fn trace(root: &Path, items_path: &Path, diff_range: Option<&str>) -> Vec<CheckResult> {
    let items_text = match pyfs::read_text(items_path) {
        Ok(text) => text,
        Err(err) => {
            return vec![CheckResult::unknown(
                NAME,
                format!("cannot read {}: {err}", items_path.display()),
            )];
        }
    };
    let items: Vec<TraceItem> = match serde_json::from_str(&items_text) {
        Ok(parsed) => parsed,
        Err(err) => {
            return vec![CheckResult::unknown(
                NAME,
                format!("invalid items JSON in {}: {err}", items_path.display()),
            )];
        }
    };
    let story_idx = match stories::index(root) {
        Ok(Some(idx)) => idx,
        Ok(None) => {
            return vec![CheckResult::unknown(
                NAME,
                format!("{STORIES_PAGE} not found"),
            )];
        }
        Err(err) => {
            return vec![CheckResult::unknown(
                NAME,
                format!("cannot read {STORIES_PAGE}: {err}"),
            )];
        }
    };
    let feature_entries = match features::index(root) {
        Ok(entries) => entries.unwrap_or_default(),
        Err(err) => return vec![CheckResult::unknown(NAME, err)],
    };
    let diff_ctx = match diff_range {
        Some(range) => match read_diff_context(root, range) {
            Ok(ctx) => Some(ctx),
            Err(err) => return vec![CheckResult::unknown(NAME, err)],
        },
        None => None,
    };

    if items.is_empty() {
        return vec![CheckResult::ok(NAME, "0 item(s) checked")];
    }

    let active_stories: HashSet<&str> = story_idx.stories.iter().map(|s| s.id.as_str()).collect();
    let retired_stories: HashSet<&str> = story_idx.retired.iter().map(|r| r.id.as_str()).collect();
    let feature_ids: HashSet<&str> = feature_entries.iter().map(|f| f.id.as_str()).collect();
    let items_part = pyfs::show(items_path);

    items
        .iter()
        .enumerate()
        .map(|(idx, item)| {
            check_item(
                idx,
                item,
                &items_part,
                &active_stories,
                &retired_stories,
                &feature_ids,
                diff_ctx.as_ref(),
            )
        })
        .collect()
}
