# Relate notes

What Relate supports for this project, as shown by `scripts/relate_smoke.py`
on 2 December 2026. Run the script again after any Relate upgrade and update
this file from its output.

## Versions

| What | Version |
|---|---|
| `relate-db` (Python package, imported as `relate`) | 1.5.0 |
| Relate engine inside the package | 1.5.0 |
| Python | 3.14.4, 64-bit, Windows 11 |

`pip install relate-db` installed a Windows wheel
(`relate_db-1.5.0-cp39-abi3-win_amd64.whl`), with no other packages. pip put
it in the user site-packages folder, because the system one is not writable.

## Features

Every feature the project needs is supported. "Difference" means it works,
but not the way Neo4j habits or the Step 2.1 prompt assumed.

| Feature | Result | Syntax that worked |
|---|---|---|
| `CREATE` and `MERGE` with parameters | Supported | `conn.execute("MERGE (x:Supplier {id: $id}) ON CREATE SET x.name = $name ON MATCH SET x.name = $name", {"id": "S1", "name": "…"})` |
| `UNWIND` with a list of maps | Supported | `UNWIND $rows AS row MERGE (p:Product {id: row.id}) SET p.name_lv = row.name_lv`, with `{"rows": [{"id": "P001", …}, …]}` |
| Uniqueness constraint | Supported | `CREATE CONSTRAINT product_id IF NOT EXISTS FOR (p:Product) REQUIRE p.id IS UNIQUE`. A duplicate raises `relate.IntegrityError`. |
| Index on a property | Supported | `CREATE INDEX offer_item_code IF NOT EXISTS FOR (o:Offer) ON (o.item_code)`. A uniqueness constraint already brings its own index, so ids need no second one. |
| Properties on relationships | Supported | `MATCH (j:Job {id: $job}), (p:Product {id: $product}) MERGE (j)-[n:NEEDS]->(p) SET n.quantity = $quantity, n.note = $note` |
| Relationship from a label to the same label | Supported | `CREATE (c2)-[:PART_OF]->(c1)` between two `Category` nodes; the same for `REPLACES` and `ALTERNATIVE_TO` |
| Matching in either direction | Supported | `MATCH (a:Product {id: $id})-[:ALTERNATIVE_TO]-(b:Product)`. Store the relationship once, with a direction; `CREATE` refuses an undirected one. |
| Variable-length path | Supported | `MATCH path = (c:Category {id: $id})-[:PART_OF*1..5]->(a:Category) RETURN a.id, length(path)`. `*0..5` includes the start node. A bound above 500 hops is refused. |
| Date values | Supported | Pass a `datetime.date` as a parameter, or write `date($text)` with `"2026-06-01"`. `>` and `ORDER BY` work on the stored value. |
| Arithmetic, `round`, `ceil` | Difference | `round(2.4 * 0.92 * 1.12, 2)`, `toInteger(ceil(6.0 / 1.44))`. See [Numbers](#numbers). |
| `ORDER BY`, `LIMIT`, `count`, `min`, `collect` | Supported | `MATCH (p:Product) WITH p ORDER BY p.id RETURN count(p), min(p.retail_price), collect(p.id)` |
| Full-text index and search | Difference | `CREATE FULLTEXT INDEX … FOR (n:Product) ON EACH [n.name_lv]`, then `MATCH (n:Product) SEARCH n IN (FULLTEXT INDEX <name> FOR $q LIMIT 20) SCORE AS score`. See [Full-text search](#full-text-search-with-latvian-words). |
| Read-only open from a second connection | Difference | `relate.connect(path, read_only=True)`. Works only while no writer has the file open. See [Store layout](#store-layout). |
| Explicit transaction with commit | Supported | `conn.autocommit = False`, the statements, then `conn.commit()`. See [Transactions](#transactions). |

## Full-text search with Latvian words

The search clause is `SEARCH`, with a required `LIMIT`. The score exists only
through `SCORE AS`. The Neo4j procedure `db.index.fulltext.queryNodes` also
runs, but the documentation marks it as deprecated.

No analyzer stems Latvian words. A query word matches only the same whole
word, so the two searches the project asked about do not work as plain words:

| Query | Should find | Default analyzer | `standard-folding` | `latvian` |
|---|---|---|---|---|
| `deli` | `dēlis` | no | no | no |
| `deli*` | `dēlis` | no | yes | no |
| `dēl*` | `dēlis` | yes | yes | yes |
| `deli~` | `dēlis` | yes | yes | yes |
| `flīz` | `flīze`, `flīzes` | no | no | no |
| `flīz*` | `flīze`, `flīzes` | yes | yes | yes |
| `fliz*` | `flīze`, `flīzes` | no | yes | no |
| `skrūves` | `skrūve` | no | no | no |

What this shows:

- The default analyzer (`standard-no-stop-words`) lowercases and splits into
  words. It keeps diacritics, so `fliz*` does not find `flīze`.
- `standard-folding` removes diacritics from the stored text and from the
  query, so `fliz*` and `flīz*` find the same nodes.
- `latvian` is accepted as an analyzer name, and
  `db.index.fulltext.listAvailableAnalyzers()` describes it as stemming, but
  it gave the same results as the default in every probe.
- A trailing `*` makes the word a prefix. This is what finds `flīze` and
  `flīzes` from the stem `flīz`.
- A trailing `~` is a fuzzy match within two edits. `deli~` finds `dēlis`, but
  it also finds other short words that are two edits away.

The simplest replacement for stemming: create the index with
`standard-folding` and have the server add `*` to each word of the query. The
caller still has to send a stem (`flīz`, not `flīzes`), which is what
`docs/project.md` already plans.

```cypher
CREATE FULLTEXT INDEX product_name IF NOT EXISTS
FOR (p:Product) ON EACH [p.name_lv, p.name_en]
OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-folding'}}
```

Three more things the search tool has to handle:

- The analyzer is fixed when the index is created. A second full-text index
  on the same label and property is refused (`EquivalentSchemaRuleAlreadyExists`),
  and with `IF NOT EXISTS` the statement does nothing and reports no error.
- Some query text raises `relate.ProgrammingError` (`gql_status` `42N06`):
  `(`, `)`, `[`, `]`, `{`, `}`, an unclosed `"`, a word that ends with `:`,
  a word that starts with `-` or `!`, a `~` or `^` with no word before it,
  and an empty string. Remove these characters from what a user typed.
  Commas, full stops, `/` and a hyphen inside a word are harmless.
- Several words in one query are alternatives: `fliz* del*` finds nodes with
  either word. `fliz* AND del*` finds only nodes with both. `AND`, `OR` and
  `NOT` must be in capitals; lowercase `and` is an ordinary word.
- A word with `*` scores 1.0 for each node it matches, so prefix searches
  come back unranked. Sort on a second key, such as the product id.

## Numbers

Relate has two number types, 64-bit `INTEGER` and 64-bit `FLOAT`. There is no
decimal type.

| Cypher | Python value returned |
|---|---|
| `7 / 2` | `3` (`int`): two integers divide as integers |
| `7 / 2.0` | `3.5` (`float`) |
| `0.1 + 0.2` | `0.30000000000000004` (`float`) |
| `round(2.4 * 0.92 * 1.12, 2)` | `2.47` (`float`) |
| `round(2.5)`, `round(-2.5)` | `3.0`, `-2.0` (`float`) |
| `round(1.005, 2)` | `1.01` (`float`) |
| `ceil(6.0 / 1.44)` | `5.0` (`float`) |
| `toInteger(ceil(6.0 / 1.44))` | `5` (`int`) |

- A decimal number comes back as a Python `float`. A `decimal.Decimal`
  parameter is refused (`relate.ProgrammingError`), so the loader converts
  prices with `float()` before it sends them.
- A property keeps the type it was sent with. A price sent as the `int` `3`
  is stored as `INTEGER` and one sent as `12.5` as `FLOAT`, in the same
  property. Send every price as a `float`.
- Compute money in floats and round once, at the end, with `round(x, 2)`.
- `round` rounds a half up, towards positive infinity. Python's `round` gives
  `2`, `-2` and `1.0` for the three examples above, so compute expected test
  answers the same way Relate does, not with Python's `round`.
- `ceil` returns a float. Wrap it in `toInteger()` for a number of packs.

## Dates

- A `datetime.date` parameter is stored as `DATE`. `date($text)` converts a
  `YYYY-MM-DD` string.
- A `DATE` comes back as a `datetime.date`.
- `valid_from > $since` and `ORDER BY l.valid_from DESC` work on dates.
  `l.valid_from.year` reads a part, and `toString(l.valid_from)` gives
  `2026-09-01`.
- Subtracting two dates is an error (`type error: - type mismatch`). Use
  `duration.inDays(a, b).days` for a number of days.

## Transactions

- Auto-commit is the default. Each statement is its own transaction and
  commits whole or not at all.
- With `conn.autocommit = False`, the first statement opens a transaction.
  `conn.commit()` keeps it and returns a bookmark such as `relate:17`;
  `conn.rollback()` discards it.
- After a statement fails inside a transaction, every further statement and
  `commit()` fail with `transaction failed; rollback required`. Only
  `rollback()` works, and nothing of the transaction is kept. This is the
  "whole graph or nothing" behaviour the loader needs.
- `CREATE CONSTRAINT` and `CREATE INDEX` work inside a transaction and are
  undone by a rollback.
- Closing a connection with a transaction open rolls it back.
- The documentation limits one commit to 64 MiB in the write-ahead log (not
  tested). The sample data is far below that.

## Store layout

The project uses a single `.rl` file. The documentation recommends it when a
store is copied or handed to someone, which is the hackathon case: the judges
get one file they can open and inspect.

The documentation gives one reason against it, and the smoke test confirms
it: a `.rl` file cannot be read while a writer has it open.

| Already open | Second open | Result |
|---|---|---|
| Writer | Writer | Refused: `OperationalError: storage locked: <path>` |
| Writer | Read-only | Refused, in the same process and in another one |
| Read-only | Read-only | Works, in the same process and in another one |
| Read-only | Writer | Refused |

This fits the project, because the loader and the server never run at the
same time:

1. The loader opens the file for writing, builds the graph in one
   transaction, and closes the connection.
2. The server opens the file with `read_only=True`. Other read-only
   connections can open it beside the server, also from another process.
3. To load again, stop the server first. A running server blocks the loader.

Other points about the layout:

- `relate.connect(path)` creates a missing store. With `read_only=True`, a
  missing store is an error (`database not found`), so the server cannot
  create an empty one by mistake.
- A `.rl` file does not shrink: deleting every node left it slightly larger.
  Delete the file before a full reload, so the loader always starts from an
  empty store.
- A directory store is the layout that allows a reader beside a writer. The
  project does not need it. `relate clone` converts between the two layouts
  (not tested here; the `relate` command-line tool is not installed).

## Client behaviour

The points listed in the Step 2.1 prompt under "What is already known":

| Point | Result |
|---|---|
| Package `relate-db`, import `relate`, Python 3.9 or later, engine runs inside the Python process | Confirmed |
| `relate.connect(path)` takes `":memory:"`, a directory, or a file ending in `.rl` | Confirmed |
| `conn.execute(cypher, params)` returns a cursor; a missing parameter fails | Confirmed: `ProgrammingError`, `kind` `ParameterMissing`. An extra parameter is ignored. |
| Auto-commit is the default; `conn.autocommit = False` starts an explicit transaction | Confirmed |
| Only one writer may open a store at a time | Confirmed |
| Read-only opens are not limited | **Wrong for a `.rl` file.** A read-only open is refused while a writer has the file open, and a writer is refused while a read-only connection has it open. Read-only connections do not limit each other. |
| A connection may only be used on the thread that opened it | Confirmed: `ProgrammingError`, `kind` `WrongThread` |

For the MCP server this means one connection, opened and used on one thread.
If the MCP SDK calls tools from several threads, give the connection one
worker thread and send every query to it, as the Relate Python guide shows.

## Reading results

- A cursor holds every row at once. `fetchall()` returns a list of
  `relate.Record`, a `dict` subclass: `row["id"]` and `row.id` both work.
- `single()` returns the one row and raises `ResultNotSingleError` for zero
  rows or several.
- `cursor.consume().counters` gives `nodes_created`,
  `relationships_created` and the other write counts, for the loader's
  report.
- Errors are subclasses of `relate.Error`. The ones seen here:
  `IntegrityError` (constraint), `ProgrammingError` (syntax, missing
  parameter, wrong thread, bad full-text query), `OperationalError` (locked
  store, missing store, write on a read-only connection).

## Where the documentation was wrong

- The Python API page says `relate.__version__` is the literal `"1.2.0"`. It
  is `"1.5.0"` in this package.
- The full-text guide says parentheses group terms in a query. Version 1.5.0
  refuses them: `grouping parentheses are not supported`.
- The same guide says `-` and `!` before a word change nothing. Version 1.5.0
  refuses them: ``a `-` clause modifier is not supported``.
