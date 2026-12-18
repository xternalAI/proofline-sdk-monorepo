import assert from "node:assert/strict";
import { ProoflineClient } from "../sdks/typescript/dist/index.js";

assert.match(process.env.PROOFLINE_BASE_URL ?? "", /^http:\/\/127\.0\.0\.1:/);
const c = new ProoflineClient();
const org_id = "00000000-0000-4000-8000-000000000001";
const repo_id = "00000000-0000-4000-8000-000000000002";
const review_id = "00000000-0000-4000-8000-000000000003";
const path = { org_id };
let count = 0;
for await (const _ of c.iterReviews({ path, query: { search: "a+b & c" } }))
	count++;
assert.equal(count, 2);
assert.equal(
	(await c.waitForReview(org_id, review_id, { timeoutMs: 2000 })).status,
	"COMPLETED",
);
const missing = await c.waitForReview(org_id, review_id, { timeoutMs: 2000 });
assert.equal(missing.status, "INCOMPLETE");
assert.deepEqual(missing.gaps[0].reasonCodes, ["CHECK_RECEIPT_ABSENT"]);
await c.listPullRequestReviews({
	path: { org_id, repository: "acme/app", pull_request_number: 7 },
	query: { repository: "other" },
});
for (const format of ["csv", "ndjson"]) {
	const result = await c.exportReviews({
		path: { org_id, dataset: "reviews" },
		query: { format, from: "2026-01-01T00:00:00Z", to: "2026-01-02T00:00:00Z" },
	});
	assert.equal(result.rows[0].value, "a,b");
    assert.equal(result.typedRows()[0].pull_request_number, 7);
}
assert.equal((await c.mcp.listOrganizations()).content[0].text, "ok");
await assert.rejects(
	c.requestReview({ path: { org_id, repo_id, number: 7 } }),
	(e) => e.status === 503 && !e.detail.includes(process.env.PROOFLINE_TOKEN),
);
await assert.rejects(c.listReviews({ path }), (e) => e.status === 302);

const pages = c.iterExportPages({
	path: { org_id, dataset: "reviews" },
	query: {
		format: "ndjson",
		from: "2026-01-01T00:00:00Z",
		to: "2026-01-02T00:00:00Z",
	},
});
assert.equal((await pages.next()).value.rows.length, 0);
await assert.rejects(pages.next(), (e) =>
	e.type.endsWith("invalid-pagination"),
);
