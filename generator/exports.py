"""Derive CSV cell conversions and export row shapes from the wire models."""

from contract import Contract


def export_policy(api: Contract) -> dict:
    records = {model.name: model for model in api.models}
    rows = next(union for union in api.unions if union.name == "ExportRow")
    kinds = {}
    nullable = set()
    required = {}
    for variant in rows.variants:
        model = records[variant.type.name]
        required[model.name] = list(variant.required)
        for field in model.fields:
            kind = field.type.name
            if kind in api.enums:
                kind = "string"
            elif kind in records:
                kind = "object"
            if kind not in {"integer", "array", "object", "string"}:
                raise ValueError(f"Unknown export column type {kind}")
            if kinds.setdefault(field.name, kind) != kind:
                raise ValueError(f"Inconsistent export column {field.name}")
            if field.nullable:
                nullable.add(field.name)
    return {
        "export_json": sorted(key for key, kind in kinds.items() if kind != "string"),
        "export_nullable": sorted(nullable),
        "export_required": required,
        "export_kinds": kinds,
    }
