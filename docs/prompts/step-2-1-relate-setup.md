# Step 2.1: set up Relate and confirm what it supports

Read `docs/project.md` and `docs/prompts/00-conventions.md` first.

## Goal

Install Relate's Python client, prove it works on this machine, and write down
what it supports before any loader code depends on it. Relate was released in
November 2026, so do not rely on what you remember about Neo4j or about
Relate. Read the documentation listed below and test what you read.

No project data is loaded in this step.

## What is already known

Checked against the Relate documentation on 2 December 2026. Confirm each
point; if one is wrong, say so in your report.

- The Python package is `relate-db`, imported as `relate`. It needs Python 3.9
  or later and runs the engine inside the Python process.
- `relate.connect(path)` opens a store. The path is `":memory:"`, a directory,
  or a single file ending in `.rl`.
- `conn.execute(cypher, params)` runs a statement with a dict of parameters
  and returns a cursor. A missing parameter fails the statement.
- Auto-commit is the default. `conn.autocommit = False` starts an explicit
  transaction, ended with `conn.commit()`.
- Only one writer process may open a store at a time. Read-only opens
  (`read_only=True`) are not limited.
- A connection may only be used on the thread that opened it.

## Documentation to read

- Index of all pages: https://relatedb.ai/docs/llms.txt
- Install: https://relatedb.ai/docs/get-started/install.md
- Python client guide: https://relatedb.ai/docs/guides/embed/python.md
- Python API: https://relatedb.ai/docs/reference/api/python.md
- Differences from Neo4j: https://relatedb.ai/docs/reference/cypher/differences-from-neo4j.md
- Limitations: https://relatedb.ai/docs/reference/limitations.md
- Writing clauses (MERGE, CREATE, SET): https://relatedb.ai/docs/reference/cypher/writing-clauses.md
- Constraints and indexes: https://relatedb.ai/docs/guides/cypher/indexes-and-constraints.md
- Full-text search: https://relatedb.ai/docs/guides/cypher/full-text-and-hybrid-search.md
- Types and values: https://relatedb.ai/docs/reference/cypher/types-and-values.md
- Store layouts: https://relatedb.ai/docs/guides/storage/choose-a-store-layout.md

## What to do

1. Install `relate-db` with `pip` into the Python that is already on the
   machine. Do not create a virtual environment; this project does not use
   one. The machine runs Windows. If no Windows build of the package
   installs, stop here and report exactly what failed; do not work around it.
2. Create `requirements.txt` with `relate-db` pinned to the exact version you
   installed. This is the project's only third-party dependency so far, and an
   exception to the "standard library only" rule in the conventions.
3. Write `scripts/relate_smoke.py`. It opens a store in a temporary single
   `.rl` file and tests each feature in the table below with a tiny example,
   printing PASS or FAIL per feature and the Relate version. It leaves nothing
   behind.
4. Write `docs/relate-notes.md` from what the smoke test showed.

## Features to test

| Feature | Why the project needs it |
|---|---|
| `CREATE` and `MERGE` with parameters | Loading nodes and relationships |
| `UNWIND $rows AS row` with a list of maps | Loading many rows in one statement |
| Uniqueness constraint on a property | One node per id |
| Index on a property | Looking up products and offers by id |
| Properties on relationships | Quantities on `NEEDS`, notes on links |
| A relationship from a label to the same label | `REPLACES`, `ALTERNATIVE_TO`, `PART_OF` |
| Matching a relationship in either direction | `ALTERNATIVE_TO` is symmetric |
| Variable-length path | Walking the category tree |
| Date values | `valid_from` on price lists |
| Float and integer arithmetic, `round`, `ceil` | Landed cost and job quantities |
| `ORDER BY`, `LIMIT`, `count`, `min`, `collect` | Every tool query |
| Full-text index and search, with Latvian text | Product search |
| Opening the same file read-only from a second connection | The server reads while nothing writes |
| Explicit transaction with commit | Loading the whole graph or nothing |

For full-text search, test whether a search for `deli` finds a node whose name
is `dēlis`, and whether `flīz` finds `flīze` and `flīzes`. Report what works;
do not try to fix it in this step.

## `docs/relate-notes.md`

- The Relate version and the Python version used.
- A table of the features above: supported, supported with a difference, or
  not supported, with the exact syntax that worked.
- For anything not supported, the simplest replacement.
- How decimal numbers and dates come back in Python.
- Which store layout the project uses. Use a single `.rl` file unless the
  documentation gives a reason against it, because the hackathon judges need
  one store they can open and inspect.

## Rules

- Do not add any package other than `relate-db`.
- Do not write loader code or touch `data/`.
- Do not create a virtual environment or change how Python is set up.

## Done when

- `python scripts/relate_smoke.py` runs and prints a result for every feature.
- `requirements.txt` and `docs/relate-notes.md` exist.
- Your final report lists every FAIL and every point under "What is already
  known" that turned out to be wrong.
