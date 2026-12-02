"""Validate the sample data (Step 1.4).

Run from the repository root:

    python scripts/validate_sample_data.py

Prints one line per check with PASS or FAIL, then a summary of counts. A failed
check lists the offending rows or ids, at most ten of them. The exit status is
1 if any check failed.

The script only reads data/. The repeatability check runs
scripts/generate_price_lists.py into a temporary folder outside the repository.

parse_s1 to parse_s4 read the raw price lists, one function per supplier
format. The loader in Step 2 reuses them through parse_raw_price_list.

Standard library only.
"""

from __future__ import annotations

import csv
import io
import re
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RAW = DATA / "pricelists" / "raw"
GENERATOR = ROOT / "scripts" / "generate_price_lists.py"

MAX_SHOWN = 10  # offending rows printed for one failed check

UNITS = ("gab", "m", "m2", "kg", "l", "iepak")
LINK_TYPES = ("ALTERNATIVE_TO", "USED_WITH")

# Thresholds from the Step 1.2 and Step 1.3 prompts.
MIN_JOB_PRODUCTS, MAX_JOB_PRODUCTS = 4, 10
MIN_FOUR_SUPPLIERS = 8
MIN_ONE_SUPPLIER = 10
MIN_NO_SUPPLIER = 3
MAX_LANDED_SHARE = Decimal("0.70")
MIN_CHEAPEST_HAS_TOP_MOQ = 5


# --------------------------------------------------------------------------
# Raw price lists: one parser per supplier format (reused by the loader)
# --------------------------------------------------------------------------

class RawFormatError(ValueError):
    """A raw price list does not follow its supplier's format."""


@dataclass(frozen=True)
class RawOffer:
    """One line of a raw price list, as the supplier wrote it."""
    line: int                # line in the raw file
    item_code: str
    description: str
    unit: str                # the supplier's selling unit, in the supplier's words
    price: Decimal           # per selling unit, in the currency of the list
    moq: int                 # minimum order quantity, in selling units
    lead_time_days: int | None = None            # None: use the supplier's default
    units_per_supplier_unit: Decimal | None = None  # only S2 states it (Packing)


@dataclass(frozen=True)
class RawPriceList:
    """One raw file. Only S3 writes its name and date above the header."""
    currency: str
    offers: list[RawOffer]
    supplier_name: str | None = None
    valid_from: str | None = None


S1_HEADER = ["Item No", "Description", "Unit", "Unit Price (USD)", "MOQ", "Lead Time (days)"]
S2_HEADER = ["Code", "Product", "Packing", "Price/CTN (RMB)", "Min. Order (CTN)", "Delivery"]
S3_HEADER = ["SKU", "Item", "Size", "FOB Price USD", "MOQ (pcs)", "Remarks"]
S4_HEADER = ["Ref", "Goods Description", "UOM", "CIF Riga USD", "Min Qty", "ETD days"]


def _raw_records(path: Path, delimiter: str, header: list[str], title_lines: int = 0):
    """Return the title lines and the [(line number, fields)] below the header."""
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.reader(f, delimiter=delimiter)
        records = [(reader.line_num, fields) for fields in reader]
    if len(records) <= title_lines or records[title_lines][1] != header:
        raise RawFormatError(
            f"{path.name} line {title_lines + 1}: expected the header {delimiter.join(header)}")
    body = records[title_lines + 1:]
    for line, fields in body:
        if len(fields) != len(header):
            raise RawFormatError(
                f"{path.name} line {line}: expected {len(header)} fields, found {len(fields)}")
    return [fields for _, fields in records[:title_lines]], body


def _field(pattern: str, text: str, path: Path, line: int, what: str) -> re.Match:
    found = re.fullmatch(pattern, text)
    if not found:
        raise RawFormatError(f"{path.name} line {line}: {what} is written as {text!r}")
    return found


def _price(text: str, path: Path, line: int, prefix: str = "") -> Decimal:
    return Decimal(_field(prefix + r"(\d+\.\d{2})", text, path, line, "price").group(1))


def _whole(text: str, path: Path, line: int, what: str, pattern: str = r"(\d+)") -> int:
    return int(_field(pattern, text, path, line, what).group(1))


def parse_s1(path: Path) -> RawPriceList:
    """S1: comma separated. Price in USD per selling unit, lead time on every line."""
    _, body = _raw_records(path, ",", S1_HEADER)
    offers = [
        RawOffer(line=line, item_code=code, description=description, unit=unit,
                 price=_price(price, path, line),
                 moq=_whole(moq, path, line, "MOQ"),
                 lead_time_days=_whole(lead, path, line, "lead time"))
        for line, (code, description, unit, price, moq, lead) in body]
    return RawPriceList(currency="USD", offers=offers)


def parse_s2(path: Path) -> RawPriceList:
    """S2: semicolon separated. Price in CNY per carton, Packing like '20 packs/ctn',
    Delivery like '45 days'."""
    _, body = _raw_records(path, ";", S2_HEADER)
    offers = []
    for line, (code, description, packing, price, moq, delivery) in body:
        packed = _field(r"(\d+(?:\.\d+)?) \S+/ctn", packing, path, line, "packing")
        offers.append(RawOffer(
            line=line, item_code=code, description=description, unit="ctn",
            price=_price(price, path, line),
            moq=_whole(moq, path, line, "minimum order"),
            lead_time_days=_whole(delivery, path, line, "delivery", r"(\d+) days"),
            units_per_supplier_unit=Decimal(packed.group(1))))
    return RawPriceList(currency="CNY", offers=offers)


