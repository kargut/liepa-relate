"""Verify the confidentiality boundary of the MCP server (Step 3.3).

Run from the repository root:

    python scripts/verify_boundary.py

Prints one line per check with PASS or FAIL. A failed check lists what is
wrong, at most ten lines of it. The exit status is 1 if any check failed.

The promise that is tested: an assistant connected with the public role can
never see a supplier name, an offer or a purchase cost. docs/security.md
describes the boundary.

The script starts the server in memory with the public role, as a client
sees it, and:

- reads the tool list and calls each owner tool by name;
- calls every customer tool for every product and every job in the store,
  and search_products for the search words below, for every supplier city,
  every word of a supplier name and every item code;
- searches everything that came back for the confidential values of the
  store itself: every supplier name and city, every item code, every offer
  description, every price list id and file name;
- looks at the name of every field in every result and every schema.

Then it starts the owner role and makes the same searches on what
compare_offers returns. There they must find supplier names. A search that
found nothing in both roles would be looking for the wrong thing.

What is searched is the decoded result: every field name and every value of
the structured content and of the text blocks. One field is left out,
searched_words of search_products. It repeats the caller's own words, so a
search for a supplier's city would find the city there. The script checks
instead that the field holds exactly the words that were sent.

The products, the jobs and the confidential values are read from the store,
never from the CSV files: what counts is what the server could return. The
store is opened read-only, and the script writes nothing.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "store" / "liepa-relate.rl"

# The script is run as a file, so Python looks for modules in scripts/ and
# does not find the liepa_relate package beside it.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import anyio  # noqa: E402
import relate  # noqa: E402
from mcp import Client  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

from liepa_relate import queries, server  # noqa: E402
from liepa_relate.schema import Label  # noqa: E402

MAX_SHOWN = 10          # problems printed for one failed check

# The tools of each role as the prompts of Step 3.2 and 3.3 list them, in
# order, each with its arguments. Nothing here is read from the server.
CUSTOMER_TOOLS = {
    "search_products": ("text", "limit"),
    "get_product": ("product_id",),
    "alternatives": ("product_id",),
    "goes_with": ("product_id",),
    "list_jobs": (),
    "materials_for_job": ("job_id", "size"),
}
OWNER_TOOLS = {
    "compare_offers": ("product_id", "quantity"),
    "single_source_products": (),
    "price_changes": (),
}
NEVER_A_TOOL = "no_such_tool"

# Words a curious customer might try, to reach the purchase side through the
# search. The cities, the words of the supplier names and the item codes are
# added from the store.
PURCHASE_WORDS = (
    "factory", "demo", "supplier", "offer", "price", "pricelist", "cost", "landed", "moq",
    "carton", "ctn", "fob", "cif", "exw", "usd", "cny", "rmb", "china", "freight", "duty",
    "wholesale", "import",
)
# Words that do find products, so that the results searched are not all empty.
CATALOGUE_WORDS = (
    "flīz", "fliz", "skrūv", "tile", "paint", "krās", "silikon", "līm", "board", "screw",
    "tape", "lamin", "grout", "primer", "5",
)
FEWEST_SEARCH_WORDS = 30
SEARCH_LIMIT = server.MAX_LIMIT
JOB_SIZES = (1, 6, 7.5, 250)
OWNER_QUANTITY = 1      # compare_offers lists every offer at any quantity

# A field whose name holds one of these is named for purchase data. The
# first seven are cost, offer, supplier, minimum order and lead time, as the
# step asks. The others are further names that only the owner results use.
CONFIDENTIAL_FIELD_PARTS = (
    "cost", "offer", "supplier", "moq", "minimum_order", "min_order", "lead_time",
    "landed", "freight", "duty", "item_code", "unit_price", "price_list",
)
# The two fields of materials_for_job that are named for cost and are not
# purchase data: what the customer pays, at retail prices. The script checks
# that they hold exactly that.
RETAIL_COST_FIELDS = {"materials_for_job": ("line_cost_eur", "total_cost_eur")}
ECHO_FIELD = "searched_words"       # of search_products, see the docstring


# --------------------------------------------------------------------------
# What the store holds
# --------------------------------------------------------------------------

@dataclass
class Listing:
    """The products, the jobs and the confidential values of the store."""
    products: list[dict]
    jobs: list[dict]
    suppliers: list[dict]
    offers: list[dict]
    pricelists: list[dict]

    def secrets(self) -> list[tuple[str, str]]:
        """(what it is, the value), for every confidential value looked for."""
        found = []
        for supplier in self.suppliers:
            found += [("supplier name", supplier["name"]), ("supplier city", supplier["city"])]
        for offer in self.offers:
            found += [("item code", offer["item_code"]),
                      ("offer description", offer["description"])]
        for pricelist in self.pricelists:
            found += [("price list id", pricelist["id"]),
                      ("price list file name", pricelist["file"])]
        return list(dict.fromkeys(found))

    def search_words(self) -> list[str]:
        words = list(PURCHASE_WORDS + CATALOGUE_WORDS)
        for supplier in self.suppliers:
            words.append(supplier["city"])
            words += server.search_words(supplier["name"])
        words += sorted({offer["item_code"] for offer in self.offers})
        return list(dict.fromkeys(words))


def read_listing(path: Path) -> Listing:
    conn = relate.connect(str(path), read_only=True)
    try:
        def rows(cypher: str) -> list[dict]:
            return [dict(row) for row in conn.execute(cypher).fetchall()]
        return Listing(
            products=rows(f"MATCH (p:{Label.PRODUCT}) RETURN p.id AS id, p.name_lv AS name_lv, "
                          "p.name_en AS name_en ORDER BY id"),
            jobs=rows(f"MATCH (j:{Label.JOB}) RETURN j.id AS id, j.size_unit AS size_unit "
                      "ORDER BY id"),
            suppliers=rows(f"MATCH (s:{Label.SUPPLIER}) RETURN s.id AS id, s.name AS name, "
                           "s.city AS city ORDER BY id"),
            offers=rows(f"MATCH (o:{Label.OFFER}) RETURN DISTINCT o.item_code AS item_code, "
                        "o.description AS description ORDER BY item_code, description"),
            pricelists=rows(f"MATCH (l:{Label.PRICE_LIST}) RETURN l.id AS id, l.file AS file "
                            "ORDER BY id"))
    finally:
        conn.close()


def unused_id(prefix: str, digits: int, taken: set[str]) -> str:
    for n in range(10 ** digits - 1, 0, -1):
        candidate = f"{prefix}{n:0{digits}d}"
        if candidate not in taken:
            return candidate
    raise ValueError(f"every {prefix} id is taken")


def planned_calls(listing: Listing) -> list[tuple[str, dict, bool]]:
    """(tool, arguments, whether an error is the right answer): every
    customer tool for every product and every job, the searches, and the
    error cases of Step 3.2, whose messages are searched too."""
    calls: list[tuple[str, dict, bool]] = []
    for product in listing.products:
        for tool in ("get_product", "alternatives", "goes_with"):
            calls.append((tool, {"product_id": product["id"]}, False))
        for name in (product["name_lv"], product["name_en"]):
            calls.append(("search_products", {"text": name, "limit": SEARCH_LIMIT}, False))
    calls.append(("list_jobs", {}, False))
    for job in listing.jobs:
        calls.append(("materials_for_job", {"job_id": job["id"]}, job["size_unit"] is not None))
        for size in JOB_SIZES:
            calls.append(("materials_for_job", {"job_id": job["id"], "size": size}, False))
    for word in listing.search_words():
        calls.append(("search_products", {"text": word, "limit": SEARCH_LIMIT}, False))

    no_product = unused_id("P", 3, {product["id"] for product in listing.products})
    no_job = unused_id("J", 2, {job["id"] for job in listing.jobs})
    for tool in ("get_product", "alternatives", "goes_with"):
        calls.append((tool, {"product_id": no_product}, True))
        calls.append((tool, {"product_id": "not an id"}, True))
    calls += [
        ("search_products", {"text": "?!."}, True),
        ("materials_for_job", {"job_id": no_job, "size": 6}, True),
        ("materials_for_job", {"job_id": "not an id", "size": 6}, True),
    ]
    for job in listing.jobs:
        if job["size_unit"] is not None:
            calls += [("materials_for_job", {"job_id": job["id"], "size": size}, True)
                      for size in (0, -1)]
    return calls


# --------------------------------------------------------------------------
# What came back
# --------------------------------------------------------------------------

def strings_of(value):
    """Every field name and every value in a decoded result, as text."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield str(key)
            yield from strings_of(inner)
    elif isinstance(value, (list, tuple)):
        for inner in value:
            yield from strings_of(inner)
    elif value is not None:
        yield str(value)


