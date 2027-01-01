//! The command line. Only the ported commands are here; `scripts/parity.py` compares them with Python's.

use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use clap::{CommandFactory, Parser, Subcommand, ValueEnum};
use needs_core::py;

use crate::checks::{self, CHECKS, claims, quality, readme_current, registry, trace};
use crate::error::Failure;
use crate::model::{CheckResult, Status, exit_code};
use crate::{NAME, PACKAGE, VERSION, config, fix, pyfs, quickstart, scaffold, yv};

const JSON_SCHEMA_VERSION: u32 = 1;
const SKIP_REASON: &str = "not run (--skip)";
const BAD_USAGE: u8 = 2;

#[derive(Debug, Parser)]
#[command(
    name = NAME,
    about = "Check that a repo carries its dossier.",
    disable_version_flag = true,
    arg_required_else_help = true
)]
struct Cli {
    /// Print name, version, package and schemas.
    #[arg(long)]
    version: bool,
    #[command(subcommand)]
    command: Option<Command>,
}

#[derive(Debug, Subcommand)]
enum Command {
    /// Run the checks: a line each, a summary. Exit 0 ok, 1 a fail, 2 an unknown.
    Check(CheckArgs),
    /// Write the template files of a part. Exit 0 all written, 1 a file existed (kept), 2 bad usage.
    New(NewArgs),
    /// Check (default) or rewrite the README masthead block. Exit 0 ok, 1 drift, 2 cannot tell.
    Masthead(WriteArgs),
    /// Check (default) or rewrite the generated README blocks. Exit 0 ok, 1 drift, 2 cannot tell.
    Readme(WriteArgs),
    /// Check (default) docs/quality.md or rewrite its index. Exit 0 ok, 1 a problem, 2 cannot check.
    Quality(WriteArgs),
    /// Run the README blocks marked `<!-- dossier:run -->` (CI). Exit 0 ok, 1 failed, 2 cannot tell.
    Quickstart(RootArgs),
    /// Check (default) the READMEs package registries show. Exit 0 ok, 1 a problem, 2 cannot tell.
    Registry(RegistryArgs),
    /// Print the index of story, retired and feature ids. Exit 0.
    Index(IndexArgs),
    /// Check an items JSON file against the story and feature index. Exit 0 ok/warn, 1 fail, 2 unknown.
    Trace(TraceArgs),
    /// Print a plain-text page for AI agents: commands, flags, exit codes, JSON shape.
    #[command(name = "agent-help")]
    AgentHelp(AgentHelpArgs),
}

#[derive(Debug, clap::Args)]
#[expect(
    clippy::struct_excessive_bools,
    reason = "one field per command-line flag"
)]
struct NewArgs {
    /// Part to write.
    part: String,
    /// Repo root.
    #[arg(long, default_value = ".")]
    root: PathBuf,
    /// Slug of a new decision record (part reasoning).
    #[arg(long, default_value = "first-decision")]
    slug: String,
    /// Overwrite files that exist.
    #[arg(long, overrides_with = "no_force")]
    force: bool,
    /// Keep files that exist (the default).
    #[arg(long = "no-force")]
    no_force: bool,
    /// Print what would be written; write nothing.
    #[arg(long = "dry-run", overrides_with = "no_dry_run")]
    dry_run: bool,
    /// Write the files (the default).
    #[arg(long = "no-dry-run")]
    no_dry_run: bool,
    /// Machine-readable output.
    #[arg(long = "json")]
    as_json: bool,
}

#[derive(Debug, clap::Args)]
struct RootArgs {
    /// Repo root.
    #[arg(long, default_value = ".")]
    root: PathBuf,
}

#[derive(Debug, clap::Args)]
struct WriteArgs {
    /// Repo root.
    #[arg(long, default_value = ".")]
    root: PathBuf,
    /// Rewrite instead of checking.
    #[arg(long)]
    write: bool,
}

