"""Pipeline: ingest -> resolve -> (propose) -> renumber -> format -> check -> write.

The order matters. Renumbering happens *after* duplicate merging and *after* any proposal
is accepted, so a single pass produces one consistent numbering; formatting reads only
merged records, so the list can never contain two rows for one paper.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from . import check as check_mod
from . import format as fmt
from .common import has_cjk, nfkc, norm_title, sha256_file, write_json, write_text
from .dedupe import find_duplicates
from .library import entry_year_int, load_library, short_title
from .manuscript import (CITE_NUM, find_citations, insert_marker, needs_citation,
                         renumber_block, read_manuscript, strip_citations)
from .match import Index, best_citation, resolve_author_year

MANUSCRIPT_EXT = {".md", ".markdown", ".txt", ".docx", ".tex", ".pdf"}
LIB_EXT = {".bib", ".bibtex", ".ris", ".enw", ".nbib", ".json"}
IGNORE_NAMES = {"task.md", "case.json", "readme.md", "result.json", "arm_manifest.json"}


# ---------------------------------------------------------------- discovery

def discover(input_dir: Path) -> dict:
    """Find the case definition, the manuscript and the library without trusting names."""
    case = {}
    for cand in (input_dir / "case.json", input_dir / "case.yaml", input_dir / "case.yml"):
        if cand.exists():
            try:
                case = json.loads(cand.read_text(encoding="utf-8-sig"))
            except Exception:                                  # noqa: BLE001
                case = {}
            break
    task_md = ""
    for name in ("task.md", "TASK.md", "instructions.md"):
        p = input_dir / name
        if p.exists():
            task_md = p.read_text(encoding="utf-8-sig", errors="replace")
            break

    # never ingest our own outputs: a previous run's results/ directory would otherwise be
    # picked up as a second library and silently double the record count
    skip_dirs = {"out", "output", "outputs", "results", "_selftest", "__pycache__", ".git"}
    files = [p for p in sorted(input_dir.rglob("*"))
             if p.is_file() and not (set(p.relative_to(input_dir).parts[:-1]) & skip_dirs)]
    manuscript, library = None, []
    for p in files:
        if p.name.lower() in IGNORE_NAMES:
            continue
        if p.suffix.lower() in MANUSCRIPT_EXT:
            score = _manuscript_score(p)
            if manuscript is None or score > _manuscript_score(manuscript):
                if manuscript is not None and manuscript.suffix.lower() in (".md", ".txt"):
                    library.append(manuscript)          # demoted: probably a notes file
                manuscript = p
        elif p.suffix.lower() in LIB_EXT:
            library.append(p)
    # a .json that is clearly not a reference library (e.g. the case itself) is dropped
    library = [p for p in library if not _looks_like_case(p)]
    return {"case": case, "task_md": task_md, "manuscript": manuscript,
            "library": library, "files": [p.name for p in files]}


def _manuscript_score(p: Path) -> float:
    name = p.name.lower()
    s = 0.0
    for kw, w in (("manuscript", 5), ("draft", 4), ("paper", 3), ("稿件", 5), ("正文", 4),
                  ("article", 3), ("essay", 3), ("doc", 1)):
        if kw in name:
            s += w
    if p.suffix.lower() == ".docx":
        s += 2
    try:
        s += min(3.0, p.stat().st_size / 40000)
    except OSError:
        pass
    return s


def _looks_like_case(p: Path) -> bool:
    if p.suffix.lower() != ".json":
        return False
    try:
        d = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:                                       # noqa: BLE001
        return True
    if isinstance(d, dict) and ("case_id" in d or "output_contract" in d):
        return True
    return False


# ---------------------------------------------------------------- resolution

def _resolve_numeric(ms, records) -> tuple[dict, list]:
    """old number -> library key, using the manuscript's own reference list when present."""
    number_to_key: dict[int, str] = {}
    unresolved: list[dict] = []
    refs = ms.refs or []
    if refs:
        for row in refs:
            key = _match_ref_text(row["text"], records)
            if key:
                number_to_key[row["number"]] = key
            else:
                unresolved.append({"number": row["number"], "reason": "list entry unmatched",
                                   "text": row["text"][:160]})
    else:
        for i, rec in enumerate(records, start=1):
            number_to_key[i] = rec["key"]
    return number_to_key, unresolved


