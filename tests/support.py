"""What the tests share (Step 3.4).

- The CSV files under data/, read into memory. Every value a test expects is
  calculated from them in the test, never copied from a run of the server.
- The in-memory client of docs/mcp-notes.md, on the committed store.
- The check of a result against the output schema of its tool.

The tests open the store read-only and write nothing under data/ or store/.

Needs the mcp and relate-db packages pinned in requirements.txt. jsonschema
comes with mcp, whose own client checks results with it.
"""

from __future__ import annotations

import copy
import csv
import functools
import json
import logging
import sys
import tempfile
import unittest
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
STORE = ROOT / "store" / "liepa-relate.rl"
# A store that does not exist, outside the repository. A read-only open of a
# missing store fails and creates nothing (docs/relate-notes.md).
NO_STORE = Path(tempfile.gettempdir()) / "liepa-relate-tests" / "no-such-store.rl"

# The tests are found by `python -m unittest discover tests`, which puts
# tests/ on the module path and not always the repository root.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import anyio  # noqa: E402
from jsonschema.validators import validator_for  # noqa: E402
from mcp import Client  # noqa: E402

from liepa_relate import server  # noqa: E402
from liepa_relate.pricelists import RawPriceList, parse_raw_price_list  # noqa: E402

# The tools of each role, in the order docs/tools.md and the README give.
CUSTOMER_TOOLS = ("search_products", "get_product", "alternatives", "goes_with",
                  "list_jobs", "materials_for_job")
OWNER_TOOLS = ("compare_offers", "single_source_products", "price_changes")
ROLE_TOOLS = {server.PUBLIC: CUSTOMER_TOOLS, server.OWNER: CUSTOMER_TOOLS + OWNER_TOOLS}


# --------------------------------------------------------------------------
# The files
# --------------------------------------------------------------------------

