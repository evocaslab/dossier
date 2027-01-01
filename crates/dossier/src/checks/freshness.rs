//! `freshness`: dated review lines in the dossier are recent.

use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use needs_core::py;
use regex::Regex;

use crate::error::Result;
use crate::model::CheckResult;
use crate::pat::re;
use crate::text::Date;
use crate::{pyfs, text};

const NAME: &str = "freshness";
const REVIEW_DAYS: i64 = 90;
const CHECKED_DAYS: i64 = 180;

static REVIEWED: LazyLock<Regex> =
    LazyLock::new(|| re(r"Reviewed against the code on (\d{4}-\d{2}-\d{2})"));

fn files(root: &Path) -> Vec<PathBuf> {
    let mut found: Vec<PathBuf> = ["README.md", "WHY.md", "ARCHITECTURE.md"]
        .into_iter()
        .map(|name| root.join(name))
        .filter(|path| path.is_file())
        .collect();
    let docs = root.join("docs");
    if docs.is_dir() {
        found.extend(pyfs::rglob_md(&docs));
    }
    found
}

fn checked_on_dates(lines: &[String]) -> Vec<String> {
    let mut col: Option<usize> = None;
    let mut out = Vec::new();
    for line in lines {
        if !line.trim_start().starts_with('|') {
            if col.is_some() && !out.is_empty() {
                break;
            }
            col = None;
            continue;
        }
        let cells: Vec<&str> = py::strip(line)
            .trim_matches('|')
            .split('|')
            .map(py::strip)
            .collect();
        let Some(index) = col else {
            col = cells.iter().position(|c| c.to_lowercase() == "checked on");
            continue;
        };
        if let Some(cell) = cells.get(index) {
            out.extend(text::DATE.find_iter(cell).map(|m| m.as_str().to_owned()));
        }
    }
    out
}

fn age_problem(where_at: &str, raw: &str, limit: i64, now: Date) -> Option<String> {
    let Some(date) = text::parse_date(raw) else {
        return Some(format!("{where_at}: {raw} is not a date"));
    };
    if date > now {
        return Some(format!("{where_at}: {raw} is in the future"));
    }
    let age = now.days() - date.days();
    (age > limit).then(|| format!("{where_at}: {raw} is {age} days old (limit {limit})"))
}

pub(super) fn check(root: &Path) -> Result<CheckResult> {
    let now = Date::today();
    let mut problems = Vec::new();
    let mut seen = 0_usize;
    for path in files(root) {
        let content = pyfs::read_text(&path)?;
        let name = text::rel(root, &path);
        let lines = text::strip_fences(&content);
        for caps in REVIEWED.captures_iter(&lines.join("\n")) {
            if let Some(found) = caps.get(1).map(|m| m.as_str()) {
                seen += 1;
                if let Some(problem) =
                    age_problem(&format!("{name} reviewed"), found, REVIEW_DAYS, now)
                {
                    problems.push(problem);
                }
            }
        }
        if pyfs::name(&path) == "WHY.md" {
            for found in checked_on_dates(&lines) {
                seen += 1;
                if let Some(problem) =
                    age_problem(&format!("{name} checked on"), &found, CHECKED_DAYS, now)
                {
                    problems.push(problem);
                }
            }
        }
    }
    if seen == 0 {
        return Ok(CheckResult::unknown(
            NAME,
            "no 'Reviewed against the code on' or 'Checked on' dates found",
        ));
    }
    if !problems.is_empty() {
        return Ok(CheckResult::fail(
            NAME,
            format!("{} stale: {}", problems.len(), problems.join("; ")),
        ));
    }
    Ok(CheckResult::ok(
        NAME,
        format!("{seen} dated line(s) are recent"),
    ))
}
