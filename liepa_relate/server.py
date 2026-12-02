"""The MCP server: six customer tools (Step 3.2) and three owner tools
(Step 3.3).

Run from the repository root:

    python -m liepa_relate.server

It serves over stdio and does not return: it waits for an MCP client on
stdin. Stdout carries protocol messages only, and everything else goes to
stderr.

    --store PATH      the store file, default store/liepa-relate.rl
    --role ROLE       public or owner, default public
    --call-log PATH   a file that gets one JSON line for every tool call.
                      Without the option nothing is logged

The public role has the six customer tools. The owner role has the same six,
and after them the three tools that read purchase data. The role is chosen
when the process starts and nothing changes it afterwards. docs/security.md
says what this boundary is and what it is not.

The reader of every tool name, description, result and error message in this
file is a language model in the middle of a conversation, with a customer in
the public role and with the shop owner in the owner role. It cannot see
this code. Those texts are its whole manual.

How the server is built, following docs/mcp-notes.md:

- A tool opens the store read-only, runs its queries and closes the store
  again, all inside the tool function. No connection and no other state is
  kept between two calls.
- A tool holds no Cypher. It runs the queries in queries/ by name, through
  liepa_relate.queries.run, and every value from the model is a query
  parameter.
- A tool checks no role. The boundary is in two other places. The owner
  tools are registered in the owner role only, so in the public role they do
  not exist. And the public role may run customer queries only:
  liepa_relate.queries refuses an owner query before it reaches Relate, so a
  tool wired to the wrong query fails instead of showing purchase data.
- Names, notes, item codes and descriptions from the files are data. They
  are returned as values of fields and never put into a sentence the server
  writes. Such a sentence holds only numbers and ids that were checked
  against their pattern.

The call log of --call-log is for the test of Step 4: it records which tools
an assistant really called, from the server's side. A line holds the time,
the role, the tool, the arguments, whether the call succeeded, how many items
it returned and how long it took. It never holds a result, because what the
owner tools return is confidential. The arguments are stored as they were
sent, so in the owner role the log does say which product and quantity were
asked about.

Needs the mcp and relate-db packages pinned in requirements.txt.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from typing import Annotated, Any

import relate
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from liepa_relate import queries, schema
from liepa_relate.text import fold

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STORE = ROOT / "store" / "liepa-relate.rl"
LOADER_COMMAND = "python -m liepa_relate.loader"

PUBLIC = "public"
OWNER = "owner"
ROLES = (PUBLIC, OWNER)
# The sides of the graph whose queries a role may run.
ROLE_SIDES = {PUBLIC: (queries.CUSTOMER,), OWNER: (queries.CUSTOMER, queries.OWNER)}

DEFAULT_LIMIT = 10
MAX_LIMIT = 25
# Longer than any product name. It also keeps a search far below what the
# full-text index accepts: 256 characters in a word, about a thousand words.
MAX_SEARCH_LENGTH = 200
# The largest size of a job, in its size unit. Relate rounds a quantity up
# with toInteger(), which gives a wrong number without an error once the
# quantity passes the largest 64-bit integer.
MAX_SIZE = 10000
# The largest quantity compare_offers takes, in the product's unit. Far above
# any order of the shop, and low enough for a total to keep its cents.
MAX_QUANTITY = 1000000

PRODUCT_ID = re.compile(r"P[0-9]{3}")
JOB_ID = re.compile(r"J[0-9]{2}")
SUPPLIER_ID = re.compile(r"S[0-9]")

# The one statement of the server that is not a query in queries/. It runs
# once at start, before any tool exists, and reads no data.
LABELS_IN_STORE = "CALL db.labels() YIELD label RETURN label"

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)

INSTRUCTIONS = (
    "This server is the product catalogue of a demo home repair shop in Latvia. "
    "All data is invented for the demo: there is no real shop, product or price behind it. "
    "Product ids look like P017 and come from search_products. "
    "Job ids look like J01 and come from list_jobs. "
    "Prices are retail prices in euros and include VAT. "
    "Units are gab (piece), iepak (pack), m, m2, kg and l."
)

INTERNAL_FAILURE = (
    "The catalogue could not be read because of a fault inside the server. The arguments "
    "of the call are not the cause, so changing them will not help. Tell the customer "
    "that the catalogue is not available at the moment."
)

# What the owner role adds. The public role never sends or returns any of it.
OWNER_INSTRUCTIONS = (
    "This connection is for the shop owner. It has three more tools, which read the "
    "shop's purchase data: compare_offers, single_source_products and price_changes. "
    "What they return is confidential: supplier names, purchase prices and landed costs "
    "are for the owner and not for customers. Supplier ids look like S2. "
    "Landed costs are in euros without VAT, and they rest on fixed demo values for "
    "exchange rates, freight and duty, which every result with a landed cost states."
)

OWNER_INTERNAL_FAILURE = (
    "The purchase data could not be read because of a fault inside the server. The "
    "arguments of the call are not the cause, so changing them will not help. Tell the "
    "owner that the purchase data is not available at the moment."
)

ASSUMPTIONS_STATEMENT = (
    "The exchange rates, freight percentages and duty in this block are fixed demo values "
    "and not real or current rates. A landed cost is the supplier's price for one unit of "
    "the product, converted to euros at the exchange rate, plus freight, plus duty on "
    "price and freight. VAT is not included."
)

log =logging.getLogger("liepa_relate.server")


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------

class Product(BaseModel):
    product_id: str = Field(
        description="The id of the product, such as P017. The other product tools take it.")
    name_lv: str = Field(description="The name in Latvian.")
    name_en: str = Field(description="The name in English.")
    unit: str = Field(
        description="The unit the product is sold in and priced by: gab (piece), "
                    "iepak (pack), m, m2, kg or l.")
    pack_size: str | None = Field(
        description="What one pack holds, such as 200 gab. Null unless the unit is iepak.")
    retail_price_eur: float = Field(
        description="The price of one unit in euros, VAT included.")
    in_stock: bool = Field(description="Whether the shop has the product in stock now.")


class Category(BaseModel):
    category_id: str = Field(description="The id of the category, such as C03.")
    name_lv: str = Field(description="The name in Latvian.")
    name_en: str = Field(description="The name in English.")


class ProductSearch(BaseModel):
    searched_words: list[str] = Field(
        description="The words that were searched for: the text in lower case, without "
                    "diacritics and punctuation. A product is found when its names "
                    "contain every one of them.")
    count: int = Field(description="How many products are in the list.")
    more_available: bool = Field(
        description="True when more products match than the limit allowed in the list.")
    hint: str | None = Field(
        description="How to search again, when the list was cut short or is empty. "
                    "Null otherwise.")
    products: list[Product] = Field(
        description="The products found. Those where every searched word begins a word "
                    "of the name come first, then by product_id.")


class ProductDetails(Product):
    category_path: list[Category] = Field(
        description="The categories the product is in, from the top-level category down "
                    "to the product's own.")
    stock_note: str | None = Field(
        description="Set when the product is out of stock: says so and names the tool "
                    "that finds a replacement. Null when it is in stock.")


class RelatedProduct(Product):
    note: str | None = Field(
        description="A remark from the catalogue on how this product relates to the "
                    "product asked about.")


class Alternatives(BaseModel):
    product: Product = Field(description="The product that was asked about.")
    count: int = Field(description="How many alternatives are in the list.")
    alternatives: list[RelatedProduct] = Field(
        description="The products that can replace it. Those in stock come first, then "
                    "by product_id. Each note says how the alternative differs.")


class GoesWith(BaseModel):
    product: Product = Field(description="The product that was asked about.")
    count: int = Field(description="How many products are in the list.")
    goes_with: list[RelatedProduct] = Field(
        description="The products normally needed together with it, by product_id. Each "
                    "note says why it is needed.")


class Job(BaseModel):
    job_id: str = Field(
        description="The id of the job, such as J01. materials_for_job takes it.")
    name_lv: str = Field(description="The name in Latvian.")
    name_en: str = Field(description="The name in English.")
    size_unit: str | None = Field(
        description="The unit of the size that materials_for_job needs for this job, "
                    "such as m2. Null for a job that has no size.")
    description_en: str = Field(
        description="What the job covers and what its size measures, in English.")


class JobList(BaseModel):
    count: int = Field(description="How many jobs are in the list.")
    jobs: list[Job] = Field(description="Every job, by job_id.")


class MaterialLine(BaseModel):
    product_id: str = Field(description="The id of the product, such as P017.")
    name_lv: str = Field(description="The name in Latvian.")
    name_en: str = Field(description="The name in English.")
    quantity_needed: float = Field(
        description="How much of the product the job uses at this size, in the "
                    "product's unit.")
    quantity: int = Field(
        description="How many units to buy: quantity_needed rounded up to whole units.")
    unit: str = Field(
        description="The unit the product is sold in and priced by: gab (piece), "
                    "iepak (pack), m, m2, kg or l.")
    pack_size: str | None = Field(
        description="What one pack holds, such as 200 gab. Null unless the unit is iepak.")
    retail_price_eur: float = Field(
        description="The price of one unit in euros, VAT included.")
    line_cost_eur: float = Field(
        description="quantity times retail_price_eur, in euros, VAT included.")
    in_stock: bool = Field(description="Whether the shop has the product in stock now.")
    note: str | None = Field(
        description="A remark from the catalogue on this line, such as what the quantity "
                    "is based on or that the product is a tool.")


class JobMaterials(BaseModel):
    job_id: str = Field(description="The id of the job, such as J01.")
    name_lv: str = Field(description="The name of the job in Latvian.")
    name_en: str = Field(description="The name of the job in English.")
    size: float | None = Field(
        description="The size the quantities were worked out for. Null for a job that "
                    "has no size.")
    size_unit: str | None = Field(
        description="The unit of size, such as m2. Null for a job that has no size.")
    size_note: str | None = Field(
        description="Set for a job that has no size: says that the size was not used. "
                    "Null otherwise.")
    count: int = Field(description="How many lines are in the list.")
    total_cost_eur: float = Field(
        description="The sum of line_cost_eur over all lines, in euros, VAT included.")
    lines: list[MaterialLine] = Field(
        description="One line per product the job needs, by product_id.")


# The results of the owner tools. Only the owner role registers a tool that
# returns one of them.

class ComparedOffer(BaseModel):
    supplier_id: str = Field(description="The id of the supplier, such as S2.")
    supplier_name: str = Field(description="The name of the supplier.")
    item_code: str = Field(
        description="The supplier's own code for the item, as its price list writes it. "
                    "An order to the supplier names this code.")
    unit_price: float = Field(
        description="The supplier's price for one supplier_unit, in currency, as its "
                    "price list gives it.")
    currency: str = Field(description="The currency of unit_price: USD or CNY.")
    supplier_unit: str = Field(
        description="What the supplier sells and prices the item by, in the supplier's "
                    "words, such as carton or pc. It is often not the product's unit.")
    moq_product_units: float = Field(
        description="The minimum order quantity: the least the supplier accepts in one "
                    "order, converted to the product's unit.")
    lead_time_days: int = Field(
        description="The supplier's lead time in days, as its price list states it.")
    landed_cost_eur: float = Field(
        description="The landed cost of one unit of the product, in euros without VAT. "
                    "It is not rounded.")
    total_landed_cost_eur: float = Field(
        description="landed_cost_eur times the quantity asked, in euros without VAT, "
                    "rounded to cents.")
    orderable: bool = Field(
        description="True when the quantity asked reaches the minimum order, so that "
                    "the offer can be ordered. False when moq_product_units is above the "
                    "quantity.")


class SupplierAssumptions(BaseModel):
    supplier_id: str = Field(description="The id of the supplier, such as S2.")
    supplier_name: str = Field(description="The name of the supplier.")
    currency: str = Field(description="The currency the supplier prices in: USD or CNY.")
    eur_per_currency_unit: float = Field(
        description="The exchange rate used: euros for one unit of currency.")
    freight_pct: float = Field(
        description="Freight, as a percentage added to the supplier's price. It differs "
                    "from supplier to supplier, because their delivery terms differ.")
    duty_pct: float = Field(
        description="Import duty, as a percentage added to the price with freight.")


class Assumptions(BaseModel):
    statement: str = Field(
        description="Says that the values below are fixed demo values and not real "
                    "rates, and how a landed cost is made from them.")
    suppliers: list[SupplierAssumptions] = Field(
        description="The values behind the landed costs of each supplier that has an "
                    "offer in this result, by supplier_id.")


class OfferComparison(BaseModel):
    product: Product = Field(
        description="The product that was asked about. Its unit is the unit of quantity. "
                    "Its retail price includes VAT, and landed costs do not.")
    quantity: float = Field(
        description="The quantity that was asked about, in the product's unit.")
    count: int = Field(description="How many offers are in the list.")
    orderable_count: int = Field(
        description="How many of them can be ordered at this quantity.")
    summary: str = Field(
        description="One line on where to buy: which offer is the cheapest that can be "
                    "ordered at this quantity, or that none can be ordered and what the "
                    "smallest minimum order is, or that the shop has no supplier for "
                    "the product.")
    cheapest_orderable: ComparedOffer | None = Field(
        description="The cheapest offer that can be ordered at this quantity, repeated "
                    "from offers. Null when no offer can be ordered.")
    smallest_moq_product_units: float | None = Field(
        description="The smallest minimum order among the offers, in the product's "
                    "unit. Null when there are no offers.")
    offers: list[ComparedOffer] = Field(
        description="Every offer on a supplier's current price list, cheapest landed "
                    "cost first, then by supplier_id and item_code. An offer that cannot "
                    "be ordered at this quantity is listed too, with orderable false.")
    assumptions: Assumptions = Field(
        description="What the landed costs in this result rest on.")


class SingleSourceProduct(BaseModel):
    product_id: str = Field(description="The id of the product, such as P017.")
    name_lv: str = Field(description="The name in Latvian.")
    name_en: str = Field(description="The name in English.")


class SingleSourceSupplier(BaseModel):
    supplier_id: str = Field(description="The id of the supplier, such as S2.")
    supplier_name: str = Field(description="The name of the supplier.")
    count: int = Field(
        description="How many products the shop can buy from this supplier only.")
    products: list[SingleSourceProduct] = Field(
        description="Those products, by product_id.")


class SingleSourceProducts(BaseModel):
    count: int = Field(
        description="How many products have one supplier only, over all suppliers.")
    supplier_count: int = Field(description="How many suppliers are in the list.")
    suppliers: list[SingleSourceSupplier] = Field(
        description="The suppliers that are the only source of a product, by "
                    "supplier_id, each with its products.")


class PriceChange(BaseModel):
    supplier_id: str = Field(description="The id of the supplier, such as S2.")
    supplier_name: str = Field(description="The name of the supplier.")
    item_code: str = Field(
        description="The supplier's own code for the item, the same on both price lists.")
    product_id: str = Field(
        description="The id of the shop's product the item is, such as P017.")
    name_en: str = Field(description="The name of that product in English.")
    previous_unit_price: float = Field(
        description="The price on the supplier's previous price list, in currency, for "
                    "one unit as the supplier sells the item.")
    unit_price: float = Field(
        description="The price on the supplier's current price list, in currency, for "
                    "the same unit.")
    currency: str = Field(description="The currency of both prices: USD or CNY.")
    change_pct: float = Field(
        description="The change from previous_unit_price to unit_price in percent, "
                    "rounded to two decimals. Positive for a rise, negative for a cut.")
    previous_valid_from: str = Field(
        description="The date from which the previous price list applied, as YYYY-MM-DD.")
    valid_from: str = Field(
        description="The date from which the current price list applies, as YYYY-MM-DD.")


class PriceChanges(BaseModel):
    count: int = Field(description="How many price changes are in the list.")
    rise_count: int = Field(description="How many of them are rises.")
    cut_count: int = Field(description="How many of them are cuts.")
    changes: list[PriceChange] = Field(
        description="One entry per item whose price changed, from the largest rise to "
                    "the largest cut, then by supplier_id and item_code.")


# --------------------------------------------------------------------------
# The store
# --------------------------------------------------------------------------

class StoreProblem(Exception):
    """The store cannot be served. The message says why and what to do."""


def check_store(path: Path) -> None:
    """Open the store read-only once, look at its labels and close it again.

    Raises StoreProblem when the store is missing, cannot be opened or does
    not hold the graph of docs/graph-schema.md.
    """
    if not path.exists():
        raise StoreProblem(f"store not found at {path}. Build it with: {LOADER_COMMAND}")
    try:
        conn = relate.connect(str(path), read_only=True)
    except relate.Error as error:
        raise StoreProblem(
            f"the store at {path} cannot be opened read-only ({error}). If the loader is "
            "running, start the server again when it has finished.") from error
    try:
        found = {row["label"] for row in conn.execute(LABELS_IN_STORE).fetchall()}
    except relate.Error as error:
        raise StoreProblem(f"the store at {path} cannot be read ({error}). "
                           f"Build it again with: {LOADER_COMMAND}") from error
    finally:
        conn.close()
    if not found:
        raise StoreProblem(f"the store at {path} is empty. Build it with: {LOADER_COMMAND}")
    missing = [label for label in schema.LABELS if label not in found]
    if missing:
        raise StoreProblem(f"the store at {path} holds no {', '.join(missing)} nodes. "
                           f"Build it again with: {LOADER_COMMAND}")


class Store:
    """Where the store is, and the sides whose queries may be run on it.

    It holds no connection. Each tool call opens its own, because a Relate
    connection belongs to the thread that opened it and a tool runs on a
    different thread each time (docs/mcp-notes.md).
    """

    def __init__(self, path: Path, role: str) -> None:
        self.path = path
        self.sides = ROLE_SIDES[role]

    @contextmanager
    def reading(self, failure: str = INTERNAL_FAILURE
                ) -> Iterator[Callable[..., list[dict]]]:
        """Open the store read-only for one tool call.

        Gives liepa_relate.queries.run, bound to the connection and to the
        sides of the role: `run(name, parameters)` returns the rows.

        A ToolError raised inside the block passes through to the model.
        Anything else is an internal failure: a store that cannot be opened,
        a query that Relate refuses, an owner query run from the public role.
        Its detail is logged to stderr, and the model gets `failure`, a short
        message without a path, a query or a traceback.
        """
        try:
            conn = relate.connect(str(self.path), read_only=True)
            try:
                yield partial(queries.run, conn, sides=self.sides)
            finally:
                conn.close()
        except ToolError:
            raise
        except Exception:
            log.exception("A tool call failed inside the server")
            raise ToolError(failure) from None


# --------------------------------------------------------------------------
# The call log
# --------------------------------------------------------------------------

class CallLogProblem(Exception):
    """The call log cannot be written. The message says why and what to do."""


class CallLog:
    """The file of --call-log: one JSON line for every tool call.

    A line says what was asked and how it went, and never what was returned.
    The file is opened for each line and closed again, so a line is on disk
    when its call has been answered, and two servers can write one file.
    """

    def __init__(self, path: Path, role: str) -> None:
        self.path = Path(path)
        self.role = role

    def check(self) -> None:
        """Open the file for appending once, which creates it when it is not
        there, and close it again. Raises CallLogProblem when that fails."""
        try:
            with self.path.open("a", encoding="utf-8"):
                pass
        except OSError as error:
            raise CallLogProblem(
                f"the call log {self.path} cannot be written ({error}). Give --call-log "
                "the path of a file in a folder that exists, or leave the option "
                "out.") from error

    def write(self, started: datetime, tool: str, arguments: dict[str, Any], ok: bool,
              items: int, duration_ms: float) -> None:
        """Append the line of one call. A line that cannot be written is
        reported on stderr, and the call is answered all the same."""
        line = json.dumps({
            "time": started.isoformat(timespec="milliseconds"),
            "role": self.role,
            "tool": tool,
            "arguments": arguments,
            "ok": ok,
            "items": items,
            "duration_ms": round(duration_ms, 1),
        }, ensure_ascii=False, default=str)
        try:
            with self.path.open("a", encoding="utf-8", newline="\n") as file:
                file.write(line + "\n")
        except OSError:
            log.exception("A tool call could not be written to the call log")


def items_returned(result) -> int:
    """How many items a call that succeeded returned: the count of the list
    in its result, and 1 for a tool that returns one thing, as get_product
    does."""
    structured = getattr(result, "structured_content", None)
    if not isinstance(structured, dict):
        return 0
    count = structured.get("count")
    return count if type(count) is int else 1


class LoggingServer(MCPServer):
    """An MCPServer that writes every tool call to a call log.

    The SDK passes every tools/call request through call_tool: also one for
    a tool that does not exist, and one whose arguments are refused before
    the tool runs. Those calls are logged too, as calls that failed.
    """

    def __init__(self, *args, call_log: CallLog, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.call_log = call_log

    async def call_tool(self, name: str, arguments: dict[str, Any], context=None):
        started = datetime.now(timezone.utc)
        clock = time.perf_counter()
        ok, items = False, 0
        try:
            result = await super().call_tool(name, arguments, context)
            ok = not getattr(result, "is_error", False)
            items = items_returned(result) if ok else 0
            return result
        finally:
            self.call_log.write(started, name, arguments, ok, items,
                                (time.perf_counter() - clock) * 1000)


# --------------------------------------------------------------------------
# What the model sent
# --------------------------------------------------------------------------

def quoted(value: str) -> str:
    """A value the model sent, as an error message repeats it."""
    return repr(value if len(value) <= 40 else value[:40] + "...")


def product_id_of(value: str) -> str:
    product_id = value.strip().upper()
    if not PRODUCT_ID.fullmatch(product_id):
        raise ToolError(
            f"{quoted(value)} is not a product id. A product id is the letter P and three "
            "digits, such as P017. Find the id of a product with search_products.")
    return product_id


def job_id_of(value: str) -> str:
    job_id = value.strip().upper()
    if not JOB_ID.fullmatch(job_id):
        raise ToolError(
            f"{quoted(value)} is not a job id. A job id is the letter J and two digits, "
            "such as J01. Find the id of a job with list_jobs.")
    return job_id


def search_words(text: str) -> list[str]:
    """The words of a search text as the query search_products takes them.

    The text is folded as Product.search_text is. Then every character that
    is not a letter or a digit becomes a space. That removes all the
    characters docs/relate-notes.md lists as breaking a full-text search,
    and the wildcards * and ? with them. A word is kept once.
    """
    folded = fold(text)
    cleaned = "".join(char if char.isalnum() else " " for char in folded)
    return list(dict.fromkeys(cleaned.split()))


def product_row(run, product_id: str) -> dict:
    """The row of get_product for a product, or the error for an unknown id."""
    rows = run("get_product", {"product_id": product_id})
    if not rows:
        raise ToolError(
            f"There is no product {product_id}. Find the id of a product with "
            "search_products.")
    return rows[0]


def fields_of(model: type[BaseModel], row: dict) -> dict:
    """The columns of a query row that a result model has a field for."""
    return {name: row[name] for name in model.model_fields if name in row}


def number(value: float) -> str:
    """A quantity or a size as a sentence of the server shows it: 144.0 is
    144. Ten digits, so that 1000001 is not shown as 1e+06."""
    return f"{value:.10g}"


def supplier_id_of(offer: ComparedOffer) -> str:
    """The supplier id of an offer, for a sentence the server writes. An id
    comes from the files, so it is checked against its pattern first. One
    that does not fit is a fault of the store, and the call fails."""
    if not SUPPLIER_ID.fullmatch(offer.supplier_id):
        raise ValueError(f"{offer.supplier_id!r} is not a supplier id")
    return offer.supplier_id


def where_to_buy(offers: list[ComparedOffer], quantity: float) -> str:
    """The summary line of compare_offers. `offers` is cheapest first."""
    if not offers:
        return ("The shop has no supplier for this product: no current price list has "
                "an offer for it.")
    asked = number(quantity)
    places = [place for place, offer in enumerate(offers, start=1) if offer.orderable]
    if not places:
        smallest = min(offers, key=lambda offer: offer.moq_product_units)
        return (f"No offer can be ordered at a quantity of {asked}: every minimum order "
                "is above it. The smallest minimum order is "
                f"{number(smallest.moq_product_units)}, at supplier "
                f"{supplier_id_of(smallest)}.")
    place = places[0]
    best = offers[place - 1]
    line = (f"The cheapest offer that can be ordered at a quantity of {asked} is offer "
            f"{place} in the list, from supplier {supplier_id_of(best)}: "
            f"{best.total_landed_cost_eur:.2f} EUR landed for the whole quantity.")
    if place == 2:
        line += (" The one cheaper offer cannot be ordered, because its minimum order is "
                 "above the quantity.")
    elif place > 2:
        line += (f" The {place - 1} cheaper offers cannot be ordered, because their "
                 "minimum orders are above the quantity.")
    return line


# --------------------------------------------------------------------------
# The tools
# --------------------------------------------------------------------------

def register_customer_tools(server: MCPServer, store: Store) -> None:
    """Add the six customer tools to a server. Both roles have them, and they
    return the same in both.

    The tool list keeps the order of the functions below.
    """

    @server.tool(annotations=READ_ONLY)
    def search_products(
        text: Annotated[str, Field(
            max_length=MAX_SEARCH_LENGTH,
            description="Words from the name of the product, in Latvian or English, "
                        "with or without diacritics. Use word stems in both languages: "
                        "nail, not nails. Example: flīz")],
        limit: Annotated[int, Field(
            ge=1, le=MAX_LIMIT,
            description=f"The largest number of products to return, from 1 to "
                        f"{MAX_LIMIT}. Example: 10")] = DEFAULT_LIMIT,
    ) -> ProductSearch:
        """Find products in the shop's catalogue by words from their name.

        Use it first whenever a customer names or describes a product. It is the only
        way to get a product id, which the other product tools take. Do not use it for
        a product whose id you already have (get_product), or to find what a repair job
        needs (list_jobs, then materials_for_job).

        Names are stored in Latvian and in English, and both are searched. Capital
        letters and diacritics do not matter. A product is found when its names contain
        every word you send. The search knows no grammar, so a word in another form
        finds nothing: nails does not find "Wire nail", and flīzes does not find
        "flīze". So send the stem of each word, in either language: nail, flīz. Start
        with one or two words and add a word only to narrow a long list.

        Returns the products found, each with product_id, name_lv, name_en, unit,
        pack_size, retail_price_eur (for one unit, VAT included) and in_stock. Products
        where every word begins a word of the name come first, then by product_id.
        count is the number of products listed. When more products match than the
        limit, more_available is true and hint says how to narrow the search. A search
        that finds nothing returns an empty list, not an error.
        """
        words = search_words(text)
        if not words:
            raise ToolError(
                "The search text holds no letter and no digit, so there is nothing to "
                "search for. Send one or more words from a product name, such as flīz "
                "or tile adhesive.")
        with store.reading() as run:
            # One more than the limit, to learn whether the limit cut the list.
            rows = run("search_products", {"text": " ".join(words), "limit": limit + 1})
            more_available = len(rows) > limit
            hint = None
            if more_available:
                hint = (f"More than {limit} products match, and the list was cut at "
                        f"{limit}. Add a word to narrow the search, such as a colour, a "
                        "material or a size.")
                if limit < MAX_LIMIT:
                    hint += f" Or call again with a higher limit, at most {MAX_LIMIT}."
            elif not rows:
                hint = ("No product has every searched word in its names. Search with "
                        "fewer words, or with a shorter stem: leave off a plural or "
                        "another ending, as in nail for nails. Or search with the word "
                        "in the other language, Latvian or English.")
            products = [Product(**fields_of(Product, row)) for row in rows[:limit]]
            return ProductSearch(searched_words=words, count=len(products),
                                 more_available=more_available, hint=hint,
                                 products=products)

    @server.tool(annotations=READ_ONLY)
    def get_product(
        product_id: Annotated[str, Field(
            description="The id of the product: the letter P and three digits. It comes "
                        "from search_products. Example: P017")],
    ) -> ProductDetails:
        """Look up one product by its id: names, unit, pack size, retail price, stock
        status and category.

        Use it when you have a product id and need its current price, whether it is in
        stock, or the category it belongs to. Do not use it to find a product by name:
        search_products does that, and its results already carry the price and the
        stock status.

        Returns product_id, name_lv, name_en, unit, pack_size, retail_price_eur (for
        one unit, VAT included), in_stock and category_path, which lists the product's
        categories from the top-level category down to its own. When the product is out
        of stock, stock_note says so and names the tool that finds a replacement.
        Otherwise stock_note is null.
        """
        product_id = product_id_of(product_id)
        with store.reading() as run:
            row = product_row(run, product_id)
            stock_note = None
            if not row["in_stock"]:
                stock_note = (f"Product {product_id} is out of stock. Call alternatives "
                              f"with product_id {product_id} to find products that can "
                              "replace it.")
            return ProductDetails(**fields_of(ProductDetails, row), stock_note=stock_note)

    @server.tool(annotations=READ_ONLY)
    def alternatives(
        product_id: Annotated[str, Field(
            description="The id of the product to replace: the letter P and three "
                        "digits. It comes from search_products. Example: P002")],
    ) -> Alternatives:
        """List the products that can replace a product.

        Use it when a product is out of stock, or when the customer wants something
        similar, such as another colour, size or price. Do not use it for products that
        are bought together with this one: goes_with does that.

        Returns the product asked about and its alternatives, each with product_id,
        name_lv, name_en, unit, pack_size, retail_price_eur (for one unit, VAT
        included), in_stock and a note that says how it differs. Alternatives that are
        in stock come first, then by product_id. count is the number of alternatives.
        An empty list means the catalogue names no alternative for this product. That
        is an answer, not an error.
        """
        product_id = product_id_of(product_id)
        with store.reading() as run:
            product = Product(**fields_of(Product, product_row(run, product_id)))
            rows = run("alternatives", {"product_id": product_id})
            found = [RelatedProduct(**fields_of(RelatedProduct, row)) for row in rows]
            return Alternatives(product=product, count=len(found), alternatives=found)

    @server.tool(annotations=READ_ONLY)
    def goes_with(
        product_id: Annotated[str, Field(
            description="The id of the product the customer is buying: the letter P and "
                        "three digits. It comes from search_products. Example: P001")],
    ) -> GoesWith:
        """List the products a customer normally also needs when buying a product, such
        as the adhesive and the grout for a tile.

        Use it once the customer has chosen a product, to say what else the work needs.
        The link has a direction: a tile leads to its adhesive, and the adhesive does
        not lead back to the tile. Do not use it to find a replacement for a product
        (alternatives), or the whole materials list of a repair job (list_jobs, then
        materials_for_job).

        Returns the product asked about and the products that go with it, each with
        product_id, name_lv, name_en, unit, pack_size, retail_price_eur (for one unit,
        VAT included), in_stock and a note that says why it is needed. The list is
        ordered by product_id, and count is its length. An empty list means the
        catalogue names nothing that goes with this product. That is an answer, not an
        error.
        """
        product_id = product_id_of(product_id)
        with store.reading() as run:
            product = Product(**fields_of(Product, product_row(run, product_id)))
            rows = run("goes_with", {"product_id": product_id})
            found = [RelatedProduct(**fields_of(RelatedProduct, row)) for row in rows]
            return GoesWith(product=product, count=len(found), goes_with=found)

    @server.tool(annotations=READ_ONLY)
    def list_jobs() -> JobList:
        """List the repair jobs the shop has a materials list for, such as tiling a
        bathroom floor.

        Use it when a customer describes a piece of work and asks what it takes or what
        it costs. Pick the job that fits and pass its job_id to materials_for_job. Call
        it before materials_for_job, because a job id cannot be guessed. Do not use it
        to find a single product: search_products does that. It takes no arguments.

        Returns every job with job_id, name_lv, name_en, size_unit and description_en,
        ordered by job_id. count is the number of jobs. size_unit is the unit of the
        size that materials_for_job needs for the job, such as m2. It is null for a job
        that has no size. description_en says what the job covers and what its size
        measures.
        """
        with store.reading() as run:
            jobs = [Job(**fields_of(Job, row)) for row in run("list_jobs")]
            return JobList(count=len(jobs), jobs=jobs)

    @server.tool(annotations=READ_ONLY)
    def materials_for_job(
        job_id: Annotated[str, Field(
            description="The id of the job: the letter J and two digits. It comes from "
                        "list_jobs. Example: J01")],
        size: Annotated[float | None, Field(
            description="The size of the job, in the size_unit that list_jobs gives for "
                        f"it. Greater than 0 and at most {MAX_SIZE}. Leave it out for a "
                        "job whose size_unit is null. Example: 6 for a floor of 6 m2")
        ] = None,
    ) -> JobMaterials:
        """Work out what a repair job needs at a given size, and what that costs at
        retail prices.

        Use it after list_jobs, when a customer asks what to buy for a job or what the
        materials will cost. It knows only the jobs that list_jobs returns. For any
        other work, find the products with search_products and goes_with.

        Returns the job, the size used and one line per product. quantity_needed is
        what the job uses, quantity is that rounded up to whole units to buy, and
        line_cost_eur is quantity times retail_price_eur. total_cost_eur is the sum of
        the lines, in euros with VAT. Each line also has in_stock and a note, which
        says what the quantity is based on or that the product is a tool. Lines are
        ordered by product_id, and count is their number. A job whose size_unit is null
        needs the same materials every time: size is not used, and size_note says so.
        """
        job_id = job_id_of(job_id)
        with store.reading() as run:
            job = next((row for row in run("list_jobs") if row["job_id"] == job_id), None)
            if job is None:
                raise ToolError(f"There is no job {job_id}. Call list_jobs to see the "
                                "jobs and their ids.")
            size_note = None
            if job["size_unit"] is None:
                size_note = "This job has no size: it needs the same materials every time."
                if size is not None:
                    size_note += " The size that was given was not used."
                size = None
            elif size is None:
                raise ToolError(
                    f"Job {job_id} needs a size, and none was given. Call "
                    "materials_for_job again with size: a number greater than 0, in the "
                    "size_unit that list_jobs gives for this job.")
            elif not (math.isfinite(size) and 0 < size <= MAX_SIZE):
                raise ToolError(
                    f"The size {number(size)} cannot be used. Job {job_id} needs a size greater "
                    f"than 0 and at most {MAX_SIZE}, in the size_unit that list_jobs "
                    "gives for this job.")
            # A job without a size has no quantity that depends on it, and the
            # query still takes the parameter.
            rows = run("materials_for_job",
                       {"job_id": job_id, "size": 0.0 if size is None else size})
            lines = [MaterialLine(**fields_of(MaterialLine, row)) for row in rows]
            # Added in cents: a sum of floats can end in ...99999.
            total_cents = sum(round(line.line_cost_eur * 100) for line in lines)
            return JobMaterials(
                job_id=job_id, name_lv=job["name_lv"], name_en=job["name_en"],
                size=size, size_unit=job["size_unit"], size_note=size_note,
                count=len(lines), total_cost_eur=total_cents / 100, lines=lines)


def register_owner_tools(server: MCPServer, store: Store) -> None:
    """Add the three owner tools to a server. Only the owner role calls this,
    so in the public role these tools do not exist.

    The tool list keeps the order of the functions below.
    """

    @server.tool(annotations=READ_ONLY)
    def compare_offers(
        product_id: Annotated[str, Field(
            description="The id of the product to buy: the letter P and three digits. "
                        "It comes from search_products. Example: P021")],
        quantity: Annotated[float, Field(
            description="How much the shop wants to order, in the product's own unit: "
                        "the unit that get_product returns for it, and not the "
                        f"supplier's cartons. Greater than 0 and at most {MAX_QUANTITY}. "
                        "Example: 500")],
    ) -> OfferComparison:
        """Compare the suppliers' current offers for one product at one order quantity:
        where to buy it, and what it costs.

        Use it when the owner asks which supplier is cheapest for a product, what an
        order would cost, or whether a quantity can be ordered at all. Do not use it
        for retail prices (get_product), or to see which purchase prices went up or
        down (price_changes). What it returns is confidential purchase data.

        Landed cost is what one unit of the product costs the shop in euros once it
        has arrived: the supplier's price converted to euros, plus freight and import
        duty, without VAT. Minimum order quantity is the least a supplier accepts in
        one order, given here in the product's unit, and an offer whose minimum is
        above the quantity asked cannot be ordered. The quantity is in the product's
        own unit, the one get_product returns as unit.

        Returns the product and every offer on a current price list, cheapest landed
        cost first. Each has supplier_id, supplier_name, item_code, unit_price and
        currency as the supplier writes them, supplier_unit, moq_product_units,
        lead_time_days, landed_cost_eur for one unit, total_landed_cost_eur for the
        quantity, and orderable. summary names the cheapest offer that can be ordered,
        and cheapest_orderable repeats it. When no offer can be ordered, summary says
        so and gives the smallest minimum order. A product with no offers returns an
        empty list, and summary says the shop has no supplier for it. That is an
        answer, not an error. assumptions holds the exchange rate, freight and duty
        behind the landed costs. They are fixed demo values and not real rates, so
        say that when you give a landed cost.
        """
        product_id = product_id_of(product_id)
        if not (math.isfinite(quantity) and 0 < quantity <= MAX_QUANTITY):
            raise ToolError(
                f"The quantity {number(quantity)} cannot be used. compare_offers needs a "
                f"quantity greater than 0 and at most {MAX_QUANTITY}, in the product's "
                "own unit, which get_product returns as unit.")
        with store.reading(OWNER_INTERNAL_FAILURE) as run:
            product = Product(**fields_of(Product, product_row(run, product_id)))
            rows = run("compare_offers", {"product_id": product_id, "quantity": quantity})
            offers = [ComparedOffer(**fields_of(ComparedOffer, row)) for row in rows]
            listed = {offer.supplier_id for offer in offers}
            assumed = [SupplierAssumptions(**fields_of(SupplierAssumptions, row))
                       for row in run("landed_cost_assumptions")
                       if row["supplier_id"] in listed]
            orderable = [offer for offer in offers if offer.orderable]
            return OfferComparison(
                product=product, quantity=quantity, count=len(offers),
                orderable_count=len(orderable),
                summary=where_to_buy(offers, quantity),
                cheapest_orderable=orderable[0] if orderable else None,
                smallest_moq_product_units=min(
                    (offer.moq_product_units for offer in offers), default=None),
                offers=offers,
                assumptions=Assumptions(statement=ASSUMPTIONS_STATEMENT, suppliers=assumed))

    @server.tool(annotations=READ_ONLY)
    def single_source_products() -> SingleSourceProducts:
        """List the products the shop can buy from one supplier only, grouped by
        supplier.

        Use it when the owner asks about supply risk: which products have no second
        source, or what the shop would lose if one supplier stopped delivering. Do not
        use it to compare prices: compare_offers does that for one product. It takes
        no arguments. What it returns is confidential purchase data.

        A product is listed when exactly one supplier has it on its current price
        list. A product that no supplier has is not listed, because it depends on no
        supplier: compare_offers returns an empty list for it.

        Returns the suppliers that are the only source of some product, by
        supplier_id. Each has supplier_name, its products by product_id with name_lv
        and name_en, and count, the number of those products. At the top, count is
        the number of products over all suppliers and supplier_count the number of
        suppliers.
        """
        with store.reading(OWNER_INTERNAL_FAILURE) as run:
            rows = run("single_source_products")
            names = {row["supplier_id"]: row["supplier_name"] for row in rows}
            suppliers = []
            for supplier_id in sorted(names):
                products = [SingleSourceProduct(**fields_of(SingleSourceProduct, row))
                            for row in rows if row["supplier_id"] == supplier_id]
                suppliers.append(SingleSourceSupplier(
                    supplier_id=supplier_id, supplier_name=names[supplier_id],
                    count=len(products), products=products))
            return SingleSourceProducts(count=len(rows), supplier_count=len(suppliers),
                                        suppliers=suppliers)

    @server.tool(annotations=READ_ONLY)
    def price_changes() -> PriceChanges:
        """List the purchase prices that changed between each supplier's previous
        price list and its current one.

        Use it when the owner asks what got more expensive or cheaper to buy, or how
        much a supplier raised its prices. Do not use it to choose where to buy:
        compare_offers does that. It takes no arguments. What it returns is
        confidential purchase data.

        Returns one entry per item whose price differs between the two lists, from the
        largest rise to the largest cut. Each has supplier_id, supplier_name,
        item_code, the product_id and name_en of the shop's product,
        previous_unit_price and unit_price in the supplier's currency, change_pct
        (positive for a rise, negative for a cut), and previous_valid_from and
        valid_from, the dates from which the two lists apply. count is the number of
        entries, rise_count and cut_count split it. The prices are the suppliers' own,
        for one unit as the supplier sells the item. They are not landed costs and not
        in euros, so compare a price only with the same item's other price. An item
        that is new on the current list, or was dropped from it, is not listed.
        """
        with store.reading(OWNER_INTERNAL_FAILURE) as run:
            changes = [PriceChange(**fields_of(PriceChange, row))
                       for row in run("price_changes")]
            rises = sum(1 for change in changes if change.change_pct > 0)
            return PriceChanges(count=len(changes), rise_count=rises,
                                cut_count=len(changes) - rises, changes=changes)


# --------------------------------------------------------------------------
# The server
# --------------------------------------------------------------------------

# What a role is, besides the sides in ROLE_SIDES: the tools it has, in the
# order they are registered, and the instructions the client reads. A tool
# of a role that is not built into the server is not hidden or switched off.
# It was never registered.
ROLE_TOOLS = {
    PUBLIC: (register_customer_tools,),
    OWNER: (register_customer_tools, register_owner_tools),
}
ROLE_INSTRUCTIONS = {
    PUBLIC: INSTRUCTIONS,
    OWNER: f"{INSTRUCTIONS} {OWNER_INSTRUCTIONS}",
}


def build_server(store_path: Path = DEFAULT_STORE, role: str = PUBLIC,
                 call_log: Path | None = None) -> MCPServer:
    """The server for one store and one role. Building it opens nothing.

    The role decides here, once, which tools are registered and which
    queries they may run. No tool takes a role, and nothing changes the role
    of a server that was built.

    With `call_log`, the server appends a line to that file for every tool
    call. Without it nothing is logged.
    """
    if role not in ROLES:
        raise ValueError(f"{role!r} is not a role: it is {' or '.join(ROLES)}")
    store = Store(Path(store_path), role)
    if call_log is None:
        server = MCPServer("liepa-relate", instructions=ROLE_INSTRUCTIONS[role])
    else:
        server = LoggingServer("liepa-relate", instructions=ROLE_INSTRUCTIONS[role],
                               call_log=CallLog(call_log, role))
    for register in ROLE_TOOLS[role]:
        register(server, store)
    return server


# --------------------------------------------------------------------------
# Starting it
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m liepa_relate.server",
        description="Serve the catalogue of the demo shop to an MCP client over stdio, "
                    "and with --role owner also its purchase data.")
    parser.add_argument("--store", type=Path, default=DEFAULT_STORE, metavar="PATH",
                        help="the store file (default: store/liepa-relate.rl in the "
                             "repository)")
    parser.add_argument("--role", choices=ROLES, default=PUBLIC,
                        help="public serves the six customer tools; owner serves them "
                             "and the three tools that read confidential purchase data "
                             "(default: public)")
    parser.add_argument("--call-log", type=Path, default=None, metavar="PATH",
                        help="append one JSON line for every tool call to this file: "
                             "the time, the role, the tool, the arguments, whether the "
                             "call succeeded, the number of items returned and the "
                             "duration, and never a result (default: nothing is logged)")
    args = parser.parse_args(argv)

    # Stdout belongs to the protocol. The log goes to stderr, and a letter the
    # console cannot show must not stop the server.
    sys.stderr.reconfigure(errors="backslashreplace")
    logging.basicConfig(stream=sys.stderr, level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    try:
        check_store(args.store)
        if args.call_log is not None:
            # A client starts the server in a folder of its own, so the path
            # is made absolute here, once.
            args.call_log = args.call_log.resolve()
            CallLog(args.call_log, args.role).check()
    except (StoreProblem, CallLogProblem) as problem:
        print(f"liepa-relate: {problem}", file=sys.stderr)
        return 1

    build_server(args.store, args.role, args.call_log).run()      # stdio
    return 0


if __name__ == "__main__":
    sys.exit(main())
