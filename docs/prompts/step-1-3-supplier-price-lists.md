# Step 1.3: suppliers and their price lists

Read `docs/project.md` and `docs/prompts/00-conventions.md` first. This step
uses the catalogue from Steps 1.1 and 1.2; read `data/catalogue/products.csv`
in full before writing anything.

## Goal

Create the confidential side of the graph: the four suppliers, two price lists
from each (a previous one and the current one), and the mapping that says
which supplier item is which shop product.

The point of the project is that every supplier describes and packages the
same product differently. So the price lists must look like four different
companies made them, and the mapping must be what reconciles them.

## How to build it

Work in two parts so the result is consistent and repeatable.

**Part A, written by hand:** one source table of what each supplier sells.

**Part B, a script:** `scripts/generate_price_lists.py` reads the source table
and the catalogue and writes everything else. Running it twice gives
byte-identical files.

## Part A: `data/pricelists/source/supplier_items.csv`

Columns: `supplier_id`, `item_code`, `product_id`, `description`,
`supplier_unit`, `product_units_per_supplier_unit`, `base_price`, `moq`,
`lead_time_days`, `on_previous`, `on_current`

- One row per item a supplier sells. `base_price` is in that supplier's
  currency, per `supplier_unit`. It is the price on the previous list, or on
  the current list for an item that is new there.
- `on_previous` and `on_current` are `true` or `false` and say which lists
  the item appears on. A dropped item is `true`, `false`; an added item is
  `false`, `true`.
- `item_code` follows a different scheme for each supplier, for example
  `FT-6060-GR`, `YW10482`, `NB.SIL.280.W`, `LY-B-1250`.
- `description` is English, in export price list style, and does not copy the
  catalogue's `name_en`. Use the abbreviations a factory would: "Tile Adh.
  C2TE 25KG/BAG", "Drywall screw 3.5x35 black phos."
- `supplier_unit` is how the supplier sells: bag, carton, pail, pallet, m2.
  `product_units_per_supplier_unit` converts it to the shop's unit. A carton
  of 20 packs of screws is 20 when the shop sells by the pack.
- `moq` is the minimum order quantity in supplier units.

### Coverage

Each supplier sells its speciality from the conventions table plus some
overlap with the others. Across all four suppliers:

- At least 8 products are offered by all four suppliers.
- At least 10 products are offered by exactly one supplier.
- At least 3 products are offered by none (the shop buys them locally).
- The remaining products are offered by two or three suppliers.

### Prices and order quantities

- Converted with the demo assumptions below, the landed cost per shop unit is
  at most 70% of the product's retail price.
- For at least 5 products with several offers, the supplier with the lowest
  unit price also has the highest `moq`. This is what makes "cheapest for my
  quantity" a real question.
- S2 has low prices and long lead times. S4 has higher prices that already
  include freight.

## Part B: files the script writes

### `data/suppliers/suppliers.csv`

Columns: `id`, `name`, `city`, `country`, `currency`, `incoterm`,
`freight_pct`, `default_lead_time_days`

Names, cities, currencies and delivery terms come from the conventions table.
`freight_pct` is the flat demo freight percentage added to the price; it is 0
for S4, whose prices include freight.

### `data/assumptions.csv`

Columns: `key`, `value`, `note`

Rows: `usd_to_eur`, `cny_to_eur`, `duty_pct`, `vat_pct`. Choose round,
plausible values. Every `note` says that the value is a fixed demo assumption
and not a real or current rate. `vat_pct` is 21.

### `data/pricelists/pricelists.csv`

Columns: `id`, `supplier_id`, `valid_from`, `file`, `replaces_id`

Eight rows: for each supplier, a previous list valid from 2026-03-01 and a
current list valid from 2026-09-01. `replaces_id` is empty on the previous
list and points to it on the current one.

### Eight raw files in `data/pricelists/raw/`

Named `S1_2026-03.csv`, `S1_2026-09.csv`, and so on. Each supplier has its own
format, and the formats differ on purpose:

| Supplier | Format |
|---|---|
| S1 | Comma separated. Header `Item No,Description,Unit,Unit Price (USD),MOQ,Lead Time (days)`. |
| S2 | Semicolon separated. Header `Code;Product;Packing;Price/CTN (RMB);Min. Order (CTN);Delivery`. Price is per carton, `Packing` reads like `20 packs/ctn`, and `Delivery` is text such as `45 days`. |
| S3 | Comma separated, with two title lines above the header (supplier name, then `Price list valid from <date>`). Header `SKU,Item,Size,FOB Price USD,MOQ (pcs),Remarks`. Lead time appears in `Remarks` only when it differs from the supplier's default. |
| S4 | Comma separated. Header `Ref,Goods Description,UOM,CIF Riga USD,Min Qty,ETD days`. Prices are written with a dollar sign, such as `$12.50`. |

### Changes between the previous and the current list

The script applies these with a fixed seed:

- About 25% of items go up by 3% to 15%.
- About 10% of items go down by 2% to 8%.
- Dropped and added items are not random. They follow `on_previous` and
  `on_current` in the source table, where each supplier has 1 or 2 of each.
- All other prices stay the same.

### `data/mapping/offer_product.csv`

Columns: `supplier_id`, `item_code`, `product_id`,
`product_units_per_supplier_unit`

One row per supplier item that appears on either list.

## Rules

- The raw files contain no shop product ids. The only link from a supplier
  item to a product is the mapping file.
- Supplier names are exactly those in the conventions. No other company or
  brand names anywhere.
- The script uses the standard library only and a fixed seed.

## Done when

- All files above exist and the script regenerates them byte-identically.
- The coverage, price and order-quantity rules hold.
- Your final report gives, per supplier, the number of items on each list and
  the number of prices that went up, went down, were dropped and were added.
