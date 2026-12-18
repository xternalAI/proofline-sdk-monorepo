package proofline

import (
	"context"
	"encoding/json"
	"os"
	"reflect"
	"strings"
	"testing"
)

func TestOutcomes(t *testing.T) {
	b, e := os.ReadFile("../../conformance/fixtures/review-outcomes.json")
	if e != nil {
		t.Fatal(e)
	}
	var cases struct {
		Cases []struct {
			Name    string
			Review  CustomerReviewDetail
			Outcome string
			Gaps    []AssessmentGap
		}
	}
	if e = json.Unmarshal(b, &cases); e != nil {
		t.Fatal(e)
	}
	for _, x := range cases.Cases {
		result := SummarizeReview(&x.Review, "")
		if !reflect.DeepEqual(result.Gaps, x.Gaps) {
			t.Errorf("%s: unexpected gap details: %+v", x.Name, result.Gaps)
		}
		if got := ReviewStatus(x.Review); got != x.Outcome {
			t.Errorf("%s: got %s want %s", x.Name, got, x.Outcome)
		}
	}
}
func TestMock(t *testing.T) {
	if !strings.HasPrefix(os.Getenv("PROOFLINE_BASE_URL"), "http://127.0.0.1:") || os.Getenv("FIXTURES") == "" {
		t.Skip("run conformance/run.py")
	}
	check := func(e error) {
		t.Helper()
		if e != nil {
			t.Fatal(e)
		}
	}
	ctx := context.Background()
	c, e := NewClient("", "")
	check(e)
	org := "00000000-0000-4000-8000-000000000001"
	repo := "00000000-0000-4000-8000-000000000002"
	rev := "00000000-0000-4000-8000-000000000003"
	count := 0
	check(c.EachReviewPage(ctx, ListReviewsParams{OrgId: org, Search: Ptr("a+b & c")}, func(p ReviewPage) error { count += len(p.Items); return nil }))
	if count != 2 {
		t.Fatal(count)
	}
	v, e := c.WaitForReview(ctx, GetReviewParams{OrgId: org, ReviewId: rev})
	check(e)
	if v.ReviewURL != c.base+"/orgs/by-id/"+org+"/reviews/"+rev {
		t.Fatal(v.ReviewURL)
	}
	if v.Status != "COMPLETED" {
		t.Fatal(v.Status)
	}
	missing, e := c.WaitForReview(ctx, GetReviewParams{OrgId: org, ReviewId: rev})
	check(e)
	if missing.Status != "INCOMPLETE" || len(missing.Gaps) != 1 || !reflect.DeepEqual(missing.Gaps[0].ReasonCodes, []string{"CHECK_RECEIPT_ABSENT"}) {
		t.Fatal("missing check receipt")
	}
	_, e = c.ListPullRequestReviews(ctx, ListPullRequestReviewsParams{OrgId: org, Repository: "acme/app", PullRequestNumber: 7, QueryRepository: Ptr("other")})
	check(e)
	for _, format := range []string{"csv", "ndjson"} {
		p, e := c.ExportReviews(ctx, ExportReviewsParams{OrgId: org, Dataset: "reviews", From: "2026-01-01T00:00:00Z", To: "2026-01-02T00:00:00Z", Format: &format})
		check(e)
		typed, err := p.Data.TypedRows()
		if err != nil || typed[0].ReviewsExportRow == nil || *typed[0].ReviewsExportRow.PullRequestNumber.Get() != 7 {
			t.Fatalf("typed row: %v", err)
		}
		if p.Data.Rows[0]["value"] != "a,b" {
			t.Fatal("row")
		}
	}
	tool, e := c.ListOrganizations(ctx, ListOrganizationsArgs{})
	check(e)
	if tool.Content[0].Text != "ok" {
		t.Fatal("tool")
	}
	_, e = c.RequestReview(ctx, RequestReviewParams{OrgId: org, RepoId: repo, Number: 7})
	if api, ok := e.(*APIError); !ok || api.Status != 503 || api.Detail != "no [redacted]" {
		t.Fatal(e)
	}
	_, e = c.ListReviews(ctx, ListReviewsParams{OrgId: org})
	if e.(*APIError).Status != 302 {
		t.Fatal(e)
	}
	n := 0
	e = c.EachExportPage(ctx, ExportReviewsParams{OrgId: org, Dataset: "reviews", From: "2026-01-01T00:00:00Z", To: "2026-01-02T00:00:00Z"}, func(page ExportPage) error { n++; return nil })
	if e != invalid || n != 1 {
		t.Fatal("cursor cycle", e, n)
	}
	patch, e := c.PatchConfig(ctx, PatchConfigParams{OrgId: org, IfMatch: "\"r1\"", IdempotencyKey: "test-key", Body: ConfigurationPatch{Unset: Some([]string{"test"})}})
	check(e)
	if patch.Headers.Get("ETag") != "\"r2\"" {
		t.Fatal("etag")
	}
}
