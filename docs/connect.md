# Connect the server to an MCP client

How to start the liepa-relate server from an MCP client, such as a desktop
assistant, and what to ask it. [tools.md](tools.md) describes the nine tools,
and [security.md](security.md) the two roles.

The server speaks MCP over stdio. You do not start it yourself and then
connect to it: the client starts the server as a subprocess, from a command
that you put into the client's configuration.

## Before you connect

Run these two commands in the repository root. Both need Python 3.11 or
newer.

```
pip install -r requirements.txt
```

```
python scripts/check_all.py
```

The second command prints one line for each of its five stages, and every
line must begin with `PASS`. The [README](../README.md#verify) shows the
output. The fourth stage, the unit tests, starts the server over stdio the way
a client does: from another folder, with the configuration of this page. When
it passes, the server works on this machine, and what is left is the
configuration of your client.

The store `store/liepa-relate.rl` is committed, so there is nothing to build.

## The command for each role

From the repository root:

```
python -m liepa_relate.server --role public
```

```
python -m liepa_relate.server --role owner
```

The public role has the six tools for an assistant that talks to customers.
The owner role has the same six and three more, which read purchase data.
Without `--role` the server takes the public role.

Started by hand, the server prints nothing and waits for a client on its
standard input. Stop it with Ctrl+C.

A client does not start the server in the repository root. It starts it from
a folder of its own, so the command needs two absolute paths:

| Placeholder | What it is | How to find it |
|---|---|---|
| `<python>` | The Python that has the packages | In the terminal where `pip install` ran: `python -c "import sys; print(sys.executable)"` |
| `<repository>` | The folder of this repository | The folder that holds `README.md` |

The command is `<python> -m liepa_relate.server --role <role>`, run with the
environment variable `PYTHONPATH` set to `<repository>`. That variable tells
Python where the `liepa_relate` package is.

On Windows, in PowerShell, with Python in `C:\Python314` and the repository
in `C:\work\liepa-relate`:

```powershell
$env:PYTHONPATH = "C:\work\liepa-relate"
```

```powershell
C:\Python314\python.exe -m liepa_relate.server --role public
```

```powershell
C:\Python314\python.exe -m liepa_relate.server --role owner
```

Use the full path of `python.exe` also when `python` works in your terminal.
A client may find another Python than your terminal does, and on a machine
with several Pythons only one has the packages.

The project was built and tested on Windows. On Linux and macOS the command
is the same with the paths of that system. That was not tested.

## The configuration of a client

Most clients read their MCP servers from a JSON file with a `mcpServers`
block. This block has one entry for each role, with the Windows paths of the
example above:

```json
{
  "mcpServers": {
    "liepa-relate-public": {
      "command": "C:\\Python314\\python.exe",
      "args": ["-m", "liepa_relate.server", "--role", "public"],
      "env": {"PYTHONPATH": "C:\\work\\liepa-relate"}
    },
    "liepa-relate-owner": {
      "command": "C:\\Python314\\python.exe",
      "args": ["-m", "liepa_relate.server", "--role", "owner"],
      "env": {"PYTHONPATH": "C:\\work\\liepa-relate"}
    }
  }
}
```

- Replace the two paths with yours, in both entries. In JSON a backslash is
  written twice.
- Where the file is, and whether it has other keys around `mcpServers`,
  depends on the client. Its documentation says. Restart the client after
  you changed the file.
- The two entries stand side by side here so that the difference can be seen:
  the public entry gives the assistant six tools, the owner entry nine. The
  six customer tools are the same in both, so for everyday use one entry is
  enough. Give a customer-facing assistant the public entry only.
- To serve another store file, add `"--store"` and its absolute path to
  `args`.
- To record which tools the assistant calls, add `"--call-log"` and the
  absolute path of a file to `args`. The server appends one JSON line to
  that file for every tool call: the time, the role, the tool, the
  arguments, whether the call succeeded, the number of items returned and
  the duration in milliseconds. It never writes a result there. The folder
  must exist: a log that cannot be written stops the server at start.
  Without the option nothing is logged.

The server speaks revision `2026-07-28` of the protocol. It also answers a
client of an older revision, one that opens with the `initialize` handshake.
The unit tests connect both ways, with the client of the MCP SDK for Python
and the two entries above.

## Trying the tools by hand

The MCP Inspector is a tool for calling the tools of a server by hand in a
browser. It needs Node.js. It was not tested for this project, and
[mcp-notes.md](mcp-notes.md) does not confirm its command, so no command for
it is given here.

What was tested is in [tools.md](tools.md): one real call of every tool, with
its arguments and its result.

## Five questions to ask

Once the client shows the server as connected, ask these. Each row names the
tool the assistant should end up calling. On the way it may call another one
first, to find an id.

| Ask | Role | It should end up calling |
|---|---|---|
| Vai jums ir flizu lime, un cik ta maksa? | public | `search_products`, with words such as `fliz lim`. The question is Latvian typed without diacritics: "Do you have tile adhesive, and what does it cost?" |
| The beige 60x60 floor tile is out of stock. What can I take instead? | public | `alternatives`, after `search_products` found the id of the tile |
| I am buying the grey 60x60 floor tile. What else do I need? | public | `goes_with`, after `search_products` found the id of the tile |
| What do I need to tile a bathroom floor of 6 m², and what will it cost? | public | `materials_for_job`, after `list_jobs` found the id of the job |
| Where should I buy 500 cartridges of white sanitary silicone? | owner | `compare_offers`, after `search_products` found the id of the silicone |

In the owner role, two more to try: "Which products depend on a single
supplier?" should end in `single_source_products`, and "Which purchase prices
went up since the previous price lists?" in `price_changes`.

Ask the fifth question in the public role as well. The assistant cannot
answer it there, because that role has no tool that reads purchase prices.

## When it does not work

Look first at what the server wrote to its standard error. A client keeps
that in a log of its MCP servers. Then compare it with the cases below.

Each message below is what the server really wrote. Only the paths are
shortened to `<store>` and `<repository>`.

**The store is missing.** The server stops at once with:

```
liepa-relate: store not found at <store>. Build it with: python -m liepa_relate.loader
```

The store is part of the repository, so either `--store` names a wrong path
or the file was deleted. Get it back with `git restore store/liepa-relate.rl`
in the repository root, or build it again from the files under `data/` with
`python -m liepa_relate.loader`.

**The store is locked, because the loader is running.** While the loader
writes the store, nothing else can open it. A server that is started at that
moment stops with:

```
liepa-relate: the store at <store> cannot be opened read-only (storage locked: \\?\<store>). If the loader is running, start the server again when it has finished.
```

A server that was already running stays up, because it opens the store only
for the length of each call. A call made during the load fails, and the
assistant is told that the catalogue is not available at the moment. Wait
until the loader has finished. Then restart the client in the first case, and
ask again in the second.

**The wrong Python is used.** The server stops with a traceback that ends in
one of these lines:

```
ModuleNotFoundError: No module named 'relate'
```

```
ModuleNotFoundError: No module named 'mcp'
```

The command runs a Python that does not have the packages. Find the right
one as the table above says, write its full path as `command`, and install
the packages with that same Python if needed:
`<python> -m pip install -r requirements.txt`.

**The repository is not found.** The server stops with:

```
<python>: Error while finding module specification for 'liepa_relate.server' (ModuleNotFoundError: No module named 'liepa_relate')
```

`PYTHONPATH` is not set, or it names another folder than the repository.

**The assistant has six tools and you expected nine.** The entry starts the
public role. The three owner tools exist only in a server started with
`--role owner`.

**The `mcp` command.** Do not start the server with `mcp run` or `mcp dev`.
[mcp-notes.md](mcp-notes.md) says why: on a machine with several Pythons the
`mcp` command may belong to another one, with another version of the SDK.