def parse_s3(path: Path) -> RawPriceList:
    """S3: comma separated, below two title lines (supplier name, valid-from date).
    Price in USD per piece. Remarks gives the lead time only when it is not the
    supplier's default; then lead_time_days is None."""
    titles, body = _raw_records(path, ",", S3_HEADER, title_lines=2)
    if len(titles[0]) != 1 or len(titles[1]) != 1:
        raise RawFormatError(f"{path.name} lines 1 and 2: expected two title lines")
    valid_from = _field(r"Price list valid from (\d{4}-\d{2}-\d{2})",
                        titles[1][0], path, 2, "title").group(1)
    offers = []
    for line, (code, item, size, price, moq, remarks) in body:
        lead = None
        if remarks:
            lead = _whole(remarks, path, line, "remark", r"Lead time (\d+) days")
        offers.append(RawOffer(
            line=line, item_code=code, description=f"{item}, {size}", unit="pc",
            price=_price(price, path, line),
            moq=_whole(moq, path, line, "MOQ"),
            lead_time_days=lead))
    return RawPriceList(currency="USD", offers=offers,
                        supplier_name=titles[0][0], valid_from=valid_from)


def parse_s4(path: Path) -> RawPriceList:
    """S4: comma separated. Price in USD with a dollar sign, such as $12.50."""
    _, body = _raw_records(path, ",", S4_HEADER)
    offers = [
        RawOffer(line=line, item_code=code, description=description, unit=uom,
                 price=_price(price, path, line, prefix=r"\$"),
                 moq=_whole(moq, path, line, "minimum quantity"),
                 lead_time_days=_whole(etd, path, line, "ETD days"))
        for line, (code, description, uom, price, moq, etd) in body]
    return RawPriceList(currency="USD", offers=offers)


RAW_PARSERS = {"S1": parse_s1, "S2": parse_s2, "S3": parse_s3, "S4": parse_s4}


def parse_raw_price_list(supplier_id: str, path: Path) -> RawPriceList:
    """Parse one raw price list in the format of the supplier that sent it."""
    if supplier_id not in RAW_PARSERS:
        raise RawFormatError(f"{path.name}: no parser for supplier {supplier_id!r}")
    return RAW_PARSERS[supplier_id](path)


# --------------------------------------------------------------------------
# The CSV files written by us: expected columns
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Column:
    name: str
    kind: str            # a key of KINDS
    required: bool = True


# kind: (pattern the whole value must match, how to describe it in a message)
KINDS = {
    "category_id": (r"C\d{2}", "C and 2 digits"),
    "product_id": (r"P\d{3}", "P and 3 digits"),
    "supplier_id": (r"S\d", "S and 1 digit"),
    "job_id": (r"J\d{2}", "J and 2 digits"),
    "pricelist_id": (r"PL-S\d-\d{4}-\d{2}", "PL-<supplier>-<yyyy-mm>"),
    "text": (r"\S(.*\S)?", "text without spaces around it"),
    "integer": (r"\d+", "a whole number"),
    "decimal": (r"\d+(\.\d+)?", "a number with a decimal point"),
    "money": (r"\d+\.\d{2}", "an amount with two decimals"),
    "date": (r"\d{4}-\d{2}-\d{2}", "a date as YYYY-MM-DD"),
    "bool": (r"true|false", "true or false"),
    "link_type": ("|".join(LINK_TYPES), " or ".join(LINK_TYPES)),
    "pack_size": (r"\d+ (gab|m|m2|kg|l)", "a count and a unit, such as 200 gab"),
    "code3": (r"[A-Z]{3}", "three capital letters"),
    "key": (r"[a-z][a-z0-9_]*", "lower case with underscores"),
    "file_name": (r"S\d_\d{4}-\d{2}\.csv", "S<n>_<yyyy-mm>.csv"),
}
ID_KINDS = ("category_id", "product_id", "supplier_id", "job_id", "pricelist_id")

C = Column
TABLES: dict[str, list[Column]] = {
    "catalogue/categories.csv": [
        C("id", "category_id"), C("parent_id", "category_id", required=False),
        C("name_lv", "text"), C("name_en", "text")],
    "catalogue/products.csv": [
        C("id", "product_id"), C("category_id", "category_id"),
        C("name_lv", "text"), C("name_en", "text"), C("unit", "text"),
        C("pack_size", "pack_size", required=False),
        C("retail_price_eur", "money"), C("in_stock", "bool")],
    "catalogue/product_links.csv": [
        C("from_id", "product_id"), C("to_id", "product_id"),
        C("type", "link_type"), C("note", "text")],
    "catalogue/jobs.csv": [
        C("id", "job_id"), C("name_lv", "text"), C("name_en", "text"),
        C("size_unit", "text", required=False), C("description_en", "text")],
    "catalogue/job_needs.csv": [
        C("job_id", "job_id"), C("product_id", "product_id"),
        C("quantity_fixed", "decimal"), C("quantity_per_size_unit", "decimal"),
        C("note", "text")],
    "suppliers/suppliers.csv": [
        C("id", "supplier_id"), C("name", "text"), C("city", "text"), C("country", "text"),
        C("currency", "code3"), C("incoterm", "code3"), C("freight_pct", "decimal"),
        C("default_lead_time_days", "integer")],
    "mapping/offer_product.csv": [
        C("supplier_id", "supplier_id"), C("item_code", "text"),
        C("product_id", "product_id"), C("product_units_per_supplier_unit", "decimal")],
    "pricelists/pricelists.csv": [
        C("id", "pricelist_id"), C("supplier_id", "supplier_id"), C("valid_from", "date"),
        C("file", "file_name"), C("replaces_id", "pricelist_id", required=False)],
    "assumptions.csv": [
        C("key", "key"), C("value", "decimal"), C("note", "text")],
}

