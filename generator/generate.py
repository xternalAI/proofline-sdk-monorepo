"""Stage, format and compare SDK outputs before updating the working tree."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from contract import parse
from distributions import python_sdk, typescript_sdk
from emitters import csharp, go, rust
from exports import export_policy
from schema import tool_records

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "sdks"
SPEC = ROOT / "spec/openapi.public.json"

NATIVE = {"go": go.render, "rust": rust.render, "csharp": csharp.render}
FORMATTERS = {"go": ["gofmt", "-w"], "rust": ["rustfmt", "--edition", "2021"]}
DISTRIBUTIONS = {"python": python_sdk, "typescript": typescript_sdk}


def stage_outputs(stage: Path, native_only: bool) -> list[Path]:
    api = parse(json.loads(SPEC.read_text()))
    policy = json.loads((ROOT / "spec/behavior.json").read_text())
    tools = tool_records(json.loads((ROOT / "spec/mcp.json").read_text()))
    if set(tools) != set(policy["tools"]):
        raise ValueError("MCP tool signatures and policy disagree")
    columns = export_policy(api)
    for key in ("export_json", "export_nullable"):
        policy[key] = columns[key]
    outputs = []
    for language, render in NATIVE.items():
        files = []
        for name, source in render(api, policy, tools).items():
            path = stage / language / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source)
            files.append(path)
        if language in FORMATTERS:
            subprocess.run([*FORMATTERS[language], *files], check=True)
        outputs.extend(files)
    if not native_only:
        policy.update(columns)
        for language, generate in DISTRIBUTIONS.items():
            project = stage / language
            fixtures = project / "tests/fixtures"
            fixtures.mkdir(parents=True)
            for original in [
                SPEC,
                *sorted((ROOT / "conformance/fixtures").glob("*.json")),
            ]:
                target = (project if original == SPEC else fixtures) / original.name
                shutil.copyfile(original, target)
                outputs.append(target)
            generate(SDK / language, project, policy)
        outputs.append(stage / "python/proofline/_policy.py")
        outputs.extend((stage / "python/proofline/_generated").rglob("*"))
        outputs.extend((stage / "typescript/src").glob("*.ts"))
    return sorted(p.relative_to(stage) for p in outputs if p.is_file())


def synchronize(stage: Path, outputs: list[Path], check: bool) -> None:
    changed = [
        p
        for p in outputs
        if not (SDK / p).exists() or (SDK / p).read_bytes() != (stage / p).read_bytes()
    ]
    obsolete = []
    generated = Path("python/proofline/_generated")
    if (stage / generated).exists():
        expected = set(outputs)
        obsolete = [
            f.relative_to(SDK)
            for f in (SDK / generated).rglob("*.py")
            if f.relative_to(SDK) not in expected
        ]
    if check and (changed or obsolete):
        names = "\n".join(str(path) for path in changed + obsolete)
        raise SystemExit(f"Run make generate to refresh these SDK files:\n{names}")
    for path in changed:
        (SDK / path).parent.mkdir(parents=True, exist_ok=True)
        (stage / path).replace(SDK / path)
    for path in obsolete:
        (SDK / path).unlink()
    print(f"{len(outputs)} generated files, {len(changed)} updated, {len(obsolete)} obsolete.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native-only", action="store_true", help="Only generate Go, C# and Rust")
    parser.add_argument(
        "--check", action="store_true", help="Reject drift without modifying SDK files"
    )
    args = parser.parse_args()
    with TemporaryDirectory(dir=ROOT, prefix=".sdk-build-") as work:
        stage = Path(work)
        outputs = stage_outputs(stage, args.native_only)
        synchronize(stage, outputs, args.check)


if __name__ == "__main__":
    main()
