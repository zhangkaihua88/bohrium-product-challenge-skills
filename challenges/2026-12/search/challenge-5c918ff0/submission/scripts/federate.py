"""Command-line entry point. Reads only files under the supplied input root."""

import argparse
import json
import re
import sys
from itertools import islice
from pathlib import Path

from assemble import build_bundle, judgment_template, merge_judgments, project, write_outputs
from contract import basic_schema, check_result
from discovery import discover, find_case, write_plan
from identity import Resolver, coverage, merge
from sources import adapt_source, escape, load_json, map_row, read_rows, write_json
from workflows import compare_imports, expand, quality, queries, read_graph, screen


FAILURES = {"not_provided", "not_run", "rate_limited", "permission_denied", "timeout", "error", "unavailable"}
STAGES = ("sources", "queries", "references", "expand", "imports")


def discover_case(root, case_path=None):
    plan, report = discover(root, case_path)
    return plan, report


def assemble_case(root, plan, ledger, case_path=None, judgments=None, result_dir=None,
                  work_dir=None, override=None, native=None):
    if isinstance(judgments, (str, Path)):
        judgments = load_json(judgments)
    if isinstance(override, (str, Path)):
        override = load_json(override)
    if judgments is not None:
        plan = merge_judgments(plan, judgments)
        ledger = run(root, plan)
        if work_dir:
            write_json(Path(work_dir) / "ledger.final.json", ledger)
    if work_dir:
        write_json(Path(work_dir) / "plan.final.json", plan)
    if case_path is not None:
        case = load_json(case_path)
    else:
        _, case = find_case(root)
        case = case or {}
    bundle = build_bundle(case, ledger)
    bundle["artifacts"] = ["result.json", "report.md"]
    result, gaps = project(bundle, case)
    overrides = []
    if isinstance(override, dict):
        for key, value in override.items():
            result[key] = value
            overrides.append(key)
    if native is not None:
        result = load_json(native)
        gaps = []
        overrides.append("native")
    blocking = any(gap.get("blocking") for gap in gaps)
    contract_errors, unchecked = check_result(case, result) if case else ([], [])
    final_ok = not blocking and not contract_errors
    report = {"case_id": bundle.get("case_id"), "ledger_state": ledger.get("ledger_state"),
              "counts": bundle.get("counts"), "sources": bundle.get("sources", []),
              "topic_sources": bundle.get("topic_sources", []),
              "source_gaps": bundle.get("uncertainty", {}).get("source_gaps", []),
              "contract_errors": contract_errors, "unchecked": unchecked,
              "blocking_gaps": sum(bool(gap.get("blocking")) for gap in gaps), "final_written": final_ok,
              "screened": [record["id"] for record in bundle.get("records", [])
                           if record.get("decision") in {"include", "exclude", "review"}]}
    files = write_outputs(result_dir, result, report, gaps, overrides=overrides,
                          final_ok=final_ok, contract_errors=contract_errors)
    if work_dir:
        write_json(Path(work_dir) / "result.canonical.json", bundle)
    return result, gaps, report, ledger, files


