use coursail_core::store::{Claim, Counts, Error, Store as CoreStore};
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;

fn py_error(err: Error) -> PyErr {
    match err {
        Error::Invalid(message) => PyValueError::new_err(message),
        other => PyRuntimeError::new_err(other.to_string()),
    }
}

#[pyclass(frozen, module = "coursail._native")]
pub struct Store(CoreStore);

#[pymethods]
impl Store {
    #[new]
    fn new(py: Python<'_>, path: &str) -> PyResult<Self> {
        py.detach(|| CoreStore::open(path))
            .map(Self)
            .map_err(py_error)
    }

    fn claim(&self, py: Python<'_>, batch: &str, limit: usize) -> PyResult<Vec<Claim>> {
        py.detach(|| self.0.claim(batch, limit)).map_err(py_error)
    }

    #[pyo3(signature = (work_id, batch, buffer_json))]
    fn commit(
        &self,
        py: Python<'_>,
        work_id: Option<i64>,
        batch: &str,
        buffer_json: &str,
    ) -> PyResult<Counts> {
        py.detach(|| self.0.commit(work_id, batch, buffer_json))
            .map_err(py_error)
    }

    fn finish(&self, py: Python<'_>, id: i64, status: &str, diagnostic_json: &str) -> PyResult<()> {
        py.detach(|| self.0.finish(id, status, diagnostic_json))
            .map_err(py_error)
    }

    fn commit_group(
        &self,
        py: Python<'_>,
        ids: Vec<i64>,
        batch: &str,
        actions: &str,
    ) -> PyResult<Counts> {
        py.detach(|| self.0.commit_group(&ids, batch, actions))
            .map_err(py_error)
    }

    fn close(&self, py: Python<'_>) -> PyResult<()> {
        py.detach(|| self.0.close()).map_err(py_error)
    }
}
