"""Run the Cypher queries in queries/ by name (Step 2.4).

    from liepa_relate import queries

    rows = queries.run(conn, "compare_offers", {"product_id": "P001", "quantity": 500})

Each file in queries/ answers one question. It starts with a comment that
gives the question, the parameters and the side of the graph it reads:

    // Question: What can replace this product, and is each alternative in stock?
    //
    // Parameters:
    //   $product_id  the product, such as P002
    //
    // Customer query: it reads the public side only.

A query without parameters says `// Parameters: none`. The comment and the
query below it must name the same parameters, and run() takes exactly those.
Relate itself reports a missing parameter but ignores an extra one, so a
misspelt name would otherwise pass unnoticed.

A query is a customer query or an owner query, and its comment has one line
that starts with `Customer query:` or `Owner query:`. An owner query reads
purchase data: suppliers, price lists and offers. A caller that serves
customers passes `sides=(queries.CUSTOMER,)` to run(), and an owner query is
then refused before it reaches Relate:

    queries.side("compare_offers")                       # "owner"
    queries.run(conn, "compare_offers", {...}, sides=(queries.CUSTOMER,))
                                                         # raises SideError

The module does not import relate. It works on any connection that has
`execute(cypher, parameters)`, and never changes the store.

Standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

QUERIES_DIR = Path(__file__).resolve().parent.parent / "queries"
SUFFIX = ".cypher"

NAME = re.compile(r"[a-z][a-z0-9_]*")
COMMENT = "//"
QUESTION = "Question:"
PARAMETERS = "Parameters:"
NO_PARAMETERS = "none"

# The two sides, and the start of the comment line that gives a query's side.
CUSTOMER = "customer"
OWNER = "owner"
SIDE_TITLES = {"Customer query:": CUSTOMER, "Owner query:": OWNER}

# A parameter as the comment lists it, and as the query uses it. In the query
# a $ inside a comment, a string or a quoted name does not start a parameter,
# so TOKEN matches those first and steps over them.
PARAMETER = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")
TOKEN = re.compile(r"""
      //[^\n]*                              # comment to the end of the line
    | /\*.*?\*/                             # block comment
    | '(?:[^'\\]|\\.)*'                     # string in single quotes
    | "(?:[^"\\]|\\.)*"                     # string in double quotes
    | `[^`]*`                               # quoted name
    | \$(?P<parameter>[A-Za-z_][A-Za-z0-9_]*)
    """, re.DOTALL | re.VERBOSE)


class QueryError(ValueError):
    """A query is unknown, its file is not as described above, or it was run
    with other parameters than it takes."""


class SideError(Exception):
    """A query was run by a caller that may not run queries of its side. It
    is not a QueryError, so code that expects a wrong name or a wrong
    parameter does not take it for one of those."""


@dataclass(frozen=True)
class Query:
    name: str                      # the file name without .cypher
    question: str                  # in plain English, from the comment
    parameters: tuple[str, ...]    # in the order of the comment
    side: str                      # CUSTOMER or OWNER, from the comment
    text: str                      # the whole file, as it is sent to Relate


def names() -> tuple[str, ...]:
    """The names of all queries in queries/, in alphabetical order."""
    return tuple(sorted(path.stem for path in QUERIES_DIR.glob(f"*{SUFFIX}")))


def _paragraph(lines: list[str], title: str, name: str) -> list[str]:
    """The lines of the leading comment from the one that starts with the
    title to the next empty one, without the title."""
    for at, line in enumerate(lines):
        if line.startswith(title):
            found = [line[len(title):].strip()]
            for following in lines[at + 1:]:
                if not following:
                    break
                found.append(following)
            return found
    raise QueryError(f"queries/{name}{SUFFIX}: the comment at the top has no line "
                     f"that starts with {title!r}")


@lru_cache(maxsize=None)
def load(name: str) -> Query:
    """Read one query from queries/ and check its leading comment."""
    if not NAME.fullmatch(name):
        raise QueryError(f"{name!r} is not the name of a query")
    path = QUERIES_DIR / f"{name}{SUFFIX}"
    if not path.is_file():
        raise QueryError(f"there is no query {name!r}; queries/ holds {', '.join(names())}")
    text = path.read_text(encoding="utf-8")

    header = []
    for line in text.splitlines():
        if not line.startswith(COMMENT):
            break
        header.append(line[len(COMMENT):].strip())

    question = " ".join(part for part in _paragraph(header, QUESTION, name) if part)
    if not question:
        raise QueryError(f"queries/{name}{SUFFIX}: the question is empty")

    listed = _paragraph(header, PARAMETERS, name)
    if listed[0] == NO_PARAMETERS:
        parameters = ()
    else:
        parameters = tuple(dict.fromkeys(PARAMETER.findall(" ".join(listed))))

    sides = [side for line in header for title, side in SIDE_TITLES.items()
             if line.startswith(title)]
    if len(sides) != 1:
        raise QueryError(
            f"queries/{name}{SUFFIX}: the comment at the top must have one line that "
            f"starts with {' or '.join(repr(title) for title in SIDE_TITLES)}, "
            f"and it has {len(sides)}")

    used = {found.group("parameter") for found in TOKEN.finditer(text)
            if found.group("parameter")}
    if used != set(parameters):
        raise QueryError(
            f"queries/{name}{SUFFIX}: the comment lists the parameters "
            f"{_listed(parameters)}, the query uses {_listed(sorted(used))}")
    return Query(name=name, question=question, parameters=parameters, side=sides[0],
                 text=text)


def side(name: str) -> str:
    """The side of a query: CUSTOMER or OWNER."""
    return load(name).side


def _listed(parameters) -> str:
    return ", ".join(parameters) if parameters else "none"


def run(conn, name: str, parameters: dict | None = None, *,
        sides: tuple[str, ...] | None = None) -> list[dict]:
    """Run one query on a connection and return its rows as plain dicts.

    The parameters must be exactly those the query takes: none missing and
    none extra. The columns of a row keep the order of the query's RETURN.

    `sides` names the sides the caller may read, such as (CUSTOMER,). A query
    of another side raises SideError, and nothing is sent to Relate. Without
    `sides`, every query may be run.
    """
    query = load(name)
    if sides is not None and query.side not in sides:
        raise SideError(f"{name} is an {query.side} query and was not run: this caller "
                        f"may run {' and '.join(sides) or 'no'} queries only")
    parameters = dict(parameters or {})
    missing = [key for key in query.parameters if key not in parameters]
    extra = sorted(set(parameters) - set(query.parameters))
    if missing or extra:
        problems = []
        if missing:
            problems.append(f"missing: {', '.join(missing)}")
        if extra:
            problems.append(f"not a parameter: {', '.join(extra)}")
        raise QueryError(f"{name} takes the parameters {_listed(query.parameters)} "
                         f"({'; '.join(problems)})")
    return [dict(row) for row in conn.execute(query.text, parameters).fetchall()]
