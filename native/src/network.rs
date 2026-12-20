use pyo3::{
    exceptions::{PyConnectionError, PyTimeoutError, PyValueError},
    prelude::*,
};
use reqwest::{header::HeaderMap, Client, Method, Url};
use std::{
    collections::HashMap,
    io::Write,
    path::PathBuf,
    sync::{Arc, OnceLock},
    time::Duration,
};
use tokio::{
    runtime::{Builder, Runtime},
    sync::Mutex,
    time::{sleep_until, Instant},
};

fn executor() -> &'static Runtime {
    static POOL: OnceLock<Runtime> = OnceLock::new();
    POOL.get_or_init(|| {
        Builder::new_multi_thread()
            .enable_all()
            .worker_threads(2)
            .build()
            .expect("tokio")
    })
}

#[pyclass(frozen)]
pub struct Transport {
    client: Client,
    hosts: Arc<Mutex<HashMap<String, Instant>>>,
    interval: Duration,
}

fn network_error(err: reqwest::Error) -> PyErr {
    let timeout = err.is_timeout();
    let message = err.without_url().to_string();
    if timeout {
        PyTimeoutError::new_err(message)
    } else {
        PyConnectionError::new_err(message)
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
        if !(0.001..=100000.0).contains(&rate_limit)
            || !(0.001..=86400.0).contains(&connect_timeout)
        {
            return Err(PyValueError::new_err(
                "Invalid rate_limit or connect_timeout",
            ));
        }
        let client = Client::builder()
            .cookie_store(cookies)
            .redirect(reqwest::redirect::Policy::none())
            .connect_timeout(Duration::from_secs_f64(connect_timeout))
            .pool_max_idle_per_host(16)
            .build()
            .map_err(network_error)?;
        Ok(Self {
            client,
            hosts: parent.map(|p| p.hosts.clone()).unwrap_or_default(),
            interval: Duration::from_secs_f64(1.0 / rate_limit),
        })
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
        let url = Url::parse(url).map_err(|_| PyValueError::new_err("Invalid URL"))?;
        if !matches!(url.scheme(), "http" | "https") || !(0.001..=86400.0).contains(&timeout) {
            return Err(PyValueError::new_err("Invalid protocol or timeout"));
        }
        let method = Method::from_bytes(method.as_bytes())
            .map_err(|_| PyValueError::new_err("Invalid method"))?;
        let headers =
            HeaderMap::try_from(&headers).map_err(|_| PyValueError::new_err("Invalid headers"))?;
        py.detach(move || {
            executor().block_on(async move {
                let slot = {
                    let mut hosts = self.hosts.lock().await;
                    let now = Instant::now();
                    let next = hosts
                        .entry(url.host_str().unwrap_or_default().to_string())
                        .or_insert(now);
                    let slot = now.max(*next);
                    *next = slot + self.interval;
                    slot
                };
                sleep_until(slot).await;
                let mut req = self
                    .client
                    .request(method, url)
                    .headers(headers)
                    .timeout(Duration::from_secs_f64(timeout));
                if !body.is_empty() {
                    req = req.body(body);
                }
                let mut response = req.send().await.map_err(network_error)?;
                let status = response.status().as_u16();
                let fields = response
                    .headers()
                    .iter()
                    .map(|(k, v)| {
                        (
                            k.to_string(),
                            String::from_utf8_lossy(v.as_bytes()).into_owned(),
                        )
                    })
                    .collect();
                let mut data = Vec::new();
                let mut size: usize = 0;
                let mut file = if response.status().is_success() {
                    destination.map(std::fs::File::create).transpose()?
                } else {
                    None
                };
                while let Some(chunk) = response.chunk().await.map_err(network_error)? {
                    size = size.saturating_add(chunk.len());
                    if size > limit {
                        return Err(PyValueError::new_err("Response exceeded max_bytes"));
                    }
                    if let Some(ref mut out) = file {
                        out.write_all(&chunk)?;
                    } else {
                        data.extend_from_slice(&chunk);
                    }
                }
                if let Some(out) = file {
                    out.sync_all()?;
                }
                Ok((status, fields, data, size))
            })
        })
    }
}
