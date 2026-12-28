//! `features`: `docs/features.yaml` says what the product does, and never claims more than the stories prove.

use std::collections::{HashMap, HashSet};
use std::path::Path;
use std::sync::LazyLock;

use needs_core::py;
use needs_core::yaml::{self, Value};
use regex::Regex;

use crate::model::CheckResult;
use crate::pat::full;
use crate::{pyfs, text, yv};

const NAME: &str = "features";
const FILE: &str = "docs/features.yaml";
const SCHEMA: i64 = 1;
const STORIES_PAGE: &str = "docs/user-stories.md";
const STATUSES: [&str; 3] = ["built", "partial", "planned"];

static STORY_ID: LazyLock<Regex> = LazyLock::new(|| full(r"[A-Z]{2,4}-[0-9]+"));
static STORY_ENTRY: LazyLock<Regex> = LazyLock::new(|| full(r"([A-Z]{2,4}-[0-9]+):\s*(.+)"));

fn story_statuses(root: &Path) -> Result<Option<HashMap<String, String>>, String> {
    let page = root.join(STORIES_PAGE);
    if !page.is_file() {
        return Ok(None);
    }
    let content = pyfs::read_text(&page).map_err(|e| format!("cannot read {STORIES_PAGE}: {e}"))?;
    let mut entries: HashMap<String, Vec<&str>> = HashMap::new();
    let mut target: Option<String> = None;
    let mut fenced = false;
    for line in py::splitlines(&content) {
        if text::is_fence(line) {
            fenced = !fenced;
        }
        let heading = if fenced { None } else { text::heading(line) };
        if let Some((depth, title)) = heading {
            if depth == 2 {
                if title == "Index" || title == "Retired" {
                    target = None;
                } else if let Some(caps) = STORY_ENTRY.captures(&title)
                    && let Some(sid) = caps.get(1).map(|m| m.as_str().to_owned())
                {
                    entries.entry(sid.clone()).or_default();
                    target = Some(sid);
                } else {
                    target = None;
                }
                continue;
            }
            if depth == 1 {
                target = None;
                continue;
            }
        }
        if let Some(sid) = target.as_deref()
            && let Some(lines) = entries.get_mut(sid)
        {
            lines.push(line);
        }
    }
    let mut found = HashMap::new();
    for (sid, lines) in entries {
        let blocks = text::yaml_blocks(&lines);
        let status = if let [block] = blocks.as_slice()
            && let Ok(Value::Map(map)) = yaml::load(block)
        {
            yv::py_str_or(map.get("status"), "")
        } else {
            String::new()
        };
        found.insert(sid, status);
    }
    Ok(Some(found))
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
    problems: &mut Vec<String>,
) -> bool {
    let Some(data) = raw.as_map() else {
        problems.push(format!("entry {number} is not a mapping"));
        return false;
    };
    let fid = yv::py_str_or(data.get("id"), "");
    let label = if fid.is_empty() {
        format!("entry {number}")
    } else {
        fid.clone()
    };
    let before = problems.len();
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
    seen.insert(fid);
    for key in ["name", "summary"] {
        if !yv::text(data.get(key)).is_some_and(|v| !py::strip(v).is_empty()) {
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
    story_problems(&label, &status, data.get("usecases"), known, problems);
    public && status == "built" && problems.len() == before
}

pub(super) fn check(root: &Path) -> CheckResult {
    let path = root.join(FILE);
    if !path.is_file() {
        return CheckResult::not_applicable(NAME, format!("no {FILE}"));
    }
    let content = match pyfs::read_text(&path) {
        Ok(text) => text,
        Err(error) => {
            return CheckResult::unknown(NAME, format!("cannot read {FILE}: {error}"));
        }
    };
    let parsed = match yaml::load(&content) {
        Ok(value) => value,
        Err(error) => {
            return CheckResult::unknown(NAME, format!("cannot read {FILE}: {error}"));
        }
    };
    let data = parsed.as_map();
    let entries = data.and_then(|m| m.get("features")).and_then(Value::as_seq);
    let Some(entries) =
        entries.filter(|_| data.is_some_and(|m| m.get("schema").is_some_and(Value::equals_one)))
    else {
        return CheckResult::unknown(
            NAME,
            format!("{FILE} needs `schema: {SCHEMA}` and a `features` list"),
        );
    };
    let known = match story_statuses(root) {
        Ok(known) => known,
        Err(message) => return CheckResult::unknown(NAME, message),
    };
    let mut seen = HashSet::new();
    let mut problems = Vec::new();
    let mut public_count = 0_usize;
    for (index, raw) in entries.iter().enumerate() {
        if check_entry(index + 1, raw, &mut seen, known.as_ref(), &mut problems) {
            public_count += 1;
        }
    }
    if !problems.is_empty() {
        return CheckResult::fail(
            NAME,
            format!("{} problem(s): {}", problems.len(), problems.join("; ")),
        );
    }
    CheckResult::ok(
        NAME,
        format!("{} feature(s) valid, {public_count} public", entries.len()),
    )
}
