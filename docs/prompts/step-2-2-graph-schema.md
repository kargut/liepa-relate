# Step 2.2: the graph schema

Read `docs/project.md`, `docs/prompts/00-conventions.md` and
`docs/relate-notes.md` first. Then read `data/README.md` and the header row of
every file under `data/`.

## Goal

Fix the exact shape of the graph before the loader is written: every label,
relationship type and property, and which CSV column each one comes from. The
loader in Step 2.3 and the MCP tools in Step 3 will both be written against
this document, so it has to be complete and unambiguous.

This step writes a document and a small Python module. It loads no data.

## The schema

Use these names exactly. Where `docs/relate-notes.md` shows that Relate cannot
do something this schema assumes, keep the names, apply the replacement from
the notes, and say so in the document.

### Nodes

| Label | Key | Other properties |
|---|---|---|
| `Supplier` | `id` | `name`, `city`, `country`, `currency`, `incoterm`, `freight_pct`, `default_lead_time_days` |
| `PriceList` | `id` | `valid_from`, `currency`, `file`, `is_current` |
| `Offer` | `id` | `item_code`, `description`, `supplier_unit`, `unit_price`, `currency`, `moq`, `lead_time_days`, `product_units_per_supplier_unit`, `price_per_product_unit`, `moq_product_units`, `landed_cost_eur` |
| `Product` | `id` | `name_lv`, `name_en`, `search_text`, `unit`, `pack_size`, `retail_price_eur`, `in_stock` |
| `Category` | `id` | `name_lv`, `name_en` |
| `Job` | `id` | `name_lv`, `name_en`, `size_unit`, `description_en` |
| `Assumption` | `key` | `value`, `note` |

### Relationships

| Pattern | Properties |
|---|---|
| `(Supplier)-[:PUBLISHES]->(PriceList)` | none |
| `(PriceList)-[:REPLACES]->(PriceList)` | none |
| `(PriceList)-[:CONTAINS]->(Offer)` | none |
| `(Offer)-[:SUPERSEDES]->(Offer)` | none |
| `(Offer)-[:IS_FOR]->(Product)` | none |
| `(Product)-[:IN]->(Category)` | none |
| `(Category)-[:PART_OF]->(Category)` | none |
| `(Product)-[:ALTERNATIVE_TO]->(Product)` | `note` |
| `(Product)-[:USED_WITH]->(Product)` | `note` |
| `(Job)-[:NEEDS]->(Product)` | `quantity_fixed`, `quantity_per_size_unit`, `note` |

### Points that need care

- **Offer id.** An offer is one line of one price list, so its id is the price
  list id and the item code joined by a slash: `PL-S2-2026-09/YW10481`. The
  same item on the previous list is a different `Offer` node.
- **`SUPERSEDES`.** An offer on a current list points to the offer with the
  same supplier and item code on the list it replaces, when there is one. This
  makes "what changed in price" one hop in the graph.
- **`is_current`.** True for a price list that no other list replaces.
- **Derived offer properties.** The loader calculates these once, so every
  tool gives the same numbers:
  - `price_per_product_unit` is `unit_price` divided by
    `product_units_per_supplier_unit`, in the supplier's currency.
  - `moq_product_units` is `moq` multiplied by
    `product_units_per_supplier_unit`.
  - `landed_cost_eur` is the cost of one product unit in euros without VAT.
    The formula already exists in `scripts/validate_sample_data.py`. Find it
    and describe that exact formula; do not invent a second one.
- **`ALTERNATIVE_TO`** is stored once per pair and always matched without a
  direction. **`USED_WITH`** has a direction.
- **`search_text`** is `name_lv` and `name_en` joined, lower-cased, with
  diacritics removed (`ā` to `a`, `ļ` to `l`, and so on). It exists so search
  still works if Relate's full-text search does not fold Latvian letters.
- **Money** is stored as numbers with the precision the source files have.
  Say in the document how they are stored, based on `docs/relate-notes.md`.
- **The confidential side** is `Supplier`, `PriceList`, `Offer` and everything
  attached to them. The public side is `Product`, `Category` and `Job`.
  `Assumption` is public. State this in the document; Step 3 depends on it.

## Files to create

### `docs/graph-schema.md`

- A Mermaid diagram of the labels and relationship types.
- The two tables above, extended with a type for every property and the file
  and column it comes from. Derived properties say "calculated" and give the
  formula.
- The constraints and indexes to create, in the syntax that
  `docs/relate-notes.md` found to work: a uniqueness constraint on the key of
  every label, and the search index if Relate supports one.
- The points above, in your own words, each with one example taken from the
  real data files.
- A section "Expected counts" giving the number of nodes per label and
  relationships per type, counted from the CSV files.

### `liepa_relate/schema.py`

Create the package folder `liepa_relate/` at the repository root with an empty
`__init__.py`. `schema.py` holds the schema as data, so the loader and the
tools never spell a label or property by hand:

- Constants for every label, relationship type and property name.
- The list of constraint and index statements.
- The list of confidential labels.

No Relate import and no file access in this module.

## Rules

- Do not rename anything in the tables. If you think a name or a property is
  wrong or missing, keep the table as it is and raise it in your final report.
- Every property traces back to a column or a stated formula. Nothing is
  invented.

## Done when

- `docs/graph-schema.md` covers every label, relationship type and property.
- Every column of every file under `data/catalogue`, `data/suppliers`,
  `data/mapping` and `data/pricelists/pricelists.csv` is either mapped to a
  property or listed as deliberately not loaded, with the reason.
- The expected counts are in the document.
- `python -c "import liepa_relate.schema"` runs without error.