# Columns that identify a row and so must be unique within the file.
# Duplicate product links are a catalogue rule and are checked there.
KEYS = {
    "catalogue/categories.csv": ("id",),
    "catalogue/products.csv": ("id",),
    "catalogue/jobs.csv": ("id",),
    "catalogue/job_needs.csv": ("job_id", "product_id"),
    "suppliers/suppliers.csv": ("id",),
    "mapping/offer_product.csv": ("supplier_id", "item_code"),
    "pricelists/pricelists.csv": ("id",),
    "assumptions.csv": ("key",),
}

# Folders in which every CSV file must be one of TABLES.
CHECKED_FOLDERS = ("catalogue", "suppliers", "mapping")

ASSUMPTION_KEYS = ("usd_to_eur", "cny_to_eur", "duty_pct", "vat_pct")


class Row(dict):
    """One CSV row by column name, with the file and line it came from."""

    def __init__(self, values, where: str):
        super().__init__(values)
        self.where = where


@dataclass
class Table:
    name: str                                   # path below data/
    missing: bool = False
    encoding_problems: list[str] = field(default_factory=list)
    shape_problems: list[str] = field(default_factory=list)
    text: str = ""
    records: list[list[str]] = field(default_factory=list)   # every line, header first
    header: list[str] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)


def load_table(name: str) -> Table:
    table = Table(name)
    path = DATA / name
    if not path.is_file():
        table.missing = True
        return table
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        table.encoding_problems.append(f"{name}: starts with a byte order mark")
        raw = raw[3:]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        table.encoding_problems.append(f"{name}: not UTF-8 at byte {error.start}")
        return table
    lines = text.split("\n")
    for n, line in enumerate(lines, start=1):
        if "\r" in line:
            table.encoding_problems.append(f"{name} line {n}: CR in the line ending")
            break
    if text and not text.endswith("\n"):
        table.encoding_problems.append(f"{name} line {len(lines)}: last line has no LF")
    table.text = text

    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        numbered = [(reader.line_num, fields) for fields in reader]
    except csv.Error as error:
        table.shape_problems.append(f"{name} line {reader.line_num}: {error}")
        return table
    table.records = [fields for _, fields in numbered]
    if not numbered:
        table.shape_problems.append(f"{name}: the file is empty")
        return table
    table.header = numbered[0][1]
    for line, fields in numbered[1:]:
        where = f"{name} line {line}"
        if len(fields) != len(table.header):
            table.shape_problems.append(
                f"{where}: {len(fields)} fields, the header has {len(table.header)}")
        else:
            table.rows.append(Row(zip(table.header, fields), where))
    return table


# --------------------------------------------------------------------------
# Everything the checks look at
# --------------------------------------------------------------------------

class CannotRun(Exception):
    """A check cannot give an answer because something it builds on is broken."""


@dataclass(frozen=True)
class Offer:
    """One raw price list line joined to its product through the mapping."""
    supplier_id: str
    item_code: str
    product_id: str
    price: Decimal           # per supplier unit, in the supplier's currency
    moq_shop_units: Decimal  # minimum order quantity in the shop's unit
    landed_eur: Decimal      # landed cost per shop unit, without VAT


