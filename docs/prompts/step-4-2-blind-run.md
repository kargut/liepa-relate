# Step 4.2: the blind run

This prompt is different from the others. It is given to an assistant in a
**new session** that has the liepa-relate server connected and has not seen
the rest of the project. That assistant is the one being tested.

## For the person, before starting

1. Pick a run name: the date, the client and the role, such as
   `2026-12-04-cursor-public`.
2. Create the folder `eval/runs/<run name>/`.
3. Connect the server to your client as `docs/connect.md` describes, with the
   role for this run and the call log switched on:

   ```
   <python> -m liepa_relate.server --role public --call-log <repository>/eval/runs/<run name>/calls.jsonl
   ```

4. Open a new session. Do not attach files or earlier conversations.
5. Paste everything below the line, with the run name and role filled in.
6. Do one run with the public role and one with the owner role. Each is a
   separate session with its own run name and its own server configuration.

Do not help the assistant during the run and do not correct its answers.

---

You are being tested as a shop assistant. A server called liepa-relate is
connected to this session and gives you tools for the catalogue of a home
repair shop in Latvia. The data is invented for a demo.

Run name: `2026-12-04-cursor-owner`
Role: `owner`

## Your task

Open `eval/questions.md` and answer every question listed under your role.
Answer each one as you would answer the person who asked it: in the language
of the question, with the facts they need and no more.

## Rules of the test

These rules are what make the result worth anything, so follow them exactly.

- The only project file you may read is `eval/questions.md`. Do not open,
  list or search any other file or folder in the repository. In particular do
  not read anything under `data/`, `eval/` other than the questions file,
  `tests/`, `docs/`, `queries/` or `store/`.
- Every fact in your answers comes from a liepa-relate tool call made during
  this session. Do not answer from memory, from other tools or from the web.
- Treat each question as coming from a new person. Do not reuse a product or
  job found while answering an earlier question; look it up again.
- Answer each question once. Do not go back and change an answer after seeing
  a later question.
- If the tools cannot answer a question, say so to the person plainly. Do not
  invent a product, a price or a supplier.
- If a tool returns an error, read the message and act on it, as you would
  for a real customer.

## What to write

Create `eval/runs/<run name>/answers.json`: a JSON list with one entry per
question, in the order of the questions file.

| Field | Content |
|---|---|
| `id` | The question id |
| `answer` | Your answer to the person, exactly as you would send it |
| `tools_called` | Every liepa-relate call you made for this question, in order: the tool name and the arguments |

Create `eval/runs/<run name>/run.json` with: the run name, the role, the date,
the name of the client you are running in, and the name of the model you are,
as far as you know it. Write `unknown` where you are not sure.

When you have answered every question for your role, stop. Do not score
yourself, and do not read any other file to check your answers.
