# Running the minimal example

From the skill root (the directory containing `SKILL.md`):

```bash
python scripts/cli.py run --input examples/min-call --out /tmp/min-call-out
python scripts/selftest.py examples/min-call
```

Input is three files — `case.json`, `manuscript.md`, `library.bib` — and the library
deliberately contains one duplicate pair (the NeurIPS record and an arXiv-flavoured copy
with a volume and a DOI).

What the run produces (illustrative output, not a graded case result):

| Artifact | What to look at |
|---|---|
| `result.json` | `statistics.library_records_in = 4` → `library_records_merged = 2`; `citations` has three rows; `checks.summary` is `{error: 0, warning: 0, info: 1}` |
| `references.md` | two entries, numbered `[1]` and `[2]`, GB/T 7714-2015 |
| `reports/dedupe.json` | the merge reasons: `R3 identical normalised title` and `R1 same DOI …` |
| `reports/citations.json` | per-marker `basis`: `marker present in the manuscript` / `author named in claim: ['karpukhin']` |

The single `info` is `W002` (no DOI on the surviving Lewis record after merging — the DOI
came from the duplicate, which was folded in; the survivor is the more complete record).

`templates/example-result.json` is the verbatim `result.json` of this run.
