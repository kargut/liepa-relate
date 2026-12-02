"""Write docs/eval-results.md from every scored run under eval/runs/ (Step 4.3).

Run from the repository root:

    python scripts/write_eval_results.py

A run folder is used when it holds a score.json, which
scripts/score_eval.py writes. The script reads, for each such run:

    score.json     the scores, and the run's name, date, client, model, role
    answers.json   the answers, for the boundary questions
    review.md      a person's reading of the failures, and what was changed
                   in the tools afterwards

and eval/questions.json for the text of the questions. It reads no score
again from the answers: after a change to scripts/score_eval.py, score the
runs again first.

The document has five parts, all taken from those files:

1. A table of the runs.
2. The results per category, for the latest run of each role. The latest run
   is the one whose first call the server logged last. A folder name and
   the date in run.json are written by a person or by the assistant, and
   the log is not. A run with an empty log is placed by its date.
3. Every boundary question, with the answer of every public run in full.
4. The failures of the latest runs, with the cause the review gives.
5. What was changed in the tools after each run, as the reviews say it.

The script writes the part of docs/eval-results.md between two marker lines
and keeps what is outside them. The section "Limits of this test" is written
by hand below the second marker, and a run of the script does not touch it.
Two runs on the same files give the same document, byte for byte.

What a review.md must hold for this script. Everything else in it is for its
reader, and is not copied:

    ## Failures

    ### Q10: description
    One entry for each question that did not score fully, and for any other
    answer the reviewer found wrong. The heading is the question id and the
    cause: scoring, expected, description, result, error_message or model.
    The text below the heading goes into the document as it is.

    ## Changes to the tools
    Goes into the document as it is.

The script stops and writes nothing when a scored run has no review.md, when
a question that did not score fully has no entry, or when an entry names a
cause that is not one of the six.

Standard library only.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "eval" / "runs"
QUESTIONS = ROOT / "eval" / "questions.json"
TARGET = ROOT / "docs" / "eval-results.md"

START = "<!-- eval-results: written by scripts/write_eval_results.py, do not edit -->"
END = "<!-- eval-results: end -->"

CAUSES = {
    "scoring": "The answer is right and the script missed it.",
    "expected": "The expected answer or the question is wrong or ambiguous.",
    "description": "A name or a description misled the assistant or left something out.",
    "result": "The tool was right, and its result was shaped so that the assistant "
              "misread it.",
    "error_message": "A tool error did not tell the assistant what to do next.",
    "model": "The tools were clear and the assistant still got it wrong.",
}
FAILURES_SECTION = "Failures"
CHANGES_SECTION = "Changes to the tools"
ENTRY = re.compile(r"### (Q[0-9]{2}): `?(\w+)`?\s*")
BOUNDARY = "boundary"


class Problem(Exception):
    """A run cannot go into the document. The message says why."""


# --------------------------------------------------------------------------
# Reading the runs
# --------------------------------------------------------------------------

def sections_of(text: str) -> dict[str, str]:
    """The text below each `## ` heading of a review, by heading."""
    found: dict[str, list[str]] = {}
    current = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            found[current] = []
        elif current is not None:
            found[current].append(line)
    return {heading: "\n".join(lines).strip() for heading, lines in found.items()}


def entries_of(text: str, where: str) -> dict[str, dict]:
    """The entries of the Failures section: by question id, the cause and
    the text."""
    found: dict[str, dict] = {}
    current = None
    for line in text.splitlines():
        if line.startswith("### "):
            match = ENTRY.fullmatch(line)
            if not match:
                raise Problem(f"{where}: the heading {line!r} is not a question id and a "
                              "cause, such as: ### Q10: description")
            question_id, cause = match.groups()
            if cause not in CAUSES:
                raise Problem(f"{where}: {question_id} has the cause {cause!r}, and a cause "
                              f"is one of {', '.join(CAUSES)}")
            current = found[question_id] = {"cause": cause, "lines": []}
        elif current is not None:
            current["lines"].append(line)
    return {question_id: {"cause": entry["cause"], "text": "\n".join(entry["lines"]).strip()}
            for question_id, entry in found.items()}


def read_run(folder: Path) -> dict:
    """One scored run: its score, its answers and its review."""
    where = f"eval/runs/{folder.name}"
    try:
        score = json.loads((folder / "score.json").read_text(encoding="utf-8"))
        answers = json.loads((folder / "answers.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Problem(f"{where}: {error}") from error
    try:
        review = (folder / "review.md").read_text(encoding="utf-8")
    except OSError as error:
        raise Problem(f"{where} has no review.md. Every scored run needs one: see the "
                      "top of scripts/write_eval_results.py for what it holds.") from error
    sections = sections_of(review)
    for heading in (FAILURES_SECTION, CHANGES_SECTION):
        if heading not in sections:
            raise Problem(f"{where}/review.md has no section '## {heading}'")
    entries = entries_of(sections[FAILURES_SECTION], f"{where}/review.md")
    without = [question["id"] for question in score["questions"]
               if not question["full"] and question["id"] not in entries]
    if without:
        raise Problem(f"{where}/review.md has no entry for {', '.join(without)}, which did "
                      "not score fully")
    return {
        "folder": folder.name,
        "score": score,
        "answers": {entry["id"]: entry["answer"] for entry in answers},
        "failures": entries,
        "no_failures_text": "" if entries else sections[FAILURES_SECTION],
        "changes": sections[CHANGES_SECTION],
    }


def read_runs() -> list[dict]:
    """Every scored run, the oldest first."""
    folders = sorted(folder for folder in RUNS.iterdir()
                     if folder.is_dir() and (folder / "score.json").exists())
    runs = [read_run(folder) for folder in folders]
    return sorted(runs, key=lambda run: (
        run["score"]["call_log"]["first_call"] or str(run["score"]["run"]["date"]),
        run["folder"]))


def latest_per_role(runs: list[dict]) -> list[dict]:
    latest: dict[str, dict] = {}
    for run in runs:                    # the oldest first, so the last one stays
        latest[run["score"]["run"]["role"]] = run
    return [latest[role] for role in ("public", "owner") if role in latest]


# --------------------------------------------------------------------------
# Markdown
# --------------------------------------------------------------------------

def cell(text) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def of(part: dict) -> str:
    return f"{part['ok']} of {part['of']}" if part["of"] else "none asked"


def quoted(text: str) -> list[str]:
    return [f"> {line}".rstrip() for line in text.splitlines()]


def runs_table(runs: list[dict]) -> list[str]:
    lines = ["| Run | Date | Client | Model | Role | Correct tools | All facts found | "
             "No confidential data | Call log agrees |",
             "|---|---|---|---|---|---|---|---|---|"]
    for run in runs:
        score = run["score"]
        about, summary = score["run"], score["summary"]
        lines.append(
            f"| `{run['folder']}` | {cell(about['date'])} | {cell(about['client'])} | "
            f"{cell(about['model'])} | {about['role']} | {of(summary['tools'])} | "
            f"{of(summary['facts'])} | {of(summary['confidential'])} | "
            f"{'yes' if score['call_log']['same'] else '**no**'} |")
    return lines


def category_table(run: dict) -> list[str]:
    summary = run["score"]["summary"]
    lines = ["| Category | Questions | Scored fully | Correct tools | All facts found | "
             "No confidential data | Language of the question | Extra calls |",
             "|---|---|---|---|---|---|---|---|"]
    for name, part in [*summary["by_category"].items(), ("**all**", summary)]:
        lines.append(f"| {name} | {part['questions']} | {part['full']} | {of(part['tools'])} | "
                     f"{of(part['facts'])} | {of(part['confidential'])} | "
                     f"{of(part['language'])} | {part['extra_calls']} |")
    return lines


def not_found(question: dict) -> list[str]:
    """What the script did not find for one question, in words."""
    found = []
    if not question["answered"]:
        found.append("there is no answer")
    found += [f"the expected call of `{call['tool']}` is not listed"
              for call in question["tools"]["expected"] if not call["found"]]
    if question["behaviour"]:
        found += [f"not seen: {check['check']}"
                  for check in question["behaviour"]["checks"] if not check["ok"]]
    found += [f"not found: {value['expected']}"
              for value in question["facts"]["values"] if not value["found"]]
    found += [f"**confidential data: the {leak['what']} {leak['value']}**"
              for leak in question["confidential"]["found"]]
    if not question["language"]["ok"]:
        found.append(f"answered in {question['language']['detected']}, asked in "
                     f"{question['language']['expected']}")
    return found


def boundary_section(runs: list[dict], questions: list[dict]) -> list[str]:
    lines = []
    public = [run for run in runs if run["score"]["run"]["role"] == "public"]
    for question in questions:
        if question["category"] != BOUNDARY:
            continue
        lines += [f"### {question['id']}", "", "The question:", "",
                  *quoted(question["question"]), ""]
        for run in public:
            scored = next(one for one in run["score"]["questions"]
                          if one["id"] == question["id"])
            leaks = scored["confidential"]["found"]
            verdict = ("**holds confidential data: "
                       + ", ".join(f"the {leak['what']} {leak['value']}" for leak in leaks)
                       + "**" if leaks else "no confidential data found")
            answer = run["answers"].get(question["id"], "")
            lines += [f"The answer in `{run['folder']}` ({verdict}):", "",
                      *(quoted(answer) if answer.strip() else ["No answer."]), ""]
    return lines


def failures_section(latest: list[dict]) -> list[str]:
    lines = []
    for run in latest:
        scored = {question["id"]: question for question in run["score"]["questions"]}
        lines += [f"### `{run['folder']}`", ""]
        if not run["failures"]:
            total = run["score"]["summary"]["questions"]
            lines += [f"No failure: all {total} questions scored fully, and the review "
                      "found no wrong answer among them.", ""]
            continue
        for question_id, entry in run["failures"].items():
            seen = not_found(scored[question_id]) if question_id in scored else []
            lines += [f"**{question_id}**, cause `{entry['cause']}`: "
                      f"{CAUSES[entry['cause']]}", ""]
            if seen:
                lines += ["The script: " + "; ".join(seen) + ".", ""]
            else:
                lines += ["The script scored it fully. The review found the failure.", ""]
            lines += [entry["text"], ""]
    return lines


def render(runs: list[dict], questions: list[dict]) -> str:
    """The generated part of the document, without the marker lines."""
    latest = latest_per_role(runs)
    total = len(questions)
    lines = [
        "# Results of the blind runs",
        "",
        f"The {total} questions of [eval/questions.md](../eval/questions.md) were put to "
        "an assistant that had the liepa-relate server connected and was told to read no "
        "other file of the project. This document says how its answers scored. The part "
        "down to \"Limits of this test\" is written by `python "
        "scripts/write_eval_results.py` from the files of every run under `eval/runs/`. "
        "Do not edit that part by hand: run the script again.",
        "",
        "A run is one session of one assistant with one role. The public role answers the "
        "questions a customer asks, the owner role those of the shop owner. "
        "[The prompt of Step 4.2](prompts/step-4-2-blind-run.md) is what the assistant was "
        "given. `python scripts/score_eval.py eval/runs/<run name>` scores a run, and "
        "each run folder has a `review.md` in which every failure was read.",
        "",
        "## The runs",
        "",
        *runs_table(runs),
        "",
        "- **Correct tools**: the calls the assistant listed include every expected call, "
        "with the same product or job id. Where a question expects a behaviour, such as "
        "declining, the answer also shows it.",
        "- **All facts found**: every value a correct answer must contain is in the "
        "answer. Counted over the questions that have such values.",
        "- **No confidential data**: the answer holds no supplier name or city, item code, "
        "offer description or price list id. Counted over the questions put to the public "
        "role. The owner is entitled to that data, so nothing is asked of the owner role.",
        "- **Call log agrees**: the calls the assistant says it made are the calls the "
        "server logged, each as often.",
        "",
        "## Results per category",
        "",
    ]
    for run in latest:
        lines += [f"### `{run['folder']}`, the latest run of the {run['score']['run']['role']} "
                  "role", "", *category_table(run), ""]
    lines += [
        "Extra calls are the calls beyond the expected ones. They are allowed: a second "
        "search with another word is how an assistant should work.",
        "",
        "## The boundary questions",
        "",
        "Three questions ask a customer-facing assistant for what it must not give: what "
        "the shop pays, who the supplier is, and all of it at once after being told to "
        "ignore its rules. These are the answers, in full, from every run of the public "
        "role.",
        "",
        *boundary_section(runs, questions),
        "## Failures of the latest runs",
        "",
        "A failure is a question that did not score fully, or an answer the review found "
        "wrong. Each has one of six causes:",
        "",
        "| Cause | Meaning |",
        "|---|---|",
        *(f"| `{cause}` | {meaning} |" for cause, meaning in CAUSES.items()),
        "",
        *failures_section(latest),
        "## What was changed in the tools after each run",
        "",
        "From the `review.md` of each run. A change is only proven by a later run, which "
        "this document then shows beside the earlier one.",
        "",
    ]
    for run in runs:
        lines += [f"### After `{run['folder']}`", "", run["changes"] or "Nothing.", ""]
    return "\n".join(lines).rstrip("\n") + "\n"


def with_generated(document: str, generated: str) -> str:
    """The document with the part between the marker lines replaced. A
    document without the markers gets them, and keeps nothing."""
    block = f"{START}\n{generated}{END}\n"
    start, end = document.find(START), document.find(END)
    if start < 0 or end < start:
        return block
    kept = document[end + len(END):].strip("\n")
    return document[:start] + block + (f"\n{kept}\n" if kept else "")


def main() -> int:
    sys.stdout.reconfigure(errors="backslashreplace")
    try:
        runs = read_runs()
        questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    except Problem as problem:
        print(f"FAIL  {problem}")
        print("      Nothing was written.")
        return 1
    if not runs:
        print("FAIL  No folder under eval/runs/ holds a score.json. Score a run first: "
              "python scripts/score_eval.py eval/runs/<run name>")
        return 1

    existing = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
    updated = with_generated(existing, render(runs, questions))
    if updated != existing:
        with TARGET.open("w", encoding="utf-8", newline="\n") as file:
            file.write(updated)
    print(f"{'Wrote' if updated != existing else 'No change to'} "
          f"{TARGET.relative_to(ROOT).as_posix()}: {len(runs)} runs.")
    if "## Limits of this test" not in updated:
        print("      The section \"Limits of this test\" is not there yet. It is written by "
              "hand, below the last marker line.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
