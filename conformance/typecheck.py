"""Compile consumer examples. An unrelated build failure must never count as a pass."""

from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "sdks"
CASES = ROOT / "conformance/types"


def check(directory, command, expected=()):
    result = subprocess.run(
        command,
        cwd=directory,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    if bool(result.returncode) != bool(expected) or any(
        message not in result.stdout for message in expected
    ):
        raise SystemExit(f"Unexpected result from {command[0]}\n{result.stdout}")
    print(f"Consumer type checks passed for {directory.name}")


def main():
    check(
        SDK / "python",
        [".venv/bin/mypy", "--warn-unused-ignores", CASES / "consumer.py"],
    )
    check(
        SDK / "typescript",
        [
            "node",
            "node_modules/@typescript/native/bin/tsc",
            "--ignoreConfig",
            "--strict",
            "--noEmit",
            "--target",
            "es2022",
            "--module",
            "nodenext",
            "--skipLibCheck",
            CASES / "consumer.mts",
        ],
    )
    check(
        SDK / "go",
        ["go", "build", CASES / "invalid.go"],
        ("*proofline.RunNowMode", "123", "DatasetVersion"),
    )
    target = SDK / "rust/target/debug"
    check(
        SDK / "rust",
        [
            "rustc",
            "--edition=2021",
            "--crate-type=lib",
            "--emit=metadata",
            "--extern",
            f"proofline_sdk={target}/libproofline_sdk.rlib",
            "-L",
            f"dependency={target}/deps",
            "--out-dir",
            target,
            CASES / "invalid.rs",
        ],
        (
            "missing field `tested_sha`",
            "expected `RunNowMode`",
            "expected `String`, found integer",
            "Vec<ExportRow>",
        ),
    )
    with tempfile.TemporaryDirectory(dir=ROOT / ".tools") as temp:
        project = Path(temp) / "csharp"
        project.mkdir()
        (project / "consumer.csproj").write_text(f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net10.0</TargetFramework></PropertyGroup>
  <ItemGroup><ProjectReference Include="{SDK}/csharp/Proofline.csproj" /></ItemGroup>
</Project>""")
        (project / "Program.cs").write_bytes((CASES / "invalid.cs").read_bytes())
        check(
            project,
            ["dotnet", "build"],
            ("CS9035", "RunNowMode", "'int' to 'string'", "'long' to 'string'"),
        )


if __name__ == "__main__":
    main()
