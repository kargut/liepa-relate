# Step 1.2: product links and repair jobs

Read `docs/project.md` and `docs/prompts/00-conventions.md` first. This step
uses the catalogue from Step 1.1; read `data/catalogue/products.csv` in full
before writing anything.

## Goal

Add the connections that make the catalogue a graph: which products can
replace each other, which are used together, and what a repair job needs.
These connections answer the customer questions in `docs/project.md`
("what is the alternative?", "what else do I need?", "what does this job
cost?").

## Files to create

### `data/catalogue/product_links.csv`

Columns: `from_id`, `to_id`, `type`, `note`

`type` is one of:

- `ALTERNATIVE_TO`: either product can be bought in place of the other. The
  relation is symmetric, so store each pair once, with the lower id in
  `from_id`.
- `USED_WITH`: someone buying `from_id` normally also needs `to_id`. The
  relation has a direction: tiles are used with tile adhesive, but a row from
  adhesive to tiles is only added if it is also true that way round.

`note` is one short English phrase saying why, for example "same adhesive,
flexible grade" or "needed to fix the board to the profile".

Aim for about 25 `ALTERNATIVE_TO` pairs and about 40 `USED_WITH` rows.

### `data/catalogue/jobs.csv`

Columns: `id`, `name_lv`, `name_en`, `size_unit`, `description_en`

Six jobs:

1. Tile a bathroom floor (`m2`)
2. Paint the walls of a room (`m2`)
3. Lay a laminate floor (`m2`)
4. Build a plasterboard partition wall (`m2`)
5. Reseal a bathtub with silicone (no size)
6. Hang a wall shelf (no size)

`size_unit` is empty for a job with no size.

### `data/catalogue/job_needs.csv`

Columns: `job_id`, `product_id`, `quantity_fixed`, `quantity_per_size_unit`,
`note`

The amount of a product needed for a job is
`quantity_fixed + quantity_per_size_unit * size`, in the product's own unit.
Rounding up to whole units happens later in the server, so store exact
decimals here.

- Tools are bought once: `quantity_fixed = 1`, `quantity_per_size_unit = 0`.
- Materials scale with size: for example tile adhesive in a 25 kg bag at about
  4.5 kg per m² is `quantity_per_size_unit = 0.18`.
- For a job with no size, `quantity_per_size_unit` is 0 on every row.
- `note` states the consumption assumption in English, for example
  "4.5 kg per m2, 25 kg bag", so a person can check the number.

Each job needs between 4 and 10 products.

## Rules

- Use only product ids that exist in `products.csv`. If a job needs something
  the catalogue lacks, do not add a product; name the gap in your final
  report.
- Where a variant group exists, a job needs one product from the group, the
  one that is in stock.
- No product is linked to itself, and no row is duplicated.
- An out-of-stock product has at least one `ALTERNATIVE_TO` link to an
  in-stock product.
- Quantities are realistic. If you are unsure of a consumption rate, choose a
  cautious round figure and say so in the note.

## Done when

- All three files exist, parse as CSV and follow the conventions.
- Every id in them exists in the catalogue.
- The counts are within the ranges above.
- Your final report lists any gaps in the catalogue and any consumption rates
  you were unsure of.