class Data:
    def __init__(self) -> None:
        self.tables = {name: load_table(name) for name in TABLES}
        self.raw: dict[str, RawPriceList] = {}   # by price list id
        self.raw_errors: list[str] = []
        try:
            for row in self.pricelists:
                try:
                    self.raw[row["id"]] = parse_raw_price_list(
                        row["supplier_id"], RAW / row["file"])
                except RawFormatError as error:
                    self.raw_errors.append(str(error))
                except OSError as error:
                    self.raw_errors.append(f"{row['file']}: cannot be read ({error.strerror})")
                except (UnicodeDecodeError, csv.Error) as error:
                    self.raw_errors.append(f"{row['file']}: {error}")
        except KeyError as error:
            self.raw_errors.append(f"pricelists/pricelists.csv has no column {error}")

    def rows(self, name: str) -> list[Row]:
        return self.tables[name].rows

    categories = property(lambda self: self.rows("catalogue/categories.csv"))
    products = property(lambda self: self.rows("catalogue/products.csv"))
    links = property(lambda self: self.rows("catalogue/product_links.csv"))
    jobs = property(lambda self: self.rows("catalogue/jobs.csv"))
    needs = property(lambda self: self.rows("catalogue/job_needs.csv"))
    suppliers = property(lambda self: self.rows("suppliers/suppliers.csv"))
    mapping = property(lambda self: self.rows("mapping/offer_product.csv"))
    pricelists = property(lambda self: self.rows("pricelists/pricelists.csv"))
    assumptions = property(lambda self: self.rows("assumptions.csv"))

    def need_raw(self) -> None:
        if self.raw_errors:
            raise CannotRun("a raw price list did not parse")

    def list_pairs(self) -> dict[str, tuple[Row | None, Row]]:
        """Per supplier: (previous list or None, current list)."""
        replaced = {row["replaces_id"] for row in self.pricelists if row["replaces_id"]}
        by_id = {row["id"]: row for row in self.pricelists}
        pairs = {}
        for supplier in self.suppliers:
            current = [row for row in self.pricelists
                       if row["supplier_id"] == supplier["id"] and row["id"] not in replaced]
            if len(current) != 1:
                raise CannotRun(f"{supplier['id']} has {len(current)} current price lists")
            pairs[supplier["id"]] = (by_id.get(current[0]["replaces_id"]), current[0])
        return pairs

    def offers(self, pricelist: Row) -> list[Offer]:
        """The offers on one price list, with landed cost per shop unit in EUR.

        Landed cost = price / shop units per supplier unit * exchange rate
                      * (1 + freight_pct / 100) * (1 + duty_pct / 100)
        with the rates from assumptions.csv and freight_pct from suppliers.csv.
        VAT is not part of it.
        """
        self.need_raw()
        rates = {row["key"]: Decimal(row["value"]) for row in self.assumptions}
        supplier = {row["id"]: row for row in self.suppliers}[pricelist["supplier_id"]]
        mapping = {(row["supplier_id"], row["item_code"]): row for row in self.mapping}
        raw = self.raw[pricelist["id"]]
        rate_key = f"{raw.currency.lower()}_to_eur"
        if rate_key not in rates or "duty_pct" not in rates:
            raise CannotRun(f"assumptions.csv has no {rate_key} or no duty_pct")
        factor = (rates[rate_key]
                  * (1 + Decimal(supplier["freight_pct"]) / 100)
                  * (1 + rates["duty_pct"] / 100))
        offers = []
        for line in raw.offers:
            mapped = mapping.get((supplier["id"], line.item_code))
            if mapped is None:
                raise CannotRun(f"{supplier['id']} {line.item_code} has no mapping row")
            units = Decimal(mapped["product_units_per_supplier_unit"])
            if units <= 0:
                raise CannotRun(f"{mapped.where}: product_units_per_supplier_unit is not positive")
            offers.append(Offer(
                supplier_id=supplier["id"], item_code=line.item_code,
                product_id=mapped["product_id"], price=line.price,
                moq_shop_units=line.moq * units,
                landed_eur=line.price / units * factor))
        return offers

    def current_offers(self) -> list[Offer]:
        return [offer for _, current in self.list_pairs().values()
                for offer in self.offers(current)]

    def products_by_supplier_count(self) -> list[int]:
        """How many products are on the current lists of 0, 1, 2, 3 and 4 suppliers."""
        suppliers_of = {row["id"]: set() for row in self.products}
        for offer in self.current_offers():
            suppliers_of.setdefault(offer.product_id, set()).add(offer.supplier_id)
        counts = Counter(len(found) for found in suppliers_of.values())
        return [counts[n] for n in range(len(self.suppliers) + 1)]


# --------------------------------------------------------------------------
# Format
# --------------------------------------------------------------------------

def check_files(d: Data):
    problems = [f"{name}: file is missing" for name, table in d.tables.items() if table.missing]
    for folder in CHECKED_FOLDERS:
        for path in sorted((DATA / folder).rglob("*.csv")):
            name = path.relative_to(DATA).as_posix()
            if name not in TABLES:
                problems.append(f"{name}: not a file the conventions describe")
    return problems


def check_encoding(d: Data):
    return [problem for table in d.tables.values() for problem in table.encoding_problems]


def check_headers(d: Data):
    problems = []
    for name, columns in TABLES.items():
        table = d.tables[name]
        expected = [column.name for column in columns]
        if not table.missing and table.header != expected:
            problems.append(f"{name}: header is {','.join(table.header)!r}, "
                            f"expected {','.join(expected)!r}")
    return problems


def check_separator_and_quotes(d: Data):
    """Every row has as many fields as the header, and writing the parsed rows
    back with minimal quoting gives the file as it is."""
    problems = []
    for name, table in d.tables.items():
        problems += table.shape_problems
        out = io.StringIO()
        csv.writer(out, lineterminator="\n").writerows(table.records)
        text = table.text.replace("\r\n", "\n")
        if text and not text.endswith("\n"):
            text += "\n"
        if not table.shape_problems and out.getvalue() != text:
            pairs = zip(text.split("\n"), out.getvalue().split("\n"))
            for n, (found, wanted) in enumerate(pairs, start=1):
                if found != wanted:
                    problems.append(f"{name} line {n}: quoted differently from the "
                                    f"conventions: {found}")
                    break
    return problems


def _kind_problems(d: Data, wanted_kinds) -> list[str]:
    problems = []
    for name, columns in TABLES.items():
        for row in d.rows(name):
            for column in columns:
                value = row.get(column.name, "")
                if value == "" or (column.kind in ID_KINDS) != wanted_kinds:
                    continue
                pattern, meaning = KINDS[column.kind]
                good = re.fullmatch(pattern, value) is not None
                if good and column.kind == "date":
                    try:
                        date.fromisoformat(value)
                    except ValueError:
                        good = False
                if not good:
                    problems.append(f"{row.where}: {column.name} is {value!r}, "
                                    f"expected {meaning}")
    return problems


def check_value_formats(d: Data):
    problems = _kind_problems(d, wanted_kinds=False)
    for row in d.assumptions:
        if row["key"] not in ASSUMPTION_KEYS:
            problems.append(f"{row.where}: unknown key {row['key']!r}")
    for key in ASSUMPTION_KEYS:
        if key not in {row["key"] for row in d.assumptions}:
            problems.append(f"assumptions.csv: no row for {key}")
    return problems


def check_required(d: Data):
    problems = []
    for name, columns in TABLES.items():
        for row in d.rows(name):
            for column in columns:
                # A column missing from the header is reported by the header check.
                if column.required and row.get(column.name, "x").strip() == "":
                    problems.append(f"{row.where}: {column.name} is empty")
    return problems


