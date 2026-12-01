# Field dictionary — `result.json`

Every field below is produced by `scripts/cli.py run`. Nothing is invented: when a value
cannot be derived it is `null` and the reason appears in `field_status`, `limits` or
`uncertainty`.

## Top level

| Field | Type | Meaning |
|---|---|---|
| `case_id` | string | from `case.json` (`case_id`/`id`), else the input directory name |
| `status` | string | `success` \| `partial` \| `unable` — see the rule below |
| `style` | string | resolved target style: `gbt`, `apa`, `ieee` |
| `marker_style` | string | `numeric` or `author-year` — which convention the text now uses |
| `statistics` | object | counts (see below) |
| `citations` | array | one row per in-text marker |
| `references` | array | the formatted list, in citation order |
| `dedupe` | object | `{merges, review}` — applied and merely suspected merges |
| `changes` | array | every edit made to the manuscript |
| `checks` | object | `{summary, problems}` |
| `uncertainty` | array | items a human must decide |
| `limits` | array of strings | what this run could not do |
| `sources` | array | input files with `sha256`, so the run can be reproduced |
| `outputs` | object | relative paths of the artifacts |
| `contract_values` | object | `output_contract` field → value actually filled |
| `field_status` | object | `output_contract` field → how it was filled |

**Status rule.** `unable` if no manuscript or no library could be read. `partial` if there
is any error-level problem, any unresolved marker/reference row, or any weak proposal left
for a human. Otherwise `success`.

## `citations[]`

| Field | Meaning |
|---|---|
| `id` | `c001`, `c002`, … in reading order |
| `block` | paragraph index (0-based) in the revised manuscript |
| `sentence_id` / `claim` | the sentence the marker belongs to, citations stripped |
| `marker` | the marker as it appears after the run, e.g. `[3]` |
| `keys` | library keys this marker resolves to |
| `numbers` | printed numbers after renumbering (numeric styles) |
| `style_kind` | `numeric` \| `author-year` \| `latex` as found |
| `inserted_by` | `author` (already present) or `auto` (added by this run) |
| `confidence` | 1.0 for author markers; for auto insertions the match score |
| `basis` | *why* this key: `content overlap 0.62` / `author named in claim: ['grave']` |

## `references[]`

| Field | Meaning |
|---|---|
| `key` | canonical library key after merging |
| `number` | printed number (numeric styles), `null` for author-year |
| `text` | the fully formatted entry in the target style |

## `dedupe.merges[]`

`{a, b, a_title, b_title, confidence, reasons[], action}` — `reasons` names the rule
(`R1 same DOI …`), so a reader can re-derive the decision without trusting the number.

## `changes[]`

`{type, block, key?, marker?, count?, confidence?, reason, candidates?}` where `type` is
`insert_citation`, `renumber` or `convert_author_year_to_numeric`.

## `checks.problems[]`

`{code, level, message, hint, block?, key?, number?, sentence_id?}` — codes are documented
in `SKILL.md` and `references/failures.md`.

## `statistics`

`blocks`, `sentences`, `citations_in_text`, `library_records_in`,
`library_records_merged`, `references_listed`, `duplicates_merged`,
`duplicate_pairs_for_review`, `citations_inserted`, `uncited_claim_sentences`,
`wall_time_s`.
