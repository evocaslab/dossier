//! `placeholders`: no page `dossier new` writes still holds a placeholder of its template.

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use fancy_regex::Regex as Fancy;
use needs_core::py;
use regex::Regex;

use crate::error::Result;
use crate::model::{CheckResult, Finding, Status};
use crate::pat::{fancy, full, re};
use crate::{pyfs, text};

const NAME: &str = "placeholders";
const STORIES: &str = "docs/user-stories.md";

const TEMPLATES_MD: [(&str, &str); 8] = [
    (
        include_str!("../../../../src/dossier/templates/WHY.md"),
        "WHY.md",
    ),
    (
        include_str!("../../../../src/dossier/templates/decision.md"),
        "docs/decisions/{id}.md",
    ),
    (
        include_str!("../../../../src/dossier/templates/ARCHITECTURE.md"),
        "ARCHITECTURE.md",
    ),
    (
        include_str!("../../../../src/dossier/templates/user-stories.md"),
        "docs/user-stories.md",
    ),
    (
        include_str!("../../../../src/dossier/templates/CHANGELOG.md"),
        "CHANGELOG.md",
    ),
    (
        include_str!("../../../../src/dossier/templates/SECURITY.md"),
        "SECURITY.md",
    ),
    (
        include_str!("../../../../src/dossier/templates/CONTRIBUTING.md"),
        "CONTRIBUTING.md",
    ),
    (
        include_str!("../../../../src/dossier/templates/AGENTS.md"),
        "AGENTS.md",
    ),
];

static TOKEN: LazyLock<Regex> = LazyLock::new(|| re(r"<[^<>\n]+>"));
static VARIABLE: LazyLock<Regex> = LazyLock::new(|| re(r"\$\{?[a-z_]+\}?"));
static ELLIPSIS: LazyLock<Fancy> =
    LazyLock::new(|| fancy(r"\|\s*\.\.\.\s*(?=\|)|^- (?:Good|Bad): \.\.\.\s*$"));
static WRAPPED: LazyLock<Fancy> =
    LazyLock::new(|| fancy(r"<(?:[^<>\n]|\n(?![ \t]*(?:\n|[-*+] |\d{1,9}[.)] |#|\|)))+>"));
static STORY_SPAN: LazyLock<Fancy> = LazyLock::new(|| fancy(r"(`+).+?\1|`"));
static COMMAND: LazyLock<Regex> = LazyLock::new(|| re(r"(\bcmd:.*)"));

static KNOWN: LazyLock<Regex> = LazyLock::new(|| {
    let mut found = BTreeSet::new();
    for (template, _) in TEMPLATES_MD {
        for m in TOKEN.find_iter(template) {
            found.insert(m.as_str().to_owned());
        }
    }
    let patterns: Vec<String> = found
        .iter()
        .map(|token| {
            let parts: Vec<String> = VARIABLE.split(token).map(regex::escape).collect();
            parts.join(r"[^<>\n]+?")
        })
        .collect();
    full(&patterns.join("|"))
});

fn pages(root: &Path) -> Vec<PathBuf> {
    let mut out = Vec::new();
    for (_, dest) in TEMPLATES_MD {
        if dest.contains("{id}") {
            let Some(folder) = root.join(dest).parent().map(Path::to_path_buf) else {
                continue;
            };
            out.extend(
                pyfs::glob_suffix(&folder, ".md")
                    .into_iter()
                    .filter(|p| pyfs::name(p).to_lowercase() != "readme.md"),
            );
        } else {
            let path = root.join(dest);
            if path.is_file() {
                out.push(path);
            }
        }
    }
    out
}

fn story_line(line: &str) -> String {
    let without_spans = STORY_SPAN.replace_all(line, "");
    COMMAND
        .replace_all(&without_spans, |caps: &regex::Captures<'_>| {
            caps.get(1)
                .map_or_else(String::new, |m| m.as_str().replace("<file>", ""))
        })
        .into_owned()
}

fn written(text: &str, yaml_is_data: bool) -> String {
    let outside = if yaml_is_data {
        text::outside_code(text, true, Some(&story_line))
    } else {
        text::outside_code(text, true, None)
    };
    text::strip_quoted(&outside)
}

fn left(text: &str, decision: bool) -> Vec<(usize, String)> {
    let mut found = Vec::new();
    for m in WRAPPED.find_iter(text).flatten() {
        let token = py::split_words(m.as_str()).collect::<Vec<_>>().join(" ");
        if KNOWN.is_match(&token) {
            let line_no = text
                .get(..m.start())
                .unwrap_or_default()
                .bytes()
                .filter(|&b| b == b'\n')
                .count()
                + 1;
            found.push((line_no, token));
        }
    }
    if decision {
        for (index, line) in text.split('\n').enumerate() {
            if ELLIPSIS.is_match(line).unwrap_or(false) {
                found.push((index + 1, "...".to_owned()));
            }
        }
    }
    found.sort_by_key(|(line_no, _)| *line_no);
    found
}

pub(super) fn check(root: &Path) -> Result<CheckResult> {
    let pages = pages(root);
    if pages.is_empty() {
        return Ok(CheckResult::unknown(
            NAME,
            "no page that `dossier new` writes exists",
        ));
    }
    let stories_path = root.join(STORIES);
    let decisions_dir = root.join("docs/decisions");
    let mut findings = Vec::new();
    let mut named = Vec::new();
    for page in &pages {
        let name = text::rel(root, page);
        let content = pyfs::read_text(page)?;
        let text = written(&content, page == &stories_path);
        let decision = page.parent() == Some(decisions_dir.as_path());
        for (number, token) in left(&text, decision) {
            named.push(format!("{name}:{number} {token}"));
            findings.push(Finding {
                rule: "left".to_owned(),
                part: name.clone(),
                message: format!("line {number}: {token}"),
            });
        }
    }
    if !named.is_empty() {
        let message = format!(
            "{} left, fill in or delete: {}",
            named.len(),
            named.join("; ")
        );
        return Ok(CheckResult {
            check: NAME.to_owned(),
            status: Status::Fail,
            message,
            findings,
        });
    }
    Ok(CheckResult::ok(
        NAME,
        format!("{} page(s) hold no template placeholder", pages.len()),
    ))
}
