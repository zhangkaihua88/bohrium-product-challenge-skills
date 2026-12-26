"""Short, auditable result views. Counts are always per frozen work."""

from collections import Counter, defaultdict

ACTIONS = {
    "field_restriction": "核对匹配字段，获准后扩字段并核对排位。",
    "query_terms": "检查未满足的概念组或排除词，保留原词并试验证实的异名。",
    "time_window": "核对出版日期种类与精度，按许可调整发现窗口。",
    "import_boundary": "核对本地快照和导入时点，保持出版窗口独立。",
    "result_limit": "核对匹配顺序，按许可扩页或缩窄高噪声条件。",
    "identifier_anomaly": "查原标识符的拼写与版本，逐侧核实。",
    "identifier_conflict": "核对冲突标识符，记录双侧裁决。",
    "publication_version": "确认预印本与期刊版的关系和纳入协议。",
    "graph_gap": "检查引文方向、种子与缺失端点。",
    "source_snapshot_gap": "查其他获准快照或有向引文，保留本库边界。",
    "access_or_execution": "核对权限、缺页或超时，若获准重试则单独计次。",
    "insufficient_metadata": "补核缺失字段或日期精度。",
    "mapping_error": "核对原始字段与提取位置。",
    "reference_reuse": "另找独立的实际返回记录。",
    "material_unavailable": "核实材料路径或访问限制。",
    "unresolved": "核查原始查询与来源，暂缓因果判断。",
}


def breakdown(runs, eligible):
    hits = defaultdict(set)
    for run in runs:
        hits[run["operation"]["source"]].update(run["confirmed_reference_hits"])
    frequencies = Counter(ref for refs in hits.values() for ref in refs)
    return [{"source": key, "hit_count": len(ids), "unique_refs": sorted(ref for ref in ids if frequencies[ref] == 1),
             "shared_count": sum(frequencies[ref] > 1 for ref in ids),
             "confirmed_fraction": len(ids) / eligible if eligible else None}
            for key, ids in hits.items()]


def fraction(n, d):
    return n / d if d else None


def derive(audit):
    coverage = audit["coverage"]
    baseline, final = coverage["baseline"], coverage["final"]
    n = final["eligible"]
    supplement = audit["supplement"]
    runs = audit["runs"]
    matrix = {entry["ref_id"]: entry for entry in audit["matrix"]}
    initial = {item["ref_id"]: item for item in audit["omissions"]["baseline"]}
    rounds, recovered = [], []
    paid = [run for run in runs if run["phase"] == "supplement"]
    for step, run in zip(supplement["rounds"], paid, strict=True):
        added = step["new_reference_hits"]
        index = len(runs) - len(paid) + len(rounds)
        for ref_id in added:
            cell = matrix[ref_id]["runs"][index]
            hits = [m for m in cell["matches"] if m["state"] == "hit"]
            before = initial[ref_id]
            causes = [item for item in before["findings"] if item["strength"] != "reference_metadata_only"]
            recovered.append({"ref_id": ref_id, "baseline_state": before["state"], "reference": before["reference_evidence"][0],
                              "prior_findings": list(dict.fromkeys(item["run_id"] + "/" + item["code"] for item in causes)),
                              "run_id": run["id"], "source": run["operation"]["source"],
                              "changed": sorted(run["changes_from_parent"]),
                              "location": hits[0]["location"], "method": hits[0]["method"],
                              "edge_locations": [edge["locator"] for edge in (run.get("graph") or {}).get(
                                  "paths", {}).get(hits[0]["location"], [])]})
        rounds.append({"run_id": run["id"], "rows": run["row_count"], "status": run["status"],
                       "repeats": step["repeat_reference_hits"], "new": added,
                       "gain_fraction": fraction(len(added), n), "still_unconfirmed": n - len(step["cumulative_hits"]),
                       "predicted_but_unconfirmed": sorted(set(step["predicted_refs"]) - set(added)),
                       "unexpected_new": sorted(set(added) - set(step["predicted_refs"]))})
    residual = []
    for item in audit["omissions"]["residual"]:
        strong = [entry for entry in item["findings"] if entry["strength"] != "reference_metadata_only"]
        codes = list(dict.fromkeys(entry["code"] for entry in strong))
        residual.append({"ref_id": item["ref_id"], "state": item["state"], "causes": codes,
                         "next_checks": list(dict.fromkeys(ACTIONS[key] for key in codes or ["unresolved"])),
                         "evidence": list(dict.fromkeys(item["reference_evidence"] +
                                           [loc for finding in strong for loc in finding["evidence"]]))[:5]})
    def phase(key, stats):
        by_state = defaultdict(list)
        for row in matrix.values():
            by_state[row[key + "_state"]].append(row["ref_id"])
        hits = len(by_state["hit"])
        return {"eligible": n, "confirmed": hits, "point": stats["coverage"],
                "confirmed_fraction": fraction(hits, n), "coverage_interval": stats["coverage_interval"],
                "confirmed_omission_fraction": fraction(len(by_state["miss"]), n),
                "omission_interval": [fraction(len(by_state["miss"]), n), fraction(n - hits, n)],
                "unconfirmed": n - hits, "counts": stats["counts"], "by_state": dict(by_state)}
    return {"case_id": audit["case_id"], "status": audit["status"], "uncertainty": list(audit["uncertainty"]),
            "reference_sha256": audit["reference_set"]["sha256"],
            "baseline": phase("baseline", baseline), "final": phase("final", final),
            "source_contributions": {"baseline": breakdown([r for r in runs if r["phase"] == "baseline"], n),
                                     "final": breakdown(runs, n)},
            "recovered_misses": coverage["recovered_confirmed_omissions"],
            "resolved_unknowns": coverage["resolved_unobserved_or_review"],
            "change_in_confirmed_fraction": fraction(len(recovered), n),
            "miss_recovery_fraction": fraction(len(coverage["recovered_confirmed_omissions"]), baseline["counts"]["miss"]),
            "new_per_supplement": fraction(len(recovered), len(paid)),
            "budget": {"baseline_used": len(runs) - len(paid), "supplement_used": len(paid),
                       "supplement_cap": supplement["query_budget"], "stop": supplement["stop_reason"]},
            "rounds": rounds, "no_gain_runs": [item["run_id"] for item in rounds if not item["new"]],
            "recovery_evidence": recovered, "residual": residual}
