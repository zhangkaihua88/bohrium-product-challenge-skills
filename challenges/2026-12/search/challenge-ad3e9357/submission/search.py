"""Build evidence-linked search results from an authorized, finite catalogue."""

from collections import defaultdict
from datetime import date
from itertools import combinations
from pathlib import Path
import re
import unicodedata

from identity import application, document_id, number_hits, publication, stage
from pdf_pages import sha256


def in_root(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Material path outside the authorized root")
    return path


def source_inventory(entries, root, run_date):
    sources = {}
    for row in entries:
        key = row["id"]
        if key in sources:
            raise ValueError(f"Duplicate source id: {key}")
        tier = row.get("tier", "red")
        if tier not in {"green", "yellow", "red"}:
            raise ValueError(f"Invalid source tier for {key}")
        reported = row.get("state")
        state = reported or ("available" if tier == "green" else "locator_only")
        if tier == "red":
            state = "blocked"
        source = {
            "id": key, "tier": tier, "kind": row.get("kind", "unspecified"), "state": state,
            "checked_on": run_date, "allowed_use": {
                "green": "authorized scoped metadata and evidence",
                "yellow": "authorized locator only",
                "red": "do not read or export",
            }[tier],
        }
        if tier != "red":
            source.update({field: row[field] for field in ("name", "version", "url", "retrieved_on", "terms", "retention", "page_count") if field in row})
        if tier == "green" and state == "available" and row.get("path"):
            try:
                path = in_root(root, row["path"])
                source.update(path=path.relative_to(root).as_posix(), sha256=sha256(path))
            except (OSError, ValueError):
                source["state"] = "material_unavailable"
        if tier == "green" and state == "available" and not (row.get("path") or row.get("url")):
            source["state"] = "material_unavailable"
        sources[key] = source
    return sources


def evidence(sources, source_id, locator):
    source = sources.get(source_id, {})
    if source.get("tier") != "green" or source.get("state") != "available" or not locator:
        return None
    return {"source_id": source_id, "locator": locator}


def claim_rows(row, sources, doc):
    claims, problems = [], []
    for claim in row.get("claims", []):
        source_id = claim.get("source_id", row["source_id"])
        anchor = evidence(sources, source_id, claim.get("locator"))
        method = claim.get("basis")
        if (
            not anchor or document_id(claim.get("document_id")) != doc
            or doc is None or not str(claim.get("number", "")).isdigit()
            or method not in {"visual_verified", "provided_claim_section", "ocr_unverified"}
        ):
            problems.append("claim_identity_or_evidence_unverified")
            continue
        origin = sources[source_id]
        if origin["kind"] == "ocr" or method == "ocr_unverified":
            problems.append("ocr_observation_requires_original_verification")
            continue
        if method == "visual_verified" and (
            origin["kind"] != "official_document" or not origin.get("sha256")
            or not isinstance(anchor["locator"], dict) or type(anchor["locator"].get("page")) is not int
            or anchor["locator"]["page"] < 1
            or (isinstance(origin.get("page_count"), int) and anchor["locator"]["page"] > origin["page_count"])
            or document_id(origin.get("version")) not in {None, doc}
        ):
            problems.append("visual_claim_version_or_page_unverified")
            continue
        number = int(claim["number"])
        if number < 1:
            problems.append("invalid_claim_number")
            continue
        claims.append({
            "document_id": doc, "number": number, "basis": method,
            "summary": claim.get("summary"), "depends_on": claim.get("depends_on"),
            "evidence": anchor,
        })
    return claims, sorted(set(problems))


def current_status(row, sources, doc, as_of, authorized):
    office = publication(doc)[0] if doc else None
    accepted, observations = [], []
    for event in row.get("status_observations", []):
        source = sources.get(event.get("source_id"), {})
        anchor = evidence(sources, event.get("source_id"), event.get("locator"))
        if not anchor or not event.get("value") or document_id(event.get("document_id")) != doc or doc is None:
            continue
        observed = {
            "value": event["value"], "official_register": source["kind"] == "official_register",
            "observed_on": event.get("observed_on"), "effective_on": event.get("effective_on"),
            "jurisdiction": event.get("jurisdiction"), "evidence": anchor,
        }
        observations.append(observed)
        effective = event.get("effective_on")
        try:
            effective_is_valid = isinstance(effective, str) and date.fromisoformat(effective).isoformat() == effective and effective <= as_of
        except ValueError:
            effective_is_valid = False
        if (
            authorized and observed["official_register"] and office and office != "WO"
            and office == event.get("jurisdiction") and document_id(event.get("document_id")) == doc
            and event.get("verified_current") is True and event.get("observed_on") == as_of
            and effective_is_valid
        ):
            accepted.append(observed)
    states = {(item["value"], item["effective_on"]) for item in accepted}
    if len(states) == 1:
        value, effective = next(iter(states))
        return {"current": value, "as_of": as_of, "effective_on": effective, "basis": "verified_official_register",
                "evidence": accepted, "observations": observations}
    return {
        "current": "unknown", "as_of": as_of,
        "basis": "official_register_conflict" if states else "no_verified_current_official_register_evidence",
        "evidence": accepted, "observations": observations,
    }


def related_applications(row, sources):
    supported = {"pct_national_stage_of", "continuation_of", "division_of", "continuation_in_part_of"}
    related, issues = [], []
    for item in row.get("related_applications", []):
        anchor = evidence(sources, item.get("source_id", row["source_id"]), item.get("locator"))
        target = application(item.get("application_number"))
        relation = item.get("relation")
        if not anchor or not target or relation not in supported or (relation == "pct_national_stage_of" and not target.startswith("PCT/")):
            issues.append("related_application_identity_or_evidence_unverified")
            continue
        related.append({"application_number": target, "relation": relation, "evidence": anchor})
    return related, issues


def document_rows(raw, sources, as_of, authorized):
    records, omissions = [], []
    seen = set()
    for row in raw:
        key, source_id = row["record_id"], row["source_id"]
        if sources.get(source_id, {}).get("tier") == "red":
            continue
        if key in seen:
            raise ValueError(f"Duplicate record id: {key}")
        seen.add(key)
        anchor = evidence(sources, source_id, row.get("locator"))
        if not anchor:
            omissions.append({"record_id": key, "source_id": source_id, "reason": "source_or_locator_unavailable"})
            continue
        doc = document_id(row.get("document_number"))
        claims, problems = claim_rows(row, sources, doc)
        related, relation_issues = related_applications(row, sources)
        problems.extend(relation_issues)
        priorities = []
        for item in row.get("priorities", []):
            normalized = application(item.get("number"))
            priority_anchor = evidence(sources, item.get("source_id", source_id), item.get("locator"))
            if not normalized or not priority_anchor:
                problems.append("priority_identity_or_evidence_unverified")
                continue
            priorities.append({"number": normalized, "raw": item["number"], "date": item.get("date"), "evidence": priority_anchor})
        app_raw = row.get("application_number")
        app_number = application(app_raw)
        app_anchor = evidence(sources, row.get("application_source_id", source_id), row.get("application_locator"))
        if app_raw and (not app_number or not app_anchor):
            problems.append("application_identity_or_evidence_unverified")
        if not doc:
            problems.append("document_number_or_kind_unverified")
        document_stage = stage(publication(doc))
        history = [{"event": document_stage, "date": row["document_date"], "evidence": anchor}] if row.get("document_date") and doc else []
        national_stage = evidence(sources, source_id, row.get("national_stage_locator"))
        if national_stage and row.get("national_stage_date"):
            history.append({"event": "national_stage_date_as_printed", "date": row["national_stage_date"], "evidence": national_stage})
        prior_publication = evidence(sources, source_id, row.get("prior_publication_locator"))
        records.append({
            "record_id": key, "document_id": doc, "document_number_raw": row.get("document_number"),
            "document_stage": document_stage, "title": row.get("title"),
            "application_number": app_number if app_anchor else None, "application_number_raw": app_raw if app_anchor else None,
            "application_evidence": app_anchor, "priorities": priorities,
            "related_applications": related,
            "priority_set_complete_in_source": row.get("priority_set_complete_in_source") is True
                and bool(priorities) and len(priorities) == len(row.get("priorities", [])),
            "filing_date": row.get("filing_date"), "document_date": row.get("document_date"),
            "historical_events": history,
            "prior_publication": {"document_id": document_id(row.get("prior_publication_number")),
                                  "evidence": prior_publication} if prior_publication else None,
            "applicant": row.get("applicant"), "classifications": row.get("classifications", []),
            "abstract_summary": row.get("abstract_summary"), "claims": claims,
            "legal_status": current_status(row, sources, doc, as_of, authorized),
            "evidence": anchor, "issues": sorted(set(problems)),
        })
    return records, omissions


def literature_rows(raw, sources):
    records, omissions, seen = [], [], set()
    for row in raw:
        key, source_id = row["record_id"], row["source_id"]
        if sources.get(source_id, {}).get("tier") == "red":
            continue
        if key in seen:
            raise ValueError(f"Duplicate literature record id: {key}")
        seen.add(key)
        anchor = evidence(sources, source_id, row.get("locator"))
        if not anchor:
            omissions.append({"record_id": key, "source_id": source_id, "reason": "source_or_locator_unavailable"})
            continue
        records.append({
            "record_id": key, "doi": row.get("doi"), "title": row.get("title"),
            "year": row.get("year"), "version": row.get("version"),
            "abstract_summary": row.get("abstract_summary"), "evidence": anchor,
        })
    return records, omissions


def family_evidence(records):
    edges, groups = [], []
    neighbors = defaultdict(set)
    for first, second in combinations(records, 2):
        left, right = first["record_id"], second["record_id"]
        if not first["document_id"] or not second["document_id"]:
            continue
        same_document = first["document_id"] == second["document_id"]
        same_application = bool(first["application_number"]) and first["application_number"] == second["application_number"]
        direct = []
        for origin, target in ((first, second), (second, first)):
            for link in origin["related_applications"]:
                if link["application_number"] == target["application_number"]:
                    direct.append({
                        "type": link["relation"], "from_record": origin["record_id"],
                        "to_record": target["record_id"], "number": link["application_number"],
                        "evidence": [link["evidence"], target["application_evidence"]],
                    })
        first_priorities = {item["number"]: item for item in first["priorities"]}
        second_priorities = {item["number"]: item for item in second["priorities"]}
        for origin, target, origin_priorities in ((first, second, first_priorities), (second, first, second_priorities)):
            if target["application_number"] in origin_priorities:
                recorded = origin_priorities[target["application_number"]]
                direct.append({
                    "type": "observed_priority_claim_to_application",
                    "from_record": origin["record_id"], "to_record": target["record_id"],
                    "number": target["application_number"], "evidence": [recorded["evidence"], target["application_evidence"]],
                })
        shared = sorted(first_priorities.keys() & second_priorities.keys())
        if not (same_document or same_application or shared or direct):
            continue
        relation = {
            "left_record": left, "right_record": right,
            "left_document": first["document_id"], "right_document": second["document_id"],
            "scope": "observed_records_only",
            "links": [],
        }
        if same_document:
            relation["links"].append({
                "type": "same_document_version",
                "evidence": [first["evidence"], second["evidence"]],
                "application_conflict": bool(first["application_number"] and second["application_number"] and not same_application),
            })
        if same_application:
            relation["links"].append({
                "type": "same_observed_application_number", "number": first["application_number"],
                "evidence": [first["application_evidence"], second["application_evidence"]],
            })
        relation["links"].extend(direct)
        complete_equal = (first["priority_set_complete_in_source"] and second["priority_set_complete_in_source"]
                          and first_priorities.keys() == second_priorities.keys())
        for key in shared:
            left_priority, right_priority = first_priorities[key], second_priorities[key]
            date_conflict = bool(left_priority["date"] and right_priority["date"]
                                 and left_priority["date"] != right_priority["date"])
            relation["links"].append({
                "type": "shared_priority_number", "number": key,
                "evidence": [left_priority["evidence"], right_priority["evidence"]],
                "dates": [left_priority["date"], right_priority["date"]],
                "date_conflict": date_conflict,
                "same_evidenced_priority_set": bool(complete_equal and not date_conflict),
            })
        edges.append(relation)
        if (same_application or direct or (same_document and not relation["links"][0]["application_conflict"])
                or any(link["type"] == "shared_priority_number" and not link["date_conflict"] for link in relation["links"])):
            neighbors[left].add(right)
            neighbors[right].add(left)
    visited = set()
    for key in sorted(neighbors):
        if key in visited:
            continue
        component, pending = set(), [key]
        while pending:
            selected = pending.pop()
            if selected in component:
                continue
            component.add(selected)
            pending.extend(sorted(neighbors[selected] - component))
        visited.update(component)
        groups.append(sorted(component))
    return {
        "scope": "finite_corpus_only", "edges": edges, "observed_connected_groups": groups,
        "official_family_membership_verified": False, "claim_scope_equivalence_verified": False,
        "definition": "Local components of observed application and priority evidence. DOCDB and INPADOC membership requires the database-specific rules and coverage.",
    }


def normalized_text(value):
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"[\s‐‑‒–—−-]+", " ", value).strip()


