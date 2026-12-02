# Sample data

All data in this folder is invented for a demo. It describes a fictional home
repair shop in Latvia and four fictional factories in China. No shop, supplier,
product or price here is real.

The folder has two sides. The catalogue is the public side: what the shop
sells. The suppliers, price lists and mapping are the confidential side: what
the shop pays.

## Files

| File | Written by | What it holds |
|---|---|---|
| `assumptions.csv` | script | The fixed demo exchange rates, duty and VAT |
| `catalogue/categories.csv` | hand | The category tree: top-level categories and their leaf categories |
| `catalogue/products.csv` | hand | The shop's products: names in Latvian and English, unit, retail price, stock |
| `catalogue/product_links.csv` | hand | Which products replace each other (`ALTERNATIVE_TO`) and which go together (`USED_WITH`) |
| `catalogue/jobs.csv` | hand | Six repair jobs, such as tiling a bathroom floor |
| `catalogue/job_needs.csv` | hand | The products each job needs, and how much of each |
| `suppliers/suppliers.csv` | script | The four suppliers: name, city, currency, delivery terms, freight percentage, default lead time |
| `pricelists/pricelists.csv` | script | The eight price lists: supplier, valid-from date, raw file, and the list each one replaces |
| `pricelists/source/supplier_items.csv` | hand | The source table of what each supplier sells. The script builds the raw lists from it |
| `pricelists/raw/S1_2026-03.csv`, `S1_2026-09.csv` | script | Previous and current list of S1. Comma separated, prices in USD |
| `pricelists/raw/S2_2026-03.csv`, `S2_2026-09.csv` | script | Previous and current list of S2. Semicolon separated, prices in CNY per carton |
| `pricelists/raw/S3_2026-03.csv`, `S3_2026-09.csv` | script | Previous and current list of S3. Two title lines above the header, prices in USD |
| `pricelists/raw/S4_2026-03.csv`, `S4_2026-09.csv` | script | Previous and current list of S4. Prices in USD with a dollar sign, freight included |
| `mapping/offer_product.csv` | script | Which supplier item is which shop product, and how many shop units one supplier unit contains |

The files written by hand and by the script follow the conventions in
`docs/prompts/00-conventions.md`. The raw price lists break them on purpose:
each one looks the way its supplier would send it.

## How the files connect

The raw price lists contain no shop product ids. The mapping file is the only
link between a supplier item and a product.

1. A line on a raw price list is a **supplier item**: an item code, a price, a
   minimum order quantity and a lead time. `pricelists/pricelists.csv` says
   which supplier and which date the file belongs to.
2. `mapping/offer_product.csv` takes the supplier id and the item code to a
   **product** id. Its column `product_units_per_supplier_unit` converts the
   supplier's unit to the shop's unit: a carton of 20 packs is 20.
3. `catalogue/products.csv` places the product in a **category** through
   `category_id`. Products belong to leaf categories only.
4. `catalogue/job_needs.csv` connects the product to the **jobs** that need
   it. `catalogue/product_links.csv` connects it to its alternatives and
   companions.

```mermaid
graph LR
  raw[raw price list line] -->|supplier id + item code| mapping[offer_product.csv]
  mapping -->|product_id| products[products.csv]
  products -->|category_id| categories[categories.csv]
  needs[job_needs.csv] -->|product_id| products
  needs -->|job_id| jobs[jobs.csv]
  links[product_links.csv] -->|from_id, to_id| products
```

Two details matter when reading the raw lists:

- S3 writes a lead time only when it differs from its default. The default is
  `default_lead_time_days` in `suppliers/suppliers.csv`.
- A current list does not overwrite the previous one. `replaces_id` in
  `pricelists/pricelists.csv` points from the current list to the previous
  list, so price changes can be read from the pair.

## Regenerating the price lists

Run both commands from the repository root. They need Python 3.11 or newer and
no extra packages.

```
python scripts/generate_price_lists.py
```

The script reads `pricelists/source/supplier_items.csv` and
`catalogue/products.csv`. It rewrites every file marked "script" in the table
above. The price changes between the two lists use a fixed seed, so every run
gives byte-identical files. To change what a supplier sells, edit the source
table and run the script again. Do not edit the generated files by hand.

## Validating the data

```
python scripts/validate_sample_data.py
```

The script prints one line per check with PASS or FAIL, then a summary of
counts. It exits with status 1 if any check failed. It checks the format of
the files, the references between them, the catalogue rules, the supplier
rules, and that the generator reproduces the committed files. It only reads
this folder and never writes into it.

## Building the store

```
python -m liepa_relate.loader
```

The loader needs the `relate-db` package from `requirements.txt`. It reads
this folder and writes the Relate store `store/liepa-relate.rl`, following
`docs/graph-schema.md`. It prints the number of nodes per label and of
relationships per type, and the path and size of the store.

- The loader first runs the checks of the validation script. If one fails, it
  prints the failed checks and builds nothing.
- The store is always rebuilt from scratch, in a new file beside the old one.
  The old store is replaced only when the whole load worked.
- The store is committed, so the graph can be queried without running the
  loader. After changing a file in this folder, run the loader and commit the
  new store with the data. The bytes of the store differ from run to run,
  also when the data is the same, so git shows it as changed after every run.
- Restart anything that had the store open during a load, such as the MCP
  server, so that it reads the new store.

`--data` reads another folder and `--store` writes another file:

```
python -m liepa_relate.loader --data data --store store/liepa-relate.rl
```

## Demo assumptions

These values are fixed for the demo. They are not real or current rates.

| Assumption | Value | Where it is kept |
|---|---|---|
| USD to EUR | 0.90 EUR per 1 USD | `assumptions.csv`, key `usd_to_eur` |
| CNY to EUR | 0.13 EUR per 1 CNY | `assumptions.csv`, key `cny_to_eur` |
| Import duty | 5% on price plus freight | `assumptions.csv`, key `duty_pct` |
| VAT | 21%, included in retail prices | `assumptions.csv`, key `vat_pct` |
| Freight, S1 | 15% of the price | `suppliers/suppliers.csv`, column `freight_pct` |
| Freight, S2 | 20% of the price | `suppliers/suppliers.csv`, column `freight_pct` |
| Freight, S3 | 15% of the price | `suppliers/suppliers.csv`, column `freight_pct` |
| Freight, S4 | 0%, the prices already include freight | `suppliers/suppliers.csv`, column `freight_pct` |

Supplier prices are compared as landed cost in euros per shop unit:

```
landed cost = price / product_units_per_supplier_unit
              * exchange rate
              * (1 + freight_pct / 100)
              * (1 + duty_pct / 100)
```

Landed cost does not include VAT. Retail prices do.
