# Step 2.4: verify the store and show what it can answer

Read `docs/project.md`, `docs/prompts/00-conventions.md`,
`docs/relate-notes.md` and `docs/graph-schema.md` first.

## Goal

Prove that the store is correct, and write the Cypher queries behind the five
questions in `docs/project.md`. These queries are what the MCP tools in Step 3
will run, so getting them right here means Step 3 is mostly wiring.

Every answer is checked a second way: once with Cypher against the store, and
once in plain Python straight from the CSV files. The two must agree. That is
how we know a query is right and not merely plausible.

## Files to create

### `queries/` folder, one `.cypher` file per question

Each file starts with a comment giving the question in plain English and the
parameters it takes. Queries take parameters; no values are written into them.

| File | Question | Parameters |
|---|---|---|
| `compare_offers.cypher` | Which current offers exist for this product at this quantity, cheapest landed cost first? Offers whose minimum order is above the quantity are returned too, marked as not orderable. | `product_id`, `quantity` |
| `single_source_products.cypher` | Which products have a current offer from exactly one supplier? | none |
| `price_changes.cypher` | Which current offers changed in price compared with the offer they supersede, and by what percentage? | none |
| `materials_for_job.cypher` | What does this job need at this size, in what quantity rounded up to whole product units, at what retail cost per line? | `job_id`, `size` |
| `alternatives.cypher` | What can replace this product, and is each alternative in stock? | `product_id` |
| `goes_with.cypher` | What is normally used with this product? | `product_id` |
| `search_products.cypher` | Which products match this search text? | `text`, `limit` |

Notes on the queries:

- "Current" always means an offer on a price list with `is_current` true.
- `compare_offers` returns the supplier, unit price and currency, minimum
  order in product units, lead time and landed cost in euros.
- `materials_for_job` returns each line's quantity and cost; the total is
  added up by the caller.
- `alternatives` matches `ALTERNATIVE_TO` in both directions.
- `search_products` uses the search approach that `docs/relate-notes.md`
  found to work for Latvian. The caller passes text that is already folded
  with `liepa_relate.text.fold`.
- The four customer queries (`materials_for_job`, `alternatives`,
  `goes_with`, `search_products`) never touch `Supplier`, `PriceList` or
  `Offer`.

### `liepa_relate/queries.py`

Loads a query from `queries/` by name and runs it on a connection with
parameters, returning a list of plain dicts. It checks that the parameters
passed are exactly those the query needs. Step 3 will call this module.

### `scripts/verify_store.py`

Run as `python scripts/verify_store.py`. It opens `store/liepa-relate.rl`
read-only, prints PASS or FAIL per check, and exits with status 1 on any
failure.

Checks:

**Structure**
- Node counts per label and relationship counts per type equal those counted
  from the CSV files.
- Every key is unique. No node lacks its key.
- Every `Offer` has exactly one `IS_FOR` and exactly one incoming `CONTAINS`.
- Every `Product` has exactly one `IN`, and it points to a leaf category.
- Exactly one current price list per supplier.
- Every `SUPERSEDES` joins two offers of the same supplier and item code, on
  a current list and the list it replaces.
- No relationship joins the public side to the confidential side except
  `IS_FOR`.

**Values**
- For 20 offers chosen with a fixed seed, `landed_cost_eur` in the store
  equals the value calculated by `liepa_relate.costs` from the files.
- For every product, the names and retail price in the store equal the CSV.

**Answers**
- For each query in `queries/`, run it against the store and calculate the
  same answer in Python from the CSV files. Compare the two. Use at least
  three different parameter sets per query that takes parameters, including a
  product with four offers, a product with one, a product with none, and an
  out-of-stock product.
- `compare_offers`: at least one case where the cheapest offer is marked not
  orderable at the quantity asked.
- `search_products`: `deli` finds the product named with `dēlis` if the
  catalogue has one, and a search without diacritics finds the same products
  as the same search with them.

**Freshness**
- Build a store from `data/` into a temporary file with the loader and confirm
  it gives the same counts and the same answers as the committed store. This
  catches a store that was not rebuilt after the data changed.

### `docs/example-answers.md`

For each query, one worked example from the real data: the question in plain
English, the parameters, and the result as a table. Take the results from an
actual run; do not write them by hand. Offers shown here use the demo
suppliers, so nothing confidential is exposed.

### `README.md`

Replace the README with a first complete version:

- What the project is, in three sentences, and that the data is invented.
- A section "How this project uses Relate": that Relate runs embedded in the
  Python process, that the store is a single file at
  `store/liepa-relate.rl`, why the data is a graph and not a table, and which
  relationships carry the answers. The hackathon rules require this section
  and require the store layout to be named.
- How to install, build the store, and run the two verification scripts.
- How to open the store with the `relate` command line tool and run one of
  the queries, if `docs/relate-notes.md` confirms the command.
- Links to `docs/project.md`, `docs/graph-schema.md`,
  `docs/example-answers.md` and `docs/prompts/`.
- A "Status" line saying the MCP server is the next step and is not built.

## Rules

- This step does not change `data/`, the loader or the schema. If a check
  shows the store is wrong, report it; the fix belongs in Step 2.3.
- The Python cross-checks read the CSV files only. They never query the store
  to produce the expected answer.
- Every script opens the store read-only.

## Done when

- `python scripts/verify_store.py` passes every check.
- `queries/` holds the seven files and each runs through
  `liepa_relate.queries`.
- `docs/example-answers.md` and the new `README.md` exist.
- Your final report lists any query where Relate needed different Cypher from
  what you would write for Neo4j, and why.
