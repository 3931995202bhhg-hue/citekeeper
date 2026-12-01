---
name: citekeeper
description: >
  Manage citations in a real manuscript: place markers on the sentence that needs the
  source, keep in-text numbering and the reference list in sync after inserts/deletes,
  merge duplicate library records (preprint vs published, Chinese vs English title, two
  database exports), convert BibTeX/RIS/CSL-JSON into GB/T 7714-2015, APA 7 or IEEE, and
  check claim-by-claim that each citation actually supports the sentence it sits on.
  Use when a task mentions 参考文献, 引用管理, 引用插入, 编号更新, 文献去重, 格式转换,
  GB/T 7714, APA, IEEE, BibTeX, RIS, citation-consistency, reference list cleanup, or when
  /input/case.json supplies a manuscript plus a reference library and expects
  /app/output/result.json. Deterministic scripts do the mechanical work; the agent only
  decides style and reviews the flagged items.
version: 1.0.0
license: MIT
---

# citekeeper

Citation management fails in four specific places, and each one is mechanised here rather
than left to a prompt:

| Failure | What citekeeper does |
|---|---|
| **挂得对** — a marker on the wrong sentence, or a whole paragraph cited | matches claim→entry, inserts at the end of the *specific* sentence or after a named anchor, and reports the basis (content overlap vs author named in claim) |
| **编得顺** — numbers drift after edits | one renumbering pass over the merged document; printed markers, list order and gaps are checked (`N001`–`N003`) |
| **收得净** — the same paper appears three times | five named merge rules with confidence and reasons; near-misses are *reported*, never silently merged |
| **对得上** — the citation does not support the sentence | per-citation evidence basis, author/year resolution, and mismatch warnings |

## The one command that always produces a result

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python "$SKILL_DIR/scripts/cli.py" run --input /input --out /app/output
```

It reads `/input/case.json` (case id, `output_contract`, style), finds the manuscript and
the library by content rather than by filename, and writes:

| Path | Contents |
|---|---|
| `/app/output/result.json` | `case_id`, honest `status`, every `output_contract` field (also hoisted to the top level), citations, references, changes, checks, uncertainty, limits, sources |
| `/app/output/manuscript_revised.md` | the manuscript with markers inserted/renumbered |
| `/app/output/manuscript_revised.docx` | same, when the input was `.docx` |
| `/app/output/references.md` | the reference list in the target style |
| `/app/output/references.bib`, `references.ris` | the same list for the author's tool |
| `/app/output/reports/*.json` | `dedupe`, `citations`, `changes`, `checks` — the audit trail |
| `/app/output/report.md` | one-page human summary |

`status` is `success` only when nothing blocks; `partial` when something needs a human
(low-confidence match, unmatched reference row, unresolved marker); `unable` when the
material cannot be read at all. Partial is the honest outcome, not a failure.

## Options that matter

```bash
--style gbt|apa|ieee      # default: case.json style, else prose in task.md, else gbt
--insert high|all|none    # default high: only confident insertions (>=0.45 overlap or
                          # an author named in the claim); weak matches are reported
```

`--insert none` is the right call when the manuscript's citations are already complete and
you only need renumbering, dedupe, conversion and checking.

## What the checks mean (read `result.json -> checks`)

| Code | Level | Meaning | What to do |
|---|---|---|---|
| `E001` | error | a marker resolves to no library entry | map it or drop it; the run is not success while it stands |
| `E002` | error | the text cites a key the library does not contain | add the record or fix the marker |
| `E003` | error | author–year marker matches nothing | add the reference or fix year/author |
| `N001`–`N003` | error | duplicate numbers / gaps / list out of citation order | re-run `run`; report if it persists |
| `W001` | warning | a list entry is never cited | cite it or move it out of the list |
| `W002` | warning/info | no DOI (info for conference/book) | verify by title+venue |
| `W003`/`W004` | warning | missing year / journal without volume | fill from the publisher page; never guess |
| `W005` | warning | no DOI, venue, publisher or URL — possibly fabricated | confirm or remove |
| `W006` | warning | duplicate pair below the merge threshold | human decision; both records are kept |
| `W007` | warning | claim sentence with no citation | attach a source or mark as the author's own result |
| `W008` | warning | auto-inserted citation has low confidence | confirm or drop it |
| `W009` | warning | mixed in-text conventions | pick one; `run` converts numeric↔author-year automatically |

## Workflow when the case is not trivial

1. `run` — get a complete first pass and the issue list (one command, no network).
2. Read `result.json -> checks.summary`. Errors must be fixed; warnings are judgement.
3. For an unmatched reference row (`unresolved_reference_row` in `uncertainty`), fix the
   library record (a typo in the year is the usual cause) and `run` again.
4. For a claim the pipeline refused to cite (`uncertainty[kind=uncited_claim]`), either add
   the record to the library (then `run` again) or leave the sentence uncited and say so in
   the answer — that is the honest outcome when the library has no source for it.
5. Re-run `run`; it is deterministic, so a second run on unchanged inputs reproduces
   `result.json` byte for byte except `statistics.wall_time_s`.

## Input contract

`/input/case.json` — the only required file. Recognised keys: `case_id`, `style` /
`citation_style`, `output_contract` (field → type), `manuscript`, `library`,
`target_language`. Unknown keys are ignored, never interpreted as data.

`/input/task.md` — free text; a style name in it (`GB/T 7714`, `APA`, `IEEE`) is honoured
when `case.json` does not name one.

Manuscript: `.md`, `.txt`, `.docx`, `.tex`. Library: `.bib`, `.ris`, `.enw`, `.nbib`,
`.json` (CSL-JSON or a list of records). Both are discovered recursively; a `.json` that
looks like a case file is not mistaken for a library.

## Honest limits

- Matching is lexical (IDF-weighted token overlap) plus an author-name signal. A paraphrase
  that shares no vocabulary with the title/abstract and names no author will not be matched;
  it is reported as `uncited_claim` instead of being guessed.
- Chinese claim ↔ English reference matching is weak by construction: the token sets do not
  intersect. Author names, years and any shared Latin terms are the bridge.
- DOI checks are offline: syntax and cross-field consistency, not live resolution.
- `.docx` round-trip preserves paragraph text and order; styles, footnotes, comments and
  tracked changes are not reproduced (stated in `limits`).
- APA sentence case lowercases proper nouns that are not acronyms; GB/T and IEEE are not
  affected.

## Files

```
SKILL.md                      this file
scripts/cli.py                run | scan | dedupe | check | fmt
scripts/compare.py            control comparison (stages off vs on)
scripts/selftest.py           determinism + numbering invariants
scripts/cm/                   implementation (library, manuscript, dedupe, match, format, check, build)
references/field-dictionary.md
references/citation-rules.md  placement and insertion rules
references/dedupe-rules.md    the five merge rules and why they stop where they do
references/style-map.md       field mapping per target standard
references/failures.md        exception handling matrix
templates/result.schema.json  schema for result.json
templates/example-result.json one worked example (illustrative, not a case result)
examples/min-call/            minimal input + what the run produces
environment/resources.yaml    pinned runtime and bundled resources
```
