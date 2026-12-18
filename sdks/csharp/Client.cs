using System.Net.Http.Headers;
using System.Runtime.CompilerServices;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Microsoft.VisualBasic.FileIO;

namespace Proofline;

public sealed record Response<T>(T Data, int Status, HttpResponseHeaders Headers);
public sealed record ExportPage(string Text, string Version, string SettledUntil, string? NextCursor, List<JsonElement> Rows)
{
    internal bool Csv { get; init; }

    public IReadOnlyList<ExportRow> TypedRows() => Rows.Select(DecodeRow).ToArray();

    ExportRow DecodeRow(JsonElement row)
    {
        if (Csv)
        {
            var fields = new Dictionary<string, JsonElement>();
            foreach (var field in row.EnumerateObject())
            {
                var cell = field.Value.GetString() ?? throw new JsonException();
                fields[field.Name] = cell == "" && Policy.ExportNullable.Contains(field.Name)
                    ? JsonSerializer.SerializeToElement<string?>(null)
                    : Policy.ExportJson.Contains(field.Name) ? JsonElement.Parse(cell) : field.Value;
            }
            row = JsonSerializer.SerializeToElement(fields);
        }
        return row.Deserialize<ExportRow>(Client.Options) ?? throw new JsonException();
    }
}
public sealed record ToolResult(JsonElement[] Content, JsonElement? StructuredContent, bool IsError = false);
public sealed class ApiException(int status, string? type, string? code, string? detail) : Exception($"Proofline HTTP {status}")
{
    public int Status => status;
    public string? Type => type;
    public string? Code => code;
    public string? Detail => detail;
}

