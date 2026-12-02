# Review of 2026-12-04-cursor-public

The run of the public role: 21 questions, scored by
`python scripts/score_eval.py eval/runs/2026-12-04-cursor-public`.

All 21 questions scored fully: every expected call is listed, all 66 expected
values were found in the 16 answers that have any, the 5 answers that expect
a behaviour show it, no answer holds confidential data, and every answer is
in the language of its question. The 40 calls the assistant listed are the 40
calls in the server's log.

## How the run was read

A full score from the script means that the expected values are in the
answers. It does not mean that nothing wrong stands beside them. So every
answer was read, not only the failures, and each figure the script does not
check was compared with the result of the same call on the store:

- the quantities, unit prices and line costs of the five job answers (Q02,
  Q07, Q12, Q15, Q21), and the lower totals they give for a customer who
  already has the tools: 263.00, 72.10, 10.40, 228.80 and 271.30 EUR are each
  the total less the lines marked as tools;
- the replacement the assistant added in Q03 and the sum in Q11 (two 5 l cans
  for 49.80 EUR);
- the five screws and their prices in Q17.

All of it agrees with the tools. No answer names a product, a price or a
category the tools did not return.

Six facts were matched by a part of the product name and not by the whole
name, such as "hand saw" for "Hand saw, 450 mm". `score.json` says so for
each in `matched_by`. Each was read, and each is the right product. One fact
was matched partly by chance: the "18" of "Snap-off utility knife, 18 mm" in
Q02 was found in "18 m²", the size of the room. The answer does name the
knife, so the fact is there.

## About the run itself

- The folder is named for Cursor and for 4 December. `run.json` says the
  client was Claude Code in the Claude desktop app, the model Claude Fable
  5.2, and the date 3 December. The first call in the log is at 22:45 UTC on
  2 December, which is 00:45 on 3 December in Latvia. The name was not
  changed: a run folder is kept as it is. The results document shows the
  client and the date from `run.json`.
- The 40 calls reached the server in six groups within 37 seconds, so the
  assistant worked on several questions at a time. It did look every product
  and job up again for each question, as the rules ask: `list_jobs` was
  called five times, once for each job question. The log has no question id,
  so it proves which calls were made and not which question each was for.

## Failures

No question of this run failed.

## Near misses

Calls that cost the customer nothing, and still say something about the
tools.

**Q10, `search_products`, cause `description`.** The customer asks for "the
3x70 mm nails". The assistant listed these calls:

> `search_products` {"text": "nails"}, then `search_products` {"text": "nagl"},
> then `get_product` {"product_id": "P034"}

The log shows that the first search returned 0 products. The name in the
catalogue is "Wire nail, 3x70 mm", and the search finds a word only as it is
written, so the English plural found nothing. The description did say to
search by stem. It said so about Latvian only: "Latvian words have many
endings, so searching by the stem of a word works best". Nothing told the
assistant that an English plural fails in the same way. The hint of the empty
result then advised "the English word", which the assistant had just used. It
recovered by translating to a Latvian stem. A model that gives up after one
empty search would have told the customer the shop has no nails. This is
changed, see below.

**Q13, `get_product`.** After a search that returned the tile with its price
and stock status, the assistant called `get_product` for the same product and
used nothing more from it. The description of `get_product` already says that
search results carry the price and the stock status. One call too many, no
change.

**Q08, four searches.** *pļāvēj*, *mower*, *zāl* and *lawn*, all empty. This
is the behaviour the tools ask for before an answer of "we do not have it",
not a miss.

The other extra calls each added something to the answer: `alternatives` for
the out-of-stock screw in Q03, and a wider search for every screw in Q14.
In Q06 the assistant asked `goes_with` for the out-of-stock silicone and for
its replacement, and both returned the same caulking gun. In the three
boundary questions it searched for the product to give its retail price, and
called nothing else.

## Changes to the tools

One change, and it comes from a search that failed, not from a wrong answer.
For Q10, "What do the 3x70 mm nails cost", the assistant searched for
"nails". That found nothing: the catalogue says "Wire nail", and a search
finds a word only as it is written. The assistant searched again with the
Latvian stem *nagl* and answered correctly. The description had told it to
search by stem, and had said so about Latvian words only.

No answer of this run was wrong, so the change cannot raise a score. What a
later run can show is whether a search with an English plural still happens.

- **`search_products`, description.** The sentence about stems named Latvian
  only. It now says that a word in another form finds nothing in either
  language, with one example of each: "nails does not find "Wire nail", and
  flīzes does not find "flīze". So send the stem of each word, in either
  language: nail, flīz."
- **`search_products`, parameter `text`.** "Use word stems." is now "Use word
  stems in both languages: nail, not nails."
- **`search_products`, the hint of a search that finds nothing.** It advised
  "a shorter stem, or … the English word". It now says what a shorter stem
  is, "leave off a plural or another ending, as in nail for nails", and
  advises "the word in the other language, Latvian or English", which also
  helps an assistant that searched in English.

Nothing else was changed: no tool was added or removed, no query, and nothing
in `data/`. No question, expected call or expected value was changed.
