//! Reader for `dossier.yaml` (schema 1).

use std::path::Path;
use std::sync::LazyLock;

use needs_core::yaml::{self, Mapping, Value};
use regex::Regex;

use crate::pat::full;
use crate::wiring::{is_tool, tool_list};
use crate::{pyfs, yv};

/// The schema number of `dossier.yaml`.
pub const SCHEMA: i64 = 1;
/// The kinds of repo.
pub const KINDS: [&str; 4] = ["cli", "library", "web", "service"];
/// The parts of a dossier.
pub const PARTS: [&str; 8] = [
    "identity",
    "purpose",
    "reasoning",
    "design",
    "contract",
    "trust",
    "help",
    "agents",
];
/// The profiles; `internal` (a private repo) asks for less.
pub const PROFILES: [&str; 2] = ["public", "internal"];
/// The part that exists only in a file with a `profile` key.
pub const RECOVERY: &str = "recovery";
/// `version: tag`: the release tag is the only version source.
pub const TAG_VERSION: &str = "tag";
/// The kinds that are operated, not only shipped.
pub const OPERATED_KINDS: [&str; 2] = ["web", "service"];
/// The parts an internal repo must list.
pub const INTERNAL_REQUIRED: [&str; 2] = ["purpose", "agents"];
/// The README blocks `dossier readme` writes.
pub const README_BLOCKS: [&str; 5] = ["badges", "install", "commands", "docs", "features"];
/// The file name.
pub const FILE_NAME: &str = "dossier.yaml";
/// The badges a masthead can show.
pub const BADGES: [&str; 3] = ["ci", "version", "license"];
/// The registries a masthead can name.
pub const REGISTRIES: [&str; 3] = ["pypi", "crates", "npm"];

static BLOCK: LazyLock<Regex> = LazyLock::new(|| full(r"[a-z0-9][a-z0-9-]*"));
static REPO: LazyLock<Regex> = LazyLock::new(|| full(r"[\w.-]+/[\w.-]+"));
static DOCS_URL: LazyLock<Regex> = LazyLock::new(|| full(r"https://[^\s()<>]+"));

/// `dossier.yaml` is missing or malformed; the message says what to fix.
#[derive(Debug, Clone, PartialEq, Eq, thiserror::Error)]
#[error("{0}")]
pub struct ConfigError(pub String);

fn bad<T>(message: impl Into<String>) -> Result<T, ConfigError> {
    Err(ConfigError(message.into()))
}

/// One declared part: paths that exist, or an exemption with its reason.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Part {
    /// The part name.
    pub name: String,
    /// Paths that exist.
    pub present: Vec<String>,
    /// The reason for an exemption, empty when the part is present.
    pub exempt: String,
}

/// A file, or a marked `block` of it, rendered from the code: `cmd` (argv, no shell) prints it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Generated {
    /// The file.
    pub path: String,
    /// The command.
    pub cmd: Vec<String>,
    /// The block name, empty for the whole file.
    pub block: String,
}

/// One entry of the masthead links row.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Link {
    /// The text.
    pub text: String,
    /// The URL.
    pub url: String,
}

/// The optional `masthead:` section: what the README top block shows.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Masthead {
    /// The logo path.
    pub logo: String,
    /// The dark logo path.
    pub logo_dark: String,
    /// The animated logo path.
    pub logo_animated: String,
    /// The dark animated logo path.
    pub logo_animated_dark: String,
    /// The alt text.
    pub alt: String,
    /// The logo height.
    pub height: i128,
    /// The tagline.
    pub tagline: String,
    /// `owner/name`.
    pub repo: String,
    /// `registry:name`.
    pub registry: String,
    /// The badges.
    pub badges: Vec<String>,
    /// The "uses" badges.
    pub uses: Vec<String>,
    /// The links row.
    pub links: Vec<Link>,
    /// Whether the needs badge shows.
    pub needs: bool,
}

/// The optional `readme:` section: which README blocks `dossier readme` writes.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Readme {
    /// The blocks, without repeats.
    pub blocks: Vec<String>,
    /// `owner/name`.
    pub repo: String,
    /// The documentation URL.
    pub docs_url: String,
}

/// The optional `drift:` section.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Drift {
    /// The commit threshold of `dossier check drift`.
    pub max_commits: Option<i128>,
}

/// The optional `readme_shape:` section.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct ReadmeShape {
    /// The line limit of README.md; it may only go down.
    pub max_lines: Option<i128>,
    /// Whether a warning of `readme-shape` is a failure.
    pub strict: bool,
}