def includes(value, term):
    term = normalized_text(term)
    if not term:
        return False
    if term.isascii():
        return re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", value) is not None
    return term in value


def topic_screen(record, query, patent):
    channels = [
        ("title", record["title"], 4, record["evidence"]),
        ("abstract_summary", record["abstract_summary"], 2, record["evidence"]),
    ]
    if patent:
        channels.extend((f"claim:{claim['number']}", claim["summary"], 6 if claim["basis"] == "visual_verified" else 3, claim["evidence"])
                        for claim in record["claims"])
    matched, missing, score = [], [], 0
    for concept in query["concepts"]:
        hits = [
            {"field": name, "term": term, "weight": weight, "evidence": anchor}
            for name, field, weight, anchor in channels for term in concept["terms"]
            if includes(normalized_text(field), term)
        ]
        if hits:
            best = max(hits, key=lambda hit: hit["weight"])
            score += best["weight"]
            matched.append({"concept": concept["id"], **best})
        elif concept.get("required", True):
            missing.append(concept["id"])
    classification = []
    if patent:
        prefixes = [re.sub(r"\s", "", item.upper()) for item in query.get("classification_prefixes", [])]
        classification = [
            item for item in record["classifications"]
            if any(prefix and re.sub(r"\s", "", item.upper()).startswith(prefix) for prefix in prefixes)
        ]
        score += bool(classification)
    return {
        "record_id": record["record_id"], "score": score, "matched_concepts": matched,
        "missing_required_concepts": missing, "classification_matches": classification,
        "decision": "include" if matched and not missing else "exclude",
        "document_id" if patent else "doi": record["document_id" if patent else "doi"],
        "evidence": record["evidence"],
    }


