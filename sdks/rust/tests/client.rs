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
            dataset: Dataset::Reviews,
            from: "2026-01-01T00:00:00Z".into(),
            to: "2026-01-02T00:00:00Z".into(),
            format: Some(format.into()),
            ..Default::default()
        })?;
        assert_eq!(p.data.rows[0]["value"], "a,b");
        let typed = p.data.typed_rows().unwrap();
        assert!(
            matches!(&typed[0], ExportRow::ReviewsExportRow(row) if row.pull_request_number.as_ref() == Some(&7))
        );
    }
    assert_eq!(
        c.list_organizations(ListOrganizationsArgs {})?.content[0]["text"],
        "ok"
    );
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
        dataset: Dataset::Reviews,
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
            unset: Nullable::Value(vec!["test".into()]),
            ..Default::default()
        },
    })?;
    assert_eq!(p.headers["etag"], "\"r2\"");
    Ok(())
}

#[test]
fn wire_presence_and_variants() {
    let mut choice = json!({"channel":"EMAIL","kind":"ANSWER_READY"});
    assert!(serde_json::from_value::<NotificationChoiceChange>(choice.clone()).is_err());
    for enabled in [Value::Null, json!(false)] {
        choice["enabled"] = enabled;
        let decoded: NotificationChoiceChange = serde_json::from_value(choice.clone()).unwrap();
        assert_eq!(serde_json::to_value(decoded).unwrap(), choice);
    }
    for patch in [json!({}), json!({"unset":null}), json!({"unset":[]})] {
        let decoded: ConfigurationPatch = serde_json::from_value(patch.clone()).unwrap();
        assert_eq!(serde_json::to_value(decoded).unwrap(), patch);
    }
    let unknown: RunNowMode = serde_json::from_value(json!("FUTURE")).unwrap();
    assert!(matches!(unknown, RunNowMode::Other(_)));
    assert_eq!(serde_json::to_value(unknown).unwrap(), json!("FUTURE"));
    let routing = json!({"status":"NOT_RECORDED"});
    let decoded: ReviewRoutingView = serde_json::from_value(routing.clone()).unwrap();
    assert_eq!(serde_json::to_value(decoded).unwrap(), routing);
}