def _match_ref_text(text: str, records) -> str | None:
    """Match a printed reference-list row to a library record (title, then DOI)."""
    t_norm = norm_title(text)
    best, best_score = None, 0.0
    for rec in records:
        title = rec.get("title") or ""
        if not title:
            continue
        if norm_title(title) and norm_title(title) in t_norm:
            return rec["key"]
        tt = set(re.findall(r"[a-z]{4,}|[\u4e00-\u9fff]{2,}", norm_title(title)))
        rt = set(re.findall(r"[a-z]{4,}|[\u4e00-\u9fff]{2,}", t_norm))
        if not tt:
            continue
        score = len(tt & rt) / len(tt)
        if score > best_score:
            best, best_score = rec["key"], score
    if best_score >= 0.6:
        return best
    doi = re.search(r"10\.\d{4,9}/[^\s,;]+", text)
    if doi:
        for rec in records:
            if rec.get("doi") and rec["doi"] in doi.group(0).lower():
                return rec["key"]
    return None


def _citation_records(ms, records, number_to_key) -> tuple[list[dict], list[dict]]:
    """Every marker in the manuscript, resolved to keys, in reading order."""
    by_key = {r["key"]: r for r in records}
    citations, unresolved = [], []
    for block in ms.paragraphs():
        for cite in find_citations(block.text):
            keys: list[str] = []
            if cite.kind == "numeric":
                for n in cite.numbers:
                    k = number_to_key.get(n)
                    if k:
                        keys.append(k)
                    else:
                        unresolved.append({"raw": cite.raw, "number": n, "block": block.index})
            elif cite.kind == "latex":
                keys = [k for k in cite.keys if k in by_key]
                for k in cite.keys:
                    if k not in by_key:
                        unresolved.append({"raw": cite.raw, "key": k, "block": block.index})
            else:
                keys = resolve_author_year(cite, records)
                if not keys:
                    unresolved.append({"raw": cite.raw, "block": block.index})
            sent = _sentence_at(block.text, cite.start)
            citations.append({
                "id": f"c{len(citations) + 1:03d}",
                "block": block.index,
                "offset": cite.start,
                "marker": cite.raw,
                "style_kind": cite.kind,
                "keys": keys,
                "claim": strip_citations(sent)[:400],
                "page_hint": None,
                "inserted_by": "author",
                "confidence": 1.0 if keys else 0.0,
            })
    return citations, unresolved


def _sentence_at(text: str, offset: int) -> str:
    """The sentence that contains ``offset``, using the same splitter as the pipeline.

    ``str.rfind(". ")`` is wrong here: it cuts inside ``et al.`` and drops the author from
    the claim, which then changes what the matcher sees.
    """
    from .common import split_sentences
    for sent, start in split_sentences(text):
        if start <= offset <= start + len(sent):
            return sent.strip()
    return text.strip()[:400]


# ---------------------------------------------------------------- proposals

def propose_citations(ms, records, index: Index, citations, policy: str = "high",
                      threshold: float = 0.45) -> tuple[list[dict], list[dict], list[dict]]:
    """Return (accepted insertions, weak proposals, claim sentences still uncited).

    Two independent signals can accept an insertion: enough shared content (IDF-weighted
    overlap) or the claim naming an author that exists in the library. Anything weaker is
    reported for a human instead of being inserted, because a wrong marker is worse than
    a missing one.
    """
    from .match import entity_candidates

    accepted, weak, uncited = [], [], []
    for block in ms.paragraphs():
        if block.kind == "heading":
            continue
        block_markers = [c["marker"] for c in citations if c["block"] == block.index]
        for sent, off in block.sentences:
            if any(m in sent for m in block_markers):
                continue
            if not needs_citation(sent):
                continue
            claim = strip_citations(sent)
            decision = best_citation(index, claim, threshold=0.20)
            ent = entity_candidates(claim, records)
            if decision["action"] == "propose" and policy in ("high", "all"):
                accepted.append({"block": block.index, "offset": off, "sentence": sent,
                                 "claim": claim[:400], "key": decision["chosen"],
                                 "confidence": decision["confidence"],
                                 "basis": f"content overlap {decision['confidence']:.2f}",
                                 "candidates": decision["candidates"]})
            elif ent and ent[0]["score"] >= 0.60 and policy in ("high", "all"):
                accepted.append({"block": block.index, "offset": off, "sentence": sent,
                                 "claim": claim[:400], "key": ent[0]["key"],
                                 "confidence": ent[0]["score"], "basis": ent[0]["basis"],
                                 "candidates": ent})
            else:
                cands = decision.get("candidates") or ent or []
                scores = [decision.get("confidence") or 0.0] + [e["score"] for e in ent]
                weak.append({"block": block.index, "claim": claim[:400],
                             "confidence": round(max(scores), 3), "candidates": cands,
                             "reason": "below insertion threshold"})
                uncited.append({"block": block.index, "text": claim[:400]})
    return accepted, weak, uncited


