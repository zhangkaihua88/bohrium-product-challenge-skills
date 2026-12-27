"""One-shot known-item audit from existing query logs, exports or local catalogues."""
import argparse
import re
import sys
from pathlib import Path

from audit import CoverageAudit, bind_case_budget
from coverage import display, matrix_csv, read_json, report, write_artifacts, write_json, write_text
from evidence import EvidenceStore, canonical, normalized, phrase_in
from identity import freeze
from verify import case_metadata, field_map, verify_audit, verify_result


def page(value):
    if isinstance(value, dict):
        if "path" in value or "file" in value:
            result = page(value.get("path") or value["file"])
            result.update({k:v for k,v in value.items() if k in ("at","fields","format","singleton","page")})
            return result
        raise ValueError("Expected a source file or an array under a declared role.")
    path, mark, at = value.partition("#")
    return {"path": path, **({"at": at} if mark else {})}


def given(value):
    return value is True or isinstance(value, str) and value.lower() in ("true", "yes", "1")


def material(case, names, explicit):
    if explicit:
        return page(explicit)
    for key in names:
        data = case.get(key)
        if isinstance(data, list):
            return {"path": "case.json", "at": "/" + key}
        if isinstance(data, dict) and isinstance(data.get("records"), list):
            return {"path": "case.json", "at": "/" + key + "/records"}
        if data:
            return page(data)
    return None


