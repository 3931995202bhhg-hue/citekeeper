# Dedupe rules

The pipeline merges only when a named rule fires, and every merge carries its rule,
confidence and the two titles, so the decision can be re-derived by hand.

| Rule | Test | Confidence | Why it is safe |
|---|---|---|---|
| `R1` | DOI equal after normalisation (prefix `https://doi.org/`, `doi:` stripped, lowercased) | 1.00 | a DOI identifies one work |
| `R2` | same arXiv id, one side is a journal/conference record | 0.97 | preprint → published version of the same paper |
| `R3` | normalised title identical (NFKC, punctuation and a/an/the removed, case-folded) | 0.95 | typography varies, the title does not |
| `R4` | title token Jaccard ≥ 0.92 **and** same first author | 0.90 | near-identical title, same person |
| `R5` | title Jaccard ≥ 0.85 **and** same first author **and** \|Δyear\| ≤ 1 | 0.80 | a revised/submitted version of one paper |

Merge threshold is 0.80. Pairs between 0.0 and 0.80 that share any signal are returned in
`dedupe.review` (`W006`) with both titles, so a human decides.

## What is deliberately *not* merged

- **Same author, different title.** R4/R5 require the *title* to agree; two papers by the
  same group in the same year are the classic false merge.
- **A survey whose title starts with the original title.** `Attention Is All You Need` vs
  `Attention Is All You Need: A Survey of Transformer Architectures` scores Jaccard ≈ 0.7
  and different authors — reported, not merged. (This exact pair is in the demo library.)
- **Chinese title vs English title with nothing else in common.** The tokens do not
  intersect, so R3–R5 cannot fire; if a shared DOI or arXiv id exists, R1/R2 does the job.
  Without one, the pair is reported for a human — a bilingual gazetteer would be a guess.
- **Same title, different year and different first author.** No rule fires.

## Merge mechanics

The record that survives is the most complete one (DOI, venue, volume, issue, pages,
publisher counted). Missing fields are filled from the dropped records; populated fields
are never overwritten. The surviving record keeps:

```
merged_from: [{key, title, source_file, reasons[], confidence}, …]
merged_reasons: ["R1 same DOI 10.48550/arxiv.2302.07842"]
merged_confidence: 1.0
```

All dropped keys are aliased to the survivor, so a manuscript that cited the preprint key
still resolves after the merge.

## Why this ordering

R1/R2 are identity rules — they can bridge a Chinese record and an English one, and a
preprint and its published version. R3–R5 are similarity rules and therefore require
author agreement. Running identity first means the similarity rules see fewer near-misses
(a merged pair is not compared again), which is also why transitive groups resolve to the
most complete record rather than to the first one seen.
