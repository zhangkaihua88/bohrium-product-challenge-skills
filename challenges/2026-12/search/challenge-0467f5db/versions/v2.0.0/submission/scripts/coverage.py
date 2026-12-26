#!/usr/bin/env python3
"""Coverage audit CLI. Requires Python 3.10+ and local UTF-8 evidence."""

import argparse
import csv
import html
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
    text = " ".join(str(value or "").split())
    return html.escape(text, quote=False).replace("|", "\\|").replace("`", "\\`")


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
    summary = audit["summary"]
    gain = summary["change_in_confirmed_fraction"]
    point_change = f"{100 * gain:.1f} 个百分点" if gain is not None else "未定义"
    lines.extend(["", "## 从原始遗漏到实际找回", "",
                  f"确认漏检中找回 {len(summary['recovered_misses'])} 篇，原未观测或待核实的新增确认 {len(summary['resolved_unknowns'])} 篇。"
                  f"确认比例增量 {point_change}。"])
    for row in summary["recovery_evidence"][:12]:
        changes = ", ".join(row["changed"]) or "同条件重放"
        prior = ", ".join(row["prior_findings"]) or "无可归因记录"
        edges = " · 引文 " + display(", ".join(row["edge_locations"][:3])) if row["edge_locations"] else ""
        lines.append(f"- {display(row['ref_id'])} · {display(prior)} → {display(row['run_id'])} · "
                     f"{display(changes)} · {display(row['method'])} · {display(row['reference'])} ↔ {display(row['location'])}{edges}")
    blocked = [entry for entry in supplement.get("plan_evidence", []) if not entry["selected"]
               and entry["reason"] == "still_blocked"]
    if blocked:
        lines.extend(["", "## 未消耗额度的阻碍检查", ""])
    for entry in blocked[:6]:
        for row in entry["checks"][:2]:
            item = row["checks"][0]
            if item["verdict"] == "limit_blocked":
                why = f"最早排第 {item['rank_bounds'][0]} 位，超出前 {item['limit']} 行"
            else:
                why = "仍受 " + ", ".join(item.get("remaining", [])) + " 限制"
            lines.append(f"- {display(entry['id'])} · {display(row['ref_id'])} · {display(why)} · {display(item['location'])}")
    if summary["no_gain_runs"]:
        lines.append("零新增的查询：" + display(", ".join(summary["no_gain_runs"])) + "。")
    lines.extend(["", "## 本轮来源贡献", "", "独有命中只在已执行的来源间比较，同篇多来源不叠加。"])
    for row in summary["source_contributions"]["final"]:
        lines.append(f"- {display(row['source'])} · 确认 {row['hit_count']} 篇 · 独有 {len(row['unique_refs'])} 篇 · "
                     f"共享 {row['shared_count']} 篇。")
    lines.extend(["", "## 查询与候选证据", ""])
    for run in audit["runs"]:
        operation = run["operation"]
        lines.append(f"- `{display(run['id'])}` · `{display(operation['source'])}` · `{run['status']}` · "
                     f"{display(operation['query'])} · {display(run['evidence_locator'])}")
        if run["truncated_rows"]:
            lines.append(f"  - 本地取前 {run['row_count']} 行，另有 {run['truncated_rows']} 条匹配在上限外。")
        graph = run["graph"]
        if graph:
            edge_locs = sorted({edge["locator"] for paths in graph["paths"].values() for edge in paths})
            lines.append(f"  - 已定位引文边 {display(', '.join(edge_locs[:8])) or '0 条'}。待定位端点 {len(graph['unresolved_endpoints'])} 条，歧义端点 {len(graph['ambiguous_endpoints'])} 条。")
    candidates = audit["candidates"]
    if candidates:
        lines.extend(["", f"下列为前 {min(12, len(candidates))} 条复核候选，共 {len(candidates)} 条。"])
    for candidate in candidates[:12]:
        record = candidate["records"][0]
        lines.append(f"- {display(candidate['title'])} · `{candidate['screening']}` · {display(candidate['relevance_reason'])} · {display(record['locator'])}")
    lines.extend(["", "## 残余遗漏复核", ""])
    for entry, detail in zip(audit["omissions"]["residual"][:16], summary["residual"][:16]):
        findings = ", ".join(dict.fromkeys(f"{item['run_id']}/{item['code']}" for item in entry["findings"]
                                           if item["strength"] != "reference_metadata_only"))
        best = [item for item in entry["findings"] if item["strength"] in {"local_replay", "observed", "source_note"}]
        locations = list(dict.fromkeys(loc for item in best for loc in item["evidence"]))[:3] or entry["reference_evidence"][:2]
        lines.append(f"- `{display(entry['ref_id'])}` {display(entry['title'])} · `{entry['state']}` · {display(findings or entry['cause_status'])} · {display(', '.join(locations))}")
        lines.append("  - " + display(" ".join(detail["next_checks"][:2])))
    if len(summary["residual"]) > 16 or len(summary["recovery_evidence"]) > 12:
        lines.append("上方为节选。全部条目、命中依据和下一步见 summary.json。")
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


def matrix_csv(audit):
    table = io.StringIO(newline="")
    writer = csv.writer(table, lineterminator="\n")
    run_ids = [run["id"] for run in audit["runs"]]
    writer.writerow(["ref_id", "title", "eligibility", "baseline", "final", *map(spreadsheet_safe, run_ids)])
    for row in audit["matrix"]:
        writer.writerow([spreadsheet_safe(row["ref_id"]), spreadsheet_safe(row["title"]), row["eligibility"],
                         row["baseline_state"], row["final_state"], *[cell["state"] for cell in row["runs"]]])
    return table.getvalue()


def write_artifacts(out, audit):
    out = Path(out)
    write_json(out / "audit.json", audit)
    write_json(out / "summary.json", audit["summary"])
    write_text(out / "match-matrix.csv", matrix_csv(audit))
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


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="list input descriptors and the original output contract")
    inspect.add_argument("--root", required=True)
    inspect.add_argument("--out", required=True)
    lock = commands.add_parser("freeze", help="write the independent reference set lock")
    run = commands.add_parser("run", help="replay, diagnose, and write audit artifacts")
    for command in (lock, run):
        command.add_argument("--manifest", required=True)
        command.add_argument("--root", required=True)
        command.add_argument("--out", required=True)
        command.add_argument("--case", help="check supported explicit budget fields and case ID")
    lock_option = run.add_mutually_exclusive_group(required=True)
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
            result_errors, warnings = verify_result(case, read_json(args.result))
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
        manifest = read_json(args.manifest)
        if args.case:
            bind_case_budget(manifest, case_metadata(read_json(args.case)))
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
