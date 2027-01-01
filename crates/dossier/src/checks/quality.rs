//! `quality`: `docs/quality.md` states each quality requirement in the keyed-block form.

use std::collections::{BTreeMap, BTreeSet, HashSet};
use std::path::{Path, PathBuf};
use std::sync::LazyLock;
use std::time::Duration;

use fancy_regex::Regex as Fancy;
use needs_core::py;
use needs_core::yaml::{self, Mapping, Value};
use regex::Regex;

use super::testindex;
use crate::model::{CheckResult, Finding, Status};
use crate::pat::{fancy, full, re};
use crate::{proc, pyfs, text, yv};

pub(crate) const NAME: &str = "quality";
pub(crate) const PAGE: &str = "docs/quality.md";
const OPT_IN: &str = "quality-requirements";
const START: &str = "<!-- quality-index:start";
const END: &str = "<!-- quality-index:end -->";
const MANUAL_MAX_DAYS: i64 = 180;
const ATTRIBUTES: [&str; 11] = [
    "Functional suitability",
    "Performance efficiency",
    "Compatibility",
    "Interaction capability",
    "Usability",
    "Reliability",
    "Security",
    "Maintainability",
    "Flexibility",
    "Portability",
    "Safety",
];
const STATUSES: [&str; 4] = ["enforced", "measured", "target", "gap"];
const KINDS: [&str; 5] = ["gate", "test", "conformance", "manual", "none"];
const ENFORCING: [&str; 3] = ["gate", "test", "conformance"];
const REQUIRED: [&str; 6] = ["id", "attribute", "statement", "check", "status", "source"];

static ENTRY: LazyLock<Regex> = LazyLock::new(|| full(r"(QA-[0-9]+):\s*(.+)"));
static ID: LazyLock<Regex> = LazyLock::new(|| re(r"\bQA-[0-9]+\b"));
static ITEM: LazyLock<Regex> = LazyLock::new(|| full(r"B-\d{6}-[a-z0-9-]+"));
static DECISION: LazyLock<Regex> = LazyLock::new(|| full(r"D-\d{6}-[a-z0-9-]+"));
static REQUEST: LazyLock<Regex> = LazyLock::new(|| full(r"R-\d{10}-[0-9a-f]+"));
static RECIPE: LazyLock<Fancy> =
    LazyLock::new(|| fancy(r"^@?([A-Za-z_][\w-]*)(?:\s+[^:]*)?:(?!=)"));
static HOOK: LazyLock<Regex> = LazyLock::new(|| re(r#"(?m)^\s*-\s+id:\s*['"]?([\w.-]+)"#));
static CONFORMANCE: LazyLock<Regex> =
    LazyLock::new(|| re(r"(?im)^\s*(?:[-*]\s*)?Conformance:\s*(.+)$"));

fn read(path: &Path) -> String {
    pyfs::read_text(path).unwrap_or_default()
}

fn conformance(root: &Path) -> HashSet<String> {
    let mut ids = HashSet::new();
    for name in ["AGENTS.md", "CLAUDE.md"] {
        let content = read(&root.join(name));
        for caps in CONFORMANCE.captures_iter(&content) {
            if let Some(matched) = caps.get(1) {
                for part in matched.as_str().split(',') {
                    let trimmed = py::strip(part);
                    if !trimmed.is_empty() {
                        ids.insert(trimmed.to_owned());
                    }
                }
            }
        }
    }
    ids
}

fn opted_in(root: &Path) -> bool {
    if root.join(PAGE).is_file() || conformance(root).contains(OPT_IN) {
        return true;
    }
    let Ok(Value::Map(data)) = yaml::load(&read(&root.join("dossier.yaml"))) else {
        return false;
    };
    let Some(parts) = yv::map(data.get("parts")) else {
        return false;
    };
    for (_, part) in yv::pairs(parts) {
        if let Some(entry) = part.as_map()
            && let Some(present) = entry.get("present").and_then(Value::as_seq)
            && present
                .iter()
                .any(|item| yv::text(Some(item)) == Some(PAGE))
        {
            return true;
        }
    }
    false
}

fn finding(rule: &str, rid: &str, message: impl Into<String>) -> Finding {
    Finding {
        rule: rule.to_owned(),
        part: format!("{PAGE}#{rid}"),
        message: format!("{rid}: {}", message.into()),
    }
}

fn page_finding(rule: &str, message: impl Into<String>) -> Finding {
    Finding {
        rule: rule.to_owned(),
        part: PAGE.to_owned(),
        message: message.into(),
    }
}

fn inside(root: &Path, name: &str) -> Option<PathBuf> {
    if name.is_empty() {
        return None;
    }
    let path = pyfs::resolve(&root.join(name));
    let root_res = pyfs::resolve(root);
    (path.starts_with(&root_res) && path.is_file()).then_some(path)
}

fn step<'a>(node: &'a Value, key: &str) -> Option<&'a Value> {
    if let Some(mapping) = node.as_map() {
        return mapping.get(key);
    }
    for item in node.as_seq()? {
        if let Some(entry) = item.as_map()
            && yv::text(entry.get("name")) == Some(key)
        {
            return Some(item);
        }
    }
    None
}

