"""Manuscript ingestion: paragraphs, sentences, existing citation markers, reference list.

Supported inputs: Markdown / plain text / LaTeX-ish .tex is not parsed for layout but its
text is read, and .docx through python-docx. A .docx round-trip keeps paragraph order and
text; styles, footnotes and tracked changes are *not* preserved, which is reported in
``limits`` rather than hidden.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .common import has_cjk, nfkc, split_sentences

CITE_NUM = re.compile(r"\[\s*(\d+(?:\s*[,;，、\-–—]\s*\d+)*)\s*\]")
CITE_LATEX = re.compile(r"\\(?:cite|citep|citet|parencite|textcite|autocite)\*?\{([^}]+)\}")
CITE_AUTHOR_YEAR = re.compile(
    r"\(([A-Z][^()]{1,90}?(?:19|20)\d{2}[a-z]?"
    r"(?:\s*[;,]\s*[^()]{1,90}?(?:19|20)\d{2}[a-z]?)*)\)"
)
REF_HEADING = re.compile(
    r"^(?:#{1,6}\s*)?(?:references?|bibliography|works cited|参考文献|引用文献|文献列表)\s*:?\s*$",
    re.I,
)
REF_ENTRY = re.compile(r"^\s*(?:\[(\d+)\]|(\d+)[.)])\s+(.*\S)\s*$")


@dataclass
class Block:
    index: int
    text: str
    kind: str = "para"            # para | heading | refs
    start: int = 0                # offset in the flattened manuscript text
    sentences: list = field(default_factory=list)


@dataclass
class Citation:
    raw: str
    kind: str                     # numeric | author-year | latex
    start: int                    # offset inside the block text
    end: int
    numbers: list = field(default_factory=list)
    authors: list = field(default_factory=list)
    year: str = ""
    keys: list = field(default_factory=list)


@dataclass
class Manuscript:
    path: Path
    fmt: str
    blocks: list
    refs: list                    # [{number, text}] from an existing list, if any
    ref_block_index: int | None
    text: str                     # flattened: blocks joined by "\n\n"
    warnings: list = field(default_factory=list)

    def paragraphs(self):
        return [b for b in self.blocks if b.kind in ("para", "heading")]


# ---------------------------------------------------------------- readers

def read_manuscript(path: Path) -> Manuscript:
    suffix = path.suffix.lower()
    if suffix == ".docx":
        blocks, warnings = _read_docx(path)
        fmt = "docx"
    elif suffix == ".pdf":
        blocks, warnings = _read_pdf(path)
        fmt = "pdf"
    elif suffix in {".md", ".markdown", ".txt", ".tex"}:
        blocks, warnings = _read_text(path)
        fmt = suffix.lstrip(".")
    else:
        raise ValueError(f"unsupported manuscript format: {suffix}")

    ref_idx, refs = _extract_reference_list(blocks)
    if ref_idx is not None:
        drop = {ref_idx} | {r["block"] for r in refs}
        blocks = [b for b in blocks if b.index not in drop]
        for i, b in enumerate(blocks):
            b.index = i

    offset = 0
    for b in blocks:
        b.start = offset
        b.sentences = split_sentences(b.text)
        offset += len(b.text) + 2
    text = "\n\n".join(b.text for b in blocks)
    return Manuscript(path=path, fmt=fmt, blocks=blocks, refs=refs,
                      ref_block_index=ref_idx, text=text, warnings=warnings)


def _read_text(path: Path) -> tuple[list[Block], list[str]]:
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    warnings = []
    if raw.lstrip().startswith("%") and path.suffix.lower() == ".tex":
        warnings.append("LaTeX source: markup is flattened; \\cite keys are still parsed")
    blocks = []
    for chunk in re.split(r"\n\s*\n", raw):
        t = nfkc(chunk)
        if not t:
            continue
        kind = "heading" if re.match(r"^(#{1,6}\s|\d+(\.\d+)*\s+[A-Z\u4e00-\u9fff])", t) else "para"
        blocks.append(Block(index=len(blocks), text=t, kind=kind))
    return blocks, warnings


def _read_pdf(path: Path) -> tuple[list[Block], list[str]]:
    """Extract the text layer of a PDF manuscript.

    A PDF has no paragraph objects, so blocks are reconstructed from blank-line
    separated runs, with the page number kept as a locator. A PDF without a text layer
    is reported as ``unable`` upstream rather than OCR'd.
    """
    try:
        import fitz                                   # type: ignore
    except Exception:
        try:
            import pymupdf as fitz                    # type: ignore
        except Exception:
            raise RuntimeError("pymupdf is required to read a PDF manuscript") from None
    doc = fitz.open(str(path))
    blocks: list[Block] = []
    warnings = []
    empty_pages = 0
    for pno in range(doc.page_count):
        text = doc[pno].get_text("text") or ""
        if not text.strip():
            empty_pages += 1
        for chunk in re.split(r"\n\s*\n", text):
            for line in _reflow(chunk):
                t = nfkc(line)
                if t:
                    blocks.append(Block(index=len(blocks), text=t,
                                        kind="heading" if _looks_heading(t) else "para"))
    if not blocks:
        raise RuntimeError("the PDF has no text layer (scanned document?)")
    if empty_pages:
        warnings.append(f"{empty_pages}/{doc.page_count} PDF page(s) had no text layer")
    warnings.append("PDF manuscript: blocks are reflowed from the text layer; columns and "
                    "footnotes are not preserved")
    doc.close()
    return blocks, warnings


def _reflow(chunk: str) -> list[str]:
    """Join wrapped lines into paragraphs; a short line ends a paragraph."""
    out, cur = [], []
    for raw in chunk.split("\n"):
        line = raw.strip()
        if not line:
            continue
        cur.append(line)
        if len(line) < 60 or re.search(r"[。！？.!?]$", line):
            out.append(" ".join(cur))
            cur = []
    if cur:
        out.append(" ".join(cur))
    return out


def _looks_heading(t: str) -> bool:
    return bool(re.match(r"^(\d+(\.\d+)*\s+\S|#{1,6}\s)", t)) and len(t) < 90


def _read_docx(path: Path) -> tuple[list[Block], list[str]]:
    try:
        import docx                                  # type: ignore
    except Exception:                                # pragma: no cover
        raise RuntimeError("python-docx is required to read .docx") from None
    doc = docx.Document(str(path))
    blocks, warnings = [], []
    for p in doc.paragraphs:
        t = nfkc(p.text)
        if not t:
            continue
        style = (p.style.name or "").lower() if p.style is not None else ""
        kind = "heading" if style.startswith("heading") or style.startswith("title") else "para"
        blocks.append(Block(index=len(blocks), text=t, kind=kind))
    if doc.tables:
        warnings.append(f"{len(doc.tables)} table(s) not parsed into the manuscript text")
    return blocks, warnings


# ---------------------------------------------------------------- reference list

def _extract_reference_list(blocks: list[Block]) -> tuple[int | None, list[dict]]:
    """Find the printed reference list, numbered or not.

    Word numbered lists put the number in formatting, not in the paragraph text, so a list
    whose rows carry no `[n]`/`n.` prefix is still accepted: the paragraph order is the
    numbering the reader sees.
    """
    for i, b in enumerate(blocks):
        if not REF_HEADING.match(b.text.strip()):
            continue
        refs: list[dict] = []
        numbered = False
        for j in range(i + 1, len(blocks)):
            text = blocks[j].text.strip()
            if not text:
                continue
            m = REF_ENTRY.match(text)
            if m:
                numbered = True
                refs.append({"number": int(m.group(1) or m.group(2)),
                             "text": m.group(3).strip(), "block": j})
                continue
            if blocks[j].kind == "heading" and refs:
                break                      # appendix / acknowledgement ends the list
            if numbered and refs:
                refs[-1]["text"] += " " + text   # wrapped continuation line
            else:
                refs.append({"number": len(refs) + 1, "text": text, "block": j})
        if refs and numbered:
            for k, r in enumerate(refs, start=1):
                r["number"] = k if r["number"] == k else r["number"]
        if refs:
            return i, refs
        return i, []
    return None, []


# ---------------------------------------------------------------- citations

def find_citations(block_text: str) -> list[Citation]:
    found: list[Citation] = []
    for m in CITE_LATEX.finditer(block_text):
        keys = [k.strip() for k in m.group(1).split(",") if k.strip()]
        found.append(Citation(raw=m.group(0), kind="latex", start=m.start(), end=m.end(),
                              keys=keys))
    for m in CITE_NUM.finditer(block_text):
        if any(c.start <= m.start() < c.end for c in found):
            continue
        found.append(Citation(raw=m.group(0), kind="numeric", start=m.start(), end=m.end(),
                              numbers=parse_number_list(m.group(1))))
    for m in CITE_AUTHOR_YEAR.finditer(block_text):
        if any(c.start <= m.start() < c.end for c in found):
            continue
        inner = m.group(1)
        authors, year = [], ""
        for part in re.split(r"\s*[;,]\s*(?=[A-Z\u4e00-\u9fff])", inner):
            ym = re.search(r"(19|20)\d{2}[a-z]?", part)
            if not ym:
                continue
            year = ym.group(0)
            name = part[:ym.start()].strip(" ,;")
            if name:
                authors.append(name)
        found.append(Citation(raw=m.group(0), kind="author-year", start=m.start(),
                              end=m.end(), authors=authors, year=year))
    return sorted(found, key=lambda c: c.start)


def parse_number_list(raw: str) -> list[int]:
    nums: list[int] = []
    for part in re.split(r"\s*[,;，、]\s*", raw.strip()):
        if not part:
            continue
        rng = re.split(r"\s*[\-–—]\s*", part)
        if len(rng) == 2 and rng[0].isdigit() and rng[1].isdigit():
            a, b = int(rng[0]), int(rng[1])
            if 0 < a <= b <= a + 60:
                nums.extend(range(a, b + 1))
        elif part.isdigit():
            nums.append(int(part))
    out, seen = [], set()
    for n in nums:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def strip_citations(text: str) -> str:
    """The claim text with every citation marker removed (used for matching)."""
    t = CITE_LATEX.sub(" ", text)
    t = CITE_NUM.sub(" ", t)
    t = CITE_AUTHOR_YEAR.sub(" ", t)
    return re.sub(r"\s{2,}", " ", t).strip()


def insert_marker(sentence: str, marker: str, where: str = "end",
                  anchor: str | None = None) -> str:
    """Insert a citation marker into a sentence, keeping punctuation outside the bracket.

    ``where='end'`` puts it before the closing punctuation (the usual convention);
    ``anchor`` inserts right after the first occurrence of that phrase, which is what a
    citation that supports a *specific* number or term needs.
    """
    if anchor:
        i = sentence.find(anchor)
        if i >= 0:
            j = i + len(anchor)
            while j < len(sentence) and sentence[j] in " \u00a0":
                j += 1
            return sentence[:j] + marker + sentence[j:]
    m = re.search(r"([。.!?！？])([\"'”’)）]*)$", sentence)
    if m:
        return sentence[:m.start()] + marker + sentence[m.start():]
    return sentence.rstrip() + marker


def renumber_block(block_text: str, mapping: dict[int, int]) -> tuple[str, int]:
    """Rewrite numeric markers with new numbers; returns (text, n_changed)."""
    changed = 0

    def repl(m: re.Match) -> str:
        nonlocal changed
        nums = parse_number_list(m.group(1))
        if not nums:
            return m.group(0)
        new = [mapping.get(n, n) for n in nums]
        if new == nums:
            return m.group(0)
        changed += 1
        return "[" + _compact_numbers(new) + "]"

    return CITE_NUM.sub(repl, block_text), changed


def _compact_numbers(nums: list[int]) -> str:
    nums = sorted(dict.fromkeys(nums))
    out, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        if j - i >= 2:
            out.append(f"{nums[i]}-{nums[j]}")
        else:
            out.extend(str(n) for n in nums[i:j + 1])
        i = j + 1
    return ",".join(out)


def sentence_spans(block: Block) -> list[tuple[str, int]]:
    """(sentence text, offset inside block) — offsets index ``block.text``."""
    return [(s, o) for s, o in block.sentences if s]


def needs_citation(sentence: str) -> bool:
    """Heuristic: a sentence asserts something a reader would want a source for."""
    s = strip_citations(sentence)
    if len(s) < 22:
        return False
    if has_cjk(s):
        cue = re.search(r"(表明|显示|证明|发现|提出|认为|指出|假设|显著|提高|降低|提升|达到|相比|占比|一致|有效)", s)
        return bool(cue) and len(s) >= 26
    cue = re.search(r"\b(show|shows|shown|found|find|demonstrat\w*|suggest\w*|report\w*|"
                    r"propos\w*|introduc\w*|achiev\w*|outperform\w*|improv\w*|reduc\w*|"
                    r"increas\w*|decreas\w*|significant\w*|evidence|according to|consistent with)\b", s, re.I)
    number = re.search(r"\d", s)
    return bool(cue) and bool(number or len(s) > 55)