def from_exports(args, case, root):
    meta = case_metadata(case)
    scope = case.get("scope") or {}
    question = args.question or case.get("research_question") or case.get("question") or (scope.get("question") if isinstance(scope,dict) else scope)
    if not question:
        raise ValueError("Supply --question from the task.")
    if args.no_reference and args.known:
        raise ValueError("Choose either an independent file or --no-reference.")
    known = material(case, ("reference_set", "known_set", "known_works"), args.known)
    if not known and not args.no_reference:
        raise ValueError("Bind the independent list with --known FILE or --no-reference if unavailable.")
    reference = {"basis": "provided", "version": str(case.get("reference_version") or "input-snapshot"),
                 "description": "Independent list in the original materials" if known else "No independent list available",
                 "locator": (known["path"] + ("#" + known["at"] if known.get("at") else "")) if known else "case.json",
                 "pages": [known] if known else []}
    if args.eligible:
        reference.update(default_eligibility="include", default_reason=args.eligible)
    sources, runs = {}, []
    if (args.first or args.catalog) and args.history:
        raise ValueError("Use one of --history, --first or --catalog for the baseline.")
    supplied = args.first or args.catalog
    source = None if supplied else material(case, ("query_log", "search_log", "search_runs"), args.history)
    entries = EvidenceStore(root).page(source) if source else []
    for phase, items in (("baseline", args.first), ("supplement", args.extra)):
        for source_name, query, path in items:
            entries.append(("manifest.json#/runs/" + str(len(entries)), {
                "phase": phase, "source": source_name, "query": query, "path": path, "complete": args.complete}))
    for index, (loc, row) in enumerate(entries, 1):
        name = row.get("source") or row.get("database")
        phase = row.get("phase")
        if phase not in ("baseline", "supplement") or not name:
            raise ValueError(f"{loc} needs a source and baseline/supplement phase.")
        if phase == "baseline" and runs and runs[-1]["phase"] == "supplement":
            raise ValueError("Supply the original baseline before supplementary steps.")
        path = row.get("path") or row.get("response_path") or row.get("file")
        if "pages" in row:
            pages = [page(v) for v in row["pages"]]
        elif path:
            pages = [page(path)]
            if row.get("at"):
                pages[0]["at"] = row["at"]
        elif isinstance(row.get("results"), list) and "#/" in loc:
            pages = [page(loc+"/results")]
        else:
            pages = []
        if not pages and row.get("status", "ok") in ("", "ok"):
            row = dict(row, status="missing", detail=f"No retained response available at {loc}")
        settings = {k: row[k] for k in ("completion_boundary", "detail", "captured_at", "from", "to", "fields") if row.get(k)}
        qid = row.get("query_id") or row.get("id") or f"q{index}"
        query = row.get("query") or row.get("query_text")
        run = {"id": str(qid), "phase": phase, "source": name, "mode": "retained", "query": query,
               "locator": loc, "status": row.get("status") or "ok", "complete": given(row.get("complete", args.complete)),
               "pages": pages, **settings}
        if phase == "supplement":
            # A query log contains attempts already made, never a menu to optimize after seeing returns.
            run.update(required=True)
            if row.get("parent"):
                run["parent"] = str(row["parent"])
        runs.append(run)
        sources.setdefault(name, {"id": name, "locator": loc, "scope": "retained responses only"})
    if not args.catalog and (args.term or args.expand or args.more is not None or args.limit is not None):
        raise ValueError("Local terms, field changes and limits require --catalog.")
    if args.catalog:
        if runs or not args.term:
            raise ValueError("--catalog requires --term and is separate from the existing query log.")
        sources["catalog"] = {"id": "catalog", "locator": "manifest.json#/sources/0/pages", "complete": args.complete,
                              "scope": "supplied ordered local files", "pages": [page(p) for p in args.catalog]}
        op = {"id": "title", "phase": "baseline", "source": "catalog", "mode": "filter",
              "locator": "manifest.json#/runs/0", "fields": ["title"], "all": [args.term],
              "query": "TITLE(" + " OR ".join(args.term) + ")"}
        if args.limit is not None:
            op["limit"] = args.limit
        runs.append(op)
        if args.expand or args.more is not None:
            fields = list(dict.fromkeys(["title", *args.expand]))
            child = {**op, "id": "expand", "phase": "supplement", "locator": "manifest.json#/runs/1",
                     "parent": op["id"], "fields": fields, "repairs": ["field_restriction", "result_limit"],
                     "query": " OR ".join(fields) + " contains " + " OR ".join(args.term)}
            if args.more is not None:
                child["limit"] = args.more
            runs.append(child)
    if not any(r["phase"] == "baseline" for r in runs):
        raise ValueError("Bind the real query log with --history FILE, --first SOURCE QUERY RESPONSE or --catalog FILE --term TERM.")
    graph = {}
    if args.cited_in:
        seeds = list(sources)
        if not args.catalog:
            for row in runs:
                if row["phase"] == "baseline":
                    sources[row["source"]].setdefault("pages", []).extend(row["pages"])
        if "cited-collection" in sources:
            raise ValueError("Use an explicit manifest to disambiguate this source.")
        sources["cited-collection"] = {"id": "cited-collection", "locator": args.cited_in, "complete": args.complete,
                                       "pages": [page(args.cited_in)], "scope": "retained endpoint records"}
        graph = {"crossref_sources": seeds, "locator": "manifest.json#/graph", "complete": False}
        runs.append({"id": "backward", "parent": runs[0]["id"], "phase": "supplement", "source": "cited-collection",
                     "mode": "citations", "direction": "backward", "seeds": "baseline_hits",
                     "query": "Backward links from confirmed baseline works in supplied Crossref references",
                     "repairs": ["unresolved", "source_snapshot_gap", "field_restriction", "query_terms", "result_limit"]})
    paid = sum(r["phase"] == "supplement" for r in runs)
    caps = [v for limits in (meta, meta.get("budget"), meta.get("constraints")) if isinstance(limits, dict)
            for key in ("supplement_queries", "supplement_query_budget") if type(v := limits.get(key)) is int]
    if args.budget is not None:
        caps.append(args.budget)
    if not caps:
        caps = [limits["total_queries"] - (len(runs) - paid) for limits in (meta, meta.get("budget"), meta.get("constraints"))
                if isinstance(limits, dict) and type(limits.get("total_queries")) is int]
    if paid and not caps:
        raise ValueError("Supply the authorized --budget for supplements.")
    cap = min(caps) if caps else 0
    if sum(bool(q.get("required")) for q in runs) > cap:
        raise ValueError("Recorded supplements exceed the case allowance. Check the query units.")
    return {"schema_version": "coverage-audit/v1", "case_id": meta.get("case_id"),
            "scope": {**(scope if isinstance(scope,dict) else {}), "question": question},
            "reference": reference, "sources": list(sources.values()), "runs": runs, "graph": graph,
            "budget": {"supplement_queries": cap}}


def title_check(title, query):
    match = re.fullmatch(r"TITLE\s*\(([^()]+)\)", query.strip(), re.I)
    if match and re.fullmatch(r'[\w\s"-]+', match[1]) and not re.search(r"\b(?:AND|NOT)\b", match[1], re.I):
        terms = re.split(r"\s+OR\s+", match[1], flags=re.I)
        if title and all(normalized(t) and not phrase_in(normalized(t), normalized(title)) for t in terms):
            return "已知题名不含所列标题词。仅为本地对照，远端未返回的原因仍待核实。"
    return None


