"""Render Rust models, blocking client methods and policy constants."""

import json

from contract import Contract, Field, Operation, Record, TypeRef
from schema import Union, pascal, variant_name

from . import source

TYPES = {
    "integer": "i64",
    "boolean": "bool",
    "number": "f64",
    "json": "Value",
    "string": "String",
    "query_map": "std::collections::BTreeMap<String, String>",
}
RESERVED = set(
    """as break const continue crate else enum extern false fn for if impl in let loop match
mod move mut pub ref return self static struct super trait true type unsafe use where while async
await dyn abstract become box do final macro override priv typeof unsized virtual yield try""".split()
)


def identifier(name: str) -> str:
    member = name.lower().replace("-", "_").replace("$", "")
    return member + "_" if member in RESERVED else member


def type_name(kind: TypeRef) -> str:
    if kind.name == "map":
        return f"std::collections::BTreeMap<String, {type_name(kind.item)}>"
    if kind.item:
        return f"Vec<{type_name(kind.item)}>"
    return TYPES.get(kind.name, kind.name)


def record(model: Record, *, request=False) -> str:
    traits = ["Clone", "Debug"]
    if not model.constants and all(
        f.optional or (request and f.type.name in {"string", "integer", "Dataset"})
        for f in model.fields
    ):
        traits.append("Default")
    if not request:
        traits.extend(["Serialize", "Deserialize"])
    lines = [f"#[derive({', '.join(traits)})]", f"pub struct {model.name} {{"]
    for key, _ in model.constants:
        if key != identifier(key):
            lines.append(f'#[serde(rename="{key}")]')
        lines.append(f"pub {identifier(key)}: {model.name}{pascal(key)}Literal,")
    for field in model.fields:
        name = identifier(field.name)
        kind = type_name(field.type)
        attrs = []
        if name != field.name:
            attrs.append(f'rename = "{field.name}"')
        if field.nullable and field.optional:
            kind = f"Nullable<{kind}>"
            attrs.extend(["default", 'skip_serializing_if="Nullable::is_missing"'])
        elif field.optional:
            kind = f"Option<{kind}>"
            attrs.extend(
                [
                    "default",
                    'deserialize_with="wire::present"',
                    'skip_serializing_if="Option::is_none"',
                ]
            )
        elif field.nullable:
            kind = f"Option<{kind}>"
            attrs.append('deserialize_with="wire::required"')
        if attrs and not request:
            lines.append("#[serde(" + ", ".join(attrs) + ")]")
        lines.append(f"pub {name}: {kind},")
    if model.extra:
        lines.extend(["#[serde(flatten)]", "pub extra: std::collections::BTreeMap<String, Value>,"])
    return "\n".join([*lines, "}"])


def enumeration(name: str, values: tuple[str, ...]) -> str:
    variants = [f"    {variant_name(v)} => {json.dumps(v)}," for v in values]
    return "\n".join([f"string_enum! {{ {name} {{", *variants, "}}"])


def integer_enum(name: str, values: tuple[int, ...]) -> str:
    constants = [f"pub const VALUE_{v}: Self = Self({v});" for v in values]
    return "\n".join(
        [
            "#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]",
            "#[serde(transparent)]",
            f"pub struct {name}(pub i64);",
            f"impl {name} {{",
            *constants,
            "}",
        ]
    )


def union(model: Union) -> str:
    # Each tagged payload includes a validated literal. Untagged choices use required keys.
    variants = [f"{v.name}({type_name(v.type)})," for v in model.variants]
    return "\n".join(
        [
            "#[derive(Clone, Debug, Serialize, Deserialize)]",
            "#[serde(untagged)]",
            f"pub enum {model.name} {{",
            *variants,
            "}",
        ]
    )


def argument(field: Field) -> str:
    if field.location == "body":
        return "request.body = Some(serde_json::to_value(&params.body)?);"
    member = f"params.{identifier(field.name)}"
    if field.type.name == "query_map":
        items = member + ".into_iter().flatten()" if field.optional else member
        return f'for (key,value) in {items} {{ request.add("query", &key, &value)?; }}'
    value = "value" if field.optional else member
    if field.type.name != "string":
        value += ".to_string()"
    call = f'request.add("{field.location}", "{field.wire_name}", &{value})?;'
    if field.optional:
        return f"if let Some(value) = {member} {{ {call} }}"
    return call


def operation(op: Operation) -> str:
    param = "params" if op.params.fields else "_params"
    mutable = "mut " if op.params.fields else ""
    lines = [
        f"/// {op.summary or op.id}",
        f"pub fn {op.id}(&self, {param}: {op.params.name}) -> Result<Response<{type_name(op.result)}>, Error> {{",
        f'let {mutable}request = Request::new("{op.method}", "{op.path}");',
    ]
    lines.extend(map(argument, op.params.fields))
    return "\n".join([*lines, "self.send(request)", "}"])


def tool(name: str, args: Record) -> str:
    return f"""pub fn {name}(&self, args: {args.name}) -> Result<ToolResult, Error> {{
        self.call_tool("{name}", serde_json::to_value(args)?)
    }}"""


def setting(key: str, value) -> str:
    if isinstance(value, dict):
        cases = [f'"{k}" => Some("{v}"),' for k, v in value.items()]
        return "\n".join(
            [
                f"fn {key}(status: &str) -> Option<&'static str> {{",
                "match status {",
                *cases,
                "_ => None",
                "}",
                "}",
            ]
        )
    if isinstance(value, list):
        kind = "u16" if key == "retry_statuses" else "&str"
        return f"const {key.upper()}: &[{kind}] = &{json.dumps(value)};"
    kind = "&str" if isinstance(value, str) else "usize"
    return f"const {key.upper()}: {kind} = {json.dumps(value)};"


def render(api: Contract, policy: dict, tools: dict[str, Record]) -> dict[str, str]:
    return {
        "src/enums.rs": source(
            *(enumeration(n, v) for n, v in api.enums.items()),
            *(integer_enum(n, v) for n, v in api.integer_enums.items()),
            *(
                f"literal!({m.name}{pascal(k)}Literal, {json.dumps(v)});"
                for m in api.models
                for k, v in m.constants
            ),
        ),
        "src/unions.rs": source(*(union(u) for u in api.unions)),
        "src/models.rs": source(
            *(f"pub type {k} = {type_name(v)};" for k, v in api.maps.items()),
            *(record(m) for m in api.models),
        ),
        "src/parameters.rs": source(*(record(op.params, request=True) for op in api.operations)),
        "src/api.rs": source("impl Client {", *map(operation, api.operations), "}"),
        "src/tools.rs": source(
            *(record(m) for m in tools.values()),
            "impl Client {",
            *(tool(n, m) for n, m in tools.items()),
            "}",
        ),
        "src/policy.rs": source(*(setting(k, v) for k, v in policy.items() if k != "tools")),
    }
