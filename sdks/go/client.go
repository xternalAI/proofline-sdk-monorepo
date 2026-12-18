// Package proofline implements the Proofline REST and stateless MCP APIs.
package proofline

import (
	"bytes"
	"context"
	"encoding/csv"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"reflect"
	"slices"
	"strconv"
	"strings"
	"time"
)

type Client struct {
	base, token string
	http        *http.Client
}
type Response[T any] struct {
	Data    T
	Headers http.Header
	Status  int
}
type APIError struct {
	Status             int
	Type, Code, Detail string
}

func (c Client) String() string   { return "Proofline client [redacted]" }
func (c Client) GoString() string { return c.String() }
func (e *APIError) Error() string { return fmt.Sprintf("Proofline HTTP %d", e.Status) }
func Ptr[T any](v T) *T           { return &v }

var invalid = errors.New("invalid Proofline response")

func NewClient(token, base string) (*Client, error) {
	if token == "" {
		token = os.Getenv("PROOFLINE_TOKEN")
	}
	if base == "" {
		base = os.Getenv("PROOFLINE_BASE_URL")
	}
	if base == "" {
		base = "https://proofline.sh"
	}
	u, e := url.Parse(base)
	if e != nil || u.ForceQuery || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" || (u.Path != "" && u.Path != "/") || !(u.Scheme == "https" || u.Scheme == "http" && (u.Hostname() == "localhost" || net.ParseIP(u.Hostname()).IsLoopback())) {
		return nil, errors.New("expected HTTPS or loopback HTTP origin")
	}
	if strings.TrimSpace(token) == "" || strings.ContainsAny(token, "\r\n") {
		return nil, errors.New("invalid token")
	}
	return &Client{strings.TrimSuffix(base, "/"), token, &http.Client{Timeout: 30 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}, nil
}

type request struct {
	method, path string
	query        url.Values
	headers      http.Header
	body         any
	err          error
	dataset      string
}

func newRequest(m, p string) *request {
	return &request{method: m, path: p, query: url.Values{}, headers: http.Header{}}
}
func (r *request) add(loc, key string, value any) {
	v := reflect.ValueOf(value)
	if v.Kind() == reflect.Pointer {
		if v.IsNil() {
			return
		}
		value = v.Elem().Interface()
	}
	if items, ok := value.(map[string]string); ok {
		for k, x := range items {
			r.query.Add(k, x)
		}
		return
	}
	s := fmt.Sprint(value)
	switch loc {
	case "path":
		if s == "" || s == "." || s == ".." {
			r.err = errors.New("invalid path segment")
		}
		if key == "dataset" {
			r.dataset = s
		}
		r.path = strings.ReplaceAll(r.path, "{"+key+"}", url.PathEscape(s))
	case "query":
		r.query.Add(key, s)
	case "header":
		r.headers.Set(key, s)
	}
}

func delay(s string, i int) time.Duration {
	if s == "" {
		return time.Second << i
	}
	if n, e := strconv.ParseUint(s, 10, 32); e == nil {
		return time.Duration(n) * time.Second
	}
	if d, e := http.ParseTime(s); e == nil {
		return max(0, time.Until(d))
	}
	return -1
}

func send[T any](ctx context.Context, c *Client, r *request) (*Response[T], error) {
	if r.err != nil {
		return nil, r.err
	}
	var body []byte
	if r.body != nil {
		b, e := json.Marshal(r.body)
		if e != nil {
			return nil, e
		}
		if string(b) != "null" {
			body = b
			r.headers.Set("Content-Type", "application/json")
		}
	}
	target := c.base + r.path
	if len(r.query) > 0 {
		target += "?" + r.query.Encode()
	}
	if r.dataset != "" {
		if format := r.query.Get("format"); format != "" && format != "csv" && format != "ndjson" {
			return nil, errors.New("unsupported export format")
		}
		r.headers.Set("Accept", "application/x-ndjson")
		if r.query.Get("format") == "csv" {
			r.headers.Set("Accept", "text/csv")
		}
	}
	if r.headers.Get("Accept") == "" {
		r.headers.Set("Accept", "application/json")
	}
	if r.path == "/mcp" && len(body) > 8192 {
		return nil, errors.New("MCP request exceeds 8192 bytes")
	}
	for i := 0; ; i++ {
		req, e := http.NewRequestWithContext(ctx, r.method, target, bytes.NewReader(body))
		if e != nil {
			return nil, e
		}
		req.Header = r.headers.Clone()
		req.Header.Set("Authorization", "Bearer "+c.token)
		req.Header.Set("User-Agent", "proofline-go/0.1.0")
		res, e := c.http.Do(req)
		if e != nil {
			return nil, e
		}
		data, e := io.ReadAll(io.LimitReader(res.Body, max_response_bytes+1))
		res.Body.Close()
		if e != nil {
			return nil, e
		}
		if len(data) > max_response_bytes {
			return nil, invalid
		}
		status := res.StatusCode
		if status < 200 || status >= 300 {
			d := delay(res.Header.Get("Retry-After"), i)
			if r.method == "GET" && slices.Contains(retry_statuses, status) && i < max_retries && d >= 0 && d <= max_retry_seconds*time.Second {
				select {
				case <-ctx.Done():
					return nil, ctx.Err()
				case <-time.After(d):
					continue
				}
			}
			problem := &APIError{Status: status}
			var fields struct{ Type, Code, Detail string }
			if json.Unmarshal(data, &fields) == nil {
				problem.Type = strings.ReplaceAll(fields.Type, c.token, "[redacted]")
				problem.Code = strings.ReplaceAll(fields.Code, c.token, "[redacted]")
				problem.Detail = strings.ReplaceAll(fields.Detail, c.token, "[redacted]")
			}
			return nil, problem
		}
		result := &Response[T]{Headers: res.Header, Status: status}
		if page, ok := any(&result.Data).(*ExportPage); ok {
			e = page.decode(data, res.Header, r)
		} else if !(r.path == "/mcp" && status == 202 && len(data) == 0) {
			e = json.Unmarshal(data, &result.Data)
		}
		if e != nil {
			return nil, invalid
		}
		return result, nil
	}
}

