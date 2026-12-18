import os
from pathlib import Path
import sys
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sdks/python"))
from proofline import ProoflineClient, ProoflineError

org, repo, rev = [UUID(f"00000000-0000-4000-8000-00000000000{i}") for i in range(1, 4)]
assert os.environ["PROOFLINE_BASE_URL"].startswith("http://127.0.0.1:")
with ProoflineClient(base_url=os.environ["PROOFLINE_BASE_URL"]) as c:
    assert len(list(c.iter_reviews(org, filters={"search": "a+b & c"}))) == 2
    assert c.wait_for_review(org, rev, timeout=2).status == "COMPLETED"
    missing = c.wait_for_review(org, rev, timeout=2)
    assert missing.status == "INCOMPLETE"
    assert missing.gaps[0].reason_codes == ("CHECK_RECEIPT_ABSENT",)
    c.list_pull_request_reviews(org, "acme/app", 7, filters={"repository": "other"})
    for fmt in ("csv", "ndjson"):
        result = c.export_reviews(
            org,
            "reviews",
            format=fmt,
            from_time="2026-01-01T00:00:00Z",
            to_time="2026-01-02T00:00:00Z",
        )
        assert result.rows[0]["value"] == "a,b"
        assert result.typed_rows()[0].pull_request_number == 7
    assert c.mcp.list_organizations()["content"][0]["text"] == "ok"
    for status, call in [
        (503, lambda: c.request_review(org, repo, 7)),
        (302, lambda: c.list_reviews(org)),
    ]:
        try:
            call()
            raise AssertionError("Expected HTTP error")
        except ProoflineError as e:
            assert e.status == status and os.environ["PROOFLINE_TOKEN"] not in (
                e.detail or ""
            )

    pages = c.iter_export_pages(
        org, "reviews", from_time="2026-01-01T00:00:00Z", to_time="2026-01-02T00:00:00Z"
    )
    assert not next(pages).rows
    try:
        next(pages)
        raise AssertionError("cursor cycle")
    except ProoflineError as e:
        assert e.type.endswith("invalid-pagination")
