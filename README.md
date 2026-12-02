# liepa-relate

liepa-relate lets an AI assistant answer questions about the price lists of a
home repair shop in Latvia that buys from four factories in China. The price
lists are stored as a graph in [Relate](https://relate.devpost.com/), Neo4j's
embedded database, and a small set of tools over the Model Context Protocol
(MCP) will give an assistant access to it. All data in this repository is
invented for the demo: the shop, the suppliers, the products and the prices
are not real.

The project is an entry for the Relate by Neo4j Hackathon.

## Status

The sample data, the Relate store and the queries are built and verified. The
MCP server is the next step and is not built yet.

## How this project uses Relate

**Relate runs embedded.** The Python package `relate-db` holds the whole
database engine. It runs inside the Python process that opens the store.
There is no database server to install, start or connect to.

**The store is a single file.** The graph is in `store/liepa-relate.rl`, in
Relate's single-file store layout. The file is committed, so the graph can be
opened and inspected without building anything. It holds 372 nodes and 868
relationships. The loader is the only program that writes it. Everything else
opens it read-only.

**The data is a graph and not a table** for three reasons:

1. Four factories describe the same product in four ways, with their own item
   codes, pack sizes, currencies and delivery terms. Each line of a price
   list is an `Offer` node that points to one `Product` of the shop. Comparing
   suppliers is then a walk from the product to its offers, not a join over
   four differently shaped tables.
2. A new price list replaces the old one and does not overwrite it. The older
   list and its offers stay in the graph, so a price change is one step from
   an offer to the offer it supersedes.
3. Purchase prices are confidential and retail prices are public. The two
   sides are separate parts of the graph, and one relationship type, `IS_FOR`,
   crosses between them. A query for customers that never follows `IS_FOR`
   cannot reach a purchase price.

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
  end
  Offer -->|IS_FOR| Product
```

**These relationships carry the answers.** Each question is one Cypher query
in `queries/`:

| Question | Query | What it follows |
|---|---|---|
| Which supplier is cheapest for this product at this quantity? | `compare_offers` | `PUBLISHES`, `CONTAINS` and `IS_FOR`, from the suppliers through their current lists to the product |
| Which products depend on one supplier? | `single_source_products` | The same path, counted per product |
| What changed in price since the previous list? | `price_changes` | `SUPERSEDES`, from a current offer to the same item on the replaced list |
| What does a job need, and what does it cost? | `materials_for_job` | `NEEDS`, which holds the quantities: a fixed part and a part per m² |
| What can replace this product? | `alternatives` | `ALTERNATIVE_TO`, in both directions |
| What is used with this product? | `goes_with` | `USED_WITH`, forwards |
| Which products match this text? | `search_products` | No relationship: the full-text index `product_name` and the folded names in `search_text` |

Relate also supplies the uniqueness constraints on every key, the full-text
index that ignores Latvian diacritics, and the single transaction in which
the loader builds the whole graph or nothing.
[docs/relate-notes.md](docs/relate-notes.md) records what was tested, and
where Relate differs from Neo4j.

## Install

The project needs Python 3.11 or newer and one package, `relate-db`. It was
built with Python 3.14 on Windows. It uses no virtual environment.

```
pip install -r requirements.txt
```

Run every command below from the repository root.

## Build the store

The store is committed, so this step is needed only after a file under
`data/` has changed.

```
python -m liepa_relate.loader
```

The loader checks the data, builds the graph in a new file, and replaces
`store/liepa-relate.rl` only when the whole load worked. The bytes of the
store differ from build to build, also when the data is the same.
[data/README.md](data/README.md) describes the files and the loader.

## Verify

Two scripts print one line per check with PASS or FAIL. Each exits with
status 1 if a check failed.

```
python scripts/validate_sample_data.py
```

checks the CSV files under `data/`: their format, the references between
them, and the rules of the catalogue and the suppliers.

```
python scripts/verify_store.py
```

checks the store against those files:

- the counts, keys and shape of the graph;
- property values, such as landed cost;
- the answer of every query, which is calculated a second time in plain
  Python from the CSV files and must be equal;
- that a store built now from `data/` holds the same graph as the committed
  one.

## Run a query

`liepa_relate.queries` loads a query from `queries/` by name and runs it with
parameters. This asks which suppliers offer the white sanitary silicone
`P021` for an order of 500 cartridges:

```python
import relate
from liepa_relate import queries

conn = relate.connect("store/liepa-relate.rl", read_only=True)
rows = queries.run(conn, "compare_offers", {"product_id": "P021", "quantity": 500})
for row in rows:
    print(row["supplier_id"], row["total_landed_cost_eur"], row["orderable"])
conn.close()
```

```
S3 619.45 False
S2 778.05 False
S1 1059.58 True
S4 1181.25 True
```

The two cheapest suppliers cannot be used: their minimum orders are above 500
cartridges. [docs/example-answers.md](docs/example-answers.md) shows the full
answer to this and to every other query. That file is written by
`python scripts/write_example_answers.py` from a run on the store.

Relate also has a command line tool, `relate`. It is not installed with the
Python package and was not tested for this project, so no command for it is
given here.

## Documentation

- [docs/project.md](docs/project.md): what the project is for, and the plan.
- [docs/graph-schema.md](docs/graph-schema.md): every label, relationship
  type and property, and the file each one comes from.
- [docs/example-answers.md](docs/example-answers.md): one worked example for
  each query, from the real store.
- [docs/relate-notes.md](docs/relate-notes.md): what Relate supports, as
  tested.
- [data/README.md](data/README.md): the sample data.
- [docs/prompts/](docs/prompts/): the prompts the project was built with, in
  order.

## License

MIT. See [LICENSE](LICENSE).
