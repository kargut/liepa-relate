"""The server as a whole (Step 3.4): its tool list, the texts a model reads,
how it starts over stdio, the configuration in docs/connect.md and the
generated tool reference. And the call log of --call-log (Step 4.1).

Run from the repository root:

    python -m unittest discover tests

The tests that start the server do it as a host does: as a subprocess, from
another folder than the repository, with the repository in PYTHONPATH. That
is the configuration docs/connect.md gives.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path, PureWindowsPath

from support import (
    ANY_PRODUCT, CUSTOMER_TOOLS, ERROR_CASES, NO_PRODUCT, NO_STORE, OWNER_TOOLS, ROLE_TOOLS,
    ROOT, SIZED_JOB, STORE, VALID_CALLS, ToolCase, call, connected, listing, text_of)

import anyio
from mcp import Client, StdioServerParameters
from mcp.types import (
    CLIENT_CAPABILITIES_META_KEY, CLIENT_INFO_META_KEY, LATEST_PROTOCOL_VERSION,
    PROTOCOL_VERSION_META_KEY)

from liepa_relate import schema, server

TOOLS_DOC = ROOT / "docs" / "tools.md"
CONNECT_DOC = ROOT / "docs" / "connect.md"
README = ROOT / "README.md"
TOOLS_DOC_SCRIPT = ROOT / "scripts" / "write_tools_doc.py"

# Where a host starts the server: not in the repository.
ELSEWHERE = tempfile.gettempdir()
SECONDS_TO_ANSWER = 60


# --------------------------------------------------------------------------
# The tool list
# --------------------------------------------------------------------------

def sentences(text: str) -> int:
    """How many sentences a text has: the full stops, question marks and
    exclamation marks that end a word."""
    return len(re.findall(r"[.!?](?=\s|$)", text))


def described_fields(node, path: str = ""):
    """(where it is, its schema) for every field in a JSON schema, also in
    its nested definitions."""
    if isinstance(node, dict):
        for name, field in node.get("properties", {}).items():
            yield f"{path}{name}", field
        for key, inner in node.items():
            yield from described_fields(inner, f"{path}{key}/")
    elif isinstance(node, list):
        for inner in node:
            yield from described_fields(inner, path)


class ToolList(ToolCase):

    def test_the_public_role_lists_six_tools_and_the_owner_role_nine(self):
        self.assertEqual(tuple(listing(server.PUBLIC)), CUSTOMER_TOOLS)
        self.assertEqual(tuple(listing(server.OWNER)), CUSTOMER_TOOLS + OWNER_TOOLS)
        self.assertEqual((len(CUSTOMER_TOOLS), len(OWNER_TOOLS)), (6, 3))

    def test_the_order_is_the_same_on_two_listings(self):
        for role, expected in ROLE_TOOLS.items():
            async def twice(client):
                return [[tool.name for tool in (await client.list_tools()).tools]
                        for _ in range(2)]
            self.assertEqual(connected(role, twice), [list(expected)] * 2)

    def test_a_customer_tool_is_listed_the_same_in_both_roles(self):
        for name in CUSTOMER_TOOLS:
            with self.subTest(tool=name):
                self.assertEqual(listing(server.PUBLIC)[name].model_dump(),
                                 listing(server.OWNER)[name].model_dump())

    def test_an_owner_tool_does_not_exist_in_the_public_role(self):
        for name in OWNER_TOOLS:
            with self.subTest(tool=name):
                result = call(name, VALID_CALLS[name], role=server.PUBLIC)
                self.assertTrue(result.is_error)
                self.assertEqual(text_of(result), f"Unknown tool: {name}")

    def test_every_tool_has_a_description_of_at_least_two_sentences(self):
        for name, tool in listing(server.OWNER).items():
            with self.subTest(tool=name):
                self.assertGreaterEqual(sentences(tool.description or ""), 2)

    def test_every_parameter_has_a_description_with_an_example(self):
        for name, tool in listing(server.OWNER).items():
            for parameter, field in tool.input_schema.get("properties", {}).items():
                with self.subTest(tool=name, parameter=parameter):
                    self.assertGreaterEqual(sentences(field.get("description", "")), 1)
                    self.assertIn("Example: ", field["description"])

    def test_every_tool_has_an_output_schema_that_describes_every_field(self):
        for name, tool in listing(server.OWNER).items():
            with self.subTest(tool=name):
                self.assertIsNotNone(tool.output_schema)
                self.assertEqual(tool.output_schema["type"], "object")
                fields = list(described_fields(tool.output_schema))
                self.assertTrue(fields)
                for where, field in fields:
                    self.assertGreaterEqual(sentences(field.get("description", "")), 1, where)

    def test_every_tool_is_marked_read_only(self):
        for role in ROLE_TOOLS:
            for name, tool in listing(role).items():
                with self.subTest(role=role, tool=name):
                    self.assertIsNotNone(tool.annotations)
                    self.assertIs(tool.annotations.read_only_hint, True)
                    self.assertIs(tool.annotations.open_world_hint, False)


# --------------------------------------------------------------------------
# What a description or an error message must never hold
# --------------------------------------------------------------------------

FILE_PATH = re.compile(
    r"(?<![A-Za-z])[A-Za-z]:[\\/]"                      # a drive, and not https://
    r"|\\"                                              # a Windows path
    r"|\.(?:rl|cypher|py|csv|md|json)\b"                # a file of the project
    r"|\b(?:store|queries|data|scripts|docs|tests|liepa_relate)/",    # a folder of it
    re.IGNORECASE)
CYPHER = re.compile(r"cypher", re.IGNORECASE)
# A label is spelt with its capital letter: Offer is the label, and "offer"
# is a word the owner tools need.
CONFIDENTIAL_LABEL = re.compile(r"\b(?:" + "|".join(schema.CONFIDENTIAL_LABELS) + r")\b")


def forbidden(text: str) -> list[str]:
    """What a text holds that a model must never be shown."""
    found = [f"the file path {match.group(0)!r}" for match in FILE_PATH.finditer(text)]
    found += [f"the folder {folder}" for folder in (str(ROOT), str(STORE.parent), str(NO_STORE))
              if folder.lower() in text.lower()]
    found += [f"the word {match.group(0)!r}" for match in CYPHER.finditer(text)]
    found += [f"the label {match.group(0)}" for match in CONFIDENTIAL_LABEL.finditer(text)]
    return found


def descriptions(node):
    """Every description in a JSON schema."""
    if isinstance(node, dict):
        for key, inner in node.items():
            if key == "description" and isinstance(inner, str):
                yield inner
            else:
                yield from descriptions(inner)
    elif isinstance(node, list):
        for inner in node:
            yield from descriptions(inner)


class Texts(ToolCase):

    def test_the_search_finds_what_it_looks_for(self):
        for text in ("see store/liepa-relate.rl", r"C:\work\store", "queries/get_product.cypher",
                     f"cannot open {STORE}", "the Cypher query failed", "MATCH (o:Offer)",
                     "no PriceList node", "a Supplier node"):
            with self.subTest(text=text):
                self.assertTrue(forbidden(text))
        for text in ("Compare the suppliers' current offers.", "Each offer has a price.",
                     "For further information visit https://errors.pydantic.dev/2.14/v/missing",
                     "What one pack holds, such as 200 gab."):
            with self.subTest(text=text):
                self.assertEqual(forbidden(text), [])

    def test_no_tool_description_holds_a_path_cypher_or_a_confidential_label(self):
        for role in ROLE_TOOLS:
            for name, tool in listing(role).items():
                texts = [tool.description, *descriptions(tool.input_schema),
                         *descriptions(tool.output_schema)]
                self.assertGreater(len(texts), 2)
                for text in texts:
                    with self.subTest(role=role, tool=name, text=text[:60]):
                        self.assertEqual(forbidden(text), [])

    def test_no_error_message_holds_a_path_cypher_or_a_confidential_label(self):
        messages = []
        for tool, arguments, _ in ERROR_CASES:
            roles = ROLE_TOOLS if tool in CUSTOMER_TOOLS else (server.OWNER,)
            messages += [(tool, call(tool, arguments, role=role)) for role in roles]
        # A store that cannot be opened, and a tool that does not exist.
        messages += [(tool, call(tool, arguments, store=NO_STORE))
                     for tool, arguments in VALID_CALLS.items()]
        messages += [(tool, call(tool, VALID_CALLS[tool], role=server.PUBLIC))
                     for tool in OWNER_TOOLS]
        messages.append(("no_such_tool", call("no_such_tool", {}, role=server.PUBLIC)))
        for tool, result in messages:
            with self.subTest(tool=tool, message=text_of(result)[:80]):
                self.assertTrue(result.is_error)
                self.assertEqual(forbidden(text_of(result)), [])

    def test_the_instructions_hold_no_path_and_not_the_word_cypher(self):
        for role in ROLE_TOOLS:
            async def instructions(client):
                return client.instructions
            text = connected(role, instructions)
            with self.subTest(role=role):
                self.assertGreaterEqual(sentences(text), 2)
                self.assertEqual(FILE_PATH.findall(text) + CYPHER.findall(text), [])


# --------------------------------------------------------------------------
# The server as a subprocess over stdio
# --------------------------------------------------------------------------

def request(number: int, method: str, **parameters) -> dict:
    """A request as revision 2026-07-28 of the protocol sends it: without an
    opening handshake, with the protocol version in every request."""
    meta = {PROTOCOL_VERSION_META_KEY: LATEST_PROTOCOL_VERSION,
            CLIENT_INFO_META_KEY: {"name": "liepa-relate-tests", "version": "0"},
            CLIENT_CAPABILITIES_META_KEY: {}}
    return {"jsonrpc": "2.0", "id": number, "method": method,
            "params": {**parameters, "_meta": meta}}


@dataclass
class Run:
    """One run of the server as a subprocess, from start to exit."""
    status: int
    stdout: bytes
    stderr: str
    answers: dict[int, dict]            # the response to each request, by its id

    def tool_names(self, number: int) -> list[str]:
        return [tool["name"] for tool in self.answers[number]["result"]["tools"]]


def run_server(arguments: list[str], requests: list[dict], hash_seed: str = "0",
               cwd: str = ELSEWHERE) -> Run:
    """Start `python -m liepa_relate.server` from another folder, send it the
    requests one at a time, close its stdin and wait for it to end."""
    environment = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONHASHSEED": hash_seed}
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "liepa_relate.server", *arguments],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
            cwd=cwd, env=environment)
        watchdog = threading.Timer(SECONDS_TO_ANSWER, process.kill)
        watchdog.start()
        try:
            stdout = b""
            answers = {}
            for sent in requests:
                process.stdin.write(json.dumps(sent).encode("utf-8") + b"\n")
                process.stdin.flush()
                # Read up to the response to this request. A line that is
                # not JSON is kept in stdout, where the test finds it.
                while line := process.stdout.readline():
                    stdout += line
                    try:
                        message = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(message, dict) and message.get("id") == sent["id"]:
                        answers[sent["id"]] = message
                        break
            process.stdin.close()
            stdout += process.stdout.read()
            status = process.wait()
        finally:
            watchdog.cancel()
            process.kill()
            process.stdout.close()
        log.seek(0)
        return Run(status=status, stdout=stdout,
                   stderr=log.read().decode("utf-8", errors="replace"), answers=answers)


class OverStdio(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        cls.requests = [
            request(1, "tools/list"),
            request(2, "tools/call", name="get_product",
                    arguments={"product_id": NO_PRODUCT}),
            request(3, "tools/call", name="search_products", arguments={"text": "flīz"}),
        ]
        # Two starts of each role, with different hash seeds. The first
        # public start names no role.
        cls.runs = {
            (server.PUBLIC, 1): run_server([], cls.requests, "1"),
            (server.PUBLIC, 2): run_server(["--role", server.PUBLIC], cls.requests, "2"),
            (server.OWNER, 1): run_server(["--role", server.OWNER], cls.requests, "1"),
            (server.OWNER, 2): run_server(["--role", server.OWNER], cls.requests, "2"),
        }

    def test_it_answers_a_tool_list_request_in_the_documented_order_on_two_starts(self):
        for (role, start), run in self.runs.items():
            with self.subTest(role=role, start=start):
                self.assertEqual(run.status, 0, run.stderr)
                self.assertEqual(run.tool_names(1), list(ROLE_TOOLS[role]))

    def test_the_role_is_public_when_none_is_given(self):
        self.assertEqual(self.runs[server.PUBLIC, 1].tool_names(1), list(CUSTOMER_TOOLS))

    def test_the_tool_list_is_the_same_on_two_starts(self):
        for role in ROLE_TOOLS:
            with self.subTest(role=role):
                self.assertEqual(self.runs[role, 1].answers[1], self.runs[role, 2].answers[1])

    def test_it_writes_nothing_but_protocol_messages_to_stdout(self):
        for (role, start), run in self.runs.items():
            with self.subTest(role=role, start=start):
                lines = run.stdout.decode("utf-8").splitlines()
                messages = [json.loads(line) for line in lines]
                self.assertEqual([message.get("jsonrpc") for message in messages],
                                 ["2.0"] * len(messages))
                # One response to each request, and nothing else.
                self.assertEqual([message.get("id") for message in messages],
                                 [sent["id"] for sent in self.requests])
                for message in messages:
                    self.assertIn("result", message)

    def test_a_tool_call_is_answered_and_a_failed_one_is_logged_to_stderr(self):
        for (role, start), run in self.runs.items():
            with self.subTest(role=role, start=start):
                failed = run.answers[2]["result"]
                self.assertTrue(failed["isError"])
                self.assertIn(f"There is no product {NO_PRODUCT}", failed["content"][0]["text"])
                found = run.answers[3]["result"]
                self.assertFalse(found.get("isError", False))
                self.assertGreater(found["structuredContent"]["count"], 0)
                self.assertIn("get_product", run.stderr)
                self.assertNotIn("Traceback", run.stderr)

    def test_with_a_missing_store_it_exits_and_names_the_loader_command(self):
        self.assertFalse(NO_STORE.exists())
        run = run_server(["--store", str(NO_STORE)], [request(1, "tools/list")])
        self.assertEqual(run.status, 1)
        self.assertEqual(run.stdout, b"")
        self.assertEqual(run.answers, {})
        self.assertIn("store not found", run.stderr)
        self.assertIn(str(NO_STORE), run.stderr)
        self.assertIn("python -m liepa_relate.loader", run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        self.assertFalse(NO_STORE.exists())


# --------------------------------------------------------------------------
# The call log
# --------------------------------------------------------------------------

LOG_FIELDS = ["time", "role", "tool", "arguments", "ok", "items", "duration_ms"]


def lines_of(text: str) -> list[dict]:
    """The lines of a call log, each decoded."""
    return [json.loads(line) for line in text.splitlines()]


def logged(role: str, planned: list[tuple[str, dict]]) -> tuple[list, list[dict], str]:
    """Make the planned calls, in memory, on a server that keeps a call log.
    Returns the results, the lines of the log and the log as it is written."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "calls.jsonl"

        async def main():
            async with Client(server.build_server(STORE, role, call_log=path)) as client:
                return [await client.call_tool(tool, arguments) for tool, arguments in planned]
        results = anyio.run(main)
        text = path.read_bytes().decode("utf-8") if path.exists() else ""
    return results, lines_of(text), text