/// The parsed file.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Dossier {
    /// The kind.
    pub kind: String,
    /// The parts, in file order.
    pub parts: Vec<Part>,
    /// The generated files.
    pub generated: Vec<Generated>,
    /// The boundary command.
    pub boundaries: Vec<String>,
    /// The masthead section.
    pub masthead: Option<Masthead>,
    /// The drift section.
    pub drift: Option<Drift>,
    /// The readme section.
    pub readme: Option<Readme>,
    /// The readme-shape section.
    pub readme_shape: ReadmeShape,
    /// `public` or `internal`.
    pub profile: String,
    /// `tag` or empty.
    pub version: String,
}

impl Dossier {
    /// The part with this name.
    #[must_use]
    pub fn part(&self, name: &str) -> Option<&Part> {
        self.parts.iter().find(|p| p.name == name)
    }

    /// Whether the file selects the smaller set for private repos.
    #[must_use]
    pub fn internal(&self) -> bool {
        self.profile == "internal"
    }

    /// Parts this file must list, by profile and kind.
    #[must_use]
    pub fn required(&self) -> Vec<&'static str> {
        if !self.internal() {
            return PARTS.to_vec();
        }
        let mut required = INTERNAL_REQUIRED.to_vec();
        if OPERATED_KINDS.contains(&self.kind.as_str()) {
            required.extend(["design", RECOVERY]);
        }
        required
    }
}

fn argv(raw: Option<&Value>, whence: &str) -> Result<Vec<String>, ConfigError> {
    if let Some(Value::Seq(items)) = raw {
        let words: Vec<&str> = items
            .iter()
            .filter_map(|w| match w {
                Value::Str(text) if !text.is_empty() => Some(text.as_str()),
                _ => None,
            })
            .collect();
        if !items.is_empty() && words.len() == items.len() {
            return Ok(words.into_iter().map(str::to_owned).collect());
        }
    }
    bad(format!(
        "{whence}: `cmd` must be a non-empty list of words (no shell)"
    ))
}

fn parse_generated(raw: Option<&Value>) -> Result<Vec<Generated>, ConfigError> {
    let items = match raw {
        None | Some(Value::Null) => return Ok(Vec::new()),
        Some(Value::Seq(items)) => items,
        Some(_) => return bad("`generated` must be a list of {path, cmd}"),
    };
    let mut out = Vec::new();
    for (index, item) in items.iter().enumerate() {
        let i = index + 1;
        let Some(map) = item.as_map() else {
            return bad(format!("generated entry {i} needs `path` and `cmd`"));
        };
        let Some(path) = yv::text(map.get("path")) else {
            return bad(format!("generated entry {i} needs `path` and `cmd`"));
        };
        let block = match map.get("block") {
            None => String::new(),
            Some(Value::Str(name)) if BLOCK.is_match(name) => name.clone(),
            Some(_) => {
                return bad(format!(
                    "generated entry {i}: `block` must be a name of lower-case letters, digits and `-`"
                ));
            }
        };
        out.push(Generated {
            path: path.to_owned(),
            cmd: argv(map.get("cmd"), &format!("generated entry {i}"))?,
            block,
        });
    }
    Ok(out)
}

fn parse_boundaries(raw: Option<&Value>) -> Result<Vec<String>, ConfigError> {
    match raw {
        None | Some(Value::Null) => Ok(Vec::new()),
        Some(Value::Map(map)) => argv(map.get("cmd"), "boundaries"),
        Some(_) => bad("`boundaries` must be a mapping with `cmd`"),
    }
}

fn parse_part(name: &str, raw: &Value) -> Result<Part, ConfigError> {
    let Some(map) = raw.as_map() else {
        return bad(format!(
            "part '{name}' must be a mapping with `present` or `exempt`"
        ));
    };
    let present = map.get("present").filter(|v| !matches!(v, Value::Null));
    let exempt = map.get("exempt").filter(|v| !matches!(v, Value::Null));
    if present.is_none() == exempt.is_none() {
        return bad(format!(
            "part '{name}' needs exactly one of `present` and `exempt`"
        ));
    }
    if let Some(present) = present {
        let paths: Vec<String> = match present {
            Value::Seq(items) => items
                .iter()
                .filter_map(|p| yv::text(Some(p)).map(str::to_owned))
                .collect(),
            _ => Vec::new(),
        };
        let total = present.as_seq().map_or(0, <[Value]>::len);
        if total == 0 || paths.len() != total {
            return bad(format!(
                "part '{name}': `present` must be a non-empty list of paths"
            ));
        }
        return Ok(Part {
            name: name.to_owned(),
            present: paths,
            exempt: String::new(),
        });
    }
    match exempt {
        Some(Value::Str(reason)) if !needs_core::py::strip(reason).is_empty() => Ok(Part {
            name: name.to_owned(),
            present: Vec::new(),
            exempt: needs_core::py::strip(reason).to_owned(),
        }),
        _ => bad(format!("part '{name}': `exempt` needs a reason")),
    }
}

