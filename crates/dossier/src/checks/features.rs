//! `features`: `docs/features.yaml` says what the product does, and never claims more than the stories prove.

use std::collections::{HashMap, HashSet};
use std::path::Path;
use std::sync::LazyLock;

use needs_core::py;
use needs_core::yaml::{self, Value};
use regex::Regex;
use serde::Deserialize;
use serde_saphyr::Spanned;

use super::stories;
use crate::model::CheckResult;
use crate::pat::full;
use crate::{pyfs, yv};

const NAME: &str = "features";
const FILE: &str = "docs/features.yaml";
const SCHEMA: i64 = 1;
const STORIES_PAGE: &str = "docs/user-stories.md";
const STATUSES: [&str; 3] = ["built", "partial", "planned"];

static STORY_ID: LazyLock<Regex> = LazyLock::new(|| full(r"[A-Z]{2,4}-[0-9]+"));

/// One entry of `docs/features.yaml`, with the problems found in it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Feature {
    /// Feature id.
    pub id: String,
    /// Feature name.
    pub name: String,
    /// Feature summary.
    pub summary: String,
    /// `built`, `partial`, or `planned`.
    pub status: String,
    /// Whether `public: true`.
    pub public: bool,
    /// Story ids in `usecases`.
    pub usecases: Vec<String>,
    /// Problems found in this entry.
    pub problems: Vec<String>,
}

/// One feature entry for `dossier index`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct FeatureIndexEntry {
    pub(crate) id: String,
    pub(crate) status: String,
    pub(crate) file: String,
    pub(crate) line: usize,
}

fn story_problems(
    fid: &str,
    status: &str,
    usecases: Option<&Value>,
    known: Option<&HashMap<String, String>>,
    problems: &mut Vec<String>,
) {
    let Some(items) = usecases.and_then(Value::as_seq) else {
        return;
    };
    for uc in items {
        let sid = uc.py_str();
        if !STORY_ID.is_match(&sid) {
            continue;
        }
        match known.and_then(|map| map.get(&sid)) {
            None => problems.push(format!("{fid}: story {sid} is not in {STORIES_PAGE}")),
            Some(story_status) if status == "built" && story_status != "built" => {
                let shown = if story_status.is_empty() {
                    "without a status"
                } else {
                    story_status.as_str()
                };
                problems.push(format!("{fid}: built, but story {sid} is {shown}"));
            }
            Some(_) => {}
        }
    }
}

fn check_entry(
    number: usize,
    raw: &Value,
    seen: &mut HashSet<String>,
    known: Option<&HashMap<String, String>>,
) -> Feature {
    let Some(data) = raw.as_map() else {
        return Feature {
            id: String::new(),
            name: String::new(),
            summary: String::new(),
            status: String::new(),
            public: false,
            usecases: Vec::new(),
            problems: vec![format!("entry {number} is not a mapping")],
        };
    };
    let fid = yv::py_str_or(data.get("id"), "");
    let label = if fid.is_empty() {
        format!("entry {number}")
    } else {
        fid.clone()
    };
    let mut problems = Vec::new();
    let valid_id = fid.strip_prefix("f.").is_some_and(|rest| {
        let stripped = rest.replace('-', "");
        !stripped.is_empty()
            && stripped.chars().all(char::is_alphanumeric)
            && fid == fid.to_lowercase()
    });
    if !valid_id {
        problems.push(format!("{label}: id must look like f.<kebab-slug>"));
    } else if seen.contains(&fid) {
        problems.push(format!("{label}: duplicate id"));
    }
    seen.insert(fid.clone());
    let mut name = String::new();
    let mut summary = String::new();
    for (key, slot) in [("name", &mut name), ("summary", &mut summary)] {
        if let Some(value) = yv::text(data.get(key)).filter(|v| !py::strip(v).is_empty()) {
            *slot = py::split_words(value).collect::<Vec<_>>().join(" ");
        } else {
            problems.push(format!("{label}: `{key}` must be a non-empty string"));
        }
    }
    let status = yv::py_str_or(data.get("status"), "");
    if !STATUSES.contains(&status.as_str()) {
        problems.push(format!(
            "{label}: `status` must be one of {}",
            STATUSES.join(", ")
        ));
    }
    let public = match data.get("public") {
        None => false,
        Some(Value::Bool(flag)) => *flag,
        Some(_) => {
            problems.push(format!("{label}: `public` must be true or false"));
            false
        }
    };
    story_problems(&label, &status, data.get("usecases"), known, &mut problems);
    let usecases = data
        .get("usecases")
        .and_then(Value::as_seq)
        .map_or_default(|items| {
            items
                .iter()
                .map(Value::py_str)
                .filter(|sid| STORY_ID.is_match(sid))
                .collect()
        });
    Feature {
        id: fid,
        name,
        summary,
        status,
        public,
        usecases,
        problems,
    }
}

