//! `check --fix` and `--diff`: the safe fixes.

use std::collections::HashMap;
use std::fs;
use std::io::{self, Write};
use std::path::{Path, PathBuf};

use crate::checks::contracts::Render;
use crate::checks::{claims, contracts, quality, readme_current, registry};
use crate::{config, diff, pyfs, text};

/// One file before and after its safe fixes; `old` is `None` for a file that does not exist yet.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Change {
    /// Resolved path on disk.
    pub path: PathBuf,
    /// Path relative to the repo root, using `/`.
    pub name: String,
    /// Original file text, or `None` for a new file.
    pub old: Option<String>,
    /// New file text after safe fixes.
    pub new: String,
    /// Names of checks that contributed to this change, in order.
    pub checks: Vec<String>,
}

struct Plan {
    root: PathBuf,
    changes: HashMap<PathBuf, Change>,
}

impl Plan {
    fn new(root: PathBuf) -> Self {
        Self {
            root,
            changes: HashMap::new(),
        }
    }

    fn read(&self, path: &Path) -> Option<String> {
        let real = pyfs::resolve(path);
        if !real.starts_with(&self.root) {
            return None;
        }
        if let Some(change) = self.changes.get(&real) {
            return Some(change.new.clone());
        }
        let data = fs::read(&real).ok()?;
        if data.contains(&b'\r') {
            return None;
        }
        String::from_utf8(data).ok()
    }

    fn put(&mut self, path: &Path, check: &str, new: &str) {
        let real = pyfs::resolve(path);
        let current = self.read(&real);
        if current.as_deref() == Some(new)
            || (current.is_none() && real.exists())
            || pyfs::unsafe_target(&self.root, &real).is_some()
        {
            return;
        }
        let before = self.changes.get(&real);
        let old = match before {
            Some(prev) => prev.old.clone(),
            None => current,
        };
        let mut checks = match before {
            Some(prev) => prev.checks.clone(),
            None => Vec::new(),
        };
        if !checks.iter().any(|c| c == check) {
            checks.push(check.to_owned());
        }
        let name = text::rel(&self.root, &real);
        self.changes.insert(
            real.clone(),
            Change {
                path: real,
                name,
                old,
                new: new.to_owned(),
                checks,
            },
        );
    }
}

fn fix_contracts(plan: &mut Plan) {
    let Ok(doc) = config::load(&plan.root) else {
        return;
    };
    for entry in doc.generated {
        if entry.block.is_empty() {
            continue;
        }
        let target = plan.root.join(&entry.path);
        let Ok(Render::Output(output)) = contracts::render(&plan.root, &entry) else {
            continue;
        };
        if let Some(current) = plan.read(&target) {
            let new = contracts::with_block(&current, &entry.block, &output);
            plan.put(&target, contracts::NAME, &new);
        }
    }
}

fn fix_claims(plan: &mut Plan) {
    let readme = plan.root.join(claims::README);
    let Some(current) = plan.read(&readme) else {
        return;
    };
    if let Some(wanted) = claims::expected_text(&plan.root, &current) {
        plan.put(&readme, claims::NAME, &wanted);
    }
}

fn fix_readme(plan: &mut Plan) {
    let path = plan.root.join(readme_current::README);
    let Some(current) = plan.read(&path) else {
        return;
    };
    if let Some(wanted) = readme_current::wanted(&plan.root, &current) {
        plan.put(&path, readme_current::NAME, &wanted);
    }
}

fn fix_quality(plan: &mut Plan) {
    let page = plan.root.join(quality::PAGE);
    if let Some(current) = plan.read(&page) {
        let fixed = quality::fixed(&plan.root, &current);
        plan.put(&page, quality::NAME, &fixed);
    }
}

fn fix_registry(plan: &mut Plan) {
    let texts: HashMap<PathBuf, String> = plan
        .changes
        .iter()
        .map(|(path, change)| (path.clone(), change.new.clone()))
        .collect();
    let packages = registry::packages(&plan.root);
    let Ok((fresh, _)) = registry::copies_with_texts(&plan.root, &packages, &texts) else {
        return;
    };
    for (copy, text) in fresh {
        plan.put(&copy, registry::NAME, &text);
    }
}

type Fixer = fn(&mut Plan);

// In this order: the registry copy is made from a README that the earlier ones may change.
const FIXERS: [(&str, Fixer); 5] = [
    (contracts::NAME, fix_contracts),
    (claims::NAME, fix_claims),
    (readme_current::NAME, fix_readme),
    (quality::NAME, fix_quality),
    (registry::NAME, fix_registry),
];

/// Plan the safe fixes of the `selected` checks; writes nothing.
#[must_use]
pub fn plan(root: &Path, selected: &[&str]) -> Vec<Change> {
    let mut found = Plan::new(pyfs::resolve(root));
    for (name, fixer) in FIXERS {
        if selected.contains(&name) {
            fixer(&mut found);
        }
    }
    let mut changes: Vec<Change> = found.changes.into_values().collect();
    changes.sort_by(|a, b| a.name.cmp(&b.name));
    changes
}

/// Replace the file in one step: a synced new file beside it, renamed over it; the mode stays.
pub fn write(change: &Change) -> io::Result<()> {
    #[cfg(unix)]
    let mode = {
        use std::os::unix::fs::PermissionsExt as _;
        if change.path.exists() {
            let meta = fs::metadata(&change.path)?;
            if meta.permissions().readonly() {
                return Err(io::Error::new(
                    io::ErrorKind::PermissionDenied,
                    format!("{} is read-only", change.name),
                ));
            }
            meta.permissions().mode() & 0o7777
        } else {
            0o644
        }
    };
    let parent = change.path.parent().unwrap_or_else(|| Path::new("."));
    let prefix = format!(".{}.", pyfs::name(&change.path));
    let mut tmp = tempfile::Builder::new()
        .prefix(&prefix)
        .tempfile_in(parent)?;
    tmp.write_all(change.new.as_bytes())?;
    tmp.flush()?;
    tmp.as_file().sync_all()?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt as _;
        tmp.as_file()
            .set_permissions(fs::Permissions::from_mode(mode))?;
    }
    tmp.persist(&change.path).map_err(|err| err.error)?;
    Ok(())
}

/// Render the change as a unified diff that `git apply` takes.
#[must_use]
pub fn patch(change: &Change) -> String {
    let before = match &change.old {
        None => "/dev/null".to_owned(),
        Some(_) => format!("a/{}", change.name),
    };
    let old_lines: Vec<&str> = change
        .old
        .as_deref()
        .unwrap_or_default()
        .split_inclusive('\n')
        .collect();
    let new_lines: Vec<&str> = change.new.split_inclusive('\n').collect();
    diff::unified_diff(
        &old_lines,
        &new_lines,
        &before,
        &format!("b/{}", change.name),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn patch_renders_new_and_updated_files() {
        let new_file = Change {
            path: PathBuf::from("/tmp/repo/README.registry.md"),
            name: "README.registry.md".to_owned(),
            old: None,
            new: "hello\n".to_owned(),
            checks: vec!["registry".to_owned()],
        };
        assert_eq!(
            patch(&new_file),
            "--- /dev/null\n+++ b/README.registry.md\n@@ -0,0 +1 @@\n+hello\n"
        );
    }
}
