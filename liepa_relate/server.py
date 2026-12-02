"""The MCP server: the six customer tools (Step 3.2).

Run from the repository root:

    python -m liepa_relate.server

It serves over stdio and does not return: it waits for an MCP client on
stdin. Stdout carries protocol messages only, and everything else goes to
stderr.

    --store PATH   the store file, default store/liepa-relate.rl
    --role ROLE    public or owner, default public. Only public is built.

The reader of every tool name, description, result and error message in this
file is a language model in the middle of a conversation with a customer. It
cannot see this code. Those texts are its whole manual.

How the server is built, following docs/mcp-notes.md:

- A tool opens the store read-only, runs its queries and closes the store
  again, all inside the tool function. No connection and no other state is
  kept between two calls.
- A tool holds no Cypher. It runs the queries in queries/ by name, through
  liepa_relate.queries.run, and every value from the model is a query
  parameter.
- The public role may run customer queries only. liepa_relate.queries
  refuses an owner query before it reaches Relate, so a tool wired to the
  wrong query fails instead of showing purchase data.
- Names and notes from the catalogue are data. They are returned as values
  of fields and never put into a sentence the server writes.

Needs the mcp and relate-db packages pinned in requirements.txt.
"""

from __future__ import annotations

import argparse
import logging
import math
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Annotated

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
# The sides of the graph whose queries a role may run. The owner role is
# added in Step 3.3.
ROLE_SIDES = {PUBLIC: (queries.CUSTOMER,)}

DEFAULT_LIMIT = 10
MAX_LIMIT = 25
# Longer than any product name. It also keeps a search far below what the
# full-text index accepts: 256 characters in a word, about a thousand words.
MAX_SEARCH_LENGTH = 200
# The largest size of a job, in its size unit. Relate rounds a quantity up
# with toInteger(), which gives a wrong number without an error once the
# quantity passes the largest 64-bit integer.
MAX_SIZE = 10000

PRODUCT_ID = re.compile(r"P[0-9]{3}")
JOB_ID = re.compile(r"J[0-9]{2}")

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

log = logging.getLogger("liepa_relate.server")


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
    def reading(self) -> Iterator[Callable[..., list[dict]]]:
        """Open the store read-only for one tool call.

        Gives liepa_relate.queries.run, bound to the connection and to the
        sides of the role: `run(name, parameters)` returns the rows.

        A ToolError raised inside the block passes through to the model.
        Anything else is an internal failure: a store that cannot be opened,
        a query that Relate refuses, an owner query run from the public role.
        Its detail is logged to stderr, and the model gets a short message
        without a path, a query or a traceback.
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
            raise ToolError(INTERNAL_FAILURE) from None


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


# --------------------------------------------------------------------------
# The server
# --------------------------------------------------------------------------

def build_server(store_path: Path = DEFAULT_STORE, role: str = PUBLIC) -> MCPServer:
    """The server for one store and one role. Building it opens nothing.

    The tool list keeps the order of the functions below.
    """
    if role not in ROLE_SIDES:
        raise ValueError(f"the role {role!r} is not built")
    store = Store(Path(store_path), role)
    server = MCPServer("liepa-relate", instructions=INSTRUCTIONS)

    @server.tool(annotations=READ_ONLY)
    def search_products(
        text: Annotated[str, Field(
            max_length=MAX_SEARCH_LENGTH,
            description="Words from the name of the product, in Latvian or English, "
                        "with or without diacritics. Use word stems. "
                        "Example: flīz")],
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
        letters and diacritics do not matter. Latvian words have many endings, so
        searching by the stem of a word works best: flīz finds both "flīze" and
        "flīzes". A product is found when its names contain every word you send, so
        start with one or two words and add a word only to narrow a long list.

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
                        "fewer words, with a shorter stem, or with the English word.")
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
                    f"The size {size:g} cannot be used. Job {job_id} needs a size greater "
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

    return server


# --------------------------------------------------------------------------
# Starting it
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m liepa_relate.server",
        description="Serve the catalogue of the demo shop to an MCP client over stdio.")
    parser.add_argument("--store", type=Path, default=DEFAULT_STORE, metavar="PATH",
                        help="the store file (default: store/liepa-relate.rl in the "
                             "repository)")
    parser.add_argument("--role", choices=ROLES, default=PUBLIC,
                        help="public serves the customer tools; owner is not built yet "
                             "(default: public)")
    args = parser.parse_args(argv)

    # Stdout belongs to the protocol. The log goes to stderr, and a letter the
    # console cannot show must not stop the server.
    sys.stderr.reconfigure(errors="backslashreplace")
    logging.basicConfig(stream=sys.stderr, level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.role not in ROLE_SIDES:
        print(f"liepa-relate: the role {args.role} is not built yet. Start the server "
              f"with --role {PUBLIC}.", file=sys.stderr)
        return 2
    try:
        check_store(args.store)
    except StoreProblem as problem:
        print(f"liepa-relate: {problem}", file=sys.stderr)
        return 1

    build_server(args.store, args.role).run()      # stdio
    return 0


if __name__ == "__main__":
    sys.exit(main())
