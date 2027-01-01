//! Names of the tests a repo has, read from its test files (and Rust inline test modules).

use std::collections::HashSet;
use std::fs;
use std::path::Path;
use std::sync::LazyLock;

use fancy_regex::Regex as Fancy;
use needs_core::py;
use regex::Regex;

use crate::pat::{fancy, re};
use crate::pyfs;

const TEST_DIRS: [&str; 4] = ["tests", "test", "__tests__", "spec"];
const SKIP_DIRS: [&str; 7] = [
    ".git",
    ".venv",
    "node_modules",
    "target",
    "dist",
    "build",
    ".worktrees",
];

static TEST_FILE: LazyLock<Regex> =
    LazyLock::new(|| re(r"(?:^test_.*\.py$|_test\.(?:py|go|rs)$|\.(?:test|spec)\.[cm]?[jt]sx?$)"));
static DEF: LazyLock<Regex> =
    LazyLock::new(|| re(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:def|fn|func)\s+(\w+)"));
static RUST_TEST_ATTR: LazyLock<Regex> = LazyLock::new(|| re(r"^#\[\s*(?:\w+::)*test\b"));
static SKIP_ATTR: LazyLock<Regex> =
    LazyLock::new(|| re(r"^(?:#\[\s*ignore\b|@pytest\.mark\.skip)"));
static JS_CASE: LazyLock<Fancy> =
    LazyLock::new(|| fancy(r#"\b(?:it|test)(\.\w+)?\s*\(\s*(['"`])(.+?)\2"#));
static SHELL_DEF: LazyLock<Regex> =
    LazyLock::new(|| re(r"(?m)^[ \t]*(?:function[ \t]+([\w-]+)|([\w-]+)[ \t]*\(\))"));

/// Opened minus closed brackets on a line, outside strings and trailing comments.
/// `//` starts a comment in Rust only: in Python it divides.
fn bracket_balance(line: &str, rust: bool) -> i32 {
    let mut balance = 0;
    let mut quote = None;
    let mut chars = line.chars().peekable();
    while let Some(c) = chars.next() {
        match (quote, c) {
            (Some(_), '\\') => {
                chars.next();
            }
            (Some(q), _) if c == q => quote = None,
            (Some(_), _) => {}
            (None, '"' | '\'') => quote = Some(c),
            (None, '#') if !rust => break,
            (None, '/') if rust && chars.peek() == Some(&'/') => break,
            (None, '(' | '[' | '{') => balance += 1,
            (None, ')' | ']' | '}') => balance -= 1,
            (None, _) => {}
        }
    }
    balance
}

pub(super) fn scan_defs(text: &str, tests_only: bool) -> (HashSet<String>, HashSet<String>) {
    let mut live = HashSet::new();
    let mut skipped = HashSet::new();
    let mut attrs: Vec<&str> = Vec::new();
    // Brackets still open in the last attribute: its continuation lines belong to it.
    let mut depth = 0;
    for line in py::splitlines(text) {
        let stripped = py::strip(line);
        let def = DEF.captures(line);
        // A definition ends an attribute whose brackets were miscounted.
        if def.is_some() {
            depth = 0;
        }
        let opens = depth == 0 && (stripped.starts_with("#[") || stripped.starts_with('@'));
        if opens {
            attrs.push(stripped);
        }
        if opens || depth > 0 {
            let rust = attrs.last().is_some_and(|a| a.starts_with('#'));
            depth = (depth + bracket_balance(stripped, rust)).max(0);
            continue;
        }
        if let Some(caps) = def
            && let Some(name) = caps.get(1).map(|m| m.as_str().to_owned())
        {
            let marked = attrs.iter().any(|a| RUST_TEST_ATTR.is_match(a));
            if marked || !tests_only {
                if attrs.iter().any(|a| SKIP_ATTR.is_match(a)) {
                    skipped.insert(name);
                } else {
                    live.insert(name);
                }
            }
        }
        if !stripped.is_empty() && !stripped.starts_with("//") && !stripped.starts_with('#') {
            attrs.clear();
        }
    }
    (live, skipped)
}

pub(super) fn scan_cases(text: &str) -> (HashSet<String>, HashSet<String>) {
    let mut live = HashSet::new();
    let mut skipped = HashSet::new();
    for caps in JS_CASE.captures_iter(text).flatten() {
        let Some(name) = caps.get(3).map(|m| m.as_str().to_owned()) else {
            continue;
        };
        let suffix = caps.get(1).map(|m| m.as_str());
        if matches!(suffix, Some(".skip" | ".todo")) {
            skipped.insert(name);
        } else {
            live.insert(name);
        }
    }
    (live, skipped)
}

pub(super) fn scan_shell(text: &str) -> (HashSet<String>, HashSet<String>) {
    let live = SHELL_DEF
        .captures_iter(text)
        .filter_map(|caps| {
            caps.get(1)
                .or_else(|| caps.get(2))
                .map(|m| m.as_str().to_owned())
        })
        .collect();
    (live, HashSet::new())
}

fn walk_dir(root: &Path, dir: &Path, live: &mut HashSet<String>, skipped: &mut HashSet<String>) {
    let Ok(entries) = fs::read_dir(dir) else {
        return;
    };
    for entry in entries.flatten() {
        let path = entry.path();
        let file_name = entry.file_name();
        let name = file_name.to_string_lossy();
        if entry.file_type().is_ok_and(|kind| kind.is_dir()) {
            if !SKIP_DIRS.contains(&name.as_ref()) {
                walk_dir(root, &path, live, skipped);
            }
            continue;
        }
        if !path.is_file() {
            continue;
        }
        let Ok(rel) = path.strip_prefix(root) else {
            continue;
        };
        let parts: Vec<String> = rel
            .iter()
            .map(|part| part.to_string_lossy().into_owned())
            .collect();
        if parts.iter().any(|part| SKIP_DIRS.contains(&part.as_str())) {
            continue;
        }
        let in_test_dir = parts
            .iter()
            .rev()
            .skip(1)
            .any(|part| TEST_DIRS.contains(&part.as_str()));
        let ext = pyfs::suffix(&path);
        let is_test_file = TEST_FILE.is_match(&name)
            || (in_test_dir && matches!(ext.as_str(), ".py" | ".rs" | ".ts" | ".js" | ".sh"));
        if !is_test_file && ext != ".rs" {
            continue;
        }
        let Ok(text) = pyfs::read_text(&path) else {
            continue;
        };
        let mut found = Vec::new();
        if ext == ".sh" {
            found.push(scan_shell(&text));
        } else {
            found.push(scan_defs(&text, !is_test_file));
            if is_test_file {
                found.push(scan_cases(&text));
            }
        }
        for (lv, sk) in found {
            live.extend(lv);
            skipped.extend(sk);
        }
    }
}

/// Names of tests that run, and of tests that exist but are skipped or ignored.
pub(super) fn names(root: &Path) -> (HashSet<String>, HashSet<String>) {
    let mut live = HashSet::new();
    let mut skipped = HashSet::new();
    walk_dir(root, root, &mut live, &mut skipped);
    skipped.retain(|name| !live.contains(name));
    (live, skipped)
}

#[cfg(test)]
mod tests {
    use super::scan_defs;

    #[test]
    fn a_multi_line_attribute_stays_open_over_its_continuation_lines() {
        let py = "@pytest.mark.skip(\n    reason=\"later :)\",  # ) too\n)\ndef test_later():\n";
        let (live, skipped) = scan_defs(py, false);
        assert!(skipped.contains("test_later") && !live.contains("test_later"));

        let rs = "#[tokio::test(\n    flavor = \"multi_thread\"\n)]\nasync fn runs() {}\n";
        assert!(scan_defs(rs, true).0.contains("runs"));

        let halved =
            "@pytest.mark.parametrize(\"x\", range(9 // 2))\n@pytest.mark.skip\ndef test_half():\n";
        assert!(scan_defs(halved, false).1.contains("test_half"));
    }

    #[test]
    fn a_go_test_is_a_definition() {
        let (live, _) = scan_defs("func TestRun(t *testing.T) {}\n", false);
        assert!(live.contains("TestRun"));
    }
}
