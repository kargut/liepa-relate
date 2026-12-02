"""Build the Relate store from the files under data/ (Step 2.3).

Run from the repository root:

    python -m liepa_relate.loader
    python -m liepa_relate.loader --data data --store store/liepa-relate.rl

What it does, in order:

1. Reads every CSV and every raw price list into memory and runs the checks
   of scripts/validate_sample_data.py on them. A store is never built from
   invalid data.
2. Turns the files into the nodes and relationships of docs/graph-schema.md.
3. Builds the store in a new file beside the target, in one transaction:
   constraints and indexes, then nodes, then relationships.
4. Counts the nodes per label and the relationships per type in the new
   store and compares them with the counts expected from the files.
5. Replaces the target with the new file. A run that fails at any point
   leaves the previous store as it was and removes the new file.

The store is always rebuilt from scratch and never updated. The files under
data/ are the source of truth and the store is a build product.

Every value reaches Relate as a query parameter. Labels, relationship types
and property names come from liepa_relate/schema.py. The exit status is 1 if
no store was built.

This is the only module of the package that imports relate.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
import time
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

import relate

from liepa_relate import schema
from liepa_relate.costs import CostError, assumption_values, landed_cost_eur, landed_cost_factor
from liepa_relate.schema import Label, Prop, Rel
from liepa_relate.text import fold

ROOT = Path(__file__).resolve().parent.parent
VALIDATOR = ROOT / "scripts" / "validate_sample_data.py"

DEFAULT_DATA = Path("data")
DEFAULT_STORE = Path("store") / "liepa-relate.rl"
STORE_SUFFIX = ".rl"             # Relate takes a path with this ending as a single file
BUILDING = ".building"           # liepa-relate.building.rl, beside the target

MAX_SHOWN = 10                   # problems printed for one failed data check

# Names inside a batch of relationship rows. They are not properties.
START_KEY = "start_key"
END_KEY = "end_key"


class LoadError(Exception):
    """The load cannot go on. The message names the file and the row."""


# --------------------------------------------------------------------------
# The data checks of the validation script
# --------------------------------------------------------------------------

def load_validator():
    """Import scripts/validate_sample_data.py, which is a script and not part
    of a package. It reads the files and holds the data checks."""
    name = VALIDATOR.stem
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, VALIDATOR)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module   # dataclasses look their module up while it loads
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[name]
        raise
    return module


# --------------------------------------------------------------------------
# From files to nodes and relationships
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Link:
    """One relationship to create."""
    where: str               # the file and line it comes from
    start: str               # key of the start node
    end: str                 # key of the end node
    properties: dict = field(default_factory=dict)


@dataclass
class Graph:
    """Everything the store will hold, in the order of the files."""
    nodes: dict[str, list[dict]] = field(
        default_factory=lambda: {label: [] for label in schema.LABELS})
    links: dict[str, list[Link]] = field(
        default_factory=lambda: {rel_type: [] for rel_type in schema.RELATIONSHIP_TYPES})

    def node_counts(self) -> dict[str, int]:
        return {label: len(rows) for label, rows in self.nodes.items()}

    def link_counts(self) -> dict[str, int]:
        return {rel_type: len(links) for rel_type, links in self.links.items()}


def properties(**values) -> dict:
    """The properties to store. An empty CSV field is a missing property, not
    an empty string, so it is left out."""
    return {name: value for name, value in values.items() if value not in ("", None)}


def number(text: str) -> float | None:
    """A FLOAT property. Always a float, also when the file says 15."""
    return float(Decimal(text)) if text != "" else None


def build_graph(d) -> Graph:
    """Turn the files of one data folder into nodes and relationships.

    d is the Data object of the validation script. Every row keeps the place
    it was read from, so a problem can name the file and the line.
    """
    g = Graph()

    for row in d.assumptions:
        g.nodes[Label.ASSUMPTION].append(properties(**{
            Prop.KEY: row["key"], Prop.VALUE: number(row["value"]), Prop.NOTE: row["note"]}))

    for row in d.categories:
        g.nodes[Label.CATEGORY].append(properties(**{
            Prop.ID: row["id"], Prop.NAME_LV: row["name_lv"], Prop.NAME_EN: row["name_en"]}))
        if row["parent_id"]:
            g.links[Rel.PART_OF].append(Link(row.where, row["id"], row["parent_id"]))

    for row in d.products:
        g.nodes[Label.PRODUCT].append(properties(**{
            Prop.ID: row["id"],
            Prop.NAME_LV: row["name_lv"],
            Prop.NAME_EN: row["name_en"],
            Prop.SEARCH_TEXT: fold(f"{row['name_lv']} {row['name_en']}"),
            Prop.UNIT: row["unit"],
            Prop.PACK_SIZE: row["pack_size"],
            Prop.RETAIL_PRICE_EUR: number(row["retail_price_eur"]),
            Prop.IN_STOCK: row["in_stock"] == "true"}))
        g.links[Rel.IN].append(Link(row.where, row["id"], row["category_id"]))

    for row in d.links:
        if row["type"] not in (Rel.ALTERNATIVE_TO, Rel.USED_WITH):
            raise LoadError(f"{row.where}: type {row['type']!r} is not a relationship type")
        g.links[row["type"]].append(Link(
            row.where, row["from_id"], row["to_id"], properties(**{Prop.NOTE: row["note"]})))

    for row in d.jobs:
        g.nodes[Label.JOB].append(properties(**{
            Prop.ID: row["id"], Prop.NAME_LV: row["name_lv"], Prop.NAME_EN: row["name_en"],
            Prop.SIZE_UNIT: row["size_unit"], Prop.DESCRIPTION_EN: row["description_en"]}))

    for row in d.needs:
        g.links[Rel.NEEDS].append(Link(row.where, row["job_id"], row["product_id"], properties(**{
            Prop.QUANTITY_FIXED: number(row["quantity_fixed"]),
            Prop.QUANTITY_PER_SIZE_UNIT: number(row["quantity_per_size_unit"]),
            Prop.NOTE: row["note"]})))

    for row in d.suppliers:
        g.nodes[Label.SUPPLIER].append(properties(**{
            Prop.ID: row["id"], Prop.NAME: row["name"], Prop.CITY: row["city"],
            Prop.COUNTRY: row["country"], Prop.CURRENCY: row["currency"],
            Prop.INCOTERM: row["incoterm"],
            Prop.FREIGHT_PCT: number(row["freight_pct"]),
            Prop.DEFAULT_LEAD_TIME_DAYS: int(row["default_lead_time_days"])}))

    add_price_lists(d, g)
    check_graph(d, g)
    return g


def add_price_lists(d, g: Graph) -> None:
    """PriceList and Offer nodes, and the relationships of the confidential side."""
    suppliers = {row["id"]: row for row in d.suppliers}
    mapping = {(row["supplier_id"], row["item_code"]): row for row in d.mapping}
    assumptions = assumption_values(d.assumptions)
    replaced = {row["replaces_id"] for row in d.pricelists if row["replaces_id"]}
    item_codes: dict[str, dict[str, str]] = {}   # per list: item code -> where it is listed

    for row in d.pricelists:
        supplier = suppliers.get(row["supplier_id"])
        if supplier is None:
            raise LoadError(f"{row.where}: supplier {row['supplier_id']} does not exist")
        raw = d.raw.get(row["id"])
        if raw is None:
            raise LoadError(f"{row.where}: the raw price list {row['file']} could not be read")
        currency = supplier["currency"]
        g.nodes[Label.PRICE_LIST].append(properties(**{
            Prop.ID: row["id"],
            Prop.VALID_FROM: date.fromisoformat(row["valid_from"]),
            Prop.CURRENCY: currency,
            Prop.FILE: row["file"],
            Prop.IS_CURRENT: row["id"] not in replaced}))
        g.links[Rel.PUBLISHES].append(Link(row.where, supplier["id"], row["id"]))
        if row["replaces_id"]:
            g.links[Rel.REPLACES].append(Link(row.where, row["id"], row["replaces_id"]))

        try:
            factor = landed_cost_factor(assumptions, currency, supplier["freight_pct"])
        except CostError as error:
            raise LoadError(f"{row.where}: {error}") from None
        codes = item_codes.setdefault(row["id"], {})
        for line in raw.offers:
            where = f"{d.raw_dir.relative_to(d.root).as_posix()}/{row['file']} line {line.line}"
            mapped = mapping.get((supplier["id"], line.item_code))
            if mapped is None:
                raise LoadError(f"{where}: {supplier['id']} {line.item_code} has no row in "
                                "mapping/offer_product.csv")
            units = Decimal(mapped["product_units_per_supplier_unit"])
            if units <= 0:
                raise LoadError(f"{mapped.where}: product_units_per_supplier_unit is not positive")
            lead_time = line.lead_time_days
            if lead_time is None:     # S3 writes none when it is the supplier's default
                lead_time = int(supplier["default_lead_time_days"])
            offer_id = f"{row['id']}/{line.item_code}"
            g.nodes[Label.OFFER].append(properties(**{
                Prop.ID: offer_id,
                Prop.ITEM_CODE: line.item_code,
                Prop.DESCRIPTION: line.description,
                Prop.SUPPLIER_UNIT: line.unit,
                Prop.UNIT_PRICE: float(line.price),
                Prop.CURRENCY: currency,
                Prop.MOQ: line.moq,
                Prop.LEAD_TIME_DAYS: lead_time,
                Prop.PRODUCT_UNITS_PER_SUPPLIER_UNIT: float(units),
                Prop.PRICE_PER_PRODUCT_UNIT: float(line.price / units),
                Prop.MOQ_PRODUCT_UNITS: float(line.moq * units),
                Prop.LANDED_COST_EUR: float(landed_cost_eur(line.price, units, factor))}))
            g.links[Rel.CONTAINS].append(Link(where, row["id"], offer_id))
            g.links[Rel.IS_FOR].append(Link(mapped.where, offer_id, mapped["product_id"]))
            codes[line.item_code] = where

    # An offer supersedes the offer with the same item code on the replaced list.
    for row in d.pricelists:
        older = item_codes.get(row["replaces_id"], {})
        for code, where in item_codes[row["id"]].items():
            if code in older:
                g.links[Rel.SUPERSEDES].append(
                    Link(where, f"{row['id']}/{code}", f"{row['replaces_id']}/{code}"))


def check_graph(d, g: Graph) -> None:
    """Stop if anything would be skipped silently: a mapping row for an unknown
    product, a relationship with a missing end, or a name the schema lacks."""
    keys = {label: {row.get(schema.KEY_PROPERTY[label]) for row in rows}
            for label, rows in g.nodes.items()}

    for row in d.mapping:
        if row["product_id"] not in keys[Label.PRODUCT]:
            raise LoadError(f"{row.where}: product {row['product_id']} does not exist")

    for label, rows in g.nodes.items():
        known = set(schema.NODE_PROPERTIES[label])
        for row in rows:
            key = row.get(schema.KEY_PROPERTY[label])
            if key is None:
                raise LoadError(f"a {label} node has no {schema.KEY_PROPERTY[label]}: {row}")
            if not set(row) <= known:
                raise LoadError(f"{label} {key}: {sorted(set(row) - known)} is not in the schema")

    for start, rel_type, end in schema.RELATIONSHIPS:
        known = set(schema.RELATIONSHIP_PROPERTIES.get(rel_type, ()))
        for link in g.links[rel_type]:
            if link.start not in keys[start]:
                raise LoadError(f"{link.where}: {rel_type} starts at {start} {link.start}, "
                                "which does not exist")
            if link.end not in keys[end]:
                raise LoadError(f"{link.where}: {rel_type} ends at {end} {link.end}, "
                                "which does not exist")
            if not set(link.properties) <= known:
                raise LoadError(f"{link.where}: {rel_type} property "
                                f"{sorted(set(link.properties) - known)} is not in the schema")


# --------------------------------------------------------------------------
# Into the store
# --------------------------------------------------------------------------

def node_statement(label: str) -> str:
    """One statement that creates every node of a label from $rows. A property
    missing from a row is null there, and a null is not stored."""
    assignments = ", ".join(f"n.{name} = row.{name}" for name in schema.NODE_PROPERTIES[label])
    return f"UNWIND $rows AS row CREATE (n:{label}) SET {assignments}"


def relationship_statement(start: str, rel_type: str, end: str) -> str:
    """One statement that creates every relationship of a type from $rows."""
    names = schema.RELATIONSHIP_PROPERTIES.get(rel_type, ())
    assignments = " SET " + ", ".join(f"r.{name} = row.{name}" for name in names) if names else ""
    return (f"UNWIND $rows AS row "
            f"MATCH (a:{start} {{{schema.KEY_PROPERTY[start]}: row.{START_KEY}}}) "
            f"MATCH (b:{end} {{{schema.KEY_PROPERTY[end]}: row.{END_KEY}}}) "
            f"CREATE (a)-[r:{rel_type}]->(b){assignments}")


def load_graph(conn, g: Graph) -> None:
    """Create the schema, the nodes and then the relationships. The caller
    holds the transaction."""
    for statement in schema.SCHEMA_STATEMENTS:
        conn.execute(statement)

    for label in schema.LABELS:
        rows = g.nodes[label]
        counters = conn.execute(node_statement(label), {"rows": rows}).consume().counters
        if counters["nodes_created"] != len(rows):
            raise LoadError(f"{label}: {len(rows)} rows gave {counters['nodes_created']} nodes")

    # Every node exists by now, so each relationship finds both of its ends.
    for start, rel_type, end in schema.RELATIONSHIPS:
        rows = [{START_KEY: link.start, END_KEY: link.end, **link.properties}
                for link in g.links[rel_type]]
        counters = conn.execute(
            relationship_statement(start, rel_type, end), {"rows": rows}).consume().counters
        if counters["relationships_created"] != len(rows):
            raise LoadError(f"{rel_type}: {len(rows)} rows gave "
                            f"{counters['relationships_created']} relationships")


def count_store(conn) -> tuple[dict[str, int], dict[str, int]]:
    """Nodes per label and relationships per type, as the store has them."""
    nodes = {row["label"]: row["n"] for row in conn.execute(
        "MATCH (n) UNWIND labels(n) AS label RETURN label, count(n) AS n").fetchall()}
    links = {row["type"]: row["n"] for row in conn.execute(
        "MATCH ()-[r]->() RETURN type(r) AS type, count(r) AS n").fetchall()}
    return nodes, links


def check_counts(conn, g: Graph) -> None:
    """Compare what the store holds with what the files said it should hold."""
    found_nodes, found_links = count_store(conn)
    problems = []
    for what, expected, found in (("nodes", g.node_counts(), found_nodes),
                                  ("relationships", g.link_counts(), found_links)):
        for name in sorted(set(expected) | set(found)):
            if expected.get(name, 0) != found.get(name, 0):
                problems.append(f"{name}: the files give {expected.get(name, 0)} {what}, "
                                f"the store has {found.get(name, 0)}")
    if problems:
        raise LoadError("the store does not match the files: " + "; ".join(problems))


def build_store(g: Graph, target: Path) -> None:
    """Build the store in a new file beside the target and put it in the
    target's place only when everything worked."""
    target.parent.mkdir(parents=True, exist_ok=True)
    building = target.with_name(target.stem + BUILDING + target.suffix)
    building.unlink(missing_ok=True)   # left behind by a run that was killed
    conn = None
    try:
        conn = relate.connect(str(building))
        conn.autocommit = False        # one transaction: the whole graph or nothing
        load_graph(conn, g)
        conn.commit()
        check_counts(conn, g)
        conn.rollback()                # ends the transaction the counting opened
        conn.close()
        building.replace(target)
    except BaseException:
        if conn is not None and not conn.closed:
            conn.close()               # rolls back whatever is open
        building.unlink(missing_ok=True)
        raise


