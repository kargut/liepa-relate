"""Smoke test for Relate (Step 2.1).

Run from the repository root:

    python scripts/relate_smoke.py

Opens a store in a temporary single .rl file and tries every Relate feature
the project depends on with a tiny example. Prints the versions, one PASS or
FAIL line per feature, what full-text search does with Latvian words, and
whether the client behaves as the Step 2.1 prompt assumed. The exit status is
1 if any feature failed.

No project data is read. The store and its folder are deleted at the end.

Needs the relate-db package pinned in requirements.txt.
"""

from __future__ import annotations

import datetime
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from decimal import Decimal

import relate

# Reads the node count of a store from a second process, read-only.
CHILD = (
    "import relate, sys\n"
    "conn = relate.connect(sys.argv[1], read_only=True)\n"
    "print(conn.execute('MATCH (n) RETURN count(n) AS n').single()['n'])\n"
    "conn.close()\n"
)

# Names for the full-text checks. Each one is stored on a node of three
# labels, and each label has a full-text index with a different analyzer.
NAMES = ["dēlis", "dēļi", "flīze", "flīzes", "grīdas dēlis 28 mm", "sienas flīzes", "skrūve"]
ANALYZERS = (
    ("FtDefault", "ft_default", None),  # standard-no-stop-words
    ("FtFolding", "ft_folding", "standard-folding"),
    ("FtLatvian", "ft_latvian", "latvian"),
)
SEARCH = (
    "MATCH (n:{label}) "
    "SEARCH n IN (FULLTEXT INDEX {index} FOR $q LIMIT 20) SCORE AS score "
    "RETURN n.name AS name ORDER BY score DESC, name"
)
# Query, and the names it has to find to count as a hit.
PROBES = (
    ("deli", {"dēlis"}),
    ("deli*", {"dēlis"}),
    ("dēl*", {"dēlis"}),
    ("deli~", {"dēlis"}),
    ("flīz", {"flīze", "flīzes"}),
    ("flīz*", {"flīze", "flīzes"}),
    ("fliz*", {"flīze", "flīzes"}),
    ("skrūves", {"skrūve"}),
)