# ---------------------------------------------------------------- main build

def build(input_dir: Path, out_dir: Path, style: str | None = None,
          insert_policy: str = "high", log=print) -> dict:
    t0 = time.time()
    disc = discover(input_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "reports").mkdir(exist_ok=True)

    case = disc["case"] or {}
    case_id = case.get("case_id") or case.get("id") or _fallback_case_id(input_dir)
    style = fmt.normalize_style(style or case.get("style") or case.get("citation_style")
                                or case.get("reference_style")
                                or _style_from_text(disc["task_md"]) or "gbt")

    if not disc["manuscript"]:
        return _unable(out_dir, case_id, "no manuscript file (.md/.txt/.docx) found under input")

    ms = read_manuscript(disc["manuscript"])
    records, library_prov = load_library(disc["library"])
    if not records:
        return _unable(out_dir, case_id, "no reference library parsed (looked for .bib/.ris/.json)")

    ded = find_duplicates(records)
    merged = ded["records"]
    # citation keys in the manuscript may point at a record that got merged away
    alias = dict(ded["key_map"])
    index = Index(merged)

    number_to_key, unresolved_refs = _resolve_numeric(ms, merged)
    number_to_key = {n: alias.get(k, k) for n, k in number_to_key.items()}
    citations, unresolved_markers = _citation_records(ms, merged, number_to_key)

    accepted, weak, uncited = propose_citations(ms, merged, index, citations, policy=insert_policy)

    # ---- apply accepted insertions (position = end of the matched sentence)
    blocks = [b.text for b in ms.paragraphs()]
    changes = []
    auto_claims: dict[str, dict] = {}
    for acc in accepted:
        key = alias.get(acc["key"], acc["key"])
        marker = "\\cite{" + key + "}"
        bi = acc["block"]
        sent = acc["sentence"]
        i = blocks[bi].find(sent)
        if i < 0:
            i = blocks[bi].find(sent[:40])
        if i < 0:
            continue
        rewritten = insert_marker(sent, marker)
        blocks[bi] = blocks[bi][:i] + rewritten + blocks[bi][i + len(sent):]
        auto_claims[strip_citations(sent)[:80]] = {"confidence": acc["confidence"],
                                                   "basis": acc.get("basis")}
        changes.append({"type": "insert_citation", "block": bi, "key": key,
                        "marker": marker, "confidence": acc["confidence"],
                        "reason": "claim matched the entry above the insertion threshold",
                        "candidates": acc["candidates"][:3]})

    # re-scan so the numbering pass sees one document
    citations_all, _ = _citation_records(_patched_manuscript(ms, blocks), merged, number_to_key)
    order: list[str] = []
    for c in citations_all:
        for k in c["keys"]:
            k = alias.get(k, k)
            if k not in order:
                order.append(k)

    num_of = {k: i + 1 for i, k in enumerate(order)}
    for c in citations_all:
        c["keys"] = [alias.get(k, k) for k in c["keys"]]
        c["numbers"] = [num_of[k] for k in c["keys"] if k in num_of]
        hit = next((v for k, v in auto_claims.items()
                    if (c.get("claim") or "").startswith(k[:40])), None)
        if hit is not None:
            c["inserted_by"] = "auto"
            c["confidence"] = hit["confidence"]
            c["basis"] = hit.get("basis")
        else:
            c.setdefault("basis", "marker present in the manuscript")

    target_numeric = fmt.marker_style(style) == "numeric"
    old_to_new = {old: num_of[key] for old, key in number_to_key.items() if key in num_of}

    new_blocks = []
    for i, text in enumerate(blocks):
        # renumber first: the mapping only ever touches printed numeric markers, so a
        # freshly inserted \cite{key} cannot be confused with an old number
        if target_numeric and old_to_new:
            text, n_changed = renumber_block(text, old_to_new)
            if n_changed:
                changes.append({"type": "renumber", "block": i, "count": n_changed,
                                "reason": "numbers follow order of first citation"})
        if target_numeric:
            text, n_auth = _numeric_from_author_year(text, merged, num_of)
            if n_auth:
                changes.append({"type": "convert_author_year_to_numeric", "block": i,
                                "count": n_auth,
                                "reason": f"target style {style} is numeric"})
        if target_numeric:
            text = re.sub(r"\\cite\{([^}]+)\}",
                          lambda m: f"[{num_of[alias.get(m.group(1), m.group(1))]}]"
                          if alias.get(m.group(1), m.group(1)) in num_of else m.group(0), text)
        else:
            # author-year target: both printed numbers and \cite keys become (Author, year)
            text = _author_year_markers(text, number_to_key, merged, alias)
        new_blocks.append(text)

    by_key = {r["key"]: r for r in merged}
    for c in citations_all:
        if c.get("numbers") and target_numeric:
            c["marker"] = "[" + ",".join(str(n) for n in c["numbers"]) + "]"
        if not target_numeric and c.get("keys"):
            parts = [_intext_ay(by_key.get(k)) for k in c["keys"]]
            parts = [x.strip("()") for x in parts if x]
            if parts:
                c["marker"] = "(" + "; ".join(parts) + ")"
        c["style_kind"] = "numeric" if target_numeric else "author-year"

    cited_records = [r for r in merged if r["key"] in num_of]
    cited_records.sort(key=lambda r: num_of[r["key"]])
    formatted = fmt.format_reference_list(cited_records, style)

    # a printed reference row that no marker points at is a real defect the author must
    # resolve, but it never reaches the rebuilt list (that list only carries cited works)
    cited_now = {k for c in citations_all for k in c["keys"]}
    printed_keys = {alias.get(k, k) for k in number_to_key.values()}
    uncited_printed = sorted(printed_keys - cited_now)

    problems = check_mod.check_consistency({
        "citations": citations_all, "references": formatted, "library": merged,
        "dedupe": ded, "style": style, "marker_style": fmt.marker_style(style),
        "uncited_claims": uncited, "unresolved_markers": unresolved_markers,
        "uncited_reference_keys": uncited_printed,
    })
    summary = check_mod.summarize(problems)

    status = "success"
    if summary["error"] or weak or unresolved_refs or unresolved_markers:
        status = "partial"

    # ---- write artifacts
    revised = _render_manuscript(ms, new_blocks)
    refs_md = _render_reference_list(formatted, style)
    # the edited manuscript is delivered *with* its rebuilt list, so it stays editable as a
    # single document; references.md is the same list on its own
    revised_full = revised.rstrip() + "\n\n" + refs_md
    write_text(out_dir / "manuscript_revised.md", revised_full)
    if ms.fmt == "docx":
        try:
            _write_docx(ms, new_blocks, out_dir / "manuscript_revised.docx", formatted)
        except Exception as exc:                            # noqa: BLE001
            log(f"docx write skipped: {exc}")

    write_text(out_dir / "references.md", refs_md)
    write_text(out_dir / "references.bib",
               "\n\n".join(fmt.render_bibtex(r) for r in cited_records) + "\n")
    write_text(out_dir / "references.ris",
               "\n".join(fmt.render_ris(r) for r in cited_records))

    write_json(out_dir / "reports" / "dedupe.json", {
        "n_input": ded["n_in"], "n_merged_records": ded["n_out"],
        "merges": ded["decisions"], "review_pairs": ded["pending"],
        "rules": ["R1 same DOI", "R2 same arXiv id", "R3 identical title",
                  "R4 title>=0.92+same first author", "R5 title>=0.85+author+year<=1"],
    })
    write_json(out_dir / "reports" / "citations.json", {
        "style": style, "marker_style": fmt.marker_style(style),
        "n_citations": len(citations_all), "items": citations_all,
        "weak_proposals": weak,
    })
    write_json(out_dir / "reports" / "changes.json", {"n_changes": len(changes), "items": changes})
    write_json(out_dir / "reports" / "checks.json",
               {"summary": summary, "problems": problems})

    result = {
        "case_id": case_id,
        "manuscript_text": revised,
        "status": status,
        "style": style,
        "marker_style": fmt.marker_style(style),
        "statistics": {
            "blocks": len(new_blocks), "sentences": sum(len(b.sentences) for b in ms.paragraphs()),
            "citations_in_text": len(citations_all),
            "library_records_in": ded["n_in"], "library_records_merged": ded["n_out"],
            "references_listed": len(formatted),
            "duplicates_merged": len(ded["decisions"]),
            "duplicate_pairs_for_review": len(ded["pending"]),
            "citations_inserted": sum(1 for c in changes if c["type"] == "insert_citation"),
            "uncited_claim_sentences": len(uncited),
            "printed_but_uncited_references": len(uncited_printed),
            "wall_time_s": round(time.time() - t0, 2),
        },
        "citations": citations_all,
        "references": formatted,
        "dedupe": {"merges": ded["decisions"], "review": ded["pending"]},
        "changes": changes,
        "checks": {"summary": summary, "problems": problems},
        "uncertainty": _uncertainty(weak, unresolved_refs, unresolved_markers, ded),
        "limits": _limits(ms, disc, merged),
        "sources": [{"file": p.name, "sha256": sha256_file(p), "kind": "library"}
                    for p in disc["library"]] + [
                       {"file": ms.path.name, "sha256": sha256_file(ms.path),
                        "kind": "manuscript", "format": ms.fmt}],
        "outputs": {
            "manuscript": "manuscript_revised.md",
            "references_md": "references.md",
            "references_bib": "references.bib",
            "references_ris": "references.ris",
            "reports": ["reports/dedupe.json", "reports/citations.json",
                        "reports/changes.json", "reports/checks.json"],
        },
    }
    result["contract_values"], result["field_status"] = _map_contract(
        case.get("output_contract"), result)
    for name, value in (result["contract_values"] or {}).items():
        result[name] = value

    write_json(out_dir / "result.json", result)
    write_text(out_dir / "report.md", _render_report(result, formatted, problems))
    log(f"status={status} citations={len(citations_all)} refs={len(formatted)} "
        f"merged={len(ded['decisions'])} problems={summary['n_problems']}")
    return result


