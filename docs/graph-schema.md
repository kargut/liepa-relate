# Graph schema

The exact shape of the graph: every label, relationship type and property, its
type in Relate, and the file and column it comes from. The loader (Step 2.3)
and the MCP tools (Step 3) are written against this document. The same names
are kept as data in `liepa_relate/schema.py`.

All paths below are relative to `data/`. Types are Relate types: `STRING`,
`INTEGER`, `FLOAT`, `BOOLEAN` and `DATE`.

## Diagram

```mermaid
graph TD
  subgraph confidential [Confidential side]
    Supplier -->|PUBLISHES| PriceList
    PriceList -->|REPLACES| PriceList
    PriceList -->|CONTAINS| Offer
    Offer -->|SUPERSEDES| Offer
  end
  subgraph public [Public side]
    Product -->|IN| Category
    Category -->|PART_OF| Category
    Product -->|ALTERNATIVE_TO| Product
    Product -->|USED_WITH| Product
    Job -->|NEEDS| Product
    Assumption
  end
  Offer -->|IS_FOR| Product
```

`Assumption` nodes have no relationships. `IS_FOR` is the only relationship
that crosses from one side to the other.

## Nodes

Three rules apply to every table in this section:

- An empty CSV field is not stored. The loader does not set the property, and
  a query reads it as `null`.
