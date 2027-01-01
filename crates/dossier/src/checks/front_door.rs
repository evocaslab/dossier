//! `front-door`: what the README must answer for a reader who sees the repo first.

use std::path::Path;
use std::sync::LazyLock;

use fancy_regex::Regex as Fancy;
use needs_core::py;
use regex::Regex;

use crate::config::{self, Dossier, RECOVERY};
use crate::error::Result;
use crate::model::CheckResult;
use crate::pat::{fancy, re};
use crate::{pyfs, text};

const NAME: &str = "front-door";
const FIRST_SCREEN_LINES: usize = 40;
const MIN_PROSE_WORDS: usize = 5;

const PAGES: [(&str, &str); 4] = [
    ("reasoning", "WHY.md"),
    ("design", "ARCHITECTURE.md"),
    ("trust", "SECURITY.md"),
    ("help", "CONTRIBUTING.md"),
];
const PUBLIC_ONLY: [&str; 2] = ["trust", "help"];
const OWN_PATHS: [&str; 2] = ["reasoning", "design"];

static INSTALL: LazyLock<Regex> = LazyLock::new(|| {
    re(r"(?i)^(?:install(?:ation|ing| and use)?|setup|getting started|quick ?start)\b")
});
static USAGE: LazyLock<Fancy> = LazyLock::new(|| {
    fancy(
        r"(?i)^(?:quick ?start|usage|use(?! with)|examples?|getting started|how to use|install and use)\b",
    )
});
// The internal profile asks for one copy-paste block that runs the thing; installing alone is not running.
static RUN: LazyLock<Fancy> = LazyLock::new(|| {
    fancy(
        r"(?i)^(?:quick ?start|run(?:ning)?|usage|use(?! with)|getting started|how to (?:use|run)|install and use)\b",
    )
});
// A status line whose word MATURITY does not know, told apart from no line at all.
static STATUS_LINE: LazyLock<Regex> =
    LazyLock::new(|| re(r"(?i)^\W*(?:status|maturity|stability)\W*:"));
static MATURITY: LazyLock<Regex> = LazyLock::new(|| {
    re(concat!(
        r"(?i)^\W*(?:status|maturity|stability)\b.*\b(?:",
        "stable|beta|alpha|experimental|active|maintained|unmaintained|wip|in use|in development|concept|",
        "suspended|inactive|abandoned|unsupported|archived",
        r")\b|repostatus\.org/badges/",
    ))
});

fn basics(content: &str) -> Option<String> {
    let lines = text::strip_fences(content);
    let first: Vec<&str> = lines
        .iter()
        .take(FIRST_SCREEN_LINES)
        .map(String::as_str)
        .collect();
    if !first.iter().any(|line| line.starts_with("# ")) {
        return Some(format!(
            "no `# ` title in the first {FIRST_SCREEN_LINES} lines of README.md"
        ));
    }
    let has_prose = first.iter().any(|line| {
        !py::strip(line).is_empty()
            && !line
                .trim_start()
                .starts_with(['#', '|', '[', '!', '<', '>'])
            && py::split_words(line).count() >= MIN_PROSE_WORDS
    });
    if !has_prose {
        return Some(
            "the first screen of README.md has no sentence saying what the repo is".to_owned(),
        );
    }
    None
}

fn has_section(content: &str, matches_title: impl Fn(&str) -> bool) -> bool {
    [2, 3].into_iter().any(|level| {
        text::sections(content, level)
            .into_iter()
            .any(|(heading, body)| {
                matches_title(py::strip(&heading))
                    && py::splitlines(&body).into_iter().any(text::is_fence)
            })
    })
}

fn target_path(target: &str) -> &str {
    let path = target
        .split(['#', '?'])
        .next()
        .unwrap_or_default()
        .trim_end_matches('/');
    path.strip_prefix("./").unwrap_or(path)
}

fn links_to(target: &str, page: &str) -> bool {
    let path = text::unquote(target_path(target)).to_lowercase();
    let wanted = page.trim_end_matches('/');
    let wanted = wanted.strip_prefix("./").unwrap_or(wanted).to_lowercase();
    if page == "SECURITY.md" && path.ends_with("/security/policy") {
        return true;
    }
    path == wanted || path.ends_with(&format!("/{wanted}"))
}

fn has_target(root: &Path, found: &[String]) -> bool {
    found.iter().any(|t| {
        t.contains("://")
            || root
                .join(text::unquote(target_path(t)).trim_start_matches('/'))
                .exists()
    })
}