fn string(raw: &Mapping, key: &str) -> Result<String, ConfigError> {
    match raw.get(key) {
        None => Ok(String::new()),
        Some(Value::Str(text)) => Ok(text.clone()),
        Some(_) => bad(format!("masthead `{key}` must be a string")),
    }
}

fn parse_links(raw: Option<&Value>) -> Result<Vec<Link>, ConfigError> {
    let items = match raw {
        Some(value) if value.truthy() => value,
        _ => return Ok(Vec::new()),
    };
    let Some(items) = items.as_seq() else {
        return bad("masthead `links` entries need `text` and `url`");
    };
    let mut links = Vec::new();
    for item in items {
        let pair = item
            .as_map()
            .and_then(|m| Some((yv::text(m.get("text"))?, yv::text(m.get("url"))?)));
        let Some((text, url)) = pair else {
            return bad("masthead `links` entries need `text` and `url`");
        };
        links.push(Link {
            text: text.to_owned(),
            url: url.to_owned(),
        });
    }
    Ok(links)
}

fn parse_masthead(raw: Option<&Value>) -> Result<Option<Masthead>, ConfigError> {
    let map = match raw {
        None | Some(Value::Null) => return Ok(None),
        Some(Value::Map(map)) => map,
        Some(_) => return bad("`masthead` must be a mapping"),
    };
    let logo = string(map, "logo")?;
    if logo.is_empty() {
        return bad("masthead needs `logo` (a path to an image)");
    }
    let height = match map.get("height") {
        None => 64,
        Some(Value::Int(n)) if *n > 0 => *n,
        Some(_) => return bad("masthead `height` must be a positive integer"),
    };
    let badges: Vec<String> = match map.get("badges") {
        None => Vec::new(),
        Some(Value::Seq(items))
            if items
                .iter()
                .all(|b| matches!(b, Value::Str(s) if BADGES.contains(&s.as_str()))) =>
        {
            items.iter().map(Value::py_str).collect()
        }
        Some(_) => {
            return bad(format!(
                "masthead `badges` must be a list from: {}",
                BADGES.join(", ")
            ));
        }
    };
    let registry = string(map, "registry")?;
    if !registry.is_empty()
        && !registry
            .split_once(':')
            .is_some_and(|(kind, name)| REGISTRIES.contains(&kind) && !name.trim().is_empty())
    {
        return bad(format!(
            "masthead `registry` must look like `pypi:<name>` ({})",
            REGISTRIES.join(", ")
        ));
    }
    let repo = string(map, "repo")?;
    let has = |name: &str| badges.iter().any(|b| b == name);
    if (has("ci") || has("license")) && !REPO.is_match(&repo) {
        return bad("masthead badges ci and license need `repo: <owner>/<name>`");
    }
    if has("version") && registry.is_empty() {
        return bad("masthead badge version needs `registry: <pypi|crates|npm>:<name>`");
    }
    let uses: Vec<String> = match map.get("uses") {
        None => Vec::new(),
        Some(Value::Seq(items))
            if items
                .iter()
                .all(|u| matches!(u, Value::Str(s) if is_tool(s))) =>
        {
            items.iter().map(Value::py_str).collect()
        }
        Some(_) => {
            return bad(format!(
                "masthead `uses` must be a list from: {}",
                tool_list()
            ));
        }
    };
    let logo_animated = string(map, "logo_animated")?;
    let logo_animated_dark = string(map, "logo_animated_dark")?;
    if !logo_animated_dark.is_empty() && logo_animated.is_empty() {
        return bad("masthead `logo_animated_dark` needs `logo_animated`");
    }
    let logo_dark = string(map, "logo_dark")?;
    let alt = string(map, "alt")?;
    let tagline = string(map, "tagline")?;
    let links = parse_links(map.get("links"))?;
    Ok(Some(Masthead {
        logo,
        logo_dark,
        logo_animated,
        logo_animated_dark,
        alt,
        height,
        tagline,
        repo,
        registry,
        badges,
        uses,
        links,
        needs: map.get("needs").is_some_and(Value::truthy),
    }))
}

