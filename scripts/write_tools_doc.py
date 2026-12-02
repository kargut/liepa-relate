"""Write docs/tools.md, and the table of tools in README.md, from the server
itself (Step 3.4).

Run from the repository root:

    python scripts/write_tools_doc.py

The script starts the server in memory once for each role, as a client sees
it, reads its tool list and makes one real call of every tool on
store/liepa-relate.rl. Names, roles, descriptions, parameters and results in
the document all come from that. None is written by hand, so the document
cannot differ from the code. To change an example, change EXAMPLES below and
run the script again. Run it also after a description in
liepa_relate/server.py changed, or after the store was rebuilt from changed
data.

tests/test_server.py fails when docs/tools.md or the table in README.md is
not what this script would write.

The store is opened read-only. Two runs on the same store give the same
files, byte for byte.

Needs the mcp and relate-db packages pinned in requirements.txt.
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "store" / "liepa-relate.rl"
TARGET = ROOT / "docs" / "tools.md"
README = ROOT / "README.md"

# The script is run as a file, so Python looks for modules in scripts/ and
# does not find the liepa_relate package beside it.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import anyio  # noqa: E402
from mcp import Client  # noqa: E402

from liepa_relate import server  # noqa: E402

# One call of each tool, and what the example shows. The script stops when a
# tool of the server has no example here.
EXAMPLES = {
    "search_products": (
        {"text": "fliz lim"},
        "A customer asks for tile adhesive, *flīžu līme*. The search uses two stems, typed "
        "without diacritics."),
    "get_product": (
        {"product_id": "P002"},
        "A product that is out of stock, so `stock_note` is set."),
    "alternatives": (
        {"product_id": "P002"},
        "What can replace the product of the example above."),
    "goes_with": (
        {"product_id": "P001"},
        "What a customer buying this floor tile also needs."),
    "list_jobs": (
        {},
        "Every job. `size_unit` is null for a job that needs the same materials every time."),
    "materials_for_job": (
        {"job_id": "J01", "size": 6},
        "Tiling a bathroom floor of 6 m²."),
    "compare_offers": (
        {"product_id": "P021", "quantity": 500},
        "An order of 500 cartridges of sanitary silicone. The two cheapest offers cannot be "
        "ordered at this quantity."),
    "single_source_products": (
        {},
        "The products that depend on one supplier."),
    "price_changes": (
        {},
        "Every purchase price that differs between the two lists of a supplier."),
}
# A call that fails, to show what an error looks like.
ERROR_EXAMPLE = ("get_product", {"product_id": "P999"})

# A list in a result with more entries than LONGEST_LIST is cut to its first
# SHOWN_OF_LONG entries, and the document says so below the result.
LONGEST_LIST = 6
SHOWN_OF_LONG = 3

FIELDS_ON_ONE_LINE = 3    # in the JSON of the document

ROLE_TEXT = {True: "public and owner", False: "owner only"}

README_START = "<!-- tools-table: written by scripts/write_tools_doc.py, do not edit -->"
README_END = "<!-- tools-table: end -->"

INTRO = """\
# Tools

The tools of the liepa-relate MCP server, as an MCP client sees them. This
file is written by `scripts/write_tools_doc.py` from the tool list of the
server and from one real call of each tool on `store/liepa-relate.rl`. Do not
edit it by hand: run the script again.

The server has two roles, chosen when it is started. The public role is for
an assistant that talks to customers. The owner role is for the shop owner
and adds the tools that read purchase data. [connect.md](connect.md) shows
how to start each role, and [security.md](security.md) describes the boundary
between them.

All data is invented for the demo. The suppliers are four demo factories, so
the purchase prices shown here are not confidential.
"""

READING = f"""\
## How to read this file

- **Description** is the text the model reads to decide when to call the
  tool. It is shown as the server sends it.
- **Parameters** come from the input schema of the tool.
- **Result** is the structured result of the example call, as JSON. A list
  with more than {LONGEST_LIST} entries is cut to its first {SHOWN_OF_LONG} here, and a
  line below the result says which list and how long it is. The tool itself
  returns the whole list.
