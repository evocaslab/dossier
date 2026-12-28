//! The command line. Only the ported commands are here; `scripts/parity.py` compares them with Python's.

use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use clap::{CommandFactory, Parser, Subcommand, ValueEnum};
use needs_core::py;

use crate::checks::{self, CHECKS};
use crate::model::{CheckResult, Status, exit_code};
use crate::{NAME, PACKAGE, VERSION, config, fix, pyfs, yv};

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
    #[arg(long = "json", conflicts_with = "format")]
    as_json: bool,
    /// Write check-result/1 JSON Lines.
    #[arg(long, value_enum)]
    format: Option<Format>,
    /// Do not run this check (repeatable).
    #[arg(long)]
    skip: Vec<String>,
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
    args: &CheckArgs,
    root: &Path,
    results: &[CheckResult],
    left_out: &[&str],
    code: u8,
) -> io::Result<()> {
    if args.as_json {
        writeln!(out, "{}", render_json(root, results, left_out, code))
    } else if matches!(args.format, Some(Format::CheckResult)) {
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
        .map(|(name, check)| checks::run(name, check, &root))
        .collect();
    let code = u8::try_from(exit_code(&results)).unwrap_or(1);
    let left_out: Vec<&str> = CHECKS
        .iter()
        .map(|(name, _)| *name)
        .filter(|name| skipped(name))
        .collect();
    if args.diff {
        let out = &mut io::stderr().lock();
        write_report(out, args, &root, &results, &left_out, code)?;
    } else {
        let out = &mut io::stdout().lock();
        write_report(out, args, &root, &results, &left_out, code)?;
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