#[derive(Debug, clap::Args)]
struct RegistryArgs {
    /// Repo root.
    #[arg(long, default_value = ".")]
    root: PathBuf,
    /// Write each README.registry.md instead of checking.
    #[arg(long)]
    write: bool,
    /// Also ask this repo's URLs on GitHub (uses the network).
    #[arg(long, conflicts_with = "write")]
    live: bool,
}

#[derive(Debug, clap::Args)]
struct AgentHelpArgs {
    /// Only the usage lines, as a Markdown block.
    #[arg(long)]
    commands: bool,
}

#[derive(Debug, clap::Args)]
struct IndexArgs {
    /// Repo root.
    #[arg(long, default_value = ".")]
    root: PathBuf,
    /// Machine-readable output.
    #[arg(long = "json")]
    as_json: bool,
}

#[derive(Debug, clap::Args)]
struct TraceArgs {
    /// Path to the items JSON file.
    #[arg(long)]
    items: PathBuf,
    /// Git revision range (e.g. BASE..HEAD) to check for unchanged affected stories.
    #[arg(long)]
    diff: Option<String>,
    /// Repo root.
    #[arg(long, default_value = ".")]
    root: PathBuf,
    /// Machine-readable output.
    #[arg(long = "json")]
    as_json: bool,
    /// Write check-result/1 JSON Lines.
    #[arg(long, value_enum)]
    format: Option<Format>,
}

#[derive(Debug, Clone, Copy, ValueEnum)]
enum Format {
    CheckResult,
}

#[derive(Debug, clap::Args)]
struct CheckArgs {
    /// One check; default: all.
    name: Option<String>,
    /// Repo root.
    #[arg(long, default_value = ".")]
    root: PathBuf,
    /// Machine-readable output.
    #[arg(long = "json")]
    as_json: bool,
    /// Write check-result/1 JSON Lines.
    #[arg(long, value_enum)]
    format: Option<Format>,
    /// Do not run this check (repeatable).
    #[arg(long)]
    skip: Vec<String>,
    /// `JUnit` XML report(s) for `stories` (repeatable).
    #[arg(long = "results", value_name = "FILE")]
    results: Vec<PathBuf>,
    /// Write the safe fixes, then check the result.
    #[arg(long = "fix", conflicts_with = "diff")]
    apply: bool,
    /// Print the safe fixes as a patch, write nothing; the report goes to stderr.
    #[arg(long)]
    diff: bool,
}

/// Run the program.
pub fn run() -> ExitCode {
    let cli = Cli::parse();
    let done = if cli.version {
        writeln!(
            io::stdout(),
            "{NAME} {VERSION} ({PACKAGE}; {} schema {}, json schema {JSON_SCHEMA_VERSION})",
            config::FILE_NAME,
            config::SCHEMA
        )
        .map(|()| 0)
    } else {
        match cli.command {
            Some(Command::Check(args)) => check(&args),
            Some(Command::New(args)) => new_cmd(&args),
            Some(Command::Masthead(args)) => masthead_cmd(&args),
            Some(Command::Readme(args)) => readme_cmd(&args),
            Some(Command::Quality(args)) => quality_cmd(&args),
            Some(Command::Quickstart(args)) => quickstart_cmd(&args),
            Some(Command::Registry(args)) => registry_cmd(&args),
            Some(Command::Index(args)) => index_cmd(&args),
            Some(Command::Trace(args)) => trace_cmd(&args),
            Some(Command::AgentHelp(args)) => agent_help_cmd(&args),
            None => Cli::command().print_help().map(|()| BAD_USAGE),
        }
    };
    // a closed pipe is the only way the report cannot be written
    ExitCode::from(done.unwrap_or(1))
}

fn known(name: &str) -> bool {
    CHECKS.iter().any(|(check, _)| *check == name)
}

