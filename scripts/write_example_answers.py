"""Write docs/example-answers.md from a run of the queries on the store.

Run from the repository root:

    python scripts/write_example_answers.py

For each query in queries/ the script runs one example on
store/liepa-relate.rl and writes the question, the parameters and the rows it
got back as a table. No result in the document is written by hand: to change
an example, change EXAMPLES below and run the script again. Run it also after
the store was rebuilt from changed data.

The store is opened read-only. Two runs on the same store give the same file,
byte for byte.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "store" / "liepa-relate.rl"
TARGET = ROOT / "docs" / "example-answers.md"

# The script is run as a file, so Python looks for modules in scripts/ and
# does not find the liepa_relate package beside it.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import relate  # noqa: E402

from liepa_relate import queries  # noqa: E402
from liepa_relate.text import fold  # noqa: E402

SEARCH_TYPED = "skrūv"      # what a customer types; the query gets it folded

# (query, parameters, what the example shows). In the order of the questions
# in docs/project.md.
EXAMPLES = (
    ("compare_offers", {"product_id": "P021", "quantity": 500},
     "Product `P021` is the white sanitary silicone, and the shop wants 500 cartridges. "
     "The cheapest offer is not always one that can be ordered: `orderable` is `no` where "
     "the minimum order in `moq_product_units` is above the quantity."),
    ("single_source_products", {},
     "These products are on the current price list of one supplier only. If that supplier "
     "drops the item, the shop has no second source."),
    ("price_changes", {},
     "Every item whose price on the current list differs from its price on the list before. "
     "The largest rise comes first and the largest cut last. `previous_valid_from` and "
     "`valid_from` are the dates of the two lists."),
    ("landed_cost_assumptions", {},
     "What `landed_cost_eur` was calculated from, for each supplier: the exchange rate of "
     "its currency, its freight percentage and the import duty. All of them are fixed demo "
     "values and not real or current rates."),
    ("materials_for_job", {"job_id": "J01", "size": 6},
     "Job `J01` is tiling a bathroom floor, here of 6 m². `quantity_needed` is what the job "
     "uses, and `quantity` is that rounded up to whole product units."),
    ("alternatives", {"product_id": "P002"},
     "Product `P002` is the beige floor tile, which is out of stock. The relationship is "
     "stored from `P001` to `P002`, and the query finds it from either end."),
    ("goes_with", {"product_id": "P002"},
     "What a customer buying the beige floor tile `P002` normally also needs."),
    ("search_products", {"text": fold(SEARCH_TYPED), "limit": 10},
     f"A customer types `{SEARCH_TYPED}`, the stem of *skrūve* (screw). The caller folds it "
     f"to `{fold(SEARCH_TYPED)}`. Products with a word that begins with it come first, with "
     "`starts_word` `yes`. After them come the products that have it inside a compound such "
     "as *kokskrūve* (wood screw), which a full-text search alone does not find."),
    ("get_product", {"product_id": "P009"},
     "Product `P009` is a tile spacer, sold by the pack. `category_path` lists its "
     "categories from the top-level category down to its own."),
    ("list_jobs", {},
     "The jobs that `materials_for_job` can work out. `size_unit` is empty for a job that "
     "needs the same materials every time."),
)

MONEY = ("unit_price", "previous_unit_price", "retail_price_eur", "line_cost_eur",
         "total_landed_cost_eur")
RIGHT = MONEY + ("landed_cost_eur", "change_pct", "moq_product_units", "lead_time_days",
                 "quantity_needed", "quantity", "eur_per_currency_unit", "freight_pct",
                 "duty_pct")

INTRO = """\
# Example answers

One worked example for each query in `queries/`, run on the store
`store/liepa-relate.rl`. This file is written by
`scripts/write_example_answers.py` from what the queries returned. Do not
edit it by hand: run the script again.

All data is invented for the demo. The suppliers are the four demo factories,
so the purchase prices shown here are not confidential. In the real use of
the project, the first four queries are for the shop owner only.

Columns are named as the queries return them. Amounts ending in `_eur` are in
euros. `landed_cost_eur` is the cost of one product unit once it has arrived,
without VAT; it is shown here with four decimals and stored with full
precision. Retail prices include VAT.
"""


def shown(column: str, value) -> str:
    """One value as the table shows it."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if column == "category_path":
        return " > ".join(f"{category['category_id']} {category['name_en']}"
                          for category in value)
    if column == "change_pct":
        return f"{value:+.2f}"
    if column == "landed_cost_eur":
        return f"{value:.4f}"
    if column in MONEY:
        return f"{value:.2f}"
    if isinstance(value, float):
        return f"{value:.6f}".rstrip("0").rstrip(".")
    return str(value).replace("|", "\\|")


def table(rows: list[dict]) -> list[str]:
    if not rows:
        return ["The query returned no rows."]
    columns = list(rows[0])
    lines = ["| " + " | ".join(f"`{column}`" for column in columns) + " |",
             "|" + "|".join("---:" if column in RIGHT else "---" for column in columns) + "|"]
    lines += ["| " + " | ".join(shown(column, row[column]) for column in columns) + " |"
              for row in rows]
    return lines


def section(conn, name: str, parameters: dict, note: str) -> list[str]:
    query = queries.load(name)
    rows = queries.run(conn, name, parameters)
    lines = [f"## `{name}`", "", f"**Question:** {query.question}", ""]
    if parameters:
        lines.append("**Parameters:** " + ", ".join(
            f"`{key}` = `{value}`" for key, value in parameters.items()))
    else:
        lines.append("**Parameters:** none")
    lines += ["", note, ""] + table(rows)
    if name == "materials_for_job":
        total = sum(round(row["line_cost_eur"] * 100) for row in rows) / 100
        lines += ["", f"The caller adds up `line_cost_eur`: {total:.2f} EUR for the "
                      f"{len(rows)} lines."]
    return lines + [""]


def main() -> int:
    try:
        conn = relate.connect(str(STORE), read_only=True)
    except relate.Error as error:
        print(f"{STORE.relative_to(ROOT).as_posix()} cannot be opened read-only: {error}")
        return 1
    try:
        lines = [INTRO]
        for name, parameters, note in EXAMPLES:
            lines += section(conn, name, parameters, note)
    finally:
        conn.close()

    missing = sorted(set(queries.names()) - {name for name, _, _ in EXAMPLES})
    if missing:
        print(f"No file was written: EXAMPLES has no example for {', '.join(missing)}.")
        return 1

    text = "\n".join(lines).rstrip("\n") + "\n"
    with TARGET.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"Wrote {TARGET.relative_to(ROOT).as_posix()}: {len(EXAMPLES)} examples.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
