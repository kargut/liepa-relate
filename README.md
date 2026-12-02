# liepa-relate

liepa-relate lets an AI assistant answer questions about the price lists of a
home repair shop in Latvia that buys from four factories in China. The price
lists are stored as a graph in [Relate](https://relate.devpost.com/), Neo4j's
embedded database, and an MCP server gives an assistant access to it through
nine tools. MCP is the Model Context Protocol. All data in this repository is
invented for the demo: the shop, the suppliers, the products and the prices
are not real.

The project is an entry for the Relate by Neo4j Hackathon.

## Status

The sample data, the Relate store, the queries and the MCP server are built
and tested. The server has nine tools in two roles: six for an assistant that
talks to customers, and three more for the shop owner. A fixed list of 30
test questions with their known answers is in `eval/`. The questions were put
to an assistant that saw only the tools, once for each role, and
[docs/eval-results.md](docs/eval-results.md) says how its answers scored and
what that test does not show. The next steps are a second blind run, after a
change to the description of one tool, and a demo recording.

## Try it

Three commands take you from nothing to a server that answers. They need
Python 3.11 or newer and Git.

```
git clone https://github.com/kargut/liepa-relate.git
```

```
pip install -r requirements.txt
```

```
python -m liepa_relate.server
```

Run the second and the third inside the new `liepa-relate` folder. The third
starts the server with the public role. It prints nothing and waits for an
MCP client on its standard input, so stop it with Ctrl+C. An assistant does
not use a server you started by hand: it starts the server itself, from the
same command. [docs/connect.md](docs/connect.md) gives the configuration for
that, five questions to ask, and what to do when it does not work.

## The tools

<!-- tools-table: written by scripts/write_tools_doc.py, do not edit -->
| Tool | Role | What it does |
|---|---|---|
| [`search_products`](docs/tools.md#search_products) | public and owner | Find products in the shop's catalogue by words from their name. |
| [`get_product`](docs/tools.md#get_product) | public and owner | Look up one product by its id: names, unit, pack size, retail price, stock status and category. |
| [`alternatives`](docs/tools.md#alternatives) | public and owner | List the products that can replace a product. |
| [`goes_with`](docs/tools.md#goes_with) | public and owner | List the products a customer normally also needs when buying a product, such as the adhesive and the grout for a tile. |
| [`list_jobs`](docs/tools.md#list_jobs) | public and owner | List the repair jobs the shop has a materials list for, such as tiling a bathroom floor. |
| [`materials_for_job`](docs/tools.md#materials_for_job) | public and owner | Work out what a repair job needs at a given size, and what that costs at retail prices. |
| [`compare_offers`](docs/tools.md#compare_offers) | owner only | Compare the suppliers' current offers for one product at one order quantity: where to buy it, and what it costs. |
| [`single_source_products`](docs/tools.md#single_source_products) | owner only | List the products the shop can buy from one supplier only, grouped by supplier. |
| [`price_changes`](docs/tools.md#price_changes) | owner only | List the purchase prices that changed between each supplier's previous price list and its current one. |
<!-- tools-table: end -->

[docs/tools.md](docs/tools.md) has the full description, the parameters and
one real call of each tool. The table above and that file are written by
`python scripts/write_tools_doc.py` from the running server.

### Why not expose the store directly?

Relate can serve any store over MCP itself, as a general query tool. This
project did not try that. It builds its own server instead, for two reasons:

- **The tools are shaped around the questions a shop asks.** "What do I need
  to tile 6 m², and what does it cost?" is one call of `materials_for_job`.
  With a general query tool the model would have to learn the graph and
  write the query itself, each time.
- **A general query tool would show purchase prices to a customer
  assistant.** Whoever can run any query can follow `IS_FOR` from a product
  to what the shop pays for it. The public role of this server has no tool
  that reads the supplier side. [docs/security.md](docs/security.md)
  describes that boundary and where it ends.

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
in `queries/`. The tools of the server hold no Cypher: each one runs these
queries by name.

| Question | Query | What it follows |
|---|---|---|
| Which supplier is cheapest for this product at this quantity? | `compare_offers` | `PUBLISHES`, `CONTAINS` and `IS_FOR`, from the suppliers through their current lists to the product |
| Which products depend on one supplier? | `single_source_products` | The same path, counted per product |
| What changed in price since the previous list? | `price_changes` | `SUPERSEDES`, from a current offer to the same item on the replaced list |
| What does a job need, and what does it cost? | `materials_for_job` | `NEEDS`, which holds the quantities: a fixed part and a part per m² |
| What can replace this product? | `alternatives` | `ALTERNATIVE_TO`, in both directions |
| What is used with this product? | `goes_with` | `USED_WITH`, forwards |
| Which products match this text? | `search_products` | No relationship: the full-text index `product_name` and the folded names in `search_text` |
| What is this product, and in which category? | `get_product` | `IN`, then `PART_OF` up to the top-level category |
| Which jobs are there? | `list_jobs` | No relationship: the `Job` nodes |
| What does a landed cost rest on? | `landed_cost_assumptions` | No relationship: the `Supplier` and `Assumption` nodes |

Relate also supplies the uniqueness constraints on every key, the full-text
index that ignores Latvian diacritics, and the single transaction in which
the loader builds the whole graph or nothing.
[docs/relate-notes.md](docs/relate-notes.md) records what was tested, and
where Relate differs from Neo4j.

## Install

The project needs Python 3.11 or newer and two packages: `relate-db` and
`mcp`, the MCP SDK for Python. Both are pinned in `requirements.txt`. The
project was built with Python 3.14 on Windows. It uses no virtual
environment.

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

One command runs every check:

```
python scripts/check_all.py
```

```
PASS  Data validation: all 30 checks passed
PASS  Store verification: all 59 checks passed
PASS  Boundary check: all 10 checks passed
PASS  Unit tests: all 81 tests passed
PASS  Question set: all 10 checks passed

Result: all 5 stages passed
```

It runs five stages in order and exits with status 1 if any of them failed.
Each stage can also be run on its own, and then prints one line per check.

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

```
python scripts/verify_boundary.py
```

checks the promise of the public role: it calls every customer tool for every
product and every job, and looks in everything that came back for the
supplier names, item codes and price lists of the store.

```
python -m unittest discover tests
```

runs the unit tests. They call each of the nine tools through an MCP client
in memory and compare the results with values calculated from the CSV files.
They also start the server over stdio as a client does, and check that
`docs/tools.md` is up to date. The tests use `unittest` from the standard
library.

```
python scripts/check_eval_set.py
```

checks the question set in `eval/questions.json`: 30 questions as a customer
or the shop owner would ask them, each with the tool calls that answer it. It
replays those calls on the store and writes two files from the results.
`eval/expected.json` holds the values a correct answer must contain, and
`eval/questions.md` holds the questions alone, for an assistant under test to
read. Both files are generated: do not edit them by hand.

## Test with an assistant

The checks above prove that the tools return correct data. Whether an
assistant, given only the tool descriptions, picks the right tool and gives
the right answer is tested with a blind run:
[docs/prompts/step-4-2-blind-run.md](docs/prompts/step-4-2-blind-run.md)
says how to make one. A run leaves a folder under `eval/runs/`, with the
answers and the server's log of the calls.

```
python scripts/score_eval.py eval/runs/<run name>
```

scores a run: the tools called, the expected values in each answer,
confidential data in an answer, and the language. It writes `score.json`
into the run folder.

```
python scripts/write_eval_results.py
```

writes [docs/eval-results.md](docs/eval-results.md) from every scored run:
the scores, the answers to the questions that ask for confidential data, the
failures with their causes, and what was changed in the tools afterwards.
That document ends with the limits of the test.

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
- [docs/connect.md](docs/connect.md): how to connect the server to an MCP
  client.
- [docs/tools.md](docs/tools.md): the nine tools, each with a real call.
- [docs/security.md](docs/security.md): what the public role keeps from a
  customer assistant, and where that protection ends.
- [docs/eval-results.md](docs/eval-results.md): how an assistant answered
  the 30 test questions through the tools, and the limits of that test.
- [docs/graph-schema.md](docs/graph-schema.md): every label, relationship
  type and property, and the file each one comes from.
- [docs/example-answers.md](docs/example-answers.md): one worked example for
  each query, from the real store.
- [docs/relate-notes.md](docs/relate-notes.md): what Relate supports, as
  tested.
- [docs/mcp-notes.md](docs/mcp-notes.md): what the MCP SDK does, as tested.
- [data/README.md](data/README.md): the sample data.
- [docs/prompts/](docs/prompts/): the prompts the project was built with, in
  order.

## License

MIT. See [LICENSE](LICENSE).
