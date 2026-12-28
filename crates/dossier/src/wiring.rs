//! Which ecosystem checkers a repo really runs: read from its hooks, workflows and the recipes they call.
//!
//! A masthead `uses` badge needs this evidence. It reads the pre-commit hooks (not the manual-only ones), the `run`
//! and `uses` steps of workflows that push, pull requests or a schedule start, and the just recipes those call. A
//! command whose failure is swallowed (`|| true`, `--warn`, `continue-on-error`) is not a check. Nothing is run, and a
//! script file that a recipe calls is not followed.

use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use needs_core::py;
use needs_core::yaml::Value;
use regex::Regex;

use crate::error::Result;
use crate::pat::{fancy, full, re};
use crate::{pyfs, yv};

/// The tools a badge can name, each with the subcommands that are a check.
pub const TOOLS: [(&str, &[&str]); 7] = [
    ("brandforge", &["check"]),
    ("dossier", &["check", "masthead", "registry"]),
    ("needs", &["check", "lint"]),
    ("ommascore", &["verdict"]),
    ("public-ready", &["check"]),
    ("svgward", &["check"]),
    ("tierline", &["check"]),
];
const OWNER: &str = "evocaslab";
const CONFIGS: [&str; 2] = [".pre-commit-config.yaml", ".pre-commit-config.yml"];
/// The names a justfile may have.
pub const JUSTFILES: [&str; 3] = ["justfile", "Justfile", ".justfile"];
const CI_EVENTS: [&str; 4] = ["push", "pull_request", "merge_group", "schedule"];
const SEPARATORS: [&str; 4] = ["&&", "||", "|", ";"];
const VALUE_FLAGS: [&str; 10] = [
    "--from",
    "--spec",
    "--with",
    "--python",
    "-p",
    "--exclude-newer",
    "--project",
    "--directory",
    "--group",
    "--extra",
];
const WRITES: [&str; 2] = ["--write", "--update"];

