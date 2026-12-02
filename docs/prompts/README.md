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

## Step 3: the MCP server

| Order | Prompt | Produces |
|---|---|---|
| 1 | `step-3-1-mcp-setup.md` | The MCP SDK installed, a smoke test, and notes on how the server reaches Relate |
| 2 | `step-3-2-public-tools.md` | The server with the six customer tools |
| 3 | `step-3-3-owner-tools.md` | The three owner tools, the security document and the leak test |
| 4 | `step-3-4-tests-and-docs.md` | Unit tests, the tool reference, the connection guide and the README |

## Step 4: test questions

| Order | Prompt | Produces |
|---|---|---|
| 1 | `step-4-1-question-set.md` | 30 questions, their known answers, and a call log in the server |
| 2 | `step-4-2-blind-run.md` | The answers of an assistant that sees only the questions and the tools |
| 3 | `step-4-3-score-and-improve.md` | Scores, a review of every failure, improved descriptions and a results document |

Step 4.2 is not run like the others. It goes to a new session that has the
server connected and has seen nothing else of the project, once per role. The
prompt starts with instructions for the person. After Step 4.3 changes the
tool descriptions, run Step 4.2 again under new run names and score again.

The demo recording gets its own prompt when Step 4 is finished and checked.
