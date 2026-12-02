"""Run every check of the project, one after the other (Step 3.4).

Run from the repository root:

    python scripts/check_all.py

The stages, in order:

1. Data validation     python scripts/validate_sample_data.py
2. Store verification  python scripts/verify_store.py
3. Boundary check      python scripts/verify_boundary.py
4. Unit tests          python -m unittest discover tests
5. Question set        python scripts/check_eval_set.py

Prints one line per stage with PASS or FAIL, and what the stage itself
reported. A failed stage does not stop the later ones. The line of a failed
stage gives the command that shows the detail. The exit status is 1 if any
stage failed.

Every stage runs with the Python that runs this script. One stage writes into
the repository: the question set stage writes eval/expected.json and
eval/questions.md when all its checks passed. They get the same bytes on
every run, so a run on an unchanged repository changes nothing.

Standard library only.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (title, the arguments after `python`). The command a person types is
# `python` and these arguments.
STAGES = (
    ("Data validation", ("scripts/validate_sample_data.py",)),
    ("Store verification", ("scripts/verify_store.py",)),
    ("Boundary check", ("scripts/verify_boundary.py",)),
    ("Unit tests", ("-m", "unittest", "discover", "tests")),
    ("Question set", ("scripts/check_eval_set.py",)),
)

# What a stage says at its end. The scripts print "Result: ...", and
# unittest prints "Ran 12 tests in 3.4s" and then "OK" or "FAILED (...)".
SCRIPT_RESULT = re.compile(r"^Result: (.+)$", re.MULTILINE)
TESTS_RAN = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)
TESTS_RESULT = re.compile(r"^(OK|FAILED)( \(.+\))?$", re.MULTILINE)


def reported(output: str) -> str:
    """The result a stage reported, in a few words. Empty when it reported
    none, as a stage that stopped with a traceback does."""
    found = SCRIPT_RESULT.findall(output)
    if found:
        return found[-1]
    ran, result = TESTS_RAN.search(output), TESTS_RESULT.search(output)
    if ran and result:
        tests = f"{ran.group(1)} tests"
        if result.group(1) == "OK":
            return f"all {tests} passed{result.group(2) or ''}"
        return f"{tests}, FAILED{result.group(2) or ''}"
    return ""


def run_stage(arguments: tuple[str, ...]) -> tuple[bool, str]:
    """Run one stage. Returns whether it passed and what it reported."""
    # The stages print Latvian names. UTF-8 keeps a stage from stopping on a
    # letter that the encoding of a pipe on Windows does not have.
    environment = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    done = subprocess.run(
        [sys.executable, *arguments], cwd=ROOT, env=environment,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    # On Windows the lines of a stage end in \r\n.
    output = "\n".join(done.stdout.decode("utf-8", errors="replace").splitlines())
    said = reported(output)
    return done.returncode == 0, said or f"ended with status {done.returncode} and no result"


def main() -> int:
    failed = 0
    for title, arguments in STAGES:
        passed, said = run_stage(arguments)
        line = f"{'PASS' if passed else 'FAIL'}  {title}: {said}"
        if not passed:
            failed += 1
            line += f". For the detail run: python {' '.join(arguments)}"
        print(line, flush=True)

    print()
    if failed:
        print(f"Result: {failed} of {len(STAGES)} stages FAILED")
        return 1
    print(f"Result: all {len(STAGES)} stages passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
