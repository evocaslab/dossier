//! `readme-current`: README blocks generated from repo facts, between `<!-- dossier:readme-NAME:start/end -->` markers.

use std::fs;
use std::path::{Component, Path, PathBuf};
use std::sync::LazyLock;
use std::time::Duration;

use needs_core::py;
use regex::Regex;
use serde_json::Value as Json;
use toml::{Table, Value as Toml};

use super::features;
use crate::config::{self, Dossier, Readme};
use crate::model::CheckResult;
use crate::pat::{full, re};
use crate::{proc, pyfs, text};

pub(crate) const NAME: &str = "readme-current";
pub(crate) const README: &str = "README.md";
const TIMEOUT_S: u64 = 60;
const MAX_DEPTH: usize = 2;
const SKIP_DIRS: [&str; 7] = [
    "node_modules",
    "target",
    "venv",
    "vendor",
    "dist",
    "build",
    "site-packages",
];
const DOCS: [(&str, &str); 6] = [
    ("ARCHITECTURE.md", "Architecture"),
    ("docs/user-stories.md", "User stories"),
    ("docs/decisions", "Decisions"),
    ("CHANGELOG.md", "Changelog"),
    ("CONTRIBUTING.md", "Contributing"),
    ("SECURITY.md", "Security"),
];

static RELEASED: LazyLock<Regex> = LazyLock::new(|| re(r"(?m)^## \[?v?\d+\.\d+\.\d+"));
static SEMVER_TAG: LazyLock<Regex> =
    LazyLock::new(|| full(r"v?((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))"));

enum Error {
    Fail(String),
    Unknown(String),
}

fn manifest(path: &Path) -> std::result::Result<Table, Error> {
    if !path.is_file() {
        return Ok(Table::new());
    }
    let name = pyfs::name(path);
    let content =
        pyfs::read_text(path).map_err(|e| Error::Unknown(format!("cannot read {name}: {e}")))?;
    toml::from_str::<Table>(&content)
        .map_err(|e| Error::Unknown(format!("cannot read {name}: {e}")))
}

fn read_json(path: &Path) -> std::result::Result<Json, Error> {
    let name = pyfs::name(path);
    let content =
        pyfs::read_text(path).map_err(|e| Error::Unknown(format!("cannot read {name}: {e}")))?;
    serde_json::from_str::<Json>(&content)
        .map_err(|e| Error::Unknown(format!("cannot read {name}: {e}")))
}

fn toml_str<'a>(table: &'a Table, keys: &[&str]) -> Option<&'a str> {
    let (first, rest) = keys.split_first()?;
    let mut current = table.get(*first)?;
    for key in rest {
        current = current.get(*key)?;
    }
    current.as_str()
}

fn license_expression(root: &Path) -> std::result::Result<Option<String>, Error> {
    let package_json = root.join("package.json");
    let node = if package_json.is_file() {
        read_json(&package_json)?
            .get("license")
            .and_then(Json::as_str)
            .map(str::to_owned)
    } else {
        None
    };
    let pyproject = manifest(&root.join("pyproject.toml"))?;
    let cargo = manifest(&root.join("Cargo.toml"))?;
    Ok([
        toml_str(&pyproject, &["project", "license"]),
        toml_str(&cargo, &["package", "license"]),
        toml_str(&cargo, &["workspace", "package", "license"]),
        node.as_deref(),
    ]
    .into_iter()
    .flatten()
    .next()
    .and_then(|expr| (expr.contains(" OR ") || expr.contains(" AND ")).then(|| expr.to_owned())))
}