def read_csv(*parts: str) -> list[dict]:
    with DATA.joinpath(*parts).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def half_up(value: Decimal, places: int) -> float:
    """Round a half away from zero, as Relate's round() does, and give the
    float Relate returns. Python's round() rounds a half to the even digit."""
    return float(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class Offer:
    """One line of a supplier's current price list, joined to its product
    through the mapping file."""
    supplier_id: str
    item_code: str
    product_id: str
    unit_price: Decimal            # per supplier unit, in the supplier's currency
    supplier_unit: str
    moq_product_units: Decimal
    lead_time_days: int
    landed: Decimal                # landed cost of one product unit in EUR


class Files:
    """The files under data/."""

    def __init__(self) -> None:
        self.categories = read_csv("catalogue", "categories.csv")
        self.products = read_csv("catalogue", "products.csv")
        self.links = read_csv("catalogue", "product_links.csv")
        self.jobs = read_csv("catalogue", "jobs.csv")
        self.needs = read_csv("catalogue", "job_needs.csv")
        self.suppliers = read_csv("suppliers", "suppliers.csv")
        self.pricelists = read_csv("pricelists", "pricelists.csv")
        self.mapping = read_csv("mapping", "offer_product.csv")
        self.assumptions = {row["key"]: Decimal(row["value"])
                            for row in read_csv("assumptions.csv")}

        self.product = {row["id"]: row for row in self.products}
        self.job = {row["id"]: row for row in self.jobs}
        self.supplier = {row["id"]: row for row in self.suppliers}
        # (supplier id, item code) to the row of the mapping file.
        self.mapped = {(row["supplier_id"], row["item_code"]): row for row in self.mapping}

    def product_fields(self, product_id: str) -> dict:
        """A product as every tool returns it."""
        row = self.product[product_id]
        return {
            "product_id": row["id"],
            "name_lv": row["name_lv"],
            "name_en": row["name_en"],
            "unit": row["unit"],
            "pack_size": row["pack_size"] or None,
            "retail_price_eur": float(Decimal(row["retail_price_eur"])),
            "in_stock": row["in_stock"] == "true",
        }

    def price_lists(self, supplier_id: str) -> tuple[dict, RawPriceList, dict, RawPriceList]:
        """The two lists of a supplier: the row of pricelists.csv and the
        parsed raw file of the previous list, then of the current one."""
        rows = {row["id"]: row for row in self.pricelists if row["supplier_id"] == supplier_id}
        replaced = {row["replaces_id"] for row in rows.values()}
        current, = (row for row in rows.values() if row["id"] not in replaced)
        previous = rows[current["replaces_id"]]
        raw = DATA / "pricelists" / "raw"
        return (previous, parse_raw_price_list(supplier_id, raw / previous["file"]),
                current, parse_raw_price_list(supplier_id, raw / current["file"]))

    def rate(self, supplier_id: str) -> Decimal:
        """Euros for one unit of a supplier's currency: usd_to_eur or cny_to_eur."""
        return self.assumptions[f"{self.supplier[supplier_id]['currency'].lower()}_to_eur"]

    @functools.cached_property
    def offers(self) -> list[Offer]:
        """Every line of every supplier's current list. Landed cost is worked
        out here a second time, by the formula in liepa_relate/costs.py and
        in its order, so that the floats are the same:

            factor = rate * (1 + freight_pct / 100) * (1 + duty_pct / 100)
            landed = unit_price / product_units_per_supplier_unit * factor
        """
        offers = []
        for supplier in self.suppliers:
            _, _, _, current = self.price_lists(supplier["id"])
            factor = (self.rate(supplier["id"])
                      * (1 + Decimal(supplier["freight_pct"]) / 100)
                      * (1 + self.assumptions["duty_pct"] / 100))
            for line in current.offers:
                mapped = self.mapped[(supplier["id"], line.item_code)]
                units = Decimal(mapped["product_units_per_supplier_unit"])
                lead_time = line.lead_time_days
                if lead_time is None:           # S3 writes none when it is its default
                    lead_time = int(supplier["default_lead_time_days"])
                offers.append(Offer(
                    supplier_id=supplier["id"], item_code=line.item_code,
                    product_id=mapped["product_id"], unit_price=line.price,
                    supplier_unit=line.unit, moq_product_units=line.moq * units,
                    lead_time_days=lead_time, landed=line.price / units * factor))
        return offers

    def offers_for(self, product_id: str) -> list[Offer]:
        """The current offers for a product, cheapest landed cost first."""
        return sorted((offer for offer in self.offers if offer.product_id == product_id),
                      key=lambda offer: (offer.landed, offer.supplier_id, offer.item_code))

    def unused_id(self, used: dict, prefix: str, digits: int) -> str:
        """An id of the right shape that the files do not use."""
        return next(candidate for n in range(10 ** digits - 1, 0, -1)
                    if (candidate := f"{prefix}{n:0{digits}d}") not in used)


FILES = Files()
NO_PRODUCT = FILES.unused_id(FILES.product, "P", 3)
NO_JOB = FILES.unused_id(FILES.job, "J", 2)
SIZED_JOB = next(row["id"] for row in FILES.jobs if row["size_unit"])
UNSIZED_JOB = next(row["id"] for row in FILES.jobs if not row["size_unit"])
ANY_PRODUCT = FILES.products[0]["id"]


# --------------------------------------------------------------------------
# The error cases of Steps 3.2 and 3.3
# --------------------------------------------------------------------------

# (tool, arguments, what the message must hold: what was wrong, then what to
# do next). tests/test_tools.py checks each message, and tests/test_server.py
# searches all of them for what a message must never hold.
ERROR_CASES = [
    ("search_products", {"text": "?!. -"},
     ("no letter and no digit", "Send one or more words from a product name")),
    ("search_products", {"text": "tile", "limit": 0},
     ("limit", "greater than or equal to 1")),
    ("search_products", {"text": "tile", "limit": server.MAX_LIMIT + 1},
     ("limit", f"less than or equal to {server.MAX_LIMIT}")),
    ("search_products", {"text": "a" * (server.MAX_SEARCH_LENGTH + 1)},
     ("text", f"at most {server.MAX_SEARCH_LENGTH} characters")),
    ("get_product", {}, ("product_id", "Field required")),
    ("materials_for_job", {"job_id": NO_JOB, "size": 6},
     (f"There is no job {NO_JOB}", "Call list_jobs")),
    ("materials_for_job", {"job_id": "bathroom", "size": 6},
     ("'bathroom' is not a job id", "the letter J and two digits, such as J01", "list_jobs")),
    ("materials_for_job", {"job_id": SIZED_JOB},
     (f"Job {SIZED_JOB} needs a size, and none was given", "again with size", "list_jobs")),
    ("materials_for_job", {"job_id": SIZED_JOB, "size": 0},
     ("The size 0 cannot be used", "greater than 0", "list_jobs")),
    ("materials_for_job", {"job_id": SIZED_JOB, "size": -2.5},
     ("The size -2.5 cannot be used", "greater than 0", "list_jobs")),
    ("materials_for_job", {"job_id": SIZED_JOB, "size": server.MAX_SIZE + 1},
     (f"The size {server.MAX_SIZE + 1} cannot be used", f"at most {server.MAX_SIZE}")),
    ("compare_offers", {"product_id": ANY_PRODUCT, "quantity": 0},
     ("The quantity 0 cannot be used", "greater than 0", "get_product")),
    ("compare_offers", {"product_id": ANY_PRODUCT, "quantity": -5},
     ("The quantity -5 cannot be used", "greater than 0", "get_product")),
    ("compare_offers", {"product_id": ANY_PRODUCT, "quantity": server.MAX_QUANTITY + 1},
     (f"The quantity {server.MAX_QUANTITY + 1} cannot be used",
      f"at most {server.MAX_QUANTITY}", "get_product")),
]
for _tool, _more in (("get_product", {}), ("alternatives", {}), ("goes_with", {}),
                     ("compare_offers", {"quantity": 10})):
    ERROR_CASES += [
        (_tool, {"product_id": NO_PRODUCT, **_more},
         (f"There is no product {NO_PRODUCT}", "search_products")),
        (_tool, {"product_id": "tile 17", **_more},
         ("'tile 17' is not a product id", "the letter P and three digits, such as P017",
          "search_products")),
    ]

# A call of each tool that succeeds on the store. On a store that cannot be
# opened, each one must fail with the message for an internal fault.
VALID_CALLS = {
    "search_products": {"text": "tile"},
    "get_product": {"product_id": ANY_PRODUCT},
    "alternatives": {"product_id": ANY_PRODUCT},
    "goes_with": {"product_id": ANY_PRODUCT},
    "list_jobs": {},
    "materials_for_job": {"job_id": SIZED_JOB, "size": 6},
    "compare_offers": {"product_id": ANY_PRODUCT, "quantity": 10},
    "single_source_products": {},
    "price_changes": {},
}


# --------------------------------------------------------------------------
# The server, through the in-memory client
# --------------------------------------------------------------------------

def role_of(tool: str) -> str:
    """The role a tool is tested in: the one a model would call it in."""
    return server.PUBLIC if tool in CUSTOMER_TOOLS else server.OWNER


def connected(role: str, work, store: Path = STORE):
    """Run `await work(client)` with a client connected in memory to a server
    built for one role, and return what it returned."""
    async def main():
        async with Client(server.build_server(store, role)) as client:
            return await work(client)
    return anyio.run(main)


@functools.cache
def listing(role: str) -> dict:
    """The tool list of a role as the client sees it: the tools by name, in
    the order the server gave them."""
    async def work(client):
        return {tool.name: tool for tool in (await client.list_tools()).tools}
    return connected(role, work)


def calls(tool: str, arguments: list[dict], role: str | None = None, store: Path = STORE):
    """Call one tool once for each set of arguments, on one connection. A
    failing tool does not raise: its result says so."""
    async def work(client):
        return [await client.call_tool(tool, one) for one in arguments]
    return connected(role or role_of(tool), work, store)


def call(tool: str, arguments: dict, role: str | None = None, store: Path = STORE):
    """One tool call."""
    return calls(tool, [arguments], role, store)[0]


def text_of(result) -> str:
    """Everything a result gives the model as text."""
    return "\n".join(block.text for block in result.content)


# --------------------------------------------------------------------------
# The output schema
# --------------------------------------------------------------------------

def closed(schema):
    """A copy of a JSON schema in which no object may hold a field the schema
    does not name. The schemas of the server leave that open, and a result
    with a field no description covers would otherwise pass."""
    schema = copy.deepcopy(schema)

    def close(node) -> None:
        if isinstance(node, dict):
            if "properties" in node:
                node.setdefault("additionalProperties", False)
            for inner in node.values():
                close(inner)
        elif isinstance(node, list):
            for inner in node:
                close(inner)

    close(schema)
    return schema


@functools.cache
def validator(tool: str, role: str):
    """What checks a result against the output schema of a tool, as the tool
    list of a role gives it. The schema itself is checked first."""
    schema = closed(listing(role)[tool].output_schema)
    validator_class = validator_for(schema)
    validator_class.check_schema(schema)
    return validator_class(schema)


def schema_problems(tool: str, structured, role: str | None = None) -> list[str]:
    """How a result differs from the output schema of its tool. Empty when it
    fits."""
    return [f"{'/'.join(str(part) for part in error.absolute_path) or 'the result'}: "
            f"{error.message}"
            for error in validator(tool, role or role_of(tool)).iter_errors(structured)]


class ToolCase(unittest.TestCase):
    """A test case that calls tools."""

    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        # The server logs every failed call, and many calls here fail on
        # purpose.
        logging.disable(logging.CRITICAL)
        cls.addClassCleanup(logging.disable, logging.NOTSET)

    def answers(self, tool: str, arguments: list[dict]) -> list[dict]:
        """The structured results of calls that must succeed, one for each
        set of arguments. Each is checked against the output schema of the
        tool, and the text the model reads must be the same data."""
        found = []
        for sent, result in zip(arguments, calls(tool, arguments)):
            with self.subTest(tool=tool, **sent):
                self.assertFalse(result.is_error, text_of(result))
                self.assertEqual(schema_problems(tool, result.structured_content), [])
                self.assertEqual(json.loads(text_of(result)), result.structured_content)
            found.append(result.structured_content)
        return found

    def answer(self, tool: str, **arguments) -> dict:
        """The structured result of one call that must succeed."""
        return self.answers(tool, [arguments])[0]

    def refusal(self, tool: str, **arguments) -> str:
        """The message of a call that must give an error result."""
        result = call(tool, arguments)
        self.assertTrue(result.is_error, f"{tool} answered {result.structured_content}")
        self.assertIsNone(result.structured_content)
        message = text_of(result)
        self.assertTrue(message.startswith(f"Error executing tool {tool}: "), message)
        return message
