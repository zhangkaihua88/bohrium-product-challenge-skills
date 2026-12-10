"""Project a replay ledger into a case-native result under the declared contract.

The ledger is the evidence source of truth.  This module keeps every selected
field's pointer and every record's source occurrences, then maps the canonical
bundle onto whatever `output_contract` the case declares.  A field the contract
requires but the evidence cannot supply is filled with an honest structural
default and reported as a gap; it is never invented as literature metadata.
"""

import copy
import json
import re

from sources import CORE_FIELDS, write_json


STATUS = {"evaluated": "completed", "partial": "partial", "blocked": "blocked"}

TOP_ALIASES = {
    "case_id": ["case_id", "case", "task_id", "id", "案例编号", "案例标识"],
    "research_question": ["research_question", "question", "objective", "topic", "aim", "研究问题", "研究主题"],
    "records": ["records", "works", "papers", "articles", "candidates", "results", "items",
                "documents", "publications", "literature", "entries", "bibliography",
                "记录", "文献", "候选", "结果"],
    "sources": ["sources", "databases", "providers", "source_coverage", "来源", "数据库"],
    "queries": ["queries", "search_queries", "query_log", "requests", "检索", "查询"],
    "coverage": ["coverage", "completeness", "coverage_summary", "覆盖", "完整性"],
    "topic_coverage": ["topic_coverage", "topic_scope", "search_coverage", "主题覆盖"],
    "topic_sources": ["topic_sources", "search_sources", "主题来源"],
    "references": ["references", "citations", "citation_graph", "reference_expansions",
                   "citation_paths", "引用", "参考文献"],
    "imports": ["imports", "local_imports", "incremental_import", "local_comparisons",
                "import_comparisons", "入库", "增量"],
    "quality": ["quality", "quality_checks", "integrity", "publication_status", "质量", "核验"],
    "screening": ["screening", "decisions", "selection", "ranking", "ranked", "screened",
                  "筛选", "排序", "判定"],
    "status": ["status", "run_status", "state", "execution_status", "result_status", "状态"],
    "uncertainty": ["uncertainty", "limitations", "missing", "gaps", "unresolved", "不确定", "缺口"],
    "method": ["method", "methods", "approach", "notes", "summary", "description", "方法", "说明"],
    "counts": ["counts", "statistics", "summary_counts", "metrics", "统计"],
    "evidence": ["evidence", "provenance", "source_records", "audit", "trace", "证据", "溯源"],
    "artifacts": ["artifacts", "files", "outputs", "deliverables", "产物", "文件"],
    "batches": ["batches", "source_batches", "responses", "批次", "响应"],
}

RECORD_ALIASES = {
    "id": ["id", "work_id", "paper_id", "record_id", "key", "uid", "标识"],
    "title": ["title", "article_title", "题名", "标题"],
    "authors": ["authors", "author", "author_list", "creators", "作者"],
    "year": ["year", "publication_year", "pub_year", "出版年", "年份"],
    "venue": ["venue", "journal", "journal_title", "container_title", "source_title", "期刊", "来源刊"],
    "doi": ["doi"],
    "pmid": ["pmid"],
    "pmcid": ["pmcid", "pmc_id"],
    "type": ["type", "publication_type", "document_type", "article_type", "文献类型"],
    "abstract": ["abstract", "summary", "摘要"],
    "url": ["url", "link", "landing_page", "链接"],
    "sources": ["sources", "databases", "providers", "source_databases", "source_database",
                "来源", "数据库"],
    "decision": ["decision", "inclusion", "include", "selection", "筛选决定", "纳入"],
    "reason": ["reason", "relevance", "rationale", "justification", "理由", "相关性依据"],
    "priority": ["priority", "rank", "order", "排序", "优先级"],
    "evidence": ["evidence", "anchors", "quotes", "证据", "引文"],
    "provenance": ["provenance", "source_records", "source_locations", "trace", "溯源", "来源定位"],
    "field_sources": ["field_sources", "fields", "field_provenance", "metadata_sources", "字段来源"],
    "status": ["status", "state", "状态"],
    "edition_types": ["edition_types", "versions", "版次"],
    "identity_conflicts": ["identity_conflicts", "conflicts", "标识冲突"],
}

_TOP = {re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", alias.casefold()): canonical
        for canonical, names in TOP_ALIASES.items() for alias in names}
_REC = {re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", alias.casefold()): canonical
        for canonical, names in RECORD_ALIASES.items() for alias in names}


def norm(value):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(value).casefold())


def field_value(work, field):
    entry = work.get("fields", {}).get(field)
    return entry.get("value") if isinstance(entry, dict) and entry.get("state") == "present" else None


