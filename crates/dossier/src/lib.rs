//! Dossier: checks that a repo carries the documents that explain it.
//!
//! A port of the Python tool of the same name, check by check: a ported check prints the same, byte for byte,
//! on the fixtures of the repo (`scripts/parity.py` runs both and compares).

pub mod checks;
pub mod cli;
pub mod config;
pub mod diff;
pub mod error;
pub mod fix;
mod html_entities;
pub mod model;
pub mod pat;
pub mod proc;
pub mod pyfs;
pub mod quickstart;
pub mod scaffold;
pub mod text;
pub mod wiring;
pub mod yv;

/// The tool name.
pub const NAME: &str = "dossier";
/// The package name.
pub const PACKAGE: &str = "evocaslab-dossier";
/// The version of the tool.
pub const VERSION: &str = env!("CARGO_PKG_VERSION");
