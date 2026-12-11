"""Build evidence-linked search results from an authorized, finite catalogue."""

from collections import defaultdict
from datetime import date
from itertools import combinations
from pathlib import Path
import re
import unicodedata

from identity import application, document_id, number_hits, publication, stage, typed_application_query
from pdf_pages import pdf_page_count, sha256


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
        if tier == "green":
            source.update({field: row[field] for field in ("name", "version", "url", "retrieved_on", "terms", "retention",
                                                          "source_document_id") if field in row})
        elif tier == "yellow":
            source.update({field: row[field] for field in ("name", "url", "terms", "retention") if field in row})
            if row.get("url") and (public_id := document_id(row.get("public_document_id"))):
                source["public_document_id"] = public_id
        if tier == "green" and state == "available" and row.get("path"):
            try:
                path = in_root(root, row["path"])
                source.update(path=path.relative_to(root).as_posix(), sha256=sha256(path), access_basis="local_file_read")
                if path.suffix.lower() == ".pdf" and source["kind"] == "official_document":
                    source["page_count"] = pdf_page_count(path)
            except (OSError, ValueError):
                source["state"] = "material_unavailable"
        elif tier == "green" and state == "available" and row.get("url"):
            source["access_basis"] = "supplied_source_reference_no_live_request"
        if tier == "green" and state == "available" and not (row.get("path") or row.get("url")):
            source["state"] = "material_unavailable"
        sources[key] = source
    return sources


def evidence(sources, source_id, locator):
    source = sources.get(source_id, {})
    if source.get("tier") != "green" or source.get("state") != "available" or not locator:
        return None
    return {"source_id": source_id, "locator": locator}


def omission(sources, record_id, source_id):
    source = sources.get(source_id, {})
    if source.get("tier") in {"red", "yellow"}:
        return {"source_id": source_id,
                "reason": "blocked" if source["tier"] == "red" else "authority_locator_only"}
    return {"record_id": record_id, "source_id": source_id,
            "reason": source.get("state") if source.get("state") not in (None, "available") else "source_or_locator_unavailable"}


def document_versions(source):
    return {value for key in ("source_document_id", "version") if (value := document_id(source.get(key)))}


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
        source_docs = document_versions(origin)
        if source_docs and origin["kind"] == "official_document" and source_docs != {doc}:
            problems.append("visual_claim_version_or_page_unverified")
            continue
        number = int(claim["number"])
        if number < 1:
            problems.append("invalid_claim_number")
            continue
        locator = anchor["locator"]
        located_number = locator.get("claim_number", number) if isinstance(locator, dict) else number
        if str(located_number) != str(number):
            problems.append("claim_anchor_conflict")
            continue
        if method == "visual_verified":
            page = locator.get("page") if isinstance(locator, dict) else None
            end = locator.get("end_page", page) if isinstance(locator, dict) else None
            if (
                origin["kind"] != "official_document" or not origin.get("sha256") or source_docs != {doc}
                or type(page) is not int or type(end) is not int or type(origin.get("page_count")) is not int
                or not 1 <= page <= end <= origin["page_count"]
            ):
                problems.append("visual_claim_version_or_page_unverified")
                continue
        claims.append({
            "document_id": doc, "number": number, "basis": method,
            "summary": claim.get("summary"), "depends_on": claim.get("depends_on"),
            "evidence": anchor,
        })
    by_number = defaultdict(list)
    for claim in claims:
        by_number[claim["number"]].append(claim)
    accepted = []
    for items in by_number.values():
        if len({(str(item["summary"]), str(item["depends_on"])) for item in items}) > 1:
            problems.append("conflicting_claim_captures_require_original_review")
        else:
            accepted.append(items[0])
    return accepted, sorted(set(problems))


