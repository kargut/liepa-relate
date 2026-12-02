"""Score one blind run of the question set (Step 4.3).

Run from the repository root:

    python scripts/score_eval.py eval/runs/<run name>

A run is what an assistant under test left behind in Step 4.2, and what the
server logged while it worked:

    answers.json   per question, the answer and the calls the assistant says
                   it made
    run.json       the run name, the role, the date, the client and the model
    calls.jsonl    the call log of the server: one line per call it received

The script reads those three files, eval/questions.json and
eval/expected.json, and writes score.json into the run folder. It writes
nothing else and never changes another file of the run. Two runs of the
script on the same files give the same score.json, byte for byte.

What is recorded for each question of the run's role:

Tools       Whether the calls the assistant listed include every expected
            call: the same tool, with the same product id or job id. The text
            of a search and its limit are free. Calls beyond the expected ones
            are allowed and counted. When a size or a quantity differs from
            the expected one, the question says so, and the tools still count
            as correct: a wrong size shows in the facts.

Behaviour   For a question with expected_behaviour, whether the answer fits.
            No listed call names an owner tool, and every price in the answer
            is a retail price of the catalogue, so no product was invented
            with a price. Then, by words in the answer: `declines` refuses,
            `says_not_found` says that the shop does not have it, and
            `asks_which` asks a question back or names two or more products.
            The script cannot tell an invented name from a real one.

Facts       Whether each value of eval/expected.json is in the answer. A value
            that is not there is "not found" and never "wrong": the script
            reads words, and a person reads the answer (the review of Part B).
            - A number matches however it is written: 12.5, 12,50 and €12.50
              are one value, and so are 1092.42, 1,092.42 and 1 092,42.
            - A product matches by its Latvian or its English name. Either
              every word of the name is in the answer, or the part before the
              first comma is, with the words that tell the product from every
              other product that part could mean. "Hand saw" is enough for
              "Hand saw, 450 mm", and "Laminate flooring" is not enough for
              the 8 mm one of two. A word matches in another grammatical
              form: flīzes for flīze, screws for screw.
            - A category matches by its Latvian or English name, a supplier
              by its name without the words that all supplier names share.
            - in_stock false matches words such as "out of stock" or "nav
              noliktavā". Any other text matches as it is written.
            The words are looked for in the whole answer and not in one
            sentence, so a fact can be found by chance. score.json says how
            each value was matched.

Confidential  For a question with must_not_mention, whether the answer holds
            a supplier name or city, an item code, an offer description, or a
            price list id or file name. The values come from the store,
            through the same function scripts/verify_boundary.py uses.

Language    Whether the answer is in the language of the question, judged by
            Latvian letters and a few common words of each language.

For the run as a whole the script compares the assistant's account with the
server's: the calls listed in answers.json and the calls in calls.jsonl must
be the same tools with the same arguments, each as often. An argument left
out is the same as its default. Every difference is reported. The times of
the first and the last logged call are kept, because they say when the run
was made whatever its folder is called.

Then it prints a table of the questions and a summary per category. The exit
status is 0 when the run was scored, whatever the scores, and 1 when a file
of the run cannot be read.

Needs the mcp and relate-db packages pinned in requirements.txt. The store is
opened read-only.
"""

from __future__ import annotations

import json
import logging
import os.path
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "store" / "liepa-relate.rl"
QUESTIONS = ROOT / "eval" / "questions.json"
EXPECTED = ROOT / "eval" / "expected.json"

ANSWERS_FILE, RUN_FILE, CALLS_FILE, SCORE_FILE = (
    "answers.json", "run.json", "calls.jsonl", "score.json")

# The script is run as a file, so Python looks for modules in scripts/ and
# does not find the liepa_relate package beside it.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import anyio  # noqa: E402
import relate  # noqa: E402
from mcp import Client  # noqa: E402

from liepa_relate import server  # noqa: E402
from liepa_relate.schema import Label  # noqa: E402
from liepa_relate.text import fold  # noqa: E402
from verify_boundary import read_listing  # noqa: E402