def check_id_patterns(d: Data):
    problems = _kind_problems(d, wanted_kinds=True)
    for row in d.pricelists:
        month = row["valid_from"][:7]
        if row["id"] != f"PL-{row['supplier_id']}-{month}":
            problems.append(f"{row.where}: id {row['id']} does not match supplier "
                            f"{row['supplier_id']} and date {row['valid_from']}")
        if row["file"] != f"{row['supplier_id']}_{month}.csv":
            problems.append(f"{row.where}: file {row['file']} does not match supplier "
                            f"{row['supplier_id']} and date {row['valid_from']}")
    return problems


def check_unique_ids(d: Data):
    problems = []
    for name, key in KEYS.items():
        seen: dict[tuple, str] = {}
        for row in d.rows(name):
            value = tuple(row[column] for column in key)
            if value in seen:
                problems.append(f"{row.where}: {' '.join(value)} is already on line "
                                f"{seen[value].rsplit(' ', 1)[-1]}")
            else:
                seen[value] = row.where
    return problems


# --------------------------------------------------------------------------
# References
# --------------------------------------------------------------------------

def _dangling(rows: list[Row], column: str, known: set[str]) -> list[str]:
    return [f"{row.where}: {column} {row[column]} does not exist"
            for row in rows if row[column] and row[column] not in known]


def check_category_refs(d: Data):
    known = {row["id"] for row in d.categories}
    return (_dangling(d.categories, "parent_id", known)
            + _dangling(d.products, "category_id", known))


def check_product_refs(d: Data):
    known = {row["id"] for row in d.products}
    return (_dangling(d.links, "from_id", known) + _dangling(d.links, "to_id", known)
            + _dangling(d.needs, "product_id", known)
            + _dangling(d.mapping, "product_id", known))


def check_job_refs(d: Data):
    return _dangling(d.needs, "job_id", {row["id"] for row in d.jobs})


def check_supplier_refs(d: Data):
    known = {row["id"] for row in d.suppliers}
    return (_dangling(d.pricelists, "supplier_id", known)
            + _dangling(d.mapping, "supplier_id", known))


def check_replaces(d: Data):
    by_id = {row["id"]: row for row in d.pricelists}
    problems = _dangling(d.pricelists, "replaces_id", set(by_id))
    for row in d.pricelists:
        old = by_id.get(row["replaces_id"])
        if old is None:
            continue
        if old["supplier_id"] != row["supplier_id"]:
            problems.append(f"{row.where}: {row['id']} replaces a list of another supplier")
        if old["valid_from"] >= row["valid_from"]:
            problems.append(f"{row.where}: {row['id']} replaces a list that is not older")
    replaced = Counter(row["replaces_id"] for row in d.pricelists if row["replaces_id"])
    problems += [f"{list_id} is replaced by {n} lists" for list_id, n in replaced.items() if n > 1]
    for supplier in d.suppliers:
        current = [row["id"] for row in d.pricelists
                   if row["supplier_id"] == supplier["id"] and row["id"] not in replaced]
        if len(current) != 1:
            problems.append(f"{supplier['id']}: {len(current)} current lists, expected 1 "
                            f"({' '.join(current)})")
    return problems


def check_leaf_categories(d: Data):
    parents = {row["parent_id"] for row in d.categories if row["parent_id"]}
    return [f"{row.where}: {row['id']} is in {row['category_id']}, which has subcategories"
            for row in d.products if row["category_id"] in parents]


def check_raw_files_listed(d: Data):
    listed = {row["file"] for row in d.pricelists}
    present = {path.name for path in RAW.iterdir() if path.is_file()} if RAW.is_dir() else set()
    return ([f"pricelists/raw/{name}: listed in pricelists.csv but missing"
             for name in sorted(listed - present)]
            + [f"pricelists/raw/{name}: not listed in pricelists.csv"
               for name in sorted(present - listed)])


def check_raw_items_mapped(d: Data):
    d.need_raw()
    mapped = {(row["supplier_id"], row["item_code"]) for row in d.mapping}
    problems = []
    for row in d.pricelists:
        for offer in d.raw[row["id"]].offers:
            if (row["supplier_id"], offer.item_code) not in mapped:
                problems.append(f"pricelists/raw/{row['file']} line {offer.line}: "
                                f"{row['supplier_id']} {offer.item_code} has no mapping row")
    return problems


def check_mapping_rows_used(d: Data):
    d.need_raw()
    on_a_list = {(row["supplier_id"], offer.item_code)
                 for row in d.pricelists for offer in d.raw[row["id"]].offers}
    return [f"{row.where}: {row['supplier_id']} {row['item_code']} is on no price list"
            for row in d.mapping if (row["supplier_id"], row["item_code"]) not in on_a_list]


# --------------------------------------------------------------------------
# Catalogue rules
# --------------------------------------------------------------------------

def check_unique_names(d: Data):
    problems = []
    for rows in (d.categories, d.products, d.jobs):
        for column in ("name_lv", "name_en"):
            seen: dict[str, str] = {}
            for row in rows:
                if row[column] in seen:
                    problems.append(f"{row.where}: {column} {row[column]!r} is also used "
                                    f"by {seen[row[column]]}")
                else:
                    seen[row[column]] = row["id"]
    return problems


