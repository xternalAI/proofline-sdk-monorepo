"""Run clients against a fresh loopback server and check the complete request trace."""

import csv
import io
import json
import os
import subprocess
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sdks/python/tests"))
from fixtures import ORG, REVIEW, REPOSITORY, page, review

START = "2026-01-01T00:00:00Z"
END = "2026-01-02T00:00:00Z"
TOKEN = "proofline_test_canary"
PREFIX = f"/api/v1/organizations/{ORG}"
PROTOCOL = json.loads((ROOT / "spec/behavior.json").read_text())["protocol"]
TRACE = [
    "retry",
    "page",
    "cursor",
    "review",
    "missing-receipt",
    "repository",
    "csv",
    "ndjson",
    "initialize",
    "notifications/initialized",
    "tools/call",
    "write",
    "redirect",
    "empty-export",
    "cycle",
]


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, data, media="application/json", **headers):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(body)))
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def handle_call(self):
        try:
            self.check()
        except Exception:
            self.server.errors.append(traceback.format_exc())
            self.send(400, {"detail": "unexpected request"})

    do_GET = do_POST = do_PATCH = handle_call

    def check(self):
        h = self.headers
        assert h["Authorization"] == "Bearer " + TOKEN
        url = urlsplit(self.path)
        q = parse_qs(url.query)
        raw = self.rfile.read(int(h.get("Content-Length", 0)))
        trace = self.server.trace
        expected = self.server.expected[len(trace)]
        trace.append(expected)
        assert self.command == (
            "POST"
            if expected
            in ("initialize", "notifications/initialized", "tools/call", "write")
            else "PATCH"
            if expected == "patch"
            else "GET"
        )
        if expected in ("retry", "page", "cursor", "redirect"):
            assert url.path == PREFIX + "/reviews", url
            if expected == "redirect":
                return self.send(302, {}, Location="/must-not-follow")
            assert q.get("search") == ["a+b & c"], q
            if expected == "retry":
                return self.send(
                    429,
                    {"type": "urn:test", "detail": "slow down"},
                    **{"Retry-After": "0"},
                )
            if expected == "page":
                assert "cursor" not in q
                return self.send(200, page(cursor="a+/=&", truncated=True))
            assert q["cursor"] == ["a+/=&"]
            return self.send(200, page())
        if expected == "review":
            assert url.path == PREFIX + "/reviews/" + str(REVIEW)
            return self.send(200, review())
        if expected == "missing-receipt":
            assert url.path == PREFIX + "/reviews/" + str(REVIEW)
            body = review()
            body["assessments"][0]["checks"]["receipt_recorded"] = False
            return self.send(200, body)
        if expected == "repository":
            assert url.path.lower() == (PREFIX + "/reviews/pr/acme%2Fapp/7").lower(), (
                url
            )
            assert q["repository"] == ["other"]
            return self.send(200, page())
        if expected in ("csv", "ndjson"):
            assert url.path == PREFIX + "/exports/reviews"
            assert q == {"from": [START], "to": [END], "format": [expected]}, q
            media = "text/csv" if expected == "csv" else "application/x-ndjson"
            assert h["Accept"] == media
            row = dict(
                dataset_version=1,
                organization_id=str(ORG),
                review_id=str(REVIEW),
                kind="PULL_REQUEST",
                status="COMPLETED",
                trigger_origin="COMMAND",
                created_at=START,
                pull_request_number=7,
                base_commit_sha=None,
                value="a,b",
            )
            if expected == "csv":
                output = io.StringIO()
                writer = csv.DictWriter(output, fieldnames=list(row))
                writer.writeheader()
                writer.writerow(row)
                body = output.getvalue().encode()
            else:
                body = (json.dumps(row) + "\n").encode()
            return self.send(
                200,
                body,
                media,
                **{
                    "X-Proofline-Export-Version": "1",
                    "X-Proofline-Export-Settled-Until": END,
                },
            )
        if expected in ("empty-export", "cycle"):
            assert url.path == PREFIX + "/exports/reviews"
            assert q["from"] == [START] and q["to"] == [END]
            assert q.get("cursor") == (["x+/="] if expected == "cycle" else None)
            assert h["Accept"] == "application/x-ndjson"
            return self.send(
                200,
                b"",
                "application/x-ndjson",
                **{
                    "X-Proofline-Export-Version": "1",
                    "X-Proofline-Export-Settled-Until": END,
                    "X-Proofline-Export-Next-Cursor": "x+/=",
                },
            )
        if expected == "write":
            assert (
                url.path
                == PREFIX + f"/repositories/{REPOSITORY}/pull-requests/7/review"
            )
            assert not raw and "Content-Type" not in h
            return self.send(
                503,
                {"type": "urn:test", "code": "busy", "detail": "no " + TOKEN},
                "application/problem+json",
                **{"Retry-After": "0"},
            )
        if expected == "patch":
            assert url.path == f"/v2/orgs/{ORG}/config"
            assert h["If-Match"] == '"r1"' and h["Idempotency-Key"] == "test-key"
            assert json.loads(raw) == {"unset": ["test"]}
            return self.send(200, {"revision": "r2"}, ETag='"r2"')
        assert url.path == "/mcp"
        msg = json.loads(raw)
        assert msg["method"] == expected and msg["jsonrpc"] == "2.0"
        assert h["Origin"] == self.server.origin
        if expected == "initialize":
            assert msg["params"]["protocolVersion"] == PROTOCOL
            return self.send(
                200,
                {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": PROTOCOL}},
            )
        assert h["MCP-Protocol-Version"] == PROTOCOL
        if expected == "notifications/initialized":
            return self.send(202, b"")
        assert msg["params"] == {"name": "list_organizations", "arguments": {}}
        return self.send(
            200,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "result": {
                    "content": [{"type": "text", "text": "ok"}],
                    "isError": False,
                },
            },
        )


def run(name, folder, cmd):
    print(f"Checking {name}", flush=True)
    with ThreadingHTTPServer(("127.0.0.1", 0), Mock) as http:
        http.origin = f"http://127.0.0.1:{http.server_port}"
        http.errors = []
        http.trace = []
        http.expected = TRACE + (["patch"] if name in ("go", "csharp", "rust") else [])
        threading.Thread(target=http.serve_forever, daemon=True).start()
        try:
            process = subprocess.run(
                cmd,
                cwd=ROOT / folder,
                env={
                    **os.environ,
                    "PROOFLINE_BASE_URL": http.origin,
                    "PROOFLINE_TOKEN": TOKEN,
                    "NO_PROXY": "127.0.0.1",
                    "FIXTURES": str(ROOT / "conformance/fixtures"),
                },
                timeout=240,
            )
        finally:
            http.shutdown()
        if http.errors or process.returncode or http.trace != http.expected:
            raise SystemExit(
                f"{name} failed after {http.trace}\n" + "".join(http.errors)
            )
        print(f"{name}: {len(http.trace)} requests passed")


if __name__ == "__main__":
    targets = {
        "typescript": (".", ["node", "conformance/typescript.mjs"]),
        "python": (
            ".",
            ["sdks/python/.venv/bin/python", "conformance/python_client.py"],
        ),
        "go": ("sdks/go", ["go", "test", "-count=1", "./..."]),
        "rust": ("sdks/rust", ["cargo", "test", "--locked"]),
        "csharp": (".", ["dotnet", "run", "--project", "conformance/csharp"]),
    }
    for name in sys.argv[1:] or targets:
        run(name, *targets[name])