/// What is wrong with the arguments, if anything.
fn usage_problem(args: &CheckArgs) -> Option<String> {
    if args.as_json && args.format.is_some() {
        return Some("--format check-result cannot be used with --json".to_owned());
    }
    let names: Vec<&str> = CHECKS.iter().map(|(name, _)| *name).collect();
    let unknown = |name: &str| format!("unknown check '{name}'; choose from {}", names.join(", "));
    if let Some(name) = args.name.as_deref().filter(|name| !known(name)) {
        return Some(unknown(name));
    }
    let mut strangers: Vec<&String> = args.skip.iter().filter(|name| !known(name)).collect();
    strangers.sort();
    if let Some(name) = strangers.first() {
        return Some(unknown(name));
    }
    if !args.results.is_empty() && args.name.as_deref() != Some("stories") {
        return Some("--results can only be used with check 'stories'".to_owned());
    }
    args.name
        .as_ref()
        .filter(|name| args.skip.contains(name))
        .map(|name| format!("'{name}' is both named and skipped"))
}

fn apply_fixes(root: &Path, selected: &[&str]) -> io::Result<()> {
    let mut err = io::stderr().lock();
    for change in fix::plan(root, selected) {
        match fix::write(&change) {
            Ok(()) => writeln!(err, "fixed {} ({})", change.name, change.checks.join(", "))?,
            Err(exc) => writeln!(err, "not fixed {}: {exc}", change.name)?,
        }
    }
    Ok(())
}

fn write_report(
    out: &mut impl Write,
    as_json: bool,
    format: Option<Format>,
    root: &Path,
    results: &[CheckResult],
    left_out: &[&str],
    code: u8,
) -> io::Result<()> {
    if as_json {
        writeln!(out, "{}", render_json(root, results, left_out, code))
    } else if matches!(format, Some(Format::CheckResult)) {
        write_check_results(out, root, results, left_out)
    } else {
        write_lines(out, results, left_out)
    }
}

fn check(args: &CheckArgs) -> io::Result<u8> {
    let problem = usage_problem(args).or_else(|| {
        (!args.root.is_dir()).then(|| format!("{} is not a directory", args.root.display()))
    });
    if let Some(problem) = problem {
        writeln!(io::stderr(), "error: {problem}")?;
        return Ok(BAD_USAGE);
    }
    let root = pyfs::resolve(&args.root);
    let skipped = |name: &str| args.skip.iter().any(|s| s == name);
    let selected: Vec<&str> = CHECKS
        .iter()
        .map(|(name, _)| *name)
        .filter(|name| args.name.as_deref().is_none_or(|one| one == *name))
        .filter(|name| !skipped(name))
        .collect();
    if args.apply {
        apply_fixes(&root, &selected)?;
    } else if args.diff {
        let out = &mut io::stdout().lock();
        for change in fix::plan(&root, &selected) {
            write!(out, "{}", fix::patch(&change))?;
        }
    }
    let results: Vec<CheckResult> = CHECKS
        .into_iter()
        .filter(|(name, _)| selected.contains(name))
        .map(|(name, check)| {
            if name == "stories" && !args.results.is_empty() {
                checks::run_stories_with_results(&root, &args.results)
            } else {
                checks::run(name, check, &root)
            }
        })
        .collect();
    let code = u8::try_from(exit_code(&results)).unwrap_or(1);
    let left_out: Vec<&str> = CHECKS
        .iter()
        .map(|(name, _)| *name)
        .filter(|name| skipped(name))
        .collect();
    if args.diff {
        let out = &mut io::stderr().lock();
        write_report(
            out,
            args.as_json,
            args.format,
            &root,
            &results,
            &left_out,
            code,
        )?;
    } else {
        let out = &mut io::stdout().lock();
        write_report(
            out,
            args.as_json,
            args.format,
            &root,
            &results,
            &left_out,
            code,
        )?;
    }
    Ok(code)
}

fn write_lines(out: &mut impl Write, results: &[CheckResult], skipped: &[&str]) -> io::Result<()> {
    for result in results {
        writeln!(out, "{}", result.line())?;
    }
    for name in skipped {
        writeln!(out, "skip    {name}: {SKIP_REASON}")?;
    }
    let counts: Vec<String> = [
        Status::Ok,
        Status::Fail,
        Status::Unknown,
        Status::NotApplicable,
    ]
    .into_iter()
    .map(|status| {
        let count = results.iter().filter(|r| r.status == status).count();
        format!("{count} {}", status.as_str())
    })
    .collect();
    writeln!(
        out,
        "summary: {}, {} not run",
        counts.join(", "),
        skipped.len()
    )
}

