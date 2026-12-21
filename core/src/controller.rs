//! Work admission, retry decisions and run accounting.

#[derive(Debug)]
pub struct Controller {
    limit: u64,
    retries: u64,
    running: u64,
    succeeded: u64,
    skipped: u64,
    failed: u64,
    retried: u64,
    peak: u64,
    inserted: u64,
    updated: u64,
    unchanged: u64,
    invalid: u64,
}

impl Controller {
    pub fn new(limit: u64, retries: u64) -> Self {
        Self {
            limit,
            retries,
            running: 0,
            succeeded: 0,
            skipped: 0,
            failed: 0,
            retried: 0,
            peak: 0,
            inserted: 0,
            updated: 0,
            unchanged: 0,
            invalid: 0,
        }
    }
    pub fn capacity(&self) -> u64 {
        self.limit - self.running
    }
    pub fn dispatch(&mut self, count: u64) -> Result<(), &'static str> {
        if count > self.capacity() {
            return Err("Too many tasks");
        }
        self.running += count;
        self.peak = self.peak.max(self.running);
        Ok(())
    }
    pub fn committed(&mut self, counts: (u64, u64, u64), invalid: u64) {
        self.inserted += counts.0;
        self.updated += counts.1;
        self.unchanged += counts.2;
        self.invalid += invalid;
    }
    /// Finish one running item. Attempts are numbered starting at one.
    pub fn finish(
        &mut self,
        outcome: &str,
        attempt: u64,
        retryable: bool,
    ) -> Result<&'static str, &'static str> {
        if self.running == 0 {
            return Err("No running work");
        }
        self.running -= 1;
        Ok(match outcome {
            "success" => {
                self.succeeded += 1;
                "done"
            }
            "skip" => {
                self.skipped += 1;
                "skipped"
            }
            _ if retryable && attempt <= self.retries => {
                self.retried += 1;
                "pending"
            }
            _ => {
                self.failed += 1;
                "failed"
            }
        })
    }
    pub fn settle(&self, fatal: bool, quality_ok: bool) -> &'static str {
        if fatal || self.running > 0 || !quality_ok {
            "failed"
        } else if self.failed == 0 && self.invalid == 0 {
            "succeeded"
        } else if self.succeeded > 0 || self.inserted + self.updated > 0 {
            "partial"
        } else {
            "failed"
        }
    }
}

macro_rules! counters {
    ($($name:ident),*) => {
        impl Controller {
            $(pub fn $name(&self) -> u64 { self.$name })*
        }
    };
}

counters!(
    limit, retries, running, succeeded, skipped, failed, retried, peak, inserted, updated,
    unchanged, invalid
);

#[cfg(test)]
mod tests {
    use super::Controller;

    #[test]
    fn admission_and_completion_errors_leave_capacity_intact() {
        let mut c = Controller::new(2, 1);
        assert_eq!(c.finish("success", 1, false), Err("No running work"));
        c.dispatch(2).unwrap();
        assert_eq!(c.dispatch(1), Err("Too many tasks"));
        assert_eq!((c.running(), c.peak(), c.capacity()), (2, 2, 0));
        assert_eq!(c.settle(false, true), "failed");
        assert_eq!(c.finish("success", 1, true), Ok("done"));
        assert_eq!(c.finish("skip", 1, true), Ok("skipped"));
        assert_eq!((c.succeeded(), c.skipped(), c.capacity()), (1, 1, 2));
        assert_eq!(c.settle(false, true), "succeeded");
    }

    #[test]
    fn retries_require_both_budget_and_retryable_outcome() {
        let mut c = Controller::new(2, 1);
        c.dispatch(2).unwrap();
        assert_eq!(c.finish("error", 1, true), Ok("pending"));
        assert_eq!(c.finish("error", 1, false), Ok("failed"));
        c.dispatch(1).unwrap();
        assert_eq!(c.finish("error", 2, true), Ok("failed"));
        assert_eq!((c.retried(), c.failed(), c.peak()), (1, 2, 2));
        assert_eq!(c.settle(false, true), "failed");
    }

    #[test]
    fn settlement_distinguishes_partial_writes_from_fatal_failures() {
        let mut c = Controller::new(1, 0);
        c.committed((0, 0, 1), 1);
        assert_eq!(c.settle(false, true), "failed");
        c.committed((1, 2, 3), 0);
        assert_eq!(
            (c.inserted(), c.updated(), c.unchanged(), c.invalid()),
            (1, 2, 4, 1)
        );
        assert_eq!(c.settle(false, true), "partial");
        assert_eq!(c.settle(true, true), "failed");
        assert_eq!(c.settle(false, false), "failed");
    }
}
