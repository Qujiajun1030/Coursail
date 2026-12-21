//! Coursail's runtime primitives. No Python interpreter or binding generator required.
//!
//! ```no_run
//! use coursail_core::network::{Request, Transport};
//! let http = Transport::new(3.0, 5.0, false, None)?;
//! let page = http.request(Request::get("https://example.org/"))?;
//! println!("{} {}", page.status, page.size);
//! # Ok::<(), coursail_core::network::NetworkError>(())
//! ```
pub mod controller;
pub mod network;
pub mod store;
