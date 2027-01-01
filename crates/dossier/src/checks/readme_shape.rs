//! `readme-shape`: README.md is a front page: short, quick to the first command, each thing said once, pages linked.

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;
use std::time::Duration;

use needs_core::py;
use regex::Regex;

use super::{links, reachable, readme_icons};
use crate::config::{self, FILE_NAME, ReadmeShape};
use crate::error::Result;
use crate::model::{CheckResult, Finding, Status};
use crate::pat::re;
use crate::{proc, pyfs, text};

const NAME: &str = "readme-shape";
const README: &str = "README.md";
/// About a screen and a half of rendered page, code and blank lines included.
const AIM_LINES: usize = 100;
/// What the READMEs of uv, hyperfine and vitest need at most.
const LEAD_WORDS: usize = 150;
/// A shorter statement repeats by chance.
const MIN_STATEMENT_WORDS: usize = 5;
/// The share of a statement's words, in percent, that another one holds when it says the same.
const SAME_PERCENT: usize = 80;
/// Neighbours in one list or paragraph are alike on purpose.
const NEAR_LINES: usize = 3;
const MIN_SECTIONS: usize = 3;
const LONG_SECTION_LINES: usize = 40;
const SHOWN: usize = 3;
const GIT_TIMEOUT: Duration = Duration::from_secs(30);

const STOPWORDS: [&str; 44] = [
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "each", "every", "for", "from", "has",
    "have", "in", "into", "is", "it", "its", "no", "not", "of", "on", "one", "or", "so", "than",
    "that", "the", "their", "them", "then", "they", "this", "to", "when", "where", "which", "who",
    "will", "with", "you", "your",
];

static COMMENT: LazyLock<Regex> = LazyLock::new(|| re(r"(?s)<!--.*?-->"));
static TAG: LazyLock<Regex> = LazyLock::new(|| re(r"<[^<>]*>"));
static IMAGE: LazyLock<Regex> = LazyLock::new(|| re(r"!\[[^\]]*\]\([^)]*\)"));
static TARGET: LazyLock<Regex> = LazyLock::new(|| re(r"\]\([^)]*\)"));
/// An inline code span of several words: a command or a path, not a statement.
static LONG_CODE: LazyLock<Regex> = LazyLock::new(|| re(r"`[^`]*\w[^`\w]+\w[^`]*`"));
static SENTENCE_END: LazyLock<Regex> = LazyLock::new(|| re(r"[.:;!?][*_)]*(?:\s+|$)"));

/// One problem: the rule and what to do about it.
type Problem = (&'static str, String);

/// The readable words of a page, one entry per source line; code, comments, tags and link targets are empty.
fn prose(content: &str) -> Vec<String> {
    let outside = text::outside_code(content, false, None);
    let outside = COMMENT.replace_all(&outside, |caps: &regex::Captures<'_>| {
        "\n".repeat(caps[0].bytes().filter(|&b| b == b'\n').count())
    });
    outside
        .split('\n')
        .map(|line| {
            let line = IMAGE.replace_all(line, "");
            let line = TARGET.replace_all(&line, "]");
            TAG.replace_all(&line, "").into_owned()
        })
        .collect()
}

fn words(line: &str) -> impl Iterator<Item = &str> {
    line.split(|c: char| !c.is_alphanumeric())
        .filter(|word| !word.is_empty())
}

/// Words a reader passes before the first code block; `None` without one.
fn words_before_code(content: &str, prose: &[String]) -> Option<usize> {
    let first = py::splitlines(content)
        .into_iter()
        .position(text::is_fence)?;
    Some(prose.iter().take(first).flat_map(|l| words(l)).count())
}

/// A sentence or list item: the line it starts on and its telling words.
struct Statement {
    line: usize,
    words: BTreeSet<String>,
}

impl Statement {
    /// Whether two statements of like length, not next to each other, share nearly all words of the shorter one.
    fn repeats(&self, earlier: &Self) -> bool {
        let (a, b) = (self.words.len(), earlier.words.len());
        let (short, long) = (a.min(b), a.max(b));
        let shared = self.words.intersection(&earlier.words).count();
        self.line.saturating_sub(earlier.line) > NEAR_LINES
            && long <= short * 2
            && shared * 100 >= short * SAME_PERCENT
    }
}

/// A word without its plural or verb `s`; a very short word stays as it is.
fn stem(word: &str) -> &str {
    match word.strip_suffix('s') {
        Some(short) if short.len() > 2 => short,
        _ => word,
    }
}

fn telling(sentence: &str) -> BTreeSet<String> {
    let lower = LONG_CODE.replace_all(sentence, " ").to_lowercase();
    words(&lower)
        .filter(|word| !STOPWORDS.contains(word))
        .map(|word| stem(word).to_owned())
        .collect()
}