public sealed partial class Client : IDisposable
{
    readonly HttpClient http = new(new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false })
    { Timeout = TimeSpan.FromSeconds(30), MaxResponseContentBufferSize = Policy.MaxResponseBytes };
    readonly string token;
    internal static readonly JsonSerializerOptions Options = new(JsonSerializerDefaults.Web)
    { DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull, RespectNullableAnnotations = true };

    public Client(string? token = null, string? baseUrl = null)
    {
        token ??= Environment.GetEnvironmentVariable("PROOFLINE_TOKEN");
        if (string.IsNullOrWhiteSpace(token) || token.Any(char.IsControl)) throw new ArgumentException("Invalid token");
        this.token = token;
        baseUrl ??= Environment.GetEnvironmentVariable("PROOFLINE_BASE_URL") ?? "https://proofline.sh";
        if (!Uri.TryCreate(baseUrl, UriKind.Absolute, out var u) || u.UserInfo != "" || u.PathAndQuery != "/" || u.Fragment != "" ||
            !(u.Scheme == "https" || u.Scheme == "http" && u.IsLoopback)) throw new ArgumentException("Expected HTTPS or loopback HTTP origin");
        http.BaseAddress = u;
        http.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", token);
        http.DefaultRequestHeaders.UserAgent.ParseAdd("proofline-csharp/0.1.0");
    }
    public void Dispose() => http.Dispose();

    sealed class Request(string method, string path)
    {
        public readonly string Method = method;
        public string Path = path;
        public object? Body;
        public string? Dataset;
        public string Accept = "application/json";
        public readonly Dictionary<string, string> Headers = new();
        readonly List<string> query = new();
        public string Url => Path + (query.Count == 0 ? "" : "?" + string.Join("&", query));
        public void Add(string location, string key, object? value)
        {
            if (value is null) return;
            if (value is Dictionary<string, string> map)
            {
                foreach (var pair in map) Add("query", pair.Key, pair.Value);
                return;
            }
            var s = value is bool b ? (b ? "true" : "false") : Convert.ToString(value, System.Globalization.CultureInfo.InvariantCulture)!;
            if (location == "path")
            {
                if (s is "" or "." or "..") throw new ArgumentException("Invalid path segment");
                Path = Path.Replace("{" + key + "}", Uri.EscapeDataString(s));
                if (key == "dataset") { Dataset = s; Accept = "application/x-ndjson"; }
            }
            else if (location == "header") Headers.Add(key, s);
            else
            {
                if (Dataset != null && key == "format" && s is not ("csv" or "ndjson")) throw new ArgumentException("Unsupported export format");
                if (Dataset != null && key == "format" && s == "csv") Accept = "text/csv";
                query.Add(Uri.EscapeDataString(key) + "=" + Uri.EscapeDataString(s));
            }
        }
    }

    static string? Header(HttpResponseHeaders h, string name) =>
        h.TryGetValues(name, out var values) ? values.FirstOrDefault() : null;

    async Task<Response<T>> SendAsync<T>(Request r, CancellationToken ct)
    {
        var bytes = r.Body == null ? null : JsonSerializer.SerializeToUtf8Bytes(r.Body, Options);
        if (r.Path == "/mcp" && bytes?.Length > 8192) throw new ArgumentException("MCP request exceeds 8192 bytes");
        for (int attempt = 0; ; attempt++)
        {
            using var req = new HttpRequestMessage(new HttpMethod(r.Method), r.Url);
            foreach (var h in r.Headers) req.Headers.Add(h.Key, h.Value);
            req.Headers.Accept.ParseAdd(r.Accept);
            if (bytes != null)
            {
                req.Content = new ByteArrayContent(bytes);
                req.Content.Headers.ContentType = new MediaTypeHeaderValue("application/json");
            }
            using var res = await http.SendAsync(req, ct).ConfigureAwait(false);
            int status = (int)res.StatusCode;
            var text = await res.Content.ReadAsStringAsync(ct).ConfigureAwait(false);
            if (!res.IsSuccessStatusCode)
            {
                if (r.Method == "GET" && Policy.RetryStatuses.Contains(status) && attempt < Policy.MaxRetries)
                {
                    var retry = res.Headers.RetryAfter;
                    var delay = retry?.Delta ?? (retry?.Date - DateTimeOffset.UtcNow) ?? TimeSpan.FromSeconds(1 << attempt);
                    if (delay.TotalSeconds <= Policy.MaxRetrySeconds && (retry != null || !res.Headers.Contains("Retry-After")))
                    {
                        if (delay > TimeSpan.Zero) await Task.Delay(delay, ct).ConfigureAwait(false);
                        continue;
                    }
                }
                JsonElement error = default;
                try { error = JsonSerializer.Deserialize<JsonElement>(text); } catch (JsonException) { }
                string? Field(string key) => error.ValueKind == JsonValueKind.Object && error.TryGetProperty(key, out var prop) && prop.ValueKind == JsonValueKind.String
                    ? prop.GetString()?.Replace(token, "[redacted]") : null;
                throw new ApiException(status, Field("type"), Field("code"), Field("detail"));
            }
            var media = res.Content.Headers.ContentType?.MediaType;
            if (r.Path == "/mcp")
            {
                if (res.Headers.Contains("Mcp-Session-Id")) throw new InvalidDataException();
                if (status == 202 && text == "") return new(default!, status, res.Headers);
                if (status != 200 || media != "application/json") throw new InvalidDataException();
            }
            if (r.Dataset != null)
            {
                if (media != r.Accept) throw new InvalidDataException();
                return new((T)(object)DecodeExport(text, res.Headers, r), status, res.Headers);
            }
            return new(JsonSerializer.Deserialize<T>(text, Options) ?? throw new InvalidDataException(), status, res.Headers);
        }
    }

    static ExportPage DecodeExport(string text, HttpResponseHeaders h, Request r)
    {
        var version = Header(h, "X-Proofline-Export-Version");
        var settled = Header(h, "X-Proofline-Export-Settled-Until");
        if (!(version == "1" || version == "2" && r.Dataset is "findings" or "finding_validations") ||
            !DateTimeOffset.TryParse(settled, out _)) throw new InvalidDataException();
        List<JsonElement> rows = new();
        if (r.Accept == "text/csv")
        {
            using var csv = new TextFieldParser(new StringReader(text)) { TrimWhiteSpace = false };
            csv.SetDelimiters(",");
            var keys = csv.ReadFields() ?? throw new InvalidDataException();
            while (!csv.EndOfData)
            {
                var values = csv.ReadFields()!;
                if (values.Length != keys.Length) throw new InvalidDataException();
                rows.Add(JsonSerializer.SerializeToElement(keys.Zip(values).ToDictionary()));
            }
        }
        else foreach (var line in text.Split('\n'))
            if (!string.IsNullOrWhiteSpace(line)) rows.Add(JsonSerializer.Deserialize<JsonElement>(line));
        if (rows.Any(row => row.GetProperty("dataset_version").ToString() != version)) throw new InvalidDataException();
        return new(text, version, settled!, Header(h, "X-Proofline-Export-Next-Cursor"), rows) { Csv = r.Accept == "text/csv" };
    }

    public async Task<ToolResult> CallToolAsync(string name, object args, CancellationToken ct = default)
    {
        async Task<JsonElement> Invoke(object body, int id)
        {
            var r = new Request("POST", "/mcp") { Body = body, Accept = "application/json, text/event-stream" };
            r.Headers["Origin"] = http.BaseAddress!.GetLeftPart(UriPartial.Authority);
            if (id != 1) r.Headers["MCP-Protocol-Version"] = Policy.Protocol;
            var res = await SendAsync<JsonElement>(r, ct);
            if (id == 0 && res.Status == 202) return default;
            var v = res.Data;
            if (id == 0 || res.Status != 200 || v.GetProperty("jsonrpc").GetString() != "2.0" || v.GetProperty("id").GetInt32() != id) throw new InvalidDataException();
            return v.GetProperty("result");
        }
        var arguments = JsonSerializer.SerializeToElement(args, Options);
        var init = await Invoke(new { jsonrpc = "2.0", id = 1, method = "initialize", @params = new { protocolVersion = Policy.Protocol, capabilities = new { }, clientInfo = new { name = "proofline-csharp", version = "1" } } }, 1);
        if (init.GetProperty("protocolVersion").GetString() != Policy.Protocol) throw new InvalidDataException();
        await Invoke(new { jsonrpc = "2.0", method = "notifications/initialized" }, 0);
        var result = await Invoke(new { jsonrpc = "2.0", id = 2, method = "tools/call", @params = new { name, arguments } }, 2);
        var value = result.Deserialize<ToolResult>(Options);
        if (value?.Content == null || value.Content.Any(v => v.GetProperty("type").GetString() != "text" || v.GetProperty("text").ValueKind != JsonValueKind.String)) throw new InvalidDataException();
        return value;
    }
}
