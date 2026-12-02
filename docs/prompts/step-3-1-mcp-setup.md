# Step 3.1: set up the MCP SDK and decide how the server talks to Relate

Read `docs/project.md`, `docs/prompts/00-conventions.md` and
`docs/relate-notes.md` first.

## Goal

Install the MCP Python SDK, prove it works on this machine, and settle the one
design question that could break the server: Relate connections may only be
used on the thread that opened them, and the SDK may run tools on other
threads. Write down what you find before any tool is written.

The MCP specification changed substantially on 28 July 2026 and the Python
SDK moved to version 2 with it. Most tutorials, and most of what you remember,
describe the older version. Read the documentation below and test what you
read.

No project tool is written in this step.

## What is already known

Checked against the SDK documentation on 2 December 2026. Confirm each point;
if one is wrong, say so in your report.

- The package is `mcp`, version 2.x, and needs Python 3.11 or later.
- The server class is `MCPServer`, imported with
  `from mcp.server import MCPServer`. The old `FastMCP` import path is gone.
- `@mcp.tool()` registers a function as a tool. Type hints become the input
  schema and the docstring becomes the description.
- Raising `ToolError` returns its message to the model as an error result. Any
  other exception also becomes an error result, but the model sees only a
  generic message and the traceback goes to the server log.
- A tool written with `def` runs on a worker thread. A tool written with
  `async def` runs on the event loop.
- `Client(mcp)` connects to a server object in memory, with no transport, for
  tests. A failing tool does not raise in the client; check `result.is_error`.
- The transports are stdio and Streamable HTTP.
- The current protocol revision is `2026-07-28`. It has no sessions and no
  opening handshake, and it deprecates roots, sampling and logging.

## Documentation to read

- SDK documentation in one file: https://py.sdk.modelcontextprotocol.io/v2/llms-full.txt
- What changed in the protocol: https://modelcontextprotocol.io/specification/2026-07-28/changelog
- Security best practices: https://modelcontextprotocol.io/specification/2026-07-28/basic/security_best_practices.md

Follow the links in these to the pages on tools, structured output, tool
annotations, lifespan and testing.

## What to do

1. Install `mcp` with `pip` into the Python already on the machine. Add it to
   `requirements.txt`, pinned to the exact version installed. This is the
   project's second allowed third-party package.
2. Write `scripts/mcp_smoke.py`. It builds a tiny server in memory and tests
   each point in the table below, printing PASS or FAIL per point and the SDK
   version. It uses the in-memory client, not a subprocess.
3. Write `docs/mcp-notes.md` from what the smoke test showed.

## Points to test

| Point | Why the project needs it |
|---|---|
| A tool with typed parameters and a docstring appears in the tool list with the expected schema and description | Every tool |
| A description for each parameter reaches the schema | The model needs to know what `quantity` or `size` means |
| A tool returns structured data and the client receives it as data, with an output schema | Results are tables of products and offers |
| `ToolError` reaches the client with its message; another exception does not leak its message | Errors that tell the model what to do next, without leaking internals |
| Tool annotations: marking a tool read-only | Every tool here only reads |
| The server's `instructions` text reaches the client | Telling the model how to search in Latvian |
| The order of tools in the list is the order of registration and stable between runs | Clients cache the list |
| Which thread a `def` tool and an `async def` tool run on | The Relate connection question below |
| Code that runs once at server start and once at shutdown | Opening and checking the store |
| Starting the server over stdio as a subprocess and listing its tools | How a real client will run it |

## The Relate connection question

`docs/relate-notes.md` shows that a Relate connection raises `WrongThread`
when used from a thread other than the one that opened it, and that any number
of read-only connections can open the store at once.

Test these two designs with the real store at `store/liepa-relate.rl`:

- **A connection per call.** Each tool call opens a read-only connection,
  runs its query and closes it, all inside the tool function. Measure how long
  open, one query and close take, over 200 calls.
- **One connection on one thread.** A single read-only connection lives on a
  dedicated thread and every tool sends its query there.

Choose the first design if a call costs less than 20 milliseconds, because it
has no shared state and cannot hit the wrong thread. Otherwise choose the
second. Record the measurements and the choice.

## `docs/mcp-notes.md`

- The SDK version, the protocol revision it speaks, and the Python version.
- A table of the points above with the exact syntax that worked, including
  the import path of every class used.
- The connection design chosen, with the measurements.
- How the server is started over stdio, as the exact command.
- Anything in the SDK that behaves differently from the "already known" list.

## Rules

- No virtual environment. No package other than `mcp` and what it installs
  itself.
- Do not write any project tool, and do not change `liepa_relate/` or `data/`.
- Every script opens the store read-only.

## Done when

- `python scripts/mcp_smoke.py` runs and prints a result for every point.
- `requirements.txt` pins `mcp`, and `docs/mcp-notes.md` exists.
- Your final report states the connection design chosen and lists every FAIL.
