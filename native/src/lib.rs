use pyo3::prelude::*;
mod network;
mod store;

#[pyclass(get_all)]
struct Controller {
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

#[pymethods]
impl Controller {
    #[new]
    fn new(limit: u64, retries: u64) -> Self {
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
    fn capacity(&self) -> u64 {
        self.limit - self.running
    }
    fn dispatch(&mut self, count: u64) -> PyResult<()> {
        if count > self.capacity() {
            return Err(pyo3::exceptions::PyRuntimeError::new_err("Too many tasks"));
        }
        self.running += count;
        self.peak = self.peak.max(self.running);
        Ok(())
    }
    fn committed(&mut self, counts: (u64, u64, u64), invalid: u64) {
        self.inserted += counts.0;
        self.updated += counts.1;
        self.unchanged += counts.2;
        self.invalid += invalid;
    }
    fn finish(&mut self, outcome: &str, attempt: u64, retryable: bool) -> PyResult<&'static str> {
        if self.running == 0 {
            return Err(pyo3::exceptions::PyRuntimeError::new_err("No running work"));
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
    fn settle(&self, fatal: bool, quality_ok: bool) -> &'static str {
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

#[pymodule]
fn _native(_module: &Bound<'_, PyModule>) -> PyResult<()> {
    _module.add_class::<network::Transport>()?;
    _module.add_class::<store::Store>()?;
    _module.add_class::<Controller>()?;
    Ok(())
}
