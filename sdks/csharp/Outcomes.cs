namespace Proofline;

public sealed record CheckGap(string? Name, string? Outcome, string? Lifecycle,
    string? UnresolvedReason, string? Detail);

public sealed record AssessmentGap(string? AssessmentId, string Status, string[] ReasonCodes,
    string? IncompletenessKind = null, string? ReleaseEvidenceGap = null)
{
    public CheckGap[] Checks { get; init; } = [];
}

public sealed record ReviewOutcome(string Status, CustomerReviewDetail? Review)
{
    public string ReviewUrl { get; init; } = "";
    public AssessmentGap[] Gaps { get; init; } = [];
    public string? Reason { get; init; }
}

public sealed partial class Client
{
    static bool MatchesCommit(string? expected, string? actual) =>
        !string.IsNullOrEmpty(actual) && (expected == null ||
            expected.Equals(actual, StringComparison.OrdinalIgnoreCase));

    static AssessmentGap? CodeGap(CustomerReviewDetail review)
    {
        var code = review.CodeAssessment.Value;
        if (code == null || string.IsNullOrEmpty(code.Id) || !Policy.CodeStates.Contains(code.Status.WireValue) ||
            !MatchesCommit(review.HeadCommitSha.Value, code.HeadCommitSha) ||
            !MatchesCommit(review.BaseCommitSha.Value, code.BaseCommitSha) ||
            code.Findings == null || code.Findings.Any(f => f.RiskDomain == Policy.WithheldMarker))
            return new(null, "UNKNOWN", ["CODE_ASSESSMENT_UNAVAILABLE"]);

        List<string> reasons = [.. code.ReasonCodes.Value ?? []];
        if (!string.IsNullOrEmpty(code.IncompletenessKind.Value)) reasons.Add(code.IncompletenessKind.Value);
        if (reasons.Count == 0 && code.Status.WireValue == "COMPLETED") return null;
        if (reasons.Count == 0) reasons.Add("CODE_ASSESSMENT_STATE_UNAVAILABLE");
        return new(code.Id, code.Status.WireValue!, reasons.ToArray(), code.IncompletenessKind.Value);
    }

    static AssessmentGap? EnvironmentGap(CustomerAssessment assessment)
    {
        var checks = assessment.Checks;
        var unresolved = (checks?.Families ?? [])
            .Where(f => !Policy.CompleteChecks.Contains(f.Outcome) ||
                        !Policy.CompleteLifecycles.Contains(f.Lifecycle.WireValue))
            .Select(f => new CheckGap(f.Name, f.Outcome, f.Lifecycle.WireValue, f.UnresolvedReason.Value?.WireValue, f.Detail.Value))
            .ToArray();

        List<string> reasons = [.. assessment.ReasonCodes.Value ?? []];
        if (!string.IsNullOrEmpty(assessment.IncompletenessKind.Value)) reasons.Add(assessment.IncompletenessKind.Value);
        if (!string.IsNullOrEmpty(assessment.ReleaseEvidenceGap.Value)) reasons.Add(assessment.ReleaseEvidenceGap.Value);
        if (checks?.ReceiptRecorded != true) reasons.Add("CHECK_RECEIPT_ABSENT");
        else if (checks.Families == null || !Policy.CompleteChecks.Contains(checks.Status) || unresolved.Length > 0)
            reasons.Add("CHECKS_UNRESOLVED");

        if (reasons.Count == 0 && assessment.Status == "COMPLETED") return null;
        if (reasons.Count == 0)
            reasons.Add(Policy.AssessmentStates.Contains(assessment.Status)
                ? "ASSESSMENT_RESULT_UNAVAILABLE" : "UNKNOWN_ASSESSMENT_STATUS");
        return new(assessment.Id, assessment.Status ?? "UNKNOWN", reasons.ToArray(),
            assessment.IncompletenessKind.Value, assessment.ReleaseEvidenceGap.Value) { Checks = unresolved };
    }

    static List<AssessmentGap> AssessmentGaps(CustomerReviewDetail review)
    {
        List<AssessmentGap> gaps = [];
        if (review.AssessmentCount == 0 && review.Assessments is { Length: 0 })
        {
            if (CodeGap(review) is { } code) gaps.Add(code);
            return gaps;
        }
        foreach (var assessment in review.Assessments ?? [])
            if (EnvironmentGap(assessment) is { } gap) gaps.Add(gap);
        if (review.Assessments == null || review.AssessmentCount != review.Assessments.Length)
            gaps.Add(new(null, "UNKNOWN", ["ASSESSMENT_HISTORY_UNAVAILABLE"]));
        return gaps;
    }

    static void AddReviewCauses(CustomerReviewDetail review, List<AssessmentGap> gaps)
    {
        if (review.Status == "INCOMPLETE")
        {
            var seen = gaps.SelectMany(g => g.ReasonCodes).ToHashSet();
            foreach (var check in gaps.SelectMany(g => g.Checks))
                if (check.UnresolvedReason != null) seen.Add(check.UnresolvedReason);
            var causes = (review.IncompleteCauses ?? [])
                .Select(cause => cause.WireValue).Where(reason => !string.IsNullOrEmpty(reason) && seen.Add(reason)).ToArray();
            if (causes.Length > 0) gaps.Add(new(null, review.Status, causes));
        }
        if (gaps.Count == 0)
            gaps.Add(new(null, review.Status ?? "UNKNOWN", ["REVIEW_STATE_UNAVAILABLE"]));
    }

    /// <summary>Returns null while the review is still processing.</summary>
    public static ReviewOutcome? SummarizeReview(CustomerReviewDetail review, string reviewUrl = "")
    {
        if (Policy.Pending.Contains(review.Status)) return null;
        var gaps = AssessmentGaps(review);
        var status = Policy.Terminal(review.Status);
        if (status == null)
        {
            if (review.Status != "COMPLETED") AddReviewCauses(review, gaps);
            status = gaps.Count == 0 ? "COMPLETED" : "INCOMPLETE";
        }
        return new(status, review) { ReviewUrl = reviewUrl, Gaps = gaps.ToArray() };
    }

    public static string? ReviewStatus(CustomerReviewDetail review) => SummarizeReview(review)?.Status;
}