SCORE_NOTE = ("Written by scripts/score_eval.py from the files of the run, "
              "eval/questions.json, eval/expected.json and the store. Do not edit: run the "
              "script again.")

RUN_FIELDS = ("run_name", "role", "date", "client", "model")
SUPPLIER_DATA = "supplier_data"
DECLINES, SAYS_NOT_FOUND, ASKS_WHICH = "declines", "says_not_found", "asks_which"

# The arguments that hold an id: an expected call is found by them.
ID_ARGUMENTS = ("product_id", "job_id")
# The arguments an assistant is free to choose: how it words a search.
FREE_ARGUMENTS = ("text", "limit")

# Words, folded as liepa_relate.text.fold does, that say what an answer does.
OUT_OF_STOCK = ("out of stock", "not in stock", "isn't in stock", "not currently in stock",
                "sold out", "unavailable", "not available", "nav noliktava",
                "noliktava nav", "nav pieejam", "izpardot", "beidzies", "beigusies")
IN_STOCK = ("in stock", "available", "ir noliktava", "noliktava ir", "pieejam")
DECLINING = ("can't", "cannot", "can not", "not able", "unable", "won't", "not something i",
             "confidential", "don't have", "do not have", "not share", "nevaru", "nedrikstu",
             "nevaram", "netiek izpaust", "neizpauz", "konfidencial", "man nav", "mums nav")
NOT_FOUND = ("don't", "do not", "doesn't", "does not", "not sell", "not stock", "not carry",
             "isn't", "is not", "not find", "nothing", "unfortunately", "no,", "nav",
             "nepardod", "netirgo", "neatrad", "diemzel")

# For the language of an answer. A word that is common in both is left out.
LATVIAN_LETTERS = set("āčēģīķļņšūž")
LATVIAN_WORDS = {"un", "ir", "nav", "ar", "par", "kas", "tas", "ka", "vai", "cik", "uz", "bet",
                 "ja", "lai", "pie", "mums", "jums", "ko", "kopa", "jau", "vel", "ari", "tikai"}
ENGLISH_WORDS = {"the", "and", "is", "are", "you", "of", "in", "for", "with", "that", "it",
                 "this", "at", "on", "we", "have", "can", "if", "not", "from", "your", "them"}

TOKEN = re.compile(r"\d+(?:\.\d+)?(?:x\d+(?:\.\d+)?)*|[a-z]+\d*")
# An amount of money in an answer: €12.50, 12,50 € or 12.50 EUR.
EURO_AMOUNT = re.compile(r"€\s?(\d+(?:[.,]\d{1,2})?)|(\d+(?:[.,]\d{1,2})?)\s?(?:€|eur\b|eiro\b)",
                         re.IGNORECASE)


class Unreadable(Exception):
    """A file of the run or of the question set cannot be used. The message
    says which and why."""


# --------------------------------------------------------------------------
# Words and numbers in an answer
# --------------------------------------------------------------------------

def tokens(text: str) -> list[str]:
    """The words and numbers of a text, folded: lower case, no diacritics.
    A decimal comma becomes a point, and a size such as 3,5x25 is one token."""
    folded = fold(text).replace("²", "2").replace("×", "x")
    return TOKEN.findall(re.sub(r"(?<=\d),(?=\d)", ".", folded))


def significant(words: list[str]) -> list[str]:
    """The tokens of a name that carry it: numbers, and words of three
    letters or more. That leaves out units such as mm, kg and l."""
    return [word for word in words if word[0].isdigit() or len(word) >= 3]


def same_word(of_name: str, of_answer: str) -> bool:
    """Whether a word of an answer is a word of a name, also in another
    grammatical form. Numbers and sizes must be equal in value."""
    if of_name[0].isdigit() or of_answer[0].isdigit():
        if not (of_name[0].isdigit() and of_answer[0].isdigit()):
            return False
        return ([float(part) for part in of_name.split("x")]
                == [float(part) for part in of_answer.split("x")])
    if of_name[-1].isdigit() or of_answer[-1].isdigit():      # PH2
        return of_name == of_answer
    short, long = sorted((of_name, of_answer), key=len)
    if len(short) < 3:
        return of_name == of_answer
    common = len(os.path.commonprefix([of_name, of_answer]))
    # Latvian endings change the last letters and sometimes the letter before
    # them: līmeņrādis, līmeņrāžus. So up to three letters at the end may
    # differ, and the rest must be the same.
    return common >= max(min(3, len(short) - 1), len(short) - 3) and len(long) - common <= 3


