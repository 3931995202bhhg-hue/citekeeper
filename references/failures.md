# Failure handling

The rule everywhere below: report, do not guess. A partial result that says what is missing
is worth more than a complete-looking one that invented a volume number.

| Situation | Detection | Behaviour | Where the reader sees it |
|---|---|---|---|
| No manuscript file | discovery finds no `.md/.txt/.docx/.tex` | `status: unable`, `U001`, exit code 3 | `result.json`, CLI stdout |
| No library file | discovery finds no `.bib/.ris/.json` | `status: unable`, `U001` | same |
| Library file unparsable | parser raises | file listed in `sources` with 0 records; if all fail → `unable` | `sources`, `limits` |
| Manuscript has no printed reference list but uses `[1]` markers | `ms.refs` empty | numbers are mapped onto library order 1..N, **stated in `limits`** | `limits`, `changes` |
| Printed reference row matches no record | title/DOI matching < 0.6 | row kept in `uncertainty[kind=unmatched_reference_row]` | `uncertainty`, `status: partial` |
| Marker has no target | `E001`/`E002`/`E003` | error level, blocks `success` | `checks`, `status: partial` |
| Author–year marker with an unknown surname/year | no library hit | `E003`, marker left as written | `checks` |
| Duplicate pair below threshold | similarity 0 < c < 0.80 | both records kept, `W006`, `dedupe.review` | `checks`, `dedupe` |
| Record with no DOI/venue/publisher/URL | all four empty | `W005` "possibly fabricated" | `checks` |
| Journal record without volume/issue | `entry_type=journal` and both empty | `W004`; the rendered entry simply omits the field | `checks`, `references` |
| `.docx` with tables/footnotes | python-docx exposes paragraphs only | warning in `limits`; text is not invented | `limits` |
| `.docx` writer fails | exception | caught, `.md` output still written | `limits`, CLI log |
| Encrypted/corrupt library | read error | file skipped, noted in `sources` | `sources` |
| Scanned PDF | not a supported manuscript format | `unable` with a clear reason — this skill does not OCR | `result.json` |
| Very large manuscript | paragraph count | linear pass; no truncation, only `statistics` grows | `statistics` |
| Repeated run | — | deterministic: identical inputs give identical ids and bodies (only `wall_time_s` differs) | `scripts/selftest.py` |

## Exit codes

| Code | Meaning |
|---|---|
| 0 | `success` or `partial` — a result was written |
| 3 | `unable` — nothing to work on; `result.json` still written with the reason |

## What the agent should do with a warning

- `W001` uncited list entry: ask whether the entry belongs; do not delete a reference the
  author put there without a reason.
- `W002`/`W003`/`W004`: fill from a real source. If no source is reachable, leave the field
  empty and keep the warning — an invented volume is worse than a gap.
- `W005`: treat as fabricated until confirmed. A record with no locator at all is the
  signature of a hallucinated bibliography.
- `W006`: compare the two titles and the first authors; merge only with a reason.
- `W007`: the sentence asserts something and nothing in the library supports it. Say so in
  the answer rather than attaching an unrelated reference.
- `W008`: an auto-inserted citation scored below 0.45; confirm it against the abstract.
- `W009`: mixed conventions; re-running with an explicit `--style` converts them.
