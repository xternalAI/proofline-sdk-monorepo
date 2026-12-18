package proofline

import (
	"context"
	"errors"
	"net/url"
	"time"
)

func val[T any](p *T) (v T) {
	if p != nil {
		return *p
	}
	return
}

func (c *Client) WaitForReview(ctx context.Context, p GetReviewParams) (ReviewOutcome, error) {
	ctx, cancel := context.WithTimeout(ctx, wait_seconds*time.Second)
	defer cancel()
	reviewURL := c.base + "/orgs/by-id/" + url.PathEscape(p.OrgId) + "/reviews/" + url.PathEscape(p.ReviewId)
	out := ReviewOutcome{ReviewURL: reviewURL}
	timedOut := func() ReviewOutcome {
		out.Status = "TIMED_OUT"
		out.Reason = "The review did not finish before the deadline."
		return out
	}
	for d := poll_seconds * time.Second; ; d = min(time.Minute, d*2) {
		res, e := c.GetReview(ctx, p)
		if errors.Is(e, context.DeadlineExceeded) && ctx.Err() != nil {
			return timedOut(), nil
		}
		if e != nil {
			return out, e
		}
		if val(res.Data.Id) != p.ReviewId {
			return out, invalid
		}
		out = SummarizeReview(&res.Data, reviewURL)
		if out.Status != "" {
			return out, nil
		}
		select {
		case <-ctx.Done():
			if ctx.Err() == context.Canceled {
				return out, ctx.Err()
			}
			return timedOut(), nil
		case <-time.After(d):
		}
	}
}

// EachReviewPage stops immediately when visit returns an error.
func (c *Client) EachReviewPage(ctx context.Context, p ListReviewsParams, visit func(ReviewPage) error) error {
	seen := map[string]bool{val(p.Cursor): true}
	for i := 0; i < max_pages; i++ {
		res, e := c.ListReviews(ctx, p)
		if e != nil {
			return e
		}
		v := res.Data
		next := val(v.NextCursor)
		if v.Items == nil || v.Truncated == nil || *v.Truncated != (next != "") || *v.Truncated && seen[next] {
			return invalid
		}
		if e = visit(v); e != nil {
			return e
		}
		if !*v.Truncated {
			return nil
		}
		seen[next] = true
		p.Cursor = &next
	}
	return errors.New("review page limit exceeded")
}

// EachExportPage validates the continuation before handing a page to visit.
func (c *Client) EachExportPage(ctx context.Context, p ExportReviewsParams, visit func(ExportPage) error) error {
	seen := map[string]bool{val(p.Cursor): true}
	for i := 0; i < max_pages; i++ {
		res, e := c.ExportReviews(ctx, p)
		if e != nil {
			return e
		}
		next := res.Data.NextCursor
		if res.Headers.Values("X-Proofline-Export-Next-Cursor") != nil && (next == "" || seen[next]) {
			return invalid
		}
		if e = visit(res.Data); e != nil {
			return e
		}
		if next == "" {
			return nil
		}
		seen[next] = true
		p.Cursor = &next
	}
	return errors.New("export page limit exceeded")
}
