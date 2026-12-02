# Step 1.1: the shop's catalogue

Read `docs/project.md` and `docs/prompts/00-conventions.md` first.

## Goal

Create the catalogue of a small home repair shop in Latvia: its categories and
its products. This is the public side of the graph. Everything else in the
project points at these products, so the catalogue has to feel like a real
shop's range: the things people buy to tile, paint, lay a floor or put up a
wall.

## Files to create

### `data/catalogue/categories.csv`

Columns: `id`, `parent_id`, `name_lv`, `name_en`

- Two levels. About 5 top-level categories and about 12 leaf categories.
- `parent_id` is empty for a top-level category.
- Products belong to leaf categories only.
- The range must cover at least: tiles and tiling materials, paints and
  painting tools, sealants and building chemicals, fasteners, hand tools,
  boards and drywall, flooring.

### `data/catalogue/products.csv`

Columns: `id`, `category_id`, `name_lv`, `name_en`, `unit`, `pack_size`,
`retail_price_eur`, `in_stock`

- About 60 products. Each leaf category has between 3 and 8.
- `name_lv` and `name_en` include the specification that distinguishes the
  product: size, weight, colour or type. Example: "Flīžu līme, elastīga,
  25 kg" / "Tile adhesive, flexible, 25 kg".
- `unit` is the unit the shop sells in, from the list in the conventions.
- `pack_size` is filled only when `unit` is `iepak`, and says what one pack
  contains, for example `200 gab`.
- `retail_price_eur` is a plausible shelf price including VAT, with two
  decimals.
- `in_stock` is `true` or `false`. About 1 product in 10 is out of stock.

## What makes the catalogue useful for the demo

Later steps need products that relate to each other, so build that in now:

- **Variants.** Include products that differ in one property and can stand in
  for each other: a standard and a flexible tile adhesive, the same screw in
  two lengths, a 5 l and a 10 l can of the same paint. At least 12 such groups.
- **Companions.** Include complete sets for common jobs: tiles with adhesive,
  grout, spacers and a notched trowel; paint with primer, a roller, a tray and
  painter's tape; laminate with underlay and skirting board; plasterboard with
  profiles, screws, joint tape and filler.
- **Out-of-stock items with a substitute.** Every product with
  `in_stock = false` has at least one in-stock variant.

## Rules

- No brand names, real or invented. Describe products generically.
- Every `name_lv` and every `name_en` is unique.
- Identifiers follow the conventions and are assigned in file order.

## Done when

- Both files exist, parse as CSV and follow the conventions.
- Every `category_id` in `products.csv` is a leaf category in
  `categories.csv`.
- The counts are within the ranges above.
- Your final report lists the variant groups and the job sets you built in,
  by product id.
