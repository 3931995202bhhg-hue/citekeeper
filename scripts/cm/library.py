"""Reference-library ingestion: BibTeX, RIS, CSL-JSON and generic JSON.

Every source is normalised into one record shape so that dedupe, formatting and
consistency checks only ever see one vocabulary:

    {key, entry_type, title, authors[], year, container, volume, issue, pages,
     doi, isbn, url, publisher, abstract, language, source_file, source_index, raw}

Parsing never invents a field. A missing volume stays missing (``None``) and is reported
later by ``check`` instead of being guessed from the DOI.
"""
from __future__ import annotations

import re
from pathlib import Path

from .common import arxiv_id, detex, has_cjk, nfkc, norm_doi, norm_title, read_json

JOURNAL_TYPES = {"article", "journal", "jarticle", "magazine"}
CONF_TYPES = {"inproceedings", "conference", "cp", "paper-conference", "proceedings"}
BOOK_TYPES = {"book", "monograph", "edited-book"}
THESIS_TYPES = {"phdthesis", "mastersthesis", "thesis"}
REPORT_TYPES = {"techreport", "report"}
WEB_TYPES = {"misc", "online", "webpage", "electronic", "www"}
PREPRINT_TYPES = {"unpublished", "preprint"}

TYPE_MARK = {
    "journal": "J", "conference": "C", "book": "M", "thesis": "D",
    "report": "R", "web": "EB/OL", "preprint": "Z", "other": "Z",
}

RIS_TYPE = {
    "JOUR": "journal", "JFULL": "journal", "MGZN": "journal", "EJOUR": "journal",
    "CONF": "conference", "CPAPER": "conference", "BOOK": "book", "EDBOOK": "book",
    "THES": "thesis", "RPRT": "report", "ELEC": "web", "WEB": "web",
    "UNPB": "preprint", "GEN": "other",
}


def blank(key: str = "") -> dict:
    return {
        "key": key, "entry_type": "other", "title": "", "authors": [], "year": None,
        "container": "", "volume": "", "issue": "", "pages": "", "doi": None,
        "isbn": "", "url": "", "publisher": "", "abstract": "", "language": "",
        "source_file": "", "source_index": -1, "raw": {},
    }


def _clean(rec: dict) -> dict:
    """Strip TeX markup that survived parsing so the rendered list is plain text."""
    rec["title"] = detex(rec.get("title") or "")
    rec["authors"] = [detex(a) for a in (rec.get("authors") or []) if detex(a)]
    rec["container"] = detex(rec.get("container") or "")
    rec["publisher"] = detex(rec.get("publisher") or "")
    rec["abstract"] = detex(rec.get("abstract") or "")
    return rec


# ---------------------------------------------------------------- bibtex

def _balanced(text: str, i: int) -> tuple[str, int]:
    """Return the {...} block starting at i (i points at the brace) and the next index."""
    depth = 0
    start = i
    while i < len(text):
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1:i], i + 1
        i += 1
    return text[start + 1:], len(text)


def _split_fields(body: str) -> list[str]:
    parts, depth, cur = [], 0, []
    for ch in body:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]


def parse_bibtex(text: str, source_file: str = "") -> list[dict]:
    out: list[dict] = []
    for m in re.finditer(r"@(\w+)\s*\{", text):
        etype = m.group(1).lower()
        if etype in {"comment", "preamble", "string"}:
            continue
        body, _ = _balanced(text, m.end() - 1)
        fields: dict[str, str] = {}
        key = ""
        chunks = _split_fields(body)
        if chunks:
            head = chunks[0]
            if "=" not in head:
                key = head.strip()
                chunks = chunks[1:]
        for chunk in chunks:
            if "=" not in chunk:
                continue
            name, value = chunk.split("=", 1)
            name = name.strip().lower()
            value = value.strip().strip(",").strip()
            if value.startswith("{") and value.endswith("}"):
                value = value[1:-1]
            value = value.strip().strip('"')
            fields[name] = nfkc(re.sub(r"\s+", " ", value))
        rec = blank(key)
        rec["source_file"] = source_file
        rec["source_index"] = len(out)
        rec["raw"] = fields
        rec["entry_type"] = _guess_type(etype, fields)
        rec["title"] = fields.get("title", "")
        rec["authors"] = _authors(fields.get("author", ""), bib=True)
        rec["year"] = _year(fields.get("year") or fields.get("date"))
        rec["container"] = (fields.get("journal") or fields.get("journaltitle")
                            or fields.get("booktitle") or fields.get("publisher") or "")
        rec["volume"] = fields.get("volume", "")
        rec["issue"] = fields.get("number") or fields.get("issue") or ""
        rec["pages"] = (fields.get("pages") or "").replace("--", "-").replace("—", "-")
        rec["doi"] = norm_doi(fields.get("doi"))
        rec["isbn"] = fields.get("isbn", "")
        rec["url"] = fields.get("url", "")
        rec["publisher"] = fields.get("publisher", "")
        rec["abstract"] = fields.get("abstract", "")
        rec["language"] = "zh" if has_cjk(rec["title"]) else "en"
        out.append(_clean(rec))
    return out


