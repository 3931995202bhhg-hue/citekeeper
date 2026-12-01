# Style map — one record, three renderings

Input is the normalised record (`title`, `authors[]`, `year`, `container`, `volume`,
`issue`, `pages`, `doi`, `entry_type`, …). Nothing is re-parsed at render time, so a field
that is missing stays missing in every style instead of appearing in one.

## Document type → mark

| `entry_type` | GB/T 7714-2015 | IEEE | APA 7 |
|---|---|---|---|
| `journal` | `[J]` | journal article | journal article |
| `conference` | `[C]//` | `in Proceedings…` | conference paper |
| `book` | `[M]` | book | book |
| `thesis` | `[D]` | thesis | thesis |
| `report` | `[R]` | report | report |
| `web` | `[EB/OL]` | web | webpage |
| `preprint` | `[Z]` | preprint | preprint |
| other | `[Z]` | generic | generic |

## Authors

| Style | 1 author | 2 | 3 | >3 (or >6 for IEEE) |
|---|---|---|---|---|
| GB/T | `LEWIS P` | `LEWIS P, PEREZ E` | `LEWIS P, PEREZ E, PIKTUS A` | `…, et al` (Chinese: `…, 等`) |
| APA | `Lewis, P.` | `Lewis, P., & Perez, E.` | `Lewis, P., Perez, E., & Piktus, A.` | list all up to 20, then `… & Last, X.` |
| IEEE | `P. Lewis` | `P. Lewis and E. Perez` | `P. Lewis, E. Perez, and A. Piktus` | first 6, then `et al.` |

Chinese names are kept as written (no initials). TeX accents are decoded before rendering
(`{O\u{g}}uz` → `Oğuz`), because a raw `\u{g}` in a reference list is a defect.

## Field order

**GB/T 7714-2015**

```
[1] AUTHOR A, AUTHOR B, AUTHOR C, et al. Title[J]. Journal, year, volume(issue): pages. DOI: 10.xxxx/yyy.
[2] AUTHOR A. Title[C]//Proceedings name. Publisher, year: pages.
[3] AUTHOR A. Title[M]. Publisher, year.
[4] AUTHOR A. Title[D]. Institution, year.
[5] AUTHOR A. Title[EB/OL]. (year)[引用日期]. URL.
```

**APA 7**

```
Author, A. A., & Author, B. B. (year). Title in sentence case. Journal, volume(issue), pages. https://doi.org/10.xxxx/yyy
```

**IEEE**

```
[1] A. Author, "Title," Journal, vol. 12, no. 3, pp. 45–67, 2020, doi: 10.xxxx/yyy.
```

## Punctuation and character notes

- Page ranges: GB/T and APA use an en dash `–`; IEEE uses a hyphen `-`.
- GB/T closes every segment with a full stop and joins journal/volume with a comma.
- APA does not italicise here (plain text output); italics are a typesetting step, and the
  field data is unchanged either way.
- Chinese text keeps Chinese punctuation: `：` and `，` are protected from NFKC folding, so
  only Latin punctuation is normalised.

## What is not attempted

- CSL processor semantics (et-al-use-first, disambiguation of `2020a/2020b`). Two papers by
  the same author in the same year both stay as `2020`; the list keeps them as separate
  entries and `W006`/`W001` surface the ambiguity.
- Locale-specific date formats beyond `[引用日期]` in GB/T.
- Retaining the author's own citation keys in the printed list (keys live in
  `references[].key` and the BibTeX export).