fn parse_readme(
    raw: Option<&Value>,
    masthead: Option<&Masthead>,
) -> Result<Option<Readme>, ConfigError> {
    let map = match raw {
        None | Some(Value::Null) => return Ok(None),
        Some(Value::Map(map)) => map,
        Some(_) => return bad("`readme` must be a mapping with `blocks`"),
    };
    let blocks: Vec<String> = match map.get("blocks") {
        Some(Value::Seq(items))
            if !items.is_empty()
                && items
                    .iter()
                    .all(|b| matches!(b, Value::Str(s) if README_BLOCKS.contains(&s.as_str()))) =>
        {
            items.iter().map(Value::py_str).collect()
        }
        _ => {
            return bad(format!(
                "readme `blocks` must be a non-empty list from: {}",
                README_BLOCKS.join(", ")
            ));
        }
    };
    let repo = match map.get("repo") {
        None => Some(masthead.map_or_else(String::new, |m| m.repo.clone())),
        Some(value) => yv::text(Some(value)).map(str::to_owned),
    };
    let Some(repo) = repo.filter(|repo| REPO.is_match(repo)) else {
        return bad("readme needs `repo: <owner>/<name>` (or `masthead.repo`)");
    };
    let docs_url = match map.get("docs_url") {
        None => String::new(),
        Some(Value::Str(url)) if url.is_empty() || DOCS_URL.is_match(url) => url.clone(),
        Some(_) => return bad("readme `docs_url` must be an https URL"),
    };
    let mut unique: Vec<String> = Vec::new();
    for block in blocks {
        if !unique.contains(&block) {
            unique.push(block);
        }
    }
    Ok(Some(Readme {
        blocks: unique,
        repo,
        docs_url,
    }))
}

fn parse_drift(raw: Option<&Value>) -> Result<Option<Drift>, ConfigError> {
    let map = match raw {
        None | Some(Value::Null) => return Ok(None),
        Some(Value::Map(map)) => map,
        Some(_) => return bad("`drift` must be a mapping with `max_commits`"),
    };
    let max_commits = match map.get("max_commits") {
        None | Some(Value::Null) => None,
        Some(Value::Int(n)) if *n >= 0 => Some(*n),
        Some(_) => return bad("drift `max_commits` must be a non-negative integer"),
    };
    Ok(Some(Drift { max_commits }))
}

fn parse_readme_shape(raw: Option<&Value>) -> Result<ReadmeShape, ConfigError> {
    let map = match raw {
        None | Some(Value::Null) => return Ok(ReadmeShape::default()),
        Some(Value::Map(map)) => map,
        Some(_) => return bad("`readme_shape` must be a mapping with `max_lines` or `strict`"),
    };
    let max_lines = match map.get("max_lines") {
        None | Some(Value::Null) => None,
        Some(Value::Int(n)) if *n > 0 => Some(*n),
        Some(_) => return bad("readme_shape `max_lines` must be a positive integer"),
    };
    let strict = match map.get("strict") {
        None | Some(Value::Null) => false,
        Some(Value::Bool(flag)) => *flag,
        Some(_) => return bad("readme_shape `strict` must be true or false"),
    };
    Ok(ReadmeShape { max_lines, strict })
}

/// `readme_shape.max_lines` of a `dossier.yaml` text, for example an older version of the file.
#[must_use]
pub fn max_lines_in(text: &str) -> Option<i128> {
    let data = yaml::load(text).ok()?;
    parse_readme_shape(data.as_map()?.get("readme_shape"))
        .ok()?
        .max_lines
}

/// Whether `<root>/dossier.yaml` selects the internal profile; false when missing or broken.
#[must_use]
pub fn is_internal(root: &Path) -> bool {
    load(root).is_ok_and(|doc| doc.internal())
}

