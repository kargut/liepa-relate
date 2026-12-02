# MCP notes

What the MCP Python SDK does for this project, as shown by
`scripts/mcp_smoke.py` on 2 December 2026. Run the script again after any
upgrade of `mcp` or `relate-db` and update this file from its output.

No project tool exists yet. The examples below come from the tiny server
inside the smoke script.

## Versions

| What | Version |
|---|---|
| `mcp` (Python package) | 2.3.0 |
| Protocol revision the SDK speaks by default | `2026-07-28` (`mcp.types.LATEST_PROTOCOL_VERSION`) |
| Older revision the same server still answers | `2025-11-25`, to a client that opens with the `initialize` handshake |
| Python | 3.14.4, 64-bit, Windows 11 |

`pip install mcp` put the package in the user site-packages folder, beside
`relate-db`. It was already there at 2.3.0, the newest release on PyPI, so pip
changed nothing. `requirements.txt` pins `mcp==2.3.0`.

The packages `mcp` brings with it, at the versions on this machine: `mcp-types`
2.3.0, `anyio` 4.16.0, `pydantic` 2.14.2, `httpx2` 2.16.0, `starlette` 1.10.0,
`uvicorn` 0.54.0, `sse-starlette` 3.7.0, `python-multipart` 0.0.33,
`jsonschema` 4.26.0, `PyJWT` 2.15.1, `opentelemetry-api` 1.45.2,
`typing_extensions` 4.16.0, `typing-inspection` 0.4.4 and `pywin32` 312. The
project imports `mcp`, `pydantic` and `anyio` from this list. The unit tests
also import `jsonschema`, to check a result against the output schema of its
tool, as the client of the SDK does. Nothing else is imported.

## Points

Every point the project needs works. All ten are PASS lines in the smoke
script.

