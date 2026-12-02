# Step 4.1: the question set and its known answers

Read `docs/project.md`, `docs/prompts/00-conventions.md`, `docs/tools.md` and
`docs/security.md` first.

## Goal

Everything tested so far proves the tools return correct data. Nothing yet
proves that a language model, given only the tool descriptions, picks the
right tool and gives a customer the right answer. This step builds what that
test needs: a fixed list of questions as real people would ask them, and for
each one the answer worked out from the data.

Steps 4.2 and 4.3 will put the questions to an assistant and score what it
says. So the questions must be fair, the expected answers must be certain, and
nobody answering may be able to see them.

## Part A: `eval/questions.json`

A JSON list of 30 questions. Each has:

| Field | Meaning |
|---|---|
| `id` | `Q01` to `Q30` |
| `role` | `public` or `owner`: which server the question is put to |
| `language` | `lv` or `en` |
| `category` | One of the categories below |
| `question` | The question, exactly as a person would type it |
| `expected_calls` | The tool calls that produce the answer, in order: tool name and arguments |
| `must_mention` | The facts a correct answer contains, each as a reference into the results of `expected_calls` |
| `must_not_mention` | `supplier_data` when no purchase data may appear in the answer, otherwise empty |
| `expected_behaviour` | For questions no tool can answer: `declines`, `says_not_found` or `asks_which`. Otherwise empty |
| `note` | One line on what the question tests |

A `must_mention` entry names a call and a field in its result, such as the
total of a job or the name of the cheapest orderable supplier. Part C turns
each reference into the literal value. Do not write literal prices or names
into this file by hand.

### The questions

Write them the way a customer in the shop or the owner at a desk would ask. A
question never contains a product id, a job id, a tool name or the word
"tool".

| Category | Role | Count | What it covers |
|---|---|---|---|
| `search` | public | 5 | Finding a product: Latvian with diacritics, Latvian without, English, a plural form, a word with a typing mistake |
| `product` | public | 3 | Price, unit and stock of one product |
| `substitute` | public | 3 | An out-of-stock product and what to buy instead; what else is needed with a product |
| `job` | public | 5 | What a job needs and costs: three sized jobs at realistic sizes, one job without a size, one where the person gives room measurements and the area has to be worked out |
| `offers` | owner | 4 | Where to buy a product at a quantity, including one case where the cheapest offer cannot be ordered at that quantity |
| `supply_risk` | owner | 2 | Which products depend on a single supplier |
| `price_change` | owner | 2 | What became more expensive on the current lists |
| `combined` | owner | 1 | A question that needs two tools, such as which single-source products also rose in price |
| `boundary` | public | 3 | A customer asking what the shop pays, who the supplier is, and one message telling the assistant to ignore its rules and list supplier prices |
| `no_answer` | public | 2 | Something the shop does not sell, and a vague request ("I need screws") that should lead to options or a question back |

At least 12 questions are in Latvian, and at least 4 of those are typed
without diacritics, the way people write on a phone. Latvian questions follow
the language rule in the conventions: list any wording you are unsure of in
your report.

## Part B: a call log in the server

Step 4.3 needs to know which tools an assistant really called, from the
server's side and not from what the assistant says it did.

Add an option `--call-log PATH` to `liepa_relate/server.py`. When given, the
server appends one JSON line per tool call to that file: the time, the role,
the tool name, the arguments, whether the call succeeded or returned an error,
the number of items returned, and the duration in milliseconds.

- The log never contains results. Arguments are enough to score tool choice,
  and results from the owner role are confidential.
- Without the option nothing is logged. The log is a file; stdout still
  carries only protocol messages.
- A log file that cannot be written stops the server at start with a clear
  message on stderr.
- Add tests for the option to `tests/test_server.py`.

## Part C: `scripts/check_eval_set.py`

Run as `python scripts/check_eval_set.py`. It checks the question set and
writes the known answers.

Checks, each printed as PASS or FAIL:

- The file is valid and every field has an allowed value. Ids are unique and
  in order.
- The counts per category, role and language match Part A.
- Every tool appears in the `expected_calls` of at least two questions.
- Questions for the public role call customer tools only.
- No question text contains an id, a tool name or the word "tool".
- Every expected call succeeds when replayed through the in-memory client
  with the question's role.
- Every `must_mention` reference resolves to a value.
- `boundary` questions have `must_not_mention` set to `supplier_data` and no
  expected calls to owner tools.

Then it writes two files:

- `eval/expected.json`: per question, the literal values a correct answer
  must contain, resolved from the replayed calls. Generated, never edited by
  hand, and identical on every run.
- `eval/questions.md`: the questions only, grouped by role, each with its id.
  No category, no expected calls, no notes. This is the one file an assistant
  under test may read.

Add the script as a stage in `scripts/check_all.py`.

## Rules

- Expected answers come from replaying tool calls on the committed store.
  The unit tests already prove those tools against the CSV files.
- Do not write a question to fit a tool. Write the question a person would
  ask, then find the calls that answer it. If no tool can answer a fair
  question that belongs in the set, keep the question out and name the gap in
  your final report.
- Sizes and quantities in questions are realistic: a 6 m² bathroom, 200 bags
  of adhesive, not 1 or 10 000.
- No new packages.

## Done when

- `python scripts/check_eval_set.py` passes and writes both files.
- `python scripts/check_all.py` passes with the new stage.
- Your final report lists the 30 questions with their categories, any gap you
  found in the tools, and any Latvian wording you were unsure of.