# ---------------------------------------------------------------- helpers

def _patched_manuscript(ms, block_texts):
    import copy

    from .common import split_sentences
    m = copy.copy(ms)
    m.blocks = copy.deepcopy(ms.blocks)
    for b, text in zip([x for x in m.blocks if x.kind in ("para", "heading")], block_texts):
        b.text = text
        b.sentences = split_sentences(text)
    return m


def _family(name: str) -> str:
    name = (name or "").strip()
    if not name:
        return "Anon."
    if "," in name:
        return name.split(",")[0].strip()
    parts = name.split()
    return parts[-1] if parts else name


def _intext_ay(rec: dict | None) -> str:
    if not rec:
        return ""
    au = rec.get("authors") or []
    if not au:
        who = "Anon."
    elif len(au) == 1:
        who = _family(au[0])
    elif len(au) == 2:
        who = f"{_family(au[0])} & {_family(au[1])}"
    else:
        who = f"{_family(au[0])} et al."
    return f"({who}, {rec.get('year') or 'n.d.'})"


def _author_year_markers(text: str, number_to_key: dict, records, alias: dict) -> str:
    """Numeric or \\cite markers -> (Author, year) when the target style is author-year."""
    by_key = {r["key"]: r for r in records}
    def cite_repl(m: re.Match) -> str:
        ay = _intext_ay(by_key.get(alias.get(m.group(1), m.group(1))))
        if not ay:
            return m.group(0)
        return _pad(m, ay)

    text = re.sub(r"\\cite\{([^}]+)\}", cite_repl, text)

    def repl(m: re.Match) -> str:
        from .manuscript import parse_number_list
        nums = parse_number_list(m.group(1))
        keys = [alias.get(number_to_key.get(n, ""), number_to_key.get(n, "")) for n in nums]
        parts = [_intext_ay(by_key.get(k)) for k in keys]
        parts = [x for x in parts if x]
        if not parts:
            return m.group(0)
        return _pad(m, "(" + "; ".join(x.strip("()") for x in parts) + ")")

    return CITE_NUM.sub(repl, text)


