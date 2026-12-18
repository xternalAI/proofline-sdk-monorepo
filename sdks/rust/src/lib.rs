//! Blocking Proofline client. All API calls use the configured origin.
use reqwest::{blocking, header::HeaderMap, Url};
use serde::{de::DeserializeOwned, Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    collections::{HashMap, HashSet},
    io::Read,
    thread::sleep,
    time::{Duration, Instant, SystemTime},
};

#[macro_use]
mod wire;
pub use wire::Nullable;
include!("enums.rs");
include!("unions.rs");
include!("models.rs");

impl Default for Dataset {
    fn default() -> Self {
        Self::Reviews
    }
}
include!("parameters.rs");
include!("api.rs");
include!("policy.rs");
include!("tools.rs");
mod outcomes;
pub use outcomes::*;

#[derive(Debug)]
pub enum Error {
    Invalid,
    Transport,
    Timeout,
    Api {
        status: u16,
        kind: String,
        code: String,
        detail: String,
    },
}
impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Error::Api { status, .. } => write!(f, "Proofline HTTP {status}"),
            other => write!(f, "Proofline {other:?}"),
        }
    }
}
impl std::error::Error for Error {}
impl From<serde_json::Error> for Error {
    fn from(_: serde_json::Error) -> Self {
        Self::Invalid
    }
}
#[derive(Debug)]
pub struct Response<T> {
    pub data: T,
    pub headers: HeaderMap,
    pub status: u16,
}
#[derive(Debug, Deserialize)]
pub struct ExportPage {
    pub text: String,
    pub rows: Vec<Value>,
    csv: bool,
    pub version: String,
    pub settled_until: String,
    pub next_cursor: Option<String>,
}
impl ExportPage {
    /// Decode typed rows while retaining the original cells.
    pub fn typed_rows(&self) -> serde_json::Result<Vec<ExportRow>> {
        self.rows
            .iter()
            .cloned()
            .map(|mut row| {
                if self.csv {
                    if let Some(fields) = row.as_object_mut() {
                        for (key, value) in fields {
                            if let Some(cell) = value.as_str() {
                                if cell.is_empty() && EXPORT_NULLABLE.contains(&key.as_str()) {
                                    *value = Value::Null;
                                } else if EXPORT_JSON.contains(&key.as_str()) {
                                    *value = serde_json::from_str(cell)?;
                                }
                            }
                        }
                    }
                }
                serde_json::from_value(row)
            })
            .collect()
    }
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ToolResult {
    pub content: Vec<Value>,
    pub structured_content: Option<Value>,
    #[serde(default)]
    pub is_error: bool,
}
pub struct Client {
    base: Url,
    token: String,
    http: blocking::Client,
    deadline: Option<Instant>,
}
struct Request {
    method: &'static str,
    path: &'static str,
    params: HashMap<String, String>,
    query: Vec<(String, String)>,
    headers: HashMap<String, String>,
    body: Option<Value>,
}
impl Request {
    fn new(method: &'static str, path: &'static str) -> Self {
        Self {
            method,
            path,
            params: HashMap::new(),
            query: vec![],
            headers: HashMap::new(),
            body: None,
        }
    }
    fn add(&mut self, loc: &str, name: &str, v: &str) -> Result<(), Error> {
        match loc {
            "path" => {
                if matches!(v, "" | "." | "..") {
                    return Err(Error::Invalid);
                }
                self.params.insert(name.into(), v.into());
            }
            "header" => {
                self.headers.insert(name.into(), v.into());
            }
            _ => self.query.push((name.into(), v.into())),
        };
        Ok(())
    }
}
fn header<'a>(h: &'a HeaderMap, name: &str) -> Option<&'a str> {
    h.get(name)?.to_str().ok()
}
fn export(bytes: Vec<u8>, h: &HeaderMap, dataset: &str, accept: &str) -> Result<Value, Error> {
    let text = String::from_utf8(bytes).map_err(|_| Error::Invalid)?;
    let version = header(h, "x-proofline-export-version").ok_or(Error::Invalid)?;
    let settled = header(h, "x-proofline-export-settled-until").ok_or(Error::Invalid)?;
    if settled.is_empty()
        || !(version == "1"
            || version == "2" && matches!(dataset, "finding_validations" | "findings"))
        || header(h, "content-type").and_then(|v| v.split(';').next()) != Some(accept)
    {
        return Err(Error::Invalid);
    }
    let rows: Vec<Value> = if accept == "text/csv" {
        csv::Reader::from_reader(text.as_bytes())
            .deserialize::<HashMap<String, String>>()
            .map(|r| r.map(|row| json!(row)).map_err(|_| Error::Invalid))
            .collect::<Result<_, _>>()?
    } else {
        text.lines()
            .filter(|s| !s.trim().is_empty())
            .map(serde_json::from_str)
            .collect::<Result<_, _>>()?
    };
    if rows
        .iter()
        .any(|v| v["dataset_version"] != version && v["dataset_version"].to_string() != version)
    {
        return Err(Error::Invalid);
    }
    Ok(
        json!({"csv":accept=="text/csv","text":text,"rows":rows,"version":version,"settled_until":settled,"next_cursor":header(h,"x-proofline-export-next-cursor")}),
    )
}

