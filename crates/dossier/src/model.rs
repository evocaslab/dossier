//! Result types shared by every check.

/// Outcome of one check. `unknown` is never a pass, and neither is `n-a` (nothing to check).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Status {
    /// The check passed.
    Ok,
    /// The check found a problem.
    Fail,
    /// The check could not tell.
    Unknown,
    /// There was nothing for the check to check.
    NotApplicable,
}

impl Status {
    /// The word printed for the status.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Ok => "ok",
            Self::Fail => "fail",
            Self::Unknown => "unknown",
            Self::NotApplicable => "n-a",
        }
    }
}

/// One problem found by a check: the rule it broke, the file part it is about and a short reason.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Finding {
    /// The rule.
    pub rule: String,
    /// The file the finding is about.
    pub part: String,
    /// The reason.
    pub message: String,
}

/// One line of output: a check name, its status and a short reason, with the findings behind a fail.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CheckResult {
    /// The check name.
    pub check: String,
    /// The status.
    pub status: Status,
    /// The reason.
    pub message: String,
    /// The findings behind a fail.
    pub findings: Vec<Finding>,
}

impl CheckResult {
    /// A result without findings.
    #[must_use]
    pub fn new(check: &str, status: Status, message: impl Into<String>) -> Self {
        Self {
            check: check.to_owned(),
            status,
            message: message.into(),
            findings: Vec::new(),
        }
    }

    /// An `ok` line.
    #[must_use]
    pub fn ok(check: &str, message: impl Into<String>) -> Self {
        Self::new(check, Status::Ok, message)
    }

    /// A `fail` line.
    #[must_use]
    pub fn fail(check: &str, message: impl Into<String>) -> Self {
        Self::new(check, Status::Fail, message)
    }

    /// An `unknown` line: the check could not tell; never a pass.
    #[must_use]
    pub fn unknown(check: &str, message: impl Into<String>) -> Self {
        Self::new(check, Status::Unknown, message)
    }

    /// An `n-a` line: there was nothing to check; never a pass.
    #[must_use]
    pub fn not_applicable(check: &str, message: impl Into<String>) -> Self {
        Self::new(check, Status::NotApplicable, message)
    }

    /// Render as `status check: message`.
    #[must_use]
    pub fn line(&self) -> String {
        format!(
            "{:<7} {}: {}",
            self.status.as_str(),
            self.check,
            self.message
        )
    }
}

/// 0 all ok or n-a, 1 any fail, 2 no fail but an unknown (or nothing ran).
#[must_use]
pub fn exit_code(results: &[CheckResult]) -> i32 {
    if results.iter().any(|r| r.status == Status::Fail) {
        1
    } else if results.is_empty() || results.iter().any(|r| r.status == Status::Unknown) {
        2
    } else {
        0
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn line_pads_the_status() {
        assert_eq!(
            CheckResult::ok("links", "fine").line(),
            "ok      links: fine"
        );
        assert_eq!(
            CheckResult::unknown("links", "x").line(),
            "unknown links: x"
        );
    }

    #[test]
    fn exit_code_ranks_fail_over_unknown() {
        let ok = CheckResult::ok("a", "");
        let unknown = CheckResult::unknown("b", "");
        let fail = CheckResult::fail("c", "");
        assert_eq!(exit_code(std::slice::from_ref(&ok)), 0);
        assert_eq!(exit_code(&[ok, unknown.clone()]), 2);
        assert_eq!(exit_code(&[unknown, fail]), 1);
        assert_eq!(exit_code(&[]), 2);
    }
}