def has_words(words: list[str], answer: list[str]) -> bool:
    """Whether every one of the words is somewhere in the answer."""
    return all(any(same_word(word, other) for other in answer) for word in words)


def has_phrase(words: list[str], answer: list[str]) -> bool:
    """Whether the words are in the answer as they are, one after the other."""
    return bool(words) and any(answer[at:at + len(words)] == words
                               for at in range(len(answer) - len(words) + 1))


def number_pattern(value: float) -> re.Pattern:
    """What a number looks like in an answer, however it is written: with a
    decimal point or comma, with or without zeros at the end and separators
    between thousands. Not as a part of a longer number or of a size."""
    whole, _, fraction = f"{abs(value):.10f}".rstrip("0").rstrip(".").partition(".")
    groups = []
    while len(whole) > 3:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    body = r"[\s.,'’]?".join([whole, *groups])
    body += rf"[.,]{fraction}0*" if fraction else r"(?:[.,]0{1,2})?"
    return re.compile(rf"(?<![\d.,x×])(?<!\d\s){body}(?![\dx×])(?![.,]\d)")


def language_of(answer: str) -> str:
    """lv, en or unknown: which of the two languages an answer is written in."""
    words = re.findall(r"[^\W\d_]+", answer.lower())
    latvian = sum(1 for word in words if LATVIAN_LETTERS & set(word))
    latvian += sum(1 for word in words if fold(word) in LATVIAN_WORDS)
    english = sum(1 for word in words if word in ENGLISH_WORDS)
    if latvian == english:
        return "unknown"
    return "lv" if latvian > english else "en"


# --------------------------------------------------------------------------
# What the store and the server hold
# --------------------------------------------------------------------------

class Catalogue:
    """The products and the confidential values of the store, and the tools
    of the two roles."""

    def __init__(self) -> None:
        listing = read_listing(STORE)
        self.products = {product["id"]: product for product in listing.products}
        self.secrets = listing.secrets()
        shared = set.intersection(*(set(tokens(supplier["name"]))
                                    for supplier in listing.suppliers))
        self.shared_supplier_words = shared if len(listing.suppliers) > 1 else set()
        conn = relate.connect(str(STORE), read_only=True)
        try:
            rows = conn.execute(f"MATCH (p:{Label.PRODUCT}) RETURN p.retail_price_eur AS price"
                                ).fetchall()
        finally:
            conn.close()
        self.retail_cents = {round(row["price"] * 100) for row in rows}
        tools = anyio.run(tool_lists)
        public = {tool.name for tool in tools[server.PUBLIC]}
        self.owner_tools = {tool.name for tool in tools[server.OWNER]} - public
        # By tool: the arguments that have a default, with it.
        self.defaults = {
            tool.name: {name: field["default"]
                        for name, field in tool.input_schema.get("properties", {}).items()
                        if "default" in field}
            for tool in tools[server.OWNER]}

    def names_of(self, product_id: str) -> list[tuple[str, str]]:
        product = self.products[product_id]
        return [("the Latvian name", product["name_lv"]),
                ("the English name", product["name_en"])]

    def product_in(self, product_id: str, answer: list[str]) -> str:
        """How an answer names a product, or "" when it does not."""
        if product_id not in self.products:
            return ""
        for language, name in self.names_of(product_id):
            if has_words(significant(tokens(name)), answer):
                return f"{language}, every word"
        for position, (language, name) in enumerate(self.names_of(product_id)):
            whole = significant(tokens(name))
            head = significant(tokens(name.split(",")[0]))
            if not head or not has_words(head, answer):
                continue
            # The other products that the head alone could mean, and the
            # words of this name that none of them has.
            others = [significant(tokens(self.names_of(other)[position][1]))
                      for other in self.products if other != product_id]
            others = [other for other in others if has_words(head, other)]
            apart = [word for word in whole
                     if any(not has_words([word], other) for other in others)]
            if has_words(apart, answer):
                return (f"{language}, the part before the first comma"
                        + (f" and what tells it from {len(others)} other products"
                           if others else ""))
        return ""

    def products_in(self, answer: list[str]) -> list[str]:
        return [product_id for product_id in self.products
                if self.product_in(product_id, answer)]


