//! The `evocaslab-dossier` binary: the same program under the package name, for `uvx` and `cargo install`.

fn main() -> std::process::ExitCode {
    dossier::cli::run()
}