fn pointer_ok(root: &Path, pointer: &str) -> bool {
    let trimmed = py::strip(pointer);
    let (name, dotted) = match trimmed.split_once('#') {
        Some((name, dotted)) => (name, dotted),
        None => (trimmed, ""),
    };
    let Some(path) = inside(root, name) else {
        return false;
    };
    if dotted.is_empty() {
        return true;
    }
    let Ok(parsed) = yaml::load(&read(&path)) else {
        return false;
    };
    let mut node = Some(&parsed);
    for key in dotted.split('.') {
        node = node.and_then(|current| step(current, key));
    }
    node.is_some_and(|value| !matches!(value, Value::Null))
}

fn recipes(root: &Path) -> HashSet<String> {
    let mut files = vec![root.join("justfile")];
    files.extend(pyfs::glob_suffix(&root.join("just"), ".just"));
    let mut found = HashSet::new();
    for file in files {
        let content = read(&file);
        for line in py::splitlines(&content) {
            if let Ok(Some(caps)) = RECIPE.captures(line)
                && let Some(matched) = caps.get(1)
            {
                found.insert(matched.as_str().to_owned());
            }
        }
    }
    found
}

fn test_ref_ok(root: &Path, reference: &str) -> bool {
    let (name, test) = match reference.split_once(": ") {
        Some((name, test)) => (Some(name), test),
        None => (None, reference),
    };
    let path = name.and_then(|n| inside(root, py::strip(n)));
    let Some(path) = path else {
        return testindex::names(root).0.contains(reference);
    };
    let content = read(&path);
    if pyfs::suffix(&path) == ".sh" {
        return testindex::scan_shell(&content).0.contains(py::strip(test));
    }
    let in_tests_dir = path
        .components()
        .any(|component| component.as_os_str() == "tests");
    let (live, skipped) =
        testindex::scan_defs(&content, pyfs::suffix(&path) == ".rs" && !in_tests_dir);
    let (cases, skipped_cases) = testindex::scan_cases(&content);
    let wanted = py::strip(test);
    (live.contains(wanted) || cases.contains(wanted))
        && !skipped.contains(wanted)
        && !skipped_cases.contains(wanted)
}

fn ref_ok(root: &Path, kind: &str, reference: &str) -> bool {
    if inside(root, reference).is_some() {
        return true;
    }
    if kind == "test" {
        return test_ref_ok(root, reference);
    }
    if kind == "conformance" {
        return conformance(root).contains(reference);
    }
    let pre_commit = read(&root.join(".pre-commit-config.yaml"));
    let hooks_match = HOOK
        .captures_iter(&pre_commit)
        .filter_map(|caps| caps.get(1).map(|m| m.as_str()))
        .any(|id| id == reference);
    hooks_match || recipes(root).contains(reference)
}

fn existed(root: &Path, path: &str) -> Option<bool> {
    let git = proc::which("git")?;
    let args = [
        "-C".to_owned(),
        pyfs::show(root),
        "log".to_owned(),
        "-1".to_owned(),
        "--format=%H".to_owned(),
        "--".to_owned(),
        path.to_owned(),
    ];
    let done = proc::run(&git, &args, root, Duration::from_secs(30))
        .ok()
        .flatten()?;
    (done.code == 0).then(|| !py::strip(&done.stdout).is_empty())
}