fn badges(root: &Path, _doc: &Dossier, cfg: &Readme) -> std::result::Result<String, Error> {
    let base = format!("https://github.com/{}", cfg.repo);
    let mut out = Vec::new();
    let workflows_dir = root.join(".github/workflows");
    for workflow in ["ci.yml", "check.yml"] {
        if workflows_dir.join(workflow).is_file() {
            let ci = format!("{base}/actions/workflows/{workflow}");
            out.push(format!("[![CI]({ci}/badge.svg)]({ci})"));
            break;
        }
    }
    let shields = "https://img.shields.io";
    let changelog = root.join("CHANGELOG.md");
    if changelog.is_file()
        && let Ok(text) = pyfs::read_lossy(&changelog)
        && RELEASED.is_match(&text)
    {
        out.push(format!(
            "[![Release]({shields}/github/v/tag/{}?sort=semver&label=release)]({base}/tags)",
            cfg.repo
        ));
    }
    let image = match license_expression(root)? {
        None => format!("{shields}/github/license/{}", cfg.repo),
        Some(expr) => {
            let label = expr
                .replace('-', "--")
                .replace('_', "__")
                .replace(' ', "%20");
            format!("{shields}/badge/license-{label}-blue")
        }
    };
    out.push(format!(
        "[![License]({image})]({base}/blob/HEAD/{})",
        pyfs::license_file(root)
    ));
    let pyproject = manifest(&root.join("pyproject.toml"))?;
    if let Some(python) = toml_str(&pyproject, &["project", "requires-python"]) {
        let suffix = if python.starts_with(">=") { "+" } else { "" };
        let label = format!("{}{suffix}", py::strip(&python.replace(">=", "")));
        let clean = label.replace('.', "");
        let digits = clean.trim_end_matches('+');
        if !digits.is_empty() && digits.bytes().all(|b| b.is_ascii_digit()) {
            out.push(format!(
                "![Python {label}]({shields}/badge/python-{}-blue)",
                label.replace('+', "%2B")
            ));
        }
    }
    let cargo = manifest(&root.join("Cargo.toml"))?;
    if let Some(msrv) = toml_str(&cargo, &["package", "rust-version"])
        .or_else(|| toml_str(&cargo, &["workspace", "package", "rust-version"]))
    {
        out.push(format!("![MSRV {msrv}]({shields}/badge/MSRV-{msrv}-blue)"));
    }
    if !cfg.docs_url.is_empty() {
        out.push(format!(
            "[![Docs]({shields}/badge/docs-site-blue)]({})",
            cfg.docs_url
        ));
    }
    let mut workflows = pyfs::glob_suffix(&workflows_dir, ".yml");
    workflows.extend(pyfs::glob_suffix(&workflows_dir, ".yaml"));
    workflows.sort();
    if workflows.iter().any(|w| {
        pyfs::read_lossy(w).is_ok_and(|content| content.contains("ossf/scorecard-action@"))
    }) {
        let api = format!("api.scorecard.dev/projects/github.com/{}", cfg.repo);
        let view = format!("https://scorecard.dev/viewer/?uri=github.com/{}", cfg.repo);
        out.push(format!(
            "[![OpenSSF Scorecard](https://{api}/badge)]({view})"
        ));
    }
    Ok(out.join(" "))
}

fn folder_version(folder: &Path) -> std::result::Result<Option<(String, String)>, String> {
    let py = folder.join("pyproject.toml");
    if py.is_file() {
        let content = pyfs::read_text(&py).map_err(|e| e.to_string())?;
        let table: Table = toml::from_str(&content).map_err(|e| e.to_string())?;
        if let Some(ver) = toml_str(&table, &["project", "version"]) {
            return Ok(Some((ver.to_owned(), "pyproject.toml".to_owned())));
        }
    }
    let cargo = folder.join("Cargo.toml");
    if cargo.is_file() {
        let content = pyfs::read_text(&cargo).map_err(|e| e.to_string())?;
        let table: Table = toml::from_str(&content).map_err(|e| e.to_string())?;
        if let Some(ver) = toml_str(&table, &["package", "version"])
            .or_else(|| toml_str(&table, &["workspace", "package", "version"]))
        {
            return Ok(Some((ver.to_owned(), "Cargo.toml".to_owned())));
        }
    }
    let pkg = folder.join("package.json");
    if pkg.is_file() {
        let content = pyfs::read_text(&pkg).map_err(|e| e.to_string())?;
        let json: Json = serde_json::from_str(&content).map_err(|e| e.to_string())?;
        if let Some(ver) = json.get("version").and_then(Json::as_str) {
            return Ok(Some((ver.to_owned(), "package.json".to_owned())));
        }
    }
    Ok(None)
}

