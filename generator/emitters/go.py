"""Render Go models, request builders, and client policy."""

import json

from contract import Contract, Operation, Record, TypeRef, pascal

from . import source

TYPES = {
    "integer": "int64",
    "number": "float64",
    "boolean": "bool",
    "json": "json.RawMessage",
    "query_map": "map[string]string",
}


def type_name(kind: TypeRef) -> str:
    if kind.item:
        return "[]" + type_name(kind.item)
    return TYPES.get(kind.name, kind.name)


def record(model: Record) -> str:
    lines = []
    for field in model.fields:
        kind = type_name(field.type)
        if field.optional and not field.type.item and field.type.name != "json":
            kind = "*" + kind
        tag = ' `json:"' + field.name + ',omitzero"`' if field.location == "model" else ""
        lines.append(f"{pascal(field.name)} {kind}{tag}")
    return f"type {model.name} struct {{\n" + "\n".join(lines) + "\n}"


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


def tool(name: str) -> str:
    return f'''func (c *Client) {pascal(name)}(ctx context.Context, args map[string]any) (ToolResult, error) {{
    return c.CallTool(ctx, "{name}", args)
}}'''


def setting(key: str, value) -> str:
    if isinstance(value, dict):
        return f"var {key} = map[string]string" + json.dumps(value)
    if isinstance(value, list):
        kind = "int" if key == "retry_statuses" else "string"
        return f"var {key} = []{kind}{{" + ", ".join(map(json.dumps, value)) + "}"
    return f"const {key} = {json.dumps(value)}"


def render(api: Contract, policy: dict) -> dict[str, str]:
    methods = [operation(op) for op in api.operations]
    objects = [record(m) for m in api.models]
    params = [record(op.params) for op in api.operations]

    def file(parts: list[str], context=False) -> str:
        imports = ['"context"'] if context else []
        if any("json.RawMessage" in part for part in parts):
            imports.append('"encoding/json"')
        return source(
            "package proofline",
            "import (\n" + "\n".join(imports) + "\n)" if imports else "",
            *parts,
        )

    return {
        "models.gen.go": file(objects),
        "parameters.gen.go": file(params),
        "api.gen.go": file(methods, True),
        "policy.gen.go": file([setting(k, v) for k, v in policy.items() if k != "tools"]),
        "tools.gen.go": file([tool(name) for name in policy["tools"]], True),
    }
