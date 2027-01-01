//! `agents`: what the agent files (AGENTS.md, CLAUDE.md) name still exists.

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use fancy_regex::Regex as Fancy;
use needs_core::py;
use regex::Regex;

use crate::error::Result;
use crate::model::CheckResult;
use crate::pat::{fancy, full, re};
use crate::{config, pyfs, text, wiring};

const NAME: &str = "agents";
const AGENT_FILES: [&str; 2] = ["AGENTS.md", "CLAUDE.md"];
const SKIP_DIRS: [&str; 9] = [
    ".git",
    ".venv",
    ".worktrees",
    "worktrees",
    "node_modules",
    "target",
    "dist",
    "fixtures",
    "templates",
];
const BEFORE: usize = 80;
const AFTER: usize = 40;
const EXAMPLES: [&str; 2] = ["x", "x-y"];

static SPAN: LazyLock<Fancy> = LazyLock::new(|| fancy(r"(?<!`)`([^`\n]+)`(?!`)"));
static SPLIT: LazyLock<Regex> = LazyLock::new(|| re(r"&&|\|\||\||;"));
static ENV: LazyLock<Regex> = LazyLock::new(|| re(r"^[A-Za-z_]\w*="));
static RECIPE_NAME: LazyLock<Regex> = LazyLock::new(|| full(r"[A-Za-z_][\w-]*"));
static SCRIPT: LazyLock<Regex> = LazyLock::new(|| full(r"(?:\./)?scripts/[\w./-]+"));
static PATH_PAT: LazyLock<Regex> =
    LazyLock::new(|| full(r"(?:\./|\.\./)*\.?[\w-][\w.-]*(?:/\.?[\w-][\w.-]*)*/?"));
static PLACEHOLDER: LazyLock<Regex> = LazyLock::new(|| re(r"YYMMDD|YYYY|X\.Y\.Z|\.\.\."));
static SCHEMES: LazyLock<Regex> = LazyLock::new(|| re(r"(?i)^[a-z][a-z0-9+.-]*:"));
static LINE_SUFFIX: LazyLock<Regex> = LazyLock::new(|| re(r"(?::\d+)+$"));
static ELSEWHERE: LazyLock<Regex> = LazyLock::new(|| re(r"\bHQ\b|~/|\b(?:an)?other repo\b"));
static KEY_LINE: LazyLock<Regex> =
    LazyLock::new(|| full(r"(?:[-*]\s+)?\**(Gate|Test layers)\**\s*:\**\s*(.+?)\s*"));

#[derive(Clone, Copy, PartialEq, Eq)]
enum TokenKind {
    Link,
    Span,
    Fence,
}

struct Token {
    line: usize,
    text: String,
    kind: TokenKind,
    elsewhere: bool,
}

struct Ignore<'a> {
    root: &'a Path,
    patterns: HashMap<PathBuf, Vec<String>>,
}

impl<'a> Ignore<'a> {
    fn new(root: &'a Path) -> Self {
        Self {
            root,
            patterns: HashMap::new(),
        }
    }

    fn patterns_of(&mut self, folder: &Path) -> &[String] {
        if !self.patterns.contains_key(folder) {
            let path = folder.join(".gitignore");
            let list = if path.is_file() {
                let raw = pyfs::read_lossy(&path).unwrap_or_default();
                py::splitlines(&raw)
                    .into_iter()
                    .filter(|ln| {
                        !py::strip(ln).is_empty()
                            && !ln.trim_start_matches(py::is_space).starts_with(['#', '!'])
                    })
                    .map(|ln| py::strip(ln).trim_end_matches('/').to_owned())
                    .collect()
            } else {
                Vec::new()
            };
            self.patterns.insert(folder.to_path_buf(), list);
        }
        self.patterns.get(folder).map_or(&[], Vec::as_slice)
    }