fn subfolders(folder: &Path) -> Vec<PathBuf> {
    let Ok(entries) = fs::read_dir(folder) else {
        return Vec::new();
    };
    let mut dirs: Vec<PathBuf> = entries
        .flatten()
        .filter(|entry| entry.file_type().is_ok_and(|kind| kind.is_dir()))
        .filter(|entry| {
            let name = entry.file_name();
            let text = name.to_string_lossy();
            !text.starts_with('.') && !SKIP_DIRS.contains(&text.as_ref())
        })
        .map(|entry| entry.path())
        .collect();
    dirs.sort();
    dirs
}

fn tag_version(root: &Path) -> Option<(String, String)> {
    let git = proc::which("git")?;
    let args = [
        "tag".to_owned(),
        "--list".to_owned(),
        "--merged".to_owned(),
        "HEAD".to_owned(),
    ];
    let done = proc::run_with_env(
        &git,
        &args,
        root,
        None,
        &["GIT_DIR", "GIT_WORK_TREE"],
        Duration::from_secs(TIMEOUT_S),
    )
    .ok()
    .flatten()?;
    if done.code != 0 {
        return None;
    }
    let mut best: Option<((u64, u64, u64), String, String)> = None;
    for tag in py::split_words(&done.stdout) {
        let Some(caps) = SEMVER_TAG.captures(tag) else {
            continue;
        };
        let Some(ver) = caps.get(1).map(|m| m.as_str()) else {
            continue;
        };
        let mut parts = ver.split('.');
        let key = (
            parts.next().and_then(|p| p.parse().ok()).unwrap_or(0),
            parts.next().and_then(|p| p.parse().ok()).unwrap_or(0),
            parts.next().and_then(|p| p.parse().ok()).unwrap_or(0),
        );
        if best.as_ref().is_none_or(|(b_key, _, _)| key > *b_key) {
            best = Some((key, ver.to_owned(), format!("git tag {tag}")));
        }
    }
    best.map(|(_, ver, source)| (ver, source))
}

fn declared_version(root: &Path) -> std::result::Result<Option<(String, String)>, String> {
    if config::load(root).is_ok_and(|doc| doc.version == config::TAG_VERSION) {
        return Ok(tag_version(root));
    }
    let mut level = vec![root.to_path_buf()];
    for depth in 0..=MAX_DEPTH {
        for folder in &level {
            if let Some((version, name)) = folder_version(folder)? {
                let source = if folder == root {
                    name
                } else {
                    text::rel(root, &folder.join(name))
                };
                return Ok(Some((version, source)));
            }
        }
        if depth < MAX_DEPTH {
            level = level.iter().flat_map(|f| subfolders(f)).collect();
        }
    }
    Ok(None)
}

fn version(root: &Path) -> std::result::Result<String, Error> {
    let mut found = declared_version(root)
        .map_err(|e| Error::Unknown(format!("cannot read a version manifest: {e}")))?;
    if found.as_ref().is_some_and(|(v, _)| v.starts_with("0.0.0")) {
        found = tag_version(root);
    }
    found.map(|(v, _)| v).ok_or_else(|| {
        Error::Unknown("install: no version in a manifest or a release tag".to_owned())
    })
}

fn glob_simple(root: &Path, pattern: &str) -> Vec<PathBuf> {
    let Some(base) = pattern.strip_suffix("/*") else {
        let single = root.join(pattern);
        return if single.exists() {
            vec![single]
        } else {
            Vec::new()
        };
    };
    let dir = root.join(base);
    let Ok(entries) = fs::read_dir(dir) else {
        return Vec::new();
    };
    let mut found: Vec<PathBuf> = entries.flatten().map(|e| e.path()).collect();
    found.sort();
    found
}

