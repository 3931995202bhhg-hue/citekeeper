# Citation rules — where a marker goes, and when the pipeline refuses to place one

## 1. Unit of placement is the sentence, not the paragraph

A marker is attached to the sentence whose claim it supports. The pipeline splits
paragraphs into sentences with an abbreviation-aware splitter (`et al.`, `Fig.`, `Eq.`,
`Sec.`, initials, decimals) and a CJK rule that does not require a space after `。！？`.
A paragraph-level marker, the failure the challenge names, cannot be produced: there is no
code path that writes a marker at a paragraph boundary.

## 2. Insertion position

- Default: immediately before the sentence-final punctuation, outside the closing quote or
  bracket (`… 提升到 0.58[4]。`, `… improves accuracy[2].`).
- Anchor mode: when a claim hangs on one measured value or one term, the marker goes right
  after that anchor (`nDCG@10 提高了 11.4%[3]`), not at the sentence end.
- Never inside a quoted string, never inside a formula, never before a colon that
  introduces the evidence itself.

## 3. Which sentences are eligible

`needs_citation()` fires when the sentence is at least 22 characters and contains a
source cue:

- Chinese: 表明 / 显示 / 证明 / 发现 / 提出 / 认为 / 指出 / 假设 / 显著 / 提高 / 降低 /
  提升 / 达到 / 相比 / 占比 / 一致 / 有效
- English: show / find / demonstrate / suggest / report / propose / achieve / outperform /
  improve / reduce / increase / decrease / significant / evidence / according to /
  consistent with

Plus at least one of: a digit, or a sentence long enough to carry an argument (`>55` chars
Latin, `>=26` chars CJK). A pure definition or a transition sentence is not eligible.

## 4. Two ways to accept an insertion

| Signal | Threshold | Recorded as |
|---|---|---|
| content overlap — IDF-weighted share of the claim's tokens found in the entry's title (×3) and abstract (×1) | ≥ 0.45 | `basis: content overlap 0.62` |
| the claim names an author surname that exists in the library (and optionally the year) | ≥ 0.55 | `basis: author named in claim: ['grave', 'izacard']` |

Everything between the weak threshold (0.20) and these values is **reported**
(`uncertainty[kind=uncited_claim]`, `W007`), never inserted. A wrong marker costs more than
a missing one: a reviewer can add a citation, but must first notice a bad one.

`--insert none` disables both signals and only renumbers/converts/checks.

## 5. One sentence, several sources

An existing marker `[1,3]` or `(Smith, 2019; Lee, 2020)` stays one marker with several
keys; the list is rebuilt from the union, in order of first citation. Insertion adds one
key per sentence — the pipeline does not try to attach two sources to one claim, because
that is a judgement about which source supports which half of the sentence.

## 6. Numbering after edits

1. Resolve every printed marker to a library key (numeric → the manuscript's own reference
   list when present, else library order; author-year → surname + year; `\cite{key}` →
   key).
2. Walk the document once, collecting keys in order of first appearance.
3. Assign 1..N, rewrite every marker, sort the list by that order.
4. Re-check: contiguous (`N002`), no duplicates (`N001`), list in citation order (`N003`).

Renumbering runs before marker substitution, so a freshly inserted marker cannot be
mistaken for an old number and remapped twice.

## 7. Style conversion

- numeric target (GB/T 7714, IEEE): author-year markers are converted to `[n]`.
- author-year target (APA): numeric markers and `\cite{}` are converted to
  `(Family, year)` / `(Family & Family, year)` / `(Family et al., year)`; several sources
  become `(A, 2020; B, 2021)`.
- Converting in either direction is logged in `changes[]`.
