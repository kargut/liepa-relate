# Step 1.4: validate the sample data

Read `docs/project.md` and `docs/prompts/00-conventions.md` first. This step
checks the files from Steps 1.1 to 1.3. Do not change any data file in this
step; if a check fails, report it.

## Goal

Write a script that proves the sample data is consistent, and a short README
that explains the data to someone opening the folder for the first time. The
loader in Step 2 will trust these files, so every assumption it relies on gets
checked here.

## Files to create

### `scripts/validate_sample_data.py`

Run as `python scripts/validate_sample_data.py` from the repository root. It
prints one line per check with PASS or FAIL, then a summary of counts, and
exits with status 1 if any check failed. A failed check prints the offending
rows or ids, at most ten of them.

Checks:

**Format**
- Every CSV under `data/catalogue`, `data/suppliers`, `data/mapping`, and
  `data/pricelists/pricelists.csv` follows the conventions: encoding,
  separator, header names, date and number formats.
- Required columns are never empty.
- Identifiers match their patterns and are unique within their file.

**References**
- Every `category_id`, `product_id`, `job_id`, `supplier_id` and
  `replaces_id` points at an existing row.
- Products belong to leaf categories only.
- Every item in every raw price list has a row in the mapping file, and every
  mapping row matches an item on at least one list.

**Catalogue rules**
- `name_lv` and `name_en` are unique.
- `unit` values are from the allowed list; `pack_size` is filled exactly when
  `unit` is `iepak`.
- No product links to itself; no duplicate links; `ALTERNATIVE_TO` pairs are
  stored once with the lower id first.
- Every out-of-stock product has an `ALTERNATIVE_TO` link to an in-stock one.
- Every job needs between 4 and 10 products; jobs without a size have
  `quantity_per_size_unit` equal to 0 on every row.

**Supplier rules**
- The raw files parse in their own formats as described in Step 1.3.
- Coverage: at least 8 products with four suppliers, at least 10 with exactly
  one, at least 3 with none.
- Landed cost per shop unit, calculated from `data/assumptions.csv`, is at
  most 70% of the retail price for every current offer.
- At least 5 products have an offer that is both the cheapest and the one
  with the highest minimum order quantity.
- Each current list differs from its previous list: some prices up, some
  down, at least one item dropped and one added.

**Repeatability**
- Run `scripts/generate_price_lists.py` into a temporary folder and confirm
  the output is byte-identical to the committed files.

**Summary printed at the end**
- Number of categories, products, links by type, jobs and job needs.
- Per supplier: items on the previous and the current list.
- Number of products by how many suppliers offer them (0, 1, 2, 3, 4).

### `data/README.md`

A short description of the data folder:

- A first paragraph saying that all data is invented for a demo and describes
  no real shop, supplier or product.
- A table of every file with one line on what it holds.
- How the files connect: supplier item, to mapping, to product, to category
  and job.
- How to regenerate the price lists and how to run the validation.
- The demo assumptions (exchange rates, freight, duty, VAT) and a sentence
  saying they are fixed and not real rates.

## Rules

- Standard library only.
- The script reads files; it never writes into `data/`.
- Parse the raw supplier files with small, separate functions, one per
  supplier format. The loader in Step 2 will reuse them.

## Done when

- The script runs and every check passes, or your final report lists the
  failing checks with the rows that caused them and a suggested fix.
- `data/README.md` exists and matches the files that are really in the
  folder.
