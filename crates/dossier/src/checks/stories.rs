//! `stories`: `docs/user-stories.md` follows the keyed-block form.

use std::collections::{BTreeSet, HashMap, HashSet};
use std::fmt;
use std::path::Path;
use std::sync::LazyLock;

use needs_core::py;
use needs_core::yaml::{self, Value};
use regex::Regex;
use serde::Deserialize;
use serde::de::{self, Deserializer, Visitor};
use serde_saphyr::{Error as YamlError, Location, Options, Spanned};

use crate::error::Result;
use crate::model::{CheckResult, Finding, Status};
use crate::pat::{full, re};
use crate::{config, pyfs, text, yv};

use super::testindex;

const NAME: &str = "stories";
const PAGE: &str = "docs/user-stories.md";
const STATUSES: [&str; 4] = ["built", "partial", "planned", "gap"];

static ID: LazyLock<Regex> = LazyLock::new(|| full(r"[A-Z]{2,4}-[0-9]+"));
static ID_SEARCH: LazyLock<Regex> = LazyLock::new(|| re(r"[A-Z]{2,4}-[0-9]+"));
static ENTRY: LazyLock<Regex> = LazyLock::new(|| full(r"([A-Z]{2,4}-[0-9]+):\s*(.+)"));

enum Target {
    Index,
    Retired,
    Entry(usize),
}

type SplitEntry<'a> = (String, usize, Vec<(usize, &'a str)>);

struct Split<'a> {
    entries: Vec<SplitEntry<'a>>,
    index: Vec<&'a str>,
    retired: Vec<(usize, &'a str)>,
    bad: Vec<String>,
}

fn split(content: &str) -> Split<'_> {
    let mut entries: Vec<SplitEntry<'_>> = Vec::new();
    let mut by_id: HashMap<String, usize> = HashMap::new();
    let mut index = Vec::new();
    let mut retired = Vec::new();
    let mut bad = Vec::new();
    let mut dupes = Vec::new();
    let mut target: Option<Target> = None;
    let mut fenced = false;

    for (idx, line) in py::splitlines(content).into_iter().enumerate() {
        let line_no = idx + 1;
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
                        entries.push((sid, line_no, Vec::new()));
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
            Some(Target::Retired) => retired.push((line_no, line)),
            Some(Target::Entry(pos)) => {
                if let Some((_, _, lines)) = entries.get_mut(pos) {
                    lines.push((line_no, line));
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

fn yaml_blocks_with_lines(lines: &[(usize, &str)]) -> Vec<(usize, String)> {
    let mut out = Vec::new();
    let mut inside = false;
    let mut is_yaml = false;
    let mut start_line = 1;
    let mut current: Vec<&str> = Vec::new();
    for &(line_no, line) in lines {
        if text::is_fence(line) {
            if !inside {
                let lang = py::strip(py::strip(line).trim_start_matches(['`', '~']));
                is_yaml = matches!(lang, "yaml" | "yml");
                start_line = line_no + 1;
                current.clear();
            } else if is_yaml {
                out.push((start_line, current.join("\n")));
            }
            inside = !inside;
            continue;
        }
        if inside {
            current.push(line);
        }
    }
    out
}

#[derive(Debug, Default)]
enum Field<T> {
    #[default]
    Missing,
    Null,
    Value(T),
}

impl<T> Field<T> {
    const fn is_missing(&self) -> bool {
        matches!(self, Self::Missing)
    }

    const fn as_ref(&self) -> Option<&T> {
        match self {
            Self::Value(v) => Some(v),
            Self::Missing | Self::Null => None,
        }
    }
}

impl<'de, T: Deserialize<'de>> Deserialize<'de> for Field<T> {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> std::result::Result<Self, D::Error> {
        struct FieldVisitor<T>(std::marker::PhantomData<T>);

        impl<'de, T: Deserialize<'de>> Visitor<'de> for FieldVisitor<T> {
            type Value = Field<T>;

            fn expecting(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
                formatter.write_str("a value or null")
            }

            fn visit_none<E: de::Error>(self) -> std::result::Result<Self::Value, E> {
                Ok(Field::Null)
            }

            fn visit_unit<E: de::Error>(self) -> std::result::Result<Self::Value, E> {
                Ok(Field::Null)
            }

            fn visit_some<D: Deserializer<'de>>(
                self,
                deserializer: D,
            ) -> std::result::Result<Self::Value, D::Error> {
                T::deserialize(deserializer).map(Field::Value)
            }
        }

        deserializer.deserialize_option(FieldVisitor(std::marker::PhantomData))
    }
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct AcceptItem {
    #[serde(default)]
    gwt: Field<Spanned<String>>,
    #[serde(default)]
    test: Field<Spanned<String>>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct ProofBlock {
    #[serde(default, rename = "cmd")]
    _cmd: Field<Spanned<String>>,
    #[serde(default)]
    screen: Field<Spanned<String>>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct StoryBlock {
    #[serde(default)]
    schema: Field<Spanned<i64>>,
    #[serde(default)]
    id: Field<Spanned<String>>,
    #[serde(default)]
    actor: Field<Spanned<String>>,
    #[serde(default)]
    goal: Field<Spanned<String>>,
    #[serde(default, rename = "why")]
    _why: Field<Spanned<String>>,
    #[serde(default)]
    status: Field<Spanned<String>>,
    #[serde(default)]
    accept: Field<Spanned<Vec<Field<Spanned<AcceptItem>>>>>,
    #[serde(default)]
    proof: Field<Spanned<ProofBlock>>,
}

/// One story entry for `dossier index`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct StoryIndexEntry {
    pub(crate) id: String,
    pub(crate) status: String,
    pub(crate) file: String,
    pub(crate) line: usize,
}

/// One retired story id for `dossier index`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct RetiredIndexEntry {
    pub(crate) id: String,
    pub(crate) file: String,
    pub(crate) line: usize,
}

