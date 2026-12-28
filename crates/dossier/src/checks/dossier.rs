//! `dossier`: `dossier.yaml` lists every part its kind requires, with existing paths or a reason.

use std::path::Path;

use crate::config::{self, Dossier, INTERNAL_REQUIRED};
use crate::error::Result;
use crate::model::CheckResult;

const NAME: &str = "dossier";

/// In the internal profile `purpose` and `agents` cannot be exempt, and `agents` names AGENTS.md.
fn internal_problems(doc: &Dossier) -> Vec<String> {
    let mut out: Vec<String> = INTERNAL_REQUIRED
        .iter()
        .filter(|name| doc.part(name).is_some_and(|p| !p.exempt.is_empty()))
        .map(|name| format!("part '{name}' cannot be exempt in the internal profile"))
        .collect();
    if let Some(agents) = doc.part("agents") {
        if !agents.present.is_empty() && !agents.present.iter().any(|p| p == "AGENTS.md") {
            out.push("part 'agents' must list AGENTS.md in the internal profile".to_owned());
        }
    }
    out
}

pub(super) fn check(root: &Path) -> Result<CheckResult> {
    let doc = match config::load(root) {
        Ok(doc) => doc,
        Err(error) => return Ok(CheckResult::fail(NAME, error.to_string())),
    };
    let mut problems: Vec<String> = doc
        .required()
        .into_iter()
        .filter(|name| doc.part(name).is_none())
        .map(|name| format!("required part '{name}' is not listed"))
        .collect();
    if doc.internal() {
        problems.extend(internal_problems(&doc));
    }
    for part in &doc.parts {
        problems.extend(
            part.present
                .iter()
                .filter(|rel| !root.join(rel).exists())
                .map(|rel| format!("part '{}': {rel} not found", part.name)),
        );
    }
    if !problems.is_empty() {
        return Ok(CheckResult::fail(NAME, problems.join("; ")));
    }
    let exempt = doc.parts.iter().filter(|p| !p.exempt.is_empty()).count();
    let profile = if doc.internal() {
        ", internal profile"
    } else {
        ""
    };
    Ok(CheckResult::ok(
        NAME,
        format!(
            "kind {}{profile}: {} part(s) present, {exempt} exempt",
            doc.kind,
            doc.parts.len() - exempt
        ),
    ))
}
