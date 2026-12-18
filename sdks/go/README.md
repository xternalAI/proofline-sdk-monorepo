# Proofline for Go

Go 1.24 or later. For a local checkout, use a go.mod replace directive pointing github.com/prooflinedev/sdk-go at this directory.

```go
import "github.com/prooflinedev/sdk-go"

client, err := proofline.NewClient(token, baseURL)
if err != nil { return err }
page, err := client.ListReviews(ctx, proofline.ListReviewsParams{
    OrgId: organizationID, Limit: proofline.Ptr(int64(20)),
})
if err != nil { return err }
fmt.Println(len(page.Data.Items))
```

Empty token and origin arguments use PROOFLINE_TOKEN and PROOFLINE_BASE_URL. The default origin is https://proofline.sh. Pass a context with a deadline for shorter waits. EachReviewPage and EachExportPage accept callbacks. Return an error from a callback to stop. HTTP problems are *proofline.APIError. Response.Headers exposes ETag.

WaitForReview returns a ReviewOutcome with Status, ReviewURL, Review, Gaps and Reason. For an INCOMPLETE review, inspect each gap's AssessmentID, ReasonCodes and Checks. A nil AssessmentID means the gap applies to the review or its assessment history. Use SummarizeReview for an already fetched review.

## Typed models

Set a review mode with `proofline.RunNowRequest{Mode: proofline.Ptr(proofline.RunNowModeFull)}`. Named string types retain future values. For optional nullable fields, leave the zero value to omit, use `proofline.Null[[]string]()` to clear or `proofline.Some([]string{})` to send an empty array. Go accepts partial struct literals, so initialize every required field.

Use `rows, err := page.TypedRows()` and check the error before inspecting the non-nil variant on each row, such as `row.ReviewsExportRow`. Set exactly one variant when constructing a union. Named tools now accept argument structs, for example `client.ListOrganizations(ctx, proofline.ListOrganizationsArgs{})`.
