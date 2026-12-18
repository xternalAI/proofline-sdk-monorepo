# Proofline for .NET

Reference Proofline.csproj in a .NET 10 project. All HTTP methods accept a CancellationToken.

```csharp
using Proofline;

using var client = new Client();
await foreach (var page in client.ReviewPagesAsync(new() { OrgId = organizationId, Limit = 20 }))
    Console.WriteLine(page.Items!.Length);
```

Provide token and baseUrl to Client or set PROOFLINE_TOKEN and optionally PROOFLINE_BASE_URL. The default origin is https://proofline.sh. API methods return Response<T> with Data, Status and Headers. HTTP problems throw ApiException. ExportPagesAsync reads CSV or NDJSON one page at a time.

WaitForReviewAsync returns a ReviewOutcome with Status, ReviewUrl, Review, Gaps and Reason. Inspect Gaps for assessment IDs, reason codes, missing evidence and unresolved checks. Client.SummarizeReview performs the same classification locally and returns null for a pending review.