def _guess_type(etype: str, fields: dict) -> str:
    if etype in JOURNAL_TYPES:
        return "journal"
    if etype in CONF_TYPES:
        return "conference"
    if etype in BOOK_TYPES:
        return "book"
    if etype in THESIS_TYPES:
        return "thesis"
    if etype in REPORT_TYPES:
        return "report"
    if etype in WEB_TYPES:
        return "web"
    if etype in PREPRINT_TYPES:
        return "preprint"
    if fields.get("journal") or fields.get("journaltitle"):
        return "journal"
    if fields.get("booktitle"):
        return "conference"
    return "other"


# ---------------------------------------------------------------- ris

RIS_TAG = re.compile(r"^([A-Z][A-Z0-9])\s{2}-\s?(.*)$")


def parse_ris(text: str, source_file: str = "") -> list[dict]:
    out: list[dict] = []
    rec: dict[str, list[str]] | None = None
    for line in text.splitlines():
        m = RIS_TAG.match(line.rstrip())
        if not m:
            continue
        tag, value = m.group(1), m.group(2).strip()
        if tag == "TY":
            rec = {"TY": [value]}
        elif tag == "ER":
            if rec is not None:
                out.append(_clean(_ris_record(rec, source_file, len(out))))
            rec = None
        elif rec is not None:
            rec.setdefault(tag, []).append(value)
    if rec:
        out.append(_clean(_ris_record(rec, source_file, len(out))))
    return out


def _ris_record(rec: dict, source_file: str, idx: int) -> dict:
    r = blank((rec.get("ID") or [f"ris{idx + 1}"])[0])
    r["source_file"] = source_file
    r["source_index"] = idx
    r["raw"] = rec
    r["entry_type"] = RIS_TYPE.get((rec.get("TY") or ["GEN"])[0], "other")
    r["title"] = (rec.get("TI") or rec.get("T1") or [""])[0]
    r["authors"] = _authors(" and ".join(rec.get("AU", []) + rec.get("A1", [])))
    r["year"] = _year((rec.get("PY") or rec.get("Y1") or [""])[0])
    r["container"] = (rec.get("JO") or rec.get("JF") or rec.get("T2")
                      or rec.get("BT") or [""])[0]
    r["volume"] = (rec.get("VL") or [""])[0]
    r["issue"] = (rec.get("IS") or [""])[0]
    r["pages"] = (rec.get("SP") or [""])[0] + (
        "-" + (rec.get("EP") or [""])[0] if rec.get("EP") else "")
    r["pages"] = r["pages"].strip("-")
    r["doi"] = norm_doi((rec.get("DO") or [""])[0])
    r["url"] = (rec.get("UR") or [""])[0]
    r["publisher"] = (rec.get("PB") or [""])[0]
    r["abstract"] = (rec.get("AB") or [""])[0]
    r["language"] = "zh" if has_cjk(r["title"]) else "en"
    return r


# ---------------------------------------------------------------- json / csl

def parse_csl(items: list, source_file: str = "") -> list[dict]:
    out = []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        r = blank(it.get("id") or it.get("key") or f"ref{i + 1}")
        r["source_file"] = source_file
        r["source_index"] = i
        r["raw"] = it
        r["title"] = nfkc(it.get("title") or it.get("name") or "")
        r["entry_type"] = _csl_type(it.get("type", ""))
        r["authors"] = _csl_authors(it.get("author") or it.get("authors") or [])
        r["year"] = _year(_csl_year(it.get("issued") or it.get("year")))
        r["container"] = nfkc(it.get("container-title") or it.get("journal")
                              or it.get("container") or it.get("booktitle") or "")
        r["volume"] = str(it.get("volume") or "")
        r["issue"] = str(it.get("issue") or it.get("number") or "")
        pages = it.get("page") or it.get("pages") or ""
        r["pages"] = str(pages).replace("--", "-").replace("—", "-")
        r["doi"] = norm_doi(it.get("DOI") or it.get("doi"))
        r["isbn"] = str(it.get("ISBN") or it.get("isbn") or "")
        r["url"] = it.get("URL") or it.get("url") or ""
        r["publisher"] = nfkc(it.get("publisher") or "")
        r["abstract"] = nfkc(it.get("abstract") or "")
        r["language"] = "zh" if has_cjk(r["title"]) else "en"
        out.append(_clean(r))
    return out