- A `FLOAT` property is always sent as a Python `float`, also when the source
  says `15` or `1`. See [Money and numbers](#money-and-numbers).
- "Calculated" means the loader works the value out. The formula is given in
  the table or in [Points that need care](#points-that-need-care).

### `Supplier`

One node per row of `suppliers/suppliers.csv`. Key: `id`.

| Property | Type | Source |
|---|---|---|
| `id` | `STRING` | `suppliers/suppliers.csv`, `id` |
| `name` | `STRING` | `suppliers/suppliers.csv`, `name` |
| `city` | `STRING` | `suppliers/suppliers.csv`, `city` |
| `country` | `STRING` | `suppliers/suppliers.csv`, `country` |
| `currency` | `STRING` | `suppliers/suppliers.csv`, `currency` |
| `incoterm` | `STRING` | `suppliers/suppliers.csv`, `incoterm` |
| `freight_pct` | `FLOAT` | `suppliers/suppliers.csv`, `freight_pct`. A percentage: `15` means 15% |
| `default_lead_time_days` | `INTEGER` | `suppliers/suppliers.csv`, `default_lead_time_days` |

### `PriceList`

One node per row of `pricelists/pricelists.csv`. Key: `id`.

| Property | Type | Source |
|---|---|---|
| `id` | `STRING` | `pricelists/pricelists.csv`, `id` |
| `valid_from` | `DATE` | `pricelists/pricelists.csv`, `valid_from`, sent as a `datetime.date` |
| `currency` | `STRING` | `suppliers/suppliers.csv`, `currency` of the supplier in `supplier_id`. `pricelists.csv` has no currency column |
| `file` | `STRING` | `pricelists/pricelists.csv`, `file` |
| `is_current` | `BOOLEAN` | Calculated: `true` when no row of `pricelists.csv` has this id in `replaces_id` |

### `Offer`

One node per item line of every raw price list under `pricelists/raw/`. Key:
`id`. The raw files are read with `parse_raw_price_list` from
`liepa_relate/pricelists.py`, which has one parser per supplier format.

| Property | Type | Source |
|---|---|---|
| `id` | `STRING` | Calculated: the price list `id`, a slash, the `item_code` |
| `item_code` | `STRING` | Raw price list, see the next table |
| `description` | `STRING` | Raw price list, see the next table |
| `supplier_unit` | `STRING` | Raw price list, see the next table. In the supplier's words, not a shop unit code |
| `unit_price` | `FLOAT` | Raw price list, see the next table. Per supplier unit, in `currency` |
| `currency` | `STRING` | The `currency` of the price list that contains the offer |
| `moq` | `INTEGER` | Raw price list, see the next table. In supplier units |
| `lead_time_days` | `INTEGER` | Raw price list, see the next table |
| `product_units_per_supplier_unit` | `FLOAT` | `mapping/offer_product.csv`, `product_units_per_supplier_unit`, from the row with the list's `supplier_id` and the offer's `item_code` |
| `price_per_product_unit` | `FLOAT` | Calculated: `unit_price / product_units_per_supplier_unit`, in `currency` |
| `moq_product_units` | `FLOAT` | Calculated: `moq * product_units_per_supplier_unit` |
| `landed_cost_eur` | `FLOAT` | Calculated: see [Landed cost](#landed-cost) |

Each supplier names its columns differently:

| Property | S1 | S2 | S3 | S4 |
|---|---|---|---|---|
| `item_code` | `Item No` | `Code` | `SKU` | `Ref` |
| `description` | `Description` | `Product` | `Item`, a comma and a space, `Size` | `Goods Description` |
| `supplier_unit` | `Unit` | the fixed text `ctn` | the fixed text `pc` | `UOM` |
| `unit_price` | `Unit Price (USD)` | `Price/CTN (RMB)` | `FOB Price USD` | `CIF Riga USD`, without the `$` |
| `moq` | `MOQ` | `Min. Order (CTN)` | `MOQ (pcs)` | `Min Qty` |
| `lead_time_days` | `Lead Time (days)` | `Delivery`, the number before `days` | `Remarks`, the number in `Lead time N days`. When `Remarks` is empty: the supplier's `default_lead_time_days` | `ETD days` |

### `Product`

One node per row of `catalogue/products.csv`. Key: `id`.

| Property | Type | Source |
|---|---|---|
| `id` | `STRING` | `catalogue/products.csv`, `id` |
| `name_lv` | `STRING` | `catalogue/products.csv`, `name_lv` |
| `name_en` | `STRING` | `catalogue/products.csv`, `name_en` |
| `search_text` | `STRING` | Calculated: see [`search_text`](#search_text) |
| `unit` | `STRING` | `catalogue/products.csv`, `unit` |
| `pack_size` | `STRING` | `catalogue/products.csv`, `pack_size`, such as `200 gab`. Filled only when `unit` is `iepak` |
| `retail_price_eur` | `FLOAT` | `catalogue/products.csv`, `retail_price_eur`. Includes VAT |
| `in_stock` | `BOOLEAN` | `catalogue/products.csv`, `in_stock`: `true` or `false` |

### `Category`

One node per row of `catalogue/categories.csv`. Key: `id`.

| Property | Type | Source |
|---|---|---|
| `id` | `STRING` | `catalogue/categories.csv`, `id` |
| `name_lv` | `STRING` | `catalogue/categories.csv`, `name_lv` |
| `name_en` | `STRING` | `catalogue/categories.csv`, `name_en` |

### `Job`

One node per row of `catalogue/jobs.csv`. Key: `id`.

| Property | Type | Source |
|---|---|---|
| `id` | `STRING` | `catalogue/jobs.csv`, `id` |
| `name_lv` | `STRING` | `catalogue/jobs.csv`, `name_lv` |
| `name_en` | `STRING` | `catalogue/jobs.csv`, `name_en` |
| `size_unit` | `STRING` | `catalogue/jobs.csv`, `size_unit`. Empty for a job without a size, such as `J05` |
| `description_en` | `STRING` | `catalogue/jobs.csv`, `description_en` |

### `Assumption`

One node per row of `assumptions.csv`. Key: `key`.

| Property | Type | Source |
|---|---|---|
| `key` | `STRING` | `assumptions.csv`, `key` |
| `value` | `FLOAT` | `assumptions.csv`, `value` |
| `note` | `STRING` | `assumptions.csv`, `note` |

## Relationships

Every relationship is stored once, with the direction shown.

| Pattern | Created from | Properties |
|---|---|---|
| `(Supplier)-[:PUBLISHES]->(PriceList)` | `pricelists/pricelists.csv`: from the supplier in `supplier_id` to the list in `id` | none |
| `(PriceList)-[:REPLACES]->(PriceList)` | `pricelists/pricelists.csv`: from the list in `id` to the older list in `replaces_id`, when it is filled | none |
| `(PriceList)-[:CONTAINS]->(Offer)` | Each raw file: from the list whose `file` it is to every offer read from it | none |
| `(Offer)-[:SUPERSEDES]->(Offer)` | Calculated: see [`SUPERSEDES`](#supersedes) | none |
| `(Offer)-[:IS_FOR]->(Product)` | `mapping/offer_product.csv`: the row with the list's `supplier_id` and the offer's `item_code` gives the `product_id` | none |
| `(Product)-[:IN]->(Category)` | `catalogue/products.csv`: from the product in `id` to the category in `category_id` | none |
| `(Category)-[:PART_OF]->(Category)` | `catalogue/categories.csv`: from the category in `id` to its parent in `parent_id`, when it is filled | none |
| `(Product)-[:ALTERNATIVE_TO]->(Product)` | `catalogue/product_links.csv`, rows with `type` `ALTERNATIVE_TO`: from `from_id` to `to_id` | `note` |
| `(Product)-[:USED_WITH]->(Product)` | `catalogue/product_links.csv`, rows with `type` `USED_WITH`: from `from_id` to `to_id` | `note` |
| `(Job)-[:NEEDS]->(Product)` | `catalogue/job_needs.csv`: from `job_id` to `product_id` | `quantity_fixed`, `quantity_per_size_unit`, `note` |

Relationship properties:

| Relationship | Property | Type | Source |
|---|---|---|---|
| `ALTERNATIVE_TO` | `note` | `STRING` | `catalogue/product_links.csv`, `note` |
| `USED_WITH` | `note` | `STRING` | `catalogue/product_links.csv`, `note` |
| `NEEDS` | `quantity_fixed` | `FLOAT` | `catalogue/job_needs.csv`, `quantity_fixed` |
| `NEEDS` | `quantity_per_size_unit` | `FLOAT` | `catalogue/job_needs.csv`, `quantity_per_size_unit` |
| `NEEDS` | `note` | `STRING` | `catalogue/job_needs.csv`, `note` |

## Where every column goes

No column of the files written by us is dropped. Each one becomes a property,
or a relationship, or both.

| File | Column | Becomes |
|---|---|---|
| `assumptions.csv` | `key`, `value`, `note` | `Assumption` properties |
| `catalogue/categories.csv` | `id`, `name_lv`, `name_en` | `Category` properties |
| `catalogue/categories.csv` | `parent_id` | `PART_OF` |
| `catalogue/products.csv` | `id`, `name_lv`, `name_en`, `unit`, `pack_size`, `retail_price_eur`, `in_stock` | `Product` properties. `name_lv` and `name_en` also give `search_text` |
| `catalogue/products.csv` | `category_id` | `IN` |
| `catalogue/product_links.csv` | `from_id`, `to_id` | The two ends of the relationship |
| `catalogue/product_links.csv` | `type` | The relationship type: `ALTERNATIVE_TO` or `USED_WITH` |
| `catalogue/product_links.csv` | `note` | `note` on the relationship |
| `catalogue/jobs.csv` | `id`, `name_lv`, `name_en`, `size_unit`, `description_en` | `Job` properties |
| `catalogue/job_needs.csv` | `job_id`, `product_id` | The two ends of `NEEDS` |
| `catalogue/job_needs.csv` | `quantity_fixed`, `quantity_per_size_unit`, `note` | `NEEDS` properties |
| `suppliers/suppliers.csv` | `id`, `name`, `city`, `country`, `incoterm`, `freight_pct` | `Supplier` properties. `freight_pct` is also used in `landed_cost_eur` |
| `suppliers/suppliers.csv` | `currency` | `Supplier.currency`, `PriceList.currency` and `Offer.currency` |
| `suppliers/suppliers.csv` | `default_lead_time_days` | `Supplier.default_lead_time_days`, and `Offer.lead_time_days` where S3 writes none |
| `mapping/offer_product.csv` | `supplier_id`, `item_code` | Find the row for an offer. `item_code` is stored on the `Offer` from the raw list |
| `mapping/offer_product.csv` | `product_id` | `IS_FOR` |
| `mapping/offer_product.csv` | `product_units_per_supplier_unit` | `Offer.product_units_per_supplier_unit` and the three calculated offer properties |
| `pricelists/pricelists.csv` | `id`, `valid_from`, `file` | `PriceList` properties. `file` also names the raw file to read |
| `pricelists/pricelists.csv` | `supplier_id` | `PUBLISHES`, and the supplier whose currency the list gets |
| `pricelists/pricelists.csv` | `replaces_id` | `REPLACES`, `PriceList.is_current` and `SUPERSEDES` |

Deliberately not loaded:

| What | Reason |
|---|---|
| `pricelists/source/supplier_items.csv`, the whole file | It is the input of the generator. The loader reads the raw price lists and the mapping, as a real shop would have to. Its columns `base_price`, `on_previous` and `on_current` describe how the lists were generated, not what a supplier sent |
| S2 raw lists, column `Packing` | The number in it, such as 20 in `20 packs/ctn`, is the same as `product_units_per_supplier_unit` in the mapping. The validator checks that the two agree. The text around the number is not kept |
| S3 raw lists, the two title lines | They repeat the supplier name and the valid-from date. The validator checks them against `suppliers.csv` and `pricelists.csv` |

## Constraints and indexes

One uniqueness constraint per label, on its key. The syntax is the one
`docs/relate-notes.md` found to work.

```cypher
CREATE CONSTRAINT supplier_id IF NOT EXISTS FOR (n:Supplier) REQUIRE n.id IS UNIQUE
CREATE CONSTRAINT pricelist_id IF NOT EXISTS FOR (n:PriceList) REQUIRE n.id IS UNIQUE
CREATE CONSTRAINT offer_id IF NOT EXISTS FOR (n:Offer) REQUIRE n.id IS UNIQUE
CREATE CONSTRAINT product_id IF NOT EXISTS FOR (n:Product) REQUIRE n.id IS UNIQUE
CREATE CONSTRAINT category_id IF NOT EXISTS FOR (n:Category) REQUIRE n.id IS UNIQUE
CREATE CONSTRAINT job_id IF NOT EXISTS FOR (n:Job) REQUIRE n.id IS UNIQUE
CREATE CONSTRAINT assumption_key IF NOT EXISTS FOR (n:Assumption) REQUIRE n.key IS UNIQUE
```

One full-text index, for product search:

```cypher
CREATE FULLTEXT INDEX product_name IF NOT EXISTS
FOR (n:Product) ON EACH [n.name_lv, n.name_en]
OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-folding'}}
```

- A uniqueness constraint brings its own index, so the keys need no second
  one. No other index is created.
- The statements work inside a transaction and are undone by a rollback, so
  the loader runs them in the same transaction as the data.
- The analyzer is fixed when the index is created. With `IF NOT EXISTS`, the
  statement does nothing when an index of that name already exists, even one
  with another analyzer. The loader therefore always starts from an empty
  store.
- The same statements are in `liepa_relate/schema.py` as
  `CONSTRAINT_STATEMENTS` and `INDEX_STATEMENTS`.

## Where Relate changes the schema

The names in this document are the ones given for the step. In four places
`docs/relate-notes.md` shows that Relate works differently from what the
schema assumed. The names stay, and the replacement from the notes applies.

| The schema assumed | What Relate does | What applies here |
|---|---|---|
| Money can be stored exactly | There is no decimal type, only 64-bit `INTEGER` and `FLOAT`. A `decimal.Decimal` parameter is refused | Every amount is a `FLOAT`. See [Money and numbers](#money-and-numbers) |
| `ALTERNATIVE_TO` has no direction | `CREATE` refuses a relationship without a direction | It is stored once, with a direction, and always matched without one. See [`ALTERNATIVE_TO` and `USED_WITH`](#alternative_to-and-used_with) |
| Full-text search copes with Latvian word endings | No analyzer stems Latvian. `latvian` is accepted as a name but gives the same results as the default | The index uses `standard-folding`. The search tool adds `*` to each word, and the caller sends a stem such as `flīz` |
| Full-text search may not fold Latvian letters, so `search_text` is needed | The default analyzer keeps diacritics, but `standard-folding` removes them from the stored text and from the query | The index is on `name_lv` and `name_en`. `search_text` is still stored, as the fallback. See [`search_text`](#search_text) |

## Points that need care

### Offer id

An offer is one line of one price list. Its id is the price list id and the
item code, joined by a slash. The same item on two lists is two `Offer` nodes.

Example: S2 lists the item `YW10481` in `S2_2026-03.csv` and in
`S2_2026-09.csv`. The loader creates `PL-S2-2026-03/YW10481` and
`PL-S2-2026-09/YW10481`. Both point to product `P030` with `IS_FOR`.

Item codes are unique within one raw file, and the validator checks this. An
item code never contains a slash in the sample data, so the id splits back
into its two parts at the last slash.

### `SUPERSEDES`

An offer on a list that replaces another list points to the offer with the
same item code on the replaced list, when there is one. The direction is from
the newer offer to the older one, the same as `REPLACES`. The older offer's
id is the `replaces_id` of the newer list, a slash, and the same item code.

Examples, all from S1:

- `PL-S1-2026-09/FT-6060-GR` (6.89 USD) supersedes `PL-S1-2026-03/FT-6060-GR`
  (6.00 USD). The price change is one hop.
- `NT-10MM-SS` is new on the September list. `PL-S1-2026-09/NT-10MM-SS` has no
  outgoing `SUPERSEDES`.
- `SL-600-AL` was dropped. `PL-S1-2026-03/SL-600-AL` has no incoming
  `SUPERSEDES`.

The relationship exists whether or not the price changed. `YW10481` costs
80.00 CNY on both S2 lists and still has one. A tool that reports price
changes compares `unit_price` on the two ends.

### `is_current`

A price list is current when no other list replaces it.

Example: `PL-S2-2026-09` has `replaces_id` `PL-S2-2026-03`, and no row names
`PL-S2-2026-09` in `replaces_id`. So `PL-S2-2026-09` has `is_current` `true`
and `PL-S2-2026-03` has `false`. In the sample data four lists are current,
one per supplier.

An `Offer` has no `is_current` of its own. An offer is current when the list
that contains it is.

### Derived offer properties

The loader calculates three properties once and stores them, so every tool
gives the same numbers.

- `price_per_product_unit` is `unit_price / product_units_per_supplier_unit`.
  It is in the supplier's currency.
- `moq_product_units` is `moq * product_units_per_supplier_unit`.
- `landed_cost_eur` is described in the next section.

Example: `PL-S2-2026-09/YW10481` costs 80.00 CNY per carton, with a minimum
order of 50 cartons. The mapping says one carton is 20 packs of product
`P030`. So `price_per_product_unit` is 80.00 / 20 = `4.0` CNY per pack, and
`moq_product_units` is 50 × 20 = `1000.0` packs.

The units are not always whole. S4 sells the tile `LY-T-6001` by the carton of
1.44 m². Its minimum order of 100 cartons is `144.0` m², and its price of
12.80 USD per carton is `8.88888888888889` USD per m². This is why
`moq_product_units` is a `FLOAT`.

### Landed cost

`landed_cost_eur` is the cost of one product unit in euros, without VAT. The
formula is the one in `liepa_relate/costs.py`, which the validation script
and the loader both call. There is no second formula.

```
factor          = rate * (1 + freight_pct / 100) * (1 + duty_pct / 100)
landed_cost_eur = unit_price / product_units_per_supplier_unit * factor
```

- `rate` is the `value` of the assumption `usd_to_eur` or `cny_to_eur`,
  chosen by the currency of the price list.
- `freight_pct` is the supplier's, from `suppliers/suppliers.csv`.
- `duty_pct` is the `value` of the assumption `duty_pct`.
- VAT (`vat_pct`) is not part of it.

Example: `PL-S2-2026-09/YW10481` is 80.00 CNY per carton of 20 packs. S2 has
20% freight, the rate is 0.13 EUR per CNY, and duty is 5%.

```
factor          = 0.13 * 1.20 * 1.05 = 0.1638
landed_cost_eur = 80.00 / 20 * 0.1638 = 0.6552
```

Three rules follow from the validator and from `docs/relate-notes.md`:

- **Calculate in `Decimal`, convert once.** The loader calculates with
  `decimal.Decimal` in the order shown above, as the validator does, and
  converts the result with `float()` for storage. The same calculation done
  in floats gives a different last digit for 138 of the 268 offers.
- **Do not round.** The stored value has full precision: `7.4877075` for
  `PL-S1-2026-09/FT-6060-GR`. A tool multiplies by the quantity first and
  rounds once at the end, with Relate's `round(x, 2)`.
- **Every offer gets one.** Offers on a replaced list are calculated with the
  same rates as current offers. There is one set of assumptions, not one per
  date.

### `ALTERNATIVE_TO` and `USED_WITH`

`ALTERNATIVE_TO` means two products can replace each other. It is stored once
per pair, from `from_id` to `to_id`, which is from the lower product id to the
higher one. It is always matched without a direction.

Example: the row `P001,P002,ALTERNATIVE_TO,"same tile, different colour"`
becomes `(P001)-[:ALTERNATIVE_TO]->(P002)`. `P002` is out of stock. To find
its alternative, the query must not give a direction:

```cypher
MATCH (a:Product {id: 'P002'})-[:ALTERNATIVE_TO]-(b:Product) RETURN b.id
```

With an arrow from `a` to `b`, this query finds nothing.

`USED_WITH` has a direction. Someone buying the product at the start normally
also needs the product at the end.

Example: `P001,P006,USED_WITH,porcelain tile needs flexible adhesive`. A
customer buying the floor tile `P001` needs the adhesive `P006`. A customer
buying the adhesive is not told to buy that tile. Where the need goes both
ways, the file has two rows and the graph has two relationships:
`P051 → P052` ("studs stand in floor and ceiling tracks") and `P052 → P051`
("tracks hold the studs").

### `search_text`

`search_text` is `name_lv`, one space, and `name_en`, lower-cased, with
diacritics removed. To remove them, decompose the text with Unicode
normalization form NFD and drop the combining marks. Punctuation and digits
stay as they are.

Example: product `P030`.

| | |
|---|---|
| `name_lv` | `Ģipškartona skrūve, 3,5x25 mm` |
| `name_en` | `Drywall screw, 3.5x25 mm` |
| `search_text` | `gipskartona skruve, 3,5x25 mm drywall screw, 3.5x25 mm` |

For all 64 products the result is plain ASCII.

The property was planned for the case that full-text search does not fold
Latvian letters. With the `standard-folding` analyzer it does, so the
full-text index `product_name` is the main way to search, and `search_text`
is not in the index. It stays for what the index cannot do: a full-text query
matches whole words or word beginnings only, and
`p.search_text CONTAINS $text` also finds text in the middle of a word, such
as `karton` in `ģipškartona`. The text in `$text` has to be folded the same
way.

### Money and numbers

Relate has no decimal type. Every amount is stored as a 64-bit `FLOAT`.

- **Source values keep the precision of the file.** `retail_price_eur` and
  `unit_price` have two decimals in the files. The loader sends
  `float("18.90")`, and Relate returns `18.9`.
- **Always a `float`, never an `int`.** A property keeps the type it was sent
  with. `freight_pct` is written `15` in the file. Sent as `15`, it is stored
  as `INTEGER`, next to `FLOAT` values in other nodes. The loader sends
  `15.0`. This applies to every `FLOAT` property in the tables above.
- **No `Decimal` parameters.** Relate refuses them. The loader converts with
  `float()` before it sends a value.
- **Round once, at the end, in Relate.** Tools compute in floats and finish
  with `round(x, 2)`. Relate rounds a half up. Python's `round` does not, so
  expected test answers are computed the way Relate does.
- **Two integers divide as integers.** `7 / 2` is `3` in Relate. Because all
  amounts and quantities are `FLOAT`, the tools do not meet this. `moq` and
  the lead times are the only `INTEGER` properties.

Example: `PL-S1-2026-09/FT-6060-GR` has `unit_price` `6.89` and
`landed_cost_eur` `7.4877075`. For 500 m², a tool returns
`round(500 * 7.4877075, 2)`, which is `3743.85`.

### The confidential side

Purchase data is confidential. Shop data is public.

| Side | Labels | Relationship types |
|---|---|---|
| Confidential | `Supplier`, `PriceList`, `Offer` | `PUBLISHES`, `REPLACES`, `CONTAINS`, `SUPERSEDES`, `IS_FOR` |
| Public | `Product`, `Category`, `Job`, `Assumption` | `IN`, `PART_OF`, `ALTERNATIVE_TO`, `USED_WITH`, `NEEDS` |

`IS_FOR` ends at a public `Product`, but it starts at an `Offer`, so it is
confidential. A public tool never matches a confidential label and never
follows a confidential relationship type.

Example: the public tool `get_product('P001')` returns the retail price
18.90 EUR from the `Product` node. It does not follow `IS_FOR` back to
`PL-S1-2026-09/FT-6060-GR`, where the purchase price of 6.89 USD is.

`Assumption` is public: the exchange rates, duty and VAT are stated with every
result. A supplier's `freight_pct` is not an `Assumption`. It is a property of
`Supplier` and is confidential.

The lists are in `liepa_relate/schema.py` as `CONFIDENTIAL_LABELS`,
`PUBLIC_LABELS` and `CONFIDENTIAL_RELATIONSHIP_TYPES`.

## Expected counts

Counted from the CSV files on 2 December 2026. The loader's report and the
store check in Step 2.4 must give the same numbers.

### Nodes

| Label | Count | Counted as |
|---|---|---|
| `Supplier` | 4 | Rows of `suppliers/suppliers.csv` |
| `PriceList` | 8 | Rows of `pricelists/pricelists.csv` |
| `Offer` | 268 | Item lines of the eight raw files |
| `Product` | 64 | Rows of `catalogue/products.csv` |
| `Category` | 18 | Rows of `catalogue/categories.csv` |
| `Job` | 6 | Rows of `catalogue/jobs.csv` |
| `Assumption` | 4 | Rows of `assumptions.csv` |
| **Total** | **372** | |

### Relationships

| Type | Count | Counted as |
|---|---|---|
| `PUBLISHES` | 8 | One per price list |
| `REPLACES` | 4 | Rows of `pricelists.csv` with a `replaces_id` |
| `CONTAINS` | 268 | One per offer |
| `SUPERSEDES` | 128 | Offers on the four current lists whose item code is also on the replaced list: 134 current offers, 6 of them new |
| `IS_FOR` | 268 | One per offer. Every item has a mapping row |
| `IN` | 64 | One per product |
| `PART_OF` | 13 | Rows of `categories.csv` with a `parent_id` |
| `ALTERNATIVE_TO` | 24 | Rows of `product_links.csv` with that type |
| `USED_WITH` | 46 | Rows of `product_links.csv` with that type |
| `NEEDS` | 45 | Rows of `job_needs.csv` |
| **Total** | **868** | |

### Offers per price list

| Supplier | Previous list | Current list | New on current | Dropped from previous | `SUPERSEDES` |
|---|---|---|---|---|---|
| S1 | 25 | 25 | 1 | 1 | 24 |
| S2 | 34 | 34 | 2 | 2 | 32 |
| S3 | 30 | 30 | 1 | 1 | 29 |
| S4 | 45 | 45 | 2 | 2 | 43 |
| **Total** | **134** | **134** | **6** | **6** | **128** |

Three more numbers to check a loaded store against:

- 4 price lists have `is_current` `true`.
- 60 products have at least one incoming `IS_FOR`. Four products have no
  offer on any list.
- `mapping/offer_product.csv` has 140 rows, one per supplier and item code.
  128 items are on both lists of their supplier and 12 on one, which gives
  the 268 offers.