def check_units(d: Data):
    problems = [f"{row.where}: unit {row['unit']!r} is not one of {' '.join(UNITS)}"
                for row in d.products if row["unit"] not in UNITS]
    problems += [f"{row.where}: size_unit {row['size_unit']!r} is not one of {' '.join(UNITS)}"
                 for row in d.jobs if row["size_unit"] and row["size_unit"] not in UNITS]
    for row in d.products:
        if row["unit"] == "iepak" and not row["pack_size"]:
            problems.append(f"{row.where}: {row['id']} is sold by the pack but has no pack_size")
        if row["unit"] != "iepak" and row["pack_size"]:
            problems.append(f"{row.where}: {row['id']} has a pack_size but unit {row['unit']}")
    return problems


def check_links(d: Data):
    problems = []
    seen: dict[tuple, str] = {}
    for row in d.links:
        pair = (row["from_id"], row["to_id"], row["type"])
        if row["from_id"] == row["to_id"]:
            problems.append(f"{row.where}: {row['from_id']} is linked to itself")
        if pair in seen:
            problems.append(f"{row.where}: {' '.join(pair)} repeats line "
                            f"{seen[pair].rsplit(' ', 1)[-1]}")
        seen.setdefault(pair, row.where)
        if row["type"] == "ALTERNATIVE_TO" and row["from_id"] > row["to_id"]:
            problems.append(f"{row.where}: ALTERNATIVE_TO {row['from_id']} {row['to_id']} "
                            "does not have the lower id first")
    return problems


def check_out_of_stock(d: Data):
    in_stock = {row["id"] for row in d.products if row["in_stock"] == "true"}
    alternatives: dict[str, set[str]] = {}
    for row in d.links:
        if row["type"] == "ALTERNATIVE_TO":
            alternatives.setdefault(row["from_id"], set()).add(row["to_id"])
            alternatives.setdefault(row["to_id"], set()).add(row["from_id"])
    return [f"{row.where}: {row['id']} is out of stock and has no in-stock alternative"
            for row in d.products
            if row["in_stock"] == "false" and not alternatives.get(row["id"], set()) & in_stock]


def check_job_sizes(d: Data):
    needed = Counter(row["job_id"] for row in d.needs)
    return [f"{row.where}: {row['id']} needs {needed[row['id']]} products"
            for row in d.jobs
            if not MIN_JOB_PRODUCTS <= needed[row["id"]] <= MAX_JOB_PRODUCTS]


def check_jobs_without_size(d: Data):
    without_size = {row["id"] for row in d.jobs if not row["size_unit"]}
    return [f"{row.where}: {row['job_id']} has no size, but quantity_per_size_unit is "
            f"{row['quantity_per_size_unit']}"
            for row in d.needs
            if row["job_id"] in without_size and Decimal(row["quantity_per_size_unit"]) != 0]


# --------------------------------------------------------------------------
# Supplier rules
# --------------------------------------------------------------------------

def check_raw_parse(d: Data):
    problems = list(d.raw_errors)
    for row in d.pricelists:
        raw = d.raw.get(row["id"])
        if raw is None:
            continue
        where = f"pricelists/raw/{row['file']}"
        if not raw.offers:
            problems.append(f"{where}: no items")
        seen = set()
        for offer in raw.offers:
            if not offer.item_code.strip() or not offer.description.strip():
                problems.append(f"{where} line {offer.line}: empty item code or description")
            if offer.item_code in seen:
                problems.append(f"{where} line {offer.line}: {offer.item_code} is listed twice")
            seen.add(offer.item_code)
            if offer.price <= 0 or offer.moq <= 0 or offer.lead_time_days == 0:
                problems.append(f"{where} line {offer.line}: {offer.item_code} has a zero "
                                "price, minimum order or lead time")
    return problems


def check_raw_agrees(d: Data):
    """What a raw file states about itself matches the files written by us."""
    d.need_raw()
    suppliers = {row["id"]: row for row in d.suppliers}
    mapping = {(row["supplier_id"], row["item_code"]): row for row in d.mapping}
    problems = []
    for row in d.pricelists:
        raw, supplier = d.raw[row["id"]], suppliers[row["supplier_id"]]
        where = f"pricelists/raw/{row['file']}"
        if raw.currency != supplier["currency"]:
            problems.append(f"{where}: prices are in {raw.currency}, suppliers.csv says "
                            f"{supplier['currency']}")
        if raw.supplier_name is not None and raw.supplier_name != supplier["name"]:
            problems.append(f"{where} line 1: supplier name is {raw.supplier_name!r}")
        if raw.valid_from is not None and raw.valid_from != row["valid_from"]:
            problems.append(f"{where} line 2: valid from {raw.valid_from}, pricelists.csv "
                            f"says {row['valid_from']}")
        for offer in raw.offers:
            mapped = mapping.get((row["supplier_id"], offer.item_code))
            if offer.units_per_supplier_unit is None or mapped is None:
                continue
            if offer.units_per_supplier_unit != Decimal(mapped["product_units_per_supplier_unit"]):
                problems.append(
                    f"{where} line {offer.line}: {offer.item_code} packs "
                    f"{offer.units_per_supplier_unit} per carton, the mapping says "
                    f"{mapped['product_units_per_supplier_unit']}")
    return problems