fn gap_problems(root: &Path, rid: &str, data: &Mapping) -> Vec<Finding> {
    let items = data
        .get("items")
        .and_then(Value::as_seq)
        .filter(|list| !list.is_empty());
    let Some(items) = items else {
        return vec![finding(
            "gap-items",
            rid,
            "status gap needs an `items:` entry",
        )];
    };
    let mut problems = Vec::new();
    for item in items {
        let Some(item_str) = yv::text(Some(item)).filter(|s| ITEM.is_match(s)) else {
            problems.push(finding(
                "gap-items",
                rid,
                format!("item {} is not a B-YYMMDD-slug id", item.py_repr()),
            ));
            continue;
        };
        let path = format!("docs/backlog/{item_str}.md");
        if inside(root, &path).is_none() && !existed(root, &path).unwrap_or(false) {
            problems.push(finding(
                "gap-items",
                rid,
                format!("item {item_str} is not in docs/backlog/ and never was"),
            ));
        }
    }
    problems
}

fn source_ok(root: &Path, source: &str) -> bool {
    if REQUEST.is_match(source) {
        return true;
    }
    if DECISION.is_match(source) {
        return inside(root, &format!("docs/decisions/{source}.md")).is_some();
    }
    if let Some((name, line)) = source.rsplit_once(':')
        && !line.is_empty()
        && line.bytes().all(|b| b.is_ascii_digit())
    {
        let Some(path) = inside(root, name) else {
            return false;
        };
        let Ok(line_num) = line.parse::<usize>() else {
            return false;
        };
        let total = py::splitlines(&read(&path)).len();
        return line_num > 0 && line_num <= total;
    }
    let file_part = source.split('#').next().unwrap_or_default();
    inside(root, file_part).is_some()
}

fn link_problems(root: &Path, rid: &str, data: &Mapping) -> Vec<Finding> {
    let mut problems = Vec::new();
    if let Some(source) = data.get("source")
        && yv::text(Some(source)).is_none_or(|s| !source_ok(root, s))
    {
        problems.push(finding(
            "link",
            rid,
            format!("source {} does not resolve", source.py_repr()),
        ));
    }
    let page = read(&root.join("docs").join("user-stories.md"));
    let known: HashSet<String> = py::splitlines(&page)
        .into_iter()
        .filter_map(text::heading)
        .filter_map(|(_, title)| title.split(':').next().map(str::to_owned))
        .collect();
    for key in ["stories", "decisions"] {
        if let Some(val) = data.get(key)
            && !matches!(val, Value::Null | Value::Seq(_))
        {
            problems.push(finding(
                "link",
                rid,
                format!("{key} must be a list, got {}", val.py_repr()),
            ));
        }
    }
    if let Some(stories) = data.get("stories").and_then(Value::as_seq) {
        for story in stories {
            if yv::text(Some(story)).is_none_or(|s| !known.contains(s)) {
                problems.push(finding(
                    "link",
                    rid,
                    format!("story {} is not in docs/user-stories.md", story.py_repr()),
                ));
            }
        }
    }
    if let Some(decisions) = data.get("decisions").and_then(Value::as_seq) {
        for decision in decisions {
            if yv::text(Some(decision))
                .is_none_or(|d| inside(root, &format!("docs/decisions/{d}.md")).is_none())
            {
                problems.push(finding(
                    "link",
                    rid,
                    format!("decision {} is not in docs/decisions/", decision.py_repr()),
                ));
            }
        }
    }
    problems
}