def topic_results(query, records, literature):
    if not query.get("concepts") or any(not item.get("terms") for item in query["concepts"]):
        raise ValueError("A topic query needs explicit concept groups and terms")

    def rank(rows, patent):
        screened = [topic_screen(row, query, patent) for row in rows]
        included = sorted((item for item in screened if item["decision"] == "include"),
                          key=lambda item: (-item["score"], item["record_id"]))
        for index, item in enumerate(included, 1):
            item["rank"] = index
        return included, [item for item in screened if item["decision"] == "exclude"]

    patents, rejected_patents = rank(records, True)
    papers, rejected_papers = rank(literature, False)
    return {
        "status": "matched" if patents or papers else "no_match",
        "patent_hits": patents, "literature_hits": papers,
        "patent_exclusions": rejected_patents, "literature_exclusions": rejected_papers,
        "counts": {"patents_screened": len(records), "literature_screened": len(literature)},
        "method": "Required concepts joined by AND. Variants joined by OR. Best field only: visual claim 6, title 4, provided claim 3, abstract 2. Patent classification prefix +1.",
    }


def search(job, root):
    checked_on = date.today().isoformat()
    as_of = job.get("as_of") or checked_on
    if date.fromisoformat(as_of).isoformat() != as_of:
        raise ValueError("as_of must be an ISO calendar date")
    sources = source_inventory(job.get("sources", []), root, checked_on)
    records, patent_omissions = document_rows(job.get("patents", []), sources, as_of, job.get("official_register_allowed") is True)
    papers, paper_omissions = literature_rows(job.get("literature", []), sources)
    queries = []
    for query in job.get("queries", []):
        mode = query["mode"]
        if mode == "number":
            result = number_hits(query["value"], query.get("role", "auto"), records)
        elif mode == "topic":
            result = topic_results(query, records, papers)
        else:
            raise ValueError(f"Unknown query mode: {mode}")
        spec = {key: query[key] for key in ("value", "role", "classification_prefixes") if key in query}
        if mode == "topic":
            spec["concepts"] = [{key: item[key] for key in ("id", "terms", "required") if key in item} for item in query["concepts"]]
        queries.append({"id": query["id"], "mode": mode, "query": spec, **result})
    omitted = patent_omissions + paper_omissions
    family = family_evidence(records)
    conflict = (any(link.get("date_conflict") or link.get("application_conflict")
                    for edge in family["edges"] for link in edge["links"])
                or any(row["legal_status"]["basis"] == "official_register_conflict" for row in records))
    unresolved = (not queries or bool(omitted) or any(row["state"] not in {"available", "locator_only"} for row in sources.values())
                  or conflict or any(row["issues"] for row in records)
                  or any(query["status"] in {"ambiguous", "unsupported_format"} for query in queries))
    return {
        "case_id": job["case_id"], "status": "partial" if unresolved else "complete",
        "queries": queries, "patent_records": records, "literature_records": papers,
        "family": family, "sources": list(sources.values()),
        "coverage": {"scope": "authorized_finite_corpus", "patents_listed": len(records) + len(patent_omissions),
                     "patents_reviewable": len(records), "literature_listed": len(papers) + len(paper_omissions),
                     "literature_reviewable": len(papers), "omitted": omitted},
        "uncertainty": [
            "Corpus results do not establish worldwide completeness or absence.",
            "Current status is unknown without a dated, scoped official register verification. Document stage is separate.",
            "Observed links do not certify an official family or equivalent claim scope.",
        ],
        "change_log": [{"step": "finite_corpus_search", "date": checked_on, "method_version": "1.0.0"}],
    }