    fn is_ignored(&mut self, path: &Path) -> bool {
        let Ok(rel) = path.strip_prefix(self.root) else {
            return false;
        };
        let parts: Vec<String> = rel
            .iter()
            .map(|part| part.to_string_lossy().into_owned())
            .collect();
        for depth in 0..parts.len() {
            let mut folder = self.root.to_path_buf();
            for part in &parts[..depth] {
                folder.push(part);
            }
            let rest = &parts[depth..];
            let patterns = self.patterns_of(&folder).to_vec();
            for pattern in patterns {
                let anchored = pattern.contains('/');
                let pat = pattern.trim_start_matches('/');
                if anchored {
                    let mut prefix = String::new();
                    for (idx, part) in rest.iter().enumerate() {
                        if idx > 0 {
                            prefix.push('/');
                        }
                        prefix.push_str(part);
                        if fnmatch(&prefix, pat) {
                            return true;
                        }
                    }
                } else if rest.iter().any(|name| fnmatch(name, pat)) {
                    return true;
                }
            }
        }
        false
    }
}

/// Python `fnmatch.fnmatch` on POSIX (case-sensitive).
fn fnmatch(name: &str, pattern: &str) -> bool {
    let mut regex = String::from(r"\A(?s:");
    let chars: Vec<char> = pattern.chars().collect();
    let mut i = 0;
    while i < chars.len() {
        match chars[i] {
            '*' => regex.push_str(".*"),
            '?' => regex.push('.'),
            '[' => {
                let mut j = i + 1;
                if j < chars.len() && chars[j] == '!' {
                    j += 1;
                }
                if j < chars.len() && chars[j] == ']' {
                    j += 1;
                }
                while j < chars.len() && chars[j] != ']' {
                    j += 1;
                }
                if j >= chars.len() {
                    regex.push_str(r"\[");
                } else {
                    let inner: String = chars[i + 1..j].iter().collect();
                    let escaped = inner.replace('\\', r"\\");
                    regex.push('[');
                    if let Some(rest) = escaped.strip_prefix('!') {
                        regex.push('^');
                        regex.push_str(rest);
                    } else if escaped.starts_with('^') {
                        regex.push('\\');
                        regex.push_str(&escaped);
                    } else {
                        regex.push_str(&escaped);
                    }
                    regex.push(']');
                    i = j;
                }
            }
            c => regex.push_str(&regex::escape(&c.to_string())),
        }
        i += 1;
    }
    regex.push_str(r")\z");
    Regex::new(&regex).is_ok_and(|compiled| compiled.is_match(name))
}

fn walk_agents(here: &Path, ignored: &mut Ignore<'_>, found: &mut Vec<PathBuf>) {
    let Ok(entries) = fs::read_dir(here) else {
        return;
    };
    let mut dirs = Vec::new();
    let mut files = HashSet::new();
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        if entry.file_type().is_ok_and(|kind| kind.is_dir()) {
            let sub = here.join(&name);
            if !SKIP_DIRS.contains(&name.as_str())
                && !sub.join(".git").exists()
                && !ignored.is_ignored(&sub)
            {
                dirs.push(name);
            }
        } else {
            files.insert(name);
        }
    }
    for name in AGENT_FILES {
        if files.contains(name) {
            found.push(here.join(name));
        }
    }
    dirs.sort();
    for dir in dirs {
        walk_agents(&here.join(dir), ignored, found);
    }
}

fn agent_files(root: &Path) -> Vec<PathBuf> {
    let mut ignored = Ignore::new(root);
    let mut found = Vec::new();
    walk_agents(root, &mut ignored, &mut found);
    found.sort_by(|a, b| {
        a.components()
            .count()
            .cmp(&b.components().count())
            .then_with(|| a.cmp(b))
    });
    found
}

