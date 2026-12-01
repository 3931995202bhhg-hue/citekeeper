"""Claim -> reference matching.

The question is narrow on purpose: *given one sentence of the manuscript and the local
library, which entries could the author have meant, and why?* Everything is lexical and
explainable, so a reviewer can disagree with the ranking by reading the matched terms
instead of trusting a score.

``score`` = share of the claim's information (IDF-weighted) that the entry contains,
with title terms counting three times abstract terms. 0 means "no shared content",
1 would mean the entry repeats the claim verbatim.
"""
from __future__ import annotations

import math
import re

from .common import tokens
from .library import short_title


class Index:
    def __init__(self, records: list[dict]):
        self.records = records
        self.title_tok = [set(tokens(r.get("title") or "")) for r in records]
        self.abs_tok = [set(tokens(r.get("abstract") or "")) for r in records]
        self.author_tok = [set(tokens(" ".join((r.get("authors") or [])[:3]))) for r in records]
        df: dict[str, int] = {}
        for tsets in (self.title_tok, self.abs_tok):
            for ts in tsets:
                for t in ts:
                    df[t] = df.get(t, 0) + 1
        n = max(1, len(records))
        self.idf = {t: math.log((n + 1) / (c + 0.5)) for t, c in df.items()}
        self.default_idf = math.log(n + 1)

    def _idf(self, t: str) -> float:
        return self.idf.get(t, self.default_idf)

    def rank(self, claim: str, top_k: int = 5, year_hint: str | None = None) -> list[dict]:
        ct = set(tokens(claim))
        if not ct:
            return []
        total = sum(self._idf(t) for t in ct) or 1.0
        out = []
        for i, rec in enumerate(self.records):
            matched_title = ct & self.title_tok[i]
            matched_abs = (ct & self.abs_tok[i]) - matched_title
            matched_auth = ct & self.author_tok[i]
            gain = (3.0 * sum(self._idf(t) for t in matched_title)
                    + 1.0 * sum(self._idf(t) for t in matched_abs)
                    + 0.5 * sum(self._idf(t) for t in matched_auth))
            score = min(1.0, gain / (3.0 * total))
            if year_hint and str(rec.get("year") or "") == year_hint:
                score = min(1.0, score * 1.08)
            if score <= 0:
                continue
            out.append({
                "key": rec.get("key"),
                "title": short_title(rec, 90),
                "year": rec.get("year"),
                "score": round(score, 4),
                "matched_title_terms": sorted(matched_title)[:12],
                "matched_abstract_terms": sorted(matched_abs)[:8],
                "matched_author_terms": sorted(matched_auth)[:4],
            })
        out.sort(key=lambda r: -r["score"])
        return out[:top_k]


def best_citation(index: Index, claim: str, threshold: float = 0.18,
                  propose_at: float = 0.32) -> dict:
    """One decision record per claim: propose, or say why nothing was proposed.

    ``propose_at`` was calibrated on real manuscripts: a claim that mentions five of a
    title's distinctive words lands around 0.33, while unrelated sentences stay below
    0.15. It is a documented threshold, not a hidden one.
    """
    ranked = index.rank(claim, top_k=3)
    if not ranked:
        return {"action": "none", "reason": "claim shares no content token with any entry",
                "candidates": []}
    top = ranked[0]
    if top["score"] < threshold:
        return {"action": "none",
                "reason": f"best candidate scores {top['score']:.3f} < threshold {threshold}",
                "candidates": ranked}
    action = "propose" if top["score"] >= propose_at else "propose_weak"
    return {"action": action, "chosen": top["key"], "confidence": top["score"],
            "candidates": ranked}


AUTHOR_YEAR_HEAD = re.compile(r"^([A-Z][A-Za-z'\-]+)")


def resolve_author_year(cite, records: list[dict]) -> list[str]:
    """Map a (Smith et al., 2019) marker onto library keys by surname + year."""
    hits = []
    names = []
    for a in cite.authors:
        names.extend(AUTHOR_YEAR_HEAD.findall(a))
    for rec in records:
        if cite.year and str(rec.get("year") or "") != cite.year:
            continue
        fams = [x.split(",")[0].split()[-1].lower() for x in (rec.get("authors") or []) if x]
        if any(n.lower() in fams for n in names):
            hits.append(rec.get("key"))
    return hits


# ---------------------------------------------------------------- entity signal

COMMON_CAPS = set("""The This That These Those We Our It Its In On For With However Also
Table Figure Fig Section Sec Eq Equation Data Results Methods Introduction Abstract Author
Note Here There They Their But And Or If When Where Which Who What How Why RAG DPR BM25
LLM LLMs GPT BERT CNN RNN QA NLP AI""".split())

YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
CAP_RE = re.compile(r"\b([A-Z][a-z]{2,}|[A-Z]{2,})\b")


def claim_entities(claim: str) -> tuple[set, set]:
    names = {w for w in CAP_RE.findall(claim) if w not in COMMON_CAPS and len(w) > 2}
    years = {m.group(0) for m in YEAR_RE.finditer(claim or "")}
    return names, years


def _surnames(rec: dict) -> set:
    out = set()
    for a in rec.get("authors") or []:
        if "," in a:
            out.add(a.split(",")[0].strip().lower())
        parts = [p for p in re.sub(r",", " ", a).split() if p]
        if parts:
            out.add(parts[-1].lower())
    return out


def entity_candidates(claim: str, records: list[dict], top_k: int = 3) -> list[dict]:
    """Citations implied by naming an author (and optionally a year) in the text.

    Lexical overlap cannot see that "Izacard 与 Grave 的结论" points at a paper whose
    title never repeats those words. Naming the author is the author's own clue, so it is
    scored separately and explained instead of being folded into the token score.
    """
    names, years = claim_entities(claim)
    if not names:
        return []
    low = {n.lower() for n in names}
    lower_claim = (claim or "").lower()
    out = []
    for rec in records:
        hit = low & _surnames(rec)
        if not hit:
            continue
        year_hit = bool(years) and str(rec.get("year") or "") in years
        # A first-author match is much stronger than a co-author match: when two papers
        # share a co-author, only the one the sentence names first should win.
        first = _surnames({"authors": (rec.get("authors") or [])[:1]})
        first_hit = bool(hit & first)
        score = (0.88 if year_hit else 0.65) if first_hit else (0.72 if year_hit else 0.50)
        basis = ("first author named in claim: " if first_hit else "co-author named in claim: ") \
            + str(sorted(hit))
        if year_hit:
            basis += f" + year {sorted(years & {str(rec.get('year'))})}"
        pos = min((lower_claim.find(h) if lower_claim.find(h) >= 0 else 10 ** 6) for h in hit)
        out.append({"key": rec.get("key"), "score": score, "basis": basis,
                    "position": pos, "title": short_title(rec, 90),
                    "year": rec.get("year")})
    out.sort(key=lambda r: (-r["score"], r.get("position", 0)))
    return out[:top_k]
