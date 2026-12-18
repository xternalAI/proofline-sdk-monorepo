# Proofline for Rust

Use a local Cargo path dependency on proofline-sdk. This is a blocking reqwest client. Call it outside an async executor.

```rust,no_run
use proofline_sdk::{Client, Error, ListReviewsParams};

fn main() -> Result<(), Error> {
    let client = Client::from_env()?;
    for page in client.review_pages(ListReviewsParams {
        org_id: "organization-id".into(),
        limit: Some(20),
        ..Default::default()
    }) {
        println!("{:?}", page?.next_cursor);
    }
    Ok(())
}
```

Set PROOFLINE_TOKEN and optionally PROOFLINE_BASE_URL, which defaults to https://proofline.sh. Client::new accepts a token and origin explicitly. HTTP problems use Error::Api. Responses expose data, status and headers. Use export_pages for CSV or NDJSON exports.

wait_for_review returns a ReviewOutcome with status, review_url, review, gaps and reason. Each gap exposes reason_codes and unresolved checks. For an already fetched review, summarize_review returns the terminal status and gaps, or None while pending.

## Typed models

Use `RunNowRequest { mode: Some(RunNowMode::Full) }` to request a full review. Match `RunNowMode::Other(value)` to retain unfamiliar server values. Required nullable fields use `Option<T>`. Optional nullable fields use `Nullable::Missing`, `Nullable::Null` or `Nullable::Value(value)`.

Use `page.typed_rows()?` to decode exports and match variants such as `ExportRow::ReviewsExportRow(review)`. Named tools now accept argument structs, for example `client.list_organizations(ListOrganizationsArgs {})?`.