def _csl_type(t: str) -> str:
    t = (t or "").lower()
    if "article" in t and "conference" not in t:
        return "journal"
    if "conference" in t or "proceedings" in t:
        return "conference"
    if "book" in t:
        return "book"
    if "thesis" in t:
        return "thesis"
    if "report" in t:
        return "report"
    if "web" in t or "post" in t:
        return "web"
    return "other"


def _csl_authors(a) -> list[str]:
    out = []
    if isinstance(a, str):
        return _authors(a)
    for x in a if isinstance(a, list) else []:
        if isinstance(x, str):
            out.append(nfkc(x))
        elif isinstance(x, dict):
            if x.get("literal"):
                out.append(nfkc(x["literal"]))
            else:
                fam = nfkc(x.get("family") or "")
                giv = nfkc(x.get("given") or "")
                out.append(f"{fam}, {giv}".strip(", ") if fam else giv)
    return [x for x in out if x]


def _csl_year(v) -> str:
    if isinstance(v, dict):
        parts = (v.get("date-parts") or [[None]])[0]
        return str(parts[0]) if parts and parts[0] else ""
    return str(v or "")


# ---------------------------------------------------------------- shared bits

def _authors(raw: str, bib: bool = False) -> list[str]:
    raw = nfkc(raw)
    if not raw:
        return []
    if bib:
        parts = [p.strip() for p in re.split(r"\s+and\s+", raw) if p.strip()]
    elif ";" in raw:
        parts = [p.strip() for p in raw.split(";") if p.strip()]
    elif raw.count(",") >= 2 and not re.search(r"[A-Z]\.\s*[A-Z]\.", raw):
        parts = [p.strip() for p in raw.split(",") if p.strip()]
    else:
        parts = [p.strip() for p in re.split(r"\s+and\s+|;", raw) if p.strip()]
    out = []
    for p in parts:
        p = p.replace("{", "").replace("}", "").strip()
        if not p:
            continue
        if has_cjk(p):
            out.append(p)
        elif bib and "," in p:                      # "Vaswani, Ashish" -> "Ashish Vaswani"
            fam, giv = [x.strip() for x in p.split(",", 1)]
            out.append(f"{giv} {fam}".strip())
        else:
            out.append(p)
    return out


def _year(v) -> str:
    if not v:
        return ""
    m = re.search(r"(19|20)\d{2}", str(v))
    return m.group(0) if m else ""


def entry_year_int(rec: dict) -> int | None:
    try:
        return int(rec.get("year") or 0) or None
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- loader

SUFFIX = {".bib": "bibtex", ".bibtex": "bibtex", ".ris": "ris", ".json": "json",
          ".enw": "ris", ".txt": "auto", ".nbib": "ris"}


def load_library(paths: list[Path]) -> tuple[list[dict], list[dict]]:
    """Load every recognisable library file; returns (records, provenance)."""
    records: list[dict] = []
    prov: list[dict] = []
    for path in paths:
        kind = SUFFIX.get(path.suffix.lower(), "auto")
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        try:
            if kind == "bibtex" or text.lstrip().startswith("@"):
                recs = parse_bibtex(text, path.name)
            elif kind == "ris" or re.search(r"^TY\s{2}-", text, re.M):
                recs = parse_ris(text, path.name)
            elif kind == "json":
                data = read_json(path)
                items = data if isinstance(data, list) else (
                    data.get("items") or data.get("references") or data.get("entries") or [])
                recs = parse_csl(items, path.name)
            else:
                recs = []
        except Exception as exc:                      # noqa: BLE001 - reported, not raised
            prov.append({"file": path.name, "kind": kind, "error": f"{type(exc).__name__}: {exc}",
                         "records": 0})
            continue
        for r in recs:
            r.setdefault("source_file", path.name)
        records.extend(recs)
        prov.append({"file": path.name, "kind": kind, "records": len(recs),
                     "sha256_hint": len(text)})
    return records, prov


def dedupe_keys(records: list[dict]) -> dict[str, str]:
    """key -> canonical key, tolerant to duplicated or empty BibTeX keys."""
    seen: dict[str, str] = {}
    fix: dict[str, str] = {}
    for i, r in enumerate(records):
        key = (r.get("key") or "").strip()
        if not key or key in seen:
            key = f"{key or 'ref'}_{i + 1}"
            r["key"] = key
        seen[key] = key
        fix[r["key"]] = key
    return fix


def short_title(rec: dict, n: int = 48) -> str:
    t = (rec.get("title") or "").strip()
    return t if len(t) <= n else t[: n - 1] + "…"


__all__ = ["load_library", "parse_bibtex", "parse_ris", "parse_csl", "TYPE_MARK",
           "entry_year_int", "short_title", "dedupe_keys", "blank", "norm_title",
           "arxiv_id", "JOURNAL_TYPES"]

