# Step 2.3: the loader

Read `docs/project.md`, `docs/prompts/00-conventions.md`,
`docs/relate-notes.md` and `docs/graph-schema.md` first. Then read
`scripts/validate_sample_data.py` in full: it already contains the price list
parsers and the landed cost calculation that the loader must reuse.

## Goal

Write the program that builds the Relate store from the files under `data/`,
following `docs/graph-schema.md` exactly. After this step the repository
contains one store file that anyone can open and query.

## Part A: move the shared code into the package

The parsers and the landed cost calculation currently live inside the
validation script. The loader needs the same code, and there must be only one
copy of it.

Move into `liepa_relate/`:

- `liepa_relate/pricelists.py`: the raw price list parsers (`parse_s1` to
  `parse_s4`, `parse_raw_price_list`) and the classes they return.
- `liepa_relate/costs.py`: the landed cost calculation and the reading of
  `data/assumptions.csv`.
- `liepa_relate/text.py`: a `fold(text)` function that lower-cases text and
  removes diacritics, used for `search_text`.

Then change `scripts/validate_sample_data.py` to import them. Its checks and
its output must stay the same: run it before and after the move and confirm
the two outputs are identical.

These modules keep to the standard library. Only the loader imports `relate`.

## Part B: `liepa_relate/loader.py`

Run as `python -m liepa_relate.loader` from the repository root.

Options:

- `--data` folder to read, default `data`.
- `--store` file to write, default `store/liepa-relate.rl`.

What it does, in order:

1. Runs the same data checks as the validation script and stops with a clear
   message if any fails. A store is never built from invalid data.
2. Reads every CSV and every raw price list into memory.
3. Builds the store in a new temporary file next to the target.
4. Creates the constraints and indexes from `liepa_relate/schema.py`.
5. Loads nodes, then relationships, in the order that lets every relationship
   find both of its ends.
6. Checks its own work: counts the nodes per label and relationships per type
   in the store and compares them with the counts it expected from the files.
7. Closes the store. Only if every step succeeded, replaces the target file
   with the new one. A failed run leaves the previous store untouched and
   removes the temporary file.
8. Prints a table of labels and relationship types with their counts, and the
   path and size of the store.

## Rules

- **The store is always rebuilt from scratch.** The loader never updates an
  existing store. The files under `data/` are the source of truth and the
  store is a build product.
- **Parameters only.** Every value reaches Relate as a query parameter. No
  value from a file is ever joined into a Cypher string. Labels, relationship
  types and property names come from `liepa_relate/schema.py`.
- **Batches.** Load rows with `UNWIND` over a list parameter, one statement
  per label and per relationship type, not one statement per row. Use the
  syntax that `docs/relate-notes.md` found to work.
- **One transaction** for the whole load if Relate allows it, so the store is
  complete or absent.
- **Types.** Numbers are stored as numbers, booleans as booleans, dates as
  the date type if `docs/relate-notes.md` says it works. An empty CSV field
  becomes a missing property, not an empty string.
- **Nothing is skipped silently.** A price list item without a mapping row, a
  mapping row for an unknown product, or a relationship with a missing end
  stops the load with a message naming the file and the row.
- **Same input, same graph.** Two runs on the same data give stores with the
  same nodes, relationships and property values. The files need not be
  byte-identical.
- Paths are built with `pathlib` and work on Windows.

## The store in git

Commit `store/liepa-relate.rl`. The hackathon asks for a persistent store that
judges can inspect, and a ready-made file lets anyone query the graph without
running the loader. Add a line to `.gitattributes` marking `*.rl` as binary.
If Relate writes other files beside the store while it is open, add them to
`.gitignore` and say which.

## Also update

- `requirements.txt` only if something changed. No new packages.
- `data/README.md`: add a short section on how to build the store.

## Done when

- `python scripts/validate_sample_data.py` passes with unchanged output.
- `python -m liepa_relate.loader` builds `store/liepa-relate.rl` and its
  printed counts equal the "Expected counts" in `docs/graph-schema.md`.
- Running the loader a second time succeeds and gives the same counts.
- Renaming one item code in a copy of the mapping file and loading with
  `--data` pointed at that copy stops with a message naming the row, and
  leaves no store behind.
- Your final report gives the counts, the store size and the load time.