def _selected(entry):
    if not isinstance(entry, dict):
        return None
    if entry.get("state") == "present":
        return {"state": "present", "value": entry.get("value"), "selected": entry.get("selected"),
                "has_alternatives": entry.get("has_alternatives")}
    if entry.get("state") == "source_specific":
        return {"state": "source_specific", "observations": entry.get("observations"), "reason": entry.get("reason")}
    return {"state": entry.get("state"), "reason": entry.get("reason")}


def record_view(work, decision, occurrences):
    provenance = []
    for member in work.get("members", []):
        occurrence = occurrences.get(member)
        if occurrence:
            provenance.append({"occurrence": member, "batch": occurrence.get("batch"),
                               "source": occurrence.get("source"), "file": occurrence.get("file"),
                               "locator": occurrence.get("locator"), "adapter": occurrence.get("adapter")})
    fields = work.get("fields", {})
    return {
        "id": work.get("id"),
        "work_id": work.get("id"),
        "title": field_value(work, "title"),
        "authors": field_value(work, "authors"),
        "year": field_value(work, "year"),
        "venue": field_value(work, "venue"),
        "doi": field_value(work, "doi"),
        "pmid": field_value(work, "pmid"),
        "pmcid": field_value(work, "pmcid"),
        "type": field_value(work, "type"),
        "abstract": field_value(work, "abstract"),
        "url": field_value(work, "url"),
        "sources": work.get("sources", []),
        "edition_types": work.get("edition_types", []),
        "identity_conflicts": work.get("identity_conflicts", []),
        "decision": decision.get("decision", "unassessed"),
        "reason": decision.get("reason"),
        "priority": decision.get("priority"),
        "evidence": decision.get("evidence", []),
        "provenance": provenance,
        "field_sources": {name: _selected(entry) for name, entry in fields.items()},
        "status": "conflict" if work.get("identity_conflicts") else ("assessed" if decision else "candidate"),
    }


def _source_summary(coverage):
    rows = []
    for source, item in sorted(coverage.get("per_source", {}).items()):
        rows.append({"source": source, "batches": item.get("batches"), "states": item.get("states"),
                     "row_count": item.get("row_count"), "work_count": len(item.get("works", [])),
                     "exclusive_works": item.get("exclusive_in_inputs"),
                     "fields_present_on_rows": item.get("fields_present_on_rows")})
    return rows


def _missing_fields(works):
    total = len(works)
    result = {}
    for field in CORE_FIELDS:
        present = sum(field_value(work, field) is not None for work in works)
        result[field] = {"present": present, "total": total, "missing": total - present}
    return result


def build_bundle(case, ledger, research_question=None):
    occurrences = {row["id"]: row for row in ledger.get("occurrences", [])}
    decisions = {item["work"]: item for item in ledger.get("screening", {}).get("decisions", [])}
    works = ledger.get("works", [])
    records = [record_view(work, decisions.get(work.get("id"), {}), occurrences) for work in works]
    coverage = ledger.get("coverage", {})
    topic = ledger.get("topic_coverage", {})
    gaps = {
        "source_gaps": ledger.get("source_gaps", []),
        "bounded_pages": ledger.get("bounded_pages", []),
        "unassigned_occurrences": ledger.get("unassigned_occurrences", []),
        "identity_review": ledger.get("identity_review", []),
        "rejected_assessments": ledger.get("screening", {}).get("rejected_assessments", []),
        "missing_fields": _missing_fields(works),
    }
    if research_question is None and isinstance(case, dict):
        for key in ("research_question", "question", "objective", "topic", "aim"):
            found = _find_key(case, key)
            if isinstance(found, str) and found.strip():
                research_question = found
                break
    counts = {
        "raw_occurrences": coverage.get("raw_occurrences"),
        "assigned_occurrences": coverage.get("assigned_occurrences"),
        "unique_editions": coverage.get("unique_editions"),
        "collapsed_occurrences": coverage.get("collapsed_occurrences"),
        "topic_raw_occurrences": topic.get("raw_occurrences"),
        "topic_unique_editions": topic.get("unique_editions"),
        "screened_includes": len(ledger.get("screening", {}).get("ranked_includes", [])),
        "identity_joins": len(ledger.get("identity_joins", [])),
        "reference_edges": len(ledger.get("reference_edges", [])),
    }
    return {
        "case_id": ledger.get("case_id"),
        "research_question": research_question,
        "status": STATUS.get(ledger.get("ledger_state"), ledger.get("ledger_state")),
        "records": records,
        "sources": _source_summary(coverage),
        "coverage": coverage,
        "topic_coverage": topic,
        "topic_sources": _source_summary(topic),
        "queries": ledger.get("queries", []),
        "references": {"edges": ledger.get("reference_edges", []),
                       "expansions": ledger.get("reference_expansions", []),
                       "graphs": ledger.get("graphs", {})},
        "imports": ledger.get("local_import_comparisons", []),
        "quality": ledger.get("quality", {}),
        "screening": ledger.get("screening", {}),
        "counts": counts,
        "uncertainty": gaps,
        "evidence": [{"batch": batch.get("id"), "source": batch.get("source"), "file": batch.get("file"),
                      "state": batch.get("state"), "request": batch.get("request"),
                      "request_evidence": batch.get("request_evidence"), "rows": batch.get("rows"),
                      "pagination": batch.get("pagination"), "issues": batch.get("issues")}
                     for batch in ledger.get("batches", [])],
        "batches": ledger.get("batches", []),
        "method": ("Replayed only the supplied Crossref, Europe PMC, publisher and retained-graph evidence. "
                   "Consolidated editions by normalized identifiers with conservative title/author/year review, "
                   "kept per-field pointers and per-occurrence source locations, and reported gaps instead of "
                   "filling them from assumptions."),
        "artifacts": [],
    }


