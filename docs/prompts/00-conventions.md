# Conventions for all prompts

Read this file and `docs/project.md` before starting any prompt. These rules
apply to every step unless a prompt says otherwise.

## What the data is

All data in this project is invented for a demo. It describes a fictional home
repair shop in Latvia and four fictional factories in China. Do not use the
name of any real company, brand or product line. The supplier names are fixed
below; do not change them or invent others.

## Folder layout

```
data/
  assumptions.csv     fixed demo exchange rates, duty and VAT
  catalogue/          the shop's own data (public side)
  suppliers/          who the suppliers are
  pricelists/source/  hand-written table of what each supplier sells
  pricelists/raw/     the price lists as each supplier sends them
  mapping/            which supplier item is which shop product
scripts/              Python scripts
```

## Identifiers

| Thing | Pattern | Example |
|---|---|---|
| Category | `C` + 2 digits | `C03` |
| Product | `P` + 3 digits | `P017` |
| Supplier | `S` + 1 digit | `S2` |
| Job | `J` + 2 digits | `J04` |
| Price list | `PL-<supplier>-<yyyy-mm>` | `PL-S2-2026-09` |

Identifiers never change once assigned and are never reused.

## The four suppliers

| Id | Name | City | Sells mainly | Currency | Delivery terms |
|---|---|---|---|---|---|
| S1 | Demo Factory Foshan Tile & Stone | Foshan | Tiles and tiling materials | USD | FOB |
| S2 | Demo Factory Yiwu General Hardware | Yiwu | Fasteners, hand tools, small hardware | CNY | EXW |
| S3 | Demo Factory Ningbo Paint & Sealants | Ningbo | Paints, sealants, building chemicals | USD | FOB |
| S4 | Demo Factory Linyi Boards & Flooring | Linyi | Boards, flooring, and a broad general range | USD | CIF |

## CSV files written by us

These rules are for the files under `data/catalogue`, `data/suppliers` and
`data/mapping`. The raw supplier price lists deliberately break some of them
(see the Step 1.3 prompt).

- UTF-8 without a byte order mark, comma separated, LF line endings.
- First row is the header. Column names are lower case with underscores.
- Decimal point is a dot. No thousands separators.
- Dates are `YYYY-MM-DD`.
- Quote a field only when it contains a comma, a quote or a line break.
- An empty field means "not applicable". Required columns are never empty.

## Language

- Product, category and job names are stored twice: `name_lv` in Latvian and
  `name_en` in English.
- Latvian names use correct diacritics (ā č ē ģ ī ķ ļ ņ š ū ž) and the
  nominative singular: "skrūve", not "skrūves".
- If you are not sure of a Latvian trade term, do not guess silently. Use your
  best candidate and list it in your final report so a native speaker can
  check it.
- Supplier item descriptions are in English only, written the way a factory
  export price list would write them.

## Units

Use these codes in every `unit` column: `gab` (piece), `m`, `m2`, `kg`, `l`,
`iepak` (pack).

## Money

- Retail prices are in EUR and include Latvian VAT.
- Supplier prices are in the supplier's currency from the table above.
- Exchange rates, freight and duty are fixed demo assumptions kept in one
  file, never real or current values.

## Code

- Python 3.11 or newer, standard library only. No third-party packages and no
  network access. The exceptions are `relate-db` from Step 2 on and `mcp`
  from Step 3 on, both pinned in `requirements.txt`. A prompt names any
  further exception.
- Scripts are deterministic. Anything random uses a fixed seed, so running a
  script twice gives byte-identical output.
- Scripts are run from the repository root.
- No virtual environments. Packages are installed with `pip` into the Python
  already on the machine.

## Scope

Do only what the prompt asks. Do not start the loader, the database or the MCP
server; those are later steps. If something in a prompt is ambiguous or seems
wrong, say so in your final report and take the simplest reading.

## Final report

End each prompt with a short report: the files you created, the row counts,
any Latvian terms you were unsure of, and anything you had to decide that the
prompt did not settle.