def concise(audit):
    queries = {r["id"]: r for r in audit["runs"]}
    def reasons(items):
        result = []
        for item in items:
            diagnosis = []
            for clue in item["findings"]:
                run = queries[clue["run_id"]]
                op, facts = run["operation"], clue["facts"]
                note = {k: facts[k] for k in ("searched_fields", "other_field_matches", "alternatives", "field", "value", "from",
                                               "to", "status", "detail", "rank", "limit", "reason","alignment") if k in facts}
                if clue["code"] == "unresolved":
                    note["note"] = title_check(item["title"], op["query"]) or "现有响应不能证明具体漏检机制。"
                diagnosis.append({"query_id": run["id"], "source": op["source"], "code": clue["code"], "strength": clue["strength"],
                                  "evidence": clue["evidence"], **note})
            result.append({"ref_id": item["ref_id"], "title": item["title"], "state": item["state"],
                           "reference": item["reference_evidence"], "findings": diagnosis, "cause_status": item["cause_status"]})
        return result
    candidates = []
    for item in audit["candidates"]:
        first = item["records"][0]
        candidates.append({"rank": item["review_priority"], "title": item["title"], "ids": first["ids"],
                           "year": first["year"], "first_author": first["first_author"], "version": first["version"],
                           "access": first["access"], "publication_status":first["publication_status"],
                           "screening": item["screening"], "reason": item["relevance_reason"],
                           "reference_ids": item["matched_references"],
                           "sources": [{"source": row["source"], "location": row["locator"], "retrievals": row["retrievals"]}
                                       for row in item["records"]]})
    rounds = audit["supplement"]["rounds"]
    log = [{"query_id": r["id"], "source": r["operation"]["source"], "query": r["operation"]["query"],
            "locator": r["evidence_locator"], "status": r["status"], "detail": r["detail"], "rows": r["row_count"],
            "confirmed": r["confirmed_reference_hits"], "response": [p["locator"] for p in r["retained_pages"]],
            "mode": r["operation"]["mode"], **{k:r["operation"][k] for k in ("fields","from","to","limit") if k in r["operation"]}}
           for r in queries.values()]
    known = {r["ref_id"]: r for r in audit["reference_set"]["records"]}
    hits, new, works = [], audit["coverage"]["added_reference_hits"], []
    for row in audit["matrix"]:
        ref_id = row["ref_id"]
        target = known[ref_id]
        if row["baseline_state"] == "hit":
            hits.append(ref_id)
        evidence = []
        for cell in row["runs"]:
            run = queries[cell["run_id"]]
            for match in cell["matches"]:
                links = (run["graph"] or {}).get("paths", {}).get(match["location"], [])
                evidence.append({"query_id": run["id"], "match": match["state"], "method": match["method"],
                                 "location": match["location"], "edge_locations": [e["locator"] for e in links]})
        works.append({"ref_id": ref_id, "title": row["title"], "baseline": row["baseline_state"], "final": row["final_state"],
                      "eligibility": row["eligibility"], "reference": [{"location": m["locator"], "reason": m["reason"],
                      "access": m["access"], "version": m["version"]} for m in target["members"]], "observed": evidence})
    notes = []
    recovered = []
    locations = {row["locator"]:row for item in audit["candidates"] for row in item["records"]}
    for work in works:
        label = work["ref_id"]
        works_before = [e for e in work["observed"] if queries[e["query_id"]]["phase"]=="baseline"]
        if label in new:
            first = next(e for e in work["observed"] if e["match"]=="hit")
            recovered.append({"ref_id":label,"before":work["baseline"],"reference":work["reference"][0]["location"],**first})
        for event in works_before:
            row = locations[event["location"]]
            where = event["location"]
            if event["method"]=="publication_version":
                notes.append(f"{label} · {where} 版本 {row['version']} 与参考 {work['reference'][0]['version']} 不同，初检不计。")
            if event["method"]=="identifier_conflict":
                notes.append(f"{label} · {where} 标识 {row['ids']} 与参考 {known[label]['ids']} 有冲突，需核对原件。")
        if any("restrict" in m["access"].lower() or m["access"] in ("closed","denied","full_text_unavailable")
               for m in work["reference"]):
            notes.append(f"{label} · {work['reference'][0]['location']} 标有全文限制，书目命中单独判断。")
    for run in queries.values():
        if not run["complete"]:
            why = ("图或端点不完整，不能外推引用网络。" if run["graph"] else "缺少返回不能断言漏检。")
            notes.append(f"{run['id']} · {run['operation']['source']} · {run['status']} · {run['evidence_locator']}，{why}")
    def stats(phase):
        item = audit["coverage"][phase]
        return {"eligible": item["eligible"], **item["counts"], "coverage": item["coverage"],
                "confirmed_fraction": item["confirmed_fraction"], "coverage_interval": item["coverage_interval"],
                "omission_rate": item["counts"]["miss"]/item["eligible"] if item["coverage"] is not None else None,
                "omission_interval": item["observed_omission_interval"]}
    return {"case_id": audit["case_id"], "status": audit["status"], "scope": audit["scope"],
            "measurement_scope":"仅限冻结的合资格工作与已执行的留存检索。无全文权限不否定书目命中，留存缺口不证明全库缺失。",
            "reference_lock_sha256":audit["reference_set"]["sha256"], "eligible_reference_count":len([w for w in works if w["eligibility"]=="include"]),
            "baseline_hit_refs":sorted(hits),"added_reference_hits":new,"final_hit_refs":sorted(hits+new),
            "coverage":{"baseline": stats("baseline"), "final":stats("final"), "confirmed_gain_fraction":audit["coverage"]["confirmed_gain_fraction"]},
            "recovered_misses":[w["ref_id"] for w in works if w["ref_id"] in new and w["baseline"]=="miss"],
            "resolved_unknowns":[w["ref_id"] for w in works if w["ref_id"] in new and w["baseline"]!="miss"],
            "baseline_omissions":reasons(audit["omissions"]["baseline"]), "residual_omissions":reasons(audit["omissions"]["residual"]),
            "query_log":log, "supplementary_queries":rounds, "supplement_queries_used":len(rounds),
            "stop_reason":audit["supplement"]["stop_reason"], "works":works, "candidates":candidates,
            "recovery_evidence":recovered,
            "uncertainty":notes + audit["uncertainty"] + ["仅核对约定响应与本地目录，不推断数据库完整性和全文权限。"]}