impl Client {
    pub fn new(token: impl Into<String>, base: &str) -> Result<Self, Error> {
        let token = token.into();
        let base = Url::parse(base).map_err(|_| Error::Invalid)?;
        let host = base.host_str().ok_or(Error::Invalid)?;
        let local = host == "localhost"
            || host
                .trim_matches(['[', ']'])
                .parse::<std::net::IpAddr>()
                .is_ok_and(|v| v.is_loopback());
        if token.trim().is_empty()
            || token.chars().any(char::is_control)
            || !(base.scheme() == "https" || base.scheme() == "http" && local)
            || base.username() != ""
            || base.password().is_some()
            || base.query().is_some()
            || base.fragment().is_some()
            || base.path() != "/"
        {
            return Err(Error::Invalid);
        }
        let http = blocking::Client::builder()
            .user_agent("proofline-rust/0.1.0")
            .redirect(reqwest::redirect::Policy::none())
            .build()
            .map_err(|_| Error::Transport)?;
        Ok(Self {
            http,
            token,
            base,
            deadline: None,
        })
    }
    pub fn from_env() -> Result<Self, Error> {
        Self::new(
            std::env::var("PROOFLINE_TOKEN").map_err(|_| Error::Invalid)?,
            &std::env::var("PROOFLINE_BASE_URL").unwrap_or_else(|_| "https://proofline.sh".into()),
        )
    }
    fn send<T: DeserializeOwned>(&self, r: Request) -> Result<Response<T>, Error> {
        let mut url = self.base.clone();
        {
            let mut path = url.path_segments_mut().map_err(|_| Error::Invalid)?;
            path.clear();
            for part in r.path.split('/').skip(1) {
                path.push(if part.starts_with('{') {
                    r.params
                        .get(&part[1..part.len() - 1])
                        .ok_or(Error::Invalid)?
                } else {
                    part
                });
            }
        }
        if !r.query.is_empty() {
            url.query_pairs_mut().extend_pairs(&r.query);
        }
        let mcp = r.path == "/mcp";
        let dataset = r.params.get("dataset");
        if dataset.is_some()
            && r.query
                .iter()
                .any(|(k, v)| k == "format" && v != "csv" && v != "ndjson")
        {
            return Err(Error::Invalid);
        }
        let accept = if mcp {
            "application/json, text/event-stream"
        } else if dataset.is_some() {
            if r.query.iter().any(|(k, v)| k == "format" && v == "csv") {
                "text/csv"
            } else {
                "application/x-ndjson"
            }
        } else {
            "application/json"
        };
        let mut attempt = 0;
        loop {
            let mut timeout = Duration::from_secs(30);
            if let Some(end) = self.deadline {
                timeout = timeout.min(
                    end.checked_duration_since(Instant::now())
                        .ok_or(Error::Timeout)?,
                );
            }
            let mut req = self
                .http
                .request(r.method.parse().map_err(|_| Error::Invalid)?, url.clone())
                .bearer_auth(&self.token)
                .header("Accept", accept)
                .timeout(timeout);
            for (k, v) in &r.headers {
                req = req.header(k, v)
            }
            if let Some(b) = r.body.as_ref().filter(|v| !v.is_null()) {
                if mcp && serde_json::to_vec(b)?.len() > 8192 {
                    return Err(Error::Invalid);
                }
                req = req.json(b)
            }
            let response = req.send().map_err(|e| {
                if e.is_timeout() {
                    Error::Timeout
                } else {
                    Error::Transport
                }
            })?;
            let status = response.status().as_u16();
            let headers = response.headers().clone();
            let mut bytes = Vec::new();
            response
                .take(MAX_RESPONSE_BYTES as u64 + 1)
                .read_to_end(&mut bytes)
                .map_err(|_| Error::Transport)?;
            if bytes.len() > MAX_RESPONSE_BYTES {
                return Err(Error::Invalid);
            }
            if !(200..300).contains(&status) {
                if r.method == "GET" && RETRY_STATUSES.contains(&status) && attempt < MAX_RETRIES {
                    let delay = match header(&headers, "retry-after") {
                        None => Some(Duration::from_secs(1 << attempt)),
                        Some(v) => v.parse().ok().map(Duration::from_secs).or_else(|| {
                            httpdate::parse_http_date(v)
                                .ok()
                                .map(|d| d.duration_since(SystemTime::now()).unwrap_or_default())
                        }),
                    };
                    if let Some(d) =
                        delay.filter(|d| *d <= Duration::from_secs(MAX_RETRY_SECONDS as u64))
                    {
                        if self.deadline.is_some_and(|end| Instant::now() + d >= end) {
                            return Err(Error::Timeout);
                        }
                        sleep(d);
                        attempt += 1;
                        continue;
                    }
                }
                let v: Value = serde_json::from_slice(&bytes).unwrap_or_default();
                let field = |k: &str| {
                    v[k].as_str()
                        .unwrap_or("")
                        .replace(&self.token, "[redacted]")
                };
                return Err(Error::Api {
                    status,
                    kind: field("type"),
                    code: field("code"),
                    detail: field("detail"),
                });
            }
            let data = if let Some(ds) = dataset {
                serde_json::from_value(export(bytes, &headers, ds, accept)?)?
            } else if mcp && status == 202 && bytes.is_empty() {
                serde_json::from_value(Value::Null)?
            } else {
                serde_json::from_slice(&bytes)?
            };
            return Ok(Response {
                data,
                headers,
                status,
            });
        }
    }

