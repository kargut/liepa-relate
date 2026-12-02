"""Smoke test for the MCP Python SDK (Step 3.1).

Run from the repository root:

    python scripts/mcp_smoke.py

Builds a tiny MCP server in memory and tries every SDK feature the project
depends on. Prints the versions, one PASS or FAIL line per point, whether the
SDK behaves as the Step 3.1 prompt assumed, and the measurements for the two
ways the server could hold its Relate connection. The exit status is 1 if any
point failed.

Most points use the in-memory client. The last point, and the parts of two
others that ask what happens between runs and at shutdown, start this same
file as a subprocess that serves the tiny server over stdio:

    python scripts/mcp_smoke.py --serve

The tiny server has no project tool and reads no project data. The Relate
section opens store/liepa-relate.rl read-only and runs one project query on
it. Its timings differ a little from run to run; everything else is the same
on every run.

Needs the mcp and relate-db packages pinned in requirements.txt.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import inspect
import logging
import math
import os
import shutil
import statistics
import sys
import tempfile
import threading
import time
import warnings
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any

import anyio
from pydantic import BaseModel, Field

from mcp import Client, StdioServerParameters
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import LATEST_PROTOCOL_VERSION, ToolAnnotations

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "store" / "liepa-relate.rl"

# The script is run as a file, so Python looks for modules in scripts/ and
# does not find the liepa_relate package beside it.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import relate  # noqa: E402

from liepa_relate import queries  # noqa: E402

SERVE = "--serve"
# The subprocess writes "start" and "stop" to the file this variable names.
MARKER_ENV = "MCP_SMOKE_MARKER"

INSTRUCTIONS = "Search product names by Latvian word stem: 'flīz', not 'flīzes'."
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
SECRET = "internal detail C:/secret/store.rl"
# The order of registration below. Deliberately not alphabetical.
TOOL_ORDER = ("offers", "catalogue", "fail_expected", "fail_unexpected",
              "where_def", "where_async", "bare_dict", "any_dict")

# The Relate measurement.
CALLS = 200
LIMIT_MS = 20.0
QUERY = "compare_offers"
QUERY_PARAMETERS = {"product_id": "P001", "quantity": 500}


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


class LogCapture(logging.Handler):
    """Keeps what the server logs, in place of printing it.

    MCPServer() calls logging.basicConfig(), which does nothing once the root
    logger has a handler. With this handler installed first, the server log
    stays off the screen and the checks can read it.
    """

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def text(self, record: logging.LogRecord) -> str:
        text = record.getMessage()
        if record.exc_info:
            text += "\n" + logging.Formatter().formatException(record.exc_info)
        return text


# --- The tiny server --------------------------------------------------------


class Offer(BaseModel):
    supplier_id: str = Field(description="Supplier id, such as S2.")
    unit_price: float
    orderable: bool


class OfferTable(BaseModel):
    product_id: str
    offers: list[Offer]
    assumptions: str = Field(description="The exchange rate and freight the costs rest on.")


class Product(BaseModel):
    id: str
    name_lv: str


class Where(BaseModel):
    thread_id: int
    thread_name: str
    lifespan_thread_id: int


@dataclass
class Started:
    """What the lifespan hands to every tool."""

    thread_id: int


def build_server(events: list[str] | None = None, log_level: str = "INFO") -> MCPServer:
    """The tiny server. `events` receives "start" and "stop" from its lifespan."""
    events = [] if events is None else events
    marker = os.environ.get(MARKER_ENV)
    called: list[str] = []

    def note(what: str) -> None:
        events.append(what)
        if marker:
            with open(marker, "a", encoding="utf-8") as file:
                file.write(what + "\n")

    @asynccontextmanager
    async def lifespan(server: MCPServer) -> AsyncIterator[Started]:
        note("start")
        try:
            yield Started(thread_id=threading.get_ident())
        finally:
            note("stop")

    server = MCPServer("mcp-smoke", instructions=INSTRUCTIONS, version="0.0.1",
                       lifespan=lifespan, log_level=log_level)
    server.called = called  # which tool bodies ran, for the checks

    @server.tool(annotations=READ_ONLY)
    def offers(
        product_id: Annotated[str, Field(description="Product id, such as P001.")],
        quantity: Annotated[int, Field(ge=1, description="How many product units to order.")],
        size: Annotated[float, Field(description="Area in square metres.")] = 1.0,
    ) -> OfferTable:
        """Offers for a product, cheapest first."""
        called.append("offers")
        return OfferTable(
            product_id=product_id,
            offers=[Offer(supplier_id="S2", unit_price=1.25, orderable=quantity >= 100),
                    Offer(supplier_id="S4", unit_price=1.4, orderable=True)],
            assumptions=f"demo rates, size {size}",
        )

    @server.tool(annotations=READ_ONLY)
    def catalogue() -> list[Product]:
        """Two products, as a list."""
        return [Product(id="P001", name_lv="flīze"), Product(id="P002", name_lv="dēlis")]

    @server.tool(annotations=READ_ONLY)
    def fail_expected(product_id: str) -> str:
        """Fails in a way the model can fix.

        Args:
            product_id: a description the SDK does not read
        """
        raise ToolError(f"There is no product {product_id}. Find the id with search_products.")

    @server.tool(annotations=READ_ONLY)
    def fail_unexpected() -> str:
        """Fails in a way nobody planned for."""
        raise RuntimeError(SECRET)

    @server.tool(annotations=READ_ONLY)
    def where_def(ctx: Context[Started], hold_ms: int = 0) -> Where:
        """Which thread a def tool runs on."""
        time.sleep(hold_ms / 1000)
        thread = threading.current_thread()
        return Where(thread_id=thread.ident, thread_name=thread.name,
                     lifespan_thread_id=ctx.request_context.lifespan_context.thread_id)

    @server.tool(annotations=READ_ONLY)
    async def where_async(ctx: Context[Started]) -> Where:
        """Which thread an async def tool runs on."""
        thread = threading.current_thread()
        return Where(thread_id=thread.ident, thread_name=thread.name,
                     lifespan_thread_id=ctx.request_context.lifespan_context.thread_id)

    @server.tool(annotations=READ_ONLY)
    def bare_dict() -> dict:
        """Returns a dict, annotated as a bare dict."""
        return {"id": "P001"}

    @server.tool(annotations=READ_ONLY)
    def any_dict() -> dict[str, Any]:
        """Returns a dict, annotated as dict[str, Any]."""
        return {"id": "P001"}

    return server


# --- The server over stdio, as a subprocess ---------------------------------


@dataclass
class StdioRun:
    names: list[str]
    protocol: str
    server_name: str
    def_thread: str
    async_thread: str
    async_on_lifespan_thread: bool
    offers_ok: bool
    marker: list[str]       # what the lifespan wrote, read after the process ended


@dataclass
class Smoke:
    """What the checks share."""

    log: LogCapture
    folder: Path
    events: list[str] = field(default_factory=list)
    server: MCPServer | None = None
    _stdio: dict[str, StdioRun | Exception] = field(default_factory=dict)

    def stdio_parameters(self, hash_seed: str) -> StdioServerParameters:
        return StdioServerParameters(
            command=sys.executable,
            args=[str(Path(__file__).resolve()), SERVE],
            env={"PYTHONHASHSEED": hash_seed,
                 MARKER_ENV: str(self.folder / f"lifespan-{hash_seed}.txt")},
        )

    async def stdio(self, hash_seed: str) -> StdioRun:
        """One run of the server as a subprocess. Each seed is run once."""
        if hash_seed not in self._stdio:
            try:
                self._stdio[hash_seed] = await self._stdio_run(hash_seed)
            except Exception as error:
                self._stdio[hash_seed] = error
        found = self._stdio[hash_seed]
        if isinstance(found, Exception):
            raise found
        return found

    async def _stdio_run(self, hash_seed: str) -> StdioRun:
        parameters = self.stdio_parameters(hash_seed)
        with anyio.fail_after(60):
            async with Client(parameters) as client:
                listing = await client.list_tools()
                in_def = Where(**(await client.call_tool("where_def", {})).structured_content)
                in_async = Where(**(await client.call_tool("where_async", {})).structured_content)
                called = await client.call_tool("offers", {"product_id": "P001", "quantity": 500})
                protocol = client.protocol_version
                server_name = client.server_info.name if client.server_info else ""
        marker = Path(parameters.env[MARKER_ENV])
        return StdioRun(
            names=[tool.name for tool in listing.tools],
            protocol=protocol,
            server_name=server_name,
            def_thread=in_def.thread_name,
            async_thread=in_async.thread_name,
            async_on_lifespan_thread=in_async.thread_id == in_async.lifespan_thread_id,
            offers_ok=not called.is_error and called.structured_content["product_id"] == "P001",
            marker=marker.read_text(encoding="utf-8").split() if marker.exists() else [],
        )


def connect(s: Smoke) -> Client:
    return Client(s.server, raise_exceptions=True)


async def listed(s: Smoke) -> dict:
    async with connect(s) as client:
        return {tool.name: tool for tool in (await client.list_tools()).tools}


def text_of(result) -> str:
    return "\n".join(block.text for block in result.content)


# --- The points the project needs -------------------------------------------


async def check_tool_schema(s: Smoke) -> str:
    tool = (await listed(s))["offers"]
    schema = tool.input_schema
    types = {name: prop.get("type") for name, prop in schema["properties"].items()}
    expect(tool.description == "Offers for a product, cheapest first.",
           f"description is {tool.description!r}")
    expect(schema["type"] == "object", f"schema type is {schema.get('type')!r}")
    expect(types == {"product_id": "string", "quantity": "integer", "size": "number"},
           f"parameter types are {types}")
    expect(schema["required"] == ["product_id", "quantity"], f"required is {schema.get('required')}")
    expect(schema["properties"]["size"].get("default") == 1.0, "the default of size is missing")
    return ("name from the function, description from the docstring, "
            "string/integer/number from the type hints, a default makes a parameter optional")


async def check_parameter_descriptions(s: Smoke) -> str:
    tools = await listed(s)
    properties = tools["offers"].input_schema["properties"]
    expect(properties["quantity"].get("description") == "How many product units to order.",
           f"quantity is {properties['quantity']}")
    expect(properties["size"].get("description") == "Area in square metres.",
           f"size is {properties['size']}")
    expect(properties["quantity"].get("minimum") == 1, "ge=1 did not become a minimum")
    from_docstring = tools["fail_expected"]
    expect("description" not in from_docstring.input_schema["properties"]["product_id"]
           and "Args:" in from_docstring.description,
           "an Args: section now describes the parameters; update docs/mcp-notes.md")

    async with connect(s) as client:
        before = len(s.server.called)
        result = await client.call_tool("offers", {"product_id": "P001", "quantity": 0})
    expect(result.is_error, "quantity 0 was accepted")
    expect(len(s.server.called) == before, "the tool ran with a refused argument")
    expect("greater than or equal to 1" in text_of(result), f"unexpected text: {text_of(result)!r}")
    return ("Annotated[int, Field(description=...)] reaches the schema; Field(ge=1) becomes "
            "minimum 1, and quantity 0 is refused before the tool runs; an 'Args:' section in "
            "the docstring describes no parameter")


async def check_structured_output(s: Smoke) -> str:
    tools = await listed(s)
    async with connect(s) as client:
        table = await client.call_tool("offers", {"product_id": "P001", "quantity": 500})
        rows = await client.call_tool("catalogue", {})
        bare = await client.call_tool("bare_dict", {})
        any_dict = await client.call_tool("any_dict", {})

    schema = tools["offers"].output_schema
    expect(schema is not None and schema["type"] == "object", f"output schema is {schema}")
    expect(set(schema["properties"]) == {"product_id", "offers", "assumptions"},
           f"output properties are {sorted(schema['properties'])}")
    expect("description" in schema["properties"]["assumptions"], "the field description is missing")
    expect(not table.is_error, text_of(table))
    expect(table.structured_content == {
        "product_id": "P001",
        "offers": [{"supplier_id": "S2", "unit_price": 1.25, "orderable": True},
                   {"supplier_id": "S4", "unit_price": 1.4, "orderable": True}],
        "assumptions": "demo rates, size 1.0",
    }, f"structured content is {table.structured_content}")
    expect('"supplier_id": "S2"' in text_of(table), "the text for the model lacks the data")

    expect(rows.structured_content == {"result": [{"id": "P001", "name_lv": "flīze"},
                                                   {"id": "P002", "name_lv": "dēlis"}]},
           f"list result is {rows.structured_content}")
    expect(len(rows.content) == 2, f"a list of 2 gave {len(rows.content)} text blocks")
    expect(tools["catalogue"].output_schema["required"] == ["result"], "a list is not wrapped")
    expect(tools["bare_dict"].output_schema is None and bare.structured_content is None,
           "a bare dict now has an output schema; update docs/mcp-notes.md")
    expect(tools["any_dict"].output_schema.get("additionalProperties") is True
           and any_dict.structured_content == {"id": "P001"},
           f"dict[str, Any] gave {tools['any_dict'].output_schema}, {any_dict.structured_content}")
    return ("a pydantic model comes back as structured_content with an output schema, and as "
            "JSON text; a list[Model] is wrapped as {'result': [...]}; '-> dict[str, Any]' is "
            "structured, bare '-> dict' is not")


async def check_errors(s: Smoke) -> str:
    seen = len(s.log.records)
    async with connect(s) as client:
        expected = await client.call_tool("fail_expected", {"product_id": "P999"})
        crashed = await client.call_tool("fail_unexpected", {})
        unknown = await client.call_tool("no_such_tool", {})
    logged = s.log.records[seen:]

    message = "There is no product P999. Find the id with search_products."
    expect(expected.is_error, "ToolError did not set is_error")
    expect(text_of(expected) == f"Error executing tool fail_expected: {message}",
           f"ToolError text is {text_of(expected)!r}")
    expect(expected.structured_content is None, "a failed call has structured content")

    expect(crashed.is_error, "RuntimeError did not set is_error")
    expect(text_of(crashed) == "Error executing tool fail_unexpected",
           f"RuntimeError text is {text_of(crashed)!r}")
    expect(SECRET not in str(crashed.model_dump()), "the exception message leaked to the client")
    errors = [r for r in logged if r.levelno >= logging.ERROR]
    expect(len(errors) == 1 and SECRET in s.log.text(errors[0]) and "Traceback" in s.log.text(errors[0]),
           "the server log has no traceback with the exception message")
    infos = [r for r in logged if r.levelno == logging.INFO and "fail_expected" in r.getMessage()]
    expect(len(infos) == 1 and infos[0].exc_info is None, "ToolError was not logged as one INFO line")

    expect(unknown.is_error and text_of(unknown) == "Unknown tool: no_such_tool",
           f"unknown tool gave {text_of(unknown)!r}")
    return ("ToolError arrives as is_error with 'Error executing tool <name>: <message>'; "
            "RuntimeError arrives as 'Error executing tool <name>' only, traceback in the server log")


async def check_annotations(s: Smoke) -> str:
    tools = await listed(s)
    for name, tool in tools.items():
        expect(tool.annotations is not None and tool.annotations.read_only_hint is True,
               f"{name} is not marked read-only")
        expect(tool.annotations.open_world_hint is False, f"{name} lost open_world_hint")
    on_wire = tools["offers"].model_dump(by_alias=True, exclude_none=True)["annotations"]
    expect(on_wire == {"readOnlyHint": True, "openWorldHint": False}, f"on the wire: {on_wire}")
    return f"all {len(tools)} tools list readOnlyHint true and openWorldHint false"


async def check_instructions(s: Smoke) -> str:
    async with connect(s) as client:
        instructions = client.instructions
        name = client.server_info.name
    expect(instructions == INSTRUCTIONS, f"instructions are {instructions!r}")
    expect(name == "mcp-smoke", f"server name is {name!r}")
    return "client.instructions is the text given to MCPServer(instructions=...), Latvian letters intact"


async def check_order(s: Smoke) -> str:
    first = list(await listed(s))
    second = list(await listed(s))
    expect(first == list(TOOL_ORDER), f"in memory: {first}")
    expect(second == first, "two listings of one server differ")
    runs = [await s.stdio("1"), await s.stdio("2")]
    for run in runs:
        expect(run.names == list(TOOL_ORDER), f"subprocess: {run.names}")
    return ("registration order (not alphabetical), the same in two listings and in two "
            "subprocesses started with different hash seeds")


async def check_threads(s: Smoke) -> str:
    loop_thread = threading.get_ident()
    in_def: list[Where] = []
    async with connect(s) as client:
        in_async = Where(**(await client.call_tool("where_async", {})).structured_content)
        one_by_one = [Where(**(await client.call_tool("where_def", {})).structured_content)
                      for _ in range(3)]

        async def call() -> None:
            result = await client.call_tool("where_def", {"hold_ms": 100})
            in_def.append(Where(**result.structured_content))

        async with anyio.create_task_group() as group:
            for _ in range(8):
                group.start_soon(call)

    expect(in_async.thread_id == loop_thread, "an async def tool left the event-loop thread")
    expect(in_async.lifespan_thread_id == loop_thread, "the lifespan ran on another thread")
    for where in one_by_one + in_def:
        expect(where.thread_id != loop_thread, "a def tool ran on the event-loop thread")
    at_once = len({where.thread_id for where in in_def})
    expect(at_once == 8, f"8 def calls at once used {at_once} threads")
    in_turn = len({where.thread_id for where in one_by_one})
    return (f"async def tool and lifespan on the event-loop thread ({in_async.thread_name}); "
            f"def tool on '{one_by_one[0].thread_name}'; 8 def calls at once used 8 different "
            f"threads, 3 calls in turn used {in_turn}")


async def check_lifespan(s: Smoke) -> str:
    del s.events[:]
    expect(s.events == [], "building the server already ran the lifespan")
    async with connect(s) as client:
        for _ in range(3):
            await client.call_tool("where_def", {})
        inside = list(s.events)
    expect(inside == ["start"], f"while connected: {inside}")
    expect(s.events == ["start", "stop"], f"after the client left: {s.events}")

    run = await s.stdio("1")
    expect(run.marker == ["start", "stop"], f"subprocess wrote {run.marker}")
    return ("MCPServer(lifespan=...) ran the code before its yield once and the code after it "
            "once: in memory per client connection, over stdio per process (4 requests)")


async def check_stdio(s: Smoke) -> str:
    run = await s.stdio("1")
    expect(run.names == list(TOOL_ORDER), f"tools: {run.names}")
    expect(run.protocol == LATEST_PROTOCOL_VERSION, f"protocol {run.protocol}")
    expect(run.server_name == "mcp-smoke", f"server name {run.server_name!r}")
    expect(run.offers_ok, "the tool call over stdio failed")
    expect(run.async_on_lifespan_thread and run.async_thread == "MainThread",
           f"async def tool ran on {run.async_thread}")
    expect(run.def_thread != "MainThread", "def tool ran on the main thread")
    return (f"python scripts/mcp_smoke.py {SERVE} listed {len(run.names)} tools and answered a "
            f"call at protocol {run.protocol}; def tool on '{run.def_thread}', async def tool "
            f"and lifespan on {run.async_thread}")


POINTS = (
    ("tool list: schema and description", check_tool_schema),
    ("parameter descriptions", check_parameter_descriptions),
    ("structured data with an output schema", check_structured_output),
    ("ToolError and other exceptions", check_errors),
    ("read-only annotation", check_annotations),
    ("server instructions", check_instructions),
    ("order of the tool list", check_order),
    ("threads of def and async def tools", check_threads),
    ("code at server start and shutdown", check_lifespan),
    ("stdio subprocess", check_stdio),
)


# --- What the Step 3.1 prompt listed as already known -----------------------


async def print_already_known(s: Smoke) -> None:
    print("Already known (Step 3.1 prompt)")

    def report(title: str, confirmed: bool, detail: str) -> None:
        print(f"  {'confirmed' if confirmed else 'DIFFERENT':9} {title}: {detail}")

    version = importlib.metadata.version("mcp")
    report("the package is mcp, version 2.x", version.startswith("2."), f"mcp {version}")
    python = importlib.metadata.metadata("mcp")["Requires-Python"]
    report("needs Python 3.11 or later", python == ">=3.11",
           f"the documentation says 3.11, the metadata of the installed package says {python}")

    try:
        importlib.import_module("mcp.server.fastmcp")
        gone = None
    except ModuleNotFoundError as error:
        gone = error
    report("MCPServer from mcp.server; the FastMCP path is gone", gone is not None,
           "import mcp.server.fastmcp raises ModuleNotFoundError" if gone else "it still imports")

    async with connect(s) as client:
        modern = client.protocol_version
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            failed = await client.call_tool("fail_unexpected", {})
    report("Client(server) connects in memory; a failing tool does not raise", failed.is_error,
           "call_tool returned a result with is_error True")

    async with Client(s.server, mode="legacy") as client:
        legacy = client.protocol_version
    report("current protocol revision is 2026-07-28",
           modern == LATEST_PROTOCOL_VERSION == "2026-07-28",
           f"Client(server) negotiated {modern}; the same server answered "
           f"Client(server, mode='legacy') at {legacy}")

    transports = str(inspect.signature(MCPServer.run).parameters["transport"].annotation)
    report("transports are stdio and Streamable HTTP",
           "'stdio'" in transports and "'streamable-http'" in transports,
           f"MCPServer.run(transport=...) takes {transports}; 'sse' is still there, superseded")

    print("  The points about @mcp.tool(), ToolError and threads are the PASS lines above.")
    print("  No sessions, no handshake, roots/sampling/logging deprecated: read in the")
    print("  2026-07-28 changelog, not tested here.")


# --- The Relate connection question -----------------------------------------


class Timed(BaseModel):
    rows: int
    open_ms: float = 0.0
    query_ms: float = 0.0
    close_ms: float = 0.0
    thread_id: int = 0


class StoreThread:
    """Design B: one read-only connection that lives on one thread.

    The executor has a single worker, so the connection is opened, used and
    closed on that one thread. Callers on any thread hand it a query and wait.
    """

    def __init__(self, path: Path) -> None:
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="relate")
        self._conn = self._worker.submit(relate.connect, str(path), read_only=True).result()

    def run(self, name: str, parameters: dict) -> list[dict]:
        return self._worker.submit(queries.run, self._conn, name, parameters).result()

    def close(self) -> None:
        self._worker.submit(self._conn.close).result()
        self._worker.shutdown()


@dataclass
class StoreState:
    loop_conn: object        # opened in the lifespan, on the event-loop thread
    store_thread: StoreThread


def build_store_server() -> MCPServer:
    """A server with the two designs as tools. Not a project tool: it returns
    row counts and timings only."""

    @asynccontextmanager
    async def lifespan(server: MCPServer) -> AsyncIterator[StoreState]:
        loop_conn = relate.connect(str(STORE), read_only=True)
        store_thread = StoreThread(STORE)
        try:
            yield StoreState(loop_conn=loop_conn, store_thread=store_thread)
        finally:
            store_thread.close()
            loop_conn.close()

    server = MCPServer("mcp-smoke-store", lifespan=lifespan)

    @server.tool(annotations=READ_ONLY)
    def per_call() -> Timed:
        """Design A: open a read-only connection, run one query, close."""
        started = time.perf_counter()
        conn = relate.connect(str(STORE), read_only=True)
        try:
            opened = time.perf_counter()
            rows = queries.run(conn, QUERY, QUERY_PARAMETERS)
            answered = time.perf_counter()
        finally:
            conn.close()
        closed = time.perf_counter()
        return Timed(rows=len(rows), open_ms=(opened - started) * 1000,
                     query_ms=(answered - opened) * 1000, close_ms=(closed - answered) * 1000,
                     thread_id=threading.get_ident())

    @server.tool(annotations=READ_ONLY)
    def one_thread(ctx: Context[StoreState]) -> Timed:
        """Design B: send the query to the thread that owns the connection."""
        started = time.perf_counter()
        rows = ctx.request_context.lifespan_context.store_thread.run(QUERY, QUERY_PARAMETERS)
        return Timed(rows=len(rows), query_ms=(time.perf_counter() - started) * 1000,
                     thread_id=threading.get_ident())

    @server.tool(annotations=READ_ONLY)
    def lifespan_conn_def(ctx: Context[StoreState]) -> str:
        """Use the connection the lifespan opened, from a def tool."""
        try:
            rows = queries.run(ctx.request_context.lifespan_context.loop_conn, QUERY, QUERY_PARAMETERS)
        except relate.Error as error:
            return f"{type(error).__name__} {getattr(error, 'kind', '')}".strip()
        return f"works, {len(rows)} rows"

    @server.tool(annotations=READ_ONLY)
    async def lifespan_conn_async(ctx: Context[StoreState]) -> str:
        """Use the connection the lifespan opened, from an async def tool."""
        try:
            rows = queries.run(ctx.request_context.lifespan_context.loop_conn, QUERY, QUERY_PARAMETERS)
        except relate.Error as error:
            return f"{type(error).__name__} {getattr(error, 'kind', '')}".strip()
        return f"works, {len(rows)} rows"

    return server


def spread(values: list[float]) -> str:
    ordered = sorted(values)
    p95 = ordered[math.ceil(0.95 * len(ordered)) - 1]
    return (f"mean {statistics.fmean(ordered):6.2f} ms, median {statistics.median(ordered):6.2f}, "
            f"95th percentile {p95:6.2f}, slowest {ordered[-1]:6.2f}")


@dataclass
class Measured:
    in_tool: list[float]         # what the tool spent on Relate, per call
    round_trip: list[float]      # what the client waited, per call
    parts: dict[str, list[float]]
    errors: int
    rows: set[int]


async def measure(client: Client, tool: str) -> Measured:
    """CALLS calls of one tool, one after another."""
    found = Measured([], [], {"open": [], "query": [], "close": []}, 0, set())
    for _ in range(CALLS):
        started = time.perf_counter()
        result = await client.call_tool(tool, {})
        found.round_trip.append((time.perf_counter() - started) * 1000)
        if result.is_error:
            found.errors += 1
            continue
        timed = Timed(**result.structured_content)
        found.rows.add(timed.rows)
        found.in_tool.append(timed.open_ms + timed.query_ms + timed.close_ms)
        for part in found.parts:
            found.parts[part].append(getattr(timed, f"{part}_ms"))
    return found


async def at_once(client: Client, tool: str) -> tuple[int, int, float]:
    """CALLS calls of one tool, all started together. Returns the number of
    errors, the number of threads the tool ran on, and the time for all."""
    errors = 0
    threads: set[int] = set()

    async def call() -> None:
        nonlocal errors
        result = await client.call_tool(tool, {})
        if result.is_error:
            errors += 1
        else:
            threads.add(Timed(**result.structured_content).thread_id)

    started = time.perf_counter()
    async with anyio.create_task_group() as group:
        for _ in range(CALLS):
            group.start_soon(call)
    return errors, len(threads), (time.perf_counter() - started) * 1000


async def print_relate_designs() -> list[bool]:
    """Measures both designs on the real store. Returns one result per design."""
    print(f"Relate connection designs ({STORE.relative_to(ROOT).as_posix()}, read-only, "
          f"query {QUERY} {QUERY_PARAMETERS}, {CALLS} calls each)")
    if not STORE.is_file():
        print("  FAIL  the store is missing; build it with the loader first")
        return [False]

    results = []
    means = {}
    async with Client(build_store_server(), raise_exceptions=True) as client:
        for tool, title in (("per_call", "A. a connection per call"),
                            ("one_thread", "B. one connection on one thread")):
            turn = await measure(client, tool)
            errors, threads, wall = await at_once(client, tool)
            ok = turn.errors == 0 and errors == 0 and len(turn.rows) == 1 and 0 not in turn.rows
            results.append(ok)
            print(f"  {title}")
            print(f"    {'PASS' if ok else 'FAIL'}  {CALLS - turn.errors} of {CALLS} calls in turn "
                  f"answered, {turn.rows} rows; {CALLS - errors} of {CALLS} calls at once "
                  f"answered in {wall:.0f} ms on {threads} tool threads")
            if not turn.in_tool:
                continue
            means[tool] = statistics.fmean(turn.in_tool)
            if tool == "per_call":
                for part in ("open", "query", "close"):
                    print(f"      {part:22} {spread(turn.parts[part])}")
                print(f"      {'open + query + close':22} {spread(turn.in_tool)}")
                print(f"      {'first call':22} {turn.in_tool[0]:.2f} ms")
            else:
                print(f"      {'hand over + query':22} {spread(turn.in_tool)}")
            print(f"      {'client round trip':22} {spread(turn.round_trip)}")

        from_def = text_of(await client.call_tool("lifespan_conn_def", {}))
        from_async = text_of(await client.call_tool("lifespan_conn_async", {}))
    print("  A connection opened in the lifespan, on the event-loop thread")
    print(f"    used from a def tool:       {from_def}")
    print(f"    used from an async def tool: {from_async}")

    if "per_call" in means:
        cost = means["per_call"]
        if cost < LIMIT_MS and results[0]:
            print(f"  Design chosen: A, a connection per call. A call costs {cost:.2f} ms on "
                  f"average, below the limit of {LIMIT_MS:.0f} ms.")
        else:
            print(f"  Design chosen: B, one connection on one thread. A connection per call "
                  f"costs {cost:.2f} ms on average; the limit is {LIMIT_MS:.0f} ms.")
    return results


# --- Main ---------------------------------------------------------------------


async def run_all(s: Smoke) -> int:
    s.server = build_server(s.events)
    print(f"mcp {importlib.metadata.version('mcp')}, protocol {LATEST_PROTOCOL_VERSION}, "
          f"pydantic {importlib.metadata.version('pydantic')}, "
          f"anyio {importlib.metadata.version('anyio')}, "
          f"Python {sys.version.split()[0]} on {sys.platform}")
    print()

    results = []
    print("Points")
    for title, check in POINTS:
        try:
            detail = await check(s)
            results.append(True)
            print(f"  PASS  {title}: {detail}")
        except Exception as error:  # a failed check must not stop the others
            results.append(False)
            print(f"  FAIL  {title}: {type(error).__name__}: {error}")
    print()

    try:
        await print_already_known(s)
    except Exception as error:
        print(f"  This section stops here: {type(error).__name__}: {error}")
    print()

    try:
        results.extend(await print_relate_designs())
    except Exception as error:
        results.append(False)
        print(f"  FAIL  this section stops here: {type(error).__name__}: {error}")
    print()

    failed = results.count(False)
    if failed:
        print(f"Result: {failed} of {len(results)} checks FAILED")
        return 1
    print(f"Result: all {len(results)} checks passed")
    return 0


def main() -> int:
    if SERVE in sys.argv[1:]:
        # The server a client starts. Only warnings and errors go to stderr.
        build_server(log_level="WARNING").run()
        return 0

    # Latvian names in a message must not stop the script on a console that
    # cannot show them.
    sys.stdout.reconfigure(errors="backslashreplace")

    log = LogCapture()
    logging.getLogger().addHandler(log)
    logging.getLogger().setLevel(logging.INFO)

    folder = Path(tempfile.mkdtemp(prefix="mcp_smoke_"))
    try:
        return anyio.run(run_all, Smoke(log=log, folder=folder))
    finally:
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
