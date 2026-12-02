# Step 3.3: the owner tools and the confidentiality boundary

Read `docs/project.md`, `docs/prompts/00-conventions.md`,
`docs/graph-schema.md` and `docs/mcp-notes.md` first. Then read
`liepa_relate/server.py` as Step 3.2 left it.

## Goal

Add the three tools the shop owner uses for purchasing decisions, and prove
that the customer server cannot reveal anything from the supplier side.

Purchase prices are the most sensitive data a shop has. The whole design rests
on one promise: an assistant connected with the public role can never see a
supplier name, an offer or a cost. This step makes that promise testable.

## The owner tools

| Tool | Arguments | Query |
|---|---|---|
| `compare_offers` | `product_id`, `quantity` | `compare_offers` |
| `single_source_products` | none | `single_source_products` |
| `price_changes` | none | `price_changes` |

With `--role owner` the server registers the six customer tools first, in
their existing order, and then these three. With `--role public` it registers
the six customer tools only. An owner tool is not hidden or disabled in the
public role: it does not exist there.

### What each tool does beyond its query

- **`compare_offers`** answers "where should I buy this, at this quantity?".
  It returns every current offer, cheapest landed cost first, each marked
  orderable or not at the quantity asked. It adds a line naming the cheapest
  orderable offer, or saying that none is orderable and giving the smallest
  minimum order. A product with no offers returns an empty list and says the
  shop has no supplier for it; that is an answer, not an error. The quantity
  must be greater than zero.
- **`single_source_products`** returns the products that depend on one
  supplier, grouped by supplier.
- **`price_changes`** returns the offers whose price changed between the
  previous and the current list, largest rise first, and the dates of the two
  lists.

### Every owner result states its assumptions

Landed cost depends on fixed demo values for exchange rates, freight and duty.
A number without them misleads. Every result that contains a landed cost also
contains an `assumptions` block, read from the `Assumption` nodes and the
supplier's freight percentage, and a sentence saying these are fixed demo
values and not real rates. Add a query for this if none exists, following the
conventions of the other query files.

### Descriptions

Write them for a model helping a shop owner. Explain in the description what
"landed cost" and "minimum order quantity" mean here, in one sentence each,
and say that `compare_offers` takes the quantity in the product's own unit,
the one `get_product` returns.

## The boundary

### In the server

- The role is fixed when the process starts and cannot change afterwards. No
  tool takes a role, a password or a flag as an argument.
- The public role runs customer queries only, as built in Step 3.2. The owner
  role may run both kinds.
- Customer tools return the same result in both roles. They never add supplier
  data when the role is owner.

### In `docs/security.md`

Write a short, plain document:

- What is confidential and what is public, by label, taken from
  `liepa_relate/schema.py`.
- How the boundary is enforced: two roles chosen at start, owner tools absent
  from the public role, and the query-side check in `liepa_relate/queries.py`.
- What this is and is not. It is separation by process: whoever can start the
  server with `--role owner`, or can read the store file, sees everything. It
  is not authentication. Say that a networked deployment would need
  Streamable HTTP with OAuth and a store split or access check, and that this
  is outside the demo.
- That every tool is read-only and the server opens the store read-only, so no
  conversation can change the data.
- That product names and notes are data from files and are returned as field
  values, and what would have to be reviewed if the data came from real
  suppliers: text in a description that tries to instruct the model.

## The leak test

Write `scripts/verify_boundary.py`. It starts the server in memory with the
public role and:

1. Confirms the tool list is exactly the six customer tools.
2. Calls each owner tool by name and confirms the client gets an unknown-tool
   error.
3. Calls every customer tool for every product and every job in the store,
   and `search_products` for a list of at least 30 search words that includes
   every supplier city and the word "factory".
4. Searches the complete text of every result for confidential values taken
   from the store itself: every supplier name and city, every item code, every
   offer description, every price list id and file name. None may appear.
5. Confirms no result contains a field named for cost, offer, supplier,
   minimum order or lead time.

It then starts the owner role and confirms that all nine tools are listed and
that `compare_offers` does return supplier names, so the test would notice if
it were looking for the wrong thing.

It prints PASS or FAIL per check and exits with status 1 on any failure.

## Rules

- Tools contain no Cypher and no role checks of their own. Registration and
  the query-side check carry the boundary.
- The owner tools follow every rule from Step 3.2: structured results with an
  output schema, read-only annotation, helpful `ToolError` messages, nothing
  internal in an error.
- Do not add authentication, HTTP transport or user accounts in this step.

## Done when

- `python -m liepa_relate.server --role owner` lists nine tools and
  `--role public` lists six.
- `python scripts/verify_boundary.py` passes every check.
- `python scripts/verify_store.py` still passes.
- `docs/security.md` exists.
- Your final report shows one real `compare_offers` result where the cheapest
  offer is not orderable at the quantity asked.