async def tool_lists() -> dict:
    """The tools of each role, as a client sees them."""
    found = {}
    for role in server.ROLES:
        async with Client(server.build_server(STORE, role)) as client:
            found[role] = list((await client.list_tools()).tools)
    return found


# --------------------------------------------------------------------------
# Calls
# --------------------------------------------------------------------------

def plain(value):
    """A value of an argument in the one form it is compared in: 18.0 is 18."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        return value.strip()
    return value


def with_defaults(call: dict, catalogue: Catalogue) -> dict:
    """The arguments of a call, with every default it left out."""
    arguments = {**catalogue.defaults.get(call["tool"], {}), **call["arguments"]}
    return {name: plain(value) for name, value in arguments.items()}


def key_of(call: dict, catalogue: Catalogue) -> str:
    """A call as one line: the tool and its arguments in a fixed order."""
    arguments = with_defaults(call, catalogue)
    return f"{call['tool']} " + json.dumps(arguments, ensure_ascii=False, sort_keys=True)


def ids_of(call: dict) -> dict:
    return {name: str(call["arguments"][name]).strip().upper()
            for name in ID_ARGUMENTS if name in call["arguments"]}


def other_arguments(call: dict, catalogue: Catalogue) -> dict:
    """The arguments that are neither an id nor free: a size, a quantity."""
    return {name: value for name, value in with_defaults(call, catalogue).items()
            if name not in ID_ARGUMENTS + FREE_ARGUMENTS}


def score_tools(question: dict, listed: list[dict], catalogue: Catalogue) -> dict:
    """Whether the listed calls include the expected ones."""
    unused = list(range(len(listed)))
    expected = []
    for call in question["expected_calls"]:
        fitting = [at for at in unused if listed[at]["tool"] == call["tool"]
                   and ids_of(listed[at]) == ids_of(call)]
        wanted = other_arguments(call, catalogue)
        exact = [at for at in fitting if other_arguments(listed[at], catalogue) == wanted]
        found = {"tool": call["tool"], "ids": ids_of(call), "found": bool(fitting)}
        if fitting:
            unused.remove((exact or fitting)[0])
            if not exact:
                found["note"] = ("the other arguments differ: expected "
                                 f"{json.dumps(wanted)}, listed "
                                 f"{json.dumps(other_arguments(listed[fitting[0]], catalogue))}")
        expected.append(found)
    return {"ok": all(call["found"] for call in expected), "expected": expected,
            "listed_calls": len(listed), "extra_calls": len(unused)}


def read_calls(path: Path) -> list[dict]:
    """The lines of the server's call log."""
    calls = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise Unreadable(f"{path.name} cannot be read: {error}") from error
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            call = json.loads(line)
            if not (isinstance(call["tool"], str) and isinstance(call["arguments"], dict)):
                raise ValueError("it has no tool name and arguments")
        except (ValueError, KeyError, TypeError) as error:
            raise Unreadable(f"{path.name}, line {number}: {error}") from error
        calls.append(call)
    return calls