type ExportPage struct {
	csvFormat                               bool
	Text, NextCursor, SettledUntil, Version string
	Rows                                    []map[string]any
}

// TypedRows decodes CSV cells and NDJSON objects without modifying Rows.
func (p ExportPage) TypedRows() ([]ExportRow, error) {
	result := make([]ExportRow, len(p.Rows))
	for i, raw := range p.Rows {
		row := raw
		if p.csvFormat {
			row = make(map[string]any, len(raw))
			for key, cell := range raw {
				value, ok := cell.(string)
				if !ok {
					return nil, invalid
				}
				switch {
				case value == "" && slices.Contains(export_nullable, key):
					row[key] = nil
				case slices.Contains(export_json, key):
					row[key] = json.RawMessage(value)
				default:
					row[key] = value
				}
			}
		}
		data, err := json.Marshal(row)
		if err != nil {
			return nil, err
		}
		if err = json.Unmarshal(data, &result[i]); err != nil {
			return nil, fmt.Errorf("export row %d: %w", i, err)
		}
	}
	return result, nil
}

func (p *ExportPage) decode(b []byte, h http.Header, r *request) error {
	p.Text = string(b)
	p.NextCursor = h.Get("X-Proofline-Export-Next-Cursor")
	p.Version = h.Get("X-Proofline-Export-Version")
	p.SettledUntil = h.Get("X-Proofline-Export-Settled-Until")
	if _, e := time.Parse(time.RFC3339, p.SettledUntil); e != nil || strings.Split(h.Get("Content-Type"), ";")[0] != r.headers.Get("Accept") || !(p.Version == "1" || p.Version == "2" && (r.dataset == "findings" || r.dataset == "finding_validations")) {
		return invalid
	}
	p.csvFormat = r.query.Get("format") == "csv"
	if p.csvFormat {
		rows, e := csv.NewReader(bytes.NewReader(b)).ReadAll()
		if e != nil || len(rows) == 0 {
			return invalid
		}
		for _, values := range rows[1:] {
			row := map[string]any{}
			for j, k := range rows[0] {
				row[k] = values[j]
			}
			p.Rows = append(p.Rows, row)
		}
	} else {
		for _, line := range bytes.Split(b, []byte("\n")) {
			if len(bytes.TrimSpace(line)) == 0 {
				continue
			}
			var row map[string]any
			decoder := json.NewDecoder(bytes.NewReader(line))
			decoder.UseNumber()
			if !json.Valid(line) || decoder.Decode(&row) != nil {
				return invalid
			}
			p.Rows = append(p.Rows, row)
		}
	}
	for _, row := range p.Rows {
		if fmt.Sprint(row["dataset_version"]) != p.Version {
			return invalid
		}
	}
	return nil
}

type ToolResult struct {
	Content           []struct{ Type, Text string } `json:"content"`
	StructuredContent map[string]any                `json:"structuredContent"`
	IsError           bool                          `json:"isError"`
}

func (c *Client) CallTool(ctx context.Context, name string, args map[string]any) (ToolResult, error) {
	if args == nil {
		args = map[string]any{}
	}
	return c.callTool(ctx, name, args)
}

func (c *Client) callTool(ctx context.Context, name string, args any) (ToolResult, error) {
	var result ToolResult
	for i, method := range []string{"initialize", "notifications/initialized", "tools/call"} {
		r := newRequest("POST", "/mcp")
		r.headers.Set("Origin", c.base)
		r.headers.Set("Accept", "application/json, text/event-stream")
		b := map[string]any{"jsonrpc": "2.0", "method": method}
		if i > 0 {
			r.headers.Set("MCP-Protocol-Version", protocol)
		}
		if i == 0 {
			b["id"] = 1
			b["params"] = map[string]any{"protocolVersion": protocol, "capabilities": map[string]any{}, "clientInfo": map[string]string{"name": "proofline-go", "version": "1"}}
		}
		if i == 2 {
			b["id"] = 2
			b["params"] = map[string]any{"name": name, "arguments": args}
		}
		r.body = b
		res, e := send[struct {
			Jsonrpc string
			Id      int
			Result  json.RawMessage
		}](ctx, c, r)
		if e != nil {
			return result, e
		}
		if res.Headers.Get("Mcp-Session-Id") != "" {
			return result, invalid
		}
		if i == 1 {
			if res.Status != 202 || res.Data.Jsonrpc != "" {
				return result, invalid
			}
			continue
		}
		if res.Status != 200 || res.Data.Jsonrpc != "2.0" || res.Data.Id != 1+i/2 || strings.Split(res.Headers.Get("Content-Type"), ";")[0] != "application/json" {
			return result, invalid
		}
		if i == 0 {
			var init struct{ ProtocolVersion string }
			if json.Unmarshal(res.Data.Result, &init) != nil || init.ProtocolVersion != protocol {
				return result, invalid
			}
		} else if json.Unmarshal(res.Data.Result, &result) != nil || result.Content == nil {
			return result, invalid
		}
	}
	for _, v := range result.Content {
		if v.Type != "text" {
			return result, invalid
		}
	}
	return result, nil
}