fn elsewhere(before: &str, line: &str, byte_start: usize, byte_end: usize) -> bool {
    let before_chars = before.chars().count();
    let offset = before_chars + 1;
    let char_start = line.get(..byte_start).map_or(0, |s| s.chars().count());
    let char_end = line
        .get(..byte_end)
        .map_or(char_start, |s| s.chars().count());
    let lo = (offset + char_start).saturating_sub(BEFORE);
    let hi = offset + char_end + AFTER;
    let joined = format!("{before} {line}");
    let around: String = joined.chars().skip(lo).take(hi - lo).collect();
    ELSEWHERE.is_match(&around)
}

fn tokens(content: &str) -> Vec<Token> {
    let mut out = Vec::new();
    let mut fence = text::Fence::default();
    let mut before = "";
    for (idx, line) in py::splitlines(content).into_iter().enumerate() {
        let number = idx + 1;
        let was_open = fence.is_open();
        let fenced = fence.contains(line);
        if was_open != fence.is_open() {
            before = line;
            continue;
        }
        if fenced {
            out.push(Token {
                line: number,
                text: py::strip(line).to_owned(),
                kind: TokenKind::Fence,
                elsewhere: false,
            });
        } else {
            for caps in SPAN.captures_iter(line).flatten() {
                if let (Some(full_match), Some(inner)) = (caps.get(0), caps.get(1)) {
                    let away = elsewhere(before, line, full_match.start(), full_match.end());
                    out.push(Token {
                        line: number,
                        text: py::strip(inner.as_str()).to_owned(),
                        kind: TokenKind::Span,
                        elsewhere: away,
                    });
                }
            }
            let stripped = SPAN.replace_all(line, "");
            for target in text::inline_links(&stripped) {
                out.push(Token {
                    line: number,
                    text: target,
                    kind: TokenKind::Link,
                    elsewhere: false,
                });
            }
        }
        before = line;
    }
    out
}

fn commands(text: &str) -> Vec<Vec<String>> {
    let head = text.split(" #").next().unwrap_or(text);
    let head = head.strip_prefix("$ ").unwrap_or(head);
    let mut out = Vec::new();
    for segment in SPLIT.split(head) {
        let collected: Vec<&str> = py::split_words(segment).collect();
        let mut words = collected.as_slice();
        while let Some((&first, rest)) = words.split_first()
            && (ENV.is_match(first) || first == "env")
        {
            words = rest;
        }
        if !words.is_empty() {
            out.push(words.iter().copied().map(str::to_owned).collect());
        }
    }
    out
}

fn justfile_dir(start: &Path, root: &Path) -> Option<PathBuf> {
    for folder in start.ancestors() {
        if wiring::JUSTFILES
            .iter()
            .any(|name| folder.join(name).is_file())
        {
            return Some(folder.to_path_buf());
        }
        if folder == root {
            break;
        }
    }
    None
}

fn exists(target: &str, here: &Path, root: &Path) -> Option<PathBuf> {
    for base in [here, root] {
        let path = base.join(target);
        if path.exists() {
            return Some(path);
        }
    }
    None
}

fn link_problem(target: &str, here: &Path, root: &Path, ignored: &mut Ignore<'_>) -> String {
    let path = target.split('#').next().unwrap_or_default();
    let path = path.split('?').next().unwrap_or_default();
    if path.is_empty() || SCHEMES.is_match(path) || path.starts_with(['/', '~', '<']) {
        return String::new();
    }
    let dest = pyfs::normpath(&here.join(path));
    if !dest.starts_with(root) || dest.exists() || ignored.is_ignored(&dest) {
        return String::new();
    }
    format!("dead link `{target}`")
}

fn path_problem(text: &str, here: &Path, root: &Path, ignored: &mut Ignore<'_>) -> String {
    let base = text.split('#').next().unwrap_or_default();
    let target = LINE_SUFFIX.replace(base, "");
    if !target.contains('/') || !PATH_PAT.is_match(&target) || PLACEHOLDER.is_match(&target) {
        return String::new();
    }
    let clean = target.strip_prefix("./").unwrap_or(&target);
    let first = clean.split('/').next().unwrap_or_default();
    if first != ".." && !here.join(first).is_dir() && !root.join(first).is_dir() {
        return String::new();
    }
    if exists(clean, here, root).is_some()
        || ignored.is_ignored(&here.join(clean))
        || ignored.is_ignored(&root.join(clean))
    {
        return String::new();
    }
    if first == ".." && !pyfs::normpath(&here.join(clean)).starts_with(root) {
        return String::new();
    }
    format!("dead path `{text}`")
}

