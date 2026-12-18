"""Render Go models, request builders, and client policy."""

import json

from contract import Contract, Operation, Record, TypeRef, pascal
from schema import Union, variant_name

from . import source

TYPES = {
    "integer": "int64",
    "number": "float64",
    "boolean": "bool",
    "json": "json.RawMessage",
    "query_map": "map[string]string",
}


def type_name(kind: TypeRef) -> str:
    if kind.name == "map":
        return "map[string]" + type_name(kind.item)
    if kind.item:
        return "[]" + type_name(kind.item)
    return TYPES.get(kind.name, kind.name)


def record(model: Record, *, request=False) -> str:
    lines = []
    for field in model.fields:
        kind = type_name(field.type)
        if field.nullable:
            kind = f"Nullable[{kind}]"
        elif field.optional and not field.type.item and field.type.name != "json":
            kind = "*" + kind
        tag = ""
        if not request:
            options = ",omitzero" if field.optional else ""
            nullable = ' nullable:"true"' if field.nullable or field.type.name == "json" else ""
            tag = f' `json:"{field.name}{options}"{nullable}`'
        lines.append(f"{pascal(field.name)} {kind}{tag}")
    if model.extra:
        lines.append('Extra map[string]json.RawMessage `json:"-"`')
    # An acknowledgement must be supplied by the caller, never synthesized.
    for key, value in model.constants:
        if value is True:
            lines.append(f'{pascal(key)} bool `json:"{key}"`')
    return f"type {model.name} struct {{\n" + "\n".join(lines) + "\n}"


def codec(model: Record) -> str:
    name = model.name
    constants = "map[string]any" + json.dumps(dict(model.constants)) if model.constants else "nil"
    code = f"""func (value *{name}) UnmarshalJSON(data []byte) error {{
        type wire {name}
        return decodeRecord(data,(*wire)(value),{constants})
    }}"""
    guards = [
        f'if value.{pascal(f.name)} == nil {{ return nil, missingCollection("{f.name}") }}'
        for f in model.fields
        if not f.optional and not f.nullable and f.type.name in {"array", "map"}
    ]
    if model.constants or model.extra or guards:
        encode = (
            f"encodeRecord(wire(value),{constants})"
            if model.constants or model.extra
            else "json.Marshal(wire(value))"
        )
        checks = "\n".join(guards)
        code += f"""
        func (value {name}) MarshalJSON() ([]byte,error) {{
            type wire {name}
            {checks}
            return {encode}
        }}"""
    return code


def enumeration(name: str, values: tuple[str, ...]) -> str:
    lines = [f"{name}{variant_name(v)} {name} = {json.dumps(v)}" for v in values]
    return f"type {name} string\nconst (\n" + "\n".join(lines) + "\n)"


def integer_enum(name: str, values: tuple[int, ...]) -> str:
    lines = [f"{name}Value{v} {name} = {v}" for v in values]
    return f"type {name} int64\nconst (\n" + "\n".join(lines) + "\n)"


def union(model: Union) -> str:
    name = model.name
    fields = [f"{v.name} *{type_name(v.type)}" for v in model.variants]
    choices = ", ".join(f"value.{v.name}" for v in model.variants)
    conditions = " || ".join(f"decodeChoice(data,&result.{v.name})" for v in model.variants)
    return "\n".join(
        [
            f"// {name} holds exactly one of the following alternatives.",
            f"type {name} struct {{",
            *fields,
            "}",
            f"""func (value {name}) MarshalJSON() ([]byte,error) {{
            return encodeChoice({choices})
        }}
        func (value *{name}) UnmarshalJSON(data []byte) error {{
            var result {name}
            if {conditions} {{
                *value=result
                return nil
            }}
            return invalid
        }}""",
        ]
    )


def operation(op: Operation) -> str:
    result = type_name(op.result)
    lines = [
        f"// {op.name} sends {op.method} {op.path}.",
        f"func (c *Client) {op.name}(ctx context.Context, params {op.params.name}) (*Response[{result}], error) {{",
        f'request := newRequest("{op.method}", "{op.path}")',
    ]
    for field in op.params.fields:
        if field.location == "body":
            lines.append("request.body = params.Body")
        else:
            lines.append(
                f'request.add("{field.location}", "{field.wire_name}", params.{pascal(field.name)})'
            )
    lines.extend([f"return send[{result}](ctx, c, request)", "}"])
    return "\n".join(lines)


def tool(name: str, args: Record) -> str:
    return f"""func (c *Client) {pascal(name)}(ctx context.Context, args {args.name}) (ToolResult,error) {{
        return c.callTool(ctx,"{name}",args)
    }}"""


def setting(key: str, value) -> str:
    if isinstance(value, dict):
        return f"var {key} = map[string]string" + json.dumps(value)
    if isinstance(value, list):
        kind = "int" if key == "retry_statuses" else "string"
        return f"var {key} = []{kind}{{" + ", ".join(map(json.dumps, value)) + "}"
    return f"const {key} = {json.dumps(value)}"


def render(api: Contract, policy: dict, tools: dict[str, Record]) -> dict[str, str]:
    methods = [operation(op) for op in api.operations]
    objects = [record(m) for m in api.models]
    params = [record(op.params, request=True) for op in api.operations]

    def file(parts: list[str], context=False) -> str:
        imports = ['"context"'] if context else []
        if any("json." in part for part in parts):
            imports.append('"encoding/json"')
        return source(
            "package proofline",
            "import (\n" + "\n".join(imports) + "\n)" if imports else "",
            *parts,
        )

    return {
        "models.gen.go": file(
            [*(f"type {n} {type_name(t)}" for n, t in api.maps.items()), *objects]
        ),
        "enums.gen.go": file(
            [
                *(enumeration(n, v) for n, v in api.enums.items()),
                *(integer_enum(n, v) for n, v in api.integer_enums.items()),
            ]
        ),
        "unions.gen.go": file([union(u) for u in api.unions]),
        "codecs.gen.go": file([codec(m) for m in api.models]),
        "parameters.gen.go": file(params),
        "api.gen.go": file(methods, True),
        "policy.gen.go": file([setting(k, v) for k, v in policy.items() if k != "tools"]),
        "tools.gen.go": file(
            [*(record(m) for m in tools.values()), *(tool(n, m) for n, m in tools.items())], True
        ),
    }
