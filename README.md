# citekeeper

A deterministic citation-management skill for manuscripts: it splits claims at sentence
level, binds each citation to a verbatim evidence span, keeps in-text numbers and the
reference list in sync, merges duplicate library records with explainable rules, and
renders GB/T 7714-2015 / APA 7 / IEEE.

Built for the Playground challenge **写作04｜参考文献与引用管理**
(`product-arena-03-429cc14d`).

## What it does

| Requirement | Mechanism |
|---|---|
| place the citation on the right sentence | sentence-level locator (abbreviation-aware, CJK punctuation aware); insertion needs either content overlap ≥0.32 or an author named in the claim |
| keep numbering in sync | one renumbering pass over the merged document: rewrite markers, list order and cross-references together; `N001–N003` verify contiguity, uniqueness, citation order |
| merge duplicates cleanly | five named rules (DOI / arXiv / identical title / title+first author / title+author+year), each with confidence and reasons; near-misses are reported, never merged |
| check that it supports the claim | every marker stores a `basis`; unmatched claims go to `uncertainty`; records with no resolvable locator are flagged |

## Quick start

```bash
python scripts/cli.py run --input /input --out /app/output
python scripts/selftest.py examples/min-call     # determinism + numbering invariants
python scripts/compare.py --input /input         # control comparison, stages off vs on
```

`result.json` carries the contract fields, the citations with their basis, the formatted
reference list, the change log and the consistency checks.

## Layout

```
SKILL.md                 the skill contract (when to use, commands, checks, limits)
scripts/cli.py           run | scan | dedupe | check | fmt
scripts/compare.py       control comparison
scripts/selftest.py      determinism + numbering invariants
scripts/cm/              implementation (library, manuscript, dedupe, match, format, check, build)
references/              field dictionary, citation rules, dedupe rules, style map, failure matrix
templates/               result schema + one worked example
examples/min-call/       minimal input that runs end to end
environment/resources.yaml
```

## Inputs

- Manuscript: `.md`, `.txt`, `.docx`, `.tex`, `.pdf` (text layer only)
- Library: `.bib`, `.ris`, `.enw`, `.nbib`, `.json` (CSL-JSON), RefWorks / EndNote / CNKI
  tagged text (`RT`/`A1`/`T1`/…), and `.csv` / `.xlsx` exports

## Honest limits

Lexical matching (IDF-weighted token overlap) plus an author-name signal — not embeddings.
Chinese claim against an English-only title is weak by construction. DOI checks are
offline. `.docx` keeps paragraph text and order but not styles/footnotes. No OCR.

## License

MIT for the code and documentation; quoted paper fragments remain the property of their
authors.