fn measure_problems(root: &Path, rid: &str, data: &Mapping) -> Vec<Finding> {
    let measure = data.get("measure");
    let pointers = data.get("measure_from");
    if measure.is_none_or(|m| !m.truthy()) && pointers.is_none_or(|p| !p.truthy()) {
        return vec![finding("measure", rid, "no measure and no measure_from")];
    }
    let mut problems = Vec::new();
    if let Some(text) = yv::text(measure)
        && text.to_lowercase().contains("not measured")
        && yv::text(data.get("status")) != Some("gap")
    {
        problems.push(finding("measure", rid, "\"not measured\" needs status gap"));
    }
    match pointers {
        Some(Value::Str(text)) => {
            for pointer in text.split(',') {
                if !pointer_ok(root, pointer) {
                    problems.push(finding(
                        "measure-from",
                        rid,
                        format!("measure_from {} does not resolve", py::strip(pointer)),
                    ));
                }
            }
        }
        Some(Value::Null) | None => {}
        Some(_) => {
            problems.push(finding(
                "measure-from",
                rid,
                "measure_from must be a string",
            ));
        }
    }
    problems
}

fn check_problems(root: &Path, rid: &str, data: &Mapping) -> Vec<Finding> {
    let check_map = yv::map(data.get("check"));
    let kind_val = check_map.and_then(|map| map.get("kind"));
    let Some(kind) = yv::text(kind_val).filter(|k| KINDS.contains(k)) else {
        let repr = kind_val.map_or_else(|| "None".to_owned(), Value::py_repr);
        return vec![finding(
            "check-kind",
            rid,
            format!("check.kind {repr} not in {}", KINDS.join(", ")),
        )];
    };
    let mut problems = Vec::new();
    let ref_val = check_map.and_then(|map| map.get("ref"));
    if yv::text(data.get("status")) == Some("enforced") {
        if !ENFORCING.contains(&kind) {
            problems.push(finding(
                "enforced",
                rid,
                format!("enforced needs kind {}, got {kind}", ENFORCING.join(", ")),
            ));
        } else if yv::text(ref_val).is_none_or(|r| !ref_ok(root, kind, r)) {
            let repr = ref_val.map_or_else(|| "None".to_owned(), Value::py_repr);
            problems.push(finding(
                "enforced-ref",
                rid,
                format!("check.ref {repr} does not resolve"),
            ));
        }
    }
    if kind == "manual" {
        let last = yv::py_str_or(data.get("last"), "");
        let max_date = text::DATE
            .captures_iter(&last)
            .filter_map(|caps| caps.get(1).and_then(|m| text::parse_date(m.as_str())))
            .max();
        let fresh = max_date.is_some_and(|date| {
            (0..=MANUAL_MAX_DAYS).contains(&(text::Date::today().days() - date.days()))
        });
        if !fresh {
            problems.push(finding(
                "manual-age",
                rid,
                format!("manual check needs `last:` within the past {MANUAL_MAX_DAYS} days"),
            ));
        }
    }
    problems
}

fn load_block(body: &str) -> std::result::Result<Mapping, String> {
    let lines = py::splitlines(body);
    let blocks = text::yaml_blocks(&lines);
    if blocks.len() != 1 {
        return Err(format!("{} yaml blocks, want 1", blocks.len()));
    }
    let Ok(parsed) = yaml::load(&blocks[0]) else {
        return Err("yaml block does not parse".to_owned());
    };
    parsed
        .as_map()
        .cloned()
        .ok_or_else(|| "yaml block is not a mapping".to_owned())
}

fn entry_problems(root: &Path, rid: &str, body: &str) -> Vec<Finding> {
    let data = match load_block(body) {
        Ok(map) => map,
        Err(reason) => return vec![finding("yaml", rid, reason)],
    };
    let mut problems: Vec<Finding> = REQUIRED
        .iter()
        .filter(|key| !data.contains(key))
        .map(|key| finding("key-missing", rid, format!("no {key}")))
        .collect();
    if yv::text(data.get("id")) != Some(rid) {
        let repr = data
            .get("id")
            .map_or_else(|| "None".to_owned(), Value::py_repr);
        problems.push(finding(
            "id-mismatch",
            rid,
            format!("block id {repr} differs from the heading"),
        ));
    }
    let attr_val = data.get("attribute");
    if yv::text(attr_val).is_none_or(|attr| !ATTRIBUTES.contains(&attr)) {
        let repr = attr_val.map_or_else(|| "None".to_owned(), Value::py_repr);
        problems.push(finding(
            "attribute",
            rid,
            format!("attribute {repr} is not ISO/IEC 25010"),
        ));
    }
    let status_val = data.get("status");
    if yv::text(status_val).is_none_or(|status| !STATUSES.contains(&status)) {
        let repr = status_val.map_or_else(|| "None".to_owned(), Value::py_repr);
        problems.push(finding(
            "status",
            rid,
            format!("status {repr} not in {}", STATUSES.join(", ")),
        ));
    }
    if yv::text(status_val) == Some("gap") {
        problems.extend(gap_problems(root, rid, &data));
    }
    problems.extend(measure_problems(root, rid, &data));
    problems.extend(check_problems(root, rid, &data));
    problems.extend(link_problems(root, rid, &data));
    problems
}