fn is_executable(path: &Path) -> bool {
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::metadata(path).is_ok_and(|meta| meta.permissions().mode() & 0o111 != 0)
    }
    #[cfg(not(unix))]
    {
        path.is_file()
    }
}

fn script_problem(
    word: &str,
    run: bool,
    here: &Path,
    root: &Path,
    ignored: &mut Ignore<'_>,
) -> String {
    if !SCRIPT.is_match(word) || PLACEHOLDER.is_match(word) {
        return String::new();
    }
    let clean = word.strip_prefix("./").unwrap_or(word);
    let Some(path) = exists(clean, here, root) else {
        let hidden = ignored.is_ignored(&here.join(word)) || ignored.is_ignored(&root.join(word));
        return if hidden {
            String::new()
        } else {
            format!("missing script `{word}`")
        };
    };
    if run && path.is_file() && !is_executable(&path) {
        return format!("script `{word}` is not executable");
    }
    String::new()
}

fn command_problems(
    token: &Token,
    here: &Path,
    root: &Path,
    ignored: &mut Ignore<'_>,
) -> Result<Vec<String>> {
    let mut out = Vec::new();
    for words in commands(&token.text) {
        if words[0] == "just"
            && let Some(name) = words.get(1)
            && RECIPE_NAME.is_match(name)
            && let Some(folder) = justfile_dir(here, root)
        {
            let known = name.ends_with('-') || EXAMPLES.contains(&name.as_str());
            if !known && !wiring::recipe_names(&folder)?.contains(name.as_str()) {
                out.push(format!("no recipe `just {name}`"));
            }
        }
        for (index, word) in words.iter().enumerate() {
            let run = index == 0 && (token.kind == TokenKind::Fence || words.len() > 1);
            let problem = script_problem(word, run, here, root, ignored);
            if !problem.is_empty() {
                out.push(problem);
            }
        }
    }
    Ok(out)
}

fn findings(path: &Path, root: &Path, ignored: &mut Ignore<'_>) -> Result<Vec<(usize, String)>> {
    let here = path.parent().unwrap_or(root);
    let content = pyfs::read_lossy(path)?;
    let all_tokens = tokens(&content);
    let foreign: HashSet<String> = all_tokens
        .iter()
        .filter(|t| t.elsewhere)
        .map(|t| t.text.clone())
        .collect();
    let mut out = Vec::new();
    let mut seen = HashSet::new();
    for token in &all_tokens {
        if foreign.contains(&token.text) {
            continue;
        }
        if token.kind == TokenKind::Link {
            let problem = link_problem(&token.text, here, root, ignored);
            if !problem.is_empty() && seen.insert((token.line, problem.clone())) {
                out.push((token.line, problem));
            }
            continue;
        }
        let cmd_problems = command_problems(token, here, root, ignored)?;
        for problem in &cmd_problems {
            if seen.insert((token.line, problem.clone())) {
                out.push((token.line, problem.clone()));
            }
        }
        if token.kind == TokenKind::Span && !token.text.contains(' ') && cmd_problems.is_empty() {
            let problem = path_problem(&token.text, here, root, ignored);
            if !problem.is_empty() && seen.insert((token.line, problem.clone())) {
                out.push((token.line, problem));
            }
        }
    }
    Ok(out)
}

