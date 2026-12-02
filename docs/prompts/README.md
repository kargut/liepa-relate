# Prompts

These are the prompts used to build liepa-relate with an AI coding assistant.
They are kept in the repository so the build can be followed and repeated.

## How to use them

1. Give the assistant one prompt at a time, in the order below.
2. Read what it produced before moving on. Each prompt ends with a
   "Done when" list to check against.
3. Commit after each prompt, so every step is a separate commit.

Every prompt assumes the assistant has read `docs/project.md` and
`docs/prompts/00-conventions.md` first. Each prompt says so at the top.

## Step 1: sample data

| Order | Prompt | Produces |
|---|---|---|
| 1 | `step-1-1-catalogue.md` | Categories and products of the shop |
| 2 | `step-1-2-links-and-jobs.md` | Alternatives, companions and repair jobs |
| 3 | `step-1-3-supplier-price-lists.md` | Four suppliers, their price lists, and the mapping to products |
| 4 | `step-1-4-validate.md` | A validation script and a data README |

## Step 2: the Relate store

| Order | Prompt | Produces |
|---|---|---|
| 1 | `step-2-1-relate-setup.md` | Relate installed, a smoke test, and notes on what it supports |
| 2 | `step-2-2-graph-schema.md` | The exact graph schema and the mapping from CSV columns |
| 3 | `step-2-3-loader.md` | The loader and the store file |
| 4 | `step-2-4-verify-store.md` | The queries, a verification script, example answers and the README |

Step 2.1 can stop the work: if Relate does not install on the machine, nothing
after it applies as written.

Later steps (MCP tools, test questions, demo) get their own prompts when Step 2
is finished and checked.