/// Read and validate `<root>/dossier.yaml`.
///
/// # Errors
///
/// The file is missing, unreadable, not YAML, or does not follow schema 1.
pub fn load(root: &Path) -> Result<Dossier, ConfigError> {
    let path = root.join(FILE_NAME);
    if !path.is_file() {
        return bad(format!(
            "{FILE_NAME} not found: write one with `dossier new dossier`"
        ));
    }
    let text = pyfs::read_text(&path)
        .map_err(|e| ConfigError(format!("{FILE_NAME} could not be read: {e}")))?;
    let data = yaml::load(&text)
        .map_err(|e| ConfigError(format!("{FILE_NAME} is not valid YAML: {e}")))?;
    let Value::Map(data) = data else {
        return bad(format!("{FILE_NAME} must be a mapping"));
    };
    if !data.get("schema").is_some_and(Value::equals_one) {
        return bad(format!(
            "schema must be {SCHEMA}, got {}",
            data.get("schema")
                .map_or_else(|| "None".to_owned(), Value::py_repr)
        ));
    }
    let kind = match data.get("kind") {
        Some(Value::Str(kind)) if KINDS.contains(&kind.as_str()) => kind.clone(),
        other => {
            return bad(format!(
                "kind must be one of {}, got {}",
                KINDS.join(", "),
                other.map_or_else(|| "None".to_owned(), Value::py_repr)
            ));
        }
    };
    let Some(Value::Map(raw_parts)) = data.get("parts") else {
        return bad("`parts` must be a mapping");
    };
    let profile = match data.get("profile") {
        None => "public".to_owned(),
        Some(Value::Str(p)) if PROFILES.contains(&p.as_str()) => p.clone(),
        Some(other) => {
            return bad(format!(
                "profile must be one of {}, got {}",
                PROFILES.join(", "),
                other.py_repr()
            ));
        }
    };
    let version = match data.get("version") {
        None => String::new(),
        Some(Value::Str(v)) if v.is_empty() || v == TAG_VERSION => v.clone(),
        Some(other) => {
            return bad(format!(
                "version must be {TAG_VERSION} or absent, got {}",
                other.py_repr()
            ));
        }
    };
    let mut known = PARTS.to_vec();
    if data.contains("profile") {
        known.push(RECOVERY);
    }
    let mut unknown: Vec<String> = raw_parts
        .keys()
        .filter(|key| !matches!(key, Value::Str(s) if known.contains(&s.as_str())))
        .map(Value::py_str)
        .collect();
    unknown.sort();
    if !unknown.is_empty() {
        return bad(format!(
            "unknown part(s): {} (known: {})",
            unknown.join(", "),
            known.join(", ")
        ));
    }
    let masthead = parse_masthead(data.get("masthead"))?;
    let mut parts = Vec::new();
    for (name, raw) in yv::pairs(raw_parts) {
        parts.push(parse_part(&name.py_str(), raw)?);
    }
    Ok(Dossier {
        kind,
        parts,
        generated: parse_generated(data.get("generated"))?,
        boundaries: parse_boundaries(data.get("boundaries"))?,
        readme: parse_readme(data.get("readme"), masthead.as_ref())?,
        drift: parse_drift(data.get("drift"))?,
        readme_shape: parse_readme_shape(data.get("readme_shape"))?,
        masthead,
        profile,
        version,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn load_text(text: &str) -> Result<Dossier, ConfigError> {
        let dir = tempfile::tempdir().map_err(|e| ConfigError(e.to_string()))?;
        std::fs::write(dir.path().join(FILE_NAME), text).map_err(|e| ConfigError(e.to_string()))?;
        load(dir.path())
    }

    #[test]
    fn reads_a_minimal_file() {
        let doc = load_text(
            "schema: 1\nkind: cli\nparts:\n  identity:\n    present: [README.md]\n  purpose:\n    exempt: none\n",
        );
        let doc = doc.unwrap_or_else(|e| panic!("{e}"));
        assert_eq!(doc.kind, "cli");
        assert_eq!(doc.parts.len(), 2);
        assert_eq!(doc.part("purpose").map(|p| p.exempt.as_str()), Some("none"));
    }

    #[test]
    fn says_what_is_wrong() {
        assert_eq!(
            load_text("schema: 2\n").err().map(|e| e.0),
            Some("schema must be 1, got 2".to_owned())
        );
        assert_eq!(
            load_text("schema: 1\nkind: app\n").err().map(|e| e.0),
            Some("kind must be one of cli, library, web, service, got 'app'".to_owned())
        );
        assert_eq!(
            load_text("- a\n").err().map(|e| e.0),
            Some("dossier.yaml must be a mapping".to_owned())
        );
    }

    #[test]
    fn a_part_needs_exactly_one_of_present_and_exempt() {
        let doc =
            load_text("schema: 1\nkind: cli\nparts:\n  identity: {present: [a], exempt: b}\n");
        assert_eq!(
            doc.err().map(|e| e.0),
            Some("part 'identity' needs exactly one of `present` and `exempt`".to_owned())
        );
    }
}
