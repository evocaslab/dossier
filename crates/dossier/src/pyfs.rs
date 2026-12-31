//! File and path helpers that behave as the Python standard library does.

use std::fs;
use std::path::{Component, Path, PathBuf};

use needs_core::py;
use needs_core::yaml::{Mapping, Value};

use crate::error::{Failure, Result};

/// `path.read_text(encoding="utf-8")`: strict UTF-8, universal newlines.
///
/// # Errors
///
/// The file cannot be read, or is not UTF-8 (a Python traceback there).
pub fn read_text(path: &Path) -> Result<String> {
    let bytes = fs::read(path).map_err(|source| Failure::Io {
        path: path.to_path_buf(),
        source,
    })?;
    let text = String::from_utf8(bytes).map_err(|e| Failure::Utf8 {
        path: path.to_path_buf(),
        offset: e.utf8_error().valid_up_to(),
    })?;
    Ok(py::universal_newlines(&text))
}

/// `path.read_text(encoding="utf-8", errors="replace")`.
///
/// # Errors
///
/// The file cannot be read.
pub fn read_lossy(path: &Path) -> Result<String> {
    let bytes = fs::read(path).map_err(|source| Failure::Io {
        path: path.to_path_buf(),
        source,
    })?;
    Ok(py::universal_newlines(&String::from_utf8_lossy(&bytes)))
}

/// A YAML file as a mapping; a missing, unreadable or malformed file, or another shape, is an empty mapping.
#[must_use]
pub fn yaml_mapping(path: &Path) -> Mapping {
    let Ok(text) = read_text(path) else {
        return Mapping::default();
    };
    match needs_core::yaml::load(&text) {
        Ok(Value::Map(map)) => map,
        _ => Mapping::default(),
    }
}

/// `Path.rglob("*.md")` sorted: files and links below `dir` whose name ends in `.md`; links to folders are not entered.
#[must_use]
pub fn rglob_md(dir: &Path) -> Vec<PathBuf> {
    let mut found = Vec::new();
    collect(dir, ".md", &mut found);
    found.sort();
    found
}

/// The entries of `dir` (not recursive) whose name ends in `suffix`, `Path.glob("*<suffix>")`.
#[must_use]
pub fn glob_suffix(dir: &Path, suffix: &str) -> Vec<PathBuf> {
    let Ok(entries) = fs::read_dir(dir) else {
        return Vec::new();
    };
    let mut found: Vec<PathBuf> = entries
        .flatten()
        .filter(|entry| entry.file_name().to_string_lossy().ends_with(suffix))
        .map(|entry| entry.path())
        .collect();
    found.sort();
    found
}

fn collect(dir: &Path, suffix: &str, found: &mut Vec<PathBuf>) {
    let Ok(entries) = fs::read_dir(dir) else {
        return;
    };
    for entry in entries.flatten() {
        let path = entry.path();
        if entry.file_name().to_string_lossy().ends_with(suffix) {
            found.push(path.clone());
        }
        if entry.file_type().is_ok_and(|kind| kind.is_dir()) {
            collect(&path, suffix, found);
        }
    }
}

/// `pathlib` normalisation: no `.` components, no repeated or trailing separators; an empty path is `.`.
#[must_use]
pub fn normalize(path: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for component in path.components() {
        if component != Component::CurDir {
            out.push(component.as_os_str());
        }
    }
    if out.as_os_str().is_empty() {
        PathBuf::from(".")
    } else {
        out
    }
}

/// `os.path.normpath`: lexically collapse `.` and `..` components; an empty path is `.`.
#[must_use]
pub fn normpath(path: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    let mut rooted = false;
    for component in path.components() {
        match component {
            Component::CurDir => {}
            Component::ParentDir => {
                let can_pop = matches!(out.components().next_back(), Some(Component::Normal(_)));
                if can_pop {
                    out.pop();
                } else if !rooted {
                    out.push(component.as_os_str());
                }
            }
            Component::RootDir | Component::Prefix(_) => {
                rooted = true;
                out.push(component.as_os_str());
            }
            Component::Normal(_) => out.push(component.as_os_str()),
        }
    }
    if out.as_os_str().is_empty() {
        PathBuf::from(".")
    } else {
        out
    }
}

/// `Path.resolve()`: links followed; a path with a missing component is first collapsed by its text.
#[must_use]
pub fn resolve(path: &Path) -> PathBuf {
    if let Ok(real) = dunce::canonicalize(path) {
        return real;
    }
    let mut out = PathBuf::new();
    for component in path.components() {
        match component {
            Component::CurDir => {}
            Component::ParentDir => {
                out.pop();
            }
            other => out.push(other.as_os_str()),
        }
    }
    dunce::canonicalize(&out).unwrap_or(out)
}

/// Why `path` must not be written: its links lead out of `root` or into `.git`. A link inside the repo is fine.
#[must_use]
pub fn unsafe_target(root: &Path, path: &Path) -> Option<String> {
    let inside = real_path(root)
        .zip(real_path(path))
        .and_then(|(base, real)| {
            let below = real.strip_prefix(base).ok()?;
            Some(
                below
                    .components()
                    .all(|part| !part.as_os_str().eq_ignore_ascii_case(".git")),
            )
        });
    (inside != Some(true)).then(|| {
        format!(
            "{} leads out of the repo or into .git; not written",
            crate::text::rel(root, path)
        )
    })
}

