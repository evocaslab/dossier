//! `dossier new <part>`: write a part's template files, never over an existing file unless forced.

use std::fs;
use std::path::{Path, PathBuf};

use crate::checks::contracts;
use crate::error::{Failure, Result};
use crate::{pyfs, text};

const DEFAULT_VERSION: &str = "0.1.0";

/// Part names accepted by `dossier new`, in the order `agent-help` lists them.
pub const PARTS: [&str; 8] = [
    "dossier",
    "purpose",
    "reasoning",
    "design",
    "contract",
    "trust",
    "help",
    "agents",
];

/// One destination and whether it was written (or would be written) or left alone.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Written {
    /// Destination path.
    pub path: PathBuf,
    /// True when written (or would be written on `--dry-run`).
    pub written: bool,
}

fn templates_for(part: &str) -> &'static [(&'static str, &'static str)] {
    match part {
        "dossier" => &[(include_str!("../templates/dossier.yaml"), "dossier.yaml")],
        "purpose" => &[(include_str!("../templates/WHY.md"), "WHY.md")],
        "reasoning" => &[(
            include_str!("../templates/decision.md"),
            "docs/decisions/{id}.md",
        )],
        "design" => &[
            (
                include_str!("../templates/ARCHITECTURE.md"),
                "ARCHITECTURE.md",
            ),
            (
                include_str!("../templates/user-stories.md"),
                "docs/user-stories.md",
            ),
        ],
        "contract" => &[(include_str!("../templates/CHANGELOG.md"), "CHANGELOG.md")],
        "trust" => &[(include_str!("../templates/SECURITY.md"), "SECURITY.md")],
        "help" => &[(
            include_str!("../templates/CONTRIBUTING.md"),
            "CONTRIBUTING.md",
        )],
        "agents" => &[(include_str!("../templates/AGENTS.md"), "AGENTS.md")],
        _ => &[],
    }
}

/// Reason a part cannot be scaffolded, if it is not templated.
#[must_use]
pub fn not_templated_reason(part: &str) -> Option<&'static str> {
    (part == "identity").then_some("the brand kit is built by brandforge, not from a template")
}

fn decision_id(today: text::Date, slug: &str) -> String {
    format!(
        "D-{:02}{:02}{:02}-{slug}",
        today.year % 100,
        today.month,
        today.day
    )
}

/// Python `string.Template.safe_substitute` for `$key` and `${key}` placeholders.
fn safe_substitute(template: &str, values: &[(&str, &str)]) -> String {
    let mut out = String::with_capacity(template.len());
    let mut rest = template;
    while let Some((head, after)) = rest.split_once('$') {
        out.push_str(head);
        if let Some(tail) = after.strip_prefix('$') {
            out.push('$');
            rest = tail;
            continue;
        }
        if let Some(braced) = after.strip_prefix('{')
            && let Some((key, tail)) = braced.split_once('}')
            && let Some((_, val)) = values.iter().find(|(k, _)| *k == key)
        {
            out.push_str(val);
            rest = tail;
            continue;
        }
        let len = after
            .bytes()
            .take_while(|b| b.is_ascii_alphanumeric() || *b == b'_')
            .count();
        if len > 0
            && let Some((key, tail)) = after.split_at_checked(len)
            && let Some((_, val)) = values.iter().find(|(k, _)| *k == key)
        {
            out.push_str(val);
            rest = tail;
            continue;
        }
        out.push('$');
        rest = after;
    }
    out.push_str(rest);
    out
}

fn join_like_python(root: &Path, dest: &str) -> PathBuf {
    if root == Path::new(".") {
        PathBuf::from(dest)
    } else {
        root.join(dest)
    }
}

/// Write the templates of `part` under `root`; existing files are kept unless `force`.
pub fn write(
    part: &str,
    root: &Path,
    slug: &str,
    force: bool,
    dry_run: bool,
) -> Result<Vec<Written>> {
    let resolved = pyfs::resolve(root);
    let name = pyfs::name(&resolved);
    let today = text::Date::today();
    let date = today.iso();
    let id = decision_id(today, slug);
    let version = contracts::declared_version(root)
        .ok()
        .flatten()
        .map_or_else(|| DEFAULT_VERSION.to_owned(), |(v, _)| v);
    let values = [
        ("name", name.as_str()),
        ("date", date.as_str()),
        ("id", id.as_str()),
        ("version", version.as_str()),
    ];
    let targets: Vec<_> = templates_for(part)
        .iter()
        .map(|(template, dest_pattern)| {
            let dest = if part == "reasoning" {
                format!("docs/decisions/{id}.md")
            } else {
                (*dest_pattern).to_owned()
            };
            (*template, join_like_python(root, &dest))
        })
        .collect();
    // every target first, so that a refused one leaves nothing half written
    if let Some(reason) = targets
        .iter()
        .find_map(|(_, target)| pyfs::unsafe_target(root, target))
    {
        return Err(Failure::UnsafeTarget(reason));
    }
    let mut out = Vec::new();
    for (template, target) in targets {
        if target.exists() && !force {
            out.push(Written {
                path: target,
                written: false,
            });
            continue;
        }
        if dry_run {
            out.push(Written {
                path: target,
                written: true,
            });
            continue;
        }
        if let Some(parent) = target.parent()
            && !parent.as_os_str().is_empty()
        {
            fs::create_dir_all(parent).map_err(|source| Failure::Io {
                path: parent.to_path_buf(),
                source,
            })?;
        }
        let rendered = safe_substitute(template, &values);
        fs::write(&target, rendered).map_err(|source| Failure::Io {
            path: target.clone(),
            source,
        })?;
        out.push(Written {
            path: target,
            written: true,
        });
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn safe_substitute_replaces_known_and_keeps_unknown() {
        let rendered = safe_substitute(
            "hi $name ${version} $unknown $$",
            &[("name", "app"), ("version", "1.0.0")],
        );
        assert_eq!(rendered, "hi app 1.0.0 $unknown $");
    }
}
