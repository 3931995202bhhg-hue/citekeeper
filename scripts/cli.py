#!/usr/bin/env python3
"""citekeeper command line.

    python scripts/cli.py run    --input /input --out /app/output [--style gbt]
    python scripts/cli.py scan   --input /input
    python scripts/cli.py dedupe --input /input --out /app/work
    python scripts/cli.py check  --out /app/output
    python scripts/cli.py fmt    --input /input --style apa

``run`` is the one command that always produces a result: it never needs the network and
never asks a question, so an agent under a request budget can call it once and then read
``result.json``.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cm import build as build_mod                     # noqa: E402
from cm import format as fmt                          # noqa: E402
from cm.common import read_json, write_json           # noqa: E402
from cm.dedupe import find_duplicates                 # noqa: E402
from cm.library import load_library                   # noqa: E402


def cmd_run(args) -> int:
    result = build_mod.build(Path(args.input), Path(args.out), style=args.style,
                             insert_policy=args.insert)
    print(json.dumps({"status": result.get("status"), "case_id": result.get("case_id"),
                      "citations": result.get("statistics", {}).get("citations_in_text"),
                      "references": result.get("statistics", {}).get("references_listed"),
                      "problems": result.get("checks", {}).get("summary", {})},
                     ensure_ascii=False))
    return 0 if result.get("status") in ("success", "partial") else 3


def cmd_scan(args) -> int:
    disc = build_mod.discover(Path(args.input))
    out = {"manuscript": str(disc["manuscript"]) if disc["manuscript"] else None,
           "library": [str(p) for p in disc["library"]],
           "case": disc["case"], "files": disc["files"]}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


def cmd_dedupe(args) -> int:
    disc = build_mod.discover(Path(args.input))
    records, prov = load_library(disc["library"])
    res = find_duplicates(records)
    out = Path(args.out)
    write_json(out / "dedupe.json", {
        "n_in": res["n_in"], "n_out": res["n_out"], "merges": res["decisions"],
        "review": res["pending"], "provenance": prov,
        "records": [{k: r.get(k) for k in ("key", "title", "year", "doi", "entry_type")}
                    for r in res["records"]],
    })
    print(f"records {res['n_in']} -> {res['n_out']} ({len(res['decisions'])} merges, "
          f"{len(res['pending'])} for review)")
    return 0


def cmd_check(args) -> int:
    res = read_json(Path(args.out) / "result.json")
    s = res.get("checks", {}).get("summary", {})
    print(json.dumps(s, ensure_ascii=False))
    for p in res.get("checks", {}).get("problems", []):
        print(f"{p['code']:5s} {p['level']:7s} {p['message']}")
    return 0


def cmd_fmt(args) -> int:
    disc = build_mod.discover(Path(args.input))
    records, _ = load_library(disc["library"])
    res = find_duplicates(records)["records"]
    for row in fmt.format_reference_list(res, args.style):
        print(row["text"])
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="citekeeper")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="end-to-end pipeline")
    r.add_argument("--input", default="/input")
    r.add_argument("--out", default="/app/output")
    r.add_argument("--style", default=None, help="gbt | apa | ieee")
    r.add_argument("--insert", default="high", choices=["none", "high", "all"])
    r.set_defaults(func=cmd_run)

    s = sub.add_parser("scan", help="show what the pipeline found")
    s.add_argument("--input", default="/input")
    s.set_defaults(func=cmd_scan)

    d = sub.add_parser("dedupe", help="merge duplicates only")
    d.add_argument("--input", default="/input")
    d.add_argument("--out", default="/app/work")
    d.set_defaults(func=cmd_dedupe)

    c = sub.add_parser("check", help="re-print the checks of a finished run")
    c.add_argument("--out", default="/app/output")
    c.set_defaults(func=cmd_check)

    f = sub.add_parser("fmt", help="render the library in a style")
    f.add_argument("--input", default="/input")
    f.add_argument("--style", default="gbt")
    f.set_defaults(func=cmd_fmt)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
