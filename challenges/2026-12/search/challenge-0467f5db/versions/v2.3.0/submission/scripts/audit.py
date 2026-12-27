"""Compute reference-set coverage, auditable omissions and marginal gains."""

from collections import defaultdict

from evidence import fingerprint, normalized
from identity import cluster, evidence_locations, freeze
from identity import Matcher
from retrieval import CAUSES, FAILURES, Replay, endpoint, evaluate_filter, query_delta, query_shape, query_signature, row_endpoints, validate_query


def index_by_id(items, kind):
    result = {}
    for item in items:
        key = item.get("id")
        if not isinstance(key, str) or not key.strip() or key in result:
            raise ValueError(f"{kind} needs unique non-empty string IDs")
        result[key] = item
    return result


def validate_manifest(manifest):
    if manifest.get("schema_version") != "coverage-audit/v1":
        raise ValueError("manifest schema_version must be coverage-audit/v1")
    case_id = manifest.get("case_id")
    if type(case_id) is not int and not (isinstance(case_id, str) and case_id.strip()):
        raise ValueError("manifest case_id is required")
    if not isinstance(manifest.get("scope"), dict) or not manifest["scope"].get("question"):
        raise ValueError("manifest scope.question is required")
    source_specs = index_by_id(manifest.get("sources", []), "sources")
    run_specs = index_by_id(manifest.get("runs", []), "runs")
    source_statuses = FAILURES | {"ok"}
    for spec in source_specs.values():
        if (not spec.get("locator") or spec.get("status", "ok") not in source_statuses
                or not isinstance(spec.get("pages", []), list) or type(spec.get("complete", False)) is not bool):
            raise ValueError(f"{spec['id']}: source needs locator, valid status and page list")
    for spec in run_specs.values():
        if spec.get("phase") not in {"baseline", "supplement"} or spec.get("source") not in source_specs:
            raise ValueError(f"{spec['id']}: query needs a known phase and source")
        validate_query(spec)
        parent = spec.get("parent")
        if parent and (parent not in run_specs or parent == spec["id"]):
            raise ValueError(f"{spec['id']}: unknown or self-referential parent query")
        if spec["phase"] == "supplement":
            repairs = spec.get("repairs", [])
            if not isinstance(repairs, list) or any(code not in CAUSES for code in repairs):
                raise ValueError(f"{spec['id']}: unknown repair cause")
            if type(spec.get("required", False)) is not bool:
                raise ValueError(f"{spec['id']}: required must be a boolean")
            if not parent and not spec.get("required", False):
                raise ValueError(f"{spec['id']}: optional repair needs the query it addresses")
            if "target_refs" in spec and (not isinstance(spec["target_refs"], list) or
                                          any(not isinstance(item, str) for item in spec["target_refs"])):
                raise ValueError(f"{spec['id']}: target_refs must be a list of reference IDs")
    for spec in run_specs.values():
        current, seen = spec, {spec["id"]}
        while current.get("parent"):
            parent = current["parent"]
            if parent in seen:
                raise ValueError(f"{spec['id']}: cyclic query dependencies")
            seen.add(parent)
            current = run_specs[parent]
    budget = manifest.get("budget", {}).get("supplement_queries", 0)
    if type(budget) is not int or budget < 0:
        raise ValueError("supplement query budget must be a nonnegative integer")
    for name in ("observations", "adjudications", "screening"):
        if not isinstance(manifest.get(name, []), list) or any(not isinstance(item, dict) for item in manifest.get(name, [])):
            raise ValueError(f"{name} must be a list of objects")
    for decision in manifest.get("adjudications", []):
        if not isinstance(decision.get("location"), str) or not isinstance(decision.get("ref_id"), str):
            raise ValueError("adjudication needs a candidate location and reference ID")
    return run_specs, budget


