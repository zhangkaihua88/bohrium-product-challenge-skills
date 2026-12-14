"""Run with Python 3.10+. No network access or package installation is needed."""
import argparse
import json
import sys
from pathlib import Path

from audit import check
from evidence import build_index, evidence_by_id, find_formulas, read_json, write_json
from numbers_check import replay_steps
from reading import read_case,display,expand,current_index,verify_workspace


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    case_input=Path("/input/case.json") if Path("/input/case.json").is_file() else Path("input/case.json")
    platform=case_input.is_absolute()
    default_work=Path("/app/work/reading") if platform else Path("work/reading")
    default_out=Path("/app/output/result.json") if platform else Path("output/result.json")
    scan=commands.add_parser("scan",help="Read actual files, align catalog, find definitions and mathematical conditions")
    scan.add_argument("--case",type=Path,default=case_input)
    scan.add_argument("--work",type=Path,default=default_work)
    scan.add_argument("--start",action="store_true",help="Save a supported, clearly partial transcription if no result exists")
    scan.add_argument("--result",type=Path,default=default_out)
    scan.add_argument("selectors",nargs="*")
    save=commands.add_parser("save",help="Expand optional exact references, verify draft, then commit and read it back")
    save.add_argument("draft",type=Path)
    save.add_argument("--case",type=Path,default=case_input)
    save.add_argument("--work",type=Path,default=default_work)
    save.add_argument("--result",type=Path,default=default_out)
    save.add_argument("--snapshot",action="store_true",help="Confirmed missing formula and raw measurements")
    index = commands.add_parser("index", help="Inventory source files and index formulas and prose")
    index.add_argument("--case", type=Path, default=Path("/input/case.json"))
    index.add_argument("--work", type=Path, default=Path("/app/work/formulas"))
    show = commands.add_parser("show", help="Look up exact node IDs, labels or keys")
    show.add_argument("--work", type=Path, required=True)
    show.add_argument("selectors", nargs="+")
    show.add_argument("--evidence-limit", type=int, default=8)
    show.add_argument("--tree", action="store_true", help="Include the original structural tree and symbol paths")
    number = commands.add_parser("replay", help="Replay a scalar calculation")
    number.add_argument("--work", type=Path, default=default_work)
    number.add_argument("--case",type=Path,help="Check for changes against the input snapshot")
    number.add_argument("--plan", type=Path, required=True)
    number.add_argument("--out", type=Path)
    audit = commands.add_parser("audit", help="Check the actual result.json and optional evidence ledger")
    audit.add_argument("--case", type=Path, default=case_input)
    audit.add_argument("--result", type=Path, default=default_out)
    audit.add_argument("--snapshot",action="store_true")
    audit.add_argument("--work", type=Path)
    audit.add_argument("--ledger", type=Path)
    args = parser.parse_args()
    try:
        if args.command=="scan":
            sheet=read_case(args.case,args.work,args.selectors)
            if args.start:
                from reading import checkpoint
                if args.case.resolve().parent in args.result.resolve().parents:
                    raise ValueError("Do not write results in input")
                sheet["checkpoint"]=checkpoint(sheet,read_json(args.case),args.result)
            print(display(sheet))
            return 0
        elif args.command=="save":
            from reading import formula_evidence
            idx=current_index(args.work,args.case)
            doc=read_json(args.case)
            draft=expand(read_json(args.draft),verify_workspace(args.work,idx))
            if isinstance(draft,dict) and "case_id" in doc:
                draft.setdefault("case_id",doc["case_id"])
            rows=evidence_by_id(args.work)
            notes=formula_evidence(draft,idx)
            result=check(doc,draft,idx,rows,snapshot=args.snapshot)
            if notes:result["source_substitutions"]=notes
            if not result["errors"] and args.result.is_file() and draft.get("status") in ("partial","insufficient_evidence"):
                prior=read_json(args.result)
                if isinstance(prior,dict) and prior.get("case_id")==doc.get("case_id") and prior.get("status") in ("success","complete","completed"):
                    result["errors"].append("Existing completed result retained. Check the evidence and save the partial revision to another path.")
                    result["status"]="check_failed"
            if not result["errors"]:
                if args.case.resolve().parent in args.result.resolve().parents:
                    raise ValueError("Do not write results in input")
                write_json(args.result,draft)
                if read_json(args.result)!=draft:
                    raise ValueError("Saved JSON differs from the checked draft")
                result["saved"]=str(args.result)
            else:
                result["saved"]=False
        elif args.command == "index":
            if args.work.resolve() == args.case.resolve().parent:
                parser.error("--work must be a separate directory from the input root")
            result = build_index(args.case, args.work)
        elif args.command == "show":
            result = find_formulas(args.work, args.selectors, args.tree)
            result["candidate_evidence"] = result["candidate_evidence"][:max(0, args.evidence_limit)]
        elif args.command == "replay":
            plan=read_json(args.plan)
            idx=current_index(args.work,args.case) if args.case else read_json(args.work/"index.json")
            if (args.work/"sheet.json").exists():
                plan=expand(plan,verify_workspace(args.work,idx))
            result = replay_steps(plan, idx, evidence_by_id(args.work))
            if args.out:
                write_json(args.out, result)
        else:
            if args.ledger and not args.work:
                parser.error("--ledger needs --work from the index run")
            result = check(read_json(args.case), read_json(args.result),
                           current_index(args.work,args.case) if args.work else None,
                           evidence_by_id(args.work) if args.work else None,
                           read_json(args.ledger) if args.ledger else None, snapshot=args.snapshot)
    except (OSError, ValueError, RecursionError, KeyError, TypeError) as error:
        print(json.dumps({"status": "input_error", "reason": str(error)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 1 if result.get("status") == "check_failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