def current_status(row, sources, doc, as_of, authorized):
    office = publication(doc)[0] if doc else None
    accepted, observations = [], []
    for event in row.get("status_observations", []):
        source = sources.get(event.get("source_id"), {})
        anchor = evidence(sources, event.get("source_id"), event.get("locator"))
        if not anchor or not event.get("value") or document_id(event.get("document_id")) != doc or doc is None:
            continue
        observed_on = event.get("observed_on")
        state_as_of = event.get("state_as_of", observed_on)
        effective = event.get("effective_on")
        observed = {
            "value": event["value"], "official_register": source["kind"] == "official_register",
            "observed_on": observed_on, "state_as_of": state_as_of, "effective_on": effective,
            "jurisdiction": event.get("jurisdiction"), "evidence": anchor, "issues": [],
        }
        observations.append(observed)
        tests = {
            "register_not_authorized": authorized,
            "not_verified_official_snapshot": observed["official_register"] and event.get("verified_current") is True,
            "office_mismatch_or_international_publication": bool(office and office != "WO" and office == event.get("jurisdiction")),
            "snapshot_does_not_cover_requested_date": bool(
                state_as_of == as_of and iso_date(observed_on) and state_as_of <= observed_on <= date.today().isoformat()),
            "effective_date_unverified_or_after_requested_date": iso_date(effective) and effective <= as_of,
        }
        observed["issues"] = [reason for reason, valid in tests.items() if not valid]
        if not observed["issues"]:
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
            omissions.append(omission(sources, key, source_id))
            continue
        if key in seen:
            raise ValueError(f"Duplicate record id: {key}")
        seen.add(key)
        anchor = evidence(sources, source_id, row.get("locator"))
        if not anchor:
            omissions.append(omission(sources, key, source_id))
            continue
        doc = document_id(row.get("document_number"))
        source_doc = document_versions(sources[source_id])
        if doc and sources[source_id]["kind"] == "official_document" and source_doc and source_doc != {doc}:
            omissions.append({"record_id": key, "source_id": source_id, "reason": "source_document_identity_conflict"})
            continue
        claims, problems = claim_rows(row, sources, doc)
        related, relation_issues = related_applications(row, sources)
        problems.extend(relation_issues)
        priorities = []
        for item in row.get("priorities", []):
            normalized = typed_application_query(item.get("number"), item.get("jurisdiction"))
            priority_anchor = evidence(sources, item.get("source_id", source_id), item.get("locator"))
            if not normalized or not priority_anchor:
                problems.append("priority_identity_or_evidence_unverified")
                continue
            priorities.append({"number": normalized, "raw": item["number"], "date": item.get("date"), "evidence": priority_anchor})
        app_raw = row.get("application_number")
        app_number = typed_application_query(app_raw, "US" if doc and doc.startswith("US") else None)
        app_anchor = evidence(sources, row.get("application_source_id", source_id), row.get("application_locator"))
        if app_raw and (not app_number or not app_anchor):
            problems.append("application_identity_or_evidence_unverified")
        if not doc:
            problems.append("document_number_or_kind_unverified")
        document_stage = stage(publication(doc))
        statement = evidence(sources, source_id, row.get("document_date_locator")) or anchor
        history = [{"event": document_stage, "date": row["document_date"], "evidence": statement}] if row.get("document_date") and doc else []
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
            "filing_evidence": evidence(sources, source_id, row.get("filing_date_locator")),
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
            omissions.append(omission(sources, key, source_id))
            continue
        if key in seen:
            raise ValueError(f"Duplicate literature record id: {key}")
        seen.add(key)
        anchor = evidence(sources, source_id, row.get("locator"))
        if not anchor:
            omissions.append(omission(sources, key, source_id))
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
            prior = origin["prior_publication"]
            if prior and not same_document and origin["document_stage"] == "grant_document" \
                    and target["document_stage"] == "application_publication" and prior["document_id"] == target["document_id"]:
                direct.append({
                    "type": "grant_cites_prior_publication", "from_record": origin["record_id"],
                    "to_record": target["record_id"],
                    "application_conflict": bool(origin["application_number"] and target["application_number"] and not same_application),
                    "evidence": [prior["evidence"], target["evidence"]],
                })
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
                          and first_priorities.keys() == second_priorities.keys()
                          and all(not first_priorities[key]["date"] or not second_priorities[key]["date"] or
                                  first_priorities[key]["date"] == second_priorities[key]["date"] for key in shared))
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
        if (same_application or any(not link.get("application_conflict") for link in direct)
                or (same_document and not relation["links"][0]["application_conflict"])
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


def claim_review_pairs(records, family):
    by_id = {row["record_id"]: row for row in records}
    paired = []
    for edge in family["edges"]:
        versions = [by_id[edge[key]] for key in ("left_record", "right_record")]
        if {row["document_stage"] for row in versions} != {"application_publication", "grant_document"}:
            continue
        links = [item for item in edge["links"] if item["type"] in {
            "same_observed_application_number", "grant_cites_prior_publication",
        } and not item.get("application_conflict")]
        if not links:
            continue
        versions.sort(key=lambda row: row["document_stage"])
        paired.append({
            "status": "needs_substantive_comparison",
            "links": links,
            "versions": [{"document_id": row["document_id"], "identity_evidence": row["evidence"],
                          "claims": row["claims"], "issues": row["issues"]} for row in versions],
            "review": "Compare independently verified features across versions. Matching labels do not align claim scope.",
        })
    return paired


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


def iso_date(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def validate_filters(query):
    allowed = {
        "patent_filters": {"jurisdictions", "applicants", "document_date_from", "document_date_through",
                           "required_classification_prefixes"},
        "literature_filters": {"year_from", "year_through"},
    }
    for key, fields in allowed.items():
        filters = query.get(key, {})
        if not isinstance(filters, dict) or filters.keys() - fields:
            raise ValueError(f"Unsupported {key} constraints")
        for field, value in filters.items():
            if field.startswith("document_date_") and not iso_date(value):
                raise ValueError(f"{field} requires an ISO calendar date")
            if field.startswith("year_") and type(value) is not int:
                raise ValueError(f"{field} requires a year")
            if field in {"jurisdictions", "applicants", "required_classification_prefixes"} and (
                not isinstance(value, list) or not value or any(not isinstance(item, str) or not item.strip() for item in value)
            ):
                raise ValueError(f"{field} requires a nonempty list of strings")
        start, stop = ("document_date_from", "document_date_through") if key == "patent_filters" else ("year_from", "year_through")
        if start in filters and stop in filters and filters[start] > filters[stop]:
            raise ValueError(f"{key} lower bound exceeds upper bound")


def class_matches(classifications, prefixes):
    normalized = [re.sub(r"\s", "", value.upper()) for value in prefixes]
    return [name for name in classifications if any(value and re.sub(r"\s", "", name.upper()).startswith(value) for value in normalized)]


def filter_issues(record, filters, patent):
    misses = []
    if patent:
        office = publication(record["document_id"])
        if filters.get("jurisdictions") and (not office or office[0] not in {value.upper() for value in filters["jurisdictions"]}):
            misses.append("jurisdiction_outside_or_unknown")
        if filters.get("applicants"):
            raw = record.get("applicant")
            names = raw if isinstance(raw, list) else str(raw or "").split(";")
            if not {normalized_text(value) for value in names} & {normalized_text(value) for value in filters["applicants"]}:
                misses.append("applicant_outside_or_unknown")
        if filters.get("required_classification_prefixes") and not class_matches(
            record["classifications"], filters["required_classification_prefixes"]
        ):
            misses.append("required_classification_outside_or_unknown")
        value, lower, upper, is_known = (
            record.get("document_date"), filters.get("document_date_from"), filters.get("document_date_through"), iso_date,
        )
    else:
        value, lower, upper, is_known = record.get("year"), filters.get("year_from"), filters.get("year_through"), lambda year: type(year) is int
    if (lower is not None or upper is not None) and (
        not is_known(value) or (lower is not None and value < lower) or (upper is not None and value > upper)
    ):
        misses.append("date_or_year_outside_or_unknown")
    return misses


def topic_screen(record, query, patent):
    channels = [
        ("title", record["title"], 4, record["evidence"]),
        ("abstract_summary", record["abstract_summary"], 2, record["evidence"]),
    ]
    if patent:
        channels.extend((f"claim:{claim['number']}", claim["summary"], 6 if claim["basis"] == "visual_verified" else 3, claim["evidence"])
                        for claim in record["claims"])
    stem = "patent" if patent else "literature"
    concepts = query.get(f"{stem}_concepts", query.get("concepts", []))
    matched, missing, score = [], [], 0
    for concept in concepts:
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
        classification = class_matches(record["classifications"], query.get("classification_prefixes", []))
        score += bool(classification)
    misses = filter_issues(record, query.get(f"{stem}_filters", {}), patent)
    return {
        "record_id": record["record_id"], "score": score, "matched_concepts": matched,
        "missing_required_concepts": missing, "classification_matches": classification,
        "filter_issues": misses, "decision": "include" if matched and not missing and not misses else "exclude",
        "document_id" if patent else "doi": record["document_id" if patent else "doi"],
        "evidence": record["evidence"],
    }


def topic_results(query, records, literature):
    validate_filters(query)
    active = {key: query[key] for key in ("concepts", "patent_concepts", "literature_concepts") if key in query}
    if not active:
        raise ValueError("A topic query needs explicit concept groups and terms")
    for concepts in active.values():
        if not isinstance(concepts, list) or not concepts or any(
            not isinstance(item, dict) or not isinstance(item.get("id"), str) or not isinstance(item.get("terms"), list)
            or (not item["terms"] and item.get("required", True))
            or any(not isinstance(term, str) or not term.strip() for term in item["terms"])
            for item in concepts
        ):
            raise ValueError("Each concept needs an ID and nonempty terms")
        if not any(item["terms"] for item in concepts):
            raise ValueError("A screened corpus needs at least one searchable concept")

    def rank(rows, patent):
        key = "patent_concepts" if patent else "literature_concepts"
        if key not in active and "concepts" not in active:
            return [], [], 0
        screened = [topic_screen(row, query, patent) for row in rows]
        included = sorted((item for item in screened if item["decision"] == "include"),
                          key=lambda item: (-item["score"], item["record_id"]))
        for index, item in enumerate(included, 1):
            item["rank"] = index
        return included, [item for item in screened if item["decision"] == "exclude"], len(rows)

    patents, rejected_patents, patent_count = rank(records, True)
    papers, rejected_papers, paper_count = rank(literature, False)
    return {
        "status": "matched" if patents or papers else "no_match",
        "patent_hits": patents, "literature_hits": papers,
        "patent_exclusions": rejected_patents, "literature_exclusions": rejected_papers,
        "counts": {"patents_screened": patent_count, "literature_screened": paper_count},
        "scope_by_corpus": {
            "patents": "screened" if "concepts" in active or "patent_concepts" in active else "outside_query_scope",
            "literature": "screened" if "concepts" in active or "literature_concepts" in active else "outside_query_scope",
        },
        "method": "Required concepts joined by AND. Variants joined by OR. Best field only: visual claim 6, title 4, provided claim 3, abstract 2. Patent classification prefix +1.",
    }


def literature_comparison(papers, queries):
    screens = defaultdict(list)
    for query in queries:
        for field in ("literature_hits", "literature_exclusions"):
            for row in query.get(field, []):
                screens[row["record_id"]].append({
                    "query_id": query["id"], "decision": row["decision"], "rank": row.get("rank"),
                    "matched_concepts": row["matched_concepts"], "missing_concepts": row["missing_required_concepts"],
                    "filter_issues": row["filter_issues"], "evidence": row["evidence"],
                })
    return [{
        "record_id": paper["record_id"], "title": paper["title"], "doi": paper["doi"], "version": paper["version"],
        "method_or_context_as_reported": paper["abstract_summary"], "evidence": paper["evidence"],
        "query_assessments": screens[paper["record_id"]],
        "scope": "Provided abstract or method observations. Verify specific experiments or claims in the source when required.",
    } for paper in papers if screens[paper["record_id"]] and paper["abstract_summary"]]


def execute_query(query, records, papers, position):
    if not isinstance(query, dict):
        return {"query_position": position, "status": "invalid_query", "issue": "Expected a query object"}
    identifier, mode = query.get("id"), query.get("mode")
    identity = {"id": identifier, "mode": mode, "query_position": position}
    if not isinstance(identifier, str) or not identifier.strip():
        return {**identity, "status": "invalid_query", "issue": "Missing a query ID"}
    try:
        if mode == "number":
            result = number_hits(query["value"], query.get("role", "auto"), records, query.get("jurisdiction"))
            count = len(records)
        elif mode == "topic":
            result = topic_results(query, records, papers)
            count = sum(result["counts"].values())
        else:
            return {**identity, "status": "unsupported_query_mode", "issue": "Use the authorized original query or map its explicit modes"}
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        return {**identity, "status": "invalid_query", "issue": f"Unable to execute this query ({type(error).__name__})"}
    fields = ("value", "role", "jurisdiction", "classification_prefixes", "concepts", "patent_concepts", "literature_concepts",
              "patent_filters", "literature_filters")
    spec = {key: query[key] for key in fields if key in query}
    for key in ("concepts", "patent_concepts", "literature_concepts"):
        if mode == "topic" and key in spec:
            spec[key] = [{field: item[field] for field in ("id", "terms", "required") if field in item} for item in spec[key]]
    if not count and result["status"] == "no_match":
        result["status"] = "not_evaluable"
    return {**identity, "query": spec, **result}


def search(job, root):
    checked_on = date.today().isoformat()
    as_of = job.get("as_of") or checked_on
    if date.fromisoformat(as_of).isoformat() != as_of:
        raise ValueError("as_of must be an ISO calendar date")
    sources = source_inventory(job.get("sources", []), root, checked_on)
    records, patent_omissions = document_rows(job.get("patents", []), sources, as_of, job.get("official_register_allowed") is True)
    papers, paper_omissions = literature_rows(job.get("literature", []), sources)
    omitted = patent_omissions + paper_omissions
    unavailable = [row["id"] for row in sources.values() if row["state"] not in ("available", "locator_only")]
    queries = [execute_query(item, records, papers, position) for position, item in enumerate(job.get("queries", []), 1)]
    for query in queries:
        if unavailable or omitted:
            query["scope_limit"] = {"unavailable_source_ids": unavailable, "unreviewed_records": len(omitted),
                                    "meaning": "Hits and no matches apply only to the reviewable authorized corpus."}
        normalized = query.get("normalized_query")
        if query.get("mode") == "number" and normalized and query["query"].get("role", "auto") in {"auto", "document", "publication", "grant"}:
            locators = [{"document_id": row["public_document_id"], "source_id": row["id"], "locator": row["url"],
                         "basis": "permitted_locator_from_manifest"}
                        for row in sources.values() if row.get("public_document_id") == normalized]
            if locators:
                query["locator_only_candidates"] = locators
                if query["status"] in {"no_match", "not_evaluable"}:
                    query["status"] = "locator_only"
    family = family_evidence(records)
    conflict = (any(link.get("date_conflict") or link.get("application_conflict")
                    for edge in family["edges"] for link in edge["links"])
                or any(row["legal_status"]["basis"] == "official_register_conflict" for row in records))
    unresolved = (not queries or not (records or papers) or bool(omitted) or bool(unavailable)
                  or conflict or any(row["issues"] for row in records)
                  or any(query["status"] not in {"matched", "no_match"} for query in queries))
    uncertainties = [
        "Corpus results do not establish worldwide completeness or absence.",
        "Current status is unknown without a dated, scoped official register verification. Document stage is separate.",
        "Observed links do not certify an official family or equivalent claim scope.",
    ]
    if not (records or papers):
        uncertainties.append("No authorized records were reviewable. Check the source manifest, access and record mapping.")
    if any(query["status"] in {"invalid_query", "unsupported_query_mode"} for query in queries):
        uncertainties.append("One or more queries could not be run. The completed query results and source evidence were retained.")
    patents_blocked = sum(row["reason"] == "blocked" for row in patent_omissions)
    papers_blocked = sum(row["reason"] == "blocked" for row in paper_omissions)
    return {
        "case_id": job["case_id"], "status": "partial" if unresolved else "complete",
        "queries": queries, "patent_records": records, "literature_records": papers,
        "literature_comparison": literature_comparison(papers, queries),
        "family": family, "claim_review_pairs": claim_review_pairs(records, family), "sources": list(sources.values()),
        "coverage": {
            "scope": "authorized_finite_corpus", "patents_listed": len(records) + len(patent_omissions) - patents_blocked,
            "patents_reviewable": len(records), "patents_inventory_count": len(records) + len(patent_omissions),
            "patents_blocked": patents_blocked, "literature_listed": len(papers) + len(paper_omissions) - papers_blocked,
            "literature_reviewable": len(papers), "literature_inventory_count": len(papers) + len(paper_omissions),
            "literature_blocked": papers_blocked, "omitted": omitted,
        },
        "uncertainty": uncertainties,
        "change_log": [{"step": "finite_corpus_search", "date": checked_on, "method_version": "1.1.1"}],
    }