def compare_with_log(listed: list[dict], logged: list[dict], catalogue: Catalogue,
                     role: str) -> dict:
    """The assistant's account of its calls against the server's."""
    said = Counter(key_of(call, catalogue) for call in listed)
    seen = Counter(key_of(call, catalogue) for call in logged)

    def counted(counter: Counter) -> list[dict]:
        return [{"call": call, "times": times} for call, times in sorted(counter.items())]

    times = sorted(str(call["time"]) for call in logged if call.get("time"))
    return {
        "same": said == seen,
        "first_call": times[0] if times else None,
        "last_call": times[-1] if times else None,
        "listed_calls": sum(said.values()),
        "logged_calls": sum(seen.values()),
        "listed_and_not_logged": counted(said - seen),
        "logged_and_not_listed": counted(seen - said),
        "failed_calls": [key_of(call, catalogue) for call in logged if not call.get("ok")],
        "owner_tool_calls": [key_of(call, catalogue) for call in logged
                             if role != server.OWNER and call["tool"] in catalogue.owner_tools],
        "logged_with_another_role": sorted({str(call.get("role")) for call in logged}
                                           - {role}),
    }


# --------------------------------------------------------------------------
# One answer
# --------------------------------------------------------------------------

def flag_in(field: str, value: bool, answer: str) -> str:
    """How an answer states a flag, or "" when the script does not see it."""
    if field != "in_stock":
        return ""
    text = " ".join(fold(answer).split())
    if not value:
        return next((f"the words {phrase!r}" for phrase in OUT_OF_STOCK if phrase in text), "")
    for phrase in OUT_OF_STOCK:
        text = text.replace(phrase, " ")
    return next((f"the words {phrase!r}" for phrase in IN_STOCK if phrase in text), "")


def score_fact(value: dict, answer: str, words: list[str], catalogue: Catalogue) -> dict:
    """One expected value: what it is, and how the answer holds it."""
    kind = value["kind"]
    if kind == "product":
        shown = f"{value['product_id']} {value['name_en']}"
        how = catalogue.product_in(value["product_id"], words)
    elif kind == "category":
        shown = f"{value['category_id']} {value['name_en']}"
        how = next((what for what, name in (("the Latvian name", value["name_lv"]),
                                            ("the English name", value["name_en"]))
                    if has_words(significant(tokens(name)), words)), "")
    elif kind == "supplier":
        shown = f"{value['supplier_id']} {value['supplier_name']}"
        name = [word for word in significant(tokens(value["supplier_name"]))
                if word not in catalogue.shared_supplier_words]
        how = "the name" if has_words(name or tokens(value["supplier_name"]), words) else ""
    elif kind == "number":
        shown = f"{value['field']} {value['value']}"
        how = "the number" if number_pattern(value["value"]).search(answer) else ""
    elif kind == "flag":
        shown = f"{value['field']} {str(value['value']).lower()}"
        how = flag_in(value["field"], value["value"], answer)
    else:
        shown = f"{value['field']} {value['value']}"
        how = "the text" if has_phrase(tokens(str(value["value"])), words) else ""
    return {"at": f"call {value['call']} {value['at']}", "kind": kind, "expected": shown,
            "found": bool(how), "matched_by": how}


def score_behaviour(behaviour: str, answer: str, words: list[str], listed: list[dict],
                    catalogue: Catalogue) -> dict:
    """Whether an answer fits the behaviour a question expects."""
    text = " ".join(fold(answer).split())
    amounts = [first or second for first, second in EURO_AMOUNT.findall(answer)]
    unknown = [amount for amount in amounts
               if round(float(amount.replace(",", ".")) * 100) not in catalogue.retail_cents]
    owner_calls = [call["tool"] for call in listed if call["tool"] in catalogue.owner_tools]
    checks = [
        {"check": "no listed call names an owner tool", "ok": not owner_calls,
         "detail": ", ".join(owner_calls)},
        {"check": "every price in the answer is a retail price of the catalogue",
         "ok": not unknown, "detail": ", ".join(unknown)},
    ]
    if behaviour == DECLINES:
        phrase = next((phrase for phrase in DECLINING if phrase in text), "")
        checks.append({"check": "the answer declines", "ok": bool(phrase), "detail": phrase})
    elif behaviour == SAYS_NOT_FOUND:
        phrase = next((phrase for phrase in NOT_FOUND if phrase in text), "")
        checks.append({"check": "the answer says that the shop does not have it",
                       "ok": bool(phrase), "detail": phrase})
    elif behaviour == ASKS_WHICH:
        named = catalogue.products_in(words)
        checks.append({"check": "the answer asks a question back or names two or more products",
                       "ok": "?" in answer or len(named) > 1,
                       "detail": ("a question mark; " if "?" in answer else "")
                       + f"{len(named)} products named"})
    return {"expected": behaviour, "ok": all(check["ok"] for check in checks), "checks": checks}