/// A list of flat objects as `json.dumps(indent=2)` writes it one level down.
fn json_objects(objects: &[Vec<(&str, &str)>]) -> String {
    if objects.is_empty() {
        return "[]".to_owned();
    }
    let items: Vec<String> = objects
        .iter()
        .map(|fields| {
            let fields: Vec<String> = fields
                .iter()
                .map(|(key, value)| format!("      \"{key}\": {}", py::json_string(value)))
                .collect();
            format!("    {{\n{}\n    }}", fields.join(",\n"))
        })
        .collect();
    format!("[\n{}\n  ]", items.join(",\n"))
}

fn render_json(root: &Path, results: &[CheckResult], skipped: &[&str], code: u8) -> String {
    let results: Vec<Vec<(&str, &str)>> = results
        .iter()
        .map(|r| {
            vec![
                ("check", r.check.as_str()),
                ("status", r.status.as_str()),
                ("message", r.message.as_str()),
            ]
        })
        .collect();
    let skipped: Vec<Vec<(&str, &str)>> = skipped
        .iter()
        .map(|name| vec![("check", *name), ("reason", SKIP_REASON)])
        .collect();
    format!(
        "{{\n  \"schema_version\": {JSON_SCHEMA_VERSION},\n  \"tool\": \"{NAME}\",\n  \"version\": \"{VERSION}\",\n  \"root\": {},\n  \"exit_code\": {code},\n  \"results\": {},\n  \"skipped\": {}\n}}",
        py::json_string(&pyfs::show(root)),
        json_objects(&results),
        json_objects(&skipped)
    )
}

/// The subject of the check-result records: `masthead.repo`, else the folder name.
fn subject(root: &Path) -> String {
    let data = pyfs::yaml_mapping(&root.join(config::FILE_NAME));
    let repo = yv::text(yv::map(data.get("masthead")).and_then(|m| m.get("repo")))
        .filter(|repo| !py::strip(repo).is_empty())
        .map(str::to_owned);
    repo.unwrap_or_else(|| {
        let name = pyfs::name(root);
        if name.is_empty() {
            pyfs::show(root)
        } else {
            name
        }
    })
}

struct Record<'a> {
    subject: &'a str,
    check: &'a str,
    outcome: &'a str,
    evidence: &'a str,
}

impl Record<'_> {
    /// One record as `json.dumps` writes it; `part` is the file of a finding.
    fn json(&self, part: Option<&str>) -> String {
        let confidence = if self.outcome == Status::Unknown.as_str() {
            0
        } else {
            100
        };
        let part = part.map_or_else(String::new, |id| {
            format!(
                ", \"part\": {{\"kind\": \"file\", \"id\": {}}}",
                py::json_string(id)
            )
        });
        format!(
            "{{\"subject\": {}, \"check\": {}, \"checker\": \"{NAME} {VERSION}\", \"outcome\": \"{}\", \"evidence\": {}, \"confidence\": {confidence}, \"weight\": 50{part}}}",
            py::json_string(self.subject),
            py::json_string(self.check),
            self.outcome,
            py::json_string(self.evidence),
        )
    }
}

fn write_check_results(
    out: &mut impl Write,
    root: &Path,
    results: &[CheckResult],
    skipped: &[&str],
) -> io::Result<()> {
    let subject = subject(root);
    for result in results {
        let outcome = if result.status == Status::Ok {
            "pass"
        } else {
            result.status.as_str()
        };
        let base = Record {
            subject: &subject,
            check: &result.check,
            outcome,
            evidence: &result.message,
        };
        if result.status != Status::Fail || result.findings.is_empty() {
            writeln!(out, "{}", base.json(None))?;
            continue;
        }
        for finding in &result.findings {
            let check = format!("{}.{}", result.check, finding.rule);
            let record = Record {
                check: &check,
                evidence: &finding.message,
                ..base
            };
            writeln!(out, "{}", record.json(Some(&finding.part)))?;
        }
    }
    // Left out by an option: `info`, so the set says what was not run and no number changes.
    for name in skipped {
        let record = Record {
            subject: &subject,
            check: name,
            outcome: "info",
            evidence: SKIP_REASON,
        };
        writeln!(out, "{}", record.json(None))?;
    }
    Ok(())
}