def _types(schema):
    declared = schema.get("type") if isinstance(schema, dict) else None
    if declared is None:
        return []
    return declared if isinstance(declared, list) else [declared]


def _missing(schema):
    """Choose a value for a required field with no evidence.

    Returns (value, blocking, reason).  Affirmative placeholders are refused:
    only a contract const, a nullable type, or a neutral enum token may stand in
    without blocking the final result.
    """
    if not isinstance(schema, dict):
        return None, True, "required field has no schema and no supplied value"
    if "const" in schema:
        return schema["const"], False, "value fixed by the contract const"
    enum = schema.get("enum")
    if isinstance(enum, list) and enum:
        for neutral in ("unknown", "not_reported", "not_available", "pending",
                        "unavailable", "not_provided", "none", "n/a"):
            if neutral in enum:
                return neutral, False, "neutral enum value declared by the contract"
        return None, True, "no neutral enum value; refusing to pick an affirmative one"
    types = _types(schema)
    if "null" in types:
        return None, False, "contract allows null"
    if "object" in types:
        return {}, schema.get("minProperties", 0) > 0, "empty object structural placeholder"
    if "array" in types:
        return [], schema.get("minItems", 0) > 0, "empty array structural placeholder"
    return None, True, "required scalar has no supplied evidence"


def default_for(schema):
    if not isinstance(schema, dict):
        return None
    if "const" in schema:
        return schema["const"]
    if isinstance(schema.get("enum"), list) and schema["enum"]:
        for preferred in ("unknown", "partial", "blocked", "not_available", "not_provided"):
            if preferred in schema["enum"]:
                return preferred
        return schema["enum"][0]
    types = _types(schema)
    if "object" in types or "properties" in schema:
        return {}
    if "array" in types:
        return []
    if "integer" in types:
        return 0
    if "number" in types:
        return 0.0
    if "boolean" in types:
        return False
    if "null" in types:
        return None
    return ""


def resolve_alias(name, value, index):
    if name in value:
        return name
    key = norm(name)
    if key in index and index[key] in value:
        return index[key]
    for candidate in value:
        if norm(candidate) == key:
            return candidate
    return None


