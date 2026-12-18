"""Check the generated surface against the contract independently of the emitters."""

import json
import re
from pathlib import Path

root = Path(__file__).resolve().parents[1]
spec = (root / "spec/openapi.public.json").read_bytes()
ids = [
    op["operationId"]
    for entry in json.loads(spec)["paths"].values()
    for method, op in entry.items()
    if method.lower() in {"get", "post", "delete", "put", "patch", "head", "options", "trace"}
]
if not ids or len(ids) != len(set(ids)):
    raise SystemExit("Expected unique operation ids")
for name in ["python", "typescript"]:
    folder = root / "sdks" / name
    if (folder / "openapi.public.json").read_bytes() != spec:
        raise SystemExit(f"Outdated {name} OpenAPI snapshot")
    for fixture in (root / "conformance/fixtures").glob("*.json"):
        if (folder / "tests/fixtures" / fixture.name).read_bytes() != fixture.read_bytes():
            raise SystemExit(f"Outdated {name} fixture {fixture.name}")

for name, file, pattern in [
    ("go", "api.gen.go", r"func \(c \*Client\) (\w+)\("),
    ("rust", "src/api.rs", r"pub fn (\w+)\("),
    ("csharp", "Api.g.cs", r"Task<Response<[^\n]+?>> (\w+)Async\("),
    ("typescript", "src/operations.ts", r"^  (\w+)\("),
]:
    folder = root / "sdks" / name
    source = (folder / file).read_text()
    if name == "typescript":
        source += "\n" + (folder / "src/index.ts").read_text().replace(
            "  async exportReviews(", "  exportReviews("
        )
    found = {s.lower().replace("_", "") for s in re.findall(pattern, source, re.M)}
    missing = [s for s in ids if s.replace("_", "") not in found]
    if missing:
        raise SystemExit(f"{name} missing {missing}")
    print(f"{name}: {len(ids)} public operations")
