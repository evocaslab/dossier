//! `stories`: `docs/user-stories.md` follows the keyed-block form.

use std::collections::{BTreeSet, HashMap, HashSet};
use std::path::Path;
use std::sync::LazyLock;

use needs_core::py;
use needs_core::yaml::{self, Value};
use regex::Regex;

use crate::error::Result;
use crate::model::{CheckResult, Finding, Status};
use crate::pat::{full, re};
use crate::{config, pyfs, text, yv};

use super::testindex;

const NAME: &str = "stories";
const PAGE: &str = "docs/user-stories.md";
const STATUSES: [&str; 4] = ["built", "partial", "planned", "gap"];
const REQUIRED: [&str; 5] = ["id", "actor", "goal", "status", "accept"];

static ID: LazyLock<Regex> = LazyLock::new(|| full(r"[A-Z]{2,4}-[0-9]+"));
static ID_SEARCH: LazyLock<Regex> = LazyLock::new(|| re(r"[A-Z]{2,4}-[0-9]+"));
static ENTRY: LazyLock<Regex> = LazyLock::new(|| full(r"([A-Z]{2,4}-[0-9]+):\s*(.+)"));

enum Target {
    Index,
    Retired,
    Entry(usize),
}

struct Split<'a> {
    entries: Vec<(String, Vec<&'a str>)>,
    index: Vec<&'a str>,
    retired: Vec<&'a str>,
    bad: Vec<String>,
}

fn split(content: &str) -> Split<'_> {
    let mut entries: Vec<(String, Vec<&str>)> = Vec::new();
    let mut by_id: HashMap<String, usize> = HashMap::new();
    let mut index = Vec::new();
    let mut retired = Vec::new();
    let mut bad = Vec::new();
    let mut dupes = Vec::new();
    let mut target: Option<Target> = None;
    let mut fenced = false;

    for line in py::splitlines(content) {
        if text::is_fence(line) {
            fenced = !fenced;
        }
        let heading = if fenced { None } else { text::heading(line) };
        if let Some((depth, title)) = heading {
            if depth == 2 {
                if title == "Index" {
                    target = Some(Target::Index);
                } else if title == "Retired" {
                    target = Some(Target::Retired);
                } else if let Some(caps) = ENTRY.captures(&title)
                    && let Some(sid) = caps.get(1).map(|m| m.as_str().to_owned())
                {
                    if let Some(&pos) = by_id.get(&sid) {
                        dupes.push(sid);
                        target = Some(Target::Entry(pos));
                    } else {
                        let pos = entries.len();
                        by_id.insert(sid.clone(), pos);
                        entries.push((sid, Vec::new()));
                        target = Some(Target::Entry(pos));
                    }
                } else {
                    bad.push(title);
                    target = None;
                }
                continue;
            }
            if depth == 1 {
                target = None;
                continue;
            }
        }
        match target {
            Some(Target::Index) => index.push(line),
            Some(Target::Retired) => retired.push(line),
            Some(Target::Entry(pos)) => {
                if let Some((_, lines)) = entries.get_mut(pos) {
                    lines.push(line);
                }
            }
            None => {}
        }
    }
    bad.extend(dupes.into_iter().map(|d| format!("{d} (duplicate)")));
    Split {
        entries,
        index,
        retired,
        bad,
    }
}