fn add_paragraph(out: &mut Vec<Statement>, lines: &[(usize, &str)]) {
    let mut line = 0;
    let mut sentence = String::new();
    for &(number, text) in lines {
        let mut from = 0;
        for end in SENTENCE_END.find_iter(text) {
            if py::strip(&sentence).is_empty() {
                line = number;
            }
            sentence.push_str(text.get(from..end.start()).unwrap_or_default());
            from = end.end();
            out.push(Statement {
                line,
                words: telling(&sentence),
            });
            sentence.clear();
        }
        if py::strip(&sentence).is_empty() {
            line = number;
        }
        sentence.push_str(text.get(from..).unwrap_or_default());
        sentence.push(' ');
    }
    out.push(Statement {
        line,
        words: telling(&sentence),
    });
}

fn statements(prose: &[String]) -> Vec<Statement> {
    let mut out = Vec::new();
    let mut paragraph: Vec<(usize, &str)> = Vec::new();
    for (index, line) in prose.iter().enumerate() {
        let skipped = py::strip(line).is_empty() || line.trim_start().starts_with(['#', '|']);
        if skipped || text::LIST_ITEM.is_match(line) {
            add_paragraph(&mut out, &paragraph);
            paragraph.clear();
        }
        if !skipped {
            paragraph.push((index + 1, line));
        }
    }
    add_paragraph(&mut out, &paragraph);
    out.retain(|s| s.words.len() >= MIN_STATEMENT_WORDS);
    out
}

/// Pairs of lines, earlier and later, that say the same.
fn repeats(prose: &[String]) -> Vec<(usize, usize)> {
    let all = statements(prose);
    let mut found = Vec::new();
    for (index, later) in all.iter().enumerate() {
        if let Some(earlier) = all.iter().take(index).find(|e| later.repeats(e)) {
            found.push((earlier.line, later.line));
        }
    }
    found
}

/// The size of a `##` section that is longer than all the others together.
fn dominant_section(content: &str) -> Option<usize> {
    let sizes: Vec<usize> = text::sections(content, 2)
        .iter()
        .map(|(_, body)| py::splitlines(body).len())
        .collect();
    let largest = sizes.iter().copied().max().unwrap_or(0);
    let others = sizes.iter().sum::<usize>() - largest;
    (sizes.len() >= MIN_SECTIONS && largest >= LONG_SECTION_LINES && largest > others)
        .then_some(largest)
}

/// Pages right under `docs/` that README.md does not reach.
fn unlinked(root: &Path) -> Vec<String> {
    let Ok(entries) = std::fs::read_dir(root.join("docs")) else {
        return Vec::new();
    };
    let mut pages: Vec<PathBuf> = entries
        .flatten()
        .map(|entry| entry.path())
        .filter(|path| path.is_file() && pyfs::suffix(path).eq_ignore_ascii_case(".md"))
        .collect();
    pages.sort();
    let reached = reachable::reached(root);
    links::not_ignored(root, pages)
        .iter()
        .filter(|page| !reached.contains(&pyfs::resolve(page)))
        .map(|page| text::rel(root, page))
        .collect()
}

fn git(root: &Path, args: &[&str]) -> Option<String> {
    let args: Vec<String> = args.iter().map(|&arg| arg.to_owned()).collect();
    let done = proc::run(&proc::which("git")?, &args, root, GIT_TIMEOUT).ok()??;
    (done.code == 0).then_some(done.stdout)
}

/// The lowest `max_lines` any commit held; `None` without history (no git, or a shallow clone that hides it).
fn lowest_before(root: &Path) -> Option<i128> {
    let log = git(
        root,
        &["log", "--format=%H", "-Gmax_lines", "--", FILE_NAME],
    )?;
    py::split_words(&log)
        .filter_map(|commit| git(root, &["show", &format!("{commit}:./{FILE_NAME}")]))
        .filter_map(|old| config::max_lines_in(&old))
        .min()
}

fn over_limit(root: &Path, lines: usize, limit: i128) -> Vec<Problem> {
    let mut out = Vec::new();
    if i128::try_from(lines).unwrap_or(i128::MAX) > limit {
        out.push((
            "length",
            format!(
                "{lines} lines, over `max_lines: {limit}` in {FILE_NAME}: move detail to docs/ pages"
            ),
        ));
    }
    if let Some(lowest) = lowest_before(root)
        && limit > lowest
    {
        out.push((
            "limit-raised",
            format!("`max_lines: {limit}` was {lowest} before; it may only go down"),
        ));
    }
    out
}

fn listed(items: &[String]) -> String {
    let shown = items
        .iter()
        .take(SHOWN)
        .map(String::as_str)
        .collect::<Vec<_>>()
        .join(", ");
    match items.len().saturating_sub(SHOWN) {
        0 => shown,
        more => format!("{shown} and {more} more"),
    }
}