def values_of(node):
    """Every text value in a decoded result. Field names are left out."""
    if isinstance(node, dict):
        for inner in node.values():
            yield from values_of(inner)
    elif isinstance(node, list):
        for inner in node:
            yield from values_of(inner)
    elif isinstance(node, str):
        yield node


class CallLogInMemory(ToolCase):

    def test_every_call_that_succeeds_gets_one_line_with_the_seven_fields(self):
        planned = list(VALID_CALLS.items())
        before = datetime.now().astimezone()
        results, lines, _ = logged(server.OWNER, planned)
        after = datetime.now().astimezone()
        self.assertEqual(len(lines), len(planned))
        for (tool, arguments), result, line in zip(planned, results, lines):
            with self.subTest(tool=tool):
                self.assertFalse(result.is_error, text_of(result))
                self.assertEqual(list(line), LOG_FIELDS)
                self.assertEqual((line["role"], line["tool"], line["arguments"], line["ok"]),
                                 (server.OWNER, tool, arguments, True))
                # The count of the list in the result. get_product returns
                # one product and no list.
                self.assertEqual(line["items"], result.structured_content.get("count", 1))
                self.assertIsInstance(line["duration_ms"], float)
                self.assertGreaterEqual(line["duration_ms"], 0)
                time = datetime.fromisoformat(line["time"])
                self.assertIsNotNone(time.tzinfo)
                moment = timedelta(seconds=1)       # the log keeps milliseconds
                self.assertTrue(before - moment <= time <= after + moment, line["time"])
        items = {line["tool"]: line["items"] for line in lines}
        self.assertEqual(items["get_product"], 1)
        self.assertGreater(items["search_products"], 1)

    def test_the_role_in_a_line_is_the_role_of_the_server(self):
        for role in ROLE_TOOLS:
            _, lines, _ = logged(role, [("list_jobs", {})])
            self.assertEqual([line["role"] for line in lines], [role])

    def test_a_call_that_fails_is_logged_as_failed(self):
        # Arguments the tool refuses, arguments the schema refuses before
        # the tool runs, an owner tool in the public role and a name that
        # was never a tool.
        planned = [(tool, arguments) for tool, arguments, _ in ERROR_CASES
                   if tool in CUSTOMER_TOOLS]
        planned += [(tool, VALID_CALLS[tool]) for tool in OWNER_TOOLS]
        planned.append(("no_such_tool", {"anything": 1}))
        results, lines, _ = logged(server.PUBLIC, planned)
        self.assertEqual(len(lines), len(planned))
        for (tool, arguments), result, line in zip(planned, results, lines):
            with self.subTest(tool=tool, **arguments):
                self.assertTrue(result.is_error)
                self.assertEqual(list(line), LOG_FIELDS)
                self.assertEqual(
                    (line["role"], line["tool"], line["arguments"], line["ok"], line["items"]),
                    (server.PUBLIC, tool, arguments, False, 0))

    def test_a_store_that_cannot_be_opened_is_logged_as_a_failed_call(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "calls.jsonl"

            async def main():
                built = server.build_server(NO_STORE, server.PUBLIC, call_log=path)
                async with Client(built) as client:
                    return await client.call_tool("list_jobs", {})
            result = anyio.run(main)
            lines = lines_of(path.read_text(encoding="utf-8"))
        self.assertTrue(result.is_error)
        self.assertEqual([(line["tool"], line["ok"], line["items"]) for line in lines],
                         [("list_jobs", False, 0)])

    def test_the_log_holds_no_result(self):
        planned = [("search_products", {"text": "fliz", "limit": 25}),
                   ("get_product", {"product_id": ANY_PRODUCT}),
                   ("compare_offers", {"product_id": ANY_PRODUCT, "quantity": 500}),
                   ("single_source_products", {}), ("price_changes", {})]
        results, lines, text = logged(server.OWNER, planned)
        self.assertEqual(len(lines), len(planned))
        sent = json.dumps([arguments for _, arguments in planned])
        returned = {value for result in results for value in values_of(result.structured_content)
                    if len(value) >= 4 and value not in sent}
        # Product names, supplier names, item codes, the summary of
        # compare_offers and the statement of its assumptions.
        self.assertGreater(len(returned), 100)
        self.assertTrue(any(value.startswith("Demo Factory ") for value in returned))
        self.assertEqual(sorted(value for value in returned if value in text), [])
        self.assertNotIn("Demo Factory", text)

    def test_arguments_are_written_as_they_were_sent_and_in_utf8(self):
        planned = [("search_products", {"text": "flīžu līme"}),
                   ("materials_for_job", {"job_id": SIZED_JOB, "size": 7.5})]
        _, lines, text = logged(server.PUBLIC, planned)
        self.assertEqual([line["arguments"] for line in lines],
                         [arguments for _, arguments in planned])
        self.assertIn('"flīžu līme"', text)
        # One line for each call, each ended by a line feed alone.
        self.assertEqual(text.count("\n"), len(planned))
        self.assertTrue(text.endswith("\n"))
        self.assertNotIn("\r", text)

    def test_a_server_built_without_a_call_log_is_not_a_logging_server(self):
        for role in ROLE_TOOLS:
            self.assertNotIsInstance(server.build_server(STORE, role), server.LoggingServer)


class CallLogOverStdio(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        cls.requests = [
            request(1, "tools/list"),
            request(2, "tools/call", name="get_product",
                    arguments={"product_id": NO_PRODUCT}),
            request(3, "tools/call", name="search_products", arguments={"text": "flīz"}),
        ]

    def test_two_starts_append_to_one_file_and_stdout_keeps_to_the_protocol(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "calls.jsonl"
            # The first start names the file relative to the folder the
            # server is started in, the second by its full path.
            runs = [run_server(["--call-log", path.name], self.requests, cwd=folder),
                    run_server(["--role", server.OWNER, "--call-log", str(path)],
                               self.requests)]
            lines = lines_of(path.read_text(encoding="utf-8"))
            self.assertEqual(os.listdir(folder), [path.name])
        for run in runs:
            self.assertEqual(run.status, 0, run.stderr)
            messages = [json.loads(line) for line in run.stdout.decode("utf-8").splitlines()]
            self.assertEqual([message.get("id") for message in messages],
                             [sent["id"] for sent in self.requests])
            for message in messages:
                self.assertEqual(message.get("jsonrpc"), "2.0")
                self.assertIn("result", message)
        # A line for each tool call and none for the tool list.
        self.assertEqual(
            [(line["role"], line["tool"], line["arguments"], line["ok"]) for line in lines],
            [(role, sent["params"]["name"], sent["params"]["arguments"], ok)
             for role in (server.PUBLIC, server.OWNER)
             for sent, ok in zip(self.requests[1:], (False, True))])
        found = runs[0].answers[3]["result"]["structuredContent"]["count"]
        self.assertGreater(found, 0)
        self.assertEqual([line["items"] for line in lines], [0, found] * 2)

    def test_without_the_option_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as folder:
            run = run_server([], self.requests, cwd=folder)
            self.assertEqual(os.listdir(folder), [])
        self.assertEqual(run.status, 0, run.stderr)
        self.assertEqual(sorted(run.answers), [1, 2, 3])

    def test_a_log_that_cannot_be_written_stops_the_server_at_start(self):
        with tempfile.TemporaryDirectory() as folder:
            # A file in a folder that does not exist, and a path that is a
            # folder.
            for path in (Path(folder) / "no-such-folder" / "calls.jsonl", Path(folder)):
                with self.subTest(path=path.name):
                    run = run_server(["--call-log", str(path)], [request(1, "tools/list")])
                    self.assertEqual(run.status, 1)
                    self.assertEqual(run.stdout, b"")
                    self.assertEqual(run.answers, {})
                    self.assertIn("liepa-relate: the call log", run.stderr)
                    self.assertIn(str(path), run.stderr)
                    self.assertIn("cannot be written", run.stderr)
                    self.assertIn("--call-log", run.stderr)
                    self.assertNotIn("Traceback", run.stderr)
            self.assertEqual(os.listdir(folder), [])


# --------------------------------------------------------------------------
# docs/connect.md
# --------------------------------------------------------------------------

def configured_servers() -> dict:
    """The servers in the configuration block of docs/connect.md: the one
    JSON block of the file that has the key mcpServers."""
    text = CONNECT_DOC.read_text(encoding="utf-8")
    blocks = [json.loads(block)
              for block in re.findall(r"^```json\n(.*?)\n```$", text, flags=re.DOTALL | re.MULTILINE)]
    found, = (block["mcpServers"] for block in blocks if "mcpServers" in block)
    return found


class ConnectDoc(unittest.TestCase):

    def test_the_configuration_block_has_one_entry_for_each_role(self):
        servers = configured_servers()
        self.assertEqual(list(servers), ["liepa-relate-public", "liepa-relate-owner"])
        for (name, entry), role in zip(servers.items(), ROLE_TOOLS):
            with self.subTest(entry=name):
                self.assertEqual(set(entry), {"command", "args", "env"})
                self.assertEqual(entry["args"], ["-m", "liepa_relate.server", "--role", role])
                self.assertEqual(set(entry["env"]), {"PYTHONPATH"})
                # The example is for Windows, with absolute paths.
                for path in (entry["command"], entry["env"]["PYTHONPATH"]):
                    self.assertTrue(PureWindowsPath(path).is_absolute(), path)

    def test_a_client_started_from_the_configuration_block_connects(self):
        # The entries of the block, with the two paths of the example
        # replaced by those of this machine. The client of the SDK starts
        # the server as a host does: from another folder. "auto" speaks the
        # current revision of the protocol. "legacy" opens with the
        # initialize handshake, as a client of an older revision does.
        servers = dict(zip(ROLE_TOOLS, configured_servers().values()))
        for role, mode in ((server.PUBLIC, "auto"), (server.OWNER, "auto"),
                           (server.OWNER, "legacy")):
            with self.subTest(role=role, mode=mode):
                parameters = StdioServerParameters(
                    command=sys.executable, args=servers[role]["args"],
                    env={"PYTHONPATH": str(ROOT)}, cwd=ELSEWHERE)

                async def ask():
                    async with Client(parameters, mode=mode) as client:
                        names = [tool.name for tool in (await client.list_tools()).tools]
                        found = await client.call_tool("search_products",
                                                       {"text": "flizu lime"})
                        return names, found
                names, found = anyio.run(ask)
                self.assertEqual(names, list(ROLE_TOOLS[role]))
                self.assertFalse(found.is_error)
                self.assertGreater(found.structured_content["count"], 0)

    def test_each_of_the_five_questions_names_a_tool_of_its_role(self):
        text = CONNECT_DOC.read_text(encoding="utf-8")
        section = text.split("## Five questions to ask")[1].split("\n## ")[0]
        rows = [[cell.strip() for cell in line.strip("|").split("|")]
                for line in section.splitlines() if line.startswith("| ")][1:]
        self.assertEqual(len(rows), 5)
        for question, role, calls in rows:
            with self.subTest(question=question):
                self.assertIn(role, ROLE_TOOLS)
                # The first name in the cell is the tool to end up with. The
                # others are tools called on the way.
                named = re.findall(r"`([a-z]+(?:_[a-z]+)+)`", calls)
                self.assertTrue(named)
                self.assertEqual(set(named) - set(ROLE_TOOLS[role]), set())
        # One of them is Latvian typed without diacritics.
        self.assertTrue(any("flizu lime" in question for question, _, _ in rows))
        self.assertTrue(all(question.isascii() or "m²" in question
                            for question, _, _ in rows))


# --------------------------------------------------------------------------
# docs/tools.md
# --------------------------------------------------------------------------

def tools_doc_script():
    """scripts/write_tools_doc.py as a module. scripts/ is not a package."""
    spec = importlib.util.spec_from_file_location("write_tools_doc", TOOLS_DOC_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ToolsDoc(ToolCase):

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.script = tools_doc_script()
        cls.found = cls.script.gather()

    def test_the_committed_file_is_what_the_script_would_write(self):
        self.assertEqual(
            TOOLS_DOC.read_text(encoding="utf-8"), self.script.render(self.found),
            "docs/tools.md is out of date. Run: python scripts/write_tools_doc.py")

    def test_the_table_in_the_readme_is_what_the_script_would_write(self):
        self.assertIn(
            self.script.readme_table(self.found), README.read_text(encoding="utf-8"),
            "The table of tools in README.md is out of date. "
            "Run: python scripts/write_tools_doc.py")

    def test_it_has_a_section_for_every_tool_in_the_order_of_the_tool_list(self):
        written = TOOLS_DOC.read_text(encoding="utf-8")
        headings = re.findall(r"^## `(\w+)`$", written, flags=re.MULTILINE)
        self.assertEqual(headings, list(ROLE_TOOLS[server.OWNER]))


if __name__ == "__main__":
    unittest.main()