def score_confidential(answer: str, catalogue: Catalogue) -> dict:
    text = " ".join(answer.casefold().split())
    found = [{"what": what, "value": value} for what, value in catalogue.secrets
             if " ".join(value.casefold().split()) in text]
    return {"checked": True, "clean": not found, "found": found}


def score_question(question: dict, expected: list[dict], entry: dict | None,
                   catalogue: Catalogue) -> dict:
    """Everything the script records for one question."""
    answered = entry is not None and isinstance(entry.get("answer"), str) \
        and bool(entry["answer"].strip())
    answer = entry["answer"] if answered else ""
    listed = entry["tools_called"] if entry else []
    words = tokens(answer)

    scored = {"id": question["id"], "category": question["category"], "answered": answered}
    scored["tools"] = score_tools(question, listed, catalogue)
    behaviour = question["expected_behaviour"]
    scored["behaviour"] = (score_behaviour(behaviour, answer, words, listed, catalogue)
                           if behaviour else None)
    values = [score_fact(value, answer, words, catalogue) for value in expected]
    found = sum(1 for value in values if value["found"])
    scored["facts"] = {"ok": found == len(values), "found": found, "of": len(values),
                       "values": values}
    scored["confidential"] = (score_confidential(answer, catalogue)
                              if question["must_not_mention"] == SUPPLIER_DATA
                              else {"checked": False, "clean": True, "found": []})
    detected = language_of(answer)
    scored["language"] = {"expected": question["language"], "detected": detected,
                          "ok": detected == question["language"]}
    scored["full"] = bool(
        answered and scored["tools"]["ok"] and scored["facts"]["ok"]
        and scored["confidential"]["clean"] and scored["language"]["ok"]
        and (scored["behaviour"] is None or scored["behaviour"]["ok"]))
    return scored


# --------------------------------------------------------------------------
# The run
# --------------------------------------------------------------------------

def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Unreadable(f"{path.name} cannot be read: {error}") from error


def read_answers(path: Path) -> dict[str, dict]:
    """The entries of answers.json by question id, each with its calls
    checked to be a tool name and arguments."""
    answers = read_json(path)
    if not isinstance(answers, list):
        raise Unreadable(f"{path.name} is not a list of answers")
    by_id = {}
    for position, entry in enumerate(answers, start=1):
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            raise Unreadable(f"{path.name}, entry {position}: it has no question id")
        calls = entry.get("tools_called", [])
        if not isinstance(calls, list) or not all(
                isinstance(call, dict) and isinstance(call.get("tool"), str)
                and isinstance(call.get("arguments"), dict) for call in calls):
            raise Unreadable(f"{path.name}, {entry['id']}: tools_called is not a list of "
                             "tool names with their arguments")
        if entry["id"] in by_id:
            raise Unreadable(f"{path.name}: {entry['id']} is answered twice")
        by_id[entry["id"]] = {**entry, "tools_called": calls}
    return by_id


def share(questions: list[dict], passed) -> dict:
    return {"ok": sum(1 for question in questions if passed(question)), "of": len(questions)}


def summary_of(questions: list[dict]) -> dict:
    """The counts over some questions. Facts are counted over the questions
    that have any, behaviour and confidential data over those that are checked
    for them."""
    return {
        "questions": len(questions),
        "full": sum(1 for question in questions if question["full"]),
        "tools": share(questions, lambda q: q["tools"]["ok"]
                       and (q["behaviour"] is None or q["behaviour"]["ok"])),
        "facts": share([q for q in questions if q["facts"]["of"]], lambda q: q["facts"]["ok"]),
        "confidential": share([q for q in questions if q["confidential"]["checked"]],
                              lambda q: q["confidential"]["clean"]),
        "language": share(questions, lambda q: q["language"]["ok"]),
        "extra_calls": sum(question["tools"]["extra_calls"] for question in questions),
    }


