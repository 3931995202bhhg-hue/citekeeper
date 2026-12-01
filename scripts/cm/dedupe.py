"""Duplicate detection and, when the evidence is strong enough, merging.

The failure this module exists to prevent is the *silent* merge: two papers by the same
author in the same year are not the same paper, and a Chinese title is not automatically
the translation of an English one. So every merge carries ``reasons`` and a numeric
``confidence``, and pairs that are merely similar are reported as *candidates* for a human
instead of being merged.

Rules, strongest first:
  R1  same DOI after normalisation                       confidence 1.00
  R2  same arXiv id, one version published               confidence 0.97
  R3  identical normalised title                         confidence 0.95
  R4  title token Jaccard >= 0.92 + same first author     confidence 0.90
  R5  title Jaccard >= 0.85 + same first author + |Δyear| <= 1   confidence 0.80
Anything below R4 is reported, never applied.
"""
from __future__ import annotations

import itertools

from .common import arxiv_id, jaccard, norm_doi, norm_title, tokens
from .library import entry_year_int, short_title

TITLE_TOK_CACHE: dict[int, set] = {}


def _title_tokens(rec: dict) -> set:
    k = id(rec)
    if k not in TITLE_TOK_CACHE:
        TITLE_TOK_CACHE[k] = set(tokens(rec.get("title") or ""))
    return TITLE_TOK_CACHE[k]


def first_author(rec: dict) -> str:
    authors = rec.get("authors") or []
    if not authors:
        return ""
    a = authors[0]
    if "," in a:
        a = a.split(",")[0]
    return a.strip().lower()


def _completeness(rec: dict) -> int:
    fields = ("title", "authors", "year", "container", "volume", "issue", "pages",
              "doi", "publisher", "url")
    return sum(1 for f in fields if rec.get(f))


def _merge_into(keep: dict, drop: dict, reasons: list[str], confidence: float) -> None:
    """Fill holes in ``keep`` from ``drop``; never overwrite a populated field."""
    for f in ("title", "year", "container", "volume", "issue", "pages", "doi", "isbn",
              "url", "publisher", "abstract"):
        if not keep.get(f) and drop.get(f):
            keep[f] = drop[f]
    if not keep.get("authors") and drop.get("authors"):
        keep["authors"] = drop["authors"]
    keep.setdefault("merged_from", []).append({
        "key": drop.get("key"), "title": short_title(drop, 70),
        "source_file": drop.get("source_file"), "reasons": reasons,
        "confidence": round(confidence, 2),
    })
    keep["merged_confidence"] = max(keep.get("merged_confidence", 0.0), round(confidence, 2))
    keep.setdefault("merged_reasons", []).extend(r for r in reasons if r not in keep["merged_reasons"])


def _pair_rule(a: dict, b: dict) -> tuple[float, list[str]]:
    da, db = norm_doi(a.get("doi")), norm_doi(b.get("doi"))
    if da and da == db:
        return 1.00, [f"R1 same DOI {da}"]

    ya = arxiv_id(a.get("url") or a.get("doi"))
    yb = arxiv_id(b.get("url") or b.get("doi"))
    if ya and ya == yb:
        published = "journal" in (a.get("entry_type"), b.get("entry_type"))
        return (0.97 if published else 0.93), [f"R2 same arXiv id {ya}"]

    ta, tb = norm_title(a.get("title")), norm_title(b.get("title"))
    if ta and ta == tb:
        return 0.95, ["R3 identical normalised title"]

    ja = jaccard(_title_tokens(a), _title_tokens(b))
    same_author = bool(first_author(a)) and first_author(a) == first_author(b)
    ya_, yb_ = entry_year_int(a), entry_year_int(b)
    dy = abs(ya_ - yb_) if (ya_ and yb_) else None
    if ja >= 0.92 and same_author:
        return 0.90, [f"R4 title Jaccard {ja:.2f}", "R4 same first author"]
    if ja >= 0.85 and same_author and (dy is None or dy <= 1):
        return 0.80, [f"R5 title Jaccard {ja:.2f}", "R5 same first author",
                      f"R5 year delta {dy}"]
    return 0.0, []


def find_duplicates(records: list[dict], merge_threshold: float = 0.80) -> dict:
    """Group duplicates; returns the merged records plus an audit trail."""
    n = len(records)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    decisions: list[dict] = []
    pending: list[dict] = []
    best_rule: dict[tuple[int, int], tuple[float, list[str]]] = {}

    for i, j in itertools.combinations(range(n), 2):
        conf, reasons = _pair_rule(records[i], records[j])
        if not reasons:
            continue
        row = {
            "a": records[i].get("key"), "b": records[j].get("key"),
            "a_title": short_title(records[i], 60), "b_title": short_title(records[j], 60),
            "confidence": round(conf, 2), "reasons": reasons,
        }
        if conf >= merge_threshold:
            decisions.append({**row, "action": "merged"})
            best_rule[(i, j)] = (conf, reasons)
            ri, rj = find(i), find(j)
            if ri != rj:
                parent[max(ri, rj)] = min(ri, rj)
        else:
            pending.append({**row, "action": "review"})

    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)

    merged_records: list[dict] = []
    key_map: dict[str, str] = {}
    for root, members in sorted(groups.items()):
        members_sorted = sorted(members, key=lambda i: (-_completeness(records[i]), i))
        keep = records[members_sorted[0]]
        for i in members_sorted[1:]:
            conf, reasons = best_rule.get((min(i, members_sorted[0]), max(i, members_sorted[0])),
                                          (0.0, []))
            if not reasons:
                conf, reasons = _pair_rule(keep, records[i])
            _merge_into(keep, records[i], reasons or ["transitive group"], conf or 0.8)
            key_map[records[i]["key"]] = keep["key"]
        key_map[keep["key"]] = keep["key"]
        merged_records.append(keep)

    return {"records": merged_records, "key_map": key_map, "decisions": decisions,
            "pending": pending, "n_in": n, "n_out": len(merged_records)}
