//! Icons in the headings of README.md: one sign per meaning, at the end of a heading, and nowhere else.

use std::sync::LazyLock;

use regex::Regex;

use crate::pat::re;
use crate::text;

/// What a heading is about, and its sign. Each sign is one code point: a variation selector would stay in the anchor.
static SIGNS: LazyLock<[(Regex, &str); 11]> = LazyLock::new(|| {
    [
        (r"install(?:ation|ing)?", "📦"),
        (r"use with ai agents", "🤖"),
        (
            r"use|using|usage|quick ?start|getting started|how to use",
            "🚀",
        ),
        (r"docs|documentation|read on|read more|learn more", "📚"),
        (r"why", "💡"),
        (r"configuration|configure|settings", "🔧"),
        (r"needs|requirements", "🧰"),
        (r"contributing|contribute|development|develop", "🤝"),
        (r"security", "🔒"),
        (r"changelog|changes", "📝"),
        (r"licen[cs]e", "📄"),
    ]
    .map(|(words, sign)| (re(&format!(r"(?i)\A(?:{words})\b")), sign))
});

static EMOJI: LazyLock<Regex> =
    LazyLock::new(|| re(r"\p{Emoji_Presentation}|\p{Extended_Pictographic}\x{FE0F}"));
static LAST: LazyLock<Regex> = LazyLock::new(|| {
    re(r"\A[^\s].* (?:\p{Emoji_Presentation}|\p{Extended_Pictographic}\x{FE0F})\z")
});

/// The sign of a heading's meaning; `None` for a meaning outside the table.
fn sign(heading: &str) -> Option<&'static str> {
    SIGNS
        .iter()
        .find(|(words, _)| words.is_match(heading))
        .map(|(_, sign)| *sign)
}

/// What is wrong with the sign of one `##` heading.
fn heading_problem(heading: &str) -> Option<String> {
    let found: Vec<&str> = EMOJI.find_iter(heading).map(|m| m.as_str()).collect();
    if found.len() > 1 || (found.len() == 1 && !LAST.is_match(heading)) {
        return Some(format!("`{heading}`: one icon, after the words"));
    }
    let want = sign(heading)?;
    (found != [want]).then(|| format!("`{heading}`: end it with {want}"))
}

/// Heading problems first, then the lines of running text that hold an emoji. `prose` has one entry per line.
pub(super) fn problems(content: &str, prose: &[String]) -> Vec<String> {
    let mut out: Vec<String> = text::sections(content, 2)
        .iter()
        .filter_map(|(heading, _)| heading_problem(heading))
        .collect();
    out.extend(
        prose
            .iter()
            .enumerate()
            .filter(|(_, line)| !line.trim_start().starts_with(['#', '|']) && EMOJI.is_match(line))
            .map(|(index, _)| format!("line {}: an emoji outside a heading", index + 1)),
    );
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_known_heading_ends_with_its_sign() {
        for heading in [
            "Install 📦",
            "Quick start 🚀",
            "License 📄",
            "Use with AI agents 🤖",
            "How it works",
            "Limits 🚧",
        ] {
            assert_eq!(heading_problem(heading), None, "{heading}");
        }
        for heading in [
            "Install",
            "📦 Install",
            "Install 🚀",
            "Use 🚀 🚀",
            "🎉 How it works",
        ] {
            assert!(heading_problem(heading).is_some(), "{heading}");
        }
    }

    #[test]
    fn a_sign_is_one_code_point() {
        assert!(SIGNS.iter().all(|(_, sign)| sign.chars().count() == 1));
    }

    #[test]
    fn emoji_in_running_text_is_named_by_line() {
        let prose = ["# t 🎉", "- ✨ fast", "| ✅ | yes |", "© 2026 → ok"].map(str::to_owned);
        assert_eq!(problems("", &prose), ["line 2: an emoji outside a heading"]);
    }
}