def project_value(value, schema, gaps, path, record=False):
    if not isinstance(schema, dict):
        return value
    types = _types(schema)
    if value is None:
        if "null" in types:
            return None
        if types or "const" in schema or "enum" in schema:
            result, blocking, reason = _missing(schema)
            gaps.append({"path": path, "reason": reason, "blocking": blocking})
            return result
        return None
    if "object" in types or (not types and isinstance(schema.get("properties"), dict)):
        if not isinstance(value, dict):
            result, blocking, reason = _missing(schema)
            gaps.append({"path": path, "reason": "expected object, evidence has another shape", "blocking": blocking})
            return result
        properties = schema.get("properties")
        if not isinstance(properties, dict):
            return value
        required = set(schema.get("required", []))
        output = {}
        for name, child in properties.items():
            mapped = resolve_alias(name, value, _REC if record else _TOP)
            if mapped is not None:
                canonical = _TOP.get(norm(mapped), mapped)
                output[name] = project_value(value[mapped], child, gaps, f"{path}/{name}",
                                             record=(canonical == "records" or record))
            elif name in required:
                result, blocking, reason = _missing(child)
                output[name] = result
                gaps.append({"path": f"{path}/{name}", "reason": reason, "blocking": blocking})
            elif schema.get("additionalProperties") is not False:
                continue
        return output
    if "array" in types:
        if not isinstance(value, list):
            value = [value]
        item_schema = schema.get("items")
        return [project_value(item, item_schema, gaps, f"{path}/{index}", record=record)
                for index, item in enumerate(value)]
    target = None
    for kind in ("string", "integer", "number", "boolean", "null"):
        if kind in types:
            target = kind
            break
    if target is None:
        if "enum" in schema:
            return value if value in schema["enum"] else default_for(schema)
        return value
    if target == "string":
        if isinstance(value, str):
            result = value
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            result = str(value)
        elif isinstance(value, dict):
            result = next((str(value[key]) for key in ("value", "text", "name", "id") if value.get(key) is not None), json.dumps(value, ensure_ascii=False))
        elif isinstance(value, list):
            result = json.dumps(value, ensure_ascii=False)
        else:
            result = str(value)
    elif target == "integer":
        try:
            result = int(value)
        except (TypeError, ValueError):
            result = None
            gaps.append({"path": path, "reason": "value is not an integer and cannot be invented", "blocking": True})
    elif target == "number":
        try:
            result = float(value)
        except (TypeError, ValueError):
            result = None
            gaps.append({"path": path, "reason": "value is not a number and cannot be invented", "blocking": True})
    elif target == "boolean":
        result = bool(value)
    else:
        result = None
    if isinstance(schema.get("enum"), list) and result not in schema["enum"]:
        result, blocking, reason = _missing(schema)
        gaps.append({"path": path, "reason": reason, "blocking": blocking})
    return result


def _find_key(value, key, depth=0):
    if isinstance(value, dict):
        if key in value:
            return value[key]
        if depth < 3:
            for item in value.values():
                found = _find_key(item, key, depth + 1)
                if found is not None:
                    return found
    elif isinstance(value, list) and depth < 3:
        for item in value:
            found = _find_key(item, key, depth + 1)
            if found is not None:
                return found
    return None


def _contract(case):
    contract = _find_key(case, "output_contract") if isinstance(case, dict) else None
    if isinstance(contract, str):
        try:
            contract = json.loads(contract)
        except ValueError:
            return None
    if not isinstance(contract, (dict, list)):
        return None
    return contract


def project(bundle, case):
    contract = _contract(case)
    gaps = []
    if contract is None:
        return dict(bundle), gaps
    if isinstance(contract, dict) and ("properties" in contract or contract.get("type") == "object"):
        result = project_value(bundle, contract, gaps, "result")
        if not isinstance(result, dict):
            result = {}
    else:
        fields = contract
        if isinstance(contract, dict):
            fields = next((contract[key] for key in ("fields", "required_fields", "required") if key in contract), contract)
        if isinstance(fields, list):
            fields = {item if isinstance(item, str) else item.get("name") or item.get("field") or item.get("key"): item
                      for item in fields if isinstance(item, (str, dict))}
        result = {}
        for name, declaration in (fields.items() if isinstance(fields, dict) else []):
            if name in {"files", "artifacts", "deliverables", "notes", "description", "format",
                        "additional_requirements"}:
                continue
            schema = ({key: item for key, item in declaration.items()
                       if key not in {"name", "field", "key"} and (key != "required" or isinstance(item, list))}
                      if isinstance(declaration, dict) else {})
            required = not (isinstance(declaration, dict) and declaration.get("required") is False)
            mapped = resolve_alias(name, bundle, _TOP)
            if mapped is not None:
                canonical = _TOP.get(norm(mapped), mapped)
                result[name] = project_value(bundle[mapped], schema, gaps, f"result/{name}",
                                             record=(canonical == "records" or _TOP.get(norm(name)) == "records"))
            elif required:
                result[name], blocking, reason = _missing(schema)
                gaps.append({"path": f"result/{name}", "reason": reason, "blocking": blocking})
    case_id = bundle.get("case_id")
    if case_id is not None and "case_id" not in result:
        result["case_id"] = case_id
        if isinstance(contract, dict) and contract.get("additionalProperties") is False:
            gaps.append({"path": "result/case_id", "reason": "case_id required by runtime but not declared in a closed contract"})
    return result, gaps