def narrative(audit, facts):
    lines = [report(audit).rstrip(), "", "## 逐篇抽查与下一步", "", facts["measurement_scope"]]
    for row in facts["recovery_evidence"][:10]:
        lines.append(f"- {display(row['ref_id'])} · 初检 {row['before']}，{display(row['query_id'])} 新确认。"
                     f"{display(row['reference'])} ↔ {display(row['location'])} · {display(row['method'])}")
        if row["edge_locations"]:
            lines.append("  - 路径证据 " + display("、".join(row["edge_locations"][:5])))
    for item in facts["residual_omissions"][:12]:
        codes = {e["code"] for e in item["findings"]}
        hint = next((e.get("note") for e in item["findings"] if e.get("note","").startswith("已知题名")), "")
        if "identifier_conflict" in codes or "publication_version" in codes:
            hint += "核对正式版标识及版本关系，暂缓合并。"
        elif "result_limit" in codes:
            hint += "按实际返回顺序核对截断位置，获准后扩页。"
        elif "time_window" in codes:
            hint += "核对出版与入库时间，保持纳入窗口独立。"
        elif "field_restriction" in codes:
            hint += "核对摘要或主题词中的具体命中字段。"
        elif "access_or_execution" in codes or item["state"]=="unobserved":
            hint += "核对访问权限或缺页，获准后将重试独立计次。"
        else:
            hint += "优先核对其他获准来源、稳定标识或引用路径。"
        lines.append(f"- {display(item['ref_id'])} · {display(hint)}")
    lines.extend("- "+display(note) for note in facts["uncertainty"][:8] if " · " in note)
    lines.append("逐篇全表及证据见 findings.json，原记录及限制见 audit.json。")
    return "\n".join(lines)+"\n"


def project(value, rule):
    if not isinstance(rule,dict):
        return value
    if isinstance(value,list):
        return [project(item,rule.get("items")) for item in value]
    if isinstance(value,dict):
        props=rule.get("properties",{})
        return {name:project(item,props.get(name)) for name,item in value.items()
                if rule.get("additionalProperties") is not False or name in props}
    return value