fn member_package(
    root: &Path,
    cargo: &Table,
    repo: &str,
) -> std::result::Result<Option<String>, Error> {
    let mut names = Vec::new();
    let members = cargo
        .get("workspace")
        .and_then(|w| w.get("members"))
        .and_then(Toml::as_array);
    if let Some(patterns) = members {
        for item in patterns {
            let Some(pattern) = item.as_str() else {
                continue;
            };
            let p = Path::new(pattern);
            if p.is_absolute()
                || p.components()
                    .any(|component| component == Component::ParentDir)
            {
                continue;
            }
            for folder in glob_simple(root, pattern) {
                let pkg_table = manifest(&folder.join("Cargo.toml"))?;
                let Some(package) = pkg_table.get("package").and_then(Toml::as_table) else {
                    continue;
                };
                let publish = package.get("publish");
                let blocked = matches!(publish, Some(Toml::Boolean(false)))
                    || matches!(publish, Some(Toml::Array(items)) if items.is_empty());
                if !blocked && let Some(name) = package.get("name").and_then(Toml::as_str) {
                    names.push(name.to_owned());
                }
            }
        }
    }
    let (owner, short) = repo.split_once('/').unwrap_or((repo, ""));
    let prefixed = format!("{owner}-{short}");
    if let Some(found) = names.iter().find(|n| *n == short || *n == &prefixed) {
        return Ok(Some(found.clone()));
    }
    Ok((names.len() == 1).then(|| names[0].clone()))
}

fn install(root: &Path, doc: &Dossier, cfg: &Readme) -> std::result::Result<String, Error> {
    let url = format!("https://github.com/{}", cfg.repo);
    let cargo = manifest(&root.join("Cargo.toml"))?;
    let pyproject = manifest(&root.join("pyproject.toml"))?;
    let python = toml_str(&pyproject, &["project", "name"]);
    let member = member_package(root, &cargo, &cfg.repo)?;
    let rust = toml_str(&cargo, &["package", "name"])
        .map(str::to_owned)
        .or(member);
    let package_json = root.join("package.json");
    let node = if package_json.is_file() {
        read_json(&package_json)?
            .get("name")
            .and_then(Json::as_str)
            .map(str::to_owned)
    } else {
        None
    };
    let tag = format!("v{}", version(root)?);
    if let Some(python) = python {
        let verb = if doc.kind == "cli" {
            "uv tool install"
        } else {
            "uv add"
        };
        return Ok(format!(
            "```bash\n{verb} \"{python} @ git+{url}@{tag}\"\n```"
        ));
    }
    if let Some(rust) = rust {
        if doc.kind == "cli" {
            let locked = if root.join("Cargo.lock").is_file() {
                " --locked"
            } else {
                ""
            };
            return Ok(format!(
                "```bash\ncargo install{locked} --git {url} --tag {tag} {rust}\n```"
            ));
        }
        let owner = cfg.repo.split('/').next().unwrap_or_default();
        let key = rust.strip_prefix(&format!("{owner}-")).unwrap_or(&rust);
        let rename = if key == rust {
            String::new()
        } else {
            format!("package = \"{rust}\", ")
        };
        return Ok(format!(
            "```toml\n[dependencies]\n{key} = {{ {rename}git = \"{url}\", tag = \"{tag}\" }}\n```"
        ));
    }
    if node.is_some() {
        let verb = if doc.kind == "cli" {
            "pnpm add -g"
        } else {
            "pnpm add"
        };
        return Ok(format!("```bash\n{verb} github:{}#{tag}\n```", cfg.repo));
    }
    Err(Error::Unknown(
        "install: needs a package name in pyproject.toml, Cargo.toml (or one workspace member named after the repo) or package.json"
            .to_owned(),
    ))
}

