use proofline_sdk::*;
use serde_json::{json, Value};

#[test]
fn outcomes() {
    let fixture: Value = serde_json::from_str(include_str!(
        "../../../conformance/fixtures/review-outcomes.json"
    ))
    .unwrap();
    for x in fixture["cases"].as_array().unwrap() {
        let v: CustomerReviewDetail = serde_json::from_value(x["review"].clone()).unwrap();
        let gaps = summarize_review(&v).map(|(_, g)| g).unwrap_or_default();
        assert_eq!(json!(gaps), x["gaps"], "{}", x["name"]);
        assert_eq!(review_status(&v), x["outcome"].as_str(), "{}", x["name"]);
    }
}

#[test]
fn mock() -> Result<(), Error> {
    if std::env::var("FIXTURES").is_err() {
        return Ok(());
    }
    assert!(std::env::var("PROOFLINE_BASE_URL")
        .unwrap()
        .starts_with("http://127.0.0.1:"));
    let c = Client::from_env()?;
    let org = "00000000-0000-4000-8000-000000000001";
    let repo = "00000000-0000-4000-8000-000000000002";
    let rev = "00000000-0000-4000-8000-000000000003";
    let pages = c
        .review_pages(ListReviewsParams {
            org_id: org.into(),
            search: Some("a+b & c".into()),
            ..Default::default()
        })
        .collect::<Result<Vec<_>, _>>()?;
    assert_eq!(pages.len(), 2);
    let v = c.wait_for_review(
        GetReviewParams {
            org_id: org.into(),
            review_id: rev.into(),
        },
        None,
    )?;
    assert_eq!(v.status, "COMPLETED");
    assert_eq!(
        v.review_url,
        format!(
            "{}/orgs/by-id/{org}/reviews/{rev}",
            std::env::var("PROOFLINE_BASE_URL").unwrap()
        )
    );
    let missing = c.wait_for_review(
        GetReviewParams {
            org_id: org.into(),
            review_id: rev.into(),
        },
        None,
    )?;
    assert_eq!(missing.status, "INCOMPLETE");
    assert_eq!(missing.gaps[0].reason_codes, ["CHECK_RECEIPT_ABSENT"]);
    c.list_pull_request_reviews(ListPullRequestReviewsParams {
        org_id: org.into(),
        repository: "acme/app".into(),
        pull_request_number: 7,
        query_repository: Some("other".into()),
        ..Default::default()
    })?;
    for format in ["csv", "ndjson"] {
        let p = c.export_reviews(ExportReviewsParams {
            org_id: org.into(),
            dataset: "reviews".into(),
            from: "2026-01-01T00:00:00Z".into(),
            to: "2026-01-02T00:00:00Z".into(),
            format: Some(format.into()),
            ..Default::default()
        })?;
        assert_eq!(p.data.rows[0]["value"], "a,b");
    }
    assert_eq!(c.list_organizations(json!({}))?.content[0]["text"], "ok");
    assert!(
        matches!(c.request_review(RequestReviewParams{org_id:org.into(),repo_id:repo.into(),number:7,body:None}),Err(Error::Api{status:503,detail,..}) if detail=="no [redacted]")
    );
    assert!(matches!(
        c.list_reviews(ListReviewsParams {
            org_id: org.into(),
            ..Default::default()
        }),
        Err(Error::Api { status: 302, .. })
    ));
    let mut pages = c.export_pages(ExportReviewsParams {
        org_id: org.into(),
        dataset: "reviews".into(),
        from: "2026-01-01T00:00:00Z".into(),
        to: "2026-01-02T00:00:00Z".into(),
        ..Default::default()
    });
    assert!(pages.next().unwrap()?.rows.is_empty());
    assert!(matches!(pages.next(), Some(Err(Error::Invalid))));
    let p = c.patch_config(PatchConfigParams {
        org_id: org.into(),
        idempotency_key: "test-key".into(),
        if_match: "\"r1\"".into(),
        body: ConfigurationPatch {
            unset: Some(vec!["test".into()]),
            ..Default::default()
        },
    })?;
    assert_eq!(p.headers["etag"], "\"r2\"");
    Ok(())
}