fn rules(path: &Path) -> Result<Vec<(String, usize, String)>> {
    let content = pyfs::read_lossy(path)?;
    let mut out: Vec<(String, usize, String)> = Vec::new();
    let mut section = String::new();
    let mut fence = text::Fence::default();
    for (idx, line) in py::splitlines(&content).into_iter().enumerate() {
        let number = idx + 1;
        let was_open = fence.is_open();
        let fenced = fence.contains(line);
        if was_open != fence.is_open() {
            continue;
        }
        let heading = if fenced { None } else { text::heading(line) };
        if let Some((_, title)) = heading {
            section = py::strip(&title).to_lowercase();
        } else if fenced {
            if section == "gate"
                && !py::strip(line).is_empty()
                && !line.trim_start_matches(py::is_space).starts_with('#')
                && !out.iter().any(|(k, _, _)| k == "gate")
            {
                let value = py::strip(line.split(" #").next().unwrap_or(line)).to_owned();
                out.push(("gate".to_owned(), number, value));
            }
        } else if let Some(caps) = KEY_LINE.captures(line)
            && let (Some(key), Some(raw_val)) = (caps.get(1), caps.get(2))
        {
            let key = key.as_str().to_lowercase();
            if !out.iter().any(|(k, _, _)| k == &key) {
                let value = raw_val.as_str().trim_matches(['`', '.', ' ']).to_owned();
                out.push((key, number, value));
            }
        }
    }
    Ok(out)
}

fn contradictions(files: &[PathBuf], root: &Path) -> Result<Vec<String>> {
    let agents: Vec<(&Path, &PathBuf)> = files
        .iter()
        .filter(|p| pyfs::name(p) == "AGENTS.md")
        .filter_map(|p| p.parent().map(|dir| (dir, p)))
        .collect();
    let by_dir: HashMap<&Path, &PathBuf> = agents.iter().copied().collect();
    let mut warnings = Vec::new();
    for (folder, child) in &agents {
        let Some(above) = folder
            .ancestors()
            .skip(1)
            .filter(|f| f.starts_with(root))
            .find_map(|f| by_dir.get(f).copied())
        else {
            continue;
        };
        let parent_rules = rules(above)?;
        for (key, number, value) in rules(child)? {
            if let Some((_, p_line, p_val)) = parent_rules.iter().find(|(k, _, _)| k == &key)
                && p_val != &value
            {
                warnings.push(format!(
                    "{}:{number}: {key} `{value}` differs from `{p_val}` in {}:{p_line}",
                    text::rel(root, child),
                    text::rel(root, above)
                ));
            }
        }
    }
    Ok(warnings)
}

fn exemption(root: &Path) -> String {
    config::load(root)
        .ok()
        .and_then(|doc| doc.part(NAME).map(|part| part.exempt.clone()))
        .unwrap_or_default()
}

pub(super) fn check(root: &Path) -> Result<CheckResult> {
    let files = agent_files(root);
    if files.is_empty() {
        let reason = exemption(root);
        return Ok(if reason.is_empty() {
            CheckResult::unknown(NAME, "no AGENTS.md or CLAUDE.md to check")
        } else {
            CheckResult::not_applicable(
                NAME,
                format!(
                    "no AGENTS.md or CLAUDE.md; dossier.yaml exempts the agents part: {reason}"
                ),
            )
        });
    }
    let mut ignored = Ignore::new(root);
    let mut found = Vec::new();
    for path in &files {
        for (line, problem) in findings(path, root, &mut ignored)? {
            found.push(format!("{}:{line}: {problem}", text::rel(root, path)));
        }
    }
    let warnings = contradictions(&files, root)?;
    let tail = if warnings.is_empty() {
        String::new()
    } else {
        format!("; {} warning(s): {}", warnings.len(), warnings.join("; "))
    };
    if !found.is_empty() {
        return Ok(CheckResult::fail(
            NAME,
            format!("{} finding(s): {}{tail}", found.len(), found.join("; ")),
        ));
    }
    Ok(CheckResult::ok(
        NAME,
        format!("what {} agent file(s) name exists{tail}", files.len()),
    ))
}