fn warnings(root: &Path, content: &str, lines: usize, limited: bool) -> Vec<Problem> {
    let mut out = Vec::new();
    if !limited && lines > AIM_LINES {
        out.push((
            "length",
            format!("{lines} lines (aim: {AIM_LINES}): move detail to docs/ pages"),
        ));
    }
    if let Some(size) = dominant_section(content) {
        out.push((
            "section",
            format!("one section has {size} lines, more than all the others together: split it"),
        ));
    }
    let prose = prose(content);
    if let Some(count) = words_before_code(content, &prose)
        && count > LEAD_WORDS
    {
        out.push((
            "lead",
            format!("{count} words before the first code block (aim: {LEAD_WORDS})"),
        ));
    }
    let same: Vec<String> = repeats(&prose)
        .iter()
        .map(|(first, second)| format!("line {second} repeats line {first}"))
        .collect();
    if !same.is_empty() {
        out.push(("repeat", format!("said twice: {}", listed(&same))));
    }
    let icons = readme_icons::problems(content, &prose);
    if !icons.is_empty() {
        out.push(("icon", format!("icons: {}", listed(&icons))));
    }
    let pages = unlinked(root);
    if !pages.is_empty() {
        out.push((
            "unlinked",
            format!(
                "not reached in {} links: {}",
                reachable::MAX_HOPS,
                listed(&pages)
            ),
        ));
    }
    out
}

fn joined(problems: &[Problem]) -> String {
    problems
        .iter()
        .map(|(_, message)| message.as_str())
        .collect::<Vec<_>>()
        .join("; ")
}

pub(super) fn check(root: &Path) -> Result<CheckResult> {
    let readme = root.join(README);
    if !readme.is_file() {
        return Ok(CheckResult::unknown(NAME, "no README.md"));
    }
    let content = pyfs::read_text(&readme)?;
    // The `dossier` check reports a missing or broken file.
    let ReadmeShape { max_lines, strict } =
        config::load(root).map_or_else(|_| ReadmeShape::default(), |doc| doc.readme_shape);
    let lines = py::splitlines(&content).len();
    let mut failures = max_lines.map_or_else(Vec::new, |limit| over_limit(root, lines, limit));
    let mut warnings = warnings(root, &content, lines, max_lines.is_some());
    if strict {
        failures.append(&mut warnings);
    }
    if !failures.is_empty() {
        return Ok(CheckResult {
            check: NAME.to_owned(),
            status: Status::Fail,
            message: format!("{README}: {}", joined(&failures)),
            findings: failures
                .into_iter()
                .map(|(rule, message)| Finding {
                    rule: format!("{NAME}.{rule}"),
                    part: README.to_owned(),
                    message,
                })
                .collect(),
        });
    }
    let limit = max_lines.map_or_else(String::new, |limit| format!(" (limit {limit})"));
    let tail = if warnings.is_empty() {
        String::new()
    } else {
        format!("; warning: {}", joined(&warnings))
    };
    Ok(CheckResult::ok(
        NAME,
        format!("{README} has {lines} lines{limit}{tail}"),
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    const NONE: [(usize, usize); 0] = [];

    fn found(content: &str) -> Vec<(usize, usize)> {
        repeats(&prose(content))
    }

    #[test]
    fn a_reworded_tagline_is_a_repeat() {
        let page = "# t\n\nt checks that a repo carries the documents\nthat explain it: the README and links.\n\nA beta.\n\n**Check that a repo carries the documents that explain it.**\n";
        assert_eq!(found(page), [(3, 8)]);
    }

    #[test]
    fn code_comments_tables_and_short_lines_do_not_repeat() {
        let line = "Check that a repo carries the documents that explain it.";
        assert_eq!(
            found(&format!(
                "{line}\n\n\n```\n{line}\n```\n\n<!-- {line} -->\n"
            )),
            NONE
        );
        assert_eq!(found(&format!("{line}\n\n\n\n| {line} |\n| --- |\n")), NONE);
        assert_eq!(found("See the docs.\n\n\n\nSee the docs.\n"), NONE);
    }

    #[test]
    fn neighbours_and_commands_in_code_do_not_repeat() {
        let list = "- On Debian the tool comes from the official packages.\n- On Fedora the tool comes from the official packages.\n";
        assert_eq!(found(list), NONE);
        let command = "Run `tool copy --from a --to b --kind photo`.";
        assert_eq!(found(&format!("{command}\n\n\n\nThen {command}\n")), NONE);
    }

    #[test]
    fn different_sentences_about_one_subject_pass() {
        let page = "Install the tool with cargo from crates.io today.\n\n\n\nRun the tool in the root of your repo to see each check.\n";
        assert_eq!(found(page), NONE);
    }

    #[test]
    fn words_before_code_skip_badges_and_link_targets() {
        let page = "# tool\n\n[![CI](https://x.y/a.svg)](https://x.y)\n\nSee [the docs](a/b/c.md).\n\n```\nx\n```\n";
        assert_eq!(words_before_code(page, &prose(page)), Some(4));
        assert_eq!(words_before_code("# t\n", &prose("# t\n")), None);
    }
}