/// Stories and retired ids from `docs/user-stories.md`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct StoryIndex {
    pub(crate) stories: Vec<StoryIndexEntry>,
    pub(crate) retired: Vec<RetiredIndexEntry>,
}

fn entry_status(lines: &[(usize, &str)]) -> String {
    let blocks = yaml_blocks_with_lines(lines);
    if let [(_, block)] = blocks.as_slice()
        && let Ok(Value::Map(map)) = yaml::load(block)
    {
        yv::py_str_or(map.get("status"), "")
    } else {
        String::new()
    }
}

/// Story ids, retired ids and their locations; `None` without the page.
pub(super) fn index(root: &Path) -> Result<Option<StoryIndex>> {
    let page = root.join(PAGE);
    if !page.is_file() {
        return Ok(None);
    }
    let content = pyfs::read_text(&page)?;
    let parsed = split(&content);
    let stories = parsed
        .entries
        .into_iter()
        .map(|(sid, line, lines)| StoryIndexEntry {
            id: sid,
            status: entry_status(&lines),
            file: PAGE.to_owned(),
            line,
        })
        .collect();
    let mut seen_retired = HashSet::new();
    let mut retired = Vec::new();
    for (line_no, line) in parsed.retired {
        if let Some(m) = ID_SEARCH.find(line) {
            let rid = m.as_str().to_owned();
            if seen_retired.insert(rid.clone()) {
                retired.push(RetiredIndexEntry {
                    id: rid,
                    file: PAGE.to_owned(),
                    line: line_no,
                });
            }
        }
    }
    Ok(Some(StoryIndex { stories, retired }))
}

/// Raw block text per story id in `content`, using the same `split` parser.
pub(super) fn blocks(content: &str) -> HashMap<String, String> {
    split(content)
        .entries
        .into_iter()
        .map(|(sid, _, lines)| {
            let text = lines
                .into_iter()
                .map(|(_, line)| line)
                .collect::<Vec<_>>()
                .join("\n");
            // A story appended after this one adds a blank line here; that is not a change.
            (sid, text.trim_end().to_owned())
        })
        .collect()
}