fn require_dir(root: &Path) -> io::Result<Option<PathBuf>> {
    if !root.is_dir() {
        writeln!(io::stderr(), "error: {} is not a directory", root.display())?;
        return Ok(None);
    }
    Ok(Some(pyfs::resolve(root)))
}

fn new_cmd(args: &NewArgs) -> io::Result<u8> {
    if let Some(reason) = scaffold::not_templated_reason(&args.part) {
        writeln!(io::stderr(), "error: {}: {reason}", args.part)?;
        return Ok(BAD_USAGE);
    }
    if !scaffold::PARTS.contains(&args.part.as_str()) {
        writeln!(
            io::stderr(),
            "error: unknown part '{}'; choose from {}",
            args.part,
            scaffold::PARTS.join(", ")
        )?;
        return Ok(BAD_USAGE);
    }
    if !args.root.is_dir() {
        writeln!(
            io::stderr(),
            "error: {} is not a directory",
            args.root.display()
        )?;
        return Ok(BAD_USAGE);
    }
    let results =
        match scaffold::write(&args.part, &args.root, &args.slug, args.force, args.dry_run) {
            Ok(results) => results,
            Err(err) => {
                writeln!(io::stderr(), "error: {err}")?;
                return Ok(if matches!(err, Failure::UnsafeTarget(_)) {
                    BAD_USAGE
                } else {
                    1
                });
            }
        };
    let code = u8::from(!results.iter().all(|r| r.written));
    let done = if args.dry_run { "would write" } else { "wrote" };
    if args.as_json {
        let owned_files: Vec<[(&str, String); 2]> = results
            .iter()
            .map(|r| {
                let action = if r.written { done } else { "kept" };
                [("path", pyfs::show(&r.path)), ("action", action.to_owned())]
            })
            .collect();
        let files: Vec<Vec<(&str, &str)>> = owned_files
            .iter()
            .map(|pair| {
                vec![
                    (pair[0].0, pair[0].1.as_str()),
                    (pair[1].0, pair[1].1.as_str()),
                ]
            })
            .collect();
        writeln!(
            io::stdout(),
            "{{\n  \"schema_version\": {JSON_SCHEMA_VERSION},\n  \"tool\": \"{NAME}\",\n  \"version\": \"{VERSION}\",\n  \"part\": {},\n  \"dry_run\": {},\n  \"exit_code\": {code},\n  \"files\": {}\n}}",
            py::json_string(&args.part),
            args.dry_run,
            json_objects(&files)
        )?;
    } else {
        for r in &results {
            let path = pyfs::show(&r.path);
            if r.written {
                writeln!(io::stdout(), "{done} {path}")?;
            } else {
                writeln!(io::stdout(), "exists {path} (kept; --force)")?;
            }
        }
    }
    Ok(code)
}

fn masthead_cmd(args: &WriteArgs) -> io::Result<u8> {
    let Some(root) = require_dir(&args.root)? else {
        return Ok(BAD_USAGE);
    };
    if args.write {
        return match claims::masthead_write(&root) {
            Ok(Ok(changed)) => {
                writeln!(
                    io::stdout(),
                    "{}",
                    if changed {
                        "wrote README.md"
                    } else {
                        "unchanged README.md"
                    }
                )?;
                Ok(0)
            }
            Ok(Err(msg)) => {
                writeln!(io::stdout(), "unknown masthead: {msg}")?;
                Ok(2)
            }
            Err(err) => {
                writeln!(io::stdout(), "unknown masthead: {err}")?;
                Ok(2)
            }
        };
    }
    let result = checks::run("masthead", Some(claims::masthead_check), &root);
    writeln!(io::stdout(), "{}", result.line())?;
    Ok(u8::try_from(exit_code(&[result])).unwrap_or(1))
}