def _pad(m: re.Match, marker: str) -> str:
    """Latin text needs a space before "("; Chinese does not."""
    pre = m.string[m.start() - 1] if m.start() > 0 else ""
    if pre and pre.isascii() and (pre.isalnum() or pre in ")]"):
        return " " + marker
    return marker


def _numeric_from_author_year(text: str, records, num_of: dict) -> tuple[str, int]:
    """Convert (Smith et al., 2019) markers to [n] when the target style is numeric."""
    from .match import resolve_author_year
    cites = [c for c in find_citations(text) if c.kind == "author-year"]
    changed = 0
    for c in sorted(cites, key=lambda c: -c.start):
        keys = resolve_author_year(c, records)
        nums = sorted({num_of[k] for k in keys if k in num_of})
        if not nums:
            continue
        text = text[:c.start] + "[" + _compact(nums) + "]" + text[c.end:]
        changed += 1
    return text, changed


def _compact(nums: list[int]) -> str:
    return ",".join(str(n) for n in nums)


def _render_manuscript(ms, block_texts) -> str:
    out = []
    for block, text in zip(ms.paragraphs(), block_texts):
        out.append(("## " + text) if block.kind == "heading" and not text.startswith("#")
                   else text)
    return "\n\n".join(out) + "\n"


def _render_reference_list(formatted, style) -> str:
    lines = ["# References", ""]
    for row in formatted:
        lines.append(row["text"])
        lines.append("")
    return "\n".join(lines)