fn missing_recovery(root: &Path, targets: &[String], doc: &Dossier) -> Vec<String> {
    let Some(part) = doc.part(RECOVERY) else {
        return Vec::new();
    };
    if !part.exempt.is_empty() {
        return Vec::new();
    }
    let pages: Vec<&str> = part
        .present
        .iter()
        .map(String::as_str)
        .filter(|p| *p != "README.md")
        .collect();
    let found: Vec<String> = targets
        .iter()
        .filter(|t| pages.iter().any(|p| links_to(t, p)))
        .cloned()
        .collect();
    if found.is_empty() {
        return vec![format!(
            "no link to a recovery page (part '{RECOVERY}': runbook, backup)"
        )];
    }
    if !has_target(root, &found) {
        return vec!["the link to the recovery page has no target in the repo".to_owned()];
    }
    Vec::new()
}

fn missing_links(root: &Path, content: &str, doc: &Dossier) -> Vec<String> {
    let targets: Vec<String> = text::strip_fences(content)
        .into_iter()
        .flat_map(|line| text::link_targets(&line))
        .collect();
    let mut problems = Vec::new();
    for (part_name, page) in PAGES {
        let Some(part) = doc.part(part_name) else {
            continue;
        };
        if !part.exempt.is_empty() || (doc.internal() && PUBLIC_ONLY.contains(&part_name)) {
            continue;
        }
        let mut pages = vec![page];
        if OWN_PATHS.contains(&part_name) {
            pages.extend(
                part.present
                    .iter()
                    .map(String::as_str)
                    .filter(|p| *p != "README.md"),
            );
        }
        let found: Vec<String> = targets
            .iter()
            .filter(|t| pages.iter().any(|p| links_to(t, p)))
            .cloned()
            .collect();
        if found.is_empty() {
            problems.push(format!("no link to {page} (part '{part_name}')"));
        } else if !has_target(root, &found) {
            problems.push(format!("the link to {page} has no target in the repo"));
        }
    }
    if doc.internal() {
        problems.extend(missing_recovery(root, &targets, doc));
    }
    problems
}

fn missing_sections(content: &str, doc: &Dossier) -> Vec<String> {
    if doc.internal() {
        if has_section(content, |h| RUN.is_match(h).unwrap_or(false)) {
            return Vec::new();
        }
        return vec![
            "no run section with a code block (`## Quick start`, `## Run` or `## Usage`)"
                .to_owned(),
        ];
    }
    let mut problems = Vec::new();
    if !has_section(content, |h| INSTALL.is_match(h)) {
        problems.push(
            "no install section with a code block (`## Install` or `## Quick start`)".to_owned(),
        );
    }
    if !has_section(content, |h| USAGE.is_match(h).unwrap_or(false)) {
        problems
            .push("no usage section with a code block (`## Quick start` or `## Usage`)".to_owned());
    }
    problems
}

pub(super) fn check(root: &Path) -> Result<CheckResult> {
    let readme = root.join("README.md");
    if !readme.is_file() {
        return Ok(CheckResult::fail(NAME, "README.md not found"));
    }
    let content = pyfs::read_text(&readme)?;
    if let Some(problem) = basics(&content) {
        return Ok(CheckResult::fail(NAME, problem));
    }
    let Ok(doc) = config::load(root) else {
        // The `dossier` check reports a missing or broken file.
        return Ok(CheckResult::ok(
            NAME,
            "README.md has a title and an opening sentence",
        ));
    };
    let mut problems = missing_sections(&content, &doc);
    let lines = text::strip_fences(&content);
    if !lines.iter().any(|line| MATURITY.is_match(line)) {
        problems.push(
            if lines.iter().any(|line| STATUS_LINE.is_match(line)) {
                "the maturity line has no known word (`stable`, `beta`, `experimental`, `in development`, ...)"
            } else {
                "no maturity line (`Status: stable`, `beta`, `experimental`, ...)"
            }
            .to_owned(),
        );
    }
    problems.extend(missing_links(root, &content, &doc));
    if !problems.is_empty() {
        return Ok(CheckResult::fail(
            NAME,
            format!("README.md: {}", problems.join("; ")),
        ));
    }
    Ok(CheckResult::ok(
        NAME,
        if doc.internal() {
            "README.md says what it is, how to run it, its maturity and where to read on"
        } else {
            "README.md says what it is, how to install and use it, its maturity and where to read on"
        },
    ))
}