/// Read every entry of `docs/features.yaml`; `Err` when the file cannot be read as a list.
pub(super) fn load(root: &Path) -> Result<Vec<Feature>, String> {
    let path = root.join(FILE);
    let content = pyfs::read_text(&path).map_err(|error| format!("cannot read {FILE}: {error}"))?;
    let parsed = yaml::load(&content).map_err(|error| format!("cannot read {FILE}: {error}"))?;
    let data = parsed.as_map();
    let entries = data.and_then(|m| m.get("features")).and_then(Value::as_seq);
    let Some(entries) =
        entries.filter(|_| data.is_some_and(|m| m.get("schema").is_some_and(Value::equals_one)))
    else {
        return Err(format!(
            "{FILE} needs `schema: {SCHEMA}` and a `features` list"
        ));
    };
    let known =
        stories::statuses(root).map_err(|error| format!("cannot read {STORIES_PAGE}: {error}"))?;
    let mut seen = HashSet::new();
    Ok(entries
        .iter()
        .enumerate()
        .map(|(index, raw)| check_entry(index + 1, raw, &mut seen, known.as_ref()))
        .collect())
}

#[derive(Deserialize)]
struct SpannedFeatureDoc {
    #[serde(default)]
    features: Vec<SpannedFeatureEntry>,
}

#[derive(Deserialize)]
struct SpannedFeatureEntry {
    #[serde(default)]
    id: Option<Spanned<String>>,
}

/// Feature ids, status and `file:line`; `None` when `docs/features.yaml` is absent.
pub(super) fn index(root: &Path) -> Result<Option<Vec<FeatureIndexEntry>>, String> {
    let path = root.join(FILE);
    if !path.is_file() {
        return Ok(None);
    }
    let loaded = load(root)?;
    let content = pyfs::read_text(&path).map_err(|error| format!("cannot read {FILE}: {error}"))?;
    let lines: Vec<usize> =
        serde_saphyr::from_str::<SpannedFeatureDoc>(&content).map_or_default(|doc| {
            doc.features
                .into_iter()
                .map(|entry| {
                    entry
                        .id
                        .and_then(|s| usize::try_from(s.referenced.line()).ok())
                        .filter(|&l| l > 0)
                        .unwrap_or(1)
                })
                .collect()
        });
    let entries = loaded
        .into_iter()
        .enumerate()
        .filter(|(_, feat)| !feat.id.is_empty())
        .map(|(idx, feat)| FeatureIndexEntry {
            id: feat.id,
            status: feat.status,
            file: FILE.to_owned(),
            line: lines.get(idx).copied().unwrap_or(1),
        })
        .collect();
    Ok(Some(entries))
}

/// Return what a public page may show: `public: true`, built, and nothing wrong with the entry.
#[must_use]
pub(super) fn published(found: &[Feature]) -> Vec<&Feature> {
    found
        .iter()
        .filter(|f| f.public && f.status == "built" && f.problems.is_empty())
        .collect()
}

/// Story ids used by `public: true` features in `docs/features.yaml`; empty when absent.
pub(super) fn public_usecases(root: &Path) -> Result<HashSet<String>, String> {
    let path = root.join(FILE);
    if !path.is_file() {
        return Ok(HashSet::new());
    }
    let found = load(root)?;
    Ok(found
        .into_iter()
        .filter(|f| f.public)
        .flat_map(|f| f.usecases)
        .collect())
}

pub(super) fn check(root: &Path) -> CheckResult {
    let path = root.join(FILE);
    if !path.is_file() {
        return CheckResult::not_applicable(NAME, format!("no {FILE}"));
    }
    let found = match load(root) {
        Ok(found) => found,
        Err(message) => return CheckResult::unknown(NAME, message),
    };
    let problems: Vec<&str> = found
        .iter()
        .flat_map(|f| f.problems.iter().map(String::as_str))
        .collect();
    let public_count = published(&found).len();
    if !problems.is_empty() {
        return CheckResult::fail(
            NAME,
            format!("{} problem(s): {}", problems.len(), problems.join("; ")),
        );
    }
    CheckResult::ok(
        NAME,
        format!("{} feature(s) valid, {public_count} public", found.len()),
    )
}