fn collect_recipes(
    dump: &serde_json::Map<String, Json>,
    prefix: &str,
    out: &mut Vec<(String, String)>,
) {
    if let Some(recipes) = dump.get("recipes").and_then(Json::as_object) {
        for (name, raw) in recipes {
            let Some(recipe) = raw.as_object() else {
                continue;
            };
            let is_private = recipe
                .get("private")
                .and_then(Json::as_bool)
                .unwrap_or(false)
                || recipe
                    .get("attributes")
                    .and_then(Json::as_array)
                    .is_some_and(|attrs| attrs.iter().any(|a| a.as_str() == Some("private")));
            if !is_private
                && let Some(doc) = recipe.get("doc").and_then(Json::as_str)
                && !doc.is_empty()
            {
                out.push((format!("{prefix}{name}"), doc.to_owned()));
            }
        }
    }
    if let Some(modules) = dump.get("modules").and_then(Json::as_object) {
        for (name, raw) in modules {
            if let Some(module) = raw.as_object() {
                collect_recipes(module, &format!("{prefix}{name} "), out);
            }
        }
    }
}

fn commands(root: &Path, _doc: &Dossier, _cfg: &Readme) -> std::result::Result<String, Error> {
    let Some(exe) = proc::which("just") else {
        return Err(Error::Unknown("commands: just is not installed".to_owned()));
    };
    let args = [
        "--dump".to_owned(),
        "--dump-format".to_owned(),
        "json".to_owned(),
    ];
    let done = proc::run(&exe, &args, root, Duration::from_secs(TIMEOUT_S))
        .map_err(|e| Error::Unknown(format!("commands: just --dump failed: {e}")))?
        .ok_or_else(|| Error::Unknown("commands: just --dump failed: timed out".to_owned()))?;
    if done.code != 0 {
        return Err(Error::Unknown(
            "commands: just --dump failed (is there a justfile that parses?)".to_owned(),
        ));
    }
    let parsed: Json = serde_json::from_str(&done.stdout)
        .map_err(|e| Error::Unknown(format!("commands: just --dump failed: {e}")))?;
    let Some(dump) = parsed.as_object() else {
        return Err(Error::Unknown(
            "commands: just --dump failed (is there a justfile that parses?)".to_owned(),
        ));
    };
    let mut found = Vec::new();
    collect_recipes(dump, "", &mut found);
    found.sort();
    if found.is_empty() {
        return Ok(String::new());
    }
    let mut rows = vec![
        "| Command | What it does |".to_owned(),
        "| --- | --- |".to_owned(),
    ];
    for (name, doc) in found {
        rows.push(format!("| `just {name}` | {} |", doc.replace('|', "\\|")));
    }
    Ok(rows.join("\n"))
}

fn docs(root: &Path, _doc: &Dossier, _cfg: &Readme) -> String {
    let lines: Vec<String> = DOCS
        .iter()
        .filter(|(path, _)| root.join(path).exists())
        .map(|(path, title)| format!("- [{title}]({path})"))
        .collect();
    lines.join("\n")
}

fn features_block(
    root: &Path,
    _doc: &Dossier,
    _cfg: &Readme,
) -> std::result::Result<String, Error> {
    let found = features::load(root).map_err(Error::Unknown)?;
    let lines: Vec<String> = features::published(&found)
        .into_iter()
        .map(|f| format!("- **{}**: {}", f.name, f.summary))
        .collect();
    Ok(lines.join("\n"))
}

fn splice(content: &str, name: &str, body: &str) -> std::result::Result<String, Error> {
    let lines: Vec<&str> = content.split_inclusive('\n').collect();
    let Some((start, end)) = text::span(&lines, name) else {
        return Err(Error::Fail(format!(
            "{README} needs one `<!-- dossier:{name}:start -->` line followed by one `<!-- dossier:{name}:end -->` line"
        )));
    };
    let marker = format!("<!-- dossier:{name}:");
    if py::splitlines(body)
        .iter()
        .any(|line| line.contains(&marker))
    {
        return Err(Error::Fail(format!(
            "block {name} would hold its own marker"
        )));
    }
    let inner = if body.is_empty() {
        String::new()
    } else {
        format!("\n{body}\n\n")
    };
    let prefix: String = lines.get(..=start).unwrap_or_default().concat();
    let suffix: String = lines.get(end..).unwrap_or_default().concat();
    Ok(format!("{prefix}{inner}{suffix}"))
}