/// `os.path.realpath`: links are followed also when their target is missing; `None` for a loop of links.
fn real_path(path: &Path) -> Option<PathBuf> {
    let parts = |path: &Path| -> Vec<PathBuf> {
        path.components()
            .rev()
            .map(|part| PathBuf::from(part.as_os_str()))
            .collect()
    };
    let mut rest = parts(&std::path::absolute(path).ok()?);
    let mut out = PathBuf::new();
    let mut links = 0;
    while let Some(part) = rest.pop() {
        match part.components().next() {
            Some(Component::CurDir) | None => {}
            Some(Component::ParentDir) => {
                out.pop();
            }
            Some(Component::Normal(_)) => {
                let next = out.join(&part);
                if let Ok(target) = fs::read_link(&next) {
                    links += 1;
                    if links > 40 {
                        return None;
                    }
                    rest.extend(parts(&target));
                } else {
                    out = next;
                }
            }
            Some(Component::RootDir | Component::Prefix(_)) => out.push(&part),
        }
    }
    Some(out)
}

/// `str(path)` for a message.
#[must_use]
pub fn show(path: &Path) -> String {
    path.to_string_lossy().into_owned()
}

/// The last component of a path as text (`Path.name`).
#[must_use]
pub fn name(path: &Path) -> String {
    path.file_name()
        .map_or_default(|n| n.to_string_lossy().into_owned())
}

/// The last component without its last suffix (`Path.stem`).
#[must_use]
pub fn stem(path: &Path) -> String {
    let file = name(path);
    match file.rsplit_once('.') {
        Some((head, _)) if !head.is_empty() => head.to_owned(),
        _ => file,
    }
}

/// The suffix of the last component, with its dot (`Path.suffix`).
#[must_use]
pub fn suffix(path: &Path) -> String {
    let file = name(path);
    match file.rsplit_once('.') {
        Some((head, tail)) if !head.is_empty() && !tail.is_empty() => format!(".{tail}"),
        _ => String::new(),
    }
}

/// Name the license file a badge links to: the first that exists, else `LICENSE`.
#[must_use]
pub fn license_file(root: &Path) -> &'static str {
    ["LICENSE", "LICENSE.md", "LICENSE.txt"]
        .into_iter()
        .find(|name| root.join(name).is_file())
        .unwrap_or("LICENSE")
}

/// Today's date in UTC as `YYYY-MM-DD` parts: `(year, month, day)`.
#[must_use]
pub fn today() -> (i64, u32, u32) {
    let seconds = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_or(0, |d| d.as_secs());
    let days = i64::try_from(seconds / 86_400).unwrap_or(0);
    civil_from_days(days)
}

/// Days since 1970-01-01 to a proleptic Gregorian date (Howard Hinnant's algorithm).
#[must_use]
pub fn civil_from_days(days: i64) -> (i64, u32, u32) {
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1_460 + doe / 36_524 - doe / 146_096) / 365;
    let year = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = u32::try_from(doy - (153 * mp + 2) / 5 + 1).unwrap_or(1);
    let month = u32::try_from(if mp < 10 { mp + 3 } else { mp - 9 }).unwrap_or(1);
    (if month <= 2 { year + 1 } else { year }, month, day)
}

/// Days since 1970-01-01 of a proleptic Gregorian date.
#[must_use]
pub fn days_from_civil(year: i64, month: u32, day: u32) -> i64 {
    let y = if month <= 2 { year - 1 } else { year };
    let era = y.div_euclid(400);
    let yoe = y.rem_euclid(400);
    let mp = i64::from(if month > 2 { month - 3 } else { month + 9 });
    let doy = (153 * mp + 2) / 5 + i64::from(day) - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146_097 + doe - 719_468
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn civil_dates_round_trip() {
        for days in [-1_000, 0, 59, 11_016, 20_000, 30_000] {
            let (y, m, d) = civil_from_days(days);
            assert_eq!(days_from_civil(y, m, d), days);
        }
        assert_eq!(civil_from_days(0), (1970, 1, 1));
        assert_eq!(civil_from_days(11_016), (2000, 2, 29));
    }

    #[test]
    fn normalizes_like_pathlib() {
        assert_eq!(normalize(Path::new("./a//b/")), PathBuf::from("a/b"));
        assert_eq!(normalize(Path::new("")), PathBuf::from("."));
        assert_eq!(normalize(Path::new("../x")), PathBuf::from("../x"));
    }

    #[test]
    fn stem_and_suffix_follow_pathlib() {
        assert_eq!(stem(Path::new("a/D-1.md")), "D-1");
        assert_eq!(suffix(Path::new("a/README.md")), ".md");
        assert_eq!(suffix(Path::new("a/.md")), "");
        assert_eq!(stem(Path::new("a/.hidden")), ".hidden");
    }
}