def bind_case_budget(manifest, case):
    if "case_id" in case and manifest["case_id"] != case["case_id"]:
        raise ValueError("manifest case_id differs from original case")
    runs, budget = validate_manifest(manifest)
    total_baseline = sum(spec["phase"] == "baseline" for spec in runs.values())
    for limits in (case.get("budget"), case.get("constraints"), case):
        if not isinstance(limits, dict):
            continue
        for name in ("supplement_queries", "supplement_query_budget"):
            if type(limits.get(name)) is int and budget > limits[name]:
                raise ValueError(f"manifest exceeds original case {name}")
        if type(limits.get("total_queries")) is int and total_baseline + budget > limits["total_queries"]:
            raise ValueError("manifest exceeds original case total_queries")


def state_for(ref, cells):
    if ref["eligibility"] != "include":
        return "excluded" if ref["eligibility"] == "exclude" else "eligibility_review"
    states = {cell["state"] for cell in cells} - {"out_of_scope"}
    if "hit" in states:
        return "hit"
    if "review" in states or ref["identity_conflict"] or not ref["matchable"]:
        return "review"
    if not states or "unobserved" in states:
        return "unobserved"
    return "miss"


def metrics(matrix, column, ref_provisional):
    counts = {state: sum(entry[column] == state for entry in matrix) for state in (
        "hit", "miss", "unobserved", "review", "excluded", "eligibility_review")}
    hits, misses, unknown = counts["hit"], counts["miss"], counts["review"] + counts["unobserved"]
    denominator = hits + misses + unknown
    lower = hits / denominator if denominator else None
    upper = (hits + unknown) / denominator if denominator else None
    pending = counts["eligibility_review"]
    point = lower if not unknown and not pending and not ref_provisional else None
    potential_n = denominator + pending
    sensitivity = [hits / potential_n, (hits + unknown + pending) / potential_n] if pending else None
    return {"eligible": denominator, "counts": counts, "coverage": point, "confirmed_fraction": lower,
            "coverage_interval": [lower, upper], "observed_omission_interval": [misses/denominator,(misses+unknown)/denominator] if denominator else [None,None],
            "interval_basis": "conditional on frozen eligible references", "pending_inclusion_sensitivity": sensitivity,
            "reference_provisional": ref_provisional}


def run_cell(ref, execution):
    run = execution["ledger"]
    matches = execution["alignment"][ref["ref_id"]]
    state = "hit" if any(item["state"] == "hit" for item in matches) else "miss"
    if state != "hit" and any(item["state"] == "review" for item in matches):
        state = "review"
    if state == "miss" and execution["addressed_refs"] is not None and ref["ref_id"] not in execution["addressed_refs"]:
        state = "out_of_scope"
    if state == "miss" and not ref["matchable"]:
        state = "review"
    if state == "miss" and (not run["complete"] or ref["ref_id"] in execution["uncertain"]):
        state = "unobserved"
    return {"run_id": run["id"], "state": state, "matches": matches}


def actionable_difference(parent, spec):
    if not parent:
        return {}
    before = query_shape(parent)
    after = query_shape(spec)
    delta = query_delta(before, after)
    # Query label edits alone cannot alter a local replay.
    if before["mode"] != "retained" and after["mode"] != "retained":
        delta.pop("query", None)
    return delta


def cause(run, code, strength, evidence, **facts):
    return {"run_id": run["id"], "source": run["operation"]["source"], "code": code,
            "strength": strength, "evidence": list(dict.fromkeys(filter(None, evidence))), "facts": facts}


