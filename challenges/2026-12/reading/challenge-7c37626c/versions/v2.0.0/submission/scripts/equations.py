"""Run with Python 3.10+. No network access or package installation is needed."""
import argparse
import json
import sys
from pathlib import Path

from audit import check
from evidence import build_index, evidence_by_id, find_formulas, read_json, write_json
from numbers_check import replay
from reading import read_case, preview


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    local = Path("input/case.json").is_file() and not Path("/input/case.json").is_file()
    case_path = Path("input/case.json") if local else Path("/input/case.json")
    work_path = Path("work/formulas") if local else Path("/app/work/formulas")
    result_path = Path("output/result.json") if local else Path("/app/output/result.json")
    read = commands.add_parser("read", help="Index, locate originals and collect per-symbol evidence in brief.json")
    read.add_argument("selectors", nargs="*", help="optional exact IDs, labels or keys")
    read.add_argument("--case", type=Path, default=case_path)
    read.add_argument("--work", type=Path, default=work_path)
    read.add_argument("--limit", type=int, default=8)
    read.add_argument("--solve", help="one scalar identifier to isolate in the original equality")
    read.add_argument("--unit", help="target display unit")
    read.add_argument("--row", help="one evidence ID or unique observation node ID")
    read.add_argument("--ratio", action="append", default=[], help="confirm a bare ratio (repeat for other symbols)")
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
    audit.add_argument("--case", type=Path, default=case_path)
    audit.add_argument("--result", type=Path, default=result_path)
    audit.add_argument("--work", type=Path)
    audit.add_argument("--ledger", type=Path)
    args = parser.parse_args()
    try:
        if args.command in ("read", "index"):
            if args.work.resolve() == args.case.resolve().parent:
                parser.error("--work must be a separate directory from the input root")
            if args.command == "index":
                result = build_index(args.case, args.work)
            else:
                if args.limit < 1:
                    parser.error("--limit must be positive")
                solve = any([args.solve, args.unit, args.row, args.ratio])
                if solve and (len(args.selectors) != 1 or not args.unit or not args.row):
                    parser.error("for replay supply one formula ID, --unit and --row")
                sheet, index_data, records = read_case(args.case, args.work, args.selectors, args.limit)
                result = preview(sheet)
                if solve:
                    plan = {"formula_key":args.selectors[0], "row":args.row, "ratios":args.ratio, "result_unit":args.unit}
                    if args.solve:
                        plan["solve_for"] = args.solve
                    report = replay(plan, index_data, records)
                    write_json(args.work/"row-plan.json", plan)
                    write_json(args.work/"row-check.json", report)
                    result["row_check"] = {k:v for k,v in report.items() if k not in
                                           {"fingerprint","left","expression","intermediates","ignored_trailing_punctuation"}}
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
    print(json.dumps(result, ensure_ascii=False, indent=None if args.command == "read" else 2, allow_nan=False))
    return 1 if result.get("status") == "check_failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