fn cell(value: Option<&Value>) -> String {
    let text = match value {
        Some(v) if v.truthy() => v.py_str(),
        _ => String::new(),
    };
    cell_str(&text)
}

fn cell_str(text: &str) -> String {
    py::strip(&text.replace('|', "\\|").replace('\n', " ")).to_owned()
}

fn render(entries: &[(String, String, String)]) -> String {
    let mut rows = vec![
        "| Id | Attribute | Requirement | Check | Status |".to_owned(),
        "| --- | --- | --- | --- | --- |".to_owned(),
    ];
    for (rid, title, body) in entries {
        let data = load_block(body).unwrap_or_default();
        let check_map = yv::map(data.get("check"));
        let ref_val = check_map.and_then(|map| map.get("ref"));
        let kind_cell = cell(check_map.and_then(|map| map.get("kind")));
        let how = if ref_val.is_some_and(Value::truthy) {
            format!("{kind_cell} `{}`", cell(ref_val))
        } else {
            kind_cell
        };
        let attr = cell(data.get("attribute"));
        let req = cell_str(title);
        let status = cell(data.get("status"));
        rows.push(format!("| {rid} | {attr} | {req} | {how} | {status} |"));
    }
    rows.join("\n")
}

fn entries(content: &str) -> Vec<(String, String, String)> {
    text::sections(content, 2)
        .into_iter()
        .filter_map(|(title, body)| {
            let caps = ENTRY.captures(&title)?;
            let rid = caps.get(1)?.as_str().to_owned();
            let req = caps.get(2)?.as_str().to_owned();
            Some((rid, req, body))
        })
        .collect()
}

fn markers(content: &str) -> Option<(usize, usize)> {
    let mut fence = text::Fence::default();
    let mut offset = 0;
    let mut start: Option<usize> = None;
    for line in content.split_inclusive('\n') {
        if !fence.contains(line) {
            if start.is_none() && line.trim_start_matches(py::is_space).starts_with(START) {
                start = Some(offset);
            } else if let Some(s) = start
                && py::strip(line) == END
            {
                let closed = s + content.get(s..)?.find("-->")?;
                return (closed < offset).then(|| {
                    let end_offset = offset + line.find(END).unwrap_or(0);
                    (closed + "-->".len(), end_offset)
                });
            }
        }
        offset += line.len();
    }
    None
}

fn retired_and_index_problems(
    content: &str,
    sections: &[(String, String)],
    found_entries: &[(String, String, String)],
    counts: &BTreeMap<&str, usize>,
) -> Vec<Finding> {
    let mut problems = Vec::new();
    let mut retired = BTreeSet::new();
    for (title, body) in sections {
        if title == "Retired" {
            for line in py::splitlines(body) {
                if let Some(matched) = ID.find(line) {
                    retired.insert(matched.as_str().to_owned());
                }
            }
        }
    }
    for rid in retired {
        if counts.contains_key(rid.as_str()) {
            problems.push(finding(
                "retired-reused",
                &rid,
                format!("{rid} is retired but used again"),
            ));
        }
    }
    match markers(content) {
        None => problems.push(page_finding(
            "index",
            "no quality-index markers; add them and run `dossier quality --write`",
        )),
        Some((start, end))
            if content.get(start..end).map(py::strip) != Some(render(found_entries).as_str()) =>
        {
            problems.push(page_finding(
                "index",
                "index is out of date; run `dossier quality --write`",
            ));
        }
        Some(_) => {}
    }
    problems
}