def check_coverage(d: Data):
    counts = d.products_by_supplier_count()
    all_suppliers = len(d.suppliers)
    problems = []
    if counts[all_suppliers] < MIN_FOUR_SUPPLIERS:
        problems.append(f"{counts[all_suppliers]} products are offered by all "
                        f"{all_suppliers} suppliers, expected at least {MIN_FOUR_SUPPLIERS}")
    if counts[1] < MIN_ONE_SUPPLIER:
        problems.append(f"{counts[1]} products are offered by exactly one supplier, "
                        f"expected at least {MIN_ONE_SUPPLIER}")
    if counts[0] < MIN_NO_SUPPLIER:
        problems.append(f"{counts[0]} products are offered by no supplier, "
                        f"expected at least {MIN_NO_SUPPLIER}")
    detail = (f"{counts[all_suppliers]} with {all_suppliers} suppliers, "
              f"{counts[1]} with one, {counts[0]} with none")
    return problems, detail


def check_landed_cost(d: Data):
    retail = {row["id"]: Decimal(row["retail_price_eur"]) for row in d.products}
    problems = []
    highest = Decimal(0)
    for offer in d.current_offers():
        share = offer.landed_eur / retail[offer.product_id]
        highest = max(highest, share)
        if share > MAX_LANDED_SHARE:
            problems.append(
                f"{offer.supplier_id} {offer.item_code} ({offer.product_id}): lands at "
                f"{offer.landed_eur:.2f} EUR, {share:.0%} of the retail price "
                f"{retail[offer.product_id]}")
    return problems, f"highest is {highest:.1%}"


def cheapest_with_top_moq(offers: list[Offer]) -> list[str]:
    """Products with several offers where one offer has both the strictly lowest
    landed cost and the strictly highest minimum order, both in the shop's unit."""
    by_product: dict[str, list[tuple[Decimal, Decimal]]] = {}
    for offer in offers:
        by_product.setdefault(offer.product_id, []).append(
            (offer.landed_eur, offer.moq_shop_units))
    found = []
    for product_id, rows in sorted(by_product.items()):
        if len(rows) < 2:
            continue
        rows.sort()
        cost, moq = rows[0]
        if rows[1][0] > cost and all(other < moq for _, other in rows[1:]):
            found.append(product_id)
    return found


def check_cheapest_top_moq(d: Data):
    found = cheapest_with_top_moq(d.current_offers())
    problems = []
    if len(found) < MIN_CHEAPEST_HAS_TOP_MOQ:
        problems.append(f"{len(found)} products ({' '.join(found)}), expected at least "
                        f"{MIN_CHEAPEST_HAS_TOP_MOQ}")
    return problems, f"{len(found)} products: {' '.join(found)}"


def list_changes(d: Data) -> dict[str, dict[str, list[str]]]:
    """Per supplier, the item codes that went up, went down, were dropped and were added."""
    d.need_raw()
    changes = {}
    for supplier_id, (previous, current) in d.list_pairs().items():
        if previous is None:
            raise CannotRun(f"{supplier_id} has no previous list")
        old = {offer.item_code: offer.price for offer in d.raw[previous["id"]].offers}
        new = {offer.item_code: offer.price for offer in d.raw[current["id"]].offers}
        changes[supplier_id] = {
            "up": [code for code in new if code in old and new[code] > old[code]],
            "down": [code for code in new if code in old and new[code] < old[code]],
            "dropped": [code for code in old if code not in new],
            "added": [code for code in new if code not in old],
        }
    return changes


def check_lists_differ(d: Data):
    problems = []
    details = []
    for supplier_id, kinds in list_changes(d).items():
        for kind, codes in kinds.items():
            if not codes:
                verb = "went" if kind in ("up", "down") else "was"
                problems.append(f"{supplier_id}: no item {verb} {kind} between the previous "
                                "and the current list")
        details.append(f"{supplier_id} " + "/".join(str(len(codes)) for codes in kinds.values()))
    return problems, "up/down/dropped/added: " + ", ".join(details)


# --------------------------------------------------------------------------
# Repeatability
# --------------------------------------------------------------------------

def check_repeatable(d: Data):
    problems = []
    with tempfile.TemporaryDirectory(prefix="liepa-relate-validate-") as folder:
        out = Path(folder)
        run = subprocess.run(
            [sys.executable, str(GENERATOR), "--out", str(out)],
            cwd=ROOT, capture_output=True, text=True, timeout=300)
        if run.returncode != 0:
            message = (run.stdout + run.stderr).strip().splitlines()
            if any(line.startswith("Traceback") for line in message):
                message = message[-1:]  # the error itself, not the call stack
            return [f"{GENERATOR.name} ended with status {run.returncode}", *message]
        generated = sorted(path.relative_to(out) for path in out.rglob("*") if path.is_file())
        if not generated:
            return [f"{GENERATOR.name} wrote no files"]
        for name in generated:
            committed = DATA / name
            if not committed.is_file():
                problems.append(f"{name.as_posix()}: written by the generator, missing in data/")
            elif committed.read_bytes() != (out / name).read_bytes():
                ours = committed.read_bytes().split(b"\n")
                theirs = (out / name).read_bytes().split(b"\n")
                line = next((n for n, (a, b) in enumerate(zip(ours, theirs), start=1) if a != b),
                            min(len(ours), len(theirs)) + 1)
                problems.append(f"{name.as_posix()}: differs from the generator's output "
                                f"at line {line}")
        # Folders the generator owns: nothing else may be in them.
        for folder_name in sorted({name.parent for name in generated if name.parent != Path(".")}):
            for path in sorted((DATA / folder_name).iterdir()):
                if path.is_file() and path.relative_to(DATA) not in generated:
                    problems.append(f"{path.relative_to(DATA).as_posix()}: not written by "
                                    "the generator")
    return problems, f"{len(generated)} files"


# --------------------------------------------------------------------------
# Running and reporting
# --------------------------------------------------------------------------

