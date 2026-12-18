# Proofline SDKs

[TypeScript](#typescript) · [Python](#python) · [Go](#go) · [C#](#csharp) · [Rust](#rust)

Each example waits for an existing review, prints its status and URL, then shows any reasons the review was incomplete. Choose one language. You only need that SDK.

Set `PROOFLINE_TOKEN` through your shell or secret manager. The token needs `reviews:read` and access to the repository. Supply your organization and review UUIDs in the same shell.

```sh
export PROOFLINE_ORG_ID="your-organization-uuid"
export PROOFLINE_REVIEW_ID="your-review-uuid"
```

The examples default to `https://proofline.sh`. Set `PROOFLINE_BASE_URL` to use another trusted origin. For local dependencies, replace `/path/to/proofline-sdk-universal` with your checkout's absolute path.

## TypeScript

Use Node.js 22+ and install `npm install @proofline/sdk`. Run this in an ES module.

```typescript
import { ProoflineClient } from "@proofline/sdk";

const client = new ProoflineClient();
const result = await client.waitForReview(
  process.env.PROOFLINE_ORG_ID!,
  process.env.PROOFLINE_REVIEW_ID!,
);

console.log(result.status, result.reviewUrl);
for (const gap of result.gaps) {
  console.log(gap.reasonCodes.join(", "));
}
```

[TypeScript guide](sdks/typescript/README.md) · Includes pagination, local coverage files, exports and MCP tools.

## Python

Use Python 3.11+ and install `python -m pip install proofline-sdk`.

```python
import os
from uuid import UUID

from proofline import ProoflineClient

with ProoflineClient(
    base_url=os.getenv("PROOFLINE_BASE_URL", "https://proofline.sh")
) as client:
    result = client.wait_for_review(
        UUID(os.environ["PROOFLINE_ORG_ID"]),
        UUID(os.environ["PROOFLINE_REVIEW_ID"]),
    )

print(result.status, result.review_url)
for gap in result.gaps:
    print(", ".join(gap.reason_codes))
```

[Python guide](sdks/python/README.md) · Includes async clients, commit pinning, exports and MCP tools.

## Go

Use Go 1.24+. In your application's Go module, point the dependency at this checkout.

```sh
go mod edit -replace=github.com/prooflinedev/sdk-go=/path/to/proofline-sdk-universal/sdks/go
go mod edit -require=github.com/prooflinedev/sdk-go@v0.0.0
```

```go
package main

import (
    "context"
    "fmt"
    "log"
    "os"
    "strings"

    "github.com/prooflinedev/sdk-go"
)

func main() {
    client, err := proofline.NewClient("", "")
    if err != nil {
        log.Fatal(err)
    }
    result, err := client.WaitForReview(context.Background(), proofline.GetReviewParams{
        OrgId:    os.Getenv("PROOFLINE_ORG_ID"),
        ReviewId: os.Getenv("PROOFLINE_REVIEW_ID"),
    })
    if err != nil {
        log.Fatal(err)
    }
    fmt.Println(result.Status, result.ReviewURL)
    for _, gap := range result.Gaps {
        fmt.Println(strings.Join(gap.ReasonCodes, ", "))
    }
}
```

[Go guide](sdks/go/README.md) · Includes context deadlines, page callbacks and typed errors.

<a id="csharp"></a>

## C#

In a .NET 10 console project, reference the local C# SDK and put the example in `Program.cs`.

```sh
dotnet add reference /path/to/proofline-sdk-universal/sdks/csharp/Proofline.csproj
```

```csharp
using System;
using Proofline;

using var client = new Client();
var result = await client.WaitForReviewAsync(new GetReviewParams
{
    OrgId = Environment.GetEnvironmentVariable("PROOFLINE_ORG_ID")!,
    ReviewId = Environment.GetEnvironmentVariable("PROOFLINE_REVIEW_ID")!
});

Console.WriteLine($"{result.Status} {result.ReviewUrl}");
foreach (var gap in result.Gaps)
    Console.WriteLine(string.Join(", ", gap.ReasonCodes));
```

[C# guide](sdks/csharp/README.md) · Includes cancellation tokens, async page iteration and response headers.

## Rust

Add the local crate to your Cargo project. The client uses blocking HTTP, so run this example outside an async executor.

```sh
cargo add --path /path/to/proofline-sdk-universal/sdks/rust
```

```rust
use proofline_sdk::{Client, GetReviewParams};
use std::env;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let client = Client::from_env()?;
    let params = GetReviewParams {
        org_id: env::var("PROOFLINE_ORG_ID")?,
        review_id: env::var("PROOFLINE_REVIEW_ID")?,
    };
    let result = client.wait_for_review(params, None)?;

    println!("{} {}", result.status, result.review_url);
    for gap in result.gaps {
        println!("{}", gap.reason_codes.join(", "));
    }
    Ok(())
}
```

[Rust guide](sdks/rust/README.md) · Includes page iterators, response headers and error handling.

## Reading a review outcome

A server response can carry `COMPLETED` even if an assessment has no recorded check receipt. In this case all five wait helpers return `INCOMPLETE`. The original review remains available. The first affected gap identifies the assessment and includes `CHECK_RECEIPT_ABSENT` in its reason codes.

| Information | TypeScript | Python and Rust | Go | C# |
| --- | --- | --- | --- | --- |
| Review link | `reviewUrl` | `review_url` | `ReviewURL` | `ReviewUrl` |
| Diagnostic entries | `gaps` | `gaps` | `Gaps` | `Gaps` |
| Assessment identity | `assessmentId` | `assessment_id` | `AssessmentID` | `AssessmentId` |
| Machine-readable causes | `reasonCodes` | `reason_codes` | `ReasonCodes` | `ReasonCodes` |

Gaps also carry the assessment status, incompleteness kind, missing release evidence, and unresolved checks with name, outcome, lifecycle, reason and detail. Review-level causes appear once. When a check already explains a cause, it stays on that check. Use reason codes for automation. The optional human-readable reason varies by language. Review-level gaps have no assessment ID, represented by an empty string in TypeScript and a nullable field in the other clients.

## SDK differences

All five clients cover the same REST operations. TypeScript waits up to 20 minutes by default. Python, Go, C# and Rust default to five minutes. Python also supports checking the review against a specific head commit.

Go, C# and Rust expose HTTP status, headers and data on REST responses. Their generated models distinguish required fields, optional fields and explicit nulls. Named enums preserve unfamiliar server values. Use the [type coverage report](TYPE_COVERAGE.md) to see which fields accept arbitrary JSON.

## Migrating to typed models

Go, C# and Rust callers should update struct or object initializers, replace raw union payloads with generated variants and pass the new argument types to named MCP helpers. For example, the following calls list organizations.

| Language | Named MCP call | Explicitly clear a notification choice |
| --- | --- | --- |
| Go | `client.ListOrganizations(ctx, proofline.ListOrganizationsArgs{})` | `Enabled: proofline.Null[bool]()` |
| C# | `await client.ListOrganizationsAsync(new())` | `Enabled = null` |
| Rust | `client.list_organizations(ListOrganizationsArgs {})?` | `enabled: None` |

The notification API requires the `enabled` key. Send false to opt out or null to restore the default. Go permits omitted struct fields at compile time. Its JSON encoder rejects an unset required nullable value, but an omitted ordinary scalar still has its Go zero value.

Export pages retain the original text and raw rows. Use `page.typedRows()` in TypeScript, `page.typed_rows()` in Python and Rust, or `page.TypedRows()` in Go and C# for the five export row variants. These readers convert numeric and JSON-valued CSV columns on demand. An empty nullable CSV cell is interpreted as null. Use the raw rows when that distinction matters.

## Contributing

See the [contribution guide](contribution.md) to report bugs, improve examples, change an SDK, update the generator or add a language.
