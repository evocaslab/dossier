//! `decisions`: the records in `docs/decisions/` follow the fixed format.

use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use needs_core::py;
use needs_core::yaml::{Mapping, Value};
use regex::Regex;

use crate::error::Result;
use crate::model::CheckResult;
use crate::pat::full;
use crate::{config, pyfs, text};

const NAME: &str = "decisions";
const DIR: &str = "docs/decisions";
const STATUSES: [&str; 5] = [
    "proposed",
    "accepted",
    "rejected",
    "deprecated",
    "superseded",
];
const SECTIONS: [&str; 4] = ["Context", "Considered options", "Decision", "Consequences"];
const MIN_OPTIONS: usize = 2;

static ID: LazyLock<Regex> =
    LazyLock::new(|| full(r"D-\d{6}-[a-z0-9][a-z0-9-]*|\d{4}-[a-z0-9][a-z0-9-]*"));

/// Record files, the generated README left out.
fn records(root: &Path) -> Vec<PathBuf> {
    pyfs::glob_suffix(&root.join(DIR), ".md")
        .into_iter()
        .filter(|p| pyfs::name(p).to_lowercase() != "readme.md")
        .collect()
}

fn repr(value: Option<&Value>) -> String {
    value.map_or_else(|| "None".to_owned(), Value::py_repr)
}

/// Table rows, the header and separator lines not counted.
fn table_rows(body: &str) -> usize {
    py::splitlines(body)
        .into_iter()
        .filter(|line| line.trim_start().starts_with('|'))
        .count()
        .saturating_sub(2)
}

fn check_meta(meta: &Mapping, path: &Path, ids: &[String], problems: &mut Vec<String>) {
    let rid = meta.get("id");
    match rid {
        Some(Value::Str(id)) if ID.is_match(id) => {
            if *id != pyfs::stem(path) {
                problems.push(format!("id {id} differs from the file name"));
            }
        }
        _ => problems.push(format!("id {} is not D-YYMMDD-<slug>", repr(rid))),
    }
    let status = text_of(meta.get("status"));
    if !status.is_some_and(|s| STATUSES.contains(&s)) {
        problems.push(format!(
            "status {} not in {}",
            repr(meta.get("status")),
            STATUSES.join(", ")
        ));
    }
    let date = meta.get("date");
    let written = date.map_or_else(|| "None".to_owned(), Value::py_str);
    if text::parse_date(&written).is_none() {
        problems.push(format!("date {} is not YYYY-MM-DD", repr(date)));
    }
    if status == Some("superseded") {
        match meta.get("superseded_by").filter(|by| by.truthy()) {
            None => problems.push("superseded without superseded_by".to_owned()),
            Some(by) if !ids.contains(&by.py_str()) => {
                problems.push(format!("superseded_by {} is not a record", by.py_str()));
            }
            Some(_) => {}
        }
    }
}

fn text_of(value: Option<&Value>) -> Option<&str> {
    crate::yv::text(value)
}

fn check_record(path: &Path, ids: &[String]) -> Result<Vec<String>> {
    let (meta, body) = text::front_matter(&pyfs::read_text(path)?);
    let Some(meta) = meta else {
        return Ok(vec!["no YAML front matter".to_owned()]);
    };
    let mut problems = Vec::new();
    check_meta(&meta, path, ids, &mut problems);
    let found = text::sections(&body, 2);
    problems.extend(
        SECTIONS
            .iter()
            .filter(|s| !found.iter().any(|(title, _)| title == *s))
            .map(|s| format!("no '## {s}' section")),
    );
    // the last section of a name wins, as in a Python `dict`
    let options = found
        .iter()
        .rev()
        .find(|(title, _)| title == "Considered options");
    if options.is_some_and(|(_, body)| table_rows(body) < MIN_OPTIONS) {
        problems.push("Considered options table has fewer than 2 rows".to_owned());
    }
    Ok(problems)
}

pub(super) fn check(root: &Path) -> Result<CheckResult> {
    let files = records(root);
    if files.is_empty() {
        return Ok(if config::is_internal(root) {
            CheckResult::not_applicable(
                NAME,
                format!("no records in {DIR}/: optional in the internal profile"),
            )
        } else {
            CheckResult::unknown(NAME, format!("no records in {DIR}/"))
        });
    }
    let ids: Vec<String> = files.iter().map(|p| pyfs::stem(p)).collect();
    let mut broken = Vec::new();
    for path in &files {
        let problems = check_record(path, &ids)?;
        if !problems.is_empty() {
            broken.push(format!("{}: {}", pyfs::name(path), problems.join("; ")));
        }
    }
    Ok(if broken.is_empty() {
        CheckResult::ok(NAME, format!("{} record(s) follow the format", files.len()))
    } else {
        CheckResult::fail(
            NAME,
            format!(
                "{} of {} record(s) broken: {}",
                broken.len(),
                files.len(),
                broken.join(" | ")
            ),
        )
    })
}
