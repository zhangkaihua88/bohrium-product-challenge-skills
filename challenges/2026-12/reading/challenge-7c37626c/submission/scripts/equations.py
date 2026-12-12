"""Run with Python 3.10+. No network access or package installation is needed."""
import argparse
import json
import sys
from pathlib import Path

from audit import check
from brief import brief
from evidence import build_index, evidence_by_id, find_formulas, read_json, write_json
from numbers_check import replay


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pack = commands.add_parser("brief",help="Index and retrieve requested equations with scoped evidence")
    pack.add_argument("--case", type=Path, default=Path("/input/case.json"))
    pack.add_argument("--work", type=Path, default=Path("/app/work/formulas"))
    pack.add_argument("selectors",nargs="*")
    index = commands.add_parser("index", help="Inventory source files and index formulas and prose")
    index.add_argument("--case", type=Path, default=Path("/input/case.json"))
    index.add_argument("--work", type=Path, default=Path("/app/work/formulas"))
    show = commands.add_parser("show", help="Look up exact node IDs, labels or keys")
    show.add_argument("--work", type=Path, required=True)
    show.add_argument("selectors", nargs="+")
    show.add_argument("--evidence-limit", type=int, default=8)
    show.add_argument("--tree", action="store_true", help="Include the original structural tree and symbol paths")
    number = commands.add_parser("replay", help="Replay a scalar calculation")
    number.add_argument("--work", type=Path, required=True)
    number.add_argument("--plan", type=Path, required=True)
    number.add_argument("--out", type=Path)
    audit = commands.add_parser("audit", help="Check the actual result.json and optional evidence ledger")
    audit.add_argument("--case", type=Path, default=Path("/input/case.json"))
    audit.add_argument("--result", type=Path, default=Path("/app/output/result.json"))
    audit.add_argument("--work", type=Path)
    audit.add_argument("--ledger", type=Path)
    audit.add_argument("--plan", type=Path)
    audit.add_argument("--at",default="/calculation")
    args = parser.parse_args()
    try:
        if args.command in {"index","brief"}:
            if args.work.resolve() == args.case.resolve().parent:
                parser.error("--work must be a separate directory from the input root")
            result = (brief(args.case,args.work,args.selectors) if args.command=="brief" else
                      build_index(args.case, args.work))
        elif args.command == "show":
            result = find_formulas(args.work, args.selectors, args.tree)
            result["candidate_evidence"] = result["candidate_evidence"][:max(0, args.evidence_limit)]
        elif args.command == "replay":
            result = replay(read_json(args.plan), read_json(args.work / "index.json"), evidence_by_id(args.work))
            if args.out:
                write_json(args.out, result)
        else:
            if (args.ledger or args.plan) and not args.work:
                parser.error("--plan and --ledger need --work from the index run")
            result = check(read_json(args.case), read_json(args.result),
                           read_json(args.work / "index.json") if args.work else None,
                           evidence_by_id(args.work) if args.work else None,
                           read_json(args.ledger) if args.ledger else None,
                           read_json(args.plan) if args.plan else None,args.at)
    except (OSError, ValueError, RecursionError) as error:
        print(json.dumps({"status": "input_error", "reason": str(error)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=None if args.command=="brief" else 2, allow_nan=False))
    return 1 if result.get("status") == "check_failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
