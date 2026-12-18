using System.Runtime.CompilerServices;
namespace Proofline;

public sealed partial class Client
{
    public async Task<ReviewOutcome> WaitForReviewAsync(GetReviewParams p, TimeSpan? timeout = null, CancellationToken ct = default)
    {
        var url = $"{http.BaseAddress}orgs/by-id/{Uri.EscapeDataString(p.OrgId)}/reviews/{Uri.EscapeDataString(p.ReviewId)}";
        using var budget = CancellationTokenSource.CreateLinkedTokenSource(ct);
        budget.CancelAfter(timeout ?? TimeSpan.FromSeconds(Policy.WaitSeconds));
        CustomerReviewDetail? last = null;
        try
        {
            for (int delay = Policy.PollSeconds; ; delay = Math.Min(delay * 2, 60))
            {
                var review = (await GetReviewAsync(p, budget.Token)).Data;
                if (review.Id != p.ReviewId) throw new InvalidDataException();
                last = review;
                if (SummarizeReview(last, url) is { } outcome) return outcome;
                await Task.Delay(TimeSpan.FromSeconds(delay), budget.Token);
            }
        }
        catch (OperationCanceledException) when (budget.IsCancellationRequested && !ct.IsCancellationRequested)
        {
            return new("TIMED_OUT", last)
            {
                ReviewUrl = url,
                Gaps = last == null ? [] : AssessmentGaps(last).ToArray(),
                Reason = "The review did not finish before the deadline."
            };
        }
    }

    public async IAsyncEnumerable<ReviewPage> ReviewPagesAsync(ListReviewsParams p, [EnumeratorCancellation] CancellationToken ct = default)
    {
        HashSet<string?> seen = new() { p.Cursor };
        for (int i = 0; i < Policy.MaxPages; i++)
        {
            var v = (await ListReviewsAsync(p, ct)).Data;
            if (v.Items == null || v.Truncated != !string.IsNullOrEmpty(v.NextCursor.Value) || v.Truncated == true && !seen.Add(v.NextCursor.Value)) throw new InvalidDataException();
            yield return v;
            if (v.Truncated != true) yield break;
            p = p with { Cursor = v.NextCursor.Value };
        }
        throw new InvalidDataException("Review page limit exceeded");
    }
}

public sealed partial class Client
{
    public async IAsyncEnumerable<ExportPage> ExportPagesAsync(ExportReviewsParams p, [EnumeratorCancellation] CancellationToken ct = default)
    {
        HashSet<string?> seen = new() { p.Cursor };
        for (int i = 0; i < Policy.MaxPages; i++)
        {
            var page = (await ExportReviewsAsync(p, ct)).Data;
            var next = page.NextCursor;
            if (next != null && (next.Length == 0 || !seen.Add(next))) throw new InvalidDataException("Invalid export cursor");
            yield return page;
            if (next == null) yield break;
            p = p with { Cursor = next };
        }
        throw new InvalidDataException("Export page limit exceeded");
    }
}
