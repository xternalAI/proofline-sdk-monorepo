"""Render .NET request records, JSON models, and async client methods."""

import json
from xml.sax.saxutils import escape

from contract import Contract, Operation, Record, TypeRef, pascal

from . import block, source

TYPES = {
    "integer": "long",
    "number": "double",
    "boolean": "bool",
    "json": "JsonElement",
    "query_map": "Dictionary<string, string>",
}
NAMESPACE = "#nullable enable\nnamespace Proofline;"


def type_name(kind: TypeRef) -> str:
    if kind.item:
        return type_name(kind.item) + "[]"
    return TYPES.get(kind.name, kind.name)


def record(model: Record, *, request=False) -> str:
    properties = []
    for field in model.fields:
        name = pascal(field.name)
        if name == model.name:
            name += "Value"
        kind = type_name(field.type)
        declaration = kind + "?" if field.optional else "required " + kind
        attribute = "" if request else f'[JsonPropertyName("{field.name}")]\n'
        properties.append(f"{attribute}public {declaration} {name} {{ get; init; }}")
    category = "record" if request else "class"
    return block(
        f"public sealed {category} {model.name}",
        properties,
        "\n" if request else "\n\n",
    )


def operation(op: Operation) -> str:
    signature = f"""/// <summary>{escape(op.summary or op.id)}</summary>
public Task<Response<{type_name(op.result)}>> {op.name}Async(
    {op.params.name} p, CancellationToken ct = default)"""
    lines = [f'var request = new Request("{op.method}", "{op.path}");']
    for field in op.params.fields:
        if field.location == "body":
            lines.append("request.Body = p.Body;")
        else:
            lines.append(
                f'request.Add("{field.location}", "{field.wire_name}", p.{pascal(field.name)});'
            )
    lines.append(f"return SendAsync<{type_name(op.result)}>(request, ct);")
    return block(signature, lines)


def tool(name: str) -> str:
    return f'''public Task<ToolResult> {pascal(name)}Async(object args, CancellationToken ct = default) =>
    CallToolAsync("{name}", args, ct);'''


def setting(key: str, value) -> str:
    name = pascal(key)
    if isinstance(value, dict):
        cases = [f'    "{k}" => "{v}",' for k, v in value.items()]
        return "\n".join(
            [
                f"internal static string? {name}(string? status) => status switch",
                "{",
                *cases,
                "    _ => null",
                "};",
            ]
        )
    if isinstance(value, list):
        kind = "int" if key == "retry_statuses" else "string"
        return f"internal static readonly {kind}[] {name} = {json.dumps(value)};"
    kind = "string" if isinstance(value, str) else "int"
    return f"internal const {kind} {name} = {json.dumps(value)};"


def render(api: Contract, policy: dict) -> dict[str, str]:
    client = "public sealed partial class Client"
    return {
        "Models.g.cs": source(
            NAMESPACE,
            "using System.Text.Json;\nusing System.Text.Json.Serialization;",
            *(record(m) for m in api.models),
        ),
        "Parameters.g.cs": source(
            NAMESPACE,
            "using System.Text.Json;",
            *(record(op.params, request=True) for op in api.operations),
        ),
        "Api.g.cs": source(
            NAMESPACE,
            "using System.Text.Json;",
            block(client, map(operation, api.operations), "\n\n"),
        ),
        "Tools.g.cs": source(NAMESPACE, block(client, map(tool, policy["tools"]), "\n\n")),
        "Policy.g.cs": source(
            NAMESPACE,
            block(
                "internal static class Policy",
                (setting(k, v) for k, v in policy.items() if k != "tools"),
            ),
        ),
    }
