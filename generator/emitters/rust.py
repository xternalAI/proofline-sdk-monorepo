"""Render Rust models, blocking client methods and policy constants."""

import json

from contract import Contract, Field, Operation, Record, TypeRef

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
    if kind.item:
        return f"Vec<{type_name(kind.item)}>"
    return TYPES.get(kind.name, kind.name)


def record(model: Record, *, request=False) -> str:
    traits = "Clone, Debug, Default" if request else "Clone, Debug, Default, Serialize, Deserialize"
    lines = [f"#[derive({traits})]", f"pub struct {model.name} {{"]
    for field in model.fields:
        name = identifier(field.name)
        if not request:
            rename = f'rename = "{field.name}", ' if name != field.name else ""
            lines.append(f'#[serde({rename}skip_serializing_if = "Option::is_none")]')
        kind = type_name(field.type)
        if field.optional:
            kind = f"Option<{kind}>"
        lines.append(f"pub {name}: {kind},")
    return "\n".join([*lines, "}"])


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


def tool(name: str) -> str:
    return f'''pub fn {name}(&self, args: Value) -> Result<ToolResult, Error> {{
        self.call_tool("{name}", args)
    }}'''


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


def render(api: Contract, policy: dict) -> dict[str, str]:
    return {
        "src/models.rs": source(*(record(m) for m in api.models)),
        "src/parameters.rs": source(*(record(op.params, request=True) for op in api.operations)),
        "src/api.rs": source("impl Client {", *map(operation, api.operations), "}"),
        "src/tools.rs": source("impl Client {", *map(tool, policy["tools"]), "}"),
        "src/policy.rs": source(*(setting(k, v) for k, v in policy.items() if k != "tools")),
    }