def _write_docx(ms, block_texts, path: Path, formatted=None) -> None:
    import docx
    doc = docx.Document()
    for block, text in zip(ms.paragraphs(), block_texts):
        if block.kind == "heading":
            doc.add_heading(text, level=1)
        else:
            doc.add_paragraph(text)
    if formatted:
        doc.add_heading("References", level=1)
        for row in formatted:
            doc.add_paragraph(row["text"])
    doc.save(str(path))


def _uncertainty(weak, unresolved_refs, unresolved_markers, ded) -> list[dict]:
    out = []
    for w in weak:
        out.append({"kind": "uncited_claim", "block": w["block"], "claim": w["claim"][:200],
                    "detail": f"best candidate scored {w['confidence']:.2f}, below the "
                              f"insertion threshold; left to the author"})
    for u in unresolved_refs:
        out.append({"kind": "unmatched_reference_row", **u})
    for u in unresolved_markers:
        out.append({"kind": "unresolved_marker", **u})
    for p in ded["pending"]:
        out.append({"kind": "duplicate_needs_review", "a": p["a"], "b": p["b"],
                    "confidence": p["confidence"], "reasons": p["reasons"]})
    return out


def _limits(ms, disc, merged) -> list[str]:
    limits = [
        "Citation *placement* inside a sentence is only proposed for sentences with a clear "
        "source cue; a sentence carrying several claims still gets one marker.",
        "Matching is lexical (IDF-weighted token overlap), not semantic: a paraphrase that "
        "shares no vocabulary with the title/abstract will not be matched.",
        "DOI resolution is offline; the pipeline validates syntax and cross-field "
        "consistency, not that the DOI resolves today.",
    ]
    if ms.fmt == "docx":
        limits.append("docx round-trip keeps paragraph text and order; styles, footnotes, "
                      "comments and tracked changes are not reproduced.")
    if not ms.refs:
        limits.append("The manuscript had no printed reference list, so numeric markers were "
                      "mapped onto library order 1..N; verify that mapping.")
    if ms.warnings:
        limits.extend(ms.warnings)
    if len(disc["library"]) == 0:
        limits.append("No library file was found; the reference list could not be rebuilt.")
    return limits