    pub fn call_tool(&self, name: &str, args: Value) -> Result<ToolResult, Error> {
        let mut result = Value::Null;
        let messages = [
            json!({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":PROTOCOL,"capabilities":{},"clientInfo":{"name":"proofline-rust","version":"1"}}}),
            json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
            json!({"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":name,"arguments":args}}),
        ];
        for (i, b) in messages.into_iter().enumerate() {
            let mut r = Request::new("POST", "/mcp");
            r.body = Some(b);
            r.add(
                "header",
                "Origin",
                &self.base.origin().ascii_serialization(),
            )?;
            if i > 0 {
                r.add("header", "MCP-Protocol-Version", PROTOCOL)?
            }
            let res = self.send::<Value>(r)?;
            if res.headers.contains_key("mcp-session-id") {
                return Err(Error::Invalid);
            }
            if i == 1 {
                if res.status != 202 || !res.data.is_null() {
                    return Err(Error::Invalid);
                }
                continue;
            }
            if res.status != 200
                || header(&res.headers, "content-type").and_then(|v| v.split(';').next())
                    != Some("application/json")
                || res.data["jsonrpc"] != "2.0"
                || res.data["id"] != 1 + i / 2
            {
                return Err(Error::Invalid);
            }
            result = res.data["result"].clone();
            if i == 0 && result["protocolVersion"] != PROTOCOL {
                return Err(Error::Invalid);
            }
        }
        let tool: ToolResult = serde_json::from_value(result)?;
        if tool
            .content
            .iter()
            .any(|v| v["type"] != "text" || !v["text"].is_string())
        {
            return Err(Error::Invalid);
        }
        Ok(tool)
    }

    pub fn review_pages(
        &self,
        mut p: ListReviewsParams,
    ) -> impl Iterator<Item = Result<ReviewPage, Error>> + '_ {
        let mut seen = HashSet::new();
        if let Some(s) = &p.cursor {
            seen.insert(s.clone());
        }
        let mut left = MAX_PAGES;
        let mut done = false;
        std::iter::from_fn(move || {
            if done {
                return None;
            }
            done = true;
            if left == 0 {
                return Some(Err(Error::Invalid));
            }
            left -= 1;
            Some(self.list_reviews(p.clone()).and_then(|res| {
                let v = res.data;
                let next = v.next_cursor.as_ref().cloned().filter(|s| !s.is_empty());
                if v.truncated != next.is_some()
                    || next.as_ref().is_some_and(|s| !seen.insert(s.clone()))
                {
                    return Err(Error::Invalid);
                }
                done = next.is_none();
                p.cursor = next;
                Ok(v)
            }))
        })
    }
    pub fn wait_for_review(
        &self,
        p: GetReviewParams,
        timeout: Option<Duration>,
    ) -> Result<ReviewOutcome, Error> {
        let end = Instant::now()
            .checked_add(timeout.unwrap_or(Duration::from_secs(WAIT_SECONDS as u64)))
            .ok_or(Error::Invalid)?;
        let client = Self {
            http: self.http.clone(),
            base: self.base.clone(),
            token: self.token.clone(),
            deadline: Some(end),
        };
        let mut url = self.base.clone();
        url.path_segments_mut()
            .map_err(|_| Error::Invalid)?
            .clear()
            .extend(["orgs", "by-id", &p.org_id, "reviews", &p.review_id]);
        let mut review = None;
        let mut delay = Duration::from_secs(POLL_SECONDS as u64);
        while Instant::now() < end {
            let v = match client.get_review(p.clone()) {
                Ok(res) => res.data,
                Err(Error::Timeout) => break,
                Err(e) => return Err(e),
            };
            if v.id != p.review_id {
                return Err(Error::Invalid);
            }
            if let Some((status, gaps)) = summarize_review(&v) {
                return Ok(ReviewOutcome {
                    status,
                    review: Some(v),
                    review_url: url.into(),
                    gaps,
                    reason: None,
                });
            }
            review = Some(v);
            sleep(delay.min(end.saturating_duration_since(Instant::now())));
            delay = (delay * 2).min(Duration::from_secs(60));
        }
        Ok(ReviewOutcome {
            status: "TIMED_OUT",
            review_url: url.into(),
            gaps: review
                .as_ref()
                .map(outcomes::assessment_gaps)
                .unwrap_or_default(),
            reason: Some("The review did not finish before the deadline.".into()),
            review,
        })
    }
}

impl Client {
    pub fn export_pages(
        &self,
        mut p: ExportReviewsParams,
    ) -> impl Iterator<Item = Result<ExportPage, Error>> + '_ {
        let mut seen: HashSet<_> = p.cursor.clone().into_iter().collect();
        let mut left = MAX_PAGES;
        let mut done = false;
        std::iter::from_fn(move || {
            if done {
                return None;
            }
            done = true;
            if left == 0 {
                return Some(Err(Error::Invalid));
            }
            left -= 1;
            Some(self.export_reviews(p.clone()).and_then(|res| {
                if let Some(next) = &res.data.next_cursor {
                    if next.is_empty() || !seen.insert(next.clone()) {
                        return Err(Error::Invalid);
                    }
                    done = false;
                    p.cursor = Some(next.clone());
                }
                Ok(res.data)
            }))
        })
    }
}