static ENV: LazyLock<Regex> = LazyLock::new(|| re(r"^[A-Za-z_]\w*="));
static FALSE: LazyLock<Regex> = LazyLock::new(|| full(r"(?i:\$\{\{\s*false\s*\}\}|false)"));
static IMPORT: LazyLock<Regex> =
    LazyLock::new(|| re(r#"^(?:import|mod)\??\s+(?:[\w-]+\s+)?['"](?P<path>[^'"]+)['"]"#));
static ALIAS: LazyLock<Regex> = LazyLock::new(|| re(r"^alias\s+(?P<name>[\w-]+)\s*:="));
static MOD: LazyLock<Regex> = LazyLock::new(|| re(r"^mod\??\s+(?P<name>[\w-]+)"));
static HEAD: LazyLock<fancy_regex::Regex> =
    LazyLock::new(|| fancy(r"^@?(?P<name>[A-Za-z_][\w-]*)(?:\s+[^:]*)?:(?!=)"));
static RECIPE: LazyLock<fancy_regex::Regex> = LazyLock::new(|| {
    let param = r#"\s+[*+$]?\w[\w-]*(?:=(?:"[^"]*"|'[^']*'|[^\s:"']+))?"#;
    fancy(&format!(
        r"^@?(?P<name>[A-Za-z_][\w-]*)(?:{param})*\s*:(?!=)(?P<deps>[^#]*)"
    ))
});
static WORD: LazyLock<Regex> = LazyLock::new(|| re(r"[A-Za-z_][\w-]*"));

/// Whether `name` is one of the tools.
#[must_use]
pub fn is_tool(name: &str) -> bool {
    TOOLS.iter().any(|(tool, _)| *tool == name)
}

/// The tool names as a comma-separated list.
#[must_use]
pub fn tool_list() -> String {
    TOOLS
        .iter()
        .map(|(tool, _)| *tool)
        .collect::<Vec<_>>()
        .join(", ")
}

fn is_check(tool: &str, subcommand: &str) -> bool {
    TOOLS
        .iter()
        .any(|(name, checks)| *name == tool && checks.contains(&subcommand))
}

/// Logical lines: backslash continuations joined, comment lines dropped.
fn lines(script: &str) -> Vec<String> {
    py::splitlines(&script.replace("\\\n", " "))
        .into_iter()
        .map(py::strip)
        .filter(|line| !line.is_empty() && !line.starts_with('#'))
        .map(str::to_owned)
        .collect()
}

/// `shlex.split(text, comments=True)`; `None` where Python raises `ValueError`.
#[must_use]
pub fn shlex_split(text: &str) -> Option<Vec<String>> {
    let chars: Vec<char> = text.chars().collect();
    let mut at = 0;
    let mut out = Vec::new();
    while let Some(word) = read_token(&chars, &mut at).ok()? {
        out.push(word);
    }
    Some(out)
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum State {
    Space,
    Word,
    Quote(char),
    Escape,
}

const fn is_shell_space(c: char) -> bool {
    matches!(c, ' ' | '\t' | '\r' | '\n')
}

/// A quote or an escape that the text never closes.
struct Unterminated;

/// One token of the POSIX lexer, `None` at the end of the text.
fn read_token(chars: &[char], at: &mut usize) -> Result<Option<String>, Unterminated> {
    let mut state = State::Space;
    let mut token = String::new();
    let mut quoted = false;
    let mut escaped_from: Option<char> = None;
    loop {
        let next = chars.get(*at).copied();
        if next.is_some() {
            *at += 1;
        }
        match state {
            State::Space => match next {
                None => return Ok(None),
                Some(c) if is_shell_space(c) => {
                    if !token.is_empty() || quoted {
                        break;
                    }
                }
                Some('#') => skip_line(chars, at),
                Some('\\') => {
                    escaped_from = None;
                    state = State::Escape;
                }
                Some(c @ ('\'' | '"')) => state = State::Quote(c),
                Some(c) => {
                    token.push(c);
                    state = State::Word;
                }
            },
            State::Quote(q) => {
                quoted = true;
                match next {
                    None => return Err(Unterminated),
                    Some(c) if c == q => state = State::Word,
                    Some('\\') if q == '"' => {
                        escaped_from = Some(q);
                        state = State::Escape;
                    }
                    Some(c) => token.push(c),
                }
            }
            State::Escape => {
                let Some(c) = next else {
                    return Err(Unterminated);
                };
                if let Some(q) = escaped_from
                    && c != q
                    && c != '\\'
                {
                    token.push('\\');
                }
                token.push(c);
                state = escaped_from.map_or(State::Word, State::Quote);
            }
            State::Word => match next {
                None => break,
                Some(c) if is_shell_space(c) => {
                    state = State::Space;
                    if !token.is_empty() || quoted {
                        break;
                    }
                }
                Some('#') => {
                    skip_line(chars, at);
                    state = State::Space;
                    if !token.is_empty() || quoted {
                        break;
                    }
                }
                Some(c @ ('\'' | '"')) => state = State::Quote(c),
                Some('\\') => {
                    escaped_from = None;
                    state = State::Escape;
                }
                Some(c) => token.push(c),
            },
        }
    }
    if token.is_empty() && !quoted {
        Ok(None)
    } else {
        Ok(Some(token))
    }
}

fn skip_line(chars: &[char], at: &mut usize) {
    while let Some(&c) = chars.get(*at) {
        *at += 1;
        if c == '\n' {
            break;
        }
    }
}

/// `shlex.quote`.
#[must_use]
pub fn shlex_quote(word: &str) -> String {
    if word.is_empty() {
        return "''".to_owned();
    }
    let safe = word
        .chars()
        .all(|c| c.is_ascii_alphanumeric() || "_@%+=:,./-".contains(c));
    if safe {
        word.to_owned()
    } else {
        format!("'{}'", word.replace('\'', "'\"'\"'"))
    }
}

/// `shlex.join`.
#[must_use]
pub fn shlex_join(words: &[String]) -> String {
    words
        .iter()
        .map(|w| shlex_quote(w))
        .collect::<Vec<_>>()
        .join(" ")
}

fn words(segment: &str) -> Vec<String> {
    shlex_split(segment).unwrap_or_default()
}

/// Strip env assignments and runners (`uv run`, `uvx`, `pipx run`, `cargo run`) from a line.
fn command(all: &[String]) -> Vec<String> {
    let mut start = 0;
    while all
        .get(start)
        .is_some_and(|w| ENV.is_match(w) || w == "env")
    {
        start += 1;
    }
    let rest = &all[start..];
    let head: Vec<&str> = rest.iter().take(2).map(String::as_str).collect();
    if head == ["cargo", "run"]
        && let Some(cut) = rest.iter().position(|w| w == "--")
    {
        let package = (2..cut.saturating_sub(1))
            .find(|&n| rest[n] == "-p" || rest[n] == "--package")
            .map_or_default(|n| rest[n + 1].as_str());
        let mut out = vec![
            package
                .strip_prefix(&format!("{OWNER}-"))
                .unwrap_or(package)
                .to_owned(),
        ];
        out.extend(rest[cut + 1..].iter().cloned());
        return out;
    }
    let mut j = if head == ["uv", "run"] || head == ["pipx", "run"] {
        2
    } else if head.first() == Some(&"uvx") {
        1
    } else {
        return rest.to_vec();
    };
    while j < rest.len() && rest[j].starts_with('-') {
        j += if VALUE_FLAGS.contains(&rest[j].as_str()) {
            2
        } else {
            1
        };
    }
    rest.get(j..).unwrap_or_default().to_vec()
}

/// Split a line on `&&`, `||`, `|` and `;` outside quotes: (segment, separator); `#` ends it.
fn segments(line: &str) -> Vec<(String, &'static str)> {
    let chars: Vec<char> = line.chars().collect();
    let mut out = Vec::new();
    let mut quote = None;
    let mut start = 0;
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if let Some(q) = quote {
            if c == '\\' && q == '"' {
                i += 1;
            } else if c == q {
                quote = None;
            }
        } else if c == '\'' || c == '"' {
            quote = Some(c);
        } else if c == '\\' {
            i += 1;
        } else if c == '#' && (i == 0 || py::is_space(chars[i - 1])) {
            break;
        } else if let Some(sep) = SEPARATORS.iter().find(|s| {
            let pattern: Vec<char> = s.chars().collect();
            chars[i..].starts_with(&pattern)
        }) {
            out.push((chars[start..i].iter().collect(), *sep));
            i += sep.len();
            start = i;
            continue;
        }
        i += 1;
    }
    let end = i.min(chars.len());
    out.push((chars[start.min(end)..end].iter().collect(), ""));
    out
}

/// Whether `words` (after `||`) make the failure of the command before it harmless.
fn swallows(words: &[String]) -> bool {
    words
        .first()
        .is_some_and(|w| ["true", ":", "echo", "printf"].contains(&w.as_str()))
        || (words.len() >= 2 && words[0] == "exit" && words[1] == "0")
}

fn commands(line: &str) -> Vec<Vec<String>> {
    let line = line.trim_start_matches('@');
    if line.starts_with('-') {
        return Vec::new();
    }
    let parts = segments(line);
    let mut out = Vec::new();
    for (n, (segment, sep)) in parts.iter().enumerate() {
        let all = words(segment);
        if all.iter().any(|w| w == "--warn") {
            continue;
        }
        if *sep == "||" && n + 1 < parts.len() && swallows(&words(&parts[n + 1].0)) {
            continue;
        }
        let cmd = command(&all);
        if !cmd.is_empty() {
            out.push(cmd);
        }
    }
    out
}

/// Recipe name to its lines; a dependency becomes a `just <name>` line.
fn recipes(root: &Path) -> Result<BTreeMap<String, Vec<String>>> {
    let mut out: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for path in imported(root)? {
        let mut current: Option<String> = None;
        for line in py::splitlines(&pyfs::read_lossy(&path)?) {
            if line.starts_with([' ', '\t']) {
                if let Some(entry) = current.as_ref().and_then(|name| out.get_mut(name)) {
                    match entry.last_mut() {
                        Some(last) if last.ends_with('\\') => {
                            let kept = last.strip_suffix('\\').unwrap_or_default().to_owned();
                            *last = format!("{kept} {}", py::strip(line));
                        }
                        _ => entry.push(py::strip(line).to_owned()),
                    }
                }
                continue;
            }
            if let Ok(Some(found)) = RECIPE.captures(line) {
                let deps: Vec<String> = WORD
                    .find_iter(found.name("deps").map_or("", |m| m.as_str()))
                    .map(|m| format!("just {}", m.as_str()))
                    .collect();
                let name = found["name"].to_owned();
                out.entry(name.clone()).or_insert(deps);
                current = Some(name);
            } else if !py::strip(line).is_empty() {
                current = None;
            }
        }
    }
    Ok(out)
}

/// The justfile and the files it reaches through `import` and `mod`, not every `just/*.just`.
fn imported(root: &Path) -> Result<Vec<PathBuf>> {
    let mut pending: std::collections::VecDeque<PathBuf> =
        JUSTFILES.iter().map(|name| root.join(name)).collect();
    let mut seen: Vec<PathBuf> = Vec::new();
    while let Some(path) = pending.pop_front() {
        if seen.contains(&path) || !path.is_file() {
            continue;
        }
        seen.push(path.clone());
        let parent = path.parent().unwrap_or_else(|| Path::new(""));
        for line in py::splitlines(&pyfs::read_lossy(&path)?) {
            if let Some(found) = IMPORT.captures(line) {
                pending.push_back(parent.join(&found["path"]));
            } else if let Some(found) = MOD.captures(line) {
                let name = &found["name"];
                for candidate in [
                    format!("{name}.just"),
                    format!("{name}/mod.just"),
                    format!("{name}/justfile"),
                ] {
                    pending.push_back(parent.join(candidate));
                }
            }
        }
    }
    Ok(seen)
}

/// Names `just` accepts in `folder`: recipes, aliases and modules of its justfile and what it imports.
///
/// # Errors
///
/// A justfile cannot be read.
pub fn recipe_names(folder: &Path) -> Result<BTreeSet<String>> {
    let mut pending: Vec<PathBuf> = JUSTFILES.iter().map(|name| folder.join(name)).collect();
    if folder.join("just").is_dir() {
        pending.extend(pyfs::glob_suffix(&folder.join("just"), ".just"));
    }
    let mut seen: BTreeSet<PathBuf> = BTreeSet::new();
    let mut names = BTreeSet::new();
    while let Some(path) = pending.pop() {
        if seen.contains(&path) || !path.is_file() {
            continue;
        }
        seen.insert(path.clone());
        let parent = path.parent().unwrap_or_else(|| Path::new(""));
        for line in py::splitlines(&pyfs::read_lossy(&path)?) {
            if let Some(found) = IMPORT.captures(line) {
                pending.push(parent.join(&found["path"]));
            }
            if let Some(found) = ALIAS.captures(line).or_else(|| MOD.captures(line)) {
                names.insert(found["name"].to_owned());
            } else if let Ok(Some(found)) = HEAD.captures(line) {
                names.insert(found["name"].to_owned());
            }
        }
    }
    Ok(names)
}

enum Item {
    Tool(String),
    Run(String),
}

/// A published ecosystem hook as a tool, a local one as a line to run.
fn hooks(root: &Path) -> Result<Vec<Item>> {
    let mut out = Vec::new();
    for name in CONFIGS {
        let config = pyfs::yaml_mapping(&root.join(name));
        for repo in yv::dicts(config.get("repos")) {
            let url = yv::py_str_or(repo.get("repo"), "");
            let url = url.strip_suffix('/').unwrap_or(&url);
            let url = url.strip_suffix(".git").unwrap_or(url);
            for hook in yv::dicts(repo.get("hooks")) {
                let stages = hook
                    .get("stages")
                    .filter(|v| v.truthy())
                    .or_else(|| config.get("default_stages"));
                let args: Vec<String> = yv::iterate_or_empty(hook.get("args"))?
                    .iter()
                    .map(Value::py_str)
                    .collect();
                let manual = stages.and_then(Value::as_seq).is_some_and(|items| {
                    items.len() == 1 && matches!(&items[0], Value::Str(s) if s == "manual")
                });
                if manual || args.iter().any(|a| a == "--warn") {
                    continue;
                }
                if let Some(entry) = hook.get("entry") {
                    let mut all = words(&entry.py_str());
                    all.extend(args);
                    out.push(Item::Run(shlex_join(&all)));
                    continue;
                }
                let tool = url.rsplit('/').next().unwrap_or(url);
                if url.ends_with(&format!("github.com/{OWNER}/{tool}"))
                    && yv::text(hook.get("id")) == Some(tool)
                {
                    out.push(Item::Tool(tool.to_owned()));
                }
            }
        }
    }
    Ok(out)
}

/// Whether an `if:` is always false: the YAML boolean, `false` or `${{ false }}`.
fn disabled(condition: Option<&Value>) -> bool {
    match condition {
        Some(Value::Bool(false)) => true,
        Some(Value::Str(text)) => FALSE.is_match(py::strip(text)),
        _ => false,
    }
}

fn truthy(value: Option<&Value>) -> bool {
    value.is_some_and(Value::truthy)
}

/// The steps of the workflows that run on their own.
fn steps(root: &Path) -> Vec<Item> {
    let mut out = Vec::new();
    let folder = root.join(".github").join("workflows");
    if !folder.is_dir() {
        return out;
    }
    let mut files = pyfs::glob_suffix(&folder, ".yml");
    files.extend(pyfs::glob_suffix(&folder, ".yaml"));
    files.sort();
    for path in files {
        let data = pyfs::yaml_mapping(&path);
        let on = data.get("on").or_else(|| yv::get_true(&data));
        let events: Vec<String> = match on {
            Some(Value::Str(text)) => vec![text.clone()],
            Some(Value::Seq(items)) => items.iter().map(Value::py_str).collect(),
            Some(Value::Map(map)) => map.keys().map(Value::py_str).collect(),
            _ => Vec::new(),
        };
        if !events.iter().any(|e| CI_EVENTS.contains(&e.as_str())) {
            continue;
        }
        let jobs: Vec<Value> = match data.get("jobs") {
            Some(Value::Map(map)) => map.values().cloned().collect(),
            _ => Vec::new(),
        };
        for job in yv::dicts(Some(&Value::Seq(jobs))) {
            if truthy(job.get("continue-on-error")) || disabled(job.get("if")) {
                continue;
            }
            for step in yv::dicts(job.get("steps")) {
                if truthy(step.get("continue-on-error")) || disabled(step.get("if")) {
                    continue;
                }
                let uses = yv::py_str_or(step.get("uses"), "");
                let uses = uses.split('@').next().unwrap_or_default();
                let updates = yv::map(step.get("with")).is_some_and(|options| {
                    yv::text(options.get("mode")) == Some("masthead-update")
                });
                if let Some(tool) = uses.strip_prefix(&format!("{OWNER}/"))
                    && !updates
                {
                    out.push(Item::Tool(tool.to_owned()));
                }
                for line in lines(&yv::py_str_or(step.get("run"), "")) {
                    out.push(Item::Run(line));
                }
            }
        }
    }
    out
}

/// The tools of [`TOOLS`] that a hook or a workflow of the repo really runs as a check.
///
/// # Errors
///
/// A file cannot be read, or a hook has a value Python cannot iterate.
pub fn wired(root: &Path) -> Result<BTreeSet<String>> {
    let mut found = BTreeSet::new();
    let mut pending = hooks(root)?;
    pending.extend(steps(root));
    let all = recipes(root)?;
    let mut seen = BTreeSet::new();
    while let Some(item) = pending.pop() {
        let value = match item {
            Item::Tool(name) => {
                found.insert(name);
                continue;
            }
            Item::Run(value) => value,
        };
        for cmd in commands(&value) {
            let head = cmd[0].rsplit('/').next().unwrap_or_default().to_owned();
            if head == "just" {
                for name in &cmd[1..] {
                    if let Some(body) = all.get(name)
                        && seen.insert(name.clone())
                    {
                        pending.extend(body.iter().cloned().map(Item::Run));
                    }
                }
            } else if cmd.len() > 1
                && is_check(&head, &cmd[1])
                && !cmd.iter().any(|w| WRITES.contains(&w.as_str()))
            {
                found.insert(head);
            }
        }
    }
    found.retain(|name| is_tool(name));
    Ok(found)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn split(text: &str) -> Vec<String> {
        shlex_split(text).unwrap_or_default()
    }

    #[test]
    fn shlex_matches_python() {
        assert_eq!(split("a 'b c' \"d e\" f\\ g"), ["a", "b c", "d e", "f g"]);
        assert_eq!(split("a # comment"), ["a"]);
        assert_eq!(split("a''b"), ["ab"]);
        assert_eq!(split("''"), [""]);
        assert_eq!(split("\"a\\\"b\" \"c\\nd\""), ["a\"b", "c\\nd"]);
        assert_eq!(shlex_split("'open"), None);
        assert_eq!(shlex_split("trail\\"), None);
    }

    #[test]
    fn shlex_quotes_like_python() {
        assert_eq!(shlex_quote("a b"), "'a b'");
        assert_eq!(shlex_quote(""), "''");
        assert_eq!(shlex_quote("a-b/c.d"), "a-b/c.d");
        assert_eq!(shlex_quote("it's"), "'it'\"'\"'s'");
    }

    #[test]
    fn splits_segments_outside_quotes() {
        let parts = segments("a && b '||' c | d # no");
        let heads: Vec<&str> = parts.iter().map(|(s, _)| s.trim()).collect();
        assert_eq!(heads, ["a", "b '||' c", "d"]);
    }

    #[test]
    fn strips_runners() {
        let all = split("FOO=1 uv run --python 3.14 dossier check");
        assert_eq!(command(&all), ["dossier", "check"]);
        let cargo = split("cargo run -p evocaslab-needs -- check");
        assert_eq!(command(&cargo), ["needs", "check"]);
    }

    #[test]
    fn swallowed_failures_do_not_count() {
        let found = commands("dossier check || true");
        assert_eq!(found, vec![vec!["true".to_owned()]]);
        assert_eq!(commands("-dossier check"), Vec::<Vec<String>>::new());
    }
}
