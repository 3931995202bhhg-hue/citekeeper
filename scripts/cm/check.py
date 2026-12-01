"""Consistency checks with stable codes.

Two audiences: the agent (while working, to see what still needs fixing) and the reviewer
(to see what the pipeline proved). Every problem carries a ``hint`` and, where possible,
the locator of the object it is about.
"""
from __future__ import annotations


def _p(code: str, level: str, message: str, hint: str = "", **loc) -> dict:
    row = {"code": code, "level": level, "message": message, "hint": hint}
    row.update({k: v for k, v in loc.items() if v is not None})
    return row


def numbering_problems(numbers: list[int]) -> list[dict]:
    """N-series: the list itself must be 1..N with no repeats."""
    out = []
    seen: dict[int, int] = {}
    for n in numbers:
        seen[n] = seen.get(n, 0) + 1
    for n, c in sorted(seen.items()):
        if c > 1:
            out.append(_p("N001", "error", f"number [{n}] appears {c} times in the list",
                          "re-run renumber; duplicated numbers usually mean a merge went wrong",
                          number=n))
    if not numbers:
        return out
    expected = set(range(1, max(numbers) + 1))
    missing = sorted(expected - set(numbers))
    if missing:
        out.append(_p("N002", "error", f"numbering has gaps: missing {missing[:10]}",
                      "numbers must be contiguous from 1", missing=missing[:20]))
    if numbers and numbers != sorted(numbers):
        out.append(_p("N003", "error", "reference list is not in citation order",
                      "numeric styles require the list ordered by first citation"))
    return out


def check_consistency(state: dict) -> list[dict]:
    """state: {citations, references, library, dedupe, style, uncited_claims}."""
    problems: list[dict] = []
    style = state.get("style", "gbt")
    numeric = state.get("marker_style") == "numeric"

    refs = state.get("references") or []
    numbers = [r["number"] for r in refs if r.get("number")]
    if numeric:
        problems.extend(numbering_problems(numbers))

    cited_keys = set()
    for c in state.get("citations") or []:
        keys = c.get("keys") or []
        if not keys:
            problems.append(_p(
                "E001", "error", f"citation {c.get('marker')!r} resolves to no library entry",
                "map the marker onto a key, or drop it from the manuscript",
                block=c.get("block"), sentence_id=c.get("id")))
            continue
        cited_keys.update(keys)

    lib_keys = {r.get("key") for r in state.get("library") or []}
    for k in sorted(cited_keys - lib_keys):
        problems.append(_p("E002", "error", f"cited key {k!r} is absent from the merged library",
                           "the manuscript cites a source the library does not contain"))
    for key in state.get("uncited_reference_keys") or []:
        problems.append(_p("W001", "warning",
                           f"reference {key!r} is printed in the manuscript's list but no "
                           f"marker points at it",
                           "cite it, or remove it from the list; the rebuilt list only keeps "
                           "cited works", key=key))

    for rec in state.get("library") or []:
        key = rec.get("key")
        if not rec.get("doi"):
            # a conference paper rarely has a DOI; that is not a defect, just a weaker
            # locator than a DOI, so it is reported at info level rather than warning
            level = "info" if rec.get("entry_type") in ("conference", "book", "preprint") \
                else "warning"
            problems.append(_p("W002", level, f"{key}: no DOI",
                               "verify the record by title/venue before publishing the list",
                               key=key))
        if not rec.get("year"):
            problems.append(_p("W003", "warning", f"{key}: no publication year",
                               "year is required by every target standard", key=key))
        if rec.get("entry_type") == "journal" and not (rec.get("volume") or rec.get("issue")):
            problems.append(_p("W004", "warning", f"{key}: journal entry without volume/issue",
                               "fill from the publisher page; do not guess", key=key))
        if not (rec.get("doi") or rec.get("container") or rec.get("publisher")
                or rec.get("url") or rec.get("isbn")):
            problems.append(_p("W005", "warning",
                               f"{key}: no DOI, venue, publisher or URL — fabricated or incomplete?",
                               "an entry with no resolvable locator cannot be verified", key=key))

    for pend in (state.get("dedupe") or {}).get("pending") or []:
        problems.append(_p("W006", "warning",
                           f"possible duplicate not merged: {pend['a']} / {pend['b']} "
                           f"({pend['confidence']}): {'; '.join(pend['reasons'])}",
                           "review the pair; merging is a decision, not a guess",
                           a=pend["a"], b=pend["b"]))

    for c in state.get("uncited_claims") or []:
        problems.append(_p("W007", "warning",
                           f"claim with no citation: block {c['block']} "
                           f"{c['text'][:60]!r}",
                           "attach a source or explicitly mark it as the author's own result",
                           block=c["block"], sentence_id=c.get("id")))

    for c in state.get("citations") or []:
        conf = c.get("confidence")
        if conf is not None and conf < 0.20 and c.get("inserted_by") == "auto":
            problems.append(_p("W008", "warning",
                               f"auto citation {c.get('marker')} has low match confidence {conf}",
                               "confirm the claim–reference pair or remove it",
                               sentence_id=c.get("id")))

    kinds = {c.get("style_kind") for c in state.get("citations") or [] if c.get("style_kind")}
    if len(kinds) > 1:
        problems.append(_p("W009", "warning",
                           f"mixed in-text citation styles: {sorted(kinds)}",
                           "pick one convention and convert the others"))

    for m in state.get("unresolved_markers") or []:
        problems.append(_p("E003", "error",
                           f"author–year marker {m['raw']!r} matches no entry",
                           "add the missing reference or fix the year/author",
                           block=m.get("block")))
    return problems


def summarize(problems: list[dict]) -> dict:
    counts = {"error": 0, "warning": 0, "info": 0}
    for p in problems:
        counts[p["level"]] = counts.get(p["level"], 0) + 1
    return {"n_problems": len(problems), **counts,
            "by_code": _by_code(problems)}


def _by_code(problems: list[dict]) -> dict:
    out: dict[str, int] = {}
    for p in problems:
        out[p["code"]] = out.get(p["code"], 0) + 1
    return dict(sorted(out.items()))
