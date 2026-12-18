using Proofline;
using System.Text.Json;

void Check(bool ok, string message) { if (!ok) throw new Exception(message); }
void RoundTrip<T>(string text)
{
    var input = JsonElement.Parse(text);
    var value = input.Deserialize<T>();
    Check(JsonElement.DeepEquals(input, JsonSerializer.SerializeToElement(value)), text);
}

try
{
    JsonSerializer.Deserialize<NotificationChoiceChange>("""{"channel":"EMAIL","kind":"ANSWER_READY"}""");
    throw new Exception("missing enabled accepted");
}
catch (JsonException) { }
RoundTrip<NotificationChoiceChange>("""{"channel":"EMAIL","kind":"ANSWER_READY","enabled":null}""");
RoundTrip<NotificationChoiceChange>("""{"channel":"EMAIL","kind":"ANSWER_READY","enabled":false}""");
RoundTrip<ConfigurationPatch>("{}");
RoundTrip<ConfigurationPatch>("""{"unset":null}""");
RoundTrip<ConfigurationPatch>("""{"unset":[]}""");
RoundTrip<RunNowRequest>("""{"mode":"FUTURE"}""");
RoundTrip<ReviewRoutingView>("""{"status":"NOT_RECORDED"}""");

var cases = JsonDocument.Parse(File.ReadAllText(Path.Combine(Environment.GetEnvironmentVariable("FIXTURES")!, "review-outcomes.json")));
var options = new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };
foreach (var x in cases.RootElement.GetProperty("cases").EnumerateArray())
{
    var r = x.GetProperty("review").Deserialize<CustomerReviewDetail>()!;
    var gaps = Client.SummarizeReview(r)?.Gaps ?? [];
    Check(JsonElement.DeepEquals(JsonSerializer.SerializeToElement(gaps, options), x.GetProperty("gaps")), x.GetProperty("name").GetString()!);
    Check(Client.ReviewStatus(r) == x.GetProperty("outcome").GetString(), x.GetProperty("name").GetString()!);
}
Check(Environment.GetEnvironmentVariable("PROOFLINE_BASE_URL")!.StartsWith("http://127.0.0.1:"), "mock required");
using var c = new Client();
const string org = "00000000-0000-4000-8000-000000000001";
const string repo = "00000000-0000-4000-8000-000000000002";
const string rev = "00000000-0000-4000-8000-000000000003";
int count = 0;
await foreach (var page in c.ReviewPagesAsync(new() { OrgId = org, Search = "a+b & c" })) count += page.Items!.Length;
Check(count == 2, "pages");
var result = await c.WaitForReviewAsync(new() { OrgId = org, ReviewId = rev });
Check(result.Status == "COMPLETED", "review");
Check(result.ReviewUrl == $"{Environment.GetEnvironmentVariable("PROOFLINE_BASE_URL")}/orgs/by-id/{org}/reviews/{rev}", "review URL");
var missing = await c.WaitForReviewAsync(new() { OrgId = org, ReviewId = rev });
Check(missing.Status == "INCOMPLETE", "missing receipt");
Check(missing.Gaps.Single().ReasonCodes.Single() == "CHECK_RECEIPT_ABSENT", "receipt reason");
await c.ListPullRequestReviewsAsync(new() { OrgId = org, Repository = "acme/app", PullRequestNumber = 7, QueryRepository = "other" });
foreach (var format in new[] { "csv", "ndjson" })
{
    var p = await c.ExportReviewsAsync(new() { OrgId = org, Dataset = Dataset.Reviews, From = "2026-01-01T00:00:00Z", To = "2026-01-02T00:00:00Z", Format = format });
    Check(p.Data.Rows[0].GetProperty("value").GetString() == "a,b", "row");
    Check(p.Data.TypedRows()[0].ReviewsExportRow?.PullRequestNumber.Value == 7, "typed row");
}
Check((await c.ListOrganizationsAsync(new())).Content[0].GetProperty("text").GetString() == "ok", "tool");
try { await c.RequestReviewAsync(new() { OrgId = org, RepoId = repo, Number = 7 }); throw new Exception("write succeeded"); }
catch (ApiException e) { Check(e.Status == 503 && e.Detail == "no [redacted]", "redaction"); }
try { await c.ListReviewsAsync(new() { OrgId = org }); throw new Exception("redirect followed"); }
catch (ApiException e) { Check(e.Status == 302, "redirect"); }
int yielded = 0;
try
{
    await foreach (var page in c.ExportPagesAsync(new() { OrgId = org, Dataset = Dataset.Reviews, From = "2026-01-01T00:00:00Z", To = "2026-01-02T00:00:00Z" })) yielded++;
    throw new Exception("cursor cycle");
}
catch (InvalidDataException) { Check(yielded == 1, "repeated page"); }
var patch = await c.PatchConfigAsync(new() { OrgId = org, IfMatch = "\"r1\"", IdempotencyKey = "test-key", Body = new() { Unset = new string[] {"test"} } });
Check(patch.Headers.ETag?.Tag == "\"r2\"", "etag");