# --------------------------------------------------------------------------
# Running and reporting
# --------------------------------------------------------------------------

def print_counts(title: str, counts: dict[str, int]) -> None:
    width = max(len(name) for name in (*counts, "Total"))
    print(title)
    for name, count in counts.items():
        print(f"  {name:<{width}}  {count:>5}")
    print(f"  {'Total':<{width}}  {sum(counts.values()):>5}")
    print()


def main(argv: list[str] | None = None) -> int:
    # Latvian names in a message must not stop the loader on a console that
    # cannot show them.
    sys.stdout.reconfigure(errors="backslashreplace")

    parser = argparse.ArgumentParser(
        prog="python -m liepa_relate.loader",
        description="Build the Relate store from the files of a data folder.")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA,
                        help="folder to read (default: %(default)s)")
    parser.add_argument("--store", type=Path, default=DEFAULT_STORE,
                        help="store file to write (default: %(default)s)")
    args = parser.parse_args(argv)

    if not args.data.is_dir():
        print(f"No store was built: the data folder {args.data} does not exist.")
        return 1
    if args.store.suffix != STORE_SUFFIX:
        print(f"No store was built: the store must be a single file ending in "
              f"{STORE_SUFFIX}, not {args.store}.")
        return 1

    started = time.perf_counter()
    validator = load_validator()
    d = validator.Data(args.data)
    failed = validator.failed_checks(d)
    if failed:
        print(f"No store was built: the data in {args.data} failed "
              f"{len(failed)} of the data checks.")
        for title, problems in failed:
            print(f"  FAIL  {title}")
            for problem in problems[:MAX_SHOWN]:
                print(f"          {problem}")
            if len(problems) > MAX_SHOWN:
                print(f"          and {len(problems) - MAX_SHOWN} more")
        return 1
    checked = time.perf_counter()

    try:
        g = build_graph(d)
        build_store(g, args.store)
    except (LoadError, relate.Error, OSError) as error:
        message = str(error) if isinstance(error, LoadError) else f"{type(error).__name__}: {error}"
        print(f"No store was built: {message}")
        if args.store.exists():
            print(f"{args.store} is the store of an earlier run and was not changed.")
        return 1
    finished = time.perf_counter()

    print_counts("Nodes", g.node_counts())
    print_counts("Relationships", g.link_counts())
    size = args.store.stat().st_size
    print(f"Store: {args.store} ({size:,} bytes)")
    print(f"Time: {finished - started:.2f} s "
          f"(data checks {checked - started:.2f} s, load {finished - checked:.2f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
