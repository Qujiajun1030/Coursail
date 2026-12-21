use coursail_core::controller::Controller as CoreController;
use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;
mod network;
mod store;

#[pyclass]
struct Controller(CoreController);

macro_rules! bind_controller {
    ($($name:ident),*) => {
        #[pymethods]
        impl Controller {
            #[new]
            fn new(limit: u64, retries: u64) -> Self {
                Self(CoreController::new(limit, retries))
            }

            $(#[getter]
            fn $name(&self) -> u64 {
                self.0.$name()
            })*

            fn capacity(&self) -> u64 {
                self.0.capacity()
            }

            fn dispatch(&mut self, count: u64) -> PyResult<()> {
                self.0.dispatch(count).map_err(PyRuntimeError::new_err)
            }

            fn committed(&mut self, counts: (u64, u64, u64), invalid: u64) {
                self.0.committed(counts, invalid);
            }

            fn finish(&mut self, outcome: &str, attempt: u64, retryable: bool) -> PyResult<&'static str> {
                self.0.finish(outcome, attempt, retryable).map_err(PyRuntimeError::new_err)
            }

            fn settle(&self, fatal: bool, quality_ok: bool) -> &'static str {
                self.0.settle(fatal, quality_ok)
            }
        }
    };
}

bind_controller!(
    limit, retries, running, succeeded, skipped, failed, retried, peak, inserted, updated,
    unchanged, invalid
);

#[pymodule]
fn _native(_module: &Bound<'_, PyModule>) -> PyResult<()> {
    _module.add_class::<network::Transport>()?;
    _module.add_class::<store::Store>()?;
    _module.add_class::<Controller>()?;
    Ok(())
}
