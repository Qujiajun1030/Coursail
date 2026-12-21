use coursail_core::network::{NetworkError, Request, Transport as CoreTransport};
use pyo3::{
    exceptions::{PyConnectionError, PyTimeoutError, PyValueError},
    prelude::*,
};
use std::{collections::HashMap, path::PathBuf};

#[pyclass(frozen)]
pub struct Transport {
    inner: CoreTransport,
}

fn network_error(error: NetworkError) -> PyErr {
    match error {
        NetworkError::Timeout(message) => PyTimeoutError::new_err(message),
        NetworkError::Connection(message) => PyConnectionError::new_err(message),
        NetworkError::Io(error) => error.into(),
        NetworkError::Invalid(_) | NetworkError::TooLarge => {
            PyValueError::new_err(error.to_string())
        }
    }
}

type Reply = (u16, Vec<(String, String)>, Vec<u8>, usize);

#[pymethods]
impl Transport {
    #[new]
    #[pyo3(signature = (rate_limit, connect_timeout, cookies, parent=None))]
    fn new(
        rate_limit: f64,
        connect_timeout: f64,
        cookies: bool,
        parent: Option<&Transport>,
    ) -> PyResult<Self> {
        let inner = CoreTransport::new(
            rate_limit,
            connect_timeout,
            cookies,
            parent.map(|p| &p.inner),
        )
        .map_err(network_error)?;
        Ok(Self { inner })
    }

    #[allow(clippy::too_many_arguments)]
    fn request(
        &self,
        py: Python<'_>,
        method: &str,
        url: &str,
        headers: HashMap<String, String>,
        body: Vec<u8>,
        timeout: f64,
        limit: usize,
        destination: Option<PathBuf>,
    ) -> PyResult<Reply> {
        let request = Request {
            method,
            url,
            headers,
            body,
            timeout,
            limit,
            destination,
        };
        let response = py
            .detach(move || self.inner.request(request))
            .map_err(network_error)?;
        Ok((
            response.status,
            response.headers,
            response.body,
            response.size,
        ))
    }
}
