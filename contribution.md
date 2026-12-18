# Contributing to the Proofline SDKs

The [README](README.md) shows how to use each client. This guide covers changes to one SDK, shared behavior, code generation, testing and distribution.

## Choose where to start

| I want to… | Start here |
| --- | --- |
| Report a bug or propose a feature | [Describe the problem](#report-a-bug-or-propose-a-feature) |
| Improve a quick start or language guide | [Documentation and examples](#documentation-and-examples) |
| Fix HTTP handling, polling, pagination or a helper in one client | [Work on one SDK](#work-on-one-sdk) |
| Add an endpoint or change a request or response | [Change the API contract](#change-the-api-contract) |
| Change shared defaults, review outcomes or MCP tools | [Change shared behavior](#change-shared-behavior) |
| Fix generated code or improve its readability | [Work on the generator](#work-on-the-generator) |
| Add a test or reproduce a cross-language difference | [Test against the local mock](#test-against-the-local-mock) |
| Support another language | [Add a language](#add-a-language) |
| Update dependencies, CI or packaging | [Build and package](#build-and-package) |
| Submit or review a change | [Pull request checklist](#pull-request-checklist) |

## Report a bug or propose a feature

Open an issue with the SDK language and version, runtime and operating system, affected method, expected behavior and actual result. A minimal example or synthetic request and response helps others reproduce the problem. For a feature, show the call you want to write and explain whether it should work across languages.

Remove tokens, authorization headers, private repository names and customer data. For suspected vulnerabilities, use a private reporting channel with the maintainers. Keep sensitive details out of public issues and test fixtures.

## Documentation and examples

Edit the [root quick starts](README.md) for a task common to all clients. Use the language guides for SDK-specific capabilities such as cancellation, async iteration or coverage uploads.

[TypeScript](sdks/typescript/README.md) · [Python](sdks/python/README.md) · [Go](sdks/go/README.md) · [C#](sdks/csharp/README.md) · [Rust](sdks/rust/README.md)

Check links, imports, minimum runtime versions and the example's output. Distinguish published packages from local project references. Documentation-only edits can be reviewed without installing every toolchain.

## Set up the repository

Run commands from the repository root on macOS or Linux. For the full suite, install Make, Python 3.13, uv, Node 24, pnpm 12.19.0, Go with gofmt, Rust with Cargo and rustfmt, and the .NET 10 SDK. See the [CI workflow](.github/workflows/ci.yml) for the pinned versions.

```sh
make setup
make check-generated
make test
```

Setup downloads dependencies and syncs the Python environment in `sdks/python/.venv`. The Makefile prefers a local .NET SDK in `.tools/dotnet` if present. The test harness uses synthetic credentials and loopback HTTP. You do not need a Proofline account.

## Work on one SDK

Start with the handwritten runtime for a language-specific fix. If a method signature or model is wrong, first check the [contract](spec/openapi.public.json) and the generator for that language. Generation overwrites manual edits to generated files.

| SDK | Handwritten entry points | Generated files |
| --- | --- | --- |
| TypeScript | [Client and polling](sdks/typescript/src/index.ts), [transport](sdks/typescript/src/transport.ts), [MCP](sdks/typescript/src/mcp.ts) | `src/operations.ts`, `src/schema.d.ts`, `src/policy.ts` |
| Python | [Sync and async clients](sdks/python/proofline/client.py), [transport](sdks/python/proofline/_transport.py), [outcomes](sdks/python/proofline/outcomes.py) | `proofline/_generated/`, `proofline/_policy.py` |
| Go | [Client](sdks/go/client.go), [polling and iteration](sdks/go/reviews.go), [outcomes](sdks/go/outcomes.go) | `*.gen.go` |
| C# | [Client](sdks/csharp/Client.cs), [polling and iteration](sdks/csharp/Reviews.cs), [outcomes](sdks/csharp/Outcomes.cs) | `*.g.cs` |
| Rust | [Client and transport](sdks/rust/src/lib.rs), [outcomes](sdks/rust/src/outcomes.rs) | `src/api.rs`, `models.rs`, `parameters.rs`, `policy.rs`, `tools.rs` under `src/` |

Keep existing public method names, argument order and defaults compatible where possible. Add a regression test that fails before the fix. For Python, exercise sync and async calls. For Go and C#, verify cancellation when changing deadlines. Rust uses a blocking client.

## Change the API contract

1. Edit [spec/openapi.public.json](spec/openapi.public.json). The copies in the TypeScript and Python packages are generated snapshots.
2. Give the operation a unique, stable snake_case `operationId`. Declare parameters on the operation. Each path placeholder needs a required path parameter with the same name.
3. For JSON operations, use named request and response schemas under `components.schemas`. Multiple successful status codes must share a response shape. CSV and NDJSON exports have dedicated decoders.
4. Run `make generate`. Inspect the new methods and models in every SDK. Check paths, query encoding, optional bodies, headers and return types.
5. Add a mock scenario for new wire behavior. Run `make check-generated` and `make test`. Include the generated changes in the pull request.

Changing an existing operation ID can rename methods in every client. Explain any migration in the pull request and affected guides.

## Change shared behavior

Edit [spec/behavior.json](spec/behavior.json) for retry limits, polling intervals, response limits, recognized review states, check lifecycles and MCP settings. The runtimes implement the control flow that uses these values.

- **Review outcomes.** Add a synthetic review and expected gaps to [review-outcomes.json](conformance/fixtures/review-outcomes.json). Include assessment identity, reason codes, evidence and unresolved check details. For example, a completed review with a missing receipt should yield `INCOMPLETE` and `CHECK_RECEIPT_ABSENT`.
- **MCP tools.** Update the tool list, the [argument schemas](spec/mcp.json) and the handwritten TypeScript and Python helpers. Append `?` to optional arguments. The generator checks the tool names and emits Go, Rust and C# argument records. Check argument names, organization targeting, protocol initialization, refusals and the absence of tool retries.
- **Transport.** Exercise retries, deadlines, redaction and redirect handling against the mock. Include a failure case as well as a successful response.

Run `make generate` after changing shared policy or fixtures. It refreshes the packaged copies used by the Python and TypeScript tests.

## Work on the generator

[generate.py](generator/generate.py) stages output in a temporary directory, formats it and replaces changed files after generation succeeds. [contract.py](generator/contract.py) validates the supported OpenAPI shapes and builds typed records and operations.

[schema.py](generator/schema.py) resolves references, enums, unions, inline objects and field presence. Preserve the difference between a missing field and a nullable one. Add a small regression case for unsupported shapes so generation fails clearly. [exports.py](generator/exports.py) derives CSV cell types from the export variants.

Review the generated [type coverage report](TYPE_COVERAGE.md) with the source diff. `make check-generated` checks both the SDKs and report. `make test` runs the [consumer compiler checks](conformance/typecheck.py) after building. Add negative examples under [conformance/types](conformance/types) and check the intended diagnostic. For runtime changes, test omitted, null, false and empty values where allowed.

For language-specific rendering, edit the [Go](generator/emitters/go.py), [C#](generator/emitters/csharp.py) or [Rust](generator/emitters/rust.py) emitter. For TypeScript and Python, follow [distributions.py](generator/distributions.py) to the [TypeScript generator](sdks/typescript/generate.mjs), [Python generator](sdks/python/scripts/generate.py) and [Python templates](sdks/python/templates).

Keep wire names separate from language identifiers. Test reserved words, duplicate names, optional fields and unsupported shapes in [test_generator.py](generator/test_generator.py). Preserve deterministic ordering and avoid unrelated formatting changes.

```sh
python3 -m unittest discover -s generator
python3 generator/generate.py --native-only
make generate
make check-generated
```

The optional `--native-only` command regenerates Go, C# and Rust. The final check covers all five targets and reports drift without rewriting SDK files.

## Test against the local mock

[conformance/run.py](conformance/run.py) starts a fresh local server per client, supplies a synthetic token and checks the ordered request trace. The normal SDK default is the hosted service. Keep standalone mock tests explicitly pointed at loopback.

For a new scenario, add the expected request to the trace, validate the method, URL, headers and body in the handler, then assert the result in each affected adapter.

[TypeScript adapter](conformance/typescript.mjs) · [Python adapter](conformance/python_client.py) · [Go tests](sdks/go/client_test.go) · [C# adapter](conformance/csharp/Program.cs) · [Rust tests](sdks/rust/tests/client.rs)

Run a subset while developing. Build TypeScript first if its source changed. Direct C# runs need `dotnet` on your shell's PATH.

```sh
(cd sdks/typescript && npm run build)
python3 conformance/run.py typescript python
python3 conformance/run.py go csharp rust
```

The [TypeScript tests](sdks/typescript/tests) and [Python tests](sdks/python/tests) also cover language-specific edge cases. The operation coverage check verifies that methods exist. It does not exercise every endpoint over HTTP.

## Add a language

1. Create `sdks/<language>/` with package metadata, license, runtime requirements and a runnable example.
2. Implement an emitter over the shared contract or integrate an existing generator. Register it in [generate.py](generator/generate.py), including its formatter and output paths.
3. Connect generated methods to a native HTTP runtime. Cover authentication, encoding, errors, retries, deadlines, pagination, review outcomes, exports and MCP. Document any missing features.
4. Extend [operation verification](generator/verify.py), add a mock adapter and run the shared outcome fixtures. Check the same failure cases as the existing clients.
5. Update the [Makefile](Makefile), [CI](.github/workflows/ci.yml), [README](README.md) and this guide. Verify a clean build and install the local package in a small consumer project.

## Build and package

| Command | What it checks or produces |
| --- | --- |
| `make build` | TypeScript, Go, Rust and C# builds |
| `make verify` | Generator tests, operation coverage, snapshots, typing, formatting, lint and Go vet |
| `make test` | Build and verification, Python and TypeScript suites, then all five mock adapters |
| `make pack` | npm tarball, Python wheel and source distribution, Go source archive, NuGet package and Rust crate in `artifacts/` |

For dependency changes, update the relevant manifest and lockfile or hashed requirements together. Check the generated diff after generator upgrades. Keep tool versions in CI and setup instructions aligned. CI uploads build artifacts without publishing to registries. Package version changes and registry releases are separate maintainer decisions.

## Pull request checklist

- Explain the problem, affected SDKs and how to reproduce it. Link an issue if available.
- Keep the change focused. Identify intentional language differences and any compatibility impact.
- Include updated examples, regression tests and generated outputs where applicable. Leave credentials, caches and local archives out of the change.
- List the commands you ran and any checks you could not run. For generated changes, confirm `make check-generated` passes. For packaging changes, inspect the archives from `make pack`.
- When reviewing, compare the contract or runtime change with the public API diff and test evidence. Check that unrelated clients retain their existing behavior.

## Source and licensing

The starting distributions are [TypeScript ef4d84a](https://github.com/prooflinedev/sdk-typescript/tree/ef4d84a36163b3144aa2e5debc8b5287f99fc835) and [Python bf7011b](https://github.com/prooflinedev/sdk-python/tree/bf7011b45d79f872a094bcde588af99684d8cd2b). Their contract documents differed only in the version field. The newer TypeScript copy became the canonical contract. The original package licenses and the MIT license for the Python generator templates are included.