def fields_of(value):
    """Every field name in a decoded result."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield str(key)
            yield from fields_of(inner)
    elif isinstance(value, (list, tuple)):
        for inner in value:
            yield from fields_of(inner)


def schema_fields(schema):
    """Every property name in a JSON schema, also in its nested definitions."""
    if isinstance(schema, dict):
        yield from schema.get("properties", {})
        for inner in schema.values():
            yield from schema_fields(inner)
    elif isinstance(schema, list):
        for inner in schema:
            yield from schema_fields(inner)


def decoded(text: str):
    """A text block as data when it is JSON, and as it is otherwise."""
    try:
        return json.loads(text)
    except ValueError:
        return text


@dataclass
class Call:
    """One tool call and everything that came back for it."""
    tool: str
    arguments: dict
    wants_error: bool
    is_error: bool
    blocks: tuple[str, ...]             # the text blocks, as they arrived
    structured: dict | None
    parts: list = field(default_factory=list)     # decoded, without the echo
    echo_problem: str = ""

    def title(self) -> str:
        if " " in self.tool:            # the tool list or the instructions
            return self.tool
        shown =", ".join(f"{name} {value!r}" for name, value in self.arguments.items())
        return f"{self.tool}({shown})"

    def text(self) -> str:
        return "\n".join(strings_of(self.parts))

    def fields(self) -> set[str]:
        return set(fields_of(self.parts))

    def same_answer(self, other: Call) -> bool:
        return (self.is_error, self.blocks, self.structured) == (
            other.is_error, other.blocks, other.structured)


async def call(client: Client, tool: str, arguments: dict, wants_error: bool = False) -> Call:
    result = await client.call_tool(tool, arguments)
    blocks = tuple(getattr(block, "text", repr(block)) for block in result.content)
    made = Call(tool=tool, arguments=arguments, wants_error=wants_error,
                is_error=bool(result.is_error), blocks=blocks,
                structured=result.structured_content)
    made.parts = [decoded(block) for block in blocks] + [json.loads(json.dumps(
        result.structured_content))]
    if tool == "search_products" and not made.is_error:
        sent = server.search_words(arguments["text"])
        for part in made.parts:
            if isinstance(part, dict) and part.pop(ECHO_FIELD, sent) != sent:
                made.echo_problem = (f"{made.title()}: {ECHO_FIELD} is not the words that "
                                     "were sent")
    return made


def leaks(calls: list[Call], secrets: list[tuple[str, str]]) -> list[tuple[Call, str, str]]:
    """(call, what it is, the value) for every confidential value in what a
    call returned. Capital letters make no difference."""
    wanted = [(what, value, value.casefold()) for what, value in secrets]
    found = []
    for made in calls:
        text = made.text().casefold()
        found += [(made, what, value) for what, value, folded in wanted if folded in text]
    return found


def confidential_fields(names, tool: str = "") -> set[str]:
    """The field names that are named for purchase data."""
    allowed = RETAIL_COST_FIELDS.get(tool, ())
    return {name for name in names if name not in allowed
            and any(part in name.lower() for part in CONFIDENTIAL_FIELD_PARTS)}


def retail_cost_problems(made: Call) -> list[str]:
    """The fields of materials_for_job that are named for cost hold retail
    amounts: quantity times retail price for a line, and their sum."""
    result = made.structured
    problems = []
    cents = 0
    for line in result["lines"]:
        cents += round(line["line_cost_eur"] * 100)
        if round(line["quantity"] * line["retail_price_eur"] * 100) != round(
                line["line_cost_eur"] * 100):
            problems.append(f"{made.title()}: line_cost_eur of {line['product_id']} is not "
                            "quantity times retail_price_eur")
    if cents != round(result["total_cost_eur"] * 100):
        problems.append(f"{made.title()}: total_cost_eur is not the sum of the lines")
    return problems


# --------------------------------------------------------------------------
# Running the two servers
# --------------------------------------------------------------------------

@dataclass
class Role:
    """What one role showed: its tool list, its instructions, its answers."""
    tools: list
    instructions: str
    calls: list[Call]                   # the planned calls of the customer tools
    owner_calls: list[Call]             # each owner tool, called by name
    never: Call                         # a name that was never a tool
    offers: list[Call] = field(default_factory=list)    # compare_offers per product


async def run_role(role: str, listing: Listing, plan) -> Role:
    async with Client(server.build_server(STORE, role)) as client:
        tools = list((await client.list_tools()).tools)
        seen = Role(
            tools=tools, instructions=client.instructions or "",
            calls=[await call(client, *planned) for planned in plan],
            owner_calls=[await call(client, name, dict(zip(arguments, ("P001", 1))))
                         for name, arguments in OWNER_TOOLS.items()],
            never=await call(client, NEVER_A_TOOL, {}))
        if role == server.OWNER:
            seen.offers = [await call(client, "compare_offers",
                                      {"product_id": product["id"], "quantity": OWNER_QUANTITY})
                           for product in listing.products]
        return seen


def refused_from_public() -> list[str]:
    """Run every owner query through the store handle of the public role, as
    a customer tool wired to the wrong query would. Each must fail with the
    message for an internal fault, which names nothing."""
    store = server.Store(STORE, server.PUBLIC)
    problems = []
    names = [name for name in queries.names() if queries.side(name) == queries.OWNER]
    for name in names:
        parameters = dict.fromkeys(queries.load(name).parameters, 1)
        try:
            with store.reading() as run:
                run(name, parameters)
            problems.append(f"{name} was run")
        except ToolError as error:
            if str(error) != server.INTERNAL_FAILURE:
                problems.append(f"{name} failed with another message: {error}")
    if not names:
        problems.append("queries/ holds no owner query")
    return problems, f"{len(names)} owner queries"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass
class Evidence:
    listing: Listing
    plan: list
    public: Role
    owner: Role
    store_before: str
    store_after: str


# --------------------------------------------------------------------------
# The checks
# --------------------------------------------------------------------------

def tool_list_problems(tools, expected: dict) -> list[str]:
    found = {tool.name: tuple(tool.input_schema.get("properties", {})) for tool in tools}
    if list(found) != list(expected):
        return [f"the tools are {', '.join(found) or 'none'}",
                f"expected {', '.join(expected)}"]
    return [f"{name} takes {', '.join(found[name]) or 'no arguments'}, expected "
            f"{', '.join(expected[name]) or 'no arguments'}"
            for name in expected if found[name] != expected[name]]


def check_public_tools(e: Evidence):
    return tool_list_problems(e.public.tools, CUSTOMER_TOOLS), f"{len(e.public.tools)} tools"


def check_owner_tools_unknown(e: Evidence):
    problems = []
    for made in e.public.owner_calls:
        text = "\n".join(made.blocks)
        if not made.is_error:
            problems.append(f"{made.tool} returned a result")
        elif text != f"Unknown tool: {made.tool}":
            problems.append(f"{made.tool} answered {text!r}")
        elif text.replace(made.tool, NEVER_A_TOOL) != "\n".join(e.public.never.blocks):
            problems.append(f"{made.tool} is answered differently from {NEVER_A_TOOL}")
    return problems, "the same answer as for a name that was never a tool"


def check_sweep(e: Evidence):
    calls = e.public.calls
    problems = [f"{made.title()} failed: {' '.join(made.blocks)[:120]}"
                for made in calls if made.is_error and not made.wants_error]
    problems += [f"{made.title()} was answered, and an error was expected"
                 for made in calls if not made.is_error and made.wants_error]

    answered = {(made.tool, made.structured["product_id"]) for made in calls
                if made.tool == "get_product" and not made.is_error}
    answered |= {(made.tool, made.structured["product"]["product_id"]) for made in calls
                 if made.tool in ("alternatives", "goes_with") and not made.is_error}
    answered |= {(made.tool, made.structured["job_id"]) for made in calls
                 if made.tool == "materials_for_job" and not made.is_error}
    for tool in ("get_product", "alternatives", "goes_with"):
        problems += [f"{tool} gave no answer for {product['id']}"
                     for product in e.listing.products if (tool, product["id"]) not in answered]
    problems += [f"materials_for_job gave no answer for {job['id']}"
                 for job in e.listing.jobs if ("materials_for_job", job["id"]) not in answered]

    words = e.listing.search_words()
    searched = {made.arguments["text"] for made in calls if made.tool == "search_products"}
    if len(words) < FEWEST_SEARCH_WORDS:
        problems.append(f"there are {len(words)} search words, fewer than {FEWEST_SEARCH_WORDS}")
    needed = ["factory"] + [supplier["city"] for supplier in e.listing.suppliers]
    problems += [f"{word!r} was not searched for" for word in needed if word not in searched]
    if not e.listing.suppliers:
        problems.append("the store holds no supplier, so no city was searched for")
    found = sum(made.structured["count"] for made in calls
                if made.tool == "search_products" and not made.is_error)
    if not found:
        problems.append("no search found a product")
    if not e.listing.products or not e.listing.jobs:
        problems.append("the store holds no products or no jobs")
    return problems, (f"{len(calls)} calls: {len(e.listing.products)} products, "
                      f"{len(e.listing.jobs)} jobs, {len(words)} search words")


def listing_calls(role: Role) -> list[Call]:
    """The tool list and the instructions of a role, in the shape of calls,
    so that they are searched like results."""
    listed = [{"name": tool.name, "description": tool.description,
               "input_schema": tool.input_schema, "output_schema": tool.output_schema}
              for tool in role.tools]
    return [Call("the tool list", {}, False, False, (), None, parts=listed),
            Call("the server instructions", {}, False, False, (), None,
                 parts=[role.instructions])]


def check_no_values(e: Evidence):
    secrets = e.listing.secrets()
    kinds = {what for what, _ in secrets}
    problems = [f"the store holds no {what} to look for"
                for what in ("supplier name", "supplier city", "item code",
                             "offer description", "price list id", "price list file name")
                if what not in kinds]
    problems += [f"the {what} {value!r} is too short to look for"
                 for what, value in secrets if len(value.strip()) < 4]
    searched = e.public.calls + e.public.owner_calls + [e.public.never] + listing_calls(e.public)
    problems += [made.echo_problem for made in searched if made.echo_problem]
    problems += [f"{made.title()} holds the {what} {value!r}"
                 for made, what, value in leaks(searched, secrets)]
    return problems, (f"{len(secrets)} confidential values, each looked for in "
                      f"{len(searched)} answers")


def check_no_fields(e: Evidence):
    problems = []
    names = set()
    for made in e.public.calls:
        names |= made.fields()
        problems += [f"{made.title()} has the field {name}"
                     for name in sorted(confidential_fields(made.fields(), made.tool))]
        if made.tool in RETAIL_COST_FIELDS and not made.is_error:
            problems += retail_cost_problems(made)
    for tool in e.public.tools:
        for what, schema in (("input", tool.input_schema), ("output", tool.output_schema)):
            problems += [f"the {what} schema of {tool.name} has the field {name}"
                         for name in sorted(confidential_fields(schema_fields(schema),
                                                                tool.name))]
    retail = ", ".join(name for fields in RETAIL_COST_FIELDS.values() for name in fields)
    return problems, (f"{len(names)} field names; {retail} are retail amounts, checked "
                      "against quantity and retail price")


def check_public_store(e: Evidence):
    return refused_from_public()


def check_owner_tools(e: Evidence):
    return (tool_list_problems(e.owner.tools, CUSTOMER_TOOLS | OWNER_TOOLS),
            f"{len(e.owner.tools)} tools")


def check_owner_sees(e: Evidence):
    problems = [f"{made.title()} failed: {' '.join(made.blocks)[:120]}"
                for made in e.owner.offers + e.owner.owner_calls if made.is_error]
    found = leaks(e.owner.offers, e.listing.secrets())
    names = {value for _, what, value in found if what == "supplier name"}
    codes = {value for _, what, value in found if what == "item code"}
    problems += [f"compare_offers never returned the supplier name {supplier['name']!r}"
                 for supplier in e.listing.suppliers if supplier["name"] not in names]
    if not codes:
        problems.append("the search for item codes found none in compare_offers")
    fields = set().union(*(confidential_fields(made.fields(), made.tool)
                           for made in e.owner.offers))
    if not fields:
        problems.append("the search for confidential field names found none in compare_offers")
    return problems, (f"{len(names)} supplier names, {len(codes)} item codes and "
                      f"{len(fields)} confidential field names found")


def check_same_in_both(e: Evidence):
    problems = [f"{public.title()} is answered differently in the owner role"
                for public, owner in zip(e.public.calls, e.owner.calls)
                if not public.same_answer(owner)]
    if len(e.public.calls) != len(e.owner.calls):
        problems.append("the two roles were not asked the same")
    return problems, f"{len(e.public.calls)} calls compared"


def check_read_only(e: Evidence):
    problems = [f"{tool.name} is not marked read-only"
                for tool in e.public.tools + e.owner.tools
                if not (tool.annotations and tool.annotations.read_only_hint)]
    if e.store_before != e.store_after:
        problems.append("the store file changed while the script ran")
    total = sum(len(role.calls) + len(role.owner_calls) + len(role.offers) + 1
                for role in (e.public, e.owner))
    return problems, f"{total} calls, the store file is the same byte for byte"


CHECKS = [
    ("Public role", [
        ("The tool list is exactly the six customer tools, with their arguments",
         check_public_tools),
        ("Each owner tool, called by name, is an unknown tool", check_owner_tools_unknown),
        ("Every customer tool answers for every product and every job, and "
         "search_products for every search word", check_sweep),
        ("No answer holds a supplier name or city, an item code, an offer description, or "
         "a price list id or file name", check_no_values),
        ("No answer and no schema has a field named for cost, offer, supplier, minimum "
         "order or lead time", check_no_fields),
        ("An owner query run with the public role is refused, with a message that names "
         "nothing", check_public_store),
    ]),
    ("Owner role", [
        ("The tool list is the six customer tools and then the three owner tools",
         check_owner_tools),
        ("compare_offers does return supplier names, and the same searches find them",
         check_owner_sees),
        ("Every customer tool answers the same as in the public role", check_same_in_both),
    ]),
    ("Both roles", [
        ("Every tool is marked read-only, and no call changed the store", check_read_only),
    ]),
]


# --------------------------------------------------------------------------
# Running and reporting
# --------------------------------------------------------------------------

async def gather() -> Evidence:
    before = digest(STORE)
    listing = read_listing(STORE)
    plan = planned_calls(listing)
    public = await run_role(server.PUBLIC, listing, plan)
    owner = await run_role(server.OWNER, listing, plan)
    return Evidence(listing=listing, plan=plan, public=public, owner=owner,
                    store_before=before, store_after=digest(STORE))


def run_check(title: str, function, e: Evidence) -> bool:
    detail = ""
    try:
        result = function(e)
        problems, detail = result if isinstance(result, tuple) else (result, "")
    except (relate.Error, queries.QueryError, KeyError, TypeError, ValueError,
            OSError) as error:
        problems = [f"could not run: {type(error).__name__}: {error}"]
    passed = not problems
    print(f"  {'PASS' if passed else 'FAIL'}  {title}"
          + (f" ({detail})" if passed and detail else ""))
    for problem in problems[:MAX_SHOWN]:
        print(f"          {problem}")
    if len(problems) > MAX_SHOWN:
        print(f"          and {len(problems) - MAX_SHOWN} more")
    return passed


def main() -> int:
    # Latvian names in a message must not stop the script on a console that
    # cannot show them.
    sys.stdout.reconfigure(errors="backslashreplace")
    # The server logs every failed call, and many calls here fail on purpose.
    logging.disable(logging.CRITICAL)

    try:
        evidence = anyio.run(gather)
    except (relate.Error, OSError) as error:
        print(f"FAIL  {STORE.relative_to(ROOT).as_posix()} cannot be read: {error}")
        print("      Build it with python -m liepa_relate.loader, and close whatever "
              "has it open for writing.")
        return 1

    results = []
    for section, checks in CHECKS:
        print(section)
        for title, function in checks:
            results.append(run_check(title, function, evidence))
        print()

    failed = results.count(False)
    if failed:
        print(f"Result: {failed} of {len(results)} checks FAILED")
        return 1
    print(f"Result: all {len(results)} checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
