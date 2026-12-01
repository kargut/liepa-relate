# liepa-relate: project description

## What it is

liepa-relate is an MCP server that lets an AI assistant answer questions about
the price lists of a home repair shop in Latvia. The shop buys from four
factories in China, and each factory sends its own price list. The server
stores those lists as a graph in [Relate](https://relate.devpost.com/),
Neo4j's embedded database, and exposes a small set of tools over the
Model Context Protocol (MCP).

The data in this repository is sample data, invented for the demo. It does not
describe a real shop or real suppliers.

## The problem

A shop with several suppliers has the same product on several price lists,
under different names, pack sizes, currencies and delivery terms. The lists
arrive as spreadsheets or PDFs and are replaced every few months. Answering an
ordinary question takes manual work across all of them:

- Which supplier is cheapest for 500 units, once minimum order quantity and
  lead time are counted?
- Which products depend on a single supplier?
- What got more expensive since the previous list?
- What does a customer need to tile a 6 m² bathroom, and what does it cost?
- This item is out of stock. What is the alternative, and what goes with it?

These questions are about connections between records, which is why the data
is modelled as a graph and not as one flat table.

## The graph model

```mermaid
graph TD
  Supplier -->|PUBLISHES| PriceList
  PriceList -->|REPLACES| PriceList
  PriceList -->|CONTAINS| Offer
  Offer -->|IS_FOR| Product
  Product -->|IN| Category
  Category -->|PART_OF| Category
  Product -->|ALTERNATIVE_TO| Product
  Product -->|USED_WITH| Product
  Job -->|NEEDS| Product
```

| Node | What it holds |
|---|---|
| `Supplier` | A factory: name, country, default delivery terms |
| `PriceList` | One dated list from one supplier: valid-from date, currency |
| `Offer` | One line of a price list: supplier's item code, unit price, minimum order quantity (MOQ), lead time, pack size |
| `Product` | An item in the shop's own catalogue: Latvian name, unit, retail price |
| `Category` | A group of products, arranged as a tree |
| `Job` | A repair task such as tiling a bathroom, with the products it needs |

Three decisions shape the model:

1. **An offer is its own node.** Four factories describe the same product in
   four ways. Each price list line becomes an `Offer`, matched to one
   `Product` in the shop's catalogue. One product can have up to four
   competing offers.
2. **A new price list replaces the old one and does not overwrite it.** The
   `REPLACES` chain keeps price history, so price changes are a short query.
3. **Supplier data and shop data are separated.** Purchase prices are
   confidential and retail prices are public. `Supplier`, `PriceList` and
   `Offer` are the confidential side; `Product`, `Category` and `Job` are the
   public side.

## MCP tools (planned)

The tools come in two sets with different access rights, following the
boundary above.

| Tool | Set | Answers |
|---|---|---|
| `search_products(query, category)` | public | Which products match this name? |
| `get_product(id)` | public | Retail price, unit and category of one product |
| `alternatives(product_id)` | public | What can replace this product? |
| `goes_with(product_id)` | public | What is normally bought with it? |
| `materials_for_job(job_id, size)` | public | What a job needs and what it costs |
| `compare_offers(product_id, quantity)` | owner | Offers for a product, cheapest first, filtered by MOQ |
| `single_source_products()` | owner | Products with only one supplier |
| `price_changes(since)` | owner | Offers whose price changed between lists |

Public tools never read `Offer` nodes, so a customer-facing assistant cannot
reveal purchase prices.

## Comparing prices

Factory prices come in US dollars or Chinese yuan and on different delivery
terms, so unit prices cannot be compared directly. The server compares
**landed cost** in euros: unit price, plus freight and duty, converted at an
exchange rate. The demo uses a fixed exchange rate and a flat freight
percentage per supplier, and every result states those assumptions.

## Search in Latvian

Product names are in Latvian. Search has to cope with word endings (a customer
types "dēļi", the catalogue says "dēlis") and with missing diacritics
("deli"). The tool descriptions tell the assistant to search by word stem, and
the server folds diacritics before matching.

## Technology

- **Database:** Relate, embedded in the server process. No separate database
  server to install or run.
- **Protocol:** MCP, revision `2026-07-28` (stateless core).
- **Language:** Python, using Relate's Python library and the official MCP
  Python SDK.
- **Transport:** stdio for local use. Streamable HTTP is a later step.

## Status

Planning. Nothing is implemented yet. The steps, in order:

1. Sample data: four supplier price lists and a shop catalogue.
2. Loader that builds the graph in a Relate store.
3. Public tools, then owner tools.
4. A fixed list of test questions with known answers.
5. A short demo recording.

The project is intended as an entry for the Relate by Neo4j Hackathon
(submission deadline 11 December 2026, 6:00 pm PST).

## Out of scope

- A web frontend or shop website.
- Ordering, payments or stock management.
- Live exchange rates and real freight or customs calculations.
- Real supplier data.

## License

MIT. See [LICENSE](../LICENSE).
