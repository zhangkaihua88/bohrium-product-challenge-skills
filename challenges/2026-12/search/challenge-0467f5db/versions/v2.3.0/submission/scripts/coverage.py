#!/usr/bin/env python3
"""Coverage audit CLI. Requires Python 3.10+ and local UTF-8 evidence."""

import argparse
import csv
import io
import json
import sys
import tempfile
from pathlib import Path

from audit import CoverageAudit, bind_case_budget, validate_manifest
from evidence import EvidenceStore, canonical
from identity import freeze
from verify import case_metadata, verify_audit, verify_result


def read_json(path):
    with Path(path).open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def write_text(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        temporary.replace(path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def write_json(path, value):
    write_text(path, json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def pct(value):
    return f"{value:.1%}" if value is not None else "未定义"


def display(value):
    return " ".join(str(value or "").split()).replace("|", "\\|")


def report(audit):
    coverage = audit["coverage"]
    lines = ["# 检索覆盖率与遗漏分析", "", f"案例 `{display(audit['case_id'])}` · 状态 `{audit['status']}`",
             "", display(audit["scope"]["question"]), "", f"参考集 `{audit['reference_set']['version']}`",
             f"来源 {display(audit['reference_set']['locator'])}", f"SHA-256 `{audit['reference_set']['sha256']}`",
             "", "| 阶段 | 已知合资格 | 确认命中 | 确认漏检 | 待复核或未观测 | 条件确认覆盖 | 条件区间 |",
             "| --- | ---: | ---: | ---: | ---: | ---: | --- |"]
    for phase, label in (("baseline", "补检前"), ("final", "补检后")):
        stats = coverage[phase]
        counts = stats["counts"]
        lo, hi = [pct(value) for value in stats["coverage_interval"]]
        lines.append(f"| {label} | {stats['eligible']} | {counts['hit']} | {counts['miss']} | "
                     f"{counts['review'] + counts['unobserved']} | {pct(stats['confirmed_fraction'])} | {lo}–{hi} |")
    final = coverage["final"]
    lines.extend(["", f"冻结参考含待定资格 {final['counts']['eligibility_review']} 条，排除 {final['counts']['excluded']} 条。"
                  "条件覆盖取已知合资格参考为分母。"])
    if final["pending_inclusion_sensitivity"]:
        lo, hi = [pct(value) for value in final["pending_inclusion_sensitivity"]]
        lines.append(f"待定项全部纳入时，补检后计算范围为 {lo}–{hi}。")
    supplement = audit["supplement"]
    lines.extend(["", "## 补检", "", f"已用查询 {supplement['queries_used']}/{supplement['query_budget']}。"
                  f"停止依据 `{supplement['stop_reason']}`。"])
    for step in supplement["rounds"]:
        new = ", ".join(step["new_reference_hits"]) or "0 条"
        lines.append(f"- `{display(step['run_id'])}` 新确认 {display(new)}，重复命中 {len(step['repeat_reference_hits'])} 条。")
    refs = {ref["ref_id"]:ref for ref in audit["reference_set"]["records"]}
    lines.extend(["", "## 找回与重复的核对", ""])
    proof_count=0
    for row in audit["matrix"]:
        for cell in row["runs"]:
            for m in cell["matches"]:
                if m["state"]!="hit" or row["eligibility"]!="include":
                    continue
                ref=refs[row["ref_id"]]
                locations=[ref["members"][0]["locator"],*m.get("map_evidence",[]),m["location"]]
                lines.append(f"- 文献 {display(row['ref_id'])} · 查询 {display(cell['run_id'])} · {display(m['method'])} · "
                             + display(" ↔ ".join(locations)))
                proof_count+=1
                break
        if proof_count>=16:
            lines.append("以上为抽查，全部命中路径见 audit.json 的 matrix。")
            break
    if not proof_count:
        lines.append("没有足以确认的合格命中。")
    lines.extend(["", "## 查询与候选证据", ""])
    for run in audit["runs"]:
        operation = run["operation"]
        lines.append(f"- `{display(run['id'])}` · `{display(operation['source'])}` · `{run['status']}` · "
                     f"{display(operation['query'])} · {display(run['evidence_locator'])}")
        for page in run["retained_pages"]:
            if page.get("source_warning"):
                lines.append(f"  - {display(page['locator'])} · {display(page['source_warning'])}")
        graph = run["graph"]
        if graph:
            edge_locs = sorted({edge["locator"] for paths in graph["paths"].values() for edge in paths})
            lines.append(f"  - 已定位引文边 {display(', '.join(edge_locs[:8])) or '0 条'}。待定位端点 {len(graph['unresolved_endpoints'])} 条，歧义端点 {len(graph['ambiguous_endpoints'])} 条。")
    candidates = audit["candidates"]
    if candidates:
        lines.extend(["", f"下列为前 {min(12, len(candidates))} 条复核候选，共 {len(candidates)} 条。"])
    for candidate in candidates[:12]:
        record = candidate["records"][0]
        title = candidate["title"] or next((refs[k]["title"]+"（据参考表）" for k in candidate["matched_references"]
                                             if refs[k]["title"]),None) or str(record["ids"] or "元数据不足")
        lines.append(f"- {display(title)} · `{candidate['screening']}` · {display(candidate['relevance_reason'])} · {display(record['locator'])}")
    lines.extend(["", "## 残余遗漏复核", ""])
    for entry in audit["omissions"]["residual"]:
        findings = ", ".join(dict.fromkeys(f"{item['run_id']}/{item['code']}" for item in entry["findings"]))
        best = [item for item in entry["findings"] if item["strength"] in {"local_replay", "observed", "source_note"}]
        locations = list(dict.fromkeys(loc for item in best for loc in item["evidence"]))[:3] or entry["reference_evidence"][:2]
        lines.append(f"- `{display(entry['ref_id'])}` {display(entry['title'])} · `{entry['state']}` · {display(findings or entry['cause_status'])} · {display(', '.join(locations))}")
        codes = {item["code"] for item in entry["findings"]}
        if "identifier_map_conflict" in codes:
            lines.append("  - 对照表含非唯一标识。核对原件与对应版本，暂不计命中。")
        elif entry["state"]=="unobserved":
            lines.append("  - 尚未观察完整范围。核对权限、分页与超时，重试须计入预算。")
        elif "unresolved" in codes:
            lines.append("  - 只能确认当前响应未对齐。下一步在获准来源核实稳定标识或引用路径。")
    if not audit["omissions"]["residual"]:
        lines.append("当前合资格参考条目全部得到确认，或合资格集合为空。")
    if audit["uncertainty"]:
        lines.extend(["", "## 不确定性", "", *[f"- {note}" for note in audit["uncertainty"]]])
    lines.extend(["", "`match-matrix.csv` 有逐篇状态，`audit.json` 保存各查询、来源、归因和记录坐标。", ""])
    return "\n".join(lines)


def spreadsheet_safe(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def write_artifacts(out, audit):
    out = Path(out)
    write_json(out / "audit.json", audit)
    table = io.StringIO(newline="")
    writer = csv.writer(table, lineterminator="\n")
    run_ids = [run["id"] for run in audit["runs"]]
    writer.writerow(["ref_id", "title", "eligibility", "baseline", "final", *map(spreadsheet_safe, run_ids)])
    for row in audit["matrix"]:
        writer.writerow([spreadsheet_safe(row["ref_id"]), spreadsheet_safe(row["title"]), row["eligibility"],
                         row["baseline_state"], row["final_state"], *[cell["state"] for cell in row["runs"]]])
    write_text(out / "match-matrix.csv", table.getvalue())
    write_text(out / "report.md", report(audit))


def inventory(root):
    store = EvidenceStore(root)
    items, skipped = [], []
    for path in sorted(store.root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(store.root).as_posix()
        if path.is_symlink():
            skipped.append(rel)
        elif len(items) < 500:
            items.append({"path": rel, "bytes": path.stat().st_size, "extension": path.suffix.lower()})
        else:
            skipped.append(rel)
    case_path = store.root / "case.json"
    case, parse_issue = {}, None
    if case_path.is_file():
        try:
            case = read_json(case_path)
        except (OSError, ValueError) as error:
            parse_issue = str(error)
    metadata = case_metadata(case)
    return {"case_id": metadata.get("case_id"), "output_contract": metadata.get("output_contract"),
            "case_keys": list(case) if isinstance(case, dict) else [], "case_parse_issue": parse_issue,
            "files": items, "omitted_inventory_entries": len(skipped)}


def recorded(case):
    """Short path for an explicit, completed search history. Never infer authority by filename."""
    def descriptor(path):
        name, _, at = path.partition("#")
        return {"path": name, **({"at": at} if at else {})}
    if not (case.get("reference_file") and isinstance(case.get("queries"),list) and case["queries"]):
        raise ValueError("Use --manifest to bind the independent list and actual searches under their original field names.")
    known = case["reference_file"]
    ref = {"pages":[descriptor(known)], "basis":"provided", "version":str(case.get("reference_version","input")),
           "description":"Independent reference supplied with the task", "locator":known}
    if case.get("identifier_map"):
        ref["identifier_map"] = [descriptor(case["identifier_map"])]
    sources, runs = {}, []
    for i, raw in enumerate(case["queries"]):
        location = f"case.json#/queries/{i}"
        query = {**raw,"mode":"retained","locator":location}
        if raw.get("mode","retained")!="retained":
            raise ValueError("Use --manifest for local filters or graph queries.")
        if path := query.pop("path",None):
            page = descriptor(path)
            if "database" in query:
                page["database"] = query.pop("database")
            query["pages"] = [page]
        if query["phase"]=="supplement":
            query["required"]=True
        elif any(r["phase"]=="supplement" for r in runs):
            raise ValueError("Put the actual baseline before supplements.")
        sources.setdefault(raw["source"],{"id":raw["source"],"locator":location})
        runs.append(query)
    paid=sum(r["phase"]=="supplement" for r in runs)
    if paid==len(runs):
        raise ValueError("No observed baseline")
    return {"schema_version":"coverage-audit/v1","case_id":case["case_id"],
            "scope":{"question":case.get("question") or case.get("research_question")},
            "reference":ref,"sources":list(sources.values()),"runs":runs,"budget":{"supplement_queries":paid}}


def facts(audit):
    refs={r["ref_id"]:r for r in audit["reference_set"]["records"]}
    before = sorted(r["ref_id"] for r in audit["matrix"] if r["baseline_state"]=="hit")
    added = audit["coverage"]["added_reference_hits"]
    rounds = {entry["run_id"]:entry for entry in audit["supplement"]["rounds"]}
    logs = [{"id":r["id"],"phase":r["phase"],"source":r["operation"]["source"],"query":r["operation"]["query"],
             "location":r["evidence_locator"],"status":r["status"],"returned":r["row_count"],
             "hits":r["confirmed_reference_hits"],"response":r["retained_pages"],
             **{k:v for k,v in rounds.get(r["id"],{}).items() if k in ("new_reference_hits","repeat_reference_hits")}}
            for r in audit["runs"]]
    candidates=[]
    for row in audit["candidates"]:
        bindings=row["matched_references"]
        title = row["title"] or next((refs[k]["title"] for k in bindings if refs[k]["title"]),"")
        evidence=[{"ref_id":key,"locator":m["locator"],"reason":m["reason"],"access":m["access"]}
                  for key in bindings for m in refs[key]["members"]]
        candidates.append({"rank":row["review_priority"],"title":title or None,"title_source":"response" if row["title"]
                           else "reference" if title else "missing","decision":row["screening"],"reason":row["relevance_reason"],
                           "reference_evidence":evidence,"matches":row["alignments"],
                           "records":[{k:r[k] for k in ("locator","source","ids","year","first_author","access","retrievals")}
                                      for r in row["records"]]})
    notes = list(audit["uncertainty"])
    for stage in audit["omissions"]["residual"]:
        if any(f["code"]=="identifier_map_conflict" for f in stage["findings"]):
            notes.append(f"{stage['ref_id']} · 对照表存在非唯一标识，需核对原记录。")
    return {"case_id":audit["case_id"],"status":audit["status"],"scope":audit["scope"],"coverage":audit["coverage"],
            "eligible_reference_count":audit["coverage"]["final"]["eligible"],"baseline_hit_refs":before,
            "final_hit_refs":sorted(before+added),"added_reference_hits":added,"query_log":logs,
            "candidates":candidates,"baseline_omissions":audit["omissions"]["baseline"],
            "residual_omissions":audit["omissions"]["residual"],"match_matrix":audit["matrix"],
            "supplementary_queries":list(rounds.values()),"stop_reason":audit["supplement"]["stop_reason"],
            "uncertainty":notes+["仅覆盖冻结参考和实际留存范围。对照表提供身份依据，全文权限与书目命中分开处理。"]}


def project(case,audit):
    data=facts(audit)
    fields=case_metadata(case).get("output_contract",{})
    if isinstance(fields,dict):
        fields=fields.get("fields",fields.get("properties",fields.get("required_fields",fields)))
    names=[field.get("name") if isinstance(field,dict) else field for field in fields] if isinstance(fields,(list,dict)) else []
    return {k:data[k] for k in ["case_id",*names] if isinstance(k,str) and k in data}


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="list input descriptors and the original output contract")
    inspect.add_argument("--root", required=True)
    inspect.add_argument("--out", required=True)
    lock = commands.add_parser("freeze", help="write the independent reference set lock")
    run = commands.add_parser("run", help="replay, diagnose, and write audit artifacts")
    for command in (lock, run):
        command.add_argument("--manifest", required=command is lock)
        command.add_argument("--root", required=True)
        command.add_argument("--out", required=True)
        command.add_argument("--case", help="check supported explicit budget fields and case ID")
    lock_option = run.add_mutually_exclusive_group()
    lock_option.add_argument("--lock", help="reuse and verify an existing reference lock")
    lock_option.add_argument("--freeze-to", help="write a reference lock before the first search replay")
    run.add_argument("--baseline-only", action="store_true", help="save a checkpoint before designing supplementary queries")
    run.add_argument("--policy", choices=("targeted", "declared"), default="targeted")
    check = commands.add_parser("check", help="recompute audit arithmetic and check the case projection")
    check.add_argument("--audit", required=True)
    check.add_argument("--root")
    check.add_argument("--manifest")
    check.add_argument("--lock")
    check.add_argument("--case")
    check.add_argument("--result")
    check.add_argument("--out", required=True)
    return parser.parse_args()


def check_outputs(args):
    case_id, audit_status, verification = None, None, "internal_arithmetic"
    errors, warnings = [], []
    try:
        if bool(args.case) != bool(args.result):
            raise ValueError("--case and --result must be used together")
        if args.manifest and not (args.root and args.lock):
            raise ValueError("--manifest replay verification requires --root and --lock")
        audit = read_json(args.audit)
        case_id, audit_status = audit["case_id"], audit["status"]
        errors = verify_audit(audit, EvidenceStore(args.root) if args.root else None)
        verification = "source_hashes" if args.root else "internal_arithmetic"
        case = read_json(args.case) if args.case else None
        if args.manifest:
            manifest = read_json(args.manifest)
            if case is not None:
                bind_case_budget(manifest, case_metadata(case))
            fresh = CoverageAudit(manifest, EvidenceStore(args.root), read_json(args.lock)).run(
                audit["supplement"]["policy"], audit["supplement"].get("baseline_only", False))
            if audit != fresh:
                errors.append("replay differs from saved audit")
            verification = "full_replay"
        if case is not None:
            result=read_json(args.result)
            if isinstance(result,dict):
                expected=facts(audit)
                for key in ("baseline_hit_refs","final_hit_refs","added_reference_hits","eligible_reference_count"):
                    if key in result and canonical(result[key])!=canonical(expected[key]):
                        errors.append(f"{key}: differs from replayed work identities")
            result_errors, warnings = verify_result(case, result)
            errors.extend(result_errors)
    except (AttributeError, IndexError, KeyError, OSError, TypeError, ValueError) as error:
        errors.append(str(error))
    status = "failed" if errors else "manual_review" if warnings else "passed"
    return {"case_id": case_id, "status": status, "audit_status": audit_status, "verification": verification,
            "errors": errors, "warnings": warnings}


def main():
    args = parse_args()
    if args.command == "inspect":
        result = inventory(args.root)
        write_json(args.out, result)
        print(canonical({"case_id": result["case_id"], "files": len(result["files"]), "inventory": str(args.out)}))
    elif args.command == "freeze":
        manifest = read_json(args.manifest)
        validate_manifest(manifest)
        if args.case:
            bind_case_budget(manifest, case_metadata(read_json(args.case)))
        reference = freeze(manifest["reference"], EvidenceStore(args.root))
        write_json(args.out, reference)
        print(canonical({"sha256": reference["sha256"], "records": len(reference["records"]), "issues": len(reference["issues"])}))
    elif args.command == "run":
        case=read_json(args.case) if args.case else None
        manifest = read_json(args.manifest) if args.manifest else recorded(case or {})
        if case:
            bind_case_budget(manifest, case_metadata(case))
        if not args.lock and not args.freeze_to:
            args.freeze_to = Path(args.out)/"reference-lock.json"
        store = EvidenceStore(args.root)
        if args.freeze_to:
            validate_manifest(manifest)
            lock_path = Path(args.freeze_to)
            if not lock_path.exists():
                write_json(lock_path, freeze(manifest["reference"], store))
        else:
            lock_path = Path(args.lock)
        audit = CoverageAudit(manifest, store, read_json(lock_path)).run(args.policy, args.baseline_only)
        write_artifacts(args.out, audit)
        if case and not args.manifest:
            out=Path(args.out)
            write_json(out/"manifest.json",manifest)
            result=project(case,audit)
            errors,warnings=verify_result(case,result)
            if (errors or warnings) and "status" in result:
                result["status"]="partial"
            write_json(out/"result.json",result)
            issues=verify_audit(read_json(out/"audit.json"),EvidenceStore(args.root))
            if issues or read_json(out/"result.json")!=result:
                raise ValueError(issues or "result mismatch")
            print(canonical({"case_id":audit["case_id"],"before":audit["coverage"]["baseline"]["counts"]["hit"],
                             "after":audit["coverage"]["final"]["counts"]["hit"],"eligible":audit["coverage"]["final"]["eligible"],
                             "additional_fields_or_checks":(errors+warnings)[:8],"audit_status":audit["status"]}))
            if errors or warnings:
                return 2
        else:
            print(canonical({"case_id": audit["case_id"], "status": audit["status"], "coverage": audit["coverage"],
                             "queries_used": audit["supplement"]["queries_used"], "audit": str(Path(args.out) / "audit.json")}))
    else:
        check = check_outputs(args)
        write_json(args.out, check)
        print(canonical(check))
        return {"passed": 0, "failed": 1, "manual_review": 2}[check["status"]]
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (AttributeError, IndexError, KeyError, OSError, TypeError, ValueError) as error:
        print(f"coverage: {error}", file=sys.stderr)
        sys.exit(2)
