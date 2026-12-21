//! Synchronous HTTP transport. Call from ordinary threads or `spawn_blocking`.
//! Returns all HTTP statuses without following redirects or retrying requests.

use reqwest::{header::HeaderMap, Client, Method, Url};
use std::{
    collections::HashMap,
    fmt,
    io::{self, Write},
    path::PathBuf,
    sync::{Arc, OnceLock},
    time::Duration,
};
use tokio::{
    runtime::{Builder, Runtime},
    sync::Mutex,
    time::{sleep_until, Instant},
};

#[derive(Debug)]
pub enum NetworkError {
    Invalid(&'static str),
    Timeout(String),
    Connection(String),
    TooLarge,
    Io(io::Error),
}

impl fmt::Display for NetworkError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Invalid(message) => f.write_str(message),
            Self::Timeout(message) | Self::Connection(message) => f.write_str(message),
            Self::TooLarge => f.write_str("Response exceeded max_bytes"),
            Self::Io(error) => fmt::Display::fmt(error, f),
        }
    }
}

impl std::error::Error for NetworkError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Io(error) => Some(error),
            _ => None,
        }
    }
}

impl From<io::Error> for NetworkError {
    fn from(error: io::Error) -> Self {
        Self::Io(error)
    }
}

impl From<reqwest::Error> for NetworkError {
    fn from(error: reqwest::Error) -> Self {
        let timeout = error.is_timeout();
        let message = error.without_url().to_string();
        if timeout {
            Self::Timeout(message)
        } else {
            Self::Connection(message)
        }
    }
}

fn executor() -> Result<&'static Runtime, NetworkError> {
    static POOL: OnceLock<io::Result<Runtime>> = OnceLock::new();
    POOL.get_or_init(|| {
        Builder::new_multi_thread()
            .enable_all()
            .worker_threads(2)
            .build()
    })
    .as_ref()
    .map_err(|e| NetworkError::Io(io::Error::new(e.kind(), e.to_string())))
}

pub struct Request<'a> {
    pub method: &'a str,
    pub url: &'a str,
    pub headers: HashMap<String, String>,
    pub body: Vec<u8>,
    /// Seconds per transfer, excluding any wait for a host slot.
    pub timeout: f64,
    /// Maximum decoded response bytes, including downloads.
    pub limit: usize,
    /// Stream successful responses directly to this path. Use a temporary path
    /// if a partial file must never replace an existing file on error.
    pub destination: Option<PathBuf>,
}

impl<'a> Request<'a> {
    pub fn new(method: &'a str, url: &'a str) -> Self {
        Self {
            method,
            url,
            headers: HashMap::new(),
            body: Vec::new(),
            timeout: 30.0,
            limit: 16 * 1024 * 1024,
            destination: None,
        }
    }

    pub fn get(url: &'a str) -> Self {
        Self::new("GET", url)
    }
}

#[derive(Debug)]
pub struct Response {
    pub status: u16,
    /// Duplicate fields are preserved, including multiple Set-Cookie headers.
    pub headers: Vec<(String, String)>,
    /// Empty for a successful file download.
    pub body: Vec<u8>,
    pub size: usize,
}

pub struct Transport {
    client: Client,
    hosts: Arc<Mutex<HashMap<String, Instant>>>,
    interval: Duration,
}

impl Transport {
    /// Limit starts per host per second. `connect_timeout` is in seconds.
    /// A parent shares host slots, but each client has a separate cookie jar.
    pub fn new(
        rate_limit: f64,
        connect_timeout: f64,
        cookies: bool,
        parent: Option<&Transport>,
    ) -> Result<Self, NetworkError> {
        if !(0.001..=100000.0).contains(&rate_limit)
            || !(0.001..=86400.0).contains(&connect_timeout)
        {
            return Err(NetworkError::Invalid(
                "Invalid rate_limit or connect_timeout",
            ));
        }
        let client = Client::builder()
            .cookie_store(cookies)
            .redirect(reqwest::redirect::Policy::none())
            .connect_timeout(Duration::from_secs_f64(connect_timeout))
            .pool_max_idle_per_host(16)
            .build()?;
        Ok(Self {
            client,
            hosts: parent.map(|p| p.hosts.clone()).unwrap_or_default(),
            interval: Duration::from_secs_f64(1.0 / rate_limit),
        })
    }

    pub fn request(&self, request: Request<'_>) -> Result<Response, NetworkError> {
        let url = Url::parse(request.url).map_err(|_| NetworkError::Invalid("Invalid URL"))?;
        if !matches!(url.scheme(), "http" | "https")
            || !(0.001..=86400.0).contains(&request.timeout)
        {
            return Err(NetworkError::Invalid("Invalid protocol or timeout"));
        }
        let method = Method::from_bytes(request.method.as_bytes())
            .map_err(|_| NetworkError::Invalid("Invalid method"))?;
        let headers = HeaderMap::try_from(&request.headers)
            .map_err(|_| NetworkError::Invalid("Invalid headers"))?;
        executor()?.block_on(async move {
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
                .timeout(Duration::from_secs_f64(request.timeout));
            if !request.body.is_empty() {
                req = req.body(request.body);
            }
            let mut response = req.send().await?;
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
                request.destination.map(std::fs::File::create).transpose()?
            } else {
                None
            };
            while let Some(chunk) = response.chunk().await? {
                size = size.saturating_add(chunk.len());
                if size > request.limit {
                    return Err(NetworkError::TooLarge);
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
            Ok(Response {
                status,
                headers: fields,
                body: data,
                size,
            })
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{io::BufRead, net::TcpListener, thread};

    #[test]
    fn standalone_http_round_trip() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}/catalog", listener.local_addr().unwrap());
        let server = thread::spawn(move || {
            for _ in 0..2 {
                let (mut stream, _) = listener.accept().unwrap();
                let mut lines = io::BufReader::new(&stream).lines().map(Result::unwrap);
                assert_eq!(lines.next().unwrap(), "GET /catalog HTTP/1.1");
                assert!(lines.any(|line| line.is_empty()));
                stream.write_all(b"HTTP/1.1 200 OK\r\nConnection: close\r\nX-Item: a\r\nX-Item: b\r\nContent-Length: 4\r\n\r\nbook").unwrap();
            }
        });
        let http = Transport::new(100.0, 5.0, false, None).unwrap();
        let response = http.request(Request::get(&url)).unwrap();
        assert_eq!(response.status, 200);
        assert_eq!(response.body, b"book");
        assert_eq!(response.size, 4);
        let items: Vec<_> = response
            .headers
            .iter()
            .filter(|(name, _)| name == "x-item")
            .map(|(_, value)| value.as_str())
            .collect();
        assert_eq!(items, ["a", "b"]);
        let mut small = Request::get(&url);
        small.limit = 3;
        assert!(matches!(http.request(small), Err(NetworkError::TooLarge)));
        server.join().unwrap();
    }

    #[test]
    fn rejects_invalid_input_without_connecting() {
        assert!(matches!(
            Transport::new(f64::NAN, 5.0, false, None),
            Err(NetworkError::Invalid(_))
        ));
        let http = Transport::new(3.0, 5.0, false, None).unwrap();
        assert!(matches!(
            http.request(Request::get("file:///invalid")),
            Err(NetworkError::Invalid("Invalid protocol or timeout"))
        ));
    }
}