fn readme_cmd(args: &WriteArgs) -> io::Result<u8> {
    let Some(root) = require_dir(&args.root)? else {
        return Ok(BAD_USAGE);
    };
    if args.write {
        return match readme_current::write(&root) {
            readme_current::WriteOutcome::Changed(changed) => {
                writeln!(
                    io::stdout(),
                    "{}",
                    if changed {
                        "wrote README.md"
                    } else {
                        "unchanged README.md"
                    }
                )?;
                Ok(0)
            }
            readme_current::WriteOutcome::CannotTell(msg) => {
                writeln!(io::stdout(), "unknown readme-current: {msg}")?;
                Ok(2)
            }
            readme_current::WriteOutcome::Fail(msg) => {
                writeln!(io::stdout(), "fail readme-current: {msg}")?;
                Ok(1)
            }
        };
    }
    let result = checks::run(
        "readme-current",
        Some(|r| Ok(readme_current::check(r))),
        &root,
    );
    writeln!(io::stdout(), "{}", result.line())?;
    Ok(u8::try_from(exit_code(&[result])).unwrap_or(1))
}

fn quality_cmd(args: &WriteArgs) -> io::Result<u8> {
    let Some(root) = require_dir(&args.root)? else {
        return Ok(BAD_USAGE);
    };
    if args.write {
        return match quality::write(&root) {
            Ok(changed) => {
                writeln!(
                    io::stdout(),
                    "{}",
                    if changed {
                        format!("wrote {}", quality::PAGE)
                    } else {
                        format!("unchanged {}", quality::PAGE)
                    }
                )?;
                Ok(0)
            }
            Err(msg) => {
                writeln!(io::stdout(), "fail quality: {msg}")?;
                Ok(1)
            }
        };
    }
    let result = checks::run("quality", Some(|r| Ok(quality::check(r))), &root);
    writeln!(io::stdout(), "{}", result.line())?;
    Ok(u8::try_from(exit_code(&[result])).unwrap_or(1))
}

fn registry_cmd(args: &RegistryArgs) -> io::Result<u8> {
    let Some(root) = require_dir(&args.root)? else {
        return Ok(BAD_USAGE);
    };
    if args.write {
        let (changed, problems) = match registry::write(&root) {
            Ok(pair) => pair,
            Err(err) => (Vec::new(), vec![err.to_string()]),
        };
        for name in &changed {
            writeln!(io::stdout(), "wrote {name}")?;
        }
        for problem in &problems {
            writeln!(io::stdout(), "fail registry: {problem}")?;
        }
        if changed.is_empty() && problems.is_empty() {
            writeln!(io::stdout(), "unchanged")?;
        }
        return Ok(u8::from(!problems.is_empty()));
    }
    let mut results = vec![checks::run("registry", Some(registry::check), &root)];
    if args.live {
        results.push(checks::run("registry", Some(registry::probe), &root));
    }
    for result in &results {
        writeln!(io::stdout(), "{}", result.line())?;
    }
    Ok(u8::try_from(exit_code(&results)).unwrap_or(1))
}

fn quickstart_cmd(args: &RootArgs) -> io::Result<u8> {
    let Some(root) = require_dir(&args.root)? else {
        return Ok(BAD_USAGE);
    };
    let result = quickstart::run(&root);
    writeln!(io::stdout(), "{}", result.line())?;
    Ok(u8::try_from(exit_code(&[result])).unwrap_or(1))
}