pub(crate) fn fixed(root: &Path, text: &str) -> String {
    let Some((start, end)) = markers(text) else {
        return text.to_owned();
    };
    let found_entries = entries(text);
    if !opted_in(root) || found_entries.is_empty() {
        return text.to_owned();
    }
    if found_entries
        .iter()
        .any(|(_, _, body)| load_block(body).is_err())
    {
        return text.to_owned();
    }
    let rendered = render(&found_entries);
    if text.get(start..end).map(py::strip) == Some(rendered.as_str()) {
        return text.to_owned();
    }
    let before = text.get(..start).unwrap_or_default();
    let after = text.get(end..).unwrap_or_default();
    format!("{before}\n\n{rendered}\n\n{after}")
}

pub(crate) fn check(root: &Path) -> CheckResult {
    if !opted_in(root) {
        return CheckResult::not_applicable(NAME, format!("not opted in (no {PAGE})"));
    }
    let page = root.join(PAGE);
    if !page.is_file() {
        return CheckResult::fail(NAME, format!("{PAGE} not found, but the repo opted in"));
    }
    let content = read(&page);
    if content.is_empty() {
        return CheckResult::unknown(NAME, format!("{PAGE} is empty or cannot be read"));
    }
    let found_entries = entries(&content);
    if found_entries.is_empty() {
        return CheckResult::fail(NAME, format!("{PAGE} has no `## QA-n: <title>` entries"));
    }
    let sections = text::sections(&content, 2);
    let mut problems: Vec<Finding> = sections
        .iter()
        .filter(|(title, _)| title.starts_with("QA") && !ENTRY.is_match(title))
        .map(|(title, _)| {
            page_finding(
                "heading",
                format!("heading '{title}' is not `QA-n: <title>`"),
            )
        })
        .collect();
    let mut counts: BTreeMap<&str, usize> = BTreeMap::new();
    for (rid, _, _) in &found_entries {
        *counts.entry(rid.as_str()).or_insert(0) += 1;
    }
    for (rid, count) in &counts {
        if *count > 1 {
            problems.push(finding("duplicate", rid, "id used twice"));
        }
    }
    for (rid, _, body) in &found_entries {
        problems.extend(entry_problems(root, rid, body));
    }
    problems.extend(retired_and_index_problems(
        &content,
        &sections,
        &found_entries,
        &counts,
    ));
    if !problems.is_empty() {
        let message = format!(
            "{} problem(s): {}",
            problems.len(),
            problems
                .iter()
                .map(|p| p.message.as_str())
                .collect::<Vec<_>>()
                .join("; ")
        );
        return CheckResult {
            check: NAME.to_owned(),
            status: Status::Fail,
            message,
            findings: problems,
        };
    }
    CheckResult::ok(
        NAME,
        format!(
            "{} requirement(s) valid, index current",
            found_entries.len()
        ),
    )
}

pub(crate) fn write(root: &Path) -> std::result::Result<bool, String> {
    let page = root.join(PAGE);
    let text = read(&page);
    let Some((start, end)) = markers(&text) else {
        return Err(format!("{PAGE} has no `{START} -->` and `{END}` markers"));
    };
    let found_entries = entries(&text);
    let rendered = render(&found_entries);
    let before = text.get(..start).unwrap_or_default();
    let after = text.get(end..).unwrap_or_default();
    let updated = format!("{before}\n\n{rendered}\n\n{after}");
    if updated == text {
        return Ok(false);
    }
    if let Some(reason) = pyfs::unsafe_target(root, &page) {
        return Err(reason);
    }
    std::fs::write(&page, &updated).map_err(|e| e.to_string())?;
    Ok(true)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn index_markers_ignore_nested_examples() {
        let example = format!("````md\n```\n{START} -->\n{END}\n````\n");
        assert_eq!(markers(&example), None);
    }

    #[test]
    fn recipe_accepts_defaults_but_not_assignments() {
        assert!(RECIPE.is_match(r#"test target="all":"#).unwrap());
        assert!(!RECIPE.is_match(r#"test := "all""#).unwrap());
    }
}
