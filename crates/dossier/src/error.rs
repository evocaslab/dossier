//! The one error type of the crate: what Python's uncaught exceptions were (a traceback and exit code 1).

use std::path::PathBuf;

/// A failure that stops a command (a check never turns it into `fail` or `unknown`: Python crashed there too).
#[derive(Debug, thiserror::Error)]
pub enum Failure {
    /// A file could not be read or written.
    #[error("{}: {source}", path.display())]
    Io {
        /// The file.
        path: PathBuf,
        /// The operating-system error.
        source: std::io::Error,
    },
    /// A file is not UTF-8 (Python's `UnicodeDecodeError`).
    #[error("{}: not valid UTF-8", path.display())]
    Utf8 {
        /// The file.
        path: PathBuf,
        /// The first byte that is not UTF-8.
        offset: usize,
    },
    /// A file to write is not a file of the repo.
    #[error("{0}")]
    UnsafeTarget(String),
    /// Input that Python's standard library rejects with an exception nobody catches.
    #[error("{0}")]
    Crash(String),
}

/// The result of an operation that may stop the command.
pub type Result<T, E = Failure> = std::result::Result<T, E>;

impl Failure {
    /// A crash with a message.
    #[must_use]
    pub fn crash(message: impl Into<String>) -> Self {
        Self::Crash(message.into())
    }
}