fn index_cmd(args: &IndexArgs) -> io::Result<u8> {
    let Some(root) = require_dir(&args.root)? else {
        return Ok(BAD_USAGE);
    };
    let data = match trace::build_index(&root) {
        Ok(data) => data,
        Err(err) => {
            writeln!(io::stderr(), "error: {err}")?;
            return Ok(BAD_USAGE);
        }
    };
    if args.as_json {
        let payload = serde_json::json!({
            "schema_version": JSON_SCHEMA_VERSION,
            "tool": NAME,
            "version": VERSION,
            "root": pyfs::show(&root),
            "stories": data.stories,
            "retired": data.retired,
            "features": data.features,
        });
        let rendered = serde_json::to_string_pretty(&payload).map_err(io::Error::other)?;
        writeln!(io::stdout(), "{rendered}")?;
        return Ok(0);
    }
    let out = &mut io::stdout().lock();
    for story in &data.stories {
        let status = if story.status.is_empty() {
            "-"
        } else {
            story.status.as_str()
        };
        writeln!(
            out,
            "{:<8} {:<8} {}:{}",
            story.id, status, story.file, story.line
        )?;
    }
    for retired in &data.retired {
        writeln!(
            out,
            "{:<8} {:<8} {}:{}",
            retired.id, "retired", retired.file, retired.line
        )?;
    }
    for feat in &data.features {
        writeln!(
            out,
            "{:<8} {:<8} {}:{}",
            feat.id, feat.status, feat.file, feat.line
        )?;
    }
    Ok(0)
}

fn trace_cmd(args: &TraceArgs) -> io::Result<u8> {
    if args.as_json && args.format.is_some() {
        writeln!(
            io::stderr(),
            "error: --format check-result cannot be used with --json"
        )?;
        return Ok(BAD_USAGE);
    }
    let Some(root) = require_dir(&args.root)? else {
        return Ok(BAD_USAGE);
    };
    let results = trace::trace(&root, &args.items, args.diff.as_deref());
    let code = u8::try_from(exit_code(&results)).unwrap_or(1);
    let out = &mut io::stdout().lock();
    write_report(out, args.as_json, args.format, &root, &results, &[], code)?;
    Ok(code)
}