class Store:
    """The temporary store and the one writing connection the checks share."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.conn = relate.connect(path)

    def run(self, statement: str, params: dict | None = None) -> list:
        return self.conn.execute(statement, params).fetchall()

    def one(self, statement: str, params: dict | None = None):
        return self.conn.execute(statement, params).single()

    def reopen(self) -> None:
        self.conn = relate.connect(self.path)


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def error_of(function) -> BaseException | None:
    """The relate error a call raises, or None when it succeeds."""
    try:
        function()
    except relate.Error as error:
        return error
    return None


def plan_operators(plan: dict) -> list[str]:
    return [plan["operator"]] + [name for child in plan["children"] for name in plan_operators(child)]


# --- Features the project needs -------------------------------------------


def check_create_merge(s: Store) -> str:
    s.run("CREATE (:Supplier {id: $id, name: $name})", {"id": "S1", "name": "old name"})
    merge = (
        "MERGE (x:Supplier {id: $id}) "
        "ON CREATE SET x.name = $name, x.created = true "
        "ON MATCH SET x.name = $name "
        "RETURN x.created AS created"
    )
    matched = s.one(merge, {"id": "S1", "name": "Demo Factory One"})
    created = s.one(merge, {"id": "S2", "name": "Demo Factory Two"})
    rows = s.run("MATCH (x:Supplier) RETURN x.id AS id, x.name AS name ORDER BY id")
    expect(matched["created"] is None and created["created"] is True, "ON CREATE / ON MATCH ran on the wrong row")
    expect([r["name"] for r in rows] == ["Demo Factory One", "Demo Factory Two"], f"unexpected nodes: {rows}")
    return "2 nodes; MERGE matched one and created one"


def check_unwind(s: Store) -> str:
    rows = [
        {"id": "P001", "name_lv": "dēlis", "retail_price": 4.95},
        {"id": "P002", "name_lv": "flīze", "retail_price": 18.9},
        {"id": "P003", "name_lv": "skrūve", "retail_price": 0.12},
    ]
    n = s.one(
        "UNWIND $rows AS row "
        "MERGE (p:Product {id: row.id}) "
        "SET p.name_lv = row.name_lv, p.retail_price = row.retail_price "
        "RETURN count(p) AS n",
        {"rows": rows},
    )["n"]
    stored = s.one("MATCH (p:Product {id: 'P002'}) RETURN p.name_lv AS name, p.retail_price AS price")
    expect(n == 3, f"expected 3 rows, got {n}")
    expect(stored["name"] == "flīze" and stored["price"] == 18.9, f"row not stored as sent: {stored}")
    return "3 maps in, 3 nodes merged by one statement"


def check_unique(s: Store) -> str:
    s.run("CREATE CONSTRAINT product_id IF NOT EXISTS FOR (p:Product) REQUIRE p.id IS UNIQUE")
    error = error_of(lambda: s.run("CREATE (:Product {id: $id})", {"id": "P001"}))
    n = s.one("MATCH (p:Product {id: 'P001'}) RETURN count(p) AS n")["n"]
    expect(isinstance(error, relate.IntegrityError), f"a duplicate id was not refused: {error!r}")
    expect(n == 1, f"expected one P001, found {n}")
    return "a duplicate id raises IntegrityError"


def check_index(s: Store) -> str:
    s.run("CREATE INDEX offer_item_code IF NOT EXISTS FOR (o:Offer) ON (o.item_code)")
    s.run("UNWIND $codes AS code CREATE (:Offer {item_code: code})", {"codes": ["FT-100", "FT-200"]})
    listed = s.run("SHOW INDEXES YIELD name, type, state WHERE name = 'offer_item_code' RETURN type, state")
    plan = s.conn.execute("EXPLAIN MATCH (o:Offer {item_code: $code}) RETURN o", {"code": "FT-100"}).consume().plan
    operators = plan_operators(plan["root"])
    expect(listed == [{"type": "RANGE", "state": "ONLINE"}], f"index not listed as an online range index: {listed}")
    expect("NodeIndexSeek" in operators, f"the lookup does not use the index: {operators}")
    return "range index is ONLINE and the plan uses NodeIndexSeek"


def check_relationship_properties(s: Store) -> str:
    s.run("CREATE (:Job {id: 'J01'})")
    s.run(
        "MATCH (j:Job {id: $job}), (p:Product {id: $product}) "
        "MERGE (j)-[n:NEEDS]->(p) "
        "SET n.quantity = $quantity, n.note = $note",
        {"job": "J01", "product": "P002", "quantity": 1.1, "note": "10 % rezerve"},
    )
    row = s.one("MATCH (:Job {id: 'J01'})-[n:NEEDS]->(p:Product) RETURN p.id AS id, n.quantity AS quantity, n.note AS note")
    expect(dict(row) == {"id": "P002", "quantity": 1.1, "note": "10 % rezerve"}, f"unexpected relationship: {row}")
    return "a float and a string read back from NEEDS"


def check_same_label(s: Store) -> str:
    s.run(
        "CREATE (c1:Category {id: 'C01'}), (c2:Category {id: 'C02'}), (c3:Category {id: 'C03'}), "
        "(c2)-[:PART_OF]->(c1), (c3)-[:PART_OF]->(c2)"
    )
    s.run(
        "CREATE (new:PriceList {id: 'PL-S1-2026-09'})-[:REPLACES]->(:PriceList {id: 'PL-S1-2026-06'})"
    )
    s.run(
        "MATCH (a:Product {id: 'P001'}), (b:Product {id: 'P002'}) "
        "MERGE (a)-[r:ALTERNATIVE_TO]->(b) SET r.note = 'smoke'"
    )
    counts = s.one(
        "MATCH (:Category)-[p:PART_OF]->(:Category) WITH count(p) AS part_of "
        "MATCH (:PriceList)-[r:REPLACES]->(:PriceList) WITH part_of, count(r) AS replaces "
        "MATCH (:Product)-[a:ALTERNATIVE_TO]->(:Product) RETURN part_of, replaces, count(a) AS alternative_to"
    )
    expect(dict(counts) == {"part_of": 2, "replaces": 1, "alternative_to": 1}, f"unexpected counts: {counts}")
    return "PART_OF, REPLACES and ALTERNATIVE_TO between nodes of one label"


def check_either_direction(s: Store) -> str:
    query = "MATCH (a:Product {id: $id})-[:ALTERNATIVE_TO]-(b:Product) RETURN b.id AS id"
    from_start = [r["id"] for r in s.run(query, {"id": "P001"})]
    from_end = [r["id"] for r in s.run(query, {"id": "P002"})]
    expect(from_start == ["P002"] and from_end == ["P001"], f"got {from_start} and {from_end}")
    return "-[:ALTERNATIVE_TO]- finds the other product from both ends"


def check_variable_length(s: Store) -> str:
    up = s.run(
        "MATCH path = (c:Category {id: $id})-[:PART_OF*1..5]->(a:Category) "
        "RETURN a.id AS id, length(path) AS depth ORDER BY depth",
        {"id": "C03"},
    )
    with_self = s.run(
        "MATCH (c:Category {id: $id})-[:PART_OF*0..5]->(a:Category) RETURN a.id AS id ORDER BY id", {"id": "C03"}
    )
    expect([dict(r) for r in up] == [{"id": "C02", "depth": 1}, {"id": "C01", "depth": 2}], f"unexpected path: {up}")
    expect([r["id"] for r in with_self] == ["C01", "C02", "C03"], f"*0.. did not include the start: {with_self}")
    return "*1..5 walks C03 -> C02 -> C01; *0..5 includes the start"


def check_dates(s: Store) -> str:
    s.run(
        "MATCH (l:PriceList {id: 'PL-S1-2026-09'}) SET l.valid_from = $day", {"day": datetime.date(2026, 9, 1)}
    )
    s.run("MATCH (l:PriceList {id: 'PL-S1-2026-06'}) SET l.valid_from = date($text)", {"text": "2026-06-01"})
    newest = s.one(
        "MATCH (l:PriceList) RETURN l.id AS id, l.valid_from AS day, valueType(l.valid_from) AS type "
        "ORDER BY l.valid_from DESC LIMIT 1"
    )
    since = s.run(
        "MATCH (l:PriceList) WHERE l.valid_from > $since RETURN l.id AS id", {"since": datetime.date(2026, 7, 1)}
    )
    expect(newest["id"] == "PL-S1-2026-09" and newest["type"] == "DATE NOT NULL", f"unexpected newest list: {newest}")
    expect(type(newest["day"]) is datetime.date and newest["day"] == datetime.date(2026, 9, 1), f"got {newest['day']!r}")
    expect([r["id"] for r in since] == ["PL-S1-2026-09"], f"date comparison is wrong: {since}")
    return "stored as DATE, returned as datetime.date, compared and sorted"


def check_arithmetic(s: Store) -> str:
    row = s.one(
        "RETURN 7 / 2 AS int_division, 7 / 2.0 AS float_division, 3 * 1.5 AS mixed, "
        "round(2.4 * 0.92 * 1.12, 2) AS landed, round(2.5) AS half, "
        "ceil(6.0 / 1.44) AS boxes, toInteger(ceil(6.0 / 1.44)) AS whole_boxes"
    )
    expected = {
        "int_division": 3, "float_division": 3.5, "mixed": 4.5,
        "landed": 2.47, "half": 3.0, "boxes": 5.0, "whole_boxes": 5,
    }
    expect(dict(row) == expected, f"unexpected results: {dict(row)}")
    expect(type(row["int_division"]) is int and type(row["boxes"]) is float and type(row["whole_boxes"]) is int,
           "unexpected Python types")
    return "7 / 2 = 3; round(x, 2) and ceil give floats; toInteger(ceil(x)) gives an int"


def check_aggregates(s: Store) -> str:
    row = s.one(
        "MATCH (p:Product) WITH p ORDER BY p.id "
        "RETURN count(p) AS n, min(p.retail_price) AS cheapest, collect(p.id) AS ids"
    )
    top = s.run("MATCH (p:Product) RETURN p.id AS id ORDER BY p.retail_price DESC LIMIT 2")
    expect(dict(row) == {"n": 3, "cheapest": 0.12, "ids": ["P001", "P002", "P003"]}, f"unexpected aggregates: {row}")
    expect([r["id"] for r in top] == ["P002", "P001"], f"ORDER BY ... LIMIT is wrong: {top}")
    return "count, min and collect over 3 products; ORDER BY ... DESC LIMIT 2"


def search(s: Store, label: str, index: str, query: str) -> list[str]:
    statement = SEARCH.format(label=label, index=index)
    return [row["name"] for row in s.run(statement, {"q": query})]


def check_fulltext(s: Store) -> str:
    for label, index, analyzer in ANALYZERS:
        s.run(f"UNWIND $names AS name CREATE (:{label} {{name: name}})", {"names": NAMES})
        options = f" OPTIONS {{indexConfig: {{`fulltext.analyzer`: '{analyzer}'}}}}" if analyzer else ""
        s.run(f"CREATE FULLTEXT INDEX {index} IF NOT EXISTS FOR (n:{label}) ON EACH [n.name]{options}")
    for label, index, _ in ANALYZERS:
        found = search(s, label, index, "dēlis")
        expect(found == ["dēlis", "grīdas dēlis 28 mm"], f"{index}: 'dēlis' found {found}")
    return "CREATE FULLTEXT INDEX and SEARCH find the exact word 'dēlis'"


def check_read_only(s: Store) -> str:
    """Leaves the store open for writing again."""
    expected = s.one("MATCH (n) RETURN count(n) AS n")["n"]
    s.conn.close()
    first = relate.connect(s.path, read_only=True)
    second = relate.connect(s.path, read_only=True)
    try:
        counts = [c.execute("MATCH (n) RETURN count(n) AS n").single()["n"] for c in (first, second)]
        child = subprocess.run([sys.executable, "-c", CHILD, s.path], capture_output=True, text=True)
        refused = error_of(lambda: first.execute("CREATE (:Nothing)"))
    finally:
        first.close()
        second.close()
    s.reopen()
    expect(counts == [expected, expected], f"expected {expected} nodes twice, got {counts}")
    expect(child.returncode == 0 and child.stdout.strip() == str(expected), f"second process: {child.stderr.strip()}")
    expect(isinstance(refused, relate.OperationalError), f"a write on a read-only connection was not refused: {refused!r}")
    return "two connections and a second process read the closed store; a write is refused"


def check_transaction(s: Store) -> str:
    s.conn.autocommit = False
    try:
        s.run("CREATE (:Batch {id: 1})")
        s.run("CREATE (:Batch {id: 2})")
        bookmark = s.conn.commit()
        committed = s.one("MATCH (b:Batch) RETURN count(b) AS n")["n"]
        s.conn.rollback()

        # A statement that fails inside a transaction: nothing of it is kept.
        s.run("CREATE (:Batch {id: 3})")
        failed = error_of(lambda: s.run("CREATE (:Product {id: 'P001'})"))
        blocked = error_of(s.conn.commit)
        s.conn.rollback()
        after = s.one("MATCH (b:Batch) RETURN count(b) AS n")["n"]
        s.conn.rollback()
    finally:
        s.conn.autocommit = True
    expect(str(bookmark).startswith("relate:") and committed == 2, f"commit kept {committed} nodes, bookmark {bookmark}")
    expect(isinstance(failed, relate.IntegrityError), f"the duplicate was not refused: {failed!r}")
    expect(blocked is not None and after == 2, f"a failed transaction kept data: {after} nodes")
    return "commit keeps both statements; after a failed statement only rollback works"


FEATURES = (
    ("CREATE and MERGE with parameters", check_create_merge),
    ("UNWIND $rows AS row with a list of maps", check_unwind),
    ("Uniqueness constraint on a property", check_unique),
    ("Index on a property", check_index),
    ("Properties on relationships", check_relationship_properties),
    ("A relationship from a label to the same label", check_same_label),
    ("Matching a relationship in either direction", check_either_direction),
    ("Variable-length path", check_variable_length),
    ("Date values", check_dates),
    ("Float and integer arithmetic, round, ceil", check_arithmetic),
    ("ORDER BY, LIMIT, count, min, collect", check_aggregates),
    ("Full-text index and search, with Latvian text", check_fulltext),
    ("Opening the same file read-only from a second connection", check_read_only),
    ("Explicit transaction with commit", check_transaction),
)


# --- Reports, not counted as PASS or FAIL ----------------------------------


def print_latvian_probes(s: Store) -> None:
    """What each analyzer finds for the Latvian searches the project needs."""
    print("Full-text search with Latvian words (yes = every wanted name was found)")
    header = f"  {'query':<9} {'wanted':<16}" + "".join(f" {a or 'default':<17}" for _, _, a in ANALYZERS)
    print(header)
    for query, wanted in PROBES:
        cells = []
        for label, index, _ in ANALYZERS:
            try:
                cells.append("yes" if wanted <= set(search(s, label, index, query)) else "no")
            except relate.Error as error:
                cells.append(f"error {error.gql_status}")
        print(f"  {query:<9} {', '.join(sorted(wanted)):<16}" + "".join(f" {cell:<17}" for cell in cells))


def print_client_behaviour(s: Store, folder: str) -> None:
    """The points the Step 2.1 prompt lists under "What is already known"."""
    print("Client behaviour assumed by the Step 2.1 prompt")

    def report(point: str, holds: bool, detail: str) -> None:
        print(f"  {'as assumed' if holds else 'DIFFERENT':<10}  {point}: {detail}")

    opened = []
    for target in (":memory:", os.path.join(folder, "directory_store"), os.path.join(folder, "second.rl")):
        conn = relate.connect(target)
        opened.append(conn.execute("RETURN 1 AS ok").single()["ok"] == 1)
        conn.close()
    report("connect(path)", all(opened), '":memory:", a directory and a .rl file all open')

    missing = error_of(lambda: s.run("RETURN $absent AS x", {"present": 1}))
    report("a missing parameter fails", isinstance(missing, relate.ProgrammingError),
           f"{type(missing).__name__} {getattr(missing, 'kind', '')}")

    decimal = error_of(lambda: s.run("RETURN $price AS x", {"price": Decimal("4.95")}))
    print(f"  {'note':<10}  a decimal.Decimal parameter: "
          + ("refused, pass a float" if decimal is not None else "accepted"))

    report("auto-commit is the default", s.conn.autocommit is True, f"conn.autocommit is {s.conn.autocommit}")

    writer = error_of(lambda: relate.connect(s.path))
    report("one writer at a time", isinstance(writer, relate.OperationalError),
           "a second writing open is refused" if writer else "a second writing open succeeded")

    reader = error_of(lambda: relate.connect(s.path, read_only=True))
    child = subprocess.run([sys.executable, "-c", CHILD, s.path], capture_output=True, text=True)
    refused = reader is not None and child.returncode != 0
    report("read-only opens are not limited", not refused,
           "a .rl file refuses a read-only open while a writer holds it, in this process and in a second one"
           if refused else "a read-only open works beside the writer")

    s.conn.close()
    held = relate.connect(s.path, read_only=True)
    blocked = error_of(lambda: relate.connect(s.path))
    held.close()
    s.reopen()
    print(f"  {'note':<10}  a writer beside a read-only connection: "
          + ("refused while the reader is open" if blocked is not None else "allowed"))

    seen = []
    thread = threading.Thread(target=lambda: seen.append(error_of(lambda: s.run("RETURN 1 AS x"))))
    thread.start()
    thread.join()
    report("a connection belongs to its thread", isinstance(seen[0], relate.ProgrammingError),
           f"another thread gets {type(seen[0]).__name__} {getattr(seen[0], 'kind', '')}")


def engine_version(s: Store) -> str:
    for row in s.run("CALL dbms.components() YIELD name, versions RETURN name, versions"):
        if row["name"] == "Relate":
            return row["versions"][0]
    return "unknown"


def main() -> int:
    # Latvian names in a message must not stop the script on a console that
    # cannot show them.
    sys.stdout.reconfigure(errors="backslashreplace")

    folder = tempfile.mkdtemp(prefix="relate_smoke_")
    store = None
    results = []
    try:
        store = Store(os.path.join(folder, "smoke.rl"))
        print(f"relate-db {relate.__version__}, engine {engine_version(store)}, "
              f"Python {sys.version.split()[0]} on {sys.platform}")
        print()

        print("Features")
        for title, check in FEATURES:
            try:
                detail = check(store)
                results.append(True)
                print(f"  PASS  {title}: {detail}")
            except Exception as error:  # a failed check must not stop the others
                results.append(False)
                print(f"  FAIL  {title}: {type(error).__name__}: {error}")
        print()

        for section in (print_latvian_probes, lambda s: print_client_behaviour(s, folder)):
            try:
                section(store)
            except Exception as error:
                print(f"  This section stops here: {type(error).__name__}: {error}")
            print()
    finally:
        if store is not None and not store.conn.closed:
            store.conn.close()
        shutil.rmtree(folder)

    failed = results.count(False)
    if failed:
        print(f"Result: {failed} of {len(results)} features FAILED")
        return 1
    print(f"Result: all {len(results)} features passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