CHECKS = [
    ("Format", [
        ("Every expected file exists, and no other CSV files are beside them", check_files),
        ("Files are UTF-8 without a byte order mark, with LF line endings", check_encoding),
        ("Header rows have the expected column names", check_headers),
        ("Files are comma separated, with quotes only where needed", check_separator_and_quotes),
        ("Dates, numbers and coded values have the right format", check_value_formats),
        ("Required columns are never empty", check_required),
        ("Identifiers match their patterns", check_id_patterns),
        ("Identifiers are unique within their file", check_unique_ids),
    ]),
    ("References", [
        ("Every category_id and parent_id points at a category", check_category_refs),
        ("Every product_id points at a product", check_product_refs),
        ("Every job_id points at a job", check_job_refs),
        ("Every supplier_id points at a supplier", check_supplier_refs),
        ("Every replaces_id points at an older list of the same supplier", check_replaces),
        ("Products belong to leaf categories only", check_leaf_categories),
        ("Every listed raw file exists, and every raw file is listed", check_raw_files_listed),
        ("Every item on a raw price list has a mapping row", check_raw_items_mapped),
        ("Every mapping row matches an item on at least one list", check_mapping_rows_used),
    ]),
    ("Catalogue rules", [
        ("name_lv and name_en are unique", check_unique_names),
        ("Units are from the allowed list; pack_size is filled exactly for iepak", check_units),
        ("No self-links, no duplicate links, ALTERNATIVE_TO has the lower id first", check_links),
        ("Every out-of-stock product has an in-stock alternative", check_out_of_stock),
        (f"Every job needs between {MIN_JOB_PRODUCTS} and {MAX_JOB_PRODUCTS} products",
         check_job_sizes),
        ("Jobs without a size have quantity_per_size_unit 0 on every row", check_jobs_without_size),
    ]),
    ("Supplier rules", [
        ("Raw price lists parse in their supplier's format", check_raw_parse),
        ("Raw price lists agree with suppliers.csv, pricelists.csv and the mapping",
         check_raw_agrees),
        ("Coverage of products by suppliers on the current lists", check_coverage),
        (f"Landed cost is at most {MAX_LANDED_SHARE:.0%} of retail for every current offer",
         check_landed_cost),
        (f"At least {MIN_CHEAPEST_HAS_TOP_MOQ} products have a cheapest offer with the "
         "highest MOQ", check_cheapest_top_moq),
        ("Each current list differs from its previous list", check_lists_differ),
    ]),
    ("Repeatability", [
        ("generate_price_lists.py reproduces the committed files byte for byte",
         check_repeatable),
    ]),
]


def run_check(title: str, function, d: Data) -> bool:
    detail = ""
    try:
        result = function(d)
        problems, detail = result if isinstance(result, tuple) else (result, "")
    except CannotRun as error:
        problems = [f"could not run: {error}"]
    except (KeyError, InvalidOperation, ValueError, ZeroDivisionError, OSError,
            subprocess.SubprocessError) as error:
        # A broken file is reported by the format checks; this check then has
        # nothing sound to work on.
        problems = [f"could not run: {type(error).__name__}: {error}"]
    passed = not problems
    print(f"  {'PASS' if passed else 'FAIL'}  {title}"
          + (f" ({detail})" if passed and detail else ""))
    for problem in problems[:MAX_SHOWN]:
        print(f"          {problem}")
    if len(problems) > MAX_SHOWN:
        print(f"          and {len(problems) - MAX_SHOWN} more")
    return passed


def print_summary(d: Data) -> None:
    print("Summary")
    parents = {row["parent_id"] for row in d.categories if row["parent_id"]}
    top = sum(1 for row in d.categories if not row["parent_id"])
    leaves = sum(1 for row in d.categories if row["id"] not in parents)
    print(f"  Categories: {len(d.categories)} ({top} top-level, {leaves} leaf)")
    out_of_stock = sum(1 for row in d.products if row["in_stock"] == "false")
    print(f"  Products: {len(d.products)} ({out_of_stock} out of stock)")
    by_type = Counter(row["type"] for row in d.links)
    print(f"  Links: {len(d.links)} ("
          + ", ".join(f"{kind} {by_type[kind]}" for kind in sorted(by_type)) + ")")
    print(f"  Jobs: {len(d.jobs)}")
    print(f"  Job needs: {len(d.needs)}")
    print("  Items per supplier:")
    print("    supplier  previous  current")
    for supplier_id, (previous, current) in d.list_pairs().items():
        counts = ["-" if row is None or row["id"] not in d.raw
                  else str(len(d.raw[row["id"]].offers)) for row in (previous, current)]
        print(f"    {supplier_id:<8}  {counts[0]:>8}  {counts[1]:>7}")
    counts = d.products_by_supplier_count()
    print("  Products by number of suppliers on the current lists: "
          + ", ".join(f"{n}: {count}" for n, count in enumerate(counts)))


def main() -> int:
    # Latvian names in a message must not stop the script on a console that
    # cannot show them.
    sys.stdout.reconfigure(errors="backslashreplace")

    d = Data()
    results = []
    for section, checks in CHECKS:
        print(section)
        for title, function in checks:
            results.append(run_check(title, function, d))
        print()

    try:
        print_summary(d)
    except (CannotRun, KeyError, InvalidOperation, ValueError) as error:
        print(f"  The summary stops here: the data is too broken to count ({error})")
    print()

    failed = results.count(False)
    if failed:
        print(f"Result: {failed} of {len(results)} checks FAILED")
        return 1
    print(f"Result: all {len(results)} checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