/// Story ids and their status (`""` when the block does not give one); `None` without the page.
pub(super) fn statuses(root: &Path) -> Result<Option<HashMap<String, String>>> {
    let page = root.join(PAGE);
    if !page.is_file() {
        return Ok(None);
    }
    let content = pyfs::read_text(&page)?;
    let parsed = split(&content);
    let mut found = HashMap::new();
    for (sid, lines) in parsed.entries {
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

fn story_finding(rule: &str, sid: &str, message: impl Into<String>) -> Finding {
    Finding {
        rule: rule.to_owned(),
        part: format!("{PAGE}#{sid}"),
        message: format!("{sid}: {}", message.into()),
    }
}

fn page_finding(rule: &str, message: impl Into<String>) -> Finding {
    Finding {
        rule: rule.to_owned(),
        part: PAGE.to_owned(),
        message: message.into(),
    }
}

fn gwt_ok(text: &str) -> bool {
    let low = text.to_lowercase();
    text.starts_with("Given ") && low.contains(" when ") && low.contains(" then ")
}

fn test_problem(
    sid: &str,
    test: Option<&Value>,
    index: Option<&(HashSet<String>, HashSet<String>)>,
    line_num: usize,
) -> Vec<Finding> {
    let Some(test) = yv::text(test).filter(|t| !t.is_empty()) else {
        return vec![story_finding(
            "test-unnamed",
            sid,
            format!("built, but accept line {line_num} names no test"),
        )];
    };
    let Some((live, skipped)) = index else {
        return Vec::new();
    };
    if skipped.contains(test) {
        return vec![story_finding(
            "test-skipped",
            sid,
            format!("test {test} is skipped or ignored"),
        )];
    }
    if !live.contains(test) {
        return vec![story_finding(
            "test-not-found",
            sid,
            format!("test {test} not found in the test files"),
        )];
    }
    Vec::new()
}

fn check_accept(
    sid: &str,
    data: &needs_core::yaml::Mapping,
    root: &Path,
    index: Option<&(HashSet<String>, HashSet<String>)>,
) -> Vec<Finding> {
    let accept = data.get("accept").and_then(Value::as_seq);
    let Some(accept) = accept.filter(|items| !items.is_empty()) else {
        return vec![story_finding(
            "accept-empty",
            sid,
            "accept needs at least one line",
        )];
    };
    let mut problems = Vec::new();
    let is_built = yv::text(data.get("status")) == Some("built");
    for (idx, item) in accept.iter().enumerate() {
        let line_num = idx + 1;
        let line = item.as_map();
        let gwt = line.and_then(|map| yv::text(map.get("gwt")));
        let Some(gwt) = gwt else {
            problems.push(story_finding(
                "gwt-missing",
                sid,
                format!("accept line {line_num} has no gwt"),
            ));
            continue;
        };
        if !gwt_ok(gwt) {
            problems.push(story_finding(
                "gwt-form",
                sid,
                format!("accept line {line_num} is not Given / when / then"),
            ));
        }
        if is_built {
            problems.extend(test_problem(
                sid,
                line.and_then(|map| map.get("test")),
                index,
                line_num,
            ));
        }
    }
    let screen = yv::map(data.get("proof")).and_then(|map| yv::text(map.get("screen")));
    if let Some(screen) = screen
        && screen.contains('/')
    {
        let file_part = screen.split('#').next().unwrap_or_default();
        if !root.join(file_part).exists() {
            problems.push(story_finding(
                "proof-screen",
                sid,
                format!("proof.screen {screen} not found"),
            ));
        }
    }
    problems
}

fn check_entry(
    sid: &str,
    lines: &[&str],
    root: &Path,
    index: Option<&(HashSet<String>, HashSet<String>)>,
) -> Vec<Finding> {
    let blocks = text::yaml_blocks(lines);
    if blocks.len() != 1 {
        return vec![story_finding(
            "yaml-blocks",
            sid,
            format!("{} yaml blocks, want 1", blocks.len()),
        )];
    }
    let Ok(parsed) = yaml::load(&blocks[0]) else {
        return vec![story_finding(
            "yaml-parse",
            sid,
            "yaml block does not parse",
        )];
    };
    let Some(data) = parsed.as_map() else {
        return vec![story_finding(
            "yaml-mapping",
            sid,
            "yaml block is not a mapping",
        )];
    };
    let mut problems: Vec<Finding> = REQUIRED
        .iter()
        .filter(|key| !data.contains(key))
        .map(|key| story_finding("key-missing", sid, format!("no {key}")))
        .collect();
    if yv::text(data.get("id")) != Some(sid) {
        let repr = data
            .get("id")
            .map_or_else(|| "None".to_owned(), Value::py_repr);
        problems.push(story_finding(
            "id-mismatch",
            sid,
            format!("block id {repr} differs from the heading"),
        ));
    }
    let status_val = data.get("status");
    if !yv::text(status_val).is_some_and(|status| STATUSES.contains(&status)) {
        let repr = status_val.map_or_else(|| "None".to_owned(), Value::py_repr);
        problems.push(story_finding(
            "status",
            sid,
            format!("status {repr} not in {}", STATUSES.join(", ")),
        ));
    }
    problems.extend(check_accept(sid, data, root, index));
    problems
}

fn index_ids(lines: &[&str]) -> BTreeSet<String> {
    let mut ids = BTreeSet::new();
    for &line in lines {
        let trimmed = py::strip(line).trim_matches('|');
        let cells: Vec<&str> = trimmed.split('|').map(py::strip).collect();
        if line.trim_start_matches(py::is_space).starts_with('|')
            && let Some(&first) = cells.first()
            && ID.is_match(first)
        {
            ids.insert(first.to_owned());
        }
    }
    ids
}

fn py_str_list(items: impl IntoIterator<Item = String>) -> String {
    let quoted: Vec<String> = items.into_iter().map(|s| py::str_repr(&s)).collect();
    format!("[{}]", quoted.join(", "))
}

pub(super) fn check(root: &Path) -> Result<CheckResult> {
    let page = root.join(PAGE);
    if !page.is_file() {
        return Ok(if config::is_internal(root) {
            CheckResult::not_applicable(
                NAME,
                format!("no {PAGE}: optional in the internal profile"),
            )
        } else {
            CheckResult::unknown(NAME, format!("{PAGE} not found"))
        });
    }
    let content = pyfs::read_text(&page)?;
    let parsed = split(&content);
    if parsed.entries.is_empty() {
        return Ok(CheckResult::fail(
            NAME,
            format!("{PAGE} has no `## US-n: <goal>` entries"),
        ));
    }
    let mut problems: Vec<Finding> = parsed
        .bad
        .iter()
        .map(|title| {
            page_finding(
                "heading",
                format!("heading '{title}' is not `<ID>: <goal>`, Index or Retired"),
            )
        })
        .collect();
    let built = parsed
        .entries
        .iter()
        .any(|(_, lines)| lines.join("\n").contains("status: built"));
    let tests = if built {
        Some(testindex::names(root))
    } else {
        None
    };
    for (sid, lines) in &parsed.entries {
        problems.extend(check_entry(sid, lines, root, tests.as_ref()));
    }
    let entry_ids: BTreeSet<String> = parsed.entries.iter().map(|(sid, _)| sid.clone()).collect();
    let listed = index_ids(&parsed.index);
    if listed != entry_ids {
        let missing = py_str_list(entry_ids.difference(&listed).cloned());
        let extra = py_str_list(listed.difference(&entry_ids).cloned());
        problems.push(page_finding(
            "index",
            format!("Index differs from the entries (missing {missing}, extra {extra})"),
        ));
    }
    let retired_ids: BTreeSet<String> = parsed
        .retired
        .iter()
        .filter_map(|line| ID_SEARCH.find(line).map(|m| m.as_str().to_owned()))
        .collect();
    for reused in entry_ids.intersection(&retired_ids) {
        problems.push(story_finding(
            "retired-reused",
            reused,
            format!("{reused} is retired but used again"),
        ));
    }
    if !problems.is_empty() {
        let joined: Vec<&str> = problems.iter().map(|f| f.message.as_str()).collect();
        let message = format!("{} problem(s): {}", problems.len(), joined.join("; "));
        return Ok(CheckResult {
            check: NAME.to_owned(),
            status: Status::Fail,
            message,
            findings: problems,
        });
    }
    Ok(CheckResult::ok(
        NAME,
        format!("{} stor(y/ies) valid, Index matches", parsed.entries.len()),
    ))
}
