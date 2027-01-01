//! Helpers shared by the checks: Markdown fences and headings, front matter, links, dates.

use std::path::Path;
use std::sync::LazyLock;

use fancy_regex::Regex as Fancy;
use needs_core::py;
use needs_core::yaml::{self, Mapping, Value};
use regex::Regex;

use crate::pat::{fancy, re};
use crate::{html_entities, pyfs};

static FENCE: LazyLock<Regex> = LazyLock::new(|| re(r"^\s*(`{3,}|~{3,})"));
static HEADING: LazyLock<Regex> = LazyLock::new(|| re(r"^(#{1,6})\s+(.*?)\s*#*\s*$"));
/// A `YYYY-MM-DD` shaped word.
pub static DATE: LazyLock<Regex> = LazyLock::new(|| re(r"\b(\d{4}-\d{2}-\d{2})\b"));
static LINK: LazyLock<Fancy> = LazyLock::new(|| {
    fancy(r#"(?<!!)\[(?:!\[[^\]]*\]\([^)]*\)|[^\]])*\]\(([^)\s]+)(?:\s+"[^"]*")?\)"#)
});
static IMAGE: LazyLock<Regex> = LazyLock::new(|| re(r#"!\[[^\]]*\]\(([^)\s]+)(?:\s+"[^"]*")?\)"#));
static REF_DEF: LazyLock<Regex> = LazyLock::new(|| re(r"^\s{0,3}\[[^\]]+\]:\s*<?([^\s>]+)>?"));
static HTML_ATTR: LazyLock<Regex> =
    LazyLock::new(|| re(r#"\b(?:href|src)\s*=\s*["']([^"']+)["']"#));
static SRCSET: LazyLock<Regex> = LazyLock::new(|| re(r#"\bsrcset\s*=\s*["']([^"']+)["']"#));
static FENCE_INFO: LazyLock<Regex> =
    LazyLock::new(|| re(r"^(?P<quote>(?:\s*>)*)\s*(?P<fence>`{3,}|~{3,})(?P<info>[^`]*)$"));
/// A line that starts a list item.
pub static LIST_ITEM: LazyLock<Regex> = LazyLock::new(|| re(r"^\s*(?:[-*+]|\d{1,9}[.)])\s"));
static QUOTED: LazyLock<Fancy> = LazyLock::new(|| {
    fancy(
        r"(?s)\\[\\<`]|<!--.*?-->|(?<!`)(`+)(?!`)(?:[^\n]|\n(?![ \t]*(?:\n|[-*+] |\d{1,9}[.)] |#|\|)))+?(?<!`)\1(?!`)",
    )
});

fn group(regex: &Regex, line: &str) -> Vec<String> {
    regex
        .captures_iter(line)
        .filter_map(|c| c.get(1).map(|m| m.as_str().to_owned()))
        .collect()
}

/// Inline Markdown link targets on one line (not images, reference definitions or HTML attributes).
#[must_use]
pub fn inline_links(line: &str) -> Vec<String> {
    LINK.captures_iter(line)
        .flatten()
        .filter_map(|c| c.get(1).map(|m| m.as_str().to_owned()))
        .collect()
}

/// Every link target on one line: inline and image links, reference definitions, HTML attributes.
#[must_use]
pub fn link_targets(line: &str) -> Vec<String> {
    let mut found = inline_links(line);
    found.extend(group(&IMAGE, line));
    found.extend(group(&REF_DEF, line));
    found.extend(group(&HTML_ATTR, line));
    for srcset in group(&SRCSET, line) {
        for item in srcset.split(',') {
            if !py::strip(item).is_empty()
                && let Some(first) = py::split_words(item).next()
            {
                found.push(first.to_owned());
            }
        }
    }
    found
}

/// `urllib.parse.unquote`: `%XX` escapes become bytes, read as UTF-8 with replacement.
#[must_use]
pub fn unquote(text: &str) -> String {
    let mut out = Vec::with_capacity(text.len());
    let mut rest = text.as_bytes();
    while let Some((&first, tail)) = rest.split_first() {
        let escaped = match (first, tail) {
            (b'%', [high, low, ..]) => hex(*high).zip(hex(*low)).map(|(high, low)| high * 16 + low),
            _ => None,
        };
        if let Some(byte) = escaped {
            out.push(byte);
            rest = tail.get(2..).unwrap_or_default();
        } else {
            out.push(first);
            rest = tail;
        }
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn hex(byte: u8) -> Option<u8> {
    match byte {
        b'0'..=b'9' => Some(byte - b'0'),
        b'a'..=b'f' => Some(byte - b'a' + 10),
        b'A'..=b'F' => Some(byte - b'A' + 10),
        _ => None,
    }
}

/// Whether a line opens or closes a code fence.
#[must_use]
pub fn is_fence(line: &str) -> bool {
    fence_marker(line).is_some()
}

/// Track the opening marker and keep both delimiter lines inside the block.
#[derive(Default)]
pub(crate) struct Fence<'a> {
    marker: Option<&'a str>,
}

impl<'a> Fence<'a> {
    pub(crate) const fn is_open(&self) -> bool {
        self.marker.is_some()
    }

    pub(crate) fn contains(&mut self, line: &'a str) -> bool {
        if let Some(marker) = self.marker {
            if closes_fence(line, marker) {
                self.marker = None;
            }
            return true;
        }
        self.marker = fence_marker(line);
        self.marker.is_some()
    }
}

pub(crate) fn closes_fence(line: &str, marker: &str) -> bool {
    let line = py::strip(line);
    line.starts_with(marker) && line.bytes().all(|b| b == marker.as_bytes()[0])
}

pub(crate) fn fence_marker(line: &str) -> Option<&str> {
    let mark = FENCE.captures(line)?.get(1)?;
    let after = line.get(mark.end()..).unwrap_or_default();
    if mark.as_str().starts_with('`') && after.contains('`') {
        return None;
    }
    Some(mark.as_str())
}

/// The level and title of a heading line.
#[must_use]
pub fn heading(line: &str) -> Option<(usize, String)> {
    HEADING
        .captures(line)
        .map(|c| (c[1].len(), c[2].to_owned()))
}

/// A real calendar date.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct Date {
    /// Year, 1 to 9999.
    pub year: i64,
    /// Month, 1 to 12.
    pub month: u32,
    /// Day of the month.
    pub day: u32,
}

impl Date {
    /// Today in UTC.
    #[must_use]
    pub fn today() -> Self {
        let (year, month, day) = pyfs::today();
        Self { year, month, day }
    }

    /// Days since 1970-01-01.
    #[must_use]
    pub fn days(self) -> i64 {
        pyfs::days_from_civil(self.year, self.month, self.day)
    }

    /// `YYYY-MM-DD`.
    #[must_use]
    pub fn iso(self) -> String {
        format!("{:04}-{:02}-{:02}", self.year, self.month, self.day)
    }

    /// The date `days` days from this one.
    #[must_use]
    pub fn plus_days(self, days: i64) -> Self {
        let (year, month, day) = pyfs::civil_from_days(self.days() + days);
        Self { year, month, day }
    }
}

const fn leap(year: i64) -> bool {
    (year % 4 == 0 && year % 100 != 0) || year % 400 == 0
}

const fn days_in_month(year: i64, month: u32) -> u32 {
    match month {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        _ if leap(year) => 29,
        _ => 28,
    }
}

/// Parse a `YYYY-MM-DD` (or `YYYYMMDD`) date; `None` when it is not a real date.
#[must_use]
pub fn parse_date(text: &str) -> Option<Date> {
    let digits = |s: &str| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit());
    let (y, m, d) = match text.len() {
        10 if text.as_bytes().get(4) == Some(&b'-') && text.as_bytes().get(7) == Some(&b'-') => {
            (text.get(0..4)?, text.get(5..7)?, text.get(8..10)?)
        }
        8 => (text.get(0..4)?, text.get(4..6)?, text.get(6..8)?),
        _ => return None,
    };
    if !(digits(y) && digits(m) && digits(d)) {
        return None;
    }
    let year: i64 = y.parse().ok()?;
    let month: u32 = m.parse().ok()?;
    let day: u32 = d.parse().ok()?;
    if year < 1 || !(1..=12).contains(&month) || day < 1 || day > days_in_month(year, month) {
        return None;
    }
    Some(Date { year, month, day })
}

/// Lines of `text` outside fenced code blocks.
#[must_use]
pub fn strip_fences(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut fence = Fence::default();
    for line in py::splitlines(text) {
        if !fence.contains(line) {
            out.push(line.to_owned());
        }
    }
    out
}

/// Split a `---` YAML front matter block from the body; `None` when absent or not a mapping.
#[must_use]
pub fn front_matter(text: &str) -> (Option<Mapping>, String) {
    let lines = py::splitlines(text);
    if lines.first().is_none_or(|first| py::strip(first) != "---") {
        return (None, text.to_owned());
    }
    for (index, line) in lines.iter().enumerate().skip(1) {
        if py::strip(line) == "---" {
            let Ok(data) = yaml::load(&lines[1..index].join("\n")) else {
                return (None, text.to_owned());
            };
            let body = lines[index + 1..].join("\n");
            return (
                match data {
                    Value::Map(map) => Some(map),
                    _ => None,
                },
                body,
            );
        }
    }
    (None, text.to_owned())
}

/// Titles of the headings of exactly `level` outside fences, in order.
#[must_use]
pub fn headings(text: &str, level: usize) -> Vec<String> {
    strip_fences(text)
        .iter()
        .filter_map(|line| heading(line))
        .filter(|(depth, _)| *depth == level)
        .map(|(_, title)| title)
        .collect()
}

/// (title, body) per heading of `level`; a body runs to the next heading of that level or higher.
#[must_use]
pub fn sections(text: &str, level: usize) -> Vec<(String, String)> {
    let mut out: Vec<(String, Vec<&str>)> = Vec::new();
    let mut fence = Fence::default();
    for line in py::splitlines(text) {
        if !fence.contains(line)
            && let Some((depth, title)) = heading(line)
            && depth <= level
        {
            out.push((
                if depth == level { title } else { String::new() },
                Vec::new(),
            ));
            continue;
        }
        if let Some(last) = out.last_mut() {
            last.1.push(line);
        }
    }
    out.into_iter()
        .filter(|(title, _)| !title.is_empty())
        .map(|(title, body)| (title, body.join("\n")))
        .collect()
}

/// Contents of fenced ```` ```yaml ```` blocks in `lines`.
#[must_use]
pub fn yaml_blocks(lines: &[&str]) -> Vec<String> {
    let mut out = Vec::new();
    let mut fence = Fence::default();
    let mut start = None;
    for (index, &line) in lines.iter().enumerate() {
        let inside = fence.is_open();
        if !fence.contains(line) {
            continue;
        }
        if !inside {
            let lang = py::strip(py::strip(line).trim_start_matches(['`', '~']));
            if matches!(lang, "yaml" | "yml") {
                start = Some(index + 1);
            }
        } else if !fence.is_open()
            && let Some(first) = start.take()
        {
            out.push(lines[first..index].join("\n"));
        }
    }
    out
}

/// Lines of `text` outside fenced code (and optionally indented code blocks), line numbers kept.
///
/// When `yaml_transform` is `Some`, lines inside ```` ```yaml ```` / ```` ```yml ```` fences are
/// passed through it instead of being emptied.
#[must_use]
pub fn outside_code(
    text: &str,
    indented: bool,
    yaml_transform: Option<&dyn Fn(&str) -> String>,
) -> String {
    let mut out = Vec::new();
    let mut fence = String::new();
    let mut info = String::new();
    let mut quote_depth = 0_usize;
    let mut may_indent = true;
    let mut in_list = false;
    for line in py::splitlines(text) {
        let mark = FENCE_INFO.captures(line);
        let depth = mark
            .as_ref()
            .and_then(|c| c.name("quote"))
            .map_or(0, |q| q.as_str().bytes().filter(|&b| b == b'>').count());
        let mut kept = String::new();
        if !fence.is_empty() {
            let closes = mark.as_ref().is_some_and(|c| {
                c.name("fence")
                    .is_some_and(|f| f.as_str().starts_with(&fence))
                    && c.name("info")
                        .is_some_and(|i| py::strip(i.as_str()).is_empty())
            });
            if closes && depth == quote_depth {
                fence.clear();
            } else if let Some(transform) = yaml_transform
                && matches!(info.as_str(), "yaml" | "yml")
            {
                kept = transform(line);
            }
        } else if let Some(c) = mark {
            fence = c
                .name("fence")
                .map_or_else(String::new, |m| m.as_str().to_owned());
            info = c
                .name("info")
                .map_or_else(String::new, |m| py::strip(m.as_str()).to_owned());
            quote_depth = depth;
        } else {
            let item = LIST_ITEM.is_match(line);
            let is_indented = line.starts_with("    ") || line.starts_with('\t');
            if !(indented && may_indent && is_indented) || (in_list && item) {
                let stripped = py::strip(line);
                may_indent = stripped.is_empty();
                if item || (!stripped.is_empty() && !is_indented) {
                    in_list = item;
                }
                line.clone_into(&mut kept);
            }
        }
        out.push(kept);
    }
    out.join("\n")
}

/// Remove escapes, HTML comments and inline code spans from `outside`, keeping line numbers.
#[must_use]
pub fn strip_quoted(outside: &str) -> String {
    QUOTED
        .replace_all(outside, |caps: &fancy_regex::Captures<'_, str>| {
            let matched = caps.get(0).map_or("", |m| m.as_str());
            "\n".repeat(matched.bytes().filter(|&b| b == b'\n').count())
        })
        .into_owned()
}

/// Lines with fenced blocks emptied and inline code spans blanked, line numbers kept.
#[must_use]
pub fn without_code(text: &str) -> Vec<String> {
    let outside = outside_code(text, false, None);
    let blank = QUOTED.replace_all(&outside, |caps: &fancy_regex::Captures<'_, str>| {
        let matched = caps.get(0).map_or("", |m| m.as_str());
        if caps.get(1).is_some() {
            let newlines = "\n".repeat(matched.bytes().filter(|&b| b == b'\n').count());
            format!("``{newlines}")
        } else {
            matched.to_owned()
        }
    });
    blank.split('\n').map(str::to_owned).collect()
}

/// Page without fenced code, HTML comments or escapes: a `<tag>` still in it is a real one.
#[must_use]
pub fn html_source(text: &str) -> String {
    strip_quoted(&outside_code(text, false, None))
}

/// Minimal HTML character reference unescaping (named basics and numeric `&#...;` / `&#x...;`).
#[must_use]
pub fn unescape_html(text: &str) -> String {
    if !text.contains('&') {
        return text.to_owned();
    }
    let mut out = String::with_capacity(text.len());
    let mut rest = text;
    while let Some(amp) = rest.find('&') {
        out.push_str(rest.get(..amp).unwrap_or_default());
        let after_amp = rest.get(amp + 1..).unwrap_or_default();
        if let Some(semi) = after_amp.find(';') {
            let entity = after_amp.get(..semi).unwrap_or_default();
            let decoded = match entity {
                _ if entity.starts_with("#x") || entity.starts_with("#X") => entity
                    .get(2..)
                    .and_then(|hex_str| u32::from_str_radix(hex_str, 16).ok())
                    .and_then(char::from_u32)
                    .map(|c| c.to_string()),
                _ if entity.starts_with('#') => entity
                    .get(1..)
                    .and_then(|dec_str| dec_str.parse::<u32>().ok())
                    .and_then(char::from_u32)
                    .map(|c| c.to_string()),
                _ => html_entities::lookup(entity).map(str::to_owned),
            };
            if let Some(ch) = decoded {
                out.push_str(&ch);
                rest = after_amp.get(semi + 1..).unwrap_or_default();
                continue;
            }
        }
        out.push('&');
        rest = after_amp;
    }
    out.push_str(rest);
    out
}

/// `path` relative to `root`, for messages.
#[must_use]
pub fn rel(root: &Path, path: &Path) -> String {
    path.strip_prefix(root)
        .map_or_else(|_| pyfs::show(path), pyfs::show)
}

/// Line numbers of the two `<!-- dossier:<name>:start/end -->` markers; `None` unless one start, then one end.
#[must_use]
pub fn span(lines: &[&str], name: &str) -> Option<(usize, usize)> {
    let prefix = format!("<!-- dossier:{name}:");
    let mut found: Vec<(&str, usize)> = Vec::new();
    for (index, &line) in lines.iter().enumerate() {
        let trimmed = py::strip(line);
        let Some(rest) = trimmed.strip_prefix(&prefix) else {
            continue;
        };
        let Some(body) = rest.strip_suffix("-->") else {
            continue;
        };
        let kind = if body == "start"
            || body
                .strip_prefix("start")
                .is_some_and(|tail| tail.starts_with(py::is_space))
        {
            "start"
        } else if body == "end"
            || body
                .strip_prefix("end")
                .is_some_and(|tail| tail.starts_with(py::is_space))
        {
            "end"
        } else {
            continue;
        };
        found.push((kind, index));
    }
    match found.as_slice() {
        [("start", start), ("end", end)] => Some((*start, *end)),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn yaml_blocks_keep_inner_fence_lines() {
        let lines = ["~~~~yaml", "key: |", "  ~~~", "  ```", "  ~~~~md", "~~~~~"];
        assert_eq!(yaml_blocks(&lines), ["key: |\n  ~~~\n  ```\n  ~~~~md"]);
    }

    #[test]
    fn shorter_or_mixed_fences_do_not_end_examples() {
        for inner in ["```", "~~~"] {
            let md = format!("## A\n````md\n{inner}\n## Hidden\n`````\n## B");
            assert_eq!(strip_fences(&md), ["## A", "## B"]);
            let parts = sections(&md, 2);
            assert_eq!(parts.len(), 2);
            assert!(parts[0].1.contains("## Hidden"));
            assert_eq!(parts[1].0, "B");
        }
    }

    #[test]
    fn finds_every_kind_of_link() {
        let line = r#"[a](b.md) ![i](p.png) <a href="x.html"> <img srcset="s1.png 1x, s2.png 2x">"#;
        assert_eq!(
            link_targets(line),
            ["b.md", "p.png", "x.html", "s1.png", "s2.png"]
        );
        assert_eq!(link_targets("[ref]: <t.md>"), ["t.md"]);
        assert!(link_targets("![i](p.png)").iter().all(|t| t == "p.png"));
    }

    #[test]
    fn parses_dates_strictly() {
        assert_eq!(parse_date("2026-02-29"), None);
        assert_eq!(
            parse_date("2024-02-29").map(Date::iso).as_deref(),
            Some("2024-02-29")
        );
        assert_eq!(parse_date("2026-1-01"), None);
        assert!(parse_date("20260102").is_some());
    }

    #[test]
    fn splits_sections_by_level() {
        let text = "# T\n## A\nx\n### sub\ny\n## B\nz\n```\n## no\n```\n";
        let found = sections(text, 2);
        assert_eq!(found.len(), 2);
        assert_eq!(found[0].0, "A");
        assert_eq!(found[0].1, "x\n### sub\ny");
        assert_eq!(found[1].1, "z\n```\n## no\n```");
    }

    #[test]
    fn front_matter_needs_a_mapping() {
        let (meta, body) = front_matter("---\nid: x\n---\nbody");
        assert!(meta.is_some());
        assert_eq!(body, "body");
        assert!(front_matter("no").0.is_none());
    }

    #[test]
    fn strips_code_and_unescapes_html() {
        assert_eq!(
            without_code("# T\n`[a](b)`\n```\n[c](d)\n```\n[e](f)"),
            ["# T", "``", "", "", "", "[e](f)"]
        );
        assert_eq!(
            unescape_html("a&amp;b &lt;c&gt; &#39;d&#x27; &eacute; &unknown;"),
            "a&b <c> 'd' é &unknown;"
        );
    }
}