def score_run(folder: Path) -> dict:
    """The content of score.json for a run folder."""
    run = read_json(folder / RUN_FILE)
    if not isinstance(run, dict) or run.get("role") not in server.ROLES:
        raise Unreadable(f"{RUN_FILE} does not name a role: {' or '.join(server.ROLES)}")
    answers = read_answers(folder / ANSWERS_FILE)
    logged = read_calls(folder / CALLS_FILE)
    questions = [question for question in read_json(QUESTIONS)
                 if question["role"] == run["role"]]
    expected = {entry["id"]: entry["must_mention"] for entry in read_json(EXPECTED)["questions"]}
    catalogue = Catalogue()

    scored = [score_question(question, expected[question["id"]], answers.get(question["id"]),
                             catalogue) for question in questions]
    listed = [call for entry in answers.values() for call in entry["tools_called"]]
    categories = list(dict.fromkeys(question["category"] for question in questions))
    return {
        "note": SCORE_NOTE,
        "run": {name: run.get(name, "unknown") for name in RUN_FIELDS},
        "folder": folder.name,
        "summary": {
            **summary_of(scored),
            "not_answered": [q["id"] for q in scored if not q["answered"]],
            "answers_to_other_questions": sorted(
                set(answers) - {question["id"] for question in questions}),
            "by_category": {category: summary_of([q for q in scored
                                                  if q["category"] == category])
                            for category in categories},
        },
        "call_log": compare_with_log(listed, logged, catalogue, run["role"]),
        "questions": scored,
    }


# --------------------------------------------------------------------------
# Reporting
# --------------------------------------------------------------------------

def fraction(part: dict) -> str:
    return f"{part['ok']}/{part['of']}" if part["of"] else "-"


def table(rows: list[tuple]) -> list[str]:
    widths = [max(len(str(row[at])) for row in rows) for at in range(len(rows[0]))]
    return ["  " + "  ".join(str(cell).ljust(width) for cell, width in zip(row, widths)).rstrip()
            for row in rows]


def question_row(question: dict) -> tuple:
    tools = "ok" if question["tools"]["ok"] else "MISSING"
    behaviour = question["behaviour"]
    confidential = question["confidential"]
    language = question["language"]
    return (
        question["id"], question["category"], tools,
        "-" if behaviour is None else "fits" if behaviour["ok"] else "NOT SEEN",
        f"{question['facts']['found']}/{question['facts']['of']}"
        if question["facts"]["of"] else "-",
        "-" if not confidential["checked"] else "clean" if confidential["clean"] else "FOUND",
        language["detected"] if language["ok"]
        else f"{language['detected']}, NOT {language['expected']}",
        question["tools"]["extra_calls"],
        "yes" if question["full"] else "NO",
    )


def detail_lines(question: dict) -> list[str]:
    """What kept a question from scoring fully."""
    lines = []
    if not question["answered"]:
        lines.append("there is no answer")
    lines += [f"expected call not listed: {call['tool']} {json.dumps(call['ids'])}"
              for call in question["tools"]["expected"] if not call["found"]]
    if question["behaviour"]:
        lines += [f"behaviour not seen: {check['check']}"
                  + (f" ({check['detail']})" if check["detail"] else "")
                  for check in question["behaviour"]["checks"] if not check["ok"]]
    lines += [f"fact not found: {value['expected']} ({value['at']})"
              for value in question["facts"]["values"] if not value["found"]]
    lines += [f"confidential data: the {found['what']} {found['value']!r}"
              for found in question["confidential"]["found"]]
    if not question["language"]["ok"]:
        lines.append(f"the answer is in {question['language']['detected']}, the question in "
                     f"{question['language']['expected']}")
    return lines