/// Story ids and their status (`""` when the block does not give one); `None` without the page.
pub(super) fn statuses(root: &Path) -> Result<Option<HashMap<String, String>>> {
    Ok(index(root)?.map(|idx| {
        idx.stories
            .into_iter()
            .map(|entry| (entry.id, entry.status))
            .collect()
    }))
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

fn format_pos(start_line: usize, loc: Option<Location>) -> String {
    match loc {
        Some(loc) if loc.line() > 0 && loc.column() > 0 => {
            let offset = usize::try_from(loc.line()).unwrap_or(1).saturating_sub(1);
            let line = start_line + offset;
            let col = loc.column();
            format!("{PAGE}:{line}:{col}")
        }
        _ => format!("{PAGE}:{start_line}:1"),
    }
}

fn gwt_ok(text: &str) -> bool {
    let low = text.to_lowercase();
    text.starts_with("Given ") && low.contains(" when ") && low.contains(" then ")
}

fn test_problem(
    sid: &str,
    test: Option<&str>,
    index: Option<&(HashSet<String>, HashSet<String>)>,
    line_num: usize,
) -> Vec<Finding> {
    let Some(test) = test.filter(|t| !t.is_empty()) else {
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
    data: &StoryBlock,
    root: &Path,
    index: Option<&(HashSet<String>, HashSet<String>)>,
) -> Vec<Finding> {
    let accept = data
        .accept
        .as_ref()
        .map(|s| s.value.as_slice())
        .filter(|items| !items.is_empty());
    let Some(accept) = accept else {
        return vec![story_finding(
            "accept-empty",
            sid,
            "accept needs at least one line",
        )];
    };
    let mut problems = Vec::new();
    let is_built = data.status.as_ref().is_some_and(|s| s.value == "built");
    for (idx, item) in accept.iter().enumerate() {
        let line_num = idx + 1;
        let line = item.as_ref().map(|s| &s.value);
        let gwt = line.and_then(|entry| entry.gwt.as_ref().map(|s| s.value.as_str()));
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
            let test = line.and_then(|entry| entry.test.as_ref().map(|s| s.value.as_str()));
            problems.extend(test_problem(sid, test, index, line_num));
        }
    }
    let screen = data
        .proof
        .as_ref()
        .and_then(|p| p.value.screen.as_ref())
        .map(|s| s.value.as_str());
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

fn yaml_options() -> Options {
    let mut opts = Options::default();
    opts.no_schema = true;
    opts.strict_booleans = true;
    opts.with_snippet = false;
    opts
}

fn classify_yaml_error(sid: &str, start_line: usize, block: &str, err: &YamlError) -> Finding {
    let pos = format_pos(start_line, err.location());
    match err {
        YamlError::SerdeUnknownField { field, .. } => {
            story_finding("key-unknown", sid, format!("{pos}: unknown key '{field}'"))
        }
        YamlError::Eof { .. } => story_finding("yaml-mapping", sid, "yaml block is not a mapping"),
        YamlError::Unexpected { expected, .. } => match yaml::load(block) {
            Ok(val) if val.as_map().is_none() => {
                story_finding("yaml-mapping", sid, "yaml block is not a mapping")
            }
            Ok(_) => story_finding(
                "wrong-type",
                sid,
                format!("{pos}: wrong type, expected {expected}"),
            ),
            Err(_) => story_finding("yaml-parse", sid, "yaml block does not parse"),
        },
        YamlError::SerdeInvalidType {
            unexpected,
            expected,
            ..
        } => match yaml::load(block) {
            Ok(val) if val.as_map().is_none() => {
                story_finding("yaml-mapping", sid, "yaml block is not a mapping")
            }
            Ok(_) => story_finding(
                "wrong-type",
                sid,
                format!("{pos}: wrong type ({unexpected}), expected {expected}"),
            ),
            Err(_) => story_finding("yaml-parse", sid, "yaml block does not parse"),
        },
        YamlError::SerdeInvalidValue {
            unexpected,
            expected,
            ..
        } => story_finding(
            "wrong-type",
            sid,
            format!("{pos}: invalid value ({unexpected}), expected {expected}"),
        ),
        YamlError::InvalidScalar { ty, .. } => story_finding(
            "wrong-type",
            sid,
            format!("{pos}: wrong type, expected {ty}"),
        ),
        YamlError::QuotingRequired { value, .. } => story_finding(
            "wrong-type",
            sid,
            format!("{pos}: wrong type for string, got unquoted {value}"),
        ),
        YamlError::InvalidBooleanStrict { .. } => story_finding(
            "wrong-type",
            sid,
            format!("{pos}: wrong type, invalid boolean"),
        ),
        YamlError::NullIntoString { .. }
        | YamlError::TaggedScalarCannotDeserializeIntoString { .. } => story_finding(
            "wrong-type",
            sid,
            format!("{pos}: wrong type, expected string"),
        ),
        _ => story_finding("yaml-parse", sid, "yaml block does not parse"),
    }
}

fn check_entry(
    sid: &str,
    lines: &[(usize, &str)],
    root: &Path,
    index: Option<&(HashSet<String>, HashSet<String>)>,
) -> Vec<Finding> {
    let blocks = yaml_blocks_with_lines(lines);
    let [(start_line, block)] = blocks.as_slice() else {
        return vec![story_finding(
            "yaml-blocks",
            sid,
            format!("{} yaml blocks, want 1", blocks.len()),
        )];
    };
    let data: StoryBlock = match serde_saphyr::from_str_with_options(block, yaml_options()) {
        Ok(parsed) => parsed,
        Err(err) => return vec![classify_yaml_error(sid, *start_line, block, &err)],
    };
    let mut problems = Vec::new();
    if let Some(schema) = data.schema.as_ref()
        && schema.value != 1
    {
        let pos = format_pos(*start_line, Some(schema.referenced));
        problems.push(story_finding(
            "wrong-type",
            sid,
            format!("{pos}: wrong type for 'schema', expected integer 1"),
        ));
    }
    let missing = [
        ("id", data.id.is_missing()),
        ("actor", data.actor.is_missing()),
        ("goal", data.goal.is_missing()),
        ("status", data.status.is_missing()),
        ("accept", data.accept.is_missing()),
    ];
    for (key, is_missing) in missing {
        if is_missing {
            problems.push(story_finding("key-missing", sid, format!("no {key}")));
        }
    }
    if data.id.as_ref().map(|s| s.value.as_str()) != Some(sid) {
        let repr = data
            .id
            .as_ref()
            .map_or_else(|| "None".to_owned(), |s| py::str_repr(&s.value));
        problems.push(story_finding(
            "id-mismatch",
            sid,
            format!("block id {repr} differs from the heading"),
        ));
    }
    let status_text = data.status.as_ref().map(|s| s.value.as_str());
    if !status_text.is_some_and(|status| STATUSES.contains(&status)) {
        let repr = status_text.map_or_else(|| "None".to_owned(), py::str_repr);
        problems.push(story_finding(
            "status",
            sid,
            format!("status {repr} not in {}", STATUSES.join(", ")),
        ));
    }
    problems.extend(check_accept(sid, &data, root, index));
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
        .any(|(_, _, lines)| lines.iter().any(|(_, line)| line.contains("status: built")));
    let tests = built.then(|| testindex::names(root));
    for (sid, _, lines) in &parsed.entries {
        problems.extend(check_entry(sid, lines, root, tests.as_ref()));
    }
    let entry_ids: BTreeSet<String> = parsed
        .entries
        .iter()
        .map(|(sid, _, _)| sid.clone())
        .collect();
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
        .filter_map(|(_, line)| ID_SEARCH.find(line).map(|m| m.as_str().to_owned()))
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

#[cfg(test)]
mod tests {
    use std::fmt::Write as _;
    use std::fs;
    use std::time::{Duration, Instant};

    use tempfile::TempDir;

    use super::*;

    fn write_stories(body: &str) -> (TempDir, CheckResult) {
        let dir = TempDir::new().unwrap();
        let docs = dir.path().join("docs");
        fs::create_dir_all(&docs).unwrap();
        fs::write(docs.join("user-stories.md"), body).unwrap();
        let res = check(dir.path()).unwrap();
        (dir, res)
    }

    fn doc_with_block(block: &str) -> String {
        format!(
            "# Stories\n\n## Index\n\n| Id | Goal |\n| --- | --- |\n| US-1 | g |\n\n## US-1: g\n\n{block}"
        )
    }

    #[test]
    fn unknown_key_reports_markdown_line_and_col() {
        let body = doc_with_block(
            "```yaml\nschema: 1\nid: US-1\nactor: user\ngoal: g\nstatus: planned\nextra: bad\naccept:\n  - gwt: Given a, when b, then c.\n```\n",
        );
        let (_dir, res) = write_stories(&body);
        assert_eq!(res.status, Status::Fail);
        assert_eq!(res.findings.len(), 1);
        assert_eq!(res.findings[0].rule, "key-unknown");
        // Line 11: ```yaml, line 17: extra: bad
        assert!(
            res.findings[0]
                .message
                .contains("docs/user-stories.md:17:1"),
            "{}",
            res.findings[0].message
        );
    }

    #[test]
    fn unknown_nested_keys_report_markdown_line_and_col() {
        let body = doc_with_block(
            "```yaml\nid: US-1\nactor: user\ngoal: g\nstatus: planned\naccept:\n  - gwt: Given a, when b, then c.\n    note: bad\n```\n",
        );
        let (_dir, res) = write_stories(&body);
        assert_eq!(res.status, Status::Fail);
        assert_eq!(res.findings[0].rule, "key-unknown");
        assert!(
            res.findings[0]
                .message
                .contains("docs/user-stories.md:18:5"),
            "{}",
            res.findings[0].message
        );

        let body_proof = doc_with_block(
            "```yaml\nid: US-1\nactor: user\ngoal: g\nstatus: planned\naccept:\n  - gwt: Given a, when b, then c.\nproof:\n  cmd: demo\n  url: https://example.com\n```\n",
        );
        let (_dir2, res2) = write_stories(&body_proof);
        assert_eq!(res2.status, Status::Fail);
        assert_eq!(res2.findings[0].rule, "key-unknown");
        assert!(
            res2.findings[0]
                .message
                .contains("docs/user-stories.md:20:3"),
            "{}",
            res2.findings[0].message
        );
    }

    #[test]
    fn indented_fence_preserves_markdown_column() {
        let body = doc_with_block(
            "    ```yaml\n    schema: 1\n    id: US-1\n    actor: user\n    goal: g\n    status: planned\n    bogus: 1\n    accept:\n      - gwt: Given a, when b, then c.\n    ```\n",
        );
        let (_dir, res) = write_stories(&body);
        assert_eq!(res.status, Status::Fail);
        assert_eq!(res.findings[0].rule, "key-unknown");
        assert!(
            res.findings[0]
                .message
                .contains("docs/user-stories.md:17:5"),
            "{}",
            res.findings[0].message
        );
    }

    #[test]
    fn wrong_types_report_markdown_line_and_col() {
        let cases = [
            (
                "schema: \"1\"\nid: US-1\nactor: user\ngoal: g\nstatus: planned\naccept:\n  - gwt: Given a, when b, then c.",
                "docs/user-stories.md:12:9",
            ),
            (
                "schema: 2\nid: US-1\nactor: user\ngoal: g\nstatus: planned\naccept:\n  - gwt: Given a, when b, then c.",
                "docs/user-stories.md:12:9",
            ),
            (
                "id: US-1\nactor: 123\ngoal: g\nstatus: planned\naccept:\n  - gwt: Given a, when b, then c.",
                "docs/user-stories.md:13:8",
            ),
            (
                "id: US-1\nactor: user\ngoal: true\nstatus: planned\naccept:\n  - gwt: Given a, when b, then c.",
                "docs/user-stories.md:14:7",
            ),
            (
                "id: US-1\nactor: user\ngoal: g\nstatus: planned\naccept: nope",
                "docs/user-stories.md:16:9",
            ),
            (
                "id: US-1\nactor: user\ngoal: g\nstatus: planned\naccept:\n  - just a string",
                "docs/user-stories.md:17:5",
            ),
            (
                "id: US-1\nactor: user\ngoal: g\nstatus: planned\naccept:\n  - gwt: Given a, when b, then c.\nproof: nope",
                "docs/user-stories.md:18:8",
            ),
            (
                "id: US-1\nactor: user\ngoal: g\nstatus: planned\naccept:\n  - gwt: Given a, when b, then c.\nproof:\n  cmd: [a, b]",
                "docs/user-stories.md:19:8",
            ),
        ];
        for (yaml_body, expected_pos) in cases {
            let body = doc_with_block(&format!("```yaml\n{yaml_body}\n```\n"));
            let (_dir, res) = write_stories(&body);
            assert_eq!(res.status, Status::Fail, "for {yaml_body}");
            assert_eq!(res.findings[0].rule, "wrong-type", "for {yaml_body}");
            assert!(
                res.findings[0].message.contains(expected_pos),
                "expected {expected_pos} in {}",
                res.findings[0].message
            );
        }
    }

    #[test]
    fn null_optional_values_keep_passing() {
        let body = doc_with_block(
            "```yaml\nschema:\nid: US-1\nactor:\ngoal: g\nwhy:\nstatus: planned\naccept:\n  - gwt: Given a, when b, then c.\n    test:\nproof:\n  cmd:\n  screen:\n```\n",
        );
        let (_dir, res) = write_stories(&body);
        assert_eq!(res.status, Status::Ok, "{}", res.message);

        let body_null_proof = doc_with_block(
            "```yaml\nid: US-1\nactor: user\ngoal: g\nstatus: planned\naccept:\n  - gwt: Given a, when b, then c.\nproof:\n```\n",
        );
        let (_dir2, res2) = write_stories(&body_null_proof);
        assert_eq!(res2.status, Status::Ok, "{}", res2.message);
    }

    #[test]
    fn missing_key_and_bad_status_keep_existing_findings_once() {
        let body = doc_with_block(
            "```yaml\nid: US-1\nactor: user\nstatus: bogus\naccept:\n  - gwt: Given a, when b, then c.\n```\n",
        );
        let (_dir, res) = write_stories(&body);
        assert_eq!(res.status, Status::Fail);
        let rules: Vec<&str> = res.findings.iter().map(|f| f.rule.as_str()).collect();
        assert_eq!(rules, vec!["key-missing", "status"]);
        assert_eq!(res.findings[0].message, "US-1: no goal");
        assert_eq!(
            res.findings[1].message,
            "US-1: status 'bogus' not in built, partial, planned, gap"
        );
    }

    #[test]
    fn non_mapping_and_syntax_error_keep_existing_rules() {
        let non_map = doc_with_block("```yaml\n- item\n```\n");
        let (_dir, res1) = write_stories(&non_map);
        assert_eq!(res1.findings[0].rule, "yaml-mapping");

        let syntax_err = doc_with_block("```yaml\nid: [unclosed\n```\n");
        let (_dir2, res2) = write_stories(&syntax_err);
        assert_eq!(res2.findings[0].rule, "yaml-parse");
    }

    #[test]
    fn large_story_file_runs_under_one_second() {
        let mut doc = String::from("# Stories\n\n## Index\n\n| Id | Goal |\n| --- | --- |\n");
        for i in 1..=500 {
            writeln!(doc, "| US-{i} | goal {i} |").unwrap();
        }
        for i in 1..=500 {
            write!(
                doc,
                "\n## US-{i}: goal {i}\n\n```yaml\nschema: 1\nid: US-{i}\nactor: user\ngoal: goal {i}\nwhy: because {i}\nstatus: planned\naccept:\n  - gwt: Given a, when b, then c.\nproof:\n  cmd: demo {i}\n```\n"
            )
            .unwrap();
        }
        let dir = TempDir::new().unwrap();
        let docs = dir.path().join("docs");
        fs::create_dir_all(&docs).unwrap();
        fs::write(docs.join("user-stories.md"), doc).unwrap();

        let start = Instant::now();
        let res = check(dir.path()).unwrap();
        let elapsed = start.elapsed();

        assert_eq!(res.status, Status::Ok, "{}", res.message);
        assert!(
            elapsed < Duration::from_secs(1),
            "check stories took {elapsed:?} for 500 stories"
        );
    }
}