class CoverageAudit:
    def __init__(self, manifest, store, lock=None):
        self.manifest, self.store = manifest, store
        self.run_specs, self.budget = validate_manifest(manifest)
        self.reference = freeze(manifest["reference"], store)
        if lock is not None and lock != self.reference:
            raise ValueError("reference set differs from the supplied lock")
        self.refs = self.reference["records"]
        self.ref_index = {ref["ref_id"]: ref for ref in self.refs}
        self.matcher = Matcher(self.refs, manifest.get("adjudications", []))
        reserved = {m["locator"] for r in self.refs for m in r["members"]} | set(self.reference["map_rows"])
        self.replay = Replay(store, manifest.get("sources", []), manifest.get("graph", {}), self.matcher,reserved)
        self.executions = {}
        self.baseline_seeds = set()
        self.rounds = []
        self.rejected_plans = []

    def execute(self, spec, predicted):
        execution = self.replay.execute(spec, self.baseline_seeds)
        run = execution["ledger"]
        alignment = defaultdict(list)
        for row in execution["rows"]:
            for match in self.matcher.evaluate(row):
                alignment[match["ref_id"]].append(match)
                if spec["phase"] == "baseline" and match["state"] == "hit" and self.ref_index[match["ref_id"]]["eligibility"] == "include":
                    self.baseline_seeds.update(row_endpoints(row))
        execution["alignment"] = alignment
        shape = run["operation"]
        execution["addressed_refs"] = None
        if shape["mode"] == "lookup":
            keys = {endpoint(key) for key in shape.get("keys", [])}
            titles = {normalized(title) for title in shape.get("titles", [])}
            execution["addressed_refs"] = {ref["ref_id"] for ref in self.refs if any(
                row_endpoints(row) & keys or normalized(row["title"]) in titles for row in ref["members"])}
        catalog = self.replay.sources[spec["source"]]["aligned"]
        uncertain_locations = {location for location, blockers in execution["blockers"].items()
                               if blockers and all(check["code"] == "insufficient_metadata" for check in blockers)}
        execution["uncertain"] = {ref_id for ref_id, rows in catalog.items()
                                  if any(row["locator"] in uncertain_locations for row, match in rows if match["state"] == "hit")}
        run["confirmed_reference_hits"] = sorted(ref_id for ref_id, values in alignment.items()
                                                 if self.ref_index[ref_id]["eligibility"] == "include"
                                                 and any(match["state"] == "hit" for match in values))
        run["predicted_targets"] = predicted
        run["changes_from_parent"] = actionable_difference(self.run_specs.get(spec.get("parent")), spec)
        self.executions[spec["id"]] = execution
        return set(run["confirmed_reference_hits"])

    def explain(self, ref, execution):
        ledger = execution["ledger"]
        cell = run_cell(ref, execution)
        scope = [ledger["evidence_locator"]]
        if cell["state"] in {"hit", "out_of_scope"}:
            return []
        findings = []
        for match in cell["matches"]:
            if match["state"] != "review":
                continue
            code = "identifier_conflict" if match["method"] in {"identifier_conflict", "ambiguous_work_identity"} else "insufficient_metadata"
            code = {"ambiguous_identifier_map":"identifier_map_conflict", "publication_version":"publication_version"}.get(match["method"],code)
            findings.append(cause(ledger, code, "observed", scope + [match["location"], *match.get("map_evidence",[])], alignment=match))
        if not ledger["complete"]:
            code = "access_or_execution" if ledger["status"] != "partial" or ledger["issues"] else "unresolved"
            findings.append(cause(ledger, code, "observed", scope + [issue["location"] for issue in ledger["issues"]],
                                  status=ledger["status"], detail=ledger["detail"], issues=ledger["issues"]))
        source = self.replay.sources[ledger["operation"]["source"]]
        searched = ledger["operation"]["mode"] != "retained" and ledger["status"] not in {"failed","missing","permission_denied","timeout"}
        source_match = source["aligned"][ref["ref_id"]] if searched else []
        for page in ledger["retained_pages"]:
            warning = page.get("source_warning",{})
            if isinstance(warning,dict) and warning.get("quotedphrasesnotfound"):
                findings.append(cause(ledger,"query_terms","source_note",scope+[page["locator"]],
                    source_warning=warning,meaning="Quoted phrase warning for this query; no item-level exclusion is proven."))
        for row, match in source_match:
            blockers = execution["blockers"].get(row["locator"], [])
            if match["state"] == "hit":
                for blocker in blockers:
                    code = blocker["code"]
                    details = {key: value for key, value in blocker.items() if key != "code"}
                    strength = "uncertain" if code == "insufficient_metadata" else "local_replay"
                    findings.append(cause(ledger, code, strength, scope + evidence_locations(row), **details))
            elif match["method"] == "identifier_conflict":
                findings.append(cause(ledger, "identifier_conflict", "observed", scope + evidence_locations(row), alignment=match))
        mode = ledger["operation"]["mode"]
        if searched and source["complete"] and not source_match and not ref["identity_conflict"]:
            if ref["ids"] or any(row["title"] and row["first_author"] and row["year"] for row in ref["members"]):
                findings.append(cause(ledger, "source_snapshot_gap", "local_replay", scope + [source["locator"]],
                                      snapshot_scope=source["scope"], scanned_rows=len(source["rows"]),
                                      meaning="Reference alignment absent under the recorded local catalog and matching rules."))
                if mode == "filter":
                    for member in ref["members"]:
                        blockers = evaluate_filter(member, ledger["operation"])
                        for blocker in blockers:
                            findings.append(cause(ledger, blocker["code"], "reference_metadata_only",
                                                  scope + evidence_locations(member), reference_metadata_check=blocker))
        if mode == "citations" and not findings:
            graph = ledger["graph"]
            findings.append(cause(ledger, "graph_gap", "local_replay" if ledger["complete"] else "uncertain",
                                  scope + [self.replay.graph["locator"]], direction=graph["direction"], seeds=graph["seeds"]))
        for note in self.manifest.get("observations", []):
            if (note.get("ref_id") == ref["ref_id"] and note.get("run_id") == ledger["id"]
                    and note.get("code") in CAUSES and note.get("locator") and note.get("reason")):
                findings.append(cause(ledger, note["code"], "source_note", scope + [note["locator"]], reason=note["reason"]))
        if not findings:
            problems = [item for member in ref["members"] for item in member["problems"] if item.startswith("unrecognized_")]
            code = "identifier_anomaly" if problems else "insufficient_metadata" if not ref["matchable"] else "unresolved"
            locations = [loc for member in ref["members"] for loc in evidence_locations(member)]
            findings.append(cause(ledger, code, "uncertain", scope + locations, identifier_issues=problems,
                                  reason="retained evidence does not establish an exclusion mechanism"))
        return findings

    def omissions(self, run_ids):
        result = []
        for ref in self.refs:
            executions = [self.executions[run_id] for run_id in run_ids]
            state = state_for(ref, [run_cell(ref, execution) for execution in executions])
            if state in {"hit", "excluded", "eligibility_review"}:
                continue
            findings = [finding for execution in executions for finding in self.explain(ref, execution)]
            result.append({"ref_id": ref["ref_id"], "title": ref["title"], "state": state,
                           "reference_evidence": [loc for row in ref["members"] for loc in evidence_locations(row)],
                           "findings": findings, "cause_status": "documented" if findings else (
                               "no_in_scope_query" if executions else "no_query_executed")})
        return result

    def plan(self, pending, omissions, policy):
        eligible = []
        for spec in pending:
            parent = spec.get("parent")
            if parent and parent not in self.executions:
                continue
            signature = query_signature(spec)
            if policy == "targeted" and not spec.get("required") and any(
                    query_signature(self.run_specs[run_id]) == signature for run_id in self.executions):
                self.rejected_plans.append({"id": spec["id"], "reason": "duplicate_operation"})
                continue
            codes = set(spec.get("repairs", []))
            targets = spec.get("target_refs")
            predicted = [item["ref_id"] for item in omissions if (targets is None or item["ref_id"] in targets)
                         and any(finding["run_id"] == parent and finding["code"] in codes and
                                 finding["strength"] != "reference_metadata_only" for finding in item["findings"])]
            # A monotone widening cannot move a known cut-off row ahead
            # of its existing predecessors. Do not read the proposed response.
            if policy=="targeted" and predicted and spec.get("mode")=="filter" and spec.get("limit"):
                parent_op = self.executions[parent]["ledger"]["operation"]
                child = query_shape(spec)
                if (parent_op["mode"]=="filter" and set(parent_op["fields"])<=set(child["fields"]) and
                        not child["none"] and all(parent_op.get(k)==child.get(k) for k in ("source","date_field","from","to"))
                        and all(any(set(old)<=set(group) for old in parent_op["all"]) for group in child["all"])):
                    blocked=set()
                    for item in omissions:
                        why=[v for v in item["findings"] if v["run_id"]==parent]
                        if why and all(v["strength"] in ("local_replay","uncertain") and
                                       v["facts"].get("rank",v["facts"].get("matching_predecessors",-1)+1)>child["limit"]
                                       for v in why):
                            blocked.add(item["ref_id"])
                    predicted=[k for k in predicted if k not in blocked]
            if policy == "declared" or spec.get("required") or predicted:
                eligible.append((spec, predicted))
        if policy == "targeted":
            eligible.sort(key=lambda item: (not item[0].get("required", False), -len(item[1])))
        return eligible[0] if eligible else (None, [])

    def candidates(self):
        rows_by_key, uses = {}, defaultdict(list)
        for execution in self.executions.values():
            run = execution["ledger"]
            for position, row in enumerate(execution["rows"], 1):
                key = (row["source"], row["locator"])
                rows_by_key[key] = row
                uses[key].append({"run_id": run["id"], "position": position})
        rows = list(rows_by_key.values())
        # Deduplicate after retrieval; inferred IDs never become search terms or graph seeds.
        linked = []
        for row in rows:
            hits = [m["ref_id"] for m in self.matcher.evaluate(row) if m["state"]=="hit"]
            if len(hits)==1 and any(r.get("direct_ids") for r in self.ref_index[hits[0]]["members"]):
                linked.append({**row,"ids":{**self.ref_index[hits[0]]["ids"], **row["ids"]}})
            else:
                linked.append(row)
        groups, ambiguous = cluster(linked)
        ambiguous_locators = {loc for group in ambiguous for loc in group["locations"]}
        screening = defaultdict(list)
        for item in self.manifest.get("screening", []):
            if (isinstance(item.get("location"), str) and item.get("decision") in {"include", "exclude", "review"}
                    and item.get("reason") and item.get("evidence")):
                screening[item["location"]].append(item)
        candidates = []
        for members in groups:
            records = [rows[i] for i in members]
            alignments = [match for row in records for match in self.matcher.evaluate(row)]
            refs = sorted({match["ref_id"] for match in alignments if match["state"] == "hit"})
            decisions = [item for row in records for item in screening[row["locator"]]]
            states = {item["decision"] for item in decisions}
            status = "review"
            reason = "candidate requires topic eligibility screening"
            if len(states) == 1:
                status = next(iter(states))
                reason = "; ".join(dict.fromkeys(item["reason"] for item in decisions))
            elif len(states) > 1:
                reason = "supplied screening decisions disagree"
            elif any(self.ref_index[ref_id]["eligibility"] == "include" for ref_id in refs):
                status, reason = "include", "confirmed match to an eligible frozen reference"
            elif refs and all(self.ref_index[ref_id]["eligibility"] == "exclude" for ref_id in refs):
                status, reason = "exclude", "confirmed identity with a protocol-excluded reference"
            if any(row["locator"] in ambiguous_locators for row in records):
                status, reason = "review", "incompatible identifiers in candidate duplicate component"
            if status=="review" and not decisions and any(a["method"]=="ambiguous_identifier_map" for a in alignments):
                reason="external ID concordance is not one-to-one"
            candidates.append({"candidate_id": f"C{members[0] + 1:04d}",
                               "title": next((row["title"] for row in records if row["title"]), ""),
                               "screening": status, "relevance_reason": reason, "screening_evidence": decisions,
                               "matched_references": refs, "alignments": alignments,
                               "records": [{**row, "retrievals": uses[row["source"], row["locator"]]} for row in records]})
        order = {"include": 0, "review": 1, "exclude": 2}
        candidates.sort(key=lambda item: (order[item["screening"]], int(item["candidate_id"][1:])))
        for rank, item in enumerate(candidates, 1):
            item["review_priority"] = rank
        return candidates, ambiguous

    def run(self, policy, baseline_only=False):
        baseline = [spec for spec in self.run_specs.values() if spec["phase"] == "baseline"]
        pending = [spec for spec in self.run_specs.values() if spec["phase"] == "supplement"]
        confirmed = set()
        for spec in baseline:
            confirmed.update(self.execute(spec, []))
        baseline_ids = list(self.executions)
        initial_hits = confirmed.copy()
        baseline_omissions = self.omissions(baseline_ids)
        stop = "baseline_only" if baseline_only else "supplement_budget_used"
        max_rounds = 0 if baseline_only else self.budget
        for number in range(1, max_rounds + 1):
            residual = self.omissions(list(self.executions))
            spec, predicted = self.plan(pending, residual, policy)
            if spec is None:
                stop = "all_eligible_hits_confirmed" if not residual else "no_supported_plan_available"
                break
            pending.remove(spec)
            reached = self.execute(spec, predicted)
            added = reached - confirmed
            self.rounds.append({"round": number, "run_id": spec["id"], "predicted_refs": predicted,
                                "prior_hits": sorted(confirmed), "observed_hits": sorted(reached),
                                "new_reference_hits": sorted(added), "repeat_reference_hits": sorted(reached & confirmed),
                                "cumulative_hits": sorted(confirmed | reached)})
            confirmed.update(reached)
        matrix = []
        for ref in self.refs:
            cells = [run_cell(ref, run) for run in self.executions.values()]
            before = [cell for cell in cells if cell["run_id"] in baseline_ids]
            matrix.append({"ref_id": ref["ref_id"], "title": ref["title"], "eligibility": ref["eligibility"],
                           "baseline_state": state_for(ref, before), "final_state": state_for(ref, cells), "runs": cells})
        provisional = bool(self.reference["issues"] or self.reference["ambiguous_components"])
        before, after = (metrics(matrix, field, provisional) for field in ("baseline_state", "final_state"))
        results, disagreements = self.candidates()
        residual = self.omissions(list(self.executions))
        runs = [execution["ledger"] for execution in self.executions.values()]
        unrun_required = [spec["id"] for spec in pending if spec.get("required")]
        check_notes = []
        if not baseline_ids:
            check_notes.append("No baseline query evidence was replayed.")
        if provisional:
            check_notes.append("The frozen denominator has source or identity issues. The interval is conditional on the current eligible rows.")
        if not after["eligible"]:
            check_notes.append("The frozen set has no confirmed eligible references. Coverage is undefined.")
        if any(run["status"] in FAILURES for run in runs):
            check_notes.append("At least one replay is incomplete. Positive evidence is retained and the affected identities may remain unobserved.")
        if unrun_required:
            check_notes.append("Required queries remain unexecuted. Inspect missing dependencies and the query budget.")
        if baseline_only:
            check_notes.append("Checkpoint after baseline replay. Supplementary search has not run.")
        if after["counts"]["review"] or after["counts"]["eligibility_review"] or after["counts"]["unobserved"]:
            check_notes.append("Open identity, eligibility, or observation decisions affect interpretation of the interval.")
        return {"schema_version": "reference-coverage-audit/v1", "case_id": self.manifest["case_id"],
                "status": "partial" if check_notes else "complete", "scope": self.manifest["scope"],
                "reference_set": self.reference, "manifest_sha256": fingerprint(self.manifest), "evidence_files": self.store.files,
                "sources": [{key: value for key, value in source.items() if key not in {"rows", "aligned"}} |
                            {"row_count": len(source["rows"])} for source in self.replay.sources.values()],
                "runs": runs, "matrix": matrix, "candidates": results, "candidate_identity_issues": disagreements,
                "coverage": {"baseline": before, "final": after,
                             "added_reference_hits": sorted(confirmed - initial_hits),
                             "confirmed_gain_fraction": len(confirmed - initial_hits) / after["eligible"] if after["eligible"] else None},
                "omissions": {"baseline": baseline_omissions, "residual": residual},
                "supplement": {"policy": policy, "baseline_only": baseline_only, "query_budget": self.budget, "queries_used": len(self.rounds),
                               "rounds": self.rounds, "stop_reason": stop, "unrun_required": unrun_required,
                               "unrun_plans": [spec["id"] for spec in pending],
                               "skipped_duplicate_operations": list({item["id"]: item for item in self.rejected_plans}.values())},
                "uncertainty": check_notes, "measurement_scope": "retained evidence and frozen reference set"}