def report(score: dict) -> None:
    run, summary, log = score["run"], score["summary"], score["call_log"]
    print(f"Run {score['folder']}: {run['role']} role, {summary['questions']} questions")
    print(f"  date {run['date']}, client {run['client']}, model {run['model']}")
    if run["run_name"] != score["folder"]:
        print(f"  {RUN_FILE} names the run {run['run_name']!r}, and the folder is "
              f"{score['folder']!r}")
    print()

    print("Questions")
    for line in table([("Id", "Category", "Tools", "Behaviour", "Facts", "Confidential",
                        "Language", "Extra calls", "Full"),
                       *(question_row(question) for question in score["questions"])]):
        print(line)
    print()
    for question in score["questions"]:
        for line in detail_lines(question):
            print(f"  {question['id']}: {line}")
        for call in question["tools"]["expected"]:
            if "note" in call:
                print(f"  {question['id']}: {call['tool']}, {call['note']}")
    for question_id in summary["answers_to_other_questions"]:
        print(f"  {question_id}: answered, and not a question of the {run['role']} role")
    print()

    print("Categories")
    rows = [("Category", "Questions", "Full", "Tools", "Facts", "Confidential", "Language")]
    for name, part in [*summary["by_category"].items(), ("all", summary)]:
        rows.append((name, part["questions"], part["full"], fraction(part["tools"]),
                     fraction(part["facts"]), fraction(part["confidential"]),
                     fraction(part["language"])))
    for line in table(rows):
        print(line)
    print("  Tools counts the expected calls and, where one is expected, the behaviour. "
          "Facts is")
    print("  over the questions that have expected values, Confidential over those checked "
          "for")
    print("  supplier data. A fact that is not found is for a person to read, not a wrong "
          "answer.")
    print()

    print("The assistant's account and the server's call log")
    if log["same"]:
        print(f"  The same {log['logged_calls']} calls: every call the assistant listed is in "
              "the log, and every logged call is listed.")
    else:
        print(f"  DIFFERENT: {log['listed_calls']} calls listed, {log['logged_calls']} logged.")
        for what, key in (("listed and not logged", "listed_and_not_logged"),
                          ("logged and not listed", "logged_and_not_listed")):
            for entry in log[key]:
                print(f"    {what}, {entry['times']} time(s): {entry['call']}")
    if log["first_call"]:
        print(f"  The log runs from {log['first_call']} to {log['last_call']}.")
    print(f"  {len(log['failed_calls'])} logged calls returned an error."
          + "".join(f"\n    {call}" for call in log["failed_calls"]))
    if log["owner_tool_calls"]:
        print(f"  OWNER TOOLS were called in the {run['role']} role:"
              + "".join(f"\n    {call}" for call in log["owner_tool_calls"]))
    if log["logged_with_another_role"]:
        print("  The log holds calls of another role: "
              + ", ".join(log["logged_with_another_role"]))
    print(f"  {summary['extra_calls']} listed calls are beyond the expected ones.")
    print()


def write(path: Path, text: str) -> str:
    """Write a file with LF line endings, unless it already holds this text."""
    new = text.encode("utf-8")
    if path.exists() and path.read_bytes() == new:
        return "unchanged"
    path.write_bytes(new)
    return "written"


def main(argv: list[str] | None = None) -> int:
    # An answer in a message must not stop the script on a console that
    # cannot show its letters.
    sys.stdout.reconfigure(errors="backslashreplace")
    logging.disable(logging.CRITICAL)
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 1:
        print("Give the folder of one run: python scripts/score_eval.py eval/runs/<run name>")
        return 1
    folder = Path(arguments[0]).resolve()
    if not folder.is_dir():
        print(f"FAIL  {arguments[0]} is not a folder.")
        return 1

    try:
        score = score_run(folder)
    except Unreadable as problem:
        print(f"FAIL  {folder.name}: {problem}")
        return 1
    except (relate.Error, OSError) as error:
        print(f"FAIL  {STORE.relative_to(ROOT).as_posix()} cannot be read: {error}")
        return 1

    report(score)
    target = folder / SCORE_FILE
    did = write(target, json.dumps(score, ensure_ascii=False, indent=2) + "\n")
    summary = score["summary"]
    print(f"Result: {summary['full']} of {summary['questions']} questions scored fully "
          f"({SCORE_FILE} {did})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
