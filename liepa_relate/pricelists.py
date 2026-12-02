"""The raw price lists: one parser per supplier format.

Each supplier sends its price list in its own layout. parse_s1 to parse_s4
read one layout each, and parse_raw_price_list picks the parser by supplier
id. The validation script and the loader both read the raw files through this
module, so a line means the same thing to both.

Standard library only.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path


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
