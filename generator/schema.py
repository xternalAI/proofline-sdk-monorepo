"""Language-neutral model types. Presence and nullability are independent."""

import re
from dataclasses import dataclass


def pascal(name: str) -> str:
    words = re.split("[^a-zA-Z0-9]+", name)
    return "".join(word[0].upper() + word[1:] for word in words if word)


def variant_name(value: str) -> str:
    return pascal(value.split(":")[-1].lower())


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
    nullable: bool = False


@dataclass(frozen=True)
class Record:
    name: str
    fields: tuple[Field, ...]
    constants: tuple[tuple[str, str | int | bool], ...] = ()
    extra: bool = False


@dataclass(frozen=True)
class Variant:
    name: str
    type: TypeRef
    # Match a literal discriminator, or require these keys for an untagged object.
    tag: tuple[str, str] | None = None
    required: tuple[str, ...] = ()


@dataclass(frozen=True)
class Union:
    name: str
    variants: tuple[Variant, ...]


def nullable(schema: dict) -> bool:
    return "null" in (schema.get("type") or []) or any(
        item.get("type") == "null" for item in schema.get("anyOf", [])
    )


class Schemas:
    def __init__(self, definitions: dict):
        self.definitions = definitions
        self.records: dict[str, Record] = {}
        self.enums: dict[str, tuple[str, ...]] = {}
        self.integer_enums: dict[str, tuple[int, ...]] = {}
        self.unions: dict[str, Union] = {}
        self.maps: dict[str, TypeRef] = {}
        for name, schema in sorted(definitions.items()):
            if values := self.strings(schema):
                self.enums[name] = values
            elif "properties" in schema:
                self.record(name, schema)
            elif "oneOf" in schema or "anyOf" in schema:
                if name not in self.unions:
                    self.unions[name] = Union(name, tuple(self.variants(name, schema)))
            elif schema.get("type") == "object":
                self.maps[name] = self.resolve(schema)
            elif schema.get("type") != "string":
                raise ValueError(f"Unsupported named schema {name}")

    def reference(self, schema: dict) -> str:
        ref = schema["$ref"]
        name = ref.removeprefix("#/components/schemas/")
        if name == ref or name not in self.definitions:
            raise ValueError(f"Unresolved schema reference {ref}")
        return name

    def strings(self, schema: dict) -> tuple[str, ...]:
        """Collect string enums, including unions of literal sets."""
        if "$ref" in schema:
            return self.strings(self.definitions[self.reference(schema)])
        if isinstance(schema.get("const"), str):
            return (schema["const"],)
        if "enum" in schema and all(isinstance(v, str) for v in schema["enum"]):
            return tuple(schema["enum"])
        choices = schema.get("oneOf", schema.get("anyOf", []))
        groups = [self.strings(choice) for choice in choices]
        if groups and all(groups):
            return tuple(dict.fromkeys(v for group in groups for v in group))
        return ()

    def resolve(self, schema: dict, context: str = "") -> TypeRef:
        if "$ref" in schema:
            return TypeRef(self.reference(schema))
        if "allOf" in schema:
            if len(schema["allOf"]) != 1:
                raise ValueError(f"Unsupported allOf intersection at {context}")
            return self.resolve(schema["allOf"][0], context)
        if "anyOf" in schema or "oneOf" in schema:
            choices = [
                v for v in schema.get("anyOf", schema.get("oneOf", [])) if v.get("type") != "null"
            ]
            if len(choices) == 1:
                return self.resolve(choices[0], context)
            raise ValueError(f"Use a named union for {context}")
        kind = schema.get("type")
        if isinstance(kind, list):
            kinds = [v for v in kind if v != "null"]
            if len(kinds) != 1:
                raise ValueError(f"Unsupported type list at {context}")
            kind = kinds[0]
        if kind == "integer" and "enum" in schema:
            values = tuple(v for v in schema["enum"] if v is not None)
            if not context or not values or not all(type(v) is int and v >= 0 for v in values):
                raise ValueError(f"Unsupported numeric enum at {context}")
            self.integer_enums[context] = values
            return TypeRef(context)
        if kind == "array":
            return TypeRef("array", self.resolve(schema.get("items", {}), context + "Item"))
        if "properties" in schema:
            self.record(context, schema)
            return TypeRef(context)
        if kind == "object":
            values = schema.get("additionalProperties", True)
            return TypeRef(
                "map", self.resolve(values) if isinstance(values, dict) else TypeRef("json")
            )
        if kind in ("integer", "number", "boolean", "string"):
            return TypeRef(kind)
        if kind is not None:
            raise ValueError(f"Unsupported type {kind} at {context}")
        return TypeRef("json")

    def record(self, name: str, schema: dict) -> Record:
        fields = []
        constants = []
        for key, value in schema["properties"].items():
            if "const" in value:
                constants.append((key, value["const"]))
                continue
            fields.append(
                Field(
                    key,
                    self.resolve(value, name + pascal(key)),
                    key not in schema.get("required", []),
                    nullable=nullable(value),
                )
            )
        if len({pascal(k) for k in schema["properties"]}) != len(schema["properties"]):
            raise ValueError(f"Ambiguous field names in {name}")
        model = Record(
            name, tuple(fields), tuple(constants), schema.get("additionalProperties") is True
        )
        if name in self.records:
            raise ValueError(f"Duplicate model {name}")
        self.records[name] = model
        return model

    def variants(self, name: str, schema: dict):
        for choice in schema.get("oneOf", schema.get("anyOf", [])):
            if "$ref" in choice:
                target = self.reference(choice)
                variant = self.definitions[target]
                if "oneOf" in variant or "anyOf" in variant:
                    # Flatten nested problem unions to their wire-level cases.
                    if target not in self.unions:
                        self.unions[target] = Union(target, tuple(self.variants(target, variant)))
                    yield from self.unions[target].variants
                    continue
            elif choice.get("type") == "array":
                ref = self.resolve(choice)
                target = ref.item.name
                yield Variant(
                    target + "List", ref, required=tuple(self.definitions[target]["required"])
                )
                continue
            else:
                variant = choice
                target = None
            props = variant["properties"]
            tag = next(
                ((k, v["const"]) for k, v in props.items() if isinstance(v.get("const"), str)), None
            )
            required = tuple(variant["required"])
            label = variant_name(tag[1]) if tag else pascal(required[0])
            if not target:
                target = name + label
                self.record(target, variant)
            yield Variant(
                label if tag or target == name + label else target, TypeRef(target), tag, required
            )


def tool_records(tools: dict) -> dict[str, Record]:
    def field(key, annotation):
        kind = annotation.rstrip("?")
        if kind not in {"string", "integer", "boolean", "string[]"}:
            raise ValueError(f"Unsupported MCP argument {key} of type {kind}")
        ref = TypeRef("array", TypeRef("string")) if kind == "string[]" else TypeRef(kind)
        return Field(key, ref, annotation.endswith("?"))

    return {
        name: Record(pascal(name) + "Args", tuple(field(k, v) for k, v in args.items()))
        for name, args in tools.items()
    }
