"""Run with Python 3.10+. No network access or package installation is needed."""
import argparse
import json
import sys
from pathlib import Path

from audit import check
from evidence import build_index, evidence_by_id, find_formulas, read_json, write_json
from numbers_check import replay


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    nearby = Path("input/case.json").is_file() and not Path("/input/case.json").is_file()
    case_path = Path("input/case.json" if nearby else "/input/case.json")
    work_path = Path("work/formulas" if nearby else "/app/work/formulas")
    result_path = Path("output/result.json" if nearby else "/app/output/result.json")
    index = commands.add_parser("index", help="Inventory source files and index formulas and prose")
    index.add_argument("--case", type=Path, default=case_path)
    index.add_argument("--work", type=Path, default=work_path)
    index.add_argument("focus", nargs="*", help="Optional exact IDs or labels, e.g. '(3)' '(4)'")
    show = commands.add_parser("show", help="Look up exact node IDs, labels or keys")
    show.add_argument("--work", type=Path, default=work_path)
    show.add_argument("selectors", nargs="+")
    show.add_argument("--evidence-limit", type=int, default=8)
    show.add_argument("--tree", action="store_true", help="Include the original structural tree and symbol paths")
    number = commands.add_parser("replay", help="Replay a scalar calculation")
    number.add_argument("--work", type=Path, required=True)
    number.add_argument("--plan", type=Path, required=True)
    number.add_argument("--out", type=Path)
    audit = commands.add_parser("audit", help="Check the actual result.json and optional evidence ledger")
    audit.add_argument("--case", type=Path, default=case_path)
    audit.add_argument("--result", type=Path, default=result_path)
    audit.add_argument("--work", type=Path)
    audit.add_argument("--ledger", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "index":
            if args.work.resolve() == args.case.resolve().parent:
                parser.error("--work must be a separate directory from the input root")
            summary = build_index(args.case, args.work, args.focus)
            result = {"case_id":summary["case_id"], "representation":summary["representation"],
                      "files":{f["file"]:f["status"] for f in summary["files"]},
                      **read_json(args.work/"reading.json")}
            size = 0
            for field in ("formulas","passages"):
                shown = []
                for row in result[field]:
                    cost = len(json.dumps(row, ensure_ascii=False))
                    if size + cost <= 11500:
                        shown.append(row)
                        size += cost
                if len(shown) < len(result[field]):
                    result["more_"+field+"_in_reading.json"] = len(result[field])-len(shown)
                    result[field] = shown
        elif args.command == "show":
            result = find_formulas(args.work, args.selectors, args.tree)
            result["candidate_evidence"] = result["candidate_evidence"][:max(0, args.evidence_limit)]
        elif args.command == "replay":
            result = replay(read_json(args.plan), read_json(args.work / "index.json"), evidence_by_id(args.work))
            if args.out:
                write_json(args.out, result)
        else:
            if args.ledger and not args.work:
                parser.error("--ledger needs --work from the index run")
            result = check(read_json(args.case), read_json(args.result),
                           read_json(args.work / "index.json") if args.work else None,
                           evidence_by_id(args.work) if args.work else None,
                           read_json(args.ledger) if args.ledger else None)
    except (OSError, ValueError, RecursionError) as error:
        print(json.dumps({"status": "input_error", "reason": str(error)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=None if args.command=="index" else 2, allow_nan=False))
    return 1 if result.get("status") == "check_failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
