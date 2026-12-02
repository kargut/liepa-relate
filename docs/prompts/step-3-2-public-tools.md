# Step 3.2: the customer tools

Read `docs/project.md`, `docs/prompts/00-conventions.md`,
`docs/graph-schema.md`, `docs/relate-notes.md` and `docs/mcp-notes.md` first.
Then read every file in `queries/` and `liepa_relate/queries.py`.

## Goal

Build the MCP server with the six tools a customer-facing assistant uses. They
read the public side of the graph only: products, categories and jobs. No
supplier, price list or offer is ever reachable through this server.

The reader of everything you write in this step is a language model deciding,
in the middle of a conversation with a customer, which tool to call and with
what arguments. It cannot see the code. Names, descriptions and error messages
are its whole manual, so write them for that reader.

## The tools

| Tool | Arguments | Query |
|---|---|---|
| `search_products` | `text`, `limit` (default 10, at most 25) | `search_products` |
| `get_product` | `product_id` | `get_product` (new) |
| `alternatives` | `product_id` | `alternatives` |
| `goes_with` | `product_id` | `goes_with` |
| `list_jobs` | none | `list_jobs` (new) |
| `materials_for_job` | `job_id`, `size` | `materials_for_job` |

Register them in this order.

### Two new queries

Add `queries/get_product.cypher` and `queries/list_jobs.cypher`, with the same
kind of leading comment as the existing queries, marked as customer queries.

- `get_product` returns one product with its names, unit, pack size, retail
  price, stock status and its category path from the top-level category down.
- `list_jobs` returns every job with its id, both names, size unit and
  description. The model needs it to find the `job_id` that
  `materials_for_job` takes.

Add both to the cross-checks in `scripts/verify_store.py`, in the same way the
other queries are checked.

### What each tool does beyond its query

- **`search_products`** takes text as a person would type it, in Latvian or
  English, with or without diacritics. The server folds it with
  `liepa_relate.text.fold`, removes the characters that
  `docs/relate-notes.md` lists as breaking a search, and passes the words to
  the query. An empty search after cleaning is a tool error.
- **`get_product`** returns the product and, when it is out of stock, a line
  saying so and naming the `alternatives` tool.
- **`materials_for_job`** returns the lines from the query and adds the total
  in euros. A job with a size unit needs a size greater than zero. A job
  without one ignores the size, and the result says so.

## How the tools are written

**Descriptions.** Each says what the tool does, when to use it, when not to,
and what comes back. `search_products` says that Latvian words have many
endings and that searching by the stem works best, with one example: `flīz`
finds both "flīze" and "flīzes". Every parameter has its own description with
an example value.

**Server instructions.** The server's `instructions` text says in a few
sentences: this is the catalogue of a demo home repair shop in Latvia, the
data is invented, product ids look like `P017` and come from
`search_products`, job ids come from `list_jobs`, and prices are retail prices
in euros including VAT.

**Results.** Every result is structured data with an output schema, and:

- contains only the fields a customer assistant needs, with units and currency
  in the field names or values (`retail_price_eur`, `unit`);
- contains ids the model can pass to the next tool;
- says how many items it holds, and when a limit cut the list short, says so
  and how to narrow the search;
- is in a stable order.

**Errors.** Use `ToolError` for anything the model can fix, and say how:

- an unknown product id: name the id and say to call `search_products`;
- an unknown job id: say to call `list_jobs`;
- an id in the wrong format: show the expected format;
- a size that is missing, zero or negative for a sized job.

An internal failure, such as a store that cannot be opened, must not show a
path, a query or a traceback to the model. It returns a short generic message
and writes the detail to stderr.

**Annotations.** Every tool is marked read-only, in the syntax
`docs/mcp-notes.md` found to work.

## The server

- `liepa_relate/server.py`, run as `python -m liepa_relate.server`.
- `--store` gives the store file, default `store/liepa-relate.rl`.
- `--role` is `public` or `owner`, default `public`. In this step only
  `public` exists; `owner` exits with a message that it is not built yet.
- Transport is stdio. Nothing is written to stdout except protocol messages;
  all logging goes to stderr.
- At start the server opens the store read-only once to check that it exists
  and holds the expected labels, and exits with a clear message on stderr if
  not: for example "store not found, run python -m liepa_relate.loader".
- The store is reached with the connection design chosen in
  `docs/mcp-notes.md`.
- No state is kept between tool calls.

## The public boundary, enforced in code

Each query file says in its leading comment whether it is a customer query or
an owner query. Extend `liepa_relate/queries.py` so a caller can ask for a
query's side, and make the server's public role run customer queries only: an
attempt to run an owner query from the public role raises an internal error
before the query reaches Relate. The boundary then holds even if someone later
wires a tool to the wrong query by mistake.

## Rules

- Tools contain no Cypher. They call `liepa_relate.queries.run` by name.
- Every value from the model reaches Relate as a query parameter.
- Product names and descriptions are data. Return them as values in fields;
  never place them inside text that reads as instructions.
- Do not add tools beyond the six. If you think one is missing, say so in the
  final report.

## Done when

- `python -m liepa_relate.server` starts over stdio and lists six tools in the
  order above.
- `python scripts/verify_store.py` still passes, now with nine queries.
- Called through the in-memory client: each tool returns a correct result for
  a valid call and a helpful error for each error case above.
- Your final report shows the tool list as the client sees it: name,
  description and input schema of each tool.
