"""Render .NET request records, JSON models, and async client methods."""

import json
from xml.sax.saxutils import escape

from contract import Contract, Operation, Record, TypeRef, pascal
from schema import Union, variant_name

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
    if kind.name == "map":
        return f"Dictionary<string, {type_name(kind.item)}>"
    if kind.item:
        return type_name(kind.item) + "[]"
    return TYPES.get(kind.name, kind.name)


def record(model: Record, *, request=False, enums=()) -> str:
    properties = []
    for field in model.fields:
        name = pascal(field.name)
        if name == model.name:
            name += "Value"
        kind = type_name(field.type)
        attrs = [] if request else [f'[JsonPropertyName("{field.name}")]']
        if field.nullable and field.optional:
            is_value_type = kind in {"long", "bool", "double", "JsonElement"} or kind in enums
            converter_type = kind + "?" if is_value_type else kind
            attrs.extend(
                [
                    "[JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]",
                    f"[JsonConverter(typeof(OptionalConverter<{converter_type}>))]",
                ]
            )
            declaration = f"Optional<{kind}?>"
        elif field.optional:
            declaration = kind + "?"
            if not request:
                attrs.append("[JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]")
        else:
            declaration = "required " + kind + ("?" if field.nullable else "")
            if field.nullable:
                attrs.append("[JsonIgnore(Condition = JsonIgnoreCondition.Never)]")
        properties.append("\n".join([*attrs, f"public {declaration} {name} {{ get; init; }}"]))
    for key, value in model.constants:
        kind = "string" if isinstance(value, str) else "bool" if value is True else "int"
        required = "required " if value is True else ""
        literal = json.dumps(value)
        properties.append(
            f'[JsonPropertyName("{key}")]\npublic {required}{kind} {pascal(key)} {{ get => {literal}; init {{ if (value != {literal}) throw new JsonException(); }} }}'
        )
    if model.extra:
        properties.append(
            "[JsonExtensionData]\npublic Dictionary<string, JsonElement>? Extra { get; init; }"
        )
    category = "record" if request else "class"
    return block(f"public sealed {category} {model.name}", properties, "\n" if request else "\n\n")


def enumeration(name: str, values: tuple[str, ...]) -> str:
    members = [
        f"public static readonly {name} {variant_name(v)} = new({json.dumps(v)});" for v in values
    ]
    return block(
        f"""[JsonConverter(typeof(WireStringConverter<{name}>))]
public readonly record struct {name} : IWireString<{name}>""",
        [
            "public string WireValue { get; }",
            f"private {name}(string value) => WireValue = value;",
            f"public static {name} FromWire(string value) => new(value);",
            "public override string ToString() => WireValue;",
            *members,
        ],
    )


def integer_enum(name: str, values: tuple[int, ...]) -> str:
    return block(f"public enum {name} : long", [f"Value{v} = {v}," for v in values])


def union(model: Union) -> str:
    name = model.name
    members = [f"private {name}() {{ }}"]
    cases = []
    payload = []
    for v in model.variants:
        kind = type_name(v.type)
        members.append(f"public {kind}? {v.name} {{ get; private init; }}")
        members.append(
            f"public static implicit operator {name}({kind} value) => new() {{ {v.name} = value }};"
        )
        if v.tag:
            key, val = v.tag
            condition = f'element.TryGetProperty("{key}", out var tag{v.name}) && tag{v.name}.GetString() == "{val}"'
        else:
            keys = ", ".join(map(json.dumps, v.required))
            condition = f"Has(element, {keys})"
        cases.append(
            f"if ({condition})\n    return element.Deserialize<{kind}>(options) ?? throw new JsonException();"
        )
        payload.append(f"if (value.{v.name} != null) return value.{v.name};")
    invalid = f'throw new JsonException("Invalid {name}");'
    converter = block(
        "private sealed class Converter : ChoiceConverter<" + name + ">",
        [
            block(
                f"protected override {name} Decode(JsonElement element, JsonSerializerOptions options)",
                [*cases, invalid],
            ),
            block(f"protected override object Payload({name} value)", [*payload, invalid]),
        ],
        "\n\n",
    )
    return block(
        f"[JsonConverter(typeof({name}.Converter))]\npublic sealed class {name}",
        [*members, converter],
        "\n\n",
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


def tool(name: str, args: Record) -> str:
    return f"""public Task<ToolResult> {pascal(name)}Async({args.name} args, CancellationToken ct = default) =>
    CallToolAsync("{name}", args, ct);"""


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


def render(api: Contract, policy: dict, tools: dict[str, Record]) -> dict[str, str]:
    enums = api.enums.keys() | api.integer_enums.keys()
    client = "public sealed partial class Client"
    return {
        "Enums.g.cs": source(
            NAMESPACE,
            "using System.Text.Json.Serialization;",
            *(enumeration(n, v) for n, v in api.enums.items()),
            *(integer_enum(n, v) for n, v in api.integer_enums.items()),
        ),
        "Unions.g.cs": source(
            NAMESPACE,
            "using System.Text.Json;\nusing System.Text.Json.Serialization;",
            *(union(u) for u in api.unions),
        ),
        "Models.g.cs": source(
            NAMESPACE,
            "using System.Text.Json;\nusing System.Text.Json.Serialization;",
            *(f"public sealed class {n} : {type_name(t)} {{ }}" for n, t in api.maps.items()),
            *(record(m, enums=enums) for m in api.models),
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
        "Tools.g.cs": source(
            NAMESPACE,
            "using System.Text.Json.Serialization;",
            *(record(m) for m in tools.values()),
            block(client, (tool(n, m) for n, m in tools.items()), "\n\n"),
        ),
        "Policy.g.cs": source(
            NAMESPACE,
            block(
                "internal static class Policy",
                (setting(k, v) for k, v in policy.items() if k != "tools"),
            ),
        ),
    }