def judgment_template(case, ledger, limit=None, hints=None):
    occurrences = {row["id"]: row for row in ledger.get("occurrences", [])}
    decisions = {item["work"]: item for item in ledger.get("screening", {}).get("decisions", [])}
    works = []
    for work in ledger.get("works", []):
        evidence = []
        for member in work.get("members", []):
            occurrence = occurrences.get(member)
            if not occurrence:
                continue
            for observation in occurrence.get("observations", {}).get("title", []):
                raw = observation.get("raw")
                if observation.get("state") == "present" and isinstance(raw, str) and raw.strip():
                    evidence = [{"occurrence": member, "field": "title", "quote": raw}]
                    break
            if evidence:
                break
        abstract = field_value(work, "abstract")
        decision = decisions.get(work.get("id"), {})
        works.append({
            "work": work.get("id"),
            "title": field_value(work, "title"),
            "year": field_value(work, "year"),
            "venue": field_value(work, "venue"),
            "sources": work.get("sources", []),
            "abstract_excerpt": (abstract[:700] + "…") if isinstance(abstract, str) and len(abstract) > 700 else abstract,
            "suggested_evidence": evidence,
            "decision": decision.get("decision", "unassessed"),
            "reason": decision.get("reason", ""),
            "priority": decision.get("priority"),
        })
        if limit is not None and len(works) >= limit:
            break
    return {
        "case_id": ledger.get("case_id"),
        "instructions": ("Fill decision with include, exclude or review and a short reason for each work. "
                         "Keep suggested_evidence when it supports the decision; it quotes a supplied title "
                         "field and is re-verified by the script. Leave unassessed rows alone if evidence is "
                         "not enough. Priorities are optional positive integers; 1 ranks first."),
        "hints": hints,
        "works": works,
    }


def merge_judgments(plan, judgments):
    if not isinstance(judgments, dict) or not isinstance(judgments.get("works"), list):
        raise ValueError("Judgments must be an object with a works array")
    merged = {item.get("work"): item for item in plan.get("screening", [])
              if isinstance(item, dict) and item.get("work")}
    for item in judgments["works"]:
        work = item.get("work") or item.get("work_id")
        decision = item.get("decision")
        if decision in (None, "", "unassessed"):
            continue
        if decision == "review" or str(item.get("reason") or "").strip():
            entry = {"work": work, "decision": decision, "reason": item.get("reason")}
            if item.get("suggested_evidence"):
                entry["evidence"] = item["suggested_evidence"]
            if isinstance(item.get("priority"), int):
                entry["priority"] = item["priority"]
            merged[work] = entry
    plan = copy.deepcopy(plan)
    plan["screening"] = [merged[key] for key in sorted(merged)]
    return plan


def write_outputs(result_dir, result, report, gaps, overrides=None, final_ok=True, contract_errors=None):
    from pathlib import Path
    result_dir = Path(result_dir)
    blocking = [gap for gap in gaps if gap.get("blocking")]
    written = []
    target = result_dir / ("result.json" if final_ok else "result.draft.json")
    write_json(target, result)
    written.append(str(target))
    if not final_ok:
        write_json(result_dir / "gaps.json", {"blocking_gaps": blocking,
                                              "contract_errors": contract_errors or []})
        written.append(str(result_dir / "gaps.json"))
    write_json(result_dir / "assemble-report.json",
               {"final_written": final_ok, "blocking_gaps": len(blocking),
                "contract_errors": contract_errors or [], "gaps": gaps,
                "overrides": sorted(overrides or []), "report": report})
    written.append(str(result_dir / "assemble-report.json"))
    lines = ["# Federation run report", "",
             f"- Case: {report.get('case_id')}",
             f"- Ledger state: {report.get('ledger_state')}",
             f"- Final result written: {final_ok}",
             f"- Unique editions (all evidence): {report.get('counts', {}).get('unique_editions')}",
             f"- Unique editions (topic batches): {report.get('counts', {}).get('topic_unique_editions')}",
             f"- Raw occurrences: {report.get('counts', {}).get('raw_occurrences')}",
             f"- Sources: {', '.join(item['source'] for item in report.get('sources', []))}", "",
             "## Gaps", ""]
    if gaps:
        lines += [f"- {'BLOCKING ' if gap.get('blocking') else ''}`{gap['path']}`: {gap['reason']}" for gap in gaps]
    else:
        lines.append("- No structural contract gaps were produced.")
    if contract_errors:
        lines += ["", "## Contract errors", ""] + [f"- {item}" for item in contract_errors]
    if report.get("source_gaps"):
        lines += ["", "## Source gaps", ""]
        lines += [f"- {item.get('batch')} ({item.get('source')}): {item.get('state')} {item.get('reason') or ''}".rstrip()
                  for item in report["source_gaps"]]
    (result_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    written.append(str(result_dir / "report.md"))
    return written