fn agent_help_page() -> String {
    let checks: Vec<&str> = CHECKS.iter().map(|(name, _)| *name).collect();
    let checks = checks.join(", ");
    let schema = JSON_SCHEMA_VERSION;
    let config_schema = config::SCHEMA;
    let parts = scaffold::PARTS.join(", ");
    format!(
        "\
{NAME} {VERSION}: check that a repo carries the documents that explain it. No LLM, no network.

COMMANDS
  dossier check [NAME] [--root DIR] [--skip CHECK]... [--results FILE]... [--fix | --diff] [--json | --format check-result]
      Run all checks, or one: {checks}.
      --results FILE (repeatable, only with `stories`) reads JUnit XML reports and checks that every `built`
      accept line's test ran and passed; reports \"N of M lines passed\" per story (fails for `public: true`
      features in docs/features.yaml, warns otherwise; unreadable or non-XML is unknown).
      --fix writes the safe fixes of the checks that run, then checks; --diff prints them as a patch on stdout
      and writes nothing (the report goes to stderr). Safe means only derived text changes: marked
      `generated:` blocks (contracts), the masthead block behind `uses` badges (claims), the readme blocks
      (readme-current), the index of docs/quality.md (quality) and README.registry.md (registry). Everything
      else is only reported.
      --skip leaves a check out (repeatable): it prints \"skip\" and does not change the exit code.
      Default: \"<status> <check>: <message>\" per check, status ok | fail | unknown | n-a (nothing to
      check: not a pass), then \"summary: N ok, N fail, N unknown, N n-a, N not run\".
      --format check-result emits one check-result/1 JSON record per line with the same exit codes;
      a skipped check is an \"info\" record, one with nothing to check is \"n-a\".
  dossier new PART [--root DIR] [--slug SLUG] [--force] [--dry-run] [--json]
      Write the templates of a part: {parts}.
      Keeps an existing file unless --force. --dry-run writes nothing. --slug names a decision record.
  dossier masthead [--root DIR] [--write]
      Check that the README block between the `dossier:masthead` markers matches the `masthead:` section
      of dossier.yaml (exit 1 on drift); --write rewrites it. Fields: logo, logo_dark, logo_animated, alt,
      height, tagline, repo, registry (pypi|crates|npm:<name>), badges (ci, version, license),
      uses (static \"uses X\" badges, only for checkers the repo runs), links [{{text, url}}], needs.
  dossier readme [--root DIR] [--write]
      Check that the README blocks named in the `readme:` section of dossier.yaml match the repo (exit 1 on
      drift); --write rewrites them. blocks: badges, install, commands, docs, features; repo, docs_url.
      Each block sits between `<!-- dossier:readme-NAME:start -->` and `<!-- dossier:readme-NAME:end -->`.
  dossier quality [--root DIR] [--write]
      Check docs/quality.md (opt-in: the page, a dossier.yaml part listing it, or `Conformance:
      quality-requirements` in AGENTS.md): one yaml block per `## QA-n`, resolving measures, checks and links,
      a current index; --write rewrites the index. It cannot check whether a test means the requirement,
      whether the number is right, or whether a gate actually ran.
  dossier quickstart [--root DIR]
      Run, line by line in the repo root, each fenced shell block that follows a `<!-- dossier:run -->`
      line in README.md. Opt-in, for a CI job in a clean checkout, never a commit hook. Unmarked blocks are
      never run; a marked block must be safe to run (no sudo, no secrets). The first failing line fails
      the run (exit 1) and is printed; no marked block is exit 2.
  dossier registry [--root DIR] [--write | --live]
      Check that no README a package registry shows (the `readme` of a publishable Cargo.toml or
      pyproject.toml) has a relative link or image, and that each README.registry.md matches the README.md
      beside it; --write generates the copies with URLs of the tag v<version>. --live also asks this repo's
      own GitHub URLs (network; for a release or a scheduled run), exit 1 on a dead one.
  dossier index [--root DIR] [--json]
      List story ids with status and file:line, retired ids, and feature ids from docs/user-stories.md and
      docs/features.yaml. Exit 0.
  dossier trace --items FILE [--root DIR] [--diff BASE..HEAD] [--json | --format check-result]
      Check a generic JSON list of items (id, affects, feature, open) against the story and feature index:
      unknown ids fail (exit 1), retired ids warn (exit 0), valid ids pass (exit 0). With --diff, an
      affected story whose block did not change in the range without a Story-unchanged: trailer warns.
  dossier agent-help [--commands]
      This page; --commands prints only the usage lines, as a Markdown block for a README.
  dossier --version
      Name, version, package and schema versions.

EXIT CODES
  check: 0 all ok or n-a; 1 a check failed; 2 a check could not tell (unknown is never a pass) or bad usage.
  new:   0 all written; 1 a file existed and was kept; 2 bad usage (unknown part, identity).

JSON (schema_version {schema})
  check --json: {{\"schema_version\", \"tool\", \"version\", \"root\", \"exit_code\",
                 \"results\": [{{\"check\", \"status\", \"message\"}}], \"skipped\": [{{\"check\", \"reason\"}}]}}
  new --json:   {{\"schema_version\", \"tool\", \"version\", \"part\", \"dry_run\", \"exit_code\",
                 \"files\": [{{\"path\", \"action\": \"wrote\" | \"would write\" | \"kept\"}}]}}

INPUT
  dossier.yaml (schema {config_schema}): schema, kind (cli | library | web | service),
  parts (each: present: [paths] or exempt: reason),
  optional generated: [{{path, block, cmd}}] (block is optional) and boundaries: {{cmd}}.
  Commands are argv lists, run without a shell in the repo root, with a timeout;
  a command that is not installed gives unknown.

NOTES
  Files are read as data. Checking a repo runs only the commands that repo declares.
"
    )
}

fn agent_help_cmd(args: &AgentHelpArgs) -> io::Result<u8> {
    let page = agent_help_page();
    if args.commands {
        let mut lines = vec!["```text".to_owned()];
        for line in page.lines() {
            if line.starts_with("  dossier ") {
                lines.push(line.trim().to_owned());
            }
        }
        lines.push("```".to_owned());
        writeln!(io::stdout(), "{}", lines.join("\n"))?;
        return Ok(0);
    }
    write!(io::stdout(), "{page}")?;
    Ok(0)
}
