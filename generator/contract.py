"""Parse the supported Proofline OpenAPI subset before emitting any source."""

import re
from dataclasses import dataclass

from schema import Field, Record, Schemas, TypeRef, Union, pascal

HTTP_METHODS = {"get", "put", "post", "delete", "patch", "options", "head", "trace"}


@dataclass(frozen=True)
class Operation:
    id: str
    method: str
    path: str
    summary: str
    params: Record
    result: TypeRef

    @property
    def name(self) -> str:
        return pascal(self.id)


@dataclass(frozen=True)
class Contract:
    models: tuple[Record, ...]
    operations: tuple[Operation, ...]

    enums: dict[str, tuple[str, ...]]
    integer_enums: dict[str, tuple[int, ...]]
    unions: tuple[Union, ...]
    maps: dict[str, TypeRef]


def json_type(content: dict, schemas: Schemas, operation: str) -> TypeRef:
    if set(content) != {"application/json"} or "$ref" not in content["application/json"].get(
        "schema", {}
    ):
        raise ValueError(f"{operation} requires a named JSON schema")
    return schemas.resolve(content["application/json"]["schema"])


def parameters(op: dict, path: str, schemas: Schemas) -> Record:
    fields = []
    used = set()
    wire_keys = set()
    placeholders = set(re.findall(r"{([^}]+)}", path))
    for param in op.get("parameters", []):
        name, location = param["name"], param["in"]
        if location not in ("path", "query", "header"):
            raise ValueError(f"Unsupported {location} parameter {name}")
        wire_key = (location, name.lower() if location == "header" else name)
        if wire_key in wire_keys:
            raise ValueError(f"Duplicate parameter {name} on {path}")
        wire_keys.add(wire_key)
        if location == "path":
            if name not in placeholders or not param.get("required"):
                raise ValueError(f"Invalid path parameter {name} on {path}")
            placeholders.remove(name)
        schema = param["schema"]
        kind = schemas.resolve(schema)
        if (
            location == "query"
            and schema.get("type") == "object"
            and isinstance(schema.get("additionalProperties"), dict)
            and schema["additionalProperties"].get("type") == "string"
        ):
            kind = TypeRef("query_map")
        if kind.name not in schemas.enums and kind.name not in (
            "string",
            "integer",
            "boolean",
            "number",
            "query_map",
        ):
            raise ValueError(f"Unsupported {location} parameter type on {path}: {name}")

        # The PR list has both a path repository and a repository filter.
        member = name if pascal(name) not in used else f"{location}_{name}"
        if pascal(member) in used:
            raise ValueError(f"Duplicate parameter {name} on {path}")
        used.add(pascal(member))
        fields.append(Field(member, kind, not param.get("required"), location, name))

    if placeholders:
        raise ValueError(f"Missing path parameters on {path}: {sorted(placeholders)}")
    if "requestBody" in op:
        body = op["requestBody"]
        if "Body" in used:
            raise ValueError(f"Conflicting body parameter on {path}")
        fields.append(
            Field(
                "body",
                json_type(body["content"], schemas, op["operationId"]),
                not body.get("required"),
                "body",
            )
        )
    return Record(pascal(op["operationId"]) + "Params", tuple(fields))


def parse(document: dict) -> Contract:
    schemas = Schemas(document["components"]["schemas"])
    operations = []
    names = set()
    for path, methods in sorted(document["paths"].items()):
        if "parameters" in methods:
            raise ValueError(f"Move path-level parameters to operations on {path}")
        for method, op in sorted(methods.items()):
            if method not in HTTP_METHODS:
                continue
            ident = op.get("operationId", "")
            if not re.fullmatch("[a-z][a-z0-9_]*", ident) or pascal(ident) in names:
                raise ValueError(f"Invalid or duplicate operationId {ident!r} on {path}")
            names.add(pascal(ident))
            responses = [r for k, r in op["responses"].items() if k.startswith("2")]
            if not responses or any(
                r.get("content") != responses[0].get("content") for r in responses
            ):
                raise ValueError(f"Expected one success response shape for {ident}")
            content = responses[0].get("content", {})
            if ident == "export_reviews":
                if set(content) != {"text/csv", "application/x-ndjson"}:
                    raise ValueError("Unexpected export media types")
                result = TypeRef("ExportPage")
            else:
                result = json_type(content, schemas, ident)
            summary = " ".join(op.get("summary", "").split())
            operations.append(
                Operation(
                    ident,
                    method.upper(),
                    path,
                    summary,
                    parameters(op, path, schemas),
                    result,
                )
            )
    if not operations:
        raise ValueError("No API operations found")
    return Contract(
        tuple(schemas.records.values()),
        tuple(sorted(operations, key=lambda op: op.id)),
        schemas.enums,
        schemas.integer_enums,
        tuple(schemas.unions.values()),
        schemas.maps,
    )
