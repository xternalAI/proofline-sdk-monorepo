"""Parse the supported Proofline OpenAPI subset before emitting any source."""

import re
from dataclasses import dataclass

HTTP_METHODS = {"get", "put", "post", "delete", "patch", "options", "head", "trace"}


def pascal(name: str) -> str:
    words = re.split("[^a-zA-Z0-9]+", name)
    return "".join(word[0].upper() + word[1:] for word in words if word)


@dataclass(frozen=True)
class TypeRef:
    name: str
    item: "TypeRef | None" = None


@dataclass(frozen=True)
class Field:
    name: str
    type: TypeRef
    optional: bool = True
    location: str = "model"
    wire_name: str = ""


@dataclass(frozen=True)
class Record:
    name: str
    fields: tuple[Field, ...]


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


def resolve(schema: dict, schemas: dict) -> TypeRef:
    """Keep unknown enum values as strings and mixed unions as lossless JSON."""
    if "$ref" in schema:
        ref = schema["$ref"]
        name = ref.removeprefix("#/components/schemas/")
        if name == ref or name not in schemas:
            raise ValueError(f"Unresolved schema reference {ref}")
        target = schemas[name]
        if target.get("properties"):
            return TypeRef(name)
        if target.get("type") == "string" or (
            target.get("oneOf") and all(v.get("type") == "string" for v in target["oneOf"])
        ):
            return TypeRef("string")
        return TypeRef("json")

    if len(schema.get("allOf", [])) == 1:
        return resolve(schema["allOf"][0], schemas)
    choices = [v for v in schema.get("anyOf", []) if v.get("type") != "null"]
    if len(choices) == 1:
        return resolve(choices[0], schemas)

    kind = schema.get("type")
    if isinstance(kind, list):
        kinds = [v for v in kind if v != "null"]
        kind = kinds[0] if len(kinds) == 1 else None
    if kind == "array":
        return TypeRef("array", resolve(schema.get("items", {}), schemas))
    if kind in ("integer", "number", "boolean", "string"):
        return TypeRef(kind)
    return TypeRef("json")


def json_type(content: dict, schemas: dict, operation: str) -> TypeRef:
    if set(content) != {"application/json"} or "$ref" not in content["application/json"].get(
        "schema", {}
    ):
        raise ValueError(f"{operation} requires a named JSON schema")
    return resolve(content["application/json"]["schema"], schemas)


def parameters(op: dict, path: str, schemas: dict) -> Record:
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
        kind = resolve(schema, schemas)
        if (
            location == "query"
            and schema.get("type") == "object"
            and isinstance(schema.get("additionalProperties"), dict)
            and schema["additionalProperties"].get("type") == "string"
        ):
            kind = TypeRef("query_map")
        if kind.name not in ("string", "integer", "boolean", "number", "query_map"):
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
    schemas = document["components"]["schemas"]
    models = []
    for name, schema in sorted(schemas.items()):
        if schema.get("properties"):
            fields = tuple(
                Field(key, resolve(value, schemas)) for key, value in schema["properties"].items()
            )
            if len({pascal(f.name) for f in fields}) != len(fields):
                raise ValueError(f"Ambiguous field names in {name}")
            models.append(Record(name, fields))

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
    return Contract(tuple(models), tuple(sorted(operations, key=lambda op: op.id)))