def deliver(args):
    root, out = args.input, args.out
    case = read_json(root/"case.json")
    metadata = case_metadata(case)
    checkpoint = {"case_id":metadata.get("case_id"),"status":"partial","uncertainty":["Awaiting evidence."]}
    result_path = out/"result.json"
    if not args.check and not result_path.exists():
        write_json(result_path,checkpoint)
    try:
        manifest = read_json(args.manifest) if args.manifest else from_exports(args,case,root)
        bind_case_budget(manifest,metadata)
        lock = out/"reference-lock.json"
        if not args.check:
            write_json(out/"manifest.json",manifest)
            if not lock.exists():
                write_json(lock,freeze(manifest["reference"],EvidenceStore(root)))
        audit = CoverageAudit(manifest,EvidenceStore(root),read_json(lock)).run("targeted")
        facts = concise(audit)
        if not args.check:
            write_artifacts(out,audit)
            write_text(out/"report.md",narrative(audit,facts))
            write_json(out/"findings.json",facts)
        contract = metadata.get("output_contract",{})
        if isinstance(contract,dict):
            contract = contract.get("properties",contract.get("fields",contract.get("required_fields",contract)))
        fields = field_map(contract,[])
        if isinstance(metadata.get("output_contract"),dict):
            required = metadata["output_contract"].get("required",[])
            if isinstance(required,list):
                for key in required:
                    if isinstance(key,str):
                        fields.setdefault(key,{})
        aliases = dict(pair.split("=",1) for pair in args.rename)
        result = {"case_id":audit["case_id"]}
        for key in fields or facts:
            path = aliases.get(key,key).split(".")
            entry = facts
            for token in path:
                if not isinstance(entry,dict) or token not in entry:
                    break
                entry = entry[token]
            else:
                result[key] = project(entry,fields.get(key))
        errors,warnings = verify_result(case,result)
        problems = errors+warnings
        if problems and "status" in result:
            result["status"]="partial"
        if not args.check:
            write_json(result_path,result)
        saved = read_json(result_path)
        issues = verify_audit(read_json(out/"audit.json"), EvidenceStore(root))
        for name,expected in (("manifest.json",manifest),("reference-lock.json",audit["reference_set"]),
                              ("audit.json",audit),("findings.json",facts)):
            if canonical(read_json(out/name))!=canonical(expected):
                issues.append(f"Mismatch on replay of {name}")
        if (out/"match-matrix.csv").read_text(encoding="utf8")!=matrix_csv(audit):
            issues.append("Coverage matrix differs from observations")
        if (out/"report.md").read_text(encoding="utf8")!=narrative(audit,facts):
            issues.append("Report text differs from the evidence")
        if any(key not in saved or canonical(saved[key])!=canonical(v) for key,v in result.items()):
            issues.append("result.json differs from bound scientific facts")
        if args.check:
            errors,warnings = verify_result(case,saved)
            problems = errors + warnings
        manual = sorted(set(saved)-set(result))
        if issues:
            raise ValueError(issues)
        receipt = {"case_id": audit["case_id"],"status":audit["status"] if not problems else "partial",
                   "before":len(facts["baseline_hit_refs"]), "after":len(facts["final_hit_refs"]),
                   "eligible":facts["eligible_reference_count"],"supplements":facts["supplement_queries_used"],
                   "unconfirmed":len(facts["residual_omissions"]),"needs_attention":problems[:10],"manual_fields":manual}
        write_json(out/"check.json", receipt)
        print(canonical(receipt))
        return 2 if problems else 0
    except (OSError, KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
        checkpoint["uncertainty"]=[str(error)]
        if not args.check and result_path.exists():
            try:
                if read_json(result_path).get("uncertainty")==["Awaiting evidence."]:
                    write_json(result_path,checkpoint)
            except (ValueError,OSError,AttributeError):
                pass
        write_json(out/"check.json",checkpoint)
        print(canonical(checkpoint))
        return 2


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--check",action="store_true",help="Recompute against original inputs and check the delivered results")
    for name in ("known","history","eligible","question","cited-in"):
        parser.add_argument("--"+name)
    for name in ("first","extra"):
        parser.add_argument("--"+name,action="append",nargs=3,default=[],metavar=("SOURCE","QUERY","PATH"))
    for name in ("catalog","term","expand"):
        parser.add_argument("--"+name,action="append",default=[])
    for name in ("limit","more","budget"):
        parser.add_argument("--"+name,type=int)
    parser.add_argument("--rename",action="append",default=[],metavar="OUTPUT=FACT.PATH")
    parser.add_argument("--complete", action="store_true")
    parser.add_argument("--no-reference", action="store_true")
    sys.exit(deliver(parser.parse_args()))