fn non_blank_lines(content: &str) -> Vec<&str> {
    py::splitlines(content)
        .into_iter()
        .filter(|line| !py::strip(line).is_empty())
        .collect()
}

fn render_all(
    root: &Path,
    doc: &Dossier,
    cfg: &Readme,
    current: &str,
) -> std::result::Result<String, Error> {
    let mut fresh = current.to_owned();
    for block in &cfg.blocks {
        let body = match block.as_str() {
            "badges" => badges(root, doc, cfg),
            "install" => install(root, doc, cfg),
            "commands" => commands(root, doc, cfg),
            "docs" => Ok(docs(root, doc, cfg)),
            "features" => features_block(root, doc, cfg),
            _ => continue,
        }?;
        fresh = splice(&fresh, &format!("readme-{block}"), &body)?;
    }
    Ok(fresh)
}

pub(crate) fn wanted(root: &Path, current: &str) -> Option<String> {
    let doc = config::load(root).ok()?;
    let cfg = doc.readme.as_ref()?;
    let fresh = render_all(root, &doc, cfg, current).ok()?;
    if non_blank_lines(current) == non_blank_lines(&fresh) {
        Some(current.to_owned())
    } else {
        Some(fresh)
    }
}

pub(crate) fn check(root: &Path) -> CheckResult {
    if !root.join(config::FILE_NAME).is_file() {
        return CheckResult::not_applicable(NAME, "no README blocks declared");
    }
    let doc = match config::load(root) {
        Ok(doc) => doc,
        Err(error) => return CheckResult::unknown(NAME, error.to_string()),
    };
    let Some(cfg) = doc.readme.as_ref() else {
        return CheckResult::not_applicable(NAME, "no README blocks declared");
    };
    let current = match pyfs::read_text(&root.join(README)) {
        Ok(text) => text,
        Err(error) => {
            return CheckResult::unknown(NAME, format!("cannot read {README}: {error}"));
        }
    };
    let fresh = match render_all(root, &doc, cfg, &current) {
        Ok(updated) => updated,
        Err(Error::Unknown(msg)) => return CheckResult::unknown(NAME, msg),
        Err(Error::Fail(msg)) => return CheckResult::fail(NAME, msg),
    };
    if non_blank_lines(&current) == non_blank_lines(&fresh) {
        return CheckResult::ok(NAME, "README blocks match the repo");
    }
    CheckResult::fail(
        NAME,
        "README blocks differ from the repo's facts; run `dossier readme --write`",
    )
}

pub(crate) enum WriteOutcome {
    Changed(bool),
    CannotTell(String),
    Fail(String),
}

pub(crate) fn write(root: &Path) -> WriteOutcome {
    let doc = match config::load(root) {
        Ok(doc) => doc,
        Err(error) => return WriteOutcome::CannotTell(error.to_string()),
    };
    let Some(cfg) = doc.readme.as_ref() else {
        return WriteOutcome::CannotTell(format!("{} has no `readme:` section", config::FILE_NAME));
    };
    let path = root.join(README);
    let current = match pyfs::read_text(&path) {
        Ok(text) => text,
        Err(error) => return WriteOutcome::CannotTell(format!("cannot read {README}: {error}")),
    };
    let fresh = match render_all(root, &doc, cfg, &current) {
        Ok(updated) => updated,
        Err(Error::Unknown(msg)) => return WriteOutcome::CannotTell(msg),
        Err(Error::Fail(msg)) => return WriteOutcome::Fail(msg),
    };
    if non_blank_lines(&current) == non_blank_lines(&fresh) {
        return WriteOutcome::Changed(false);
    }
    if !pyfs::resolve(&path).starts_with(pyfs::resolve(root)) {
        return WriteOutcome::Fail(format!("{README} points outside the repo; not written"));
    }
    match std::fs::write(&path, &fresh) {
        Ok(()) => WriteOutcome::Changed(true),
        Err(error) => WriteOutcome::CannotTell(format!("cannot write {README}: {error}")),
    }
}
