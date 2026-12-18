import type { components, ExportPage } from "../../sdks/typescript/dist/index.js";

type Models = components["schemas"];
const valid: Models["RunNowRequest"] = { mode: "FULL" };
// @ts-expect-error Unknown enum value.
const mode: Models["RunNowRequest"] = { mode: "TYPO" };
// @ts-expect-error Missing tested_sha.
const upload: Models["CoverageUploadRequest"] = { reports: [] };
// @ts-expect-error An omitted enabled is different from null.
const change: Models["NotificationChoiceChange"] = { kind: "ANSWER_READY", channel: "EMAIL" };
declare const page: ExportPage;
const version: number = page.typedRows()[0].dataset_version;
// @ts-expect-error An export must not silently become any.
const wrong: string = page.typedRows()[0].dataset_version;