def prepare_case(root, work, case_path=None, judgments=None, limit=None, result_dir=None):
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    plan, discovery = discover_case(root, case_path)
    write_json(work / "plan.json", plan)
    write_json(work / "discovery.json", discovery)
    ledger = run(root, plan)
    write_json(work / "ledger.json", ledger)
    case = load_json(case_path) if case_path else (find_case(root)[1] or {})
    hints = None
    if isinstance(case, dict):
        hints = {key: case[key] for key in ("research_question", "question", "objective", "topic",
                                            "inclusion_criteria", "exclusion_criteria") if key in case}
    template = judgment_template(case, ledger, limit=limit, hints=hints or None)
    judgment_path = work / "judgments.json"
    if isinstance(judgments, (str, Path)):
        judgment_path = Path(judgments)
        template = load_json(judgment_path)
    elif judgment_path.exists():
        write_json(work / "judgments.template.json", template)
    else:
        write_json(judgment_path, template)
    decisions = [item for item in template.get("works", []) if item.get("decision") in {"include", "exclude", "review"}]
    raw = {item["id"]: item for item in ledger["occurrences"]}
    records = []
    for edition in ledger["works"][:20]:
        fields = {field: edition["fields"].get(field, {}).get("selected")
                  for field in ("doi", "pmid", "title", "year", "venue", "type", "abstract")}
        evidence = {}
        for field, selected in fields.items():
            if selected:
                evidence[field] = {key: selected[key] for key in ("file", "locator", "pointer", "lines") if key in selected}
                if isinstance(selected.get("raw"), str):
                    evidence[field]["raw_excerpt"] = selected["raw"][:450 if field == "abstract" else 250]
        records.append({"id": edition["id"], "sources": edition["sources"], "members": edition["members"],
                        "aliases": sorted({str(alias["value"]) for member in edition["members"]
                                           for alias in raw[member]["aliases"]}),
                        "fields": {field: selected.get("value") if selected else None
                                   for field, selected in fields.items() if field != "abstract"},
                        "evidence": evidence})
    summary = {
        "case_id": ledger.get("case_id"),
        "ledger_state": ledger.get("ledger_state"),
        "batches": [{"id": item["id"], "source": item["source_label"], "role": item["role"],
                     "state": item["state"], "rows": item["retained_rows"], "file": item.get("file"),
                     "request": item.get("request"), "pagination": item.get("pagination")} for item in ledger["batches"]],
        "counts": {"raw_occurrences": ledger["coverage"].get("raw_occurrences"),
                   "unique_editions": ledger["coverage"].get("unique_editions"),
                   "topic_raw_occurrences": ledger.get("topic_coverage", {}).get("raw_occurrences"),
                   "topic_unique_editions": ledger.get("topic_coverage", {}).get("unique_editions")},
        "queries": [{"id": item["id"], "state": item["state"], "hits": len(item.get("hits", [])),
                     "batches": item.get("batches")} for item in ledger.get("queries", [])],
        "source_gaps": ledger.get("source_gaps", []),
        "bounded_pages": ledger.get("bounded_pages", []),
        "identity_review": len(ledger.get("identity_review", [])),
        "unclassified": discovery.get("unclassified", []),
        "warnings": discovery.get("warnings", []),
        "pending": discovery.get("pending", []),
        "judgments_filled": len(decisions),
        "judgments_unassessed": len(template.get("works", [])) - len(decisions),
        "works": records,
        "reference_edges": [{key: edge[key] for key in ("id", "source_edge_id", "file", "locator", "observed_relation", "from", "to", "is_citation")}
                            for edge in ledger["reference_edges"][:24]],
        "import_comparisons": [{key: item[key] for key in ("id", "state", "present_in_both", "only_observed_in_previous",
                                                         "only_observed_in_current", "previous", "current") if key in item}
                               for item in ledger["local_import_comparisons"]],
        "quality_claims": [claim for claim in ledger["quality"]["observed_claims"] if claim.get("target") or claim.get("claim") in
                           {"type", "publication_status"}][:24],
    }
    write_json(work / "summary.json", summary)
    lines = ["# Prepared federation run", "",
             f"- Case: {summary['case_id']}",
             f"- Ledger state: {summary['ledger_state']}",
             f"- Records: {summary['counts']['raw_occurrences']} occurrences / {summary['counts']['unique_editions']} editions (all evidence)",
             f"- Topic coverage: {summary['counts']['topic_raw_occurrences']} occurrences / {summary['counts']['topic_unique_editions']} editions (search batches only)",
             f"- Judgments: {summary['judgments_filled']} filled, {summary['judgments_unassessed']} unassessed", "",
             "## Batches", ""]
    lines += [f"- {item['id']} [{item['role']}] {item['source']}: {item['state']}, "
              f"{item['rows'] if item['rows'] is not None else 'unknown'} row(s)"
              for item in summary["batches"]]
    lines += ["", "## Queries", ""]
    lines += [f"- {item['id']}: {item['state']}, {item['hits']} hit(s)" for item in summary["queries"]] or ["- none"]
    lines += ["", "## Unresolved", ""]
    if summary["source_gaps"]:
        lines += [f"- gap: {item.get('batch')} ({item.get('source')}) {item.get('state')}" for item in summary["source_gaps"]]
    if summary["bounded_pages"]:
        lines += [f"- bounded page: {item}" for item in summary["bounded_pages"]]
    if summary["unclassified"]:
        lines += [f"- unclassified: {item.get('file')} ({item.get('reason')})" for item in summary["unclassified"]]
    if summary["warnings"]:
        lines += [f"- warning: {item.get('file')} {item.get('issue')}" for item in summary["warnings"]]
    if summary["pending"]:
        lines += [f"- pending parameter: {item.get('id')} {item.get('reason')}" for item in summary["pending"]]
    if summary["identity_review"]:
        lines.append(f"- identity review pairs: {summary['identity_review']}")
    if not any((summary["source_gaps"], summary["bounded_pages"], summary["unclassified"],
                summary["warnings"], summary["pending"], summary["identity_review"])):
        lines.append("- none observed in the supplied evidence")
    lines += ["", "## Top records", ""]
    lines += [f"- {item['id']} | {item['fields']['year']} | {(item['fields']['title'] or '')[:110]}"
              for item in summary["works"]] or ["- none"]
    lines += ["", f"Judgment template: {judgment_path}", "Fill decisions and reasons there, then run assemble (or prepare with --judgments)."]
    (work / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    if result_dir and decisions:
        assemble_case(root, plan, ledger, case_path=case_path, judgments=judgment_path,
                      result_dir=result_dir, work_dir=work)
    return plan, discovery, ledger, template, summary


def scan(root):
    def shapes(value, path="", depth=0):
        if isinstance(value, list):
            sample = value[0] if value else None
            yield {"pointer": path, "items": len(value), "first_keys": list(sample)[:24] if isinstance(sample, dict) else None}
        elif isinstance(value, dict) and depth < 4:
            for key, item in value.items():
                yield from shapes(item, f"{path}/{escape(key)}", depth + 1)

    files = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or not path.resolve().is_relative_to(root):
            continue
        entry = {"path": path.relative_to(root).as_posix(), "bytes": path.stat().st_size}
        if path.suffix.casefold() == ".json":
            try:
                value = load_json(path)
                if isinstance(value, dict):
                    entry["keys"] = list(value)[:40]
                entry["arrays"] = list(islice(shapes(value), 48))
            except (ValueError, OSError) as exc:
                entry["read_issue"] = str(exc)
        files.append(entry)
    return {"files": files}


def check_plan(plan):
    if not isinstance(plan, dict) or "sources" not in plan:
        raise ValueError("The plan needs an object with a sources array")
    for section in (*STAGES, "screening"):
        specs = plan.get(section, [])
        if not isinstance(specs, list) or any(not isinstance(item, dict) for item in specs):
            raise ValueError(f"The {section} section must be an array of objects")
        if section in STAGES:
            keys = [item.get("id") for item in specs]
            if any(not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", key) for key in keys):
                raise ValueError(f"Use nonempty letters/digits/._- identifiers in {section}")
            if len(set(keys)) != len(keys):
                raise ValueError(f"Ids must be unique within {section}")
    priorities = plan.get("field_priority", {})
    if not isinstance(priorities, dict) or any(not isinstance(order, list) or not all(isinstance(item, str) for item in order)
                                               for order in priorities.values()):
        raise ValueError("The field_priority map needs an ordered array of source names per field")
    if type(plan.get("allow_title_match", True)) is not bool:
        raise ValueError("allow_title_match must be true or false")


def source_batch(root, spec):
    label = spec["source"]
    family = adapt_source(label)
    adapter = spec.get("adapter", family)
    source = family if family != "generic" else label
    declared = spec.get("state")
    role = spec.get("role", "metadata")
    if role not in {"search", "metadata"} or adapter not in {"generic", "crossref", "europe_pmc", "publisher"}:
        raise ValueError("Invalid source role or adapter")
    info = {"id": spec["id"], "source": source, "source_label": label, "adapter": adapter,
            "role": role, "file": spec.get("file"),
            "request": spec.get("request"), "request_evidence": spec.get("request_evidence"), "snapshot": spec.get("snapshot"),
            "declared_state": declared, "reason": spec.get("reason"), "rows": 0, "retained_rows": None, "issues": []}
    if not info["file"]:
        info["state"] = declared if declared in FAILURES else "not_provided"
        return info, []
    try:
        rows, metadata, issues = read_rows(root, spec, adapter)
        info.update(metadata)
        info["issues"] = issues
        fields = spec.get("fields", {})
        if not isinstance(fields, dict) or any(not isinstance(paths, (str, list)) for paths in fields.values()):
            raise ValueError("Field overrides must be a map from a field to JSON pointer(s)")
        mapped = [map_row(row, adapter, fields, locator, info["file"], info["id"], source, lines,
                          f"{info['id']}:{index}") | {"adapter": adapter}
                  for index, (locator, row, lines) in enumerate(rows, 1)]
        info["rows"] = len(mapped)
        info["unassigned_rows"] = sum(bool(row["issues"]) for row in mapped)
        receipts = info.get("observed_response", {})
        http_status = receipts.get("/http_status", receipts.get("/status_code"))
        if type(http_status) is int and http_status >= 400:
            declared = {401: "permission_denied", 403: "permission_denied", 408: "timeout", 429: "rate_limited"}.get(http_status, "error")
            info["reason"] = info["reason"] or f"Observed HTTP status {http_status}"
        elif receipts.get("/status") in ("error", "failed", "failure"):
            declared = "error"
            info["reason"] = info["reason"] or "Response declares a failure"
        total = receipts.get("/hitCount", receipts.get("/message/total-results"))
        cursor = receipts.get("/nextCursorMark", receipts.get("/message/next-cursor"))
        if role == "search":
            info["pagination"] = {"reported_total": total, "cursor_present": bool(cursor), "selected_rows": len(mapped),
                                  "more_reported_than_selected": type(total) is int and total > len(mapped)}
        if declared in FAILURES and not mapped:
            info["state"] = declared
        elif issues or info["unassigned_rows"] or declared in FAILURES | {"partial"}:
            info["state"] = "partial"
        else:
            info["state"] = "captured" if mapped else "observed_empty"
        if mapped or info["state"] == "observed_empty":
            info["retained_rows"] = len(mapped)
        return info, mapped
    except (OSError, KeyError, IndexError, TypeError, ValueError) as exc:
        info["state"] = declared if declared in FAILURES else "error"
        info["issues"].append({"reason": str(exc)})
        return info, []


def topic_coverage(batches, occurrences, works, membership):
    searching = [batch for batch in batches if batch["role"] == "search"]
    if not searching:
        return {"scope": "no_search_receipts", "raw_occurrences": 0, "unique_editions": 0,
                "per_source": {}, "overlaps": [], "note": "No batch carries an executed topic query."}
    ids = {batch["id"] for batch in searching}
    rows = [row for row in occurrences if row["batch"] in ids]
    subset = {row["id"]: membership[row["id"]] for row in rows if row["id"] in membership}
    works = [work for work in works if any(member in subset for member in work["members"])]
    result = coverage(searching, rows, works, subset)
    result["scope"] = "search_batches_only"
    return result


def run(root, plan):
    check_plan(plan)
    batches, occurrences = {}, []
    for spec in plan["sources"]:
        source, rows = source_batch(root, spec)
        batches[source["id"]] = source
        occurrences.extend(rows)
    priorities = plan.get("field_priority", {})
    works, membership, joins, review = merge(occurrences, priorities, plan.get("allow_title_match", True))
    resolver = Resolver(occurrences, membership)
    query_results = queries(plan.get("queries", []), batches, occurrences, membership)
    edges, graphs = read_graph(root, plan.get("references", []), resolver)
    paths = expand(plan.get("expand", []), edges, graphs, resolver, query_results)
    imports = compare_imports(root, plan.get("imports", []), batches, occurrences, membership, resolver, priorities)
    screening = screen(plan.get("screening", []), works, occurrences, membership, resolver)
    gaps = [{"batch": batch["id"], "source": batch["source"], "state": batch["state"], "reason": batch["reason"],
             "issues": batch["issues"], "unassigned_rows": batch.get("unassigned_rows", 0)}
            for batch in batches.values() if batch["state"] not in {"captured", "observed_empty"}]
    bounds = [batch["id"] for batch in batches.values() if batch.get("pagination", {}).get("more_reported_than_selected")]
    available = any(batch["state"] in {"captured", "observed_empty", "partial"} for batch in batches.values())
    pending = any(item["state"] in {"partial", "blocked", "unavailable"}
                  for item in [*query_results.values(), *graphs.values(), *paths, *imports])
    pending = (pending or any(work["identity_conflicts"] for work in works) or bool(screening["rejected_assessments"])
               or any(item.get("reason") == "incompatible_identity" for item in review))
    topic = topic_coverage(list(batches.values()), occurrences, works, membership)
    return {"ledger_version": "1.0", "case_id": plan.get("case_id"), "scope": "supplied_material_only",
            "ledger_state": "blocked" if not available else "partial" if gaps or pending else "evaluated",
            "batches": list(batches.values()), "occurrences": occurrences, "works": works, "membership": membership,
            "unassigned_occurrences": [row["id"] for row in occurrences if row["id"] not in membership],
            "identity_joins": joins, "identity_review": review, "coverage": coverage(batches.values(), occurrences, works, membership),
            "topic_coverage": topic, "source_gaps": gaps, "bounded_pages": bounds, "queries": list(query_results.values()), "graphs": graphs,
            "reference_edges": edges, "reference_expansions": paths, "local_import_comparisons": imports,
            "quality": quality(occurrences, membership, resolver), "screening": screening}



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    scanner = commands.add_parser("scan", help="Inventory files and JSON array locations")
    scanner.add_argument("--input", type=Path, required=True)
    scanner.add_argument("--out", type=Path, required=True)
    runner = commands.add_parser("run", help="Generate the intermediate evidence ledger")
    runner.add_argument("--input", type=Path, required=True)
    runner.add_argument("--plan", type=Path, required=True)
    runner.add_argument("--out", type=Path, required=True)
    verifier = commands.add_parser("check", help="Check ledger replay and/or case-native result structure")
    verifier.add_argument("--input", type=Path)
    verifier.add_argument("--plan", type=Path)
    verifier.add_argument("--ledger", type=Path)
    verifier.add_argument("--case", type=Path)
    verifier.add_argument("--result", type=Path)
    discoverer = commands.add_parser("discover", help="Recognise supplied responses and draft a replay plan")
    discoverer.add_argument("--input", type=Path, required=True)
    discoverer.add_argument("--out", type=Path, required=True)
    discoverer.add_argument("--report", type=Path)
    discoverer.add_argument("--case", type=Path)
    judger = commands.add_parser("judge", help="Write a compact, evidence-anchored judgment template")
    judger.add_argument("--input", type=Path, required=True)
    judger.add_argument("--ledger", type=Path, required=True)
    judger.add_argument("--out", type=Path, required=True)
    judger.add_argument("--case", type=Path)
    judger.add_argument("--limit", type=int)
    assembler = commands.add_parser("assemble", help="Project the ledger onto the case output contract")
    assembler.add_argument("--input", type=Path, required=True)
    assembler.add_argument("--plan", type=Path, required=True)
    assembler.add_argument("--ledger", type=Path, required=True)
    assembler.add_argument("--out", type=Path, required=True)
    assembler.add_argument("--case", type=Path)
    assembler.add_argument("--judgments", type=Path)
    assembler.add_argument("--override", type=Path)
    assembler.add_argument("--native", type=Path)
    assembler.add_argument("--work", type=Path)
    preparer = commands.add_parser("prepare", help="Discover, replay, write the judgment template and a short summary")
    preparer.add_argument("--input", type=Path, required=True)
    preparer.add_argument("--work", type=Path, required=True)
    preparer.add_argument("--case", type=Path)
    preparer.add_argument("--judgments", type=Path)
    preparer.add_argument("--limit", type=int)
    preparer.add_argument("--result", type=Path)
    preparer.add_argument("--brief", action="store_true", help="Print the evidence summary as compact JSON")
    args = parser.parse_args()
    try:
        if args.command in {"scan", "run", "discover"}:
            root = args.input.resolve(strict=True)
            if not root.is_dir():
                raise ValueError("The input root must be a directory")
            if args.command == "scan":
                output = scan(root)
                write_json(args.out, output)
                print(f"Inventoried {len(output['files'])} files")
            elif args.command == "run":
                output = run(root, load_json(args.plan))
                write_json(args.out, output)
                print(f"{output['ledger_state']}: {len(output['occurrences'])} occurrence(s), {len(output['works'])} edition(s)")
            else:
                plan, report = discover_case(root, args.case)
                write_plan(args.out, plan)
                if args.report:
                    write_json(args.report, report)
                print(f"Discovered {len(plan['sources'])} batch(es), {len(plan['queries'])} query(ies), "
                      f"{len(report['unclassified'])} unclassified file(s)")
            return 0
        if args.command == "prepare":
            root = args.input.resolve(strict=True)
            plan, discovery, ledger, template, summary = prepare_case(
                root, args.work, case_path=args.case, judgments=args.judgments,
                limit=args.limit, result_dir=args.result)
            if args.brief:
                print(json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
            else:
                counts = summary["counts"]
                print(f"Prepared {args.work}/summary.md: {counts['raw_occurrences']} occurrence(s), "
                      f"{counts['unique_editions']} edition(s), topic {counts['topic_unique_editions']}; "
                      f"{summary['judgments_unassessed']} judgment row(s) to fill")
            return 0
        if args.command == "judge":
            root = args.input.resolve(strict=True)
            ledger = load_json(args.ledger)
            case = load_json(args.case) if args.case else (find_case(root)[1] or {})
            hints = None
            if isinstance(case, dict):
                hints = {key: case[key] for key in ("research_question", "question", "objective", "topic",
                                                    "inclusion_criteria", "exclusion_criteria") if key in case}
            template = judgment_template(case, ledger, limit=args.limit, hints=hints or None)
            write_json(args.out, template)
            print(f"Wrote {len(template['works'])} judgment row(s) to {args.out}")
            return 0
        if args.command == "assemble":
            root = args.input.resolve(strict=True)
            plan = load_json(args.plan)
            ledger = load_json(args.ledger)
            judgments = load_json(args.judgments) if args.judgments else None
            override = load_json(args.override) if args.override else None
            result, gaps, report, final_ledger, files = assemble_case(
                root, plan, ledger, case_path=args.case, judgments=judgments,
                result_dir=args.out, work_dir=args.work, override=override, native=args.native)
            case = load_json(args.case) if args.case else (find_case(root)[1] or {})
            errors, unchecked = check_result(case, result) if case else ([], [])
            for issue in errors:
                print("ERROR", issue, file=sys.stderr)
            for issue in unchecked:
                print("MANUAL CHECK", issue)
            status = "result.json" if report.get("final_written") else "result.draft.json (blocked by gaps or contract errors)"
            print(f"Assembled {args.out / status}: {len(gaps)} structural gap(s) "
                  f"({report.get('blocking_gaps', 0)} blocking), {len(errors)} contract error(s); "
                  f"ledger {final_ledger['ledger_state']}")
            return bool(errors)
        errors, unchecked = [], []
        if args.input and args.plan and args.ledger:
            regenerated = run(args.input.resolve(strict=True), load_json(args.plan))
            if regenerated != load_json(args.ledger):
                errors.append("The ledger differs from a fresh replay of the declared inputs and plan")
        elif args.input or args.plan or args.ledger:
            parser.error("Ledger replay requires --input, --plan and --ledger together")
        if args.case and args.result:
            contract_errors, unchecked = check_result(load_json(args.case), load_json(args.result))
            errors.extend(contract_errors)
        elif args.case or args.result or not args.ledger:
            parser.error("Case-native result checking requires --case and --result together")
        for issue in errors:
            print("ERROR", issue, file=sys.stderr)
        for issue in unchecked:
            print("MANUAL CHECK", issue)
        if not errors:
            print("Mechanical checks passed within the implemented scope")
        return bool(errors)
    except (OSError, KeyError, IndexError, TypeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
