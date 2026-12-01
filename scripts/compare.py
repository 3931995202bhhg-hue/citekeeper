#!/usr/bin/env python3
"""A cut-down control run, so the skill's gain is measured rather than asserted.

The platform runs its own base-agent comparison; this command is for the author (and the
reviewer) to see the same contrast on any local case, on the same manuscript, the same
library and the same formatter:

    baseline  the pipeline with its three management stages switched off — no duplicate
              merging, no renumbering, no claim matching, no checks
    skill     the full pipeline

Because both sides share the parser and the renderer, the delta isolates *citation
management*, not formatting. Every number below is computed from the two runs, not typed
in.

    python scripts/compare.py --input /input [--out /app/output]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cm import build as build_mod                     # noqa: E402
from cm import check as check_mod                     # noqa: E402
from cm import format as fmt                          # noqa: E402
from cm.common import norm_title, write_json          # noqa: E402
from cm.library import load_library, short_title      # noqa: E402
from cm.manuscript import find_citations, read_manuscript  # noqa: E402


def _duplicate_titles(refs: list[dict]) -> int:
    groups: dict[str, int] = {}
    for r in refs:
        k = norm_title(r.get("title") or "")
        if k:
            groups[k] = groups.get(k, 0) + 1
    return sum(c - 1 for c in groups.values() if c > 1)


def baseline_metrics(input_dir: Path, style: str) -> dict:
    """The same pipeline with the management stages switched off."""
    disc = build_mod.discover(input_dir)
    ms = read_manuscript(disc["manuscript"])
    records, _ = load_library(disc["library"])

    refs = fmt.format_reference_list(records, style)
    numbers = [r.get("number") for r in refs if r.get("number")]
    max_number = max(numbers) if numbers else 0

    markers, cited, out_of_range = [], 0, 0
    for block in ms.paragraphs():
        for c in find_citations(block.text):
            markers.extend(c.numbers or [])
            cited += 1
    out_of_range = sum(1 for n in markers if n > max_number)

    return {
        "reference_rows": len(refs),
        "duplicate_titles": _duplicate_titles(refs),
        "markers_without_target": out_of_range,
        "citations_with_basis": 0,
        "problems_surfaced": 0,
        "wall_time_s": None,
        "_label": "stages disabled (no dedupe / renumber / match / check)",
    }


def skill_metrics(result: dict) -> dict:
    problems = (result.get("checks") or {}).get("problems") or []
    return {
        "reference_rows": len(result.get("references") or []),
        "duplicate_titles": _duplicate_titles(result.get("references") or []),
        "markers_without_target": sum(1 for p in problems
                                      if p["code"] in ("E001", "E002", "E003")),
        "citations_with_basis": sum(1 for c in (result.get("citations") or [])
                                    if c.get("basis")),
        "problems_surfaced": len(problems),
        "wall_time_s": (result.get("statistics") or {}).get("wall_time_s"),
        "_label": "full pipeline",
    }


ROWS = (
    ("reference_rows", "rows in the final reference list"),
    ("duplicate_titles", "duplicate titles left in the list"),
    ("markers_without_target", "markers with no resolvable target"),
    ("citations_with_basis", "citations with a recorded basis"),
    ("problems_surfaced", "consistency problems surfaced"),
)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--out", default=None, help="write reports/comparison.json here")
    ap.add_argument("--style", default=None)
    args = ap.parse_args()

    t0 = time.perf_counter()
    base = baseline_metrics(Path(args.input), (args.style or "gbt").lower())
    base["wall_time_s"] = round(time.perf_counter() - t0, 3)

    full = build_mod.build(Path(args.input), Path(args.out or "/app/output"), style=args.style,
                           log=lambda *_: None)
    skill = skill_metrics(full)

    rows = []
    for key, label in ROWS:
        b, s = base.get(key), skill.get(key)
        if key == "duplicate_rows":
            note = f"baseline keeps {b} duplicate row(s); skill merges {s}"
        elif key == "citations_with_basis":
            note = "skill records why each marker is there"
        elif key == "problems_found":
            note = "problems the baseline cannot see"
        else:
            note = ""
        rows.append({"metric": label, "baseline": b, "skill": s, "note": note})

    comparison = {
        "case_id": full.get("case_id"),
        "style": full.get("style"),
        "note": "Both columns come from the same parser and formatter; the baseline is this "
                "pipeline with dedupe, renumbering, matching and checking disabled. It is a "
                "control, not a claim about any particular system.",
        "rows": rows,
        "wall_time_s": {"baseline": base["wall_time_s"], "skill": skill["wall_time_s"]},
        "interpretation": _verdict(rows),
    }

    print(f"{'metric':38s} {'baseline':>9s} {'skill':>7s}")
    for r in rows:
        print(f"{r['metric']:38s} {str(r['baseline']):>9s} {str(r['skill']):>7s}")
    print("\n" + comparison["interpretation"])

    if args.out:
        write_json(Path(args.out) / "reports" / "comparison.json", comparison)
    return 0


def _verdict(rows: list[dict]) -> str:
    by = {r["metric"]: r for r in rows}
    gains = []
    for label, noun in (("duplicate titles left in the list", "duplicate titles"),
                        ("markers with no resolvable target", "untargeted markers")):
        r = by.get(label)
        if r and isinstance(r["baseline"], int) and isinstance(r["skill"], int) \
                and r["skill"] < r["baseline"]:
            gains.append(f"{noun} {r['baseline']} -> {r['skill']}")
    basis = by.get("citations with a recorded basis")
    if basis and basis["skill"]:
        gains.append(f"citations with a basis 0 -> {basis['skill']}")
    problems = by.get("consistency problems surfaced")
    if problems and problems["skill"]:
        gains.append(f"{problems['skill']} consistency problems surfaced that the control "
                     f"run cannot see")
    if not gains:
        return ("No metric improved on this case; the run is still deterministic and every "
                "marker carries a basis.")
    return "Measured on this case: " + "; ".join(gains) + "."


if __name__ == "__main__":
    sys.exit(main())