def _map_contract(contract, result) -> tuple[dict, dict]:
    if not isinstance(contract, dict) or not contract:
        contract = {"citations": "array", "references": "array", "status": "string"}
    mapping = {
        "citations": "citations", "citation": "citations", "in_text_citations": "citations",
        "assertions": "citations", "claims": "citations",
        "references": "references", "bibliography": "references",
        "reference_list": "references", "refs": "references",
        "evidence": "citations", "cited_evidence": "citations",
        "changes": "changes", "change_log": "changes", "diff": "changes",
        "checks": "checks", "issues": "checks", "problems": "checks",
        "dedupe": "dedupe", "duplicates": "dedupe",
        "uncertainty": "uncertainty", "limits": "limits",
        "sources": "sources", "status": "status", "case_id": "case_id",
        "style": "style", "statistics": "statistics",
        "answers": None,
    }
    values, field_status = {}, {}
    for name in contract:
        src = mapping.get(name)
        if src is None and name not in mapping:
            src = _guess_field(name)
        if src is None:
            src = name
        if src is None:
            values[name] = [] if str(contract[name]).endswith("array") else None
            field_status[name] = "not produced by this pipeline (no question answering)"
            continue
        if src in result and result[src] is not None:
            values[name] = result[src]
            field_status[name] = f"filled from result.{src}"
        else:
            values[name] = None
            field_status[name] = "unavailable"
    return values, field_status


# Substring fallbacks for contract field names this pipeline has never seen. The case is
# allowed to invent its own vocabulary; guessing by stem is better than emitting null.
_CONTRACT_HINTS = (
    (("citation", "citation_marker", "marker", "quote", "in_text", "引用"), "citations"),
    (("reference", "bibliograph", "ref_list", "文献"), "references"),
    (("change", "diff", "modif", "edit", "改"), "changes"),
    (("check", "issue", "problem", "valid", "audit", "问"), "checks"),
    (("dedup", "duplicate", "merge"), "dedupe"),
    (("uncertain", "ambigu", "note"), "uncertainty"),
    (("limit", "caveat"), "limits"),
    (("source", "provenance", "file"), "sources"),
    (("stat", "count", "metric"), "statistics"),
    (("manuscript", "revised", "document", "draft", "稿件", "text"), "manuscript_text"),
    (("style", "format", "规范"), "style"),
    (("status", "state"), "status"),
)


def _guess_field(name: str) -> str | None:
    low = (name or "").lower()
    for needles, target in _CONTRACT_HINTS:
        if any(n in low for n in needles):
            return target
    return None



def _style_from_text(text: str) -> str | None:
    """A style named in task.md, if any (the case file still wins)."""
    t = (text or "").lower()
    for token, style in (("gb/t", "gbt"), ("gbt", "gbt"), ("7714", "gbt"),
                         ("apa", "apa"), ("ieee", "ieee")):
        if token in t:
            return style
    return None


def _fallback_case_id(input_dir: Path) -> str:
    return input_dir.name or "case"


def _unable(out_dir: Path, case_id: str, reason: str) -> dict:
    result = {"case_id": case_id, "status": "unable", "reason": reason,
              "limits": [reason], "citations": [], "references": [], "changes": [],
              "checks": {"summary": {"error": 1, "warning": 0, "info": 0,
                                     "n_problems": 1, "by_code": {"U001": 1}},
                         "problems": [{"code": "U001", "level": "error", "message": reason,
                                       "hint": "provide a manuscript and a library"}]},
              "uncertainty": [], "sources": [], "statistics": {}}
    write_json(out_dir / "result.json", result)
    return result


def _render_report(result, formatted, problems) -> str:
    st = result["statistics"]
    lines = [f"# Citation report — {result['case_id']}", "",
             f"- status: **{result['status']}**",
             f"- style: `{result['style']}` ({result['marker_style']})",
             f"- citations in text: {st.get('citations_in_text')}",
             f"- references listed: {st.get('references_listed')}",
             f"- library records: {st.get('library_records_in')} -> "
             f"{st.get('library_records_merged')} after merging",
             f"- duplicates merged: {st.get('duplicates_merged')}",
             f"- inserted citations: {st.get('citations_inserted')}",
             f"- problems: {result['checks']['summary']}", "",
             "## Reference list", ""]
    lines += [r["text"] for r in formatted]
    lines += ["", "## Problems", ""]
    if not problems:
        lines.append("None.")
    for p in problems:
        lines.append(f"- `{p['code']}` ({p['level']}) {p['message']}" +
                     (f" — hint: {p['hint']}" if p.get("hint") else ""))
    return "\n".join(lines) + "\n"