- Every tool only reads, and is marked read-only for the client.
"""


# --------------------------------------------------------------------------
# What the server says
# --------------------------------------------------------------------------

async def ask(role: str, calls: list[tuple[str, dict]]):
    """The instructions, the tool list and the results of some calls, from a
    server started in memory for one role."""
    async with Client(server.build_server(STORE, role)) as client:
        tools = list((await client.list_tools()).tools)
        results = [await client.call_tool(name, arguments) for name, arguments in calls]
        return client.instructions or "", tools, results


def gather() -> dict:
    """Everything the document shows, read from the two servers."""
    logging.disable(logging.CRITICAL)       # the server logs the error example
    try:
        return _gather()
    finally:
        logging.disable(logging.NOTSET)


def _gather() -> dict:
    public_instructions, public_tools, _ = anyio.run(ask, server.PUBLIC, [])
    calls = [(name, arguments) for name, (arguments, _) in EXAMPLES.items()]
    owner_instructions, tools, results = anyio.run(ask, server.OWNER, calls + [ERROR_EXAMPLE])

    names = [tool.name for tool in tools]
    if names != list(EXAMPLES):
        raise SystemExit(
            f"No file was written: the server has the tools {', '.join(names)}, and "
            f"EXAMPLES has {', '.join(EXAMPLES)}. They must be the same, in the same order.")
    failed = [name for (name, _), result in zip(calls, results) if result.is_error]
    if failed or not results[-1].is_error:
        raise SystemExit(
            f"No file was written: the example call of {', '.join(failed) or 'no tool'} "
            "failed, or the error example did not fail.")
    return {
        "instructions": {server.PUBLIC: public_instructions, server.OWNER: owner_instructions},
        "public": {tool.name for tool in public_tools},
        "tools": tools,
        "results": dict(zip(names, results)),
        "error": results[-1],
    }


# --------------------------------------------------------------------------
# Markdown
# --------------------------------------------------------------------------

def one_line(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def summary(tool) -> str:
    """The first paragraph of a description, on one line."""
    return one_line(tool.description.strip().split("\n\n")[0])


def tool_table(tools, public: set[str], link: str) -> list[str]:
    """The table of all tools. `link` is put before the anchor of each tool."""
    lines = ["| Tool | Role | What it does |", "|---|---|---|"]
    lines += [f"| [`{tool.name}`]({link}#{tool.name}) | {ROLE_TEXT[tool.name in public]} | "
              f"{summary(tool)} |" for tool in tools]
    return lines


def kind(field: dict) -> str:
    """The type of a parameter in words, from its JSON schema."""
    kinds = [option["type"] for option in field.get("anyOf", [field])
             if option.get("type") != "null"]
    text = " or ".join(kinds)
    if "minimum" in field and "maximum" in field:
        text += f", {field['minimum']} to {field['maximum']}"
    if "maxLength" in field:
        text += f", at most {field['maxLength']} characters"
    return text


def parameter_table(schema: dict) -> list[str]:
    properties = schema.get("properties", {})
    if not properties:
        return ["None."]
    required = schema.get("required", [])
    lines = ["| Name | Type | Required | Description |", "|---|---|---|---|"]
    for name, field in properties.items():
        if name in required:
            needed = "yes"
        elif field.get("default") is None:
            needed = "no"
        else:
            needed = f"no, default {field['default']}"
        lines.append(f"| `{name}` | {kind(field)} | {needed} | "
                     f"{one_line(field.get('description', ''))} |")
    return lines


def cut(value, where: str, notes: list[str]):
    """A copy of a result in which every long list keeps its first entries.
    `notes` gets one sentence for each list that was cut."""
    if isinstance(value, dict):
        return {key: cut(inner, f"{where}.{key}" if where else key, notes)
                for key, inner in value.items()}
    if isinstance(value, list):
        kept = value
        if len(value) > LONGEST_LIST:
            kept = value[:SHOWN_OF_LONG]
            notes.append(f"`{where}` has {len(value)} entries. The first {SHOWN_OF_LONG} "
                         "are shown.")
        return [cut(inner, f"{where}[{at}]", notes) for at, inner in enumerate(kept)]
    return value


def fenced(text: str, language: str) -> list[str]:
    return [f"```{language}", *text.splitlines(), "```"]


def as_json(value, indent: int = 0) -> str:
    """A value as JSON, one field to a line. A list of plain values stays on
    one line, and so does an object of up to three of them, such as a
    category."""
    if not isinstance(value, (dict, list)) or not value:
        return json.dumps(value, ensure_ascii=False)
    inner = list(value.values()) if isinstance(value, dict) else value
    plain = not any(isinstance(one, (dict, list)) for one in inner)
    if plain and (isinstance(value, list) or len(value) <= FIELDS_ON_ONE_LINE):
        return json.dumps(value, ensure_ascii=False)
    pad = " " * (indent + 2)
    if isinstance(value, dict):
        parts = [f"{pad}{json.dumps(key, ensure_ascii=False)}: {as_json(one, indent + 2)}"
                 for key, one in value.items()]
    else:
        parts = [pad + as_json(one, indent + 2) for one in value]
    opening, closing = ("{", "}") if isinstance(value, dict) else ("[", "]")
    return opening + "\n" + ",\n".join(parts) + "\n" + " " * indent + closing


def tool_section(tool, public: set[str], result) -> list[str]:
    arguments, note = EXAMPLES[tool.name]
    notes: list[str] = []
    shown = cut(result.structured_content, "", notes)
    lines = [f"## `{tool.name}`", "",
             f"**Role:** {ROLE_TEXT[tool.name in public]}", "",
             "**Description**", "",
             *fenced(tool.description.strip(), "text"), "",
             "**Parameters**", "",
             *parameter_table(tool.input_schema), "",
             "**Example call**", "", note, "",
             *fenced(as_json(arguments), "json"), "",
             "**Result**", "",
             *fenced(as_json(shown), "json"), ""]
    if notes:
        lines += [" ".join(notes), ""]
    return lines


def render(found: dict | None = None) -> str:
    """The text of docs/tools.md. `found` is what gather() returned, when the
    caller has it already."""
    found = found or gather()
    tools, public = found["tools"], found["public"]
    name, arguments = ERROR_EXAMPLE

    lines = [INTRO, *tool_table(tools, public, ""), "", READING]
    lines += ["## What the server tells the model first", "",
              "A client reads these instructions when it connects, before any tool is "
              "called.", ""]
    for role in (server.PUBLIC, server.OWNER):
        lines += [f"**The {role} role**", "", f"> {found['instructions'][role]}", ""]
    for tool in tools:
        lines += tool_section(tool, public, found["results"][tool.name])
    lines += ["## An error", "",
              "A call that cannot be answered returns an error result and no structured "
              "data. Its text says what was wrong and what to do next. This is the result "
              f"of `{name}` with these arguments:", "",
              *fenced(as_json(arguments), "json"), "",
              *fenced("\n".join(block.text for block in found["error"].content), "text"), ""]
    return "\n".join(lines).rstrip("\n") + "\n"


def readme_table(found: dict | None = None) -> str:
    """The table of tools as README.md holds it, between its two marker
    lines and with them."""
    found = found or gather()
    return "\n".join([README_START,
                      *tool_table(found["tools"], found["public"], "docs/tools.md"),
                      README_END])


def with_table(readme: str, table: str) -> str:
    """The text of README.md with the table between the marker lines replaced."""
    start, end = readme.find(README_START), readme.find(README_END)
    if start < 0 or end < start:
        raise SystemExit(f"README.md was not changed: it has no lines {README_START!r} "
                         f"and {README_END!r} to write the table between.")
    return readme[:start] + table + readme[end + len(README_END):]


def main() -> int:
    found = gather()
    text = render(found)
    with TARGET.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"Wrote {TARGET.relative_to(ROOT).as_posix()}: {len(EXAMPLES)} tools.")

    readme = README.read_text(encoding="utf-8")
    updated = with_table(readme, readme_table(found))
    if updated != readme:
        with README.open("w", encoding="utf-8", newline="\n") as f:
            f.write(updated)
    print(f"{'Wrote' if updated != readme else 'No change to'} the table of tools in "
          f"{README.relative_to(ROOT).as_posix()}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
