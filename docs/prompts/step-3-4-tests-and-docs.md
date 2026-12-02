# Step 3.4: test the server and document how to connect it

Read `docs/project.md`, `docs/prompts/00-conventions.md`, `docs/mcp-notes.md`
and `docs/security.md` first. Then read `liepa_relate/server.py`.

## Goal

Make the server safe to change and easy to try. After this step someone who
has never seen the project can clone it, connect it to an assistant and ask a
question within five minutes, and a later change that breaks a tool is caught
by a test.

## Tests

Use `unittest` from the standard library, in a `tests/` folder, run with
`python -m unittest discover tests`. Tests use the in-memory client from
`docs/mcp-notes.md` and the committed store, opened read-only.

### `tests/test_tools.py`

For each of the nine tools:

- A valid call returns the expected result. Take expected values from the CSV
  files, calculated in the test, not copied from a previous run.
- Each error case from Steps 3.2 and 3.3 returns an error result whose message
  names what was wrong and what to do next.
- The result validates against the tool's output schema.

Cases that must be covered:

- `search_products` with and without diacritics finds the same products; a
  stem finds the singular and the plural; a search of only punctuation is an
  error; a search that matches more than the limit says the list was cut.
- `get_product` for an out-of-stock product points to `alternatives`.
- `alternatives` works from both ends of a pair.
- `goes_with` follows the direction only.
- `materials_for_job` for a sized job at two sizes, and for a job without a
  size; the total equals the sum of the lines.
- `compare_offers` for a product with four offers, one offer and none; and a
  quantity below every minimum order.
- `price_changes` matches the changes counted from the two lists of each
  supplier.

### `tests/test_server.py`

- The public role lists six tools and the owner role nine, in the documented
  order, and the order is the same on two starts.
- Every tool has a description of at least two sentences, a description on
  every parameter, an output schema and the read-only annotation.
- No tool description or error message contains a file path, the word
  "Cypher" or a label name from the confidential side.
- The server started as a subprocess over stdio answers a tool list request
  and writes nothing but protocol messages to stdout.
- Started with a missing store, the server exits with a message on stderr
  that names the loader command.

### `scripts/check_all.py`

One command that runs, in order, the data validation, the store verification,
the boundary check and the unit tests, prints one line per stage, and exits
with status 1 if any stage failed.

## Documentation

### `docs/tools.md`

A reference of the nine tools: name, role, description, parameters and one
example call with its real result. Generate it with a script,
`scripts/write_tools_doc.py`, from the running server's own tool list and
real calls, so it cannot drift from the code. `tests/test_server.py` checks
that the committed file equals what the script would write.

### `docs/connect.md`

How to connect the server to an MCP client:

- The exact command for each role, with an absolute path placeholder and a
  Windows example.
- A configuration block for a client that takes a JSON list of MCP servers,
  one entry for the public role and one for the owner role, so a person can
  see both side by side.
- How to try the tools by hand with the MCP Inspector, if `docs/mcp-notes.md`
  confirms the command, and a note that it needs Node.js.
- Five questions to ask once connected, each naming the tool the assistant
  should end up calling. Include one in Latvian without diacritics.
- What to do when it does not work: the store is missing, the store is locked
  because the loader is running, the wrong Python is used.

### `README.md`

Update it:

- The status line now says the server is built.
- A section "Try it" with the three commands from clone to a connected
  server, linking to `docs/connect.md`.
- A table of the nine tools with one line each, linking to `docs/tools.md`.
- A paragraph "Why not expose the store directly?": Relate can serve any store
  over MCP as a general query tool, and this project builds its own server
  instead because the tools are shaped around the questions a shop asks and
  because a general query tool would expose purchase prices to a customer
  assistant. Link to `docs/security.md`.
- The section on how the project uses Relate stays, updated if anything
  changed.

## Rules

- No new packages. Tests use `unittest` only.
- Tests never write to `data/` or `store/`.
- Documentation shows real output from real runs. Nothing is written by hand
  that a script could produce.
- If a test shows a tool is wrong, fix the tool and say so in the final
  report; do not weaken the test.

## Done when

- `python scripts/check_all.py` passes every stage.
- `docs/tools.md` and `docs/connect.md` exist and the README is updated.
- Following `docs/connect.md` from a fresh clone on Windows leads to a
  connected server; list in your final report any step you could not verify
  yourself because it needs a desktop client.
