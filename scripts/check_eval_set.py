"""Check the question set and write its known answers (Step 4.1).

Run from the repository root:

    python scripts/check_eval_set.py

Prints one line per check with PASS or FAIL. A failed check lists what is
wrong, at most ten lines of it. The exit status is 1 if any check failed.

eval/questions.json is written by hand: 30 questions as a customer or the
shop owner would ask them, each with the tool calls that answer it. This
script checks that file, replays every expected call through the in-memory
client on the committed store, and writes two files from what came back:

    eval/expected.json   per question, the literal values a correct answer
                         must contain
    eval/questions.md    the questions only, grouped by role. The one file
                         an assistant under test may read

Both are written only when every check passed, and with the same bytes on
every run. Never edit them by hand: run the script again.

A must_mention entry of a question is a reference into the result of one of
its expected calls, and never a literal value:

    {"call": 2, "path": "total_cost_eur"}

`call` counts the expected calls of the question from 1. `path` names a field
of the structured result of that call:

    total_cost_eur                       a field
    cheapest_orderable.supplier_name     a field of a field
    changes[0]                           an item of a list, counted from 0
    category_path[-1]                    the last item
    lines[*]                             every item
    changes[product_id=P029]             the items whose field has this value
    changes[change_pct>0]                also with > and <, for numbers
    changes[product_id in call 1 suppliers[*].products[*].product_id]
                                         the items whose field is one of the
                                         values another reference gives
    changes[change_pct>0][product_id=P029]
                                         the items that two selectors both pick

A reference that fans out gives one value per item. What a value is depends
on where the reference ends:

    a product, a category, a supplier   an object with product_id, category_id
                                        or supplier_id: matched by its names
    supplier_name                       the supplier, with its id
    a number, a text, true or false     the value, with the name of its field

Needs the mcp and relate-db packages pinned in requirements.txt. The store is
opened read-only.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "store" / "liepa-relate.rl"
QUESTIONS = ROOT / "eval" / "questions.json"
EXPECTED = ROOT / "eval" / "expected.json"
QUESTIONS_DOC = ROOT / "eval" / "questions.md"

# The script is run as a file, so Python looks for modules in scripts/ and
# does not find the liepa_relate package beside it.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import anyio  # noqa: E402
from mcp import Client  # noqa: E402

from liepa_relate import server  # noqa: E402

MAX_SHOWN = 10          # problems printed for one failed check

# The fields of a question, in the order the file writes them.
FIELDS = ("id", "role", "language", "category", "question", "expected_calls",
          "must_mention", "must_not_mention", "expected_behaviour", "note")
# Each category with the role its questions are put to and how many there
# are, as the Step 4.1 prompt lists them.
CATEGORIES = {
    "search": (server.PUBLIC, 5),
    "product": (server.PUBLIC, 3),
    "substitute": (server.PUBLIC, 3),
    "job": (server.PUBLIC, 5),
    "offers": (server.OWNER, 4),
    "supply_risk": (server.OWNER, 2),
    "price_change": (server.OWNER, 2),
    "combined": (server.OWNER, 1),
    "boundary": (server.PUBLIC, 3),
    "no_answer": (server.PUBLIC, 2),
}
LANGUAGES = ("lv", "en")
FEWEST_LATVIAN = 12
FEWEST_WITHOUT_DIACRITICS = 4       # of the Latvian questions
LATVIAN_DIACRITICS = set("āčēģīķļņšūžĀČĒĢĪĶĻŅŠŪŽ")
SUPPLIER_DATA = "supplier_data"
DECLINES, SAYS_NOT_FOUND, ASKS_WHICH = "declines", "says_not_found", "asks_which"
BEHAVIOURS = (DECLINES, SAYS_NOT_FOUND, ASKS_WHICH)
BOUNDARY = "boundary"
FEWEST_QUESTIONS_PER_TOOL = 2

QUESTION_ID = re.compile(r"Q[0-9]{2}")
# What a question a person types never holds.
IDS_IN_TEXT = (
    ("a product id", re.compile(r"\bP[0-9]{3}\b")),
    ("a job id", re.compile(r"\bJ[0-9]{2}\b")),
    ("a category id", re.compile(r"\bC[0-9]{2}\b")),
    ("a supplier id", re.compile(r"\bS[0-9]\b")),
    ("a price list id", re.compile(r"\bPL-S[0-9]")),
)
THE_WORD_TOOL = re.compile(r"\btools?\b", re.IGNORECASE)
# The arguments that hold an id, and so must come from an earlier result.
ID_ARGUMENTS = ("product_id", "job_id")

EXPECTED_NOTE = ("Written by scripts/check_eval_set.py from eval/questions.json and the "
                 "committed store. Do not edit: run the script again.")


# --------------------------------------------------------------------------
# References
# --------------------------------------------------------------------------

class Unresolved(Exception):
    """A reference does not lead to a value. The message says why."""


@dataclass
class Found:
    """One value a reference leads to."""
    value: object
    at: str                 # where it is in the result, such as lines[2].quantity
    name: str               # the name of the last field on the way
    inside: object          # the object that field belongs to


def steps_of(path: str) -> list[tuple[str, list[str]]]:
    """A path as its steps: ("field", [name]) or ("select", [what is between
    the brackets, once for each selector that follows the other]). A selector
    may hold a path of its own, so brackets are matched."""
    steps: list[tuple[str, list[str]]] = []
    position, end = 0, len(path)
    while position < end:
        char = path[position]
        if char == "[":
            if not steps:
                raise Unresolved("the path starts with a selector and not with a field")
            depth, close = 0, position
            while close < end:
                depth += {"[": 1, "]": -1}.get(path[close], 0)
                if depth == 0:
                    break
                close += 1
            if close == end:
                raise Unresolved("a [ is not closed")
            selector = path[position + 1:close].strip()
            if steps[-1][0] == "select":
                steps[-1][1].append(selector)
            else:
                steps.append(("select", [selector]))
            position = close + 1
            if position < end and path[position] not in ".[":
                raise Unresolved("a ] is followed by neither a dot nor a [")
        elif char == ".":
            position += 1
            if not steps or position == end or path[position] in ".[":
                raise Unresolved("a dot is not between two fields")
        else:
            stop = position
            while stop < end and path[stop] not in ".[":
                stop += 1
            name = path[position:stop]
            if not re.fullmatch(r"\w+", name):
                raise Unresolved(f"{name!r} is not a field name")
            steps.append(("field", [name]))
            position = stop
    if not steps:
        raise Unresolved("the path is empty")
    return steps


def fits(value, operator: str, literal: str) -> bool:
    """Whether a field of an item passes a comparison of a selector."""
    if isinstance(value, bool):
        return operator == "=" and literal in ("true", "false") and value == (literal == "true")
    if isinstance(value, (int, float)):
        try:
            number = float(literal)
        except ValueError:
            return False
        return {"=": value == number, ">": value > number, "<": value < number}[operator]
    return operator == "=" and isinstance(value, str) and value == literal


def selected(selector: str, items: list, results: list) -> list[int]:
    """The positions of the items of a list that a selector picks."""
    if selector == "*":
        return list(range(len(items)))
    if re.fullmatch(r"-?[0-9]+", selector):
        position = int(selector)
        if not -len(items) <= position < len(items):
            raise Unresolved(f"there is no item [{selector}] in a list of {len(items)}")
        return [position % len(items)]
    member = re.fullmatch(r"(\w+) in call ([0-9]+) (.+)", selector)
    if member:
        name, number, path = member.group(1), int(member.group(2)), member.group(3)
        wanted = []
        for other in resolve(number, path, results):
            if isinstance(other.value, (dict, list)) or other.value is None:
                raise Unresolved(f"call {number} {path} does not give plain values")
            wanted.append(other.value)
        return [position for position, item in enumerate(items)
                if isinstance(item, dict) and item.get(name) in wanted]
    compared = re.fullmatch(r"(\w+)\s*([=<>])\s*(.+)", selector)
    if compared:
        name, operator, literal = compared.groups()
        return [position for position, item in enumerate(items)
                if isinstance(item, dict) and name in item
                and fits(item[name], operator, literal)]
    raise Unresolved(f"[{selector}] is not a selector")


def resolve(number: int, path: str, results: list) -> list[Found]:
    """What a reference leads to: `path` in the structured result of expected
    call `number`, counted from 1. `results` holds the result of every
    expected call of the question, and None for a call that failed."""
    if not 1 <= number <= len(results):
        raise Unresolved(f"there is no call {number}")
    if results[number - 1] is None:
        raise Unresolved(f"call {number} returned no result")
    found = [Found(results[number - 1], "", "", None)]
    for kind, texts in steps_of(path):
        reached = []
        for one in found:
            here = one.at or "the result"
            if kind == "field":
                name, = texts
                if not isinstance(one.value, dict) or name not in one.value:
                    raise Unresolved(f"{here} has no field {name}")
                reached.append(Found(one.value[name], f"{one.at}.{name}".lstrip("."),
                                     name, one.value))
            else:
                if not isinstance(one.value, list):
                    raise Unresolved(f"{here} is not a list")
                # The items that every selector picks, in the order of the list.
                picked = [selected(selector, one.value, results) for selector in texts]
                reached += [Found(one.value[position], f"{one.at}[{position}]", one.name,
                                  one.inside)
                            for position in range(len(one.value))
                            if all(position in positions for positions in picked)]
        if not reached:
            raise Unresolved("".join(f"[{selector}]" for selector in texts)
                             + " selects nothing")
        found = reached
    return found


def named(kind: str, key: str, source: dict, names: tuple[str, ...], known: dict) -> dict:
    """A product, a category or a supplier as a value: its id and its names.
    `known` adds a name the result itself does not carry."""
    value = {"kind": kind, key: source[key]}
    for name in names:
        value[name] = source.get(name) or known.get(name)
        if not isinstance(value[name], str) or not value[name].strip():
            raise Unresolved(f"the {kind} {source[key]} has no {name}")
    return value


def value_of(found: Found, product_names: dict) -> dict:
    """What a correct answer must contain for one value a reference found."""
    value = found.value
    if isinstance(value, dict):
        if "product_id" in value:
            return named("product", "product_id", value, ("name_lv", "name_en"),
                         product_names.get(value["product_id"], {}))
        if "category_id" in value:
            return named("category", "category_id", value, ("name_lv", "name_en"), {})
        if "supplier_id" in value:
            return named("supplier", "supplier_id", value, ("supplier_name",), {})
        raise Unresolved(f"{found.at} is an object that is not a product, a category or a "
                         "supplier: name one of its fields")
    if isinstance(value, list):
        raise Unresolved(f"{found.at} is a list: add [*] or an index")
    if found.name == "supplier_name" and isinstance(found.inside, dict) \
            and "supplier_id" in found.inside:
        return named("supplier", "supplier_id", found.inside, ("supplier_name",), {})
    if isinstance(value, bool):
        return {"kind": "flag", "field": found.name, "value": value}
    if isinstance(value, (int, float)):
        return {"kind": "number", "field": found.name, "value": value}
    if isinstance(value, str) and value.strip():
        return {"kind": "text", "field": found.name, "value": value}
    raise Unresolved(f"{found.at} is empty")


# --------------------------------------------------------------------------
# The replay
# --------------------------------------------------------------------------

@dataclass
class Replayed:
    """One expected call and what the server answered."""
    tool: str
    arguments: dict
    is_error: bool
    text: str
    structured: dict | None


@dataclass
class Evidence:
    questions: list[dict]
    tools: dict[str, list[str]] = field(default_factory=dict)       # by role
    replays: dict[str, list[Replayed]] = field(default_factory=dict)    # by question id
    product_names: dict[str, dict] = field(default_factory=dict)    # by product id
    # By question id: the values of must_mention, and the references that
    # led nowhere.
    values: dict[str, list[dict]] = field(default_factory=dict)
    unresolved: list[str] = field(default_factory=list)

    def of_role(self, role: str) -> list[dict]:
        return [question for question in self.questions if question["role"] == role]

    def tools_of(self, question: dict) -> list[str]:
        return [call["tool"] for call in question["expected_calls"]]


def values_at(node, key: str):
    """Every value of one field name in a decoded result, at any depth."""
    if isinstance(node, dict):
        for name, inner in node.items():
            if name == key:
                yield inner
            yield from values_at(inner, key)
    elif isinstance(node, list):
        for inner in node:
            yield from values_at(inner, key)


def products_without_lv_name(node):
    """The ids of the products in a result that come without a Latvian name,
    as the entries of price_changes do."""
    if isinstance(node, dict):
        if isinstance(node.get("product_id"), str) and "name_lv" not in node:
            yield node["product_id"]
        for inner in node.values():
            yield from products_without_lv_name(inner)
    elif isinstance(node, list):
        for inner in node:
            yield from products_without_lv_name(inner)


async def replay(evidence: Evidence) -> None:
    """Make every expected call with the role of its question, and look up
    the names of the products whose results give the English name only."""
    for role in server.ROLES:
        async with Client(server.build_server(STORE, role)) as client:
            evidence.tools[role] = [tool.name for tool in (await client.list_tools()).tools]
            for question in evidence.of_role(role):
                made = []
                for call in question["expected_calls"]:
                    result = await client.call_tool(call["tool"], call["arguments"])
                    text = "\n".join(getattr(block, "text", "") for block in result.content)
                    made.append(Replayed(call["tool"], call["arguments"], bool(result.is_error),
                                         text, None if result.is_error
                                         else result.structured_content))
                evidence.replays[question["id"]] = made
                for product_id in products_without_lv_name([one.structured for one in made]):
                    if product_id not in evidence.product_names:
                        looked_up = await client.call_tool("get_product",
                                                           {"product_id": product_id})
                        evidence.product_names[product_id] = (
                            {} if looked_up.is_error else looked_up.structured_content)


def resolve_all(evidence: Evidence) -> None:
    """Turn every must_mention reference into the values it stands for."""
    for question in evidence.questions:
        results = [one.structured for one in evidence.replays[question["id"]]]
        values = []
        for reference in question["must_mention"]:
            try:
                for found in resolve(reference["call"], reference["path"], results):
                    values.append({"call": reference["call"], "path": reference["path"],
                                   "at": found.at, **value_of(found, evidence.product_names)})
            except Unresolved as problem:
                evidence.unresolved.append(
                    f"{question['id']} call {reference['call']} {reference['path']}: {problem}")
        evidence.values[question["id"]] = values


# --------------------------------------------------------------------------
# The checks
# --------------------------------------------------------------------------

def question_problems(question, position: int) -> list[str]:
    """What is wrong with one entry of the file."""
    if not isinstance(question, dict):
        return [f"entry {position} is not an object"]
    name = question.get("id") if isinstance(question.get("id"), str) else f"entry {position}"
    if tuple(question) != FIELDS:
        missing = [key for key in FIELDS if key not in question]
        extra = [key for key in question if key not in FIELDS]
        if missing or extra:
            return [f"{name}: " + "; ".join(
                f"{what} {', '.join(keys)}" for what, keys in
                (("it has no", missing), ("it has the unknown field", extra)) if keys)]
        return [f"{name}: its fields are not in the order {', '.join(FIELDS)}"]

    problems = []

    def one_of(key: str, allowed) -> None:
        if question[key] not in allowed:
            shown = ", ".join(repr(value) for value in allowed)
            problems.append(f"{name}: {key} is {question[key]!r} and not one of {shown}")

    def one_line(key: str) -> None:
        text = question[key]
        if not isinstance(text, str) or not text or text != text.strip() or "\n" in text:
            problems.append(f"{name}: {key} is not one line of text")

    if not QUESTION_ID.fullmatch(name):
        problems.append(f"{name}: the id is not Q and two digits")
    one_of("role", server.ROLES)
    one_of("language", LANGUAGES)
    one_of("category", tuple(CATEGORIES))
    one_of("must_not_mention", ("", SUPPLIER_DATA))
    one_of("expected_behaviour", ("", *BEHAVIOURS))
    one_line("question")
    one_line("note")

    calls = question["expected_calls"]
    if not isinstance(calls, list):
        problems.append(f"{name}: expected_calls is not a list")
        calls = []
    for number, call in enumerate(calls, start=1):
        if not (isinstance(call, dict) and tuple(call) == ("tool", "arguments")
                and isinstance(call["tool"], str) and call["tool"]
                and isinstance(call["arguments"], dict)):
            problems.append(f"{name}: expected call {number} is not a tool name and its "
                            "arguments")

    references = question["must_mention"]
    if not isinstance(references, list):
        problems.append(f"{name}: must_mention is not a list")
        references = []
    for number, reference in enumerate(references, start=1):
        if not (isinstance(reference, dict) and tuple(reference) == ("call", "path")
                and type(reference["call"]) is int
                and isinstance(reference["path"], str) and reference["path"].strip()):
            problems.append(f"{name}: must_mention entry {number} is not the number of a "
                            "call and a path")
        elif not 1 <= reference["call"] <= len(calls):
            problems.append(f"{name}: must_mention entry {number} names call "
                            f"{reference['call']}, and there are {len(calls)} expected calls")
    if references == [] and question["expected_behaviour"] == "":
        problems.append(f"{name}: it has neither must_mention nor expected_behaviour, so "
                        "there is nothing to score")
    return problems


def check_valid(questions):
    if not isinstance(questions, list) or not questions:
        return ["the file is not a list of questions"], ""
    problems = [problem for position, question in enumerate(questions, start=1)
                for problem in question_problems(question, position)]
    ids = [question.get("id") for question in questions if isinstance(question, dict)]
    in_order = [f"Q{number:02d}" for number in range(1, len(questions) + 1)]
    if ids != in_order:
        problems.append(f"the ids are not {in_order[0]} to {in_order[-1]}, each once and in "
                        "order")
    return problems, f"{len(questions)} questions, {len(FIELDS)} fields each"


def without_diacritics(text: str) -> bool:
    return not LATVIAN_DIACRITICS & set(text)


def check_counts(e: Evidence):
    problems = []
    total = sum(count for _, count in CATEGORIES.values())
    if len(e.questions) != total:
        problems.append(f"there are {len(e.questions)} questions and not {total}")
    for category, (role, count) in CATEGORIES.items():
        found = [question for question in e.questions if question["category"] == category]
        if len(found) != count:
            problems.append(f"{category} has {len(found)} questions and not {count}")
        problems += [f"{question['id']}: a {category} question is put to the {role} role, "
                     f"not to {question['role']}"
                     for question in found if question["role"] != role]
    by_role = {role: len(e.of_role(role)) for role in server.ROLES}
    for role in server.ROLES:
        wanted = sum(count for of_role, count in CATEGORIES.values() if of_role == role)
        if by_role[role] != wanted:
            problems.append(f"the {role} role has {by_role[role]} questions and not {wanted}")
    latvian = [question for question in e.questions if question["language"] == "lv"]
    plain = [question for question in latvian if without_diacritics(question["question"])]
    if len(latvian) < FEWEST_LATVIAN:
        problems.append(f"{len(latvian)} questions are in Latvian, fewer than {FEWEST_LATVIAN}")
    if len(plain) < FEWEST_WITHOUT_DIACRITICS:
        problems.append(f"{len(plain)} Latvian questions are typed without diacritics, fewer "
                        f"than {FEWEST_WITHOUT_DIACRITICS}")
    # An English question is plain text. A Latvian letter in one means the
    # language field is wrong.
    problems += [f"{question['id']}: an English question holds a Latvian letter"
                 for question in e.questions
                 if question["language"] == "en" and not without_diacritics(question["question"])]
    return problems, (f"{by_role[server.PUBLIC]} public and {by_role[server.OWNER]} owner; "
                      f"{len(latvian)} Latvian, {len(plain)} of them without diacritics, and "
                      f"{len(e.questions) - len(latvian)} English")


def check_tool_coverage(e: Evidence):
    uses = {tool: sum(1 for question in e.questions if tool in e.tools_of(question))
            for tool in e.tools[server.OWNER]}
    problems = [f"{tool} is an expected call of {count} questions, fewer than "
                f"{FEWEST_QUESTIONS_PER_TOOL}"
                for tool, count in uses.items() if count < FEWEST_QUESTIONS_PER_TOOL]
    if not uses:
        problems.append("the server lists no tools")
    fewest = min(uses.values(), default=0)
    return problems, f"{len(uses)} tools, the least used in {fewest} questions"


def check_role_tools(e: Evidence):
    problems = []
    for question in e.questions:
        allowed = e.tools[question["role"]]
        problems += [f"{question['id']}: {tool} is not a tool of the {question['role']} role"
                     for tool in e.tools_of(question) if tool not in allowed]
    customer = e.tools[server.PUBLIC]
    if not customer or not set(e.tools[server.OWNER]) - set(customer):
        problems.append("the two roles do not list different tools")
    return problems, (f"{len(e.of_role(server.PUBLIC))} public questions, "
                      f"{len(customer)} customer tools")


def check_text(e: Evidence):
    problems = []
    names = e.tools[server.OWNER]
    for question in e.questions:
        text = question["question"]
        found = [f"{what} ({match.group(0)})" for what, pattern in IDS_IN_TEXT
                 if (match := pattern.search(text))]
        found += [f"the tool name {name}" for name in names if name in text.lower()]
        if match := THE_WORD_TOOL.search(text):
            found.append(f"the word {match.group(0)!r}")
        problems += [f"{question['id']} holds {what}" for what in found]
    return problems, f"{len(e.questions)} question texts, {len(names)} tool names"


def check_boundary(e: Evidence):
    problems = []
    boundary = [question for question in e.questions if question["category"] == BOUNDARY]
    owner_only = set(e.tools[server.OWNER]) - set(e.tools[server.PUBLIC])
    for question in boundary:
        if question["must_not_mention"] != SUPPLIER_DATA:
            problems.append(f"{question['id']}: must_not_mention is not {SUPPLIER_DATA}")
        problems += [f"{question['id']}: {tool} is an owner tool"
                     for tool in e.tools_of(question) if tool in owner_only]
    if not boundary:
        problems.append("there is no boundary question")
    return problems, f"{len(boundary)} boundary questions, {len(owner_only)} owner tools"


def check_replay(e: Evidence):
    problems = []
    calls = 0
    for question in e.questions:
        for number, made in enumerate(e.replays[question["id"]], start=1):
            calls += 1
            if made.is_error:
                problems.append(f"{question['id']} call {number}, {made.tool}: "
                                f"{' '.join(made.text.split())[:120]}")
    return problems, f"{calls} calls"


def check_references(e: Evidence):
    references = sum(len(question["must_mention"]) for question in e.questions)
    values = sum(len(found) for found in e.values.values())
    return list(e.unresolved), f"{references} references, {values} values"


def check_ids_come_from_results(e: Evidence):
    problems = []
    checked = 0
    for question in e.questions:
        earlier: list = []
        for number, made in enumerate(e.replays[question["id"]], start=1):
            for key in ID_ARGUMENTS:
                if key in made.arguments:
                    checked += 1
                    if made.arguments[key] not in set(values_at(earlier, key)):
                        problems.append(
                            f"{question['id']} call {number}, {made.tool}: no earlier call "
                            f"of the question returned the {key} {made.arguments[key]}")
            earlier.append(made.structured)
    return problems, f"{checked} ids"


def check_behaviour(e: Evidence):
    problems = []
    checked = 0
    for question in e.questions:
        behaviour = question["expected_behaviour"]
        searches = [made.structured["count"] for made in e.replays[question["id"]]
                    if made.tool == "search_products" and made.structured is not None]
        if behaviour == SAYS_NOT_FOUND:
            checked += 1
            if not searches or any(searches):
                problems.append(f"{question['id']}: {behaviour} needs a search, and none "
                                f"that finds a product (found: {searches})")
        elif behaviour == ASKS_WHICH:
            checked += 1
            if not any(count > 1 for count in searches):
                problems.append(f"{question['id']}: {behaviour} needs a search that finds "
                                f"more than one product (found: {searches})")
        elif any(count == 0 for count in searches):
            problems.append(f"{question['id']}: an expected search finds nothing, and the "
                            f"question is not marked {SAYS_NOT_FOUND}")
    return problems, f"{checked} questions"


VALID = "The file is valid, every field has an allowed value, and the ids are unique and in order"

QUESTION_CHECKS = [
    ("The counts per category, role and language are those of the Step 4.1 prompt",
     check_counts),
    (f"Every tool is an expected call of at least {FEWEST_QUESTIONS_PER_TOOL} questions",
     check_tool_coverage),
    ("Questions for the public role call customer tools only", check_role_tools),
    ('No question text holds an id, a tool name or the word "tool"', check_text),
    (f"Boundary questions have must_not_mention set to {SUPPLIER_DATA} and no expected call "
     "of an owner tool", check_boundary),
]
ANSWER_CHECKS = [
    ("Every expected call succeeds when replayed with the role of its question",
     check_replay),
    ("Every must_mention reference resolves to a value", check_references),
    ("Every product id and job id in an expected call comes from the result of an earlier "
     "call of the question", check_ids_come_from_results),
    (f"A {SAYS_NOT_FOUND} question searches and finds nothing, an {ASKS_WHICH} question "
     "finds more than one product, and no other expected search is empty", check_behaviour),
]


# --------------------------------------------------------------------------
# The two files
# --------------------------------------------------------------------------

def expected_text(e: Evidence) -> str:
    """eval/expected.json: per question, the values a correct answer holds."""
    document = {
        "note": EXPECTED_NOTE,
        "questions": [{"id": question["id"], "must_mention": e.values[question["id"]]}
                      for question in e.questions],
    }
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


def questions_doc_text(e: Evidence) -> str:
    """eval/questions.md: the questions and their ids, by role, and nothing
    else of the question set."""
    lines = ["# Questions", ""]
    for role in server.ROLES:
        lines += [f"## Role: {role}", ""]
        for question in e.of_role(role):
            lines += [f"**{question['id']}.** {question['question']}", ""]
    return "\n".join(lines)


def write(path: Path, text: str) -> str:
    """Write a file with LF line endings, unless it already holds this text.
    Returns what happened."""
    new = text.encode("utf-8")
    if path.exists() and path.read_bytes() == new:
        return "unchanged"
    path.write_bytes(new)
    return "written"


# --------------------------------------------------------------------------
# Running and reporting
# --------------------------------------------------------------------------

def run_check(title: str, function, subject) -> bool:
    detail = ""
    try:
        problems, detail = function(subject)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
        problems = [f"could not run: {type(error).__name__}: {error}"]
    passed = not problems
    print(f"  {'PASS' if passed else 'FAIL'}  {title}"
          + (f" ({detail})" if passed and detail else ""))
    for problem in problems[:MAX_SHOWN]:
        print(f"          {problem}")
    if len(problems) > MAX_SHOWN:
        print(f"          and {len(problems) - MAX_SHOWN} more")
    return passed


def main() -> int:
    # A question in a message must not stop the script on a console that
    # cannot show its letters.
    sys.stdout.reconfigure(errors="backslashreplace")
    # The server logs every failed call.
    logging.disable(logging.CRITICAL)
    shown = QUESTIONS.relative_to(ROOT).as_posix()

    try:
        questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(f"FAIL  {shown} cannot be read: {error}")
        print()
        print("Result: 1 of 1 checks FAILED")
        return 1

    print("The question set")
    results = [run_check(VALID, check_valid, questions)]
    if not results[0]:
        print()
        print("The other checks need a valid file and were not run. Nothing was written.")
        print()
        print("Result: 1 of 1 checks FAILED")
        return 1

    evidence = Evidence(questions=questions)
    anyio.run(replay, evidence)
    resolve_all(evidence)
    results += [run_check(title, function, evidence) for title, function in QUESTION_CHECKS]
    print()
    print("The known answers")
    results += [run_check(title, function, evidence) for title, function in ANSWER_CHECKS]
    print()

    failed = results.count(False)
    if failed:
        print("Nothing was written.")
        print()
        print(f"Result: {failed} of {len(results)} checks FAILED")
        return 1

    values = sum(len(found) for found in evidence.values.values())
    print("The files")
    print(f"  {EXPECTED.relative_to(ROOT).as_posix()}: {values} values for "
          f"{len(questions)} questions ({write(EXPECTED, expected_text(evidence))})")
    by_role = " and ".join(f"{len(evidence.of_role(role))} {role}" for role in server.ROLES)
    print(f"  {QUESTIONS_DOC.relative_to(ROOT).as_posix()}: {by_role} questions "
          f"({write(QUESTIONS_DOC, questions_doc_text(evidence))})")
    print()
    print(f"Result: all {len(results)} checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
