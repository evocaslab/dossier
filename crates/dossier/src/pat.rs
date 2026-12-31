//! Compiled constant patterns: a failure to compile is a bug that the unit tests find.

use fancy_regex::Regex as Fancy;
use regex::Regex;

#[expect(
    clippy::panic,
    reason = "the patterns are constants; a failure is a bug caught by the unit tests"
)]
fn never(pattern: &str) -> ! {
    panic!("a constant pattern failed to compile: {pattern}")
}

/// A pattern of the `regex` crate (no look-around, no back-references).
pub(crate) fn re(pattern: &str) -> Regex {
    Regex::new(pattern).unwrap_or_else(|_| never(pattern))
}

/// A pattern with look-around or back-references, as Python's `re` allows them.
pub(crate) fn fancy(pattern: &str) -> Fancy {
    Fancy::new(pattern).unwrap_or_else(|_| never(pattern))
}

/// `pattern` matched against the whole text, Python's `re.fullmatch`.
pub(crate) fn full(pattern: &str) -> Regex {
    re(&format!(r"\A(?:{pattern})\z"))
}
