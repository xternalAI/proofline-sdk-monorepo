"""Small contracts cover changes that should never silently break an SDK."""

import copy
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import generate
from contract import TypeRef, parse
from emitters import csharp, go, rust


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.document = json.loads(generate.SPEC.read_text())
        self.api = parse(self.document)
        self.operations = {op.id: op for op in self.api.operations}

    def test_order_does_not_depend_on_path_order(self):
        self.document["paths"] = dict(reversed(self.document["paths"].items()))
        self.assertEqual(self.api, parse(self.document))

    def test_duplicate_operation_rejected(self):
        self.document["paths"]["/duplicate"] = copy.deepcopy(
            next(iter(self.document["paths"].values()))
        )
        with self.assertRaisesRegex(ValueError, "duplicate operationId"):
            parse(self.document)

    def test_missing_operation_id_rejected(self):
        del self.document["paths"][self.operations["get_review"].path]["get"]["operationId"]
        with self.assertRaisesRegex(ValueError, "operationId"):
            parse(self.document)

    def test_distinct_path_and_query_names(self):
        fields = self.operations["list_pull_request_reviews"].params.fields
        self.assertEqual(
            [(f.location, f.name) for f in fields if f.wire_name == "repository"],
            [("path", "repository"), ("query", "query_repository")],
        )

    def test_duplicate_wire_parameter_rejected(self):
        params = self.document["paths"][self.operations["list_reviews"].path]["get"]["parameters"]
        params.append(params[0])
        with self.assertRaisesRegex(ValueError, "Duplicate parameter"):
            parse(self.document)

    def test_response_shape_must_match_across_success_codes(self):
        op = self.operations["upload_coverage_reports"]
        self.assertEqual(op.result, TypeRef("CoverageUploadResponse"))
        self.document["paths"][op.path]["post"]["responses"]["201"]["content"] = {}
        with self.assertRaisesRegex(ValueError, "success response shape"):
            parse(self.document)

    def test_named_body_optionality(self):
        self.assertTrue(self.operations["request_review"].params.fields[-1].optional)
        self.assertFalse(self.operations["patch_config"].params.fields[-1].optional)

    def test_unknown_reference_rejected(self):
        del self.document["components"]["schemas"]["CustomerReviewDetail"]
        with self.assertRaisesRegex(ValueError, "Unresolved schema"):
            parse(self.document)

    def test_language_names_do_not_change_wire_names(self):
        self.assertEqual(rust.identifier("type"), "type_")
        model = next(m for m in self.api.models if m.name == "UntrustedText")
        self.assertIn("UntrustedTextValue", csharp.record(model))
        self.assertIn('JsonPropertyName("untrusted_text")', csharp.record(model))
        self.assertIn('json:"untrusted_text"', go.record(model))

    def test_nullability_is_independent_of_presence(self):
        models = {model.name: {f.name: f for f in model.fields} for model in self.api.models}
        enabled = models["NotificationChoiceChange"]["enabled"]
        self.assertTrue(enabled.nullable)
        self.assertFalse(enabled.optional)
        unset = models["ConfigurationPatch"]["unset"]
        self.assertTrue(unset.nullable)
        self.assertTrue(unset.optional)
        interval = models["AuditCadenceCreate"]["interval_minutes"]
        self.assertEqual(self.api.integer_enums[interval.type.name], (15, 60))

    def test_intersection_cannot_fall_back_to_json(self):
        schema = self.document["components"]["schemas"]["NotificationChoiceChange"]
        schema["properties"]["enabled"] = {"allOf": [{"type": "boolean"}, {"const": True}]}
        with self.assertRaisesRegex(ValueError, "Unsupported allOf"):
            parse(self.document)

    def test_check_does_not_overwrite_drift(self):
        with TemporaryDirectory() as work:
            stage = Path(work) / "stage"
            sdk = Path(work) / "sdks"
            stage.mkdir()
            sdk.mkdir()
            path = Path("example.go")
            (stage / path).write_text("new")
            (sdk / path).write_text("old")
            with patch.object(generate, "SDK", sdk):
                with self.assertRaisesRegex(SystemExit, "example.go"):
                    generate.synchronize(stage, [path], check=True)
            self.assertEqual((sdk / path).read_text(), "old")