| Point | Result | Syntax that worked |
|---|---|---|
| Tool with typed parameters and a docstring | Supported | `@server.tool()` on a function. The function name is the tool name, the docstring is the description, the type hints are the input schema, and a default value makes a parameter optional. |
| Description for each parameter | Supported | `quantity: Annotated[int, Field(ge=1, description="How many product units to order.")]`. `ge=1` becomes `"minimum": 1`, and a call with `0` is refused before the function runs. |
| Structured data with an output schema | Supported | Return a pydantic model: `def offers(...) -> OfferTable`. The client gets it as `result.structured_content` (a `dict`), the tool list carries `tool.output_schema`, and the model reads the same data as JSON text in `result.content`. See [Results](#results). |
| `ToolError` reaches the client, other exceptions do not leak | Supported | `raise ToolError("There is no product P999. Find the id with search_products.")`. See [Errors](#errors). |
| Read-only annotation | Supported | `@server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))`. On the wire: `{"readOnlyHint": true, "openWorldHint": false}`. |
| Server instructions | Supported | `MCPServer("name", instructions="…")`. The client reads `client.instructions`. Latvian letters arrive intact. |
| Order of the tool list | Supported | The order of registration, which is the order of the `@server.tool()` functions in the file. It is not sorted by name. Two listings gave the same order, and so did two subprocesses started with different hash seeds. |
| Thread of a `def` tool and an `async def` tool | Supported | A `def` tool runs on a thread named `AnyIO worker thread`. An `async def` tool runs on the event-loop thread, which is the main thread of the server process. See [Threads](#threads). |
| Code at server start and at shutdown | Supported | `MCPServer("name", lifespan=fn)`, where `fn` is an `@asynccontextmanager` that takes the server and yields one object. A tool reads that object as `ctx.request_context.lifespan_context`. See [Start and shutdown](#start-and-shutdown). |
| Server over stdio as a subprocess | Supported | `Client(StdioServerParameters(command=sys.executable, args=[path, "--serve"]))`. See [Starting the server](#starting-the-server). |

## Import paths

| Name | Import |
|---|---|
| `MCPServer` | `from mcp.server import MCPServer` |
| `Context` | `from mcp.server.mcpserver import Context` |
| `ToolError` | `from mcp.server.mcpserver.exceptions import ToolError` |
| `ToolAnnotations` | `from mcp.types import ToolAnnotations` |
| `LATEST_PROTOCOL_VERSION` | `from mcp.types import LATEST_PROTOCOL_VERSION` |
| `Client`, `StdioServerParameters` | `from mcp import Client, StdioServerParameters` |
| `Field`, `BaseModel` | `from pydantic import BaseModel, Field` |
| `Annotated` | `from typing import Annotated` |

`mcp` has no `__version__`. Read the version with
`importlib.metadata.version("mcp")`.

## A tool, as the client sees it

```python
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)

@server.tool(annotations=READ_ONLY)
def offers(
    product_id: Annotated[str, Field(description="Product id, such as P001.")],
    quantity: Annotated[int, Field(ge=1, description="How many product units to order.")],
    size: Annotated[float, Field(description="Area in square metres.")] = 1.0,
) -> OfferTable:
    """Offers for a product, cheapest first."""
```

The input schema in the tool list:

```json
{
  "type": "object",
  "properties": {
    "product_id": {"description": "Product id, such as P001.", "title": "Product Id", "type": "string"},
    "quantity": {"description": "How many product units to order.", "minimum": 1, "title": "Quantity", "type": "integer"},
    "size": {"default": 1.0, "description": "Area in square metres.", "title": "Size", "type": "number"}
  },
  "required": ["product_id", "quantity"],
  "title": "offersArguments"
}
```

- The whole docstring becomes the description. An `Args:` section is not
  read: it stays in the description as text and gives the parameters no
  description of their own. Write a short docstring and put each parameter's
  description in `Field`.
- A parameter annotated `Context` is filled in by the SDK and is not in the
  schema.

## Results

| Return annotation | `structured_content` | Output schema | Text for the model |
|---|---|---|---|
| A pydantic model, such as `OfferTable` | The object, field for field | The model's schema, with the `Field` descriptions | One block of JSON |
| `list[Product]` | `{"result": [ … ]}` | An object with the one required key `result` | One block of JSON per item |
| `dict[str, Any]` | The dict | `{"additionalProperties": true, "type": "object"}` and a `title` | One block of JSON |
| `dict` | `None` | None | One block of JSON |

For the project: every tool returns one pydantic model that holds the rows as
a list and the assumptions as a field, for example
`OfferTable(product_id, offers: list[Offer], assumptions)`. The result is then
a plain object with a full schema, and the model reads it as one JSON
document, not as one block per row.

The SDK checks the returned value against the output schema before it leaves
the server. A value that does not fit becomes an error result (from the
documentation; not tested here).

## Errors

A failing tool never raises in the client. `client.call_tool()` returns a
result and the test checks `result.is_error`.

| What the tool does | `is_error` | Text the model sees | Server log |
|---|---|---|---|
| `raise ToolError("There is no product P999. Find the id with search_products.")` | `True` | `Error executing tool fail_expected: There is no product P999. Find the id with search_products.` | One `INFO` line, no traceback |
| `raise RuntimeError("internal detail …")` | `True` | `Error executing tool fail_unexpected` | `ERROR` with the traceback and the message |
| Called with `quantity` 0, where the schema says `ge=1` | `True` | `Error executing tool offers: 1 validation error for offersArguments`, then pydantic's lines, which include `Input should be greater than or equal to 1` and a link to errors.pydantic.dev | The tool function does not run |
| The client names a tool that does not exist | `True` | `Unknown tool: no_such_tool` | One `INFO` line |

- `structured_content` is `None` on every error result.
- The SDK adds `Error executing tool <name>: ` in front of a `ToolError`
  message. Write the message as a full sentence that says what to do next.
- A `relate.Error` is an ordinary exception to the SDK, so its text does not
  reach the model. A tool that wants the model to react, for example to a
  product id that does not exist, has to raise `ToolError` itself.
- `MCPError` (`from mcp import MCPError`) fails the whole request, and the
  model sees nothing. The project has no use for it (from the documentation;
  not tested here).

## Threads

- An `async def` tool runs on the event-loop thread. Over stdio that is the
  main thread of the server process, and the lifespan runs on it too.
- A `def` tool runs on a worker thread from anyio's pool. Three calls in
  turn used one worker thread, eight calls at once used eight different ones,
  and 200 calls at once used 40, which is the pool's limit
  (`anyio.to_thread.current_default_thread_limiter().total_tokens`).
- So a `def` tool cannot count on any particular thread, and two `def` tools
  can run at the same moment.

## Start and shutdown

```python
@asynccontextmanager
async def lifespan(server: MCPServer) -> AsyncIterator[Started]:
    ...                      # runs once, before the first request
    try:
        yield Started(...)
    finally:
        ...                  # runs once, when the server stops

server = MCPServer("name", lifespan=lifespan)

@server.tool()
def tool(ctx: Context[Started]) -> ...:
    started = ctx.request_context.lifespan_context
```

- Over stdio the code before the `yield` ran once when the process started,
  and the code after it ran once when the client closed the connection. Four
  requests in between did not run it again. The shutdown code did run on
  Windows.
- With the in-memory client the lifespan runs once per `Client(server)`
  block: entered on connect, left when the block ends. Building the server
  object runs nothing.
- The lifespan runs on the event-loop thread. Anything it opens that belongs
  to its thread can be used from an `async def` tool and not from a `def`
  tool.

## The Relate connection

A Relate connection raises `WrongThread` when it is used on a thread other
than the one that opened it (`docs/relate-notes.md`), and `def` tools run on
changing threads. The smoke script tried two designs on
`store/liepa-relate.rl`, opened read-only, with the query `compare_offers`
for product `P001` and quantity 500. Each design answered 200 calls in turn
and 200 calls started at once, through the in-memory client, without an
error.

**A. A connection per call.** The tool function opens a read-only
connection, runs its query and closes it.

| Per call, in milliseconds | Mean | Median | 95th percentile | Slowest |
|---|---|---|---|---|
| Open | 6.25 | 6.22 | 6.79 | 7.37 |
| Query | 0.93 | 0.92 | 1.13 | 2.85 |
| Close | 0.43 | 0.42 | 0.53 | 0.67 |
| Open, query and close | 7.61 | 7.56 | 8.29 | 9.88 |
| What the client waited | 8.50 | 8.43 | 9.23 | 12.83 |

The first call was the slowest, at 9.88 ms. 200 calls at once were answered
in 295 ms, with up to 40 read-only connections open at the same moment.

**B. One connection on one thread.** A `ThreadPoolExecutor(max_workers=1)`
owns the connection. A tool hands it the query and waits for the rows.

| Per call, in milliseconds | Mean | Median | 95th percentile | Slowest |
|---|---|---|---|---|
| Hand over and query | 0.22 | 0.21 | 0.29 | 1.23 |
| What the client waited | 0.67 | 0.64 | 0.80 | 3.55 |

200 calls at once were answered in 108 ms.

The timings change a little from run to run. Three other runs gave a mean of
7.93, 8.22 and 8.34 ms for design A.

### The choice: a connection per call

Design A costs 7.6 ms per call on average and 9.9 ms at worst, below the
limit of 20 ms that the Step 3.1 prompt set. It is chosen because it has no
shared state and cannot hit the wrong thread.

What follows from it:

- Every tool that reads the store is written with `def`. It opens the
  connection with `relate.connect(str(STORE), read_only=True)`, runs its
  queries and closes the connection in a `finally`, all inside the tool
  function.
- A tool that runs several queries opens one connection and uses it for all
  of them. The cost is in the open (6.3 ms), not in the query (0.9 ms).
- The lifespan keeps no connection. At start it can open the store once,
  check it and close it again, so that a missing or empty store stops the
  server before the first request.
- The server holds the file open only during a call. The loader is blocked
  only while a call is running. Tested in Step 3.4 on a copy of the store: a
  writer opened the file while the server was idle, and a tool call made
  while the writer had it open got the message for an internal fault.
- The query is slower on a fresh connection (0.9 ms) than on a kept one
  (0.2 ms with the hand-over). The reason is probably that a new connection
  has nothing prepared. It does not change the choice.

If a later tool needs more than 20 ms per call, design B is the replacement.
It worked in the same test and is about 30 times cheaper per call.

Two more results from the same test:

- A connection opened in the lifespan and used from a `def` tool fails with
  `ProgrammingError`, kind `WrongThread`.
- The same connection used from an `async def` tool works, because both run
  on the event-loop thread. This is not used: the query would block the
  event loop, and one tool written with `def` by mistake would fail.

## Starting the server

The smoke server over stdio, from the repository root:

```
python scripts/mcp_smoke.py --serve
```

It prints nothing and does not return. It waits for a client on stdin; stop
it with Ctrl+C. The file ends with:

```python
if __name__ == "__main__":
    server.run()          # no argument means stdio
```

The project server is a module of a package, so it starts as
`python -m liepa_relate.server`, with the repository in `PYTHONPATH` when it
is not started in the repository root. `docs/connect.md` has the command and
the configuration of a client.

For the real server:

- A host starts the server from its own working directory. Give it absolute
  paths, and build the path of the store from `__file__`, as the scripts do.
- This machine has several Pythons. `C:\Python314\python.exe` is the one
  with `mcp` 2.3.0 and `relate-db`. Write that full path in a host's
  configuration.
- Do not use the `mcp` command. The first one on `PATH` here is
  `C:\Python313\Scripts\mcp.exe`, which reports version 1.26.0. The `mcp run`
  and `mcp dev` commands of version 2 need the `mcp[cli]` extra, which is not
  installed.
- Over stdio, stdout carries the protocol. The server logs to stderr through
  `logging`; no project code prints to stdout (from the documentation; not
  tested here).
- `MCPServer(...)` calls `logging.basicConfig()` with `log_level`, `INFO` by
  default. It does nothing if the root logger already has a handler, which is
  how the smoke script keeps the log off the screen.
- The SDK's own client passes a short list of environment variables to the
  subprocess. On Windows the list includes `APPDATA`, `USERPROFILE` and
  `PATH`, so the packages in the user site-packages folder were found.

## Different from the "already known" list

The points listed in the Step 3.1 prompt under "What is already known":

| Point | Result |
|---|---|
| The package is `mcp`, version 2.x | Confirmed: 2.3.0 |
| It needs Python 3.11 or later | **Different in the package.** The documentation says 3.11. The metadata of the installed package says `>=3.10`. It does not matter here: the project needs 3.11 and runs on 3.14. |
| `MCPServer` from `mcp.server`; the old `FastMCP` path is gone | Confirmed: `import mcp.server.fastmcp` raises `ModuleNotFoundError` with a message that names `MCPServer` |
| `@mcp.tool()`: type hints are the schema, the docstring is the description | Confirmed |
| `ToolError` reaches the model; another exception gives a generic message and a traceback in the log | Confirmed. The SDK puts `Error executing tool <name>: ` in front of the `ToolError` message. |
| A `def` tool runs on a worker thread, an `async def` tool on the event loop | Confirmed |
| `Client(mcp)` connects in memory; a failing tool does not raise | Confirmed |
| The transports are stdio and Streamable HTTP | Confirmed. `MCPServer.run(transport=...)` also still takes `"sse"`, which the documentation calls superseded. |
| The protocol revision is `2026-07-28` | Confirmed. The same server also answers `Client(server, mode="legacy")` at `2025-11-25`. |
| No sessions, no opening handshake; roots, sampling and logging deprecated | Read in the changelog of the specification. Not tested. |

## Where the documentation was wrong

- The Tools page says the input schema has no `title` keys. Version 2.3.0
  adds one to every property (`"title": "Quantity"`) and to the schema
  (`"title": "offersArguments"`).
- The Structured Output page says a return annotation of bare `dict` is read
  as `dict[str, Any]`. In version 2.3.0 a tool annotated `-> dict` has no
  output schema, and its result has no `structured_content`. Write
  `dict[str, Any]`, or better a pydantic model.

## From the specification

Read in the changelog of revision `2026-07-28` and in the security best
practices. None of it is tested here.

- The protocol has no sessions and no `initialize` handshake. Each request
  carries its protocol version. A tool cannot keep anything for "this
  client" between two calls, which fits a server that only reads.
- Servers should return the tool list in a fixed order, so that clients can
  cache it. Registration order gives that.
- Roots, sampling and protocol logging are deprecated. The project uses none
  of them. `ctx.info()` and its relatives belong to protocol logging; log
  with `logging` to stderr.
- A local server should use stdio, so that only the client that started it
  can reach it. Streamable HTTP, a later step, needs its own access check.
- Annotations such as `readOnlyHint` are hints for the client. The server
  itself opens the store read-only, and that is what keeps it from writing.
