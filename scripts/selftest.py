#!/usr/bin/env python3
"""Selftest: determinism and the numbering invariants.

    python scripts/selftest.py <case-input-dir> [--out <scratch-dir>]

Runs the pipeline twice on the same input and checks that

  1. both runs produce the same result.json apart from timing,
  2. numbers are contiguous 1..N with no repeats,
  3. every printed marker points at a listed reference,
  4. every listed reference is cited at least once,
  5. every citation resolves to at least one key.

Exit code 0 when all five hold, 1 otherwise. No network, no third-party packages.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cm import build as build_mod          # noqa: E402


def _norm(result: dict) -> dict:
    """Drop the wall-clock number so two runs are comparable."""
    r = json.loads(json.dumps(result, ensure_ascii=False))
    r.get("statistics", {}).pop("wall_time_s", None)
    for c in r.get("changes", []):
        c.pop("wall_time_s", None)
    return r


def check_invariants(result: dict) -> list[str]:
    problems: list[str] = []
    refs = result.get("references") or []
    cits = result.get("citations") or []
    numeric = result.get("marker_style") == "numeric"

    if numeric:
        nums = [r["number"] for r in refs if r.get("number") is not None]
        if nums != list(range(1, len(nums) + 1)):
            problems.append(f"numbers are not 1..N in order: {nums}")

    listed = {r["key"] for r in refs}
    cited = {k for c in cits for k in (c.get("keys") or [])}
    if listed - cited:
        problems.append(f"listed but never cited: {sorted(listed - cited)}")
    if cited - listed:
        problems.append(f"cited but not listed: {sorted(cited - listed)}")
    for c in cits:
        if not c.get("keys"):
            problems.append(f"{c.get('id')} resolves to no key (marker {c.get('marker')!r})")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("case_dir")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    case = Path(args.case_dir)

    scratch = Path(args.out) if args.out else Path(tempfile.mkdtemp(prefix="citekeeper-selftest-"))
    a = build_mod.build(case, scratch / "run1", log=lambda *_: None)
    b = build_mod.build(case, scratch / "run2", log=lambda *_: None)

    same = _norm(a) == _norm(b)
    problems = check_invariants(a)
    print(f"determinism: {'OK' if same else 'DIFFERS'}")
    print(f"invariants : {'OK' if not problems else 'FAILED'}")
    for p in problems:
        print("  -", p)
    print(f"status     : {a.get('status')} (case {a.get('case_id')})")
    print(f"scratch    : {scratch}")
    return 0 if (same and not problems) else 1


if __name__ == "__main__":
    sys.exit(main())
