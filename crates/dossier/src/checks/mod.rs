//! The checks. Each takes the repo root and returns one [`CheckResult`]. No network, no LLM.
//!
//! A check without a function here is still Python only: the binary says `unknown`, never a pass.

mod agents;
mod boundaries;
pub(crate) mod claims;
pub(crate) mod contracts;
mod decisions;
mod dossier;
mod drift;
mod features;
mod freshness;
mod front_door;
mod links;
mod placeholders;
pub(crate) mod quality;
mod reachable;
pub(crate) mod readme_current;
mod readme_icons;
mod readme_shape;
pub(crate) mod registry;
mod stories;
mod testindex;
pub(crate) mod trace;

use std::path::{Path, PathBuf};

use crate::error::{Failure, Result};
use crate::model::CheckResult;
use crate::text;

/// A ported check.
pub type Check = fn(&Path) -> Result<CheckResult>;

/// Every check of the tool, in the order it runs, with its function when it is ported.
pub const CHECKS: [(&str, Option<Check>); 18] = [
    ("front-door", Some(front_door::check)),
    ("links", Some(links::check)),
    ("dossier", Some(|root| Ok(dossier::check(root)))),
    ("reachable", Some(|root| Ok(reachable::check(root)))),
    ("readme-shape", Some(readme_shape::check)),
    ("decisions", Some(decisions::check)),
    ("stories", Some(stories::check)),
    ("features", Some(|root| Ok(features::check(root)))),
    ("placeholders", Some(placeholders::check)),
    ("quality", Some(|root| Ok(quality::check(root)))),
    ("freshness", Some(freshness::check)),
    ("drift", Some(drift::check)),
    ("contracts", Some(contracts::check)),
    ("boundaries", Some(boundaries::check)),
    ("registry", Some(registry::check)),
    ("claims", Some(claims::check)),
    (
        "readme-current",
        Some(|root| Ok(readme_current::check(root))),
    ),
    ("agents", Some(agents::check)),
];

/// Run one check; a file it cannot read makes it `unknown`, never a crash that stops the others.
#[must_use]
pub fn run(name: &str, check: Option<Check>, root: &Path) -> CheckResult {
    let Some(check) = check else {
        return CheckResult::unknown(name, "not ported to Rust yet: use the Python tool");
    };
    check(root).unwrap_or_else(|error| failure_to_unknown(name, root, error))
}

/// Run `stories` with `JUnit` XML `--results` files.
#[must_use]
pub fn run_stories_with_results(root: &Path, result_files: &[PathBuf]) -> CheckResult {
    stories::check_with_results(root, result_files)
        .unwrap_or_else(|error| failure_to_unknown("stories", root, error))
}

fn failure_to_unknown(name: &str, root: &Path, error: Failure) -> CheckResult {
    let message = match error {
        Failure::Utf8 { path, offset } => {
            format!("{} is not UTF-8 (byte {offset})", text::rel(root, &path))
        }
        Failure::Io { path, source } => {
            let reason = source.to_string();
            let reason = reason.split(" (os error").next().unwrap_or_default();
            format!(
                "could not read: [Errno {}] {reason}: '{}'",
                source.raw_os_error().unwrap_or_default(),
                path.display()
            )
        }
        Failure::Crash(message) => format!("could not read: {message}"),
        // only a command that writes raises it, no check does
        Failure::UnsafeTarget(message) => message,
    };
    CheckResult::unknown(name, message)
}
