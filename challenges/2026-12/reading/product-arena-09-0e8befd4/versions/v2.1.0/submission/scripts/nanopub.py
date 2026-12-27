"""Compile an Agent's claim draft against the original source index."""

import argparse
import json
import re
import sys
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from comparisons import ORDER, check_orders, correction, import_changes
from output_contract import assemble_result, case_identifier
from source_index import (digest_file, inventory, normalize, quote_matches, read_json, relative_source,
                          source_by_ref, stable_id, write_json, write_text)
from table_cells import read_cell
from target_coverage import reconcile, target_ids


RELATIONS = set(read_json(Path(__file__).parent.parent / "references/relations.json"))
ROLES = {"supports", "qualifies", "contradicts", "context"}
COVERAGE_PARTS = {"subject", "relation", "object", "value", "unit", "scope", "comparator", "uncertainty", "method"}
POLARITIES = {"affirmed", "negated", "inconclusive"}
KNOWLEDGE = {"observed", "reported", "inferred", "hypothesized"}
STATUSES = {"success", "partial", "undetermined", "refused", "failed"}
METADATA = ("title", "authors", "year", "version", "doi", "identifiers", "data_origin")
NUMBER = re.compile(r"(?<![0-9.,+−-])[-+−]?(?:\d+(?:[.,]\d+)?|\.\d+)(?:[eE][+-]?\d+)?(?!\d|[.,]\d)")
STRUCTURE_REF = re.compile(
    r"(?:\b(?:table|fig(?:ure)?|sec(?:tion)?|eq(?:uation)?|appendix)\.?\s+|(?:图|表|式)\s*)"
    r"\(?[A-Z]?\d+(?:\.\d+)*(?:[a-z])?\)?",
    re.IGNORECASE,
)
PAGE_REF = re.compile(r"\b(?:physical|printed)\s+pages?\s+\d+(?:\s*[-–—]\s*\d+)?", re.IGNORECASE)
PAGE_FIELD_NUMBER = re.compile(r"(?:^|(?<=[,;]))\s*\d+(?:\s*[-–—]\s*\d+)?(?=\s*[,;(]|\s*$)")
SECTION_FIELD_NUMBER = re.compile(r"^\s*\d+(?:\.\d+)*(?=\s|$)")
LOCATOR_TEXT_FIELDS = ("section", "label", "row", "column", "panel", "detail", "json_pointer", "paragraph_id")
COUNT_WORDS = {word: number for number, word in enumerate(
    ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
     "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
     "nineteen", "twenty")
)}
HAN_COUNTS = {word: number for number, word in enumerate("零一二三四五六七八九十")}
HAN_COUNTS["两"] = 2


def string(value, field):
    if not isinstance(value, str) or not normalize(value):
        raise ValueError(f"{field} requires nonempty text")
    return normalize(value)


def list_of(value, field):
    if not isinstance(value, list):
        raise ValueError(f"{field} requires an array")
    return value


def object_of(value, field):
    if not isinstance(value, dict):
        raise ValueError(f"{field} requires an object")
    return value


def choice(value, permitted, field):
    if not isinstance(value, str) or value not in permitted:
        raise ValueError(f"{field} expects one of {', '.join(sorted(permitted))}")
    return value


def positive_int(row, field):
    value = row.get(field)
    if value is not None and (type(value) is not int or value < 1):
        raise ValueError(f"{field} must be a positive integer")
    return value


def text_list(value, field):
    return list(dict.fromkeys(string(item, field) for item in list_of(value, field)))


def anchor(index, row):
    if isinstance(row, str):
        row = {"quote": row}
    row = object_of(row, "evidence entry")
    if "source" not in row and len(index["sources"]) == 1:
        row = {**row,"source":index["sources"][0]["ref"]}
    string(row.get("source"), "evidence source")
    # File names are identifiers and can contain repeated whitespace.
    ref = row["source"].replace("\\", "/").removeprefix("./")
    source = source_by_ref(index, ref)
    mode = choice(row.get("mode", "text"), {"text", "visual"}, "mode")
    role = choice(row.get("role", "supports"), ROLES, "role")
    locator = {name: positive_int(row, name) for name in ("page", "line_start", "line_end")}
    for name in LOCATOR_TEXT_FIELDS:
        if row.get(name) is not None:
            locator[name] = string(row[name], name)
    evidence = {"source": ref, "source_id": source["source_id"] if source else None,
                "role": role, "mode": mode, "locator": locator, "quote": None}
    if row.get("covers") is not None:
        covers = text_list(row["covers"], "evidence covers")
        evidence["covers"] = [choice(part, COVERAGE_PARTS, "evidence component") for part in covers]
    cell_selection = row.get("cell")
    if cell_selection is not None and mode != "text":
        raise ValueError("Use structured cell selection in text mode")
    if mode == "text":
        if cell_selection is None:
            fragment = string(row.get("quote"), "quote")
            evidence["requested_quote"] = fragment
    else:
        evidence["observation"] = string(row.get("observation"), "visual observation")
        if not locator["page"] or not (locator.get("label") or locator.get("detail")):
            raise ValueError("Visual evidence requires a physical PDF page and a figure/table label or precise region")
    start, end = locator["line_start"], locator["line_end"]
    if bool(start) != bool(end) or (start is not None and start > end):
        raise ValueError("Supply both line bounds in ascending order, or omit both")
    if source is None or source["state"] == "missing":
        state = "missing_source"
    elif not source["units"]:
        state = "unreadable_source"
    elif locator["page"] is not None and not any(unit["page"] == locator["page"] for unit in source["units"]):
        state = "invalid_page"
    elif start is not None and not any(
        end <= len(unit["lines"]) and (locator["page"] is None or locator["page"] == unit["page"])
        for unit in source["units"]
    ):
        state = "invalid_lines"
    elif mode == "visual":
        state = "visual_review"
    elif cell_selection is not None:
        cell = read_cell(source, cell_selection)
        if "bbox" in cell:
            if locator["page"] not in (None, cell["page"]) or start is not None:
                raise ValueError("Use the cell's physical PDF page and geometric locator")
            locator.update(page=cell["page"], bbox=cell["bbox"], column_index=cell["column_index"],
                           row_index=cell["row_index"], table_index=cell["table"])
        else:
            if start is not None and not start <= cell["row_line"] <= end:
                raise ValueError("The selected table row is outside the supplied line bounds")
            locator.update(line_start=cell["row_line"], line_end=cell["row_line"])
        locator.update(column=cell["column"], row=" | ".join(cell["row"].values()))
        evidence.update(cell=cell, quote=cell["row_quote"])
        state = "anchored"
    else:
        matches = quote_matches(source, fragment, locator["page"], start, end,
                                locator.get("json_pointer"), locator.get("paragraph_id"))
        if len(matches) == 1:
            match = matches[0]
            locator.update({key: value for key, value in match.items() if key != "method"})
            evidence["quote"] = evidence.pop("requested_quote")
            state = "ocr_anchored" if match["method"] == "ocr" else "anchored"
        elif matches:
            evidence["candidate_locations"] = matches
            state = "ambiguous_quote"
        else:
            state = "quote_not_found"
    evidence["verification"] = state
    evidence["id"] = stable_id("e", [
        evidence["source_id"] or ref, ref, mode, locator.get("page"), locator.get("line_start"),
        locator.get("line_end"), locator.get("prefix"), locator.get("suffix"),
        evidence.get("quote") or evidence.get("requested_quote") or evidence.get("observation"),
        *[locator.get(key) for key in LOCATOR_TEXT_FIELDS[:6]],
        locator.get("json_pointer"), locator.get("paragraph_id"), evidence.get("cell"),
    ])
    return evidence


def metadata_for(source, draft, index, queue):
    info = {field: None for field in METADATA}
    checked, located_quotes = [], defaultdict(list)
    if draft is not None:
        draft = object_of(draft, "source metadata")
        for field in METADATA:
            value = draft.get(field)
            if value is None:
                continue
            try:
                if field == "authors":
                    info[field] = text_list(value, field) or None
                elif field == "year":
                    if type(value) is not int or not 1000 <= value <= 9999:
                        raise ValueError("year requires a four-digit integer or null")
                    info[field] = value
                elif field == "identifiers":
                    info[field] = {key: string(item, "identifier")
                                   for key, item in object_of(value, field).items()} or None
                elif field == "doi":
                    doi = re.sub(r"^(https?://(?:dx\.)?doi\.org/|doi:\s*)", "", string(value, field), flags=re.I)
                    if not re.fullmatch(r"10\.\d{4,9}/[^\s]+", doi, re.I):
                        raise ValueError("doi has an invalid syntax")
                    info[field] = doi.lower()
                else:
                    info[field] = string(value, field)
            except ValueError as error:
                queue.append({"code": "invalid_metadata_field", "source": source["ref"],
                              "field": field, "reason": str(error)})
        for row in list_of(draft.get("metadata_evidence", []), "metadata_evidence"):
            fields = text_list(row.get("fields", []), "metadata fields") if isinstance(row, dict) else []
            if not fields or not set(fields) <= set(METADATA):
                queue.append({"code": "invalid_metadata_evidence", "source": source["ref"],
                              "reason": "Specify recognized metadata fields."})
                continue
            try:
                bound = anchor(index, {**row, "source": row.get("source", source["ref"])})
            except (ValueError, TypeError) as error:
                queue.append({"code": "invalid_metadata_evidence", "source": source["ref"], "reason": str(error)})
                continue
            checked.append({"fields": fields, **bound})
            if bound["verification"] == "anchored":
                for field in fields:
                    located_quotes[field].append(bound["quote"])
            else:
                queue.append({"code": "metadata_evidence_review", "source": source["ref"],
                              "evidence_id": bound["id"], "reason": bound["verification"]})
    return {**source, "metadata": info, "metadata_evidence": checked,
            "metadata_missing": [field for field, value in info.items() if value is None],
            "metadata_unlocated": [field for field, value in info.items()
                                   if value is not None and not metadata_located(field, value, located_quotes[field])]}


def metadata_located(field, value, quotes):
    if not quotes:
        return False
    joined = " ".join(quotes).casefold()
    if field == "year":
        return re.search(rf"(?<!\d){value}(?!\d)", joined) is not None
    if isinstance(value, dict):
        parts = list(value.values())
    else:
        parts = value if isinstance(value, list) else [value]
    return all(part.casefold() in joined for part in parts)


def normalized_scope(value):
    if isinstance(value, str):
        return normalize(value)
    if isinstance(value, list):
        return [normalized_scope(item) for item in value]
    if isinstance(value, dict):
        return {key: normalized_scope(item) for key, item in value.items()}
    return value


def claim_from_draft(case_id, row, index, queue):
    row = object_of(row, "assertion")
    identity = {
        "subject": string(row.get("subject"), "subject"),
        "relation": choice(row.get("relation"), RELATIONS, "relation"),
        "object": string(row.get("object"), "object"),
        "scope": normalized_scope(object_of(row.get("scope", {}), "scope")),
        "polarity": choice(row.get("polarity"), POLARITIES, "polarity"),
        "knowledge": choice(row.get("knowledge"), KNOWLEDGE, "knowledge"),
    }
    if row.get("metric") is not None:
        identity["metric"] = string(row["metric"], "metric")
    if row.get("quantity") is not None:
        quantity = object_of(row["quantity"], "quantity")
        identity["quantity"] = {key: string(value, f"quantity.{key}") if value is not None else None
                                for key, value in quantity.items()}
        if not identity["quantity"].get("value"):
            raise ValueError("quantity.value requires the original numeric text")
    statement = string(row.get("statement"), "statement")
    # A pair of entities can have the same ordering for several independently testable outcomes.
    # Do not merge unlike comparisons just because the endpoints and contextual qualifiers agree.
    key = [case_id, identity]
    if identity["relation"] in ORDER or identity["relation"] in {"differs_from","other"}:
        key.append(statement)
    identifier = stable_id("a", key)
    basis = string(row.get("confidence_basis"), "confidence_basis")
    targets = text_list(row.get("targets", []), "targets")
    assessment = choice(row.get("assessment", "evaluate"), {"evaluate", "disputed", "insufficient"},
                        "assessment")
    evidence = []
    dropped = 0
    for position, raw in enumerate(list_of(row.get("evidence", []), "evidence"), 1):
        try:
            evidence.append(anchor(index, raw))
        except (ValueError, TypeError) as error:
            dropped += 1
            queue.append({"code": "invalid_evidence", "assertion_id": identifier,
                          "position": position, "reason": str(error)})
    claim = {"id": identifier, "statement": statement, **identity, "targets": targets,
             "confidence_basis": basis, "evidence": evidence}
    if "correction" in row:
        try:
            claim["correction"] = correction(index,row["correction"],claim,anchor)
        except (ValueError, TypeError) as error:
            dropped += 1
            queue.append({"code":"unverified_correction","assertion_id":identifier,"reason":str(error)})
    return claim, assessment, dropped


def deduplicate_evidence(evidence):
    retained = {}
    for entry in evidence:
        key = entry["id"], entry["role"]
        if key not in retained:
            retained[key] = entry
        elif entry.get("covers"):
            earlier = retained[key]
            earlier["covers"] = list(dict.fromkeys(earlier.get("covers", []) + entry["covers"]))
    return list(retained.values())


def numeric_tokens(text):
    return {token.replace("−", "-") for token in NUMBER.findall(text)}


def comparable_number(token):
    try:
        return Decimal(token)
    except ArithmeticError:
        return token


def contextual_numbers(quotes):
    found = set()
    for quote in quotes:
        found.update(comparable_number(token) for token in numeric_tokens(quote))
        found.update(COUNT_WORDS[word] for word in re.findall(r"\b[a-z]+\b", quote.casefold())
                     if word in COUNT_WORDS)
        found.update(HAN_COUNTS[word] for word in re.findall(r"([零一二两三四五六七八九十])(?=[次组天项轮个])", quote))
    return found


def scientific_numbers(text):
    return numeric_tokens(PAGE_REF.sub("", STRUCTURE_REF.sub("", text)))


def scope_numbers(value, field=None):
    if isinstance(value, dict):
        return set().union(*(scope_numbers(item, key) for key, item in value.items()))
    if isinstance(value, list):
        return set().union(*(scope_numbers(item, field) for item in value))
    if type(value) not in (str, int, float):
        return set()
    text = str(value)
    if field in {"physical_page", "printed_page"}:
        text = PAGE_FIELD_NUMBER.sub("", text)
    elif field == "section":
        text = SECTION_FIELD_NUMBER.sub("", text)
    return scientific_numbers(text)


def evidence_fragment(row):
    return row["cell"]["value"] if "cell" in row else row["quote"]


def condition_fragments(row):
    return row.get("cell", {}).get("row_values", [row["quote"]])


def unit_fragments(support, value_cells):
    if not value_cells:
        return [evidence_fragment(row) for row in support]
    fragments = [row["cell"]["column"] + " " + evidence_fragment(row) for row in value_cells]
    # A separate units field or passage needs to be cited as such.
    fragments.extend(evidence_fragment(row) for row in support
                     if row not in value_cells and "unit" in row.get("covers", ()))
    return fragments


def unit_is_located(unit, fragments):
    pattern = rf"(?<![A-Za-zµμ]){re.escape(unit)}(?![A-Za-zµμ])"
    return any(re.search(pattern, text) for text in fragments)


def quantity_issues(quantity, direct, support):
    cells = [row for row in direct if "cell" in row]
    value_cells = [row for row in cells if "value" in row.get("covers", ())]
    value_cells = value_cells or [row for row in cells if not row.get("covers")]
    value_rows = value_cells or [row for row in direct if "cell" not in row]
    found = set().union(*(numeric_tokens(evidence_fragment(row)) for row in value_rows))
    if missing := numeric_tokens(quantity["value"]) - found:
        code = "quantity_outside_selected_cells" if value_cells else "reported_number_not_anchored"
        yield code, ", ".join(sorted(missing))

    uncertainty = numeric_tokens(quantity.get("uncertainty") or "")
    if uncertainty:
        rows = [row for row in support if not row.get("covers") or "uncertainty" in row["covers"]]
        found = set().union(*(numeric_tokens(evidence_fragment(row)) for row in value_rows + rows))
        if missing := uncertainty - found:
            yield "reported_uncertainty_not_anchored", ", ".join(sorted(missing))

    unit = quantity.get("unit")
    if unit and unit != "1" and not unit_is_located(unit, unit_fragments(support, value_cells)):
        yield "reported_unit_not_anchored", unit


def assign_support(claim, assessments, dropped, queue):
    rows = claim["evidence"]
    anchored = [row for row in rows if row["verification"] == "anchored"]
    direct = [row for row in anchored if row["role"] == "supports"]
    support = [row for row in anchored if row["role"] in {"supports", "qualifies"}]
    contradictions = [row for row in rows if row["role"] == "contradicts"]
    unverified = [row for row in rows if row["verification"] != "anchored"]
    identifier = claim["id"]
    claim["assessment"] = ("disputed" if "disputed" in assessments else
                           "insufficient" if "insufficient" in assessments else "evaluate")
    status = "insufficient_evidence"
    if contradictions or "disputed" in assessments:
        status = "disputed" if direct and any(row["verification"] == "anchored" for row in contradictions) else "needs_review"
        queue.append({"code": "conflicting_evidence", "assertion_id": identifier,
                      "reason": "Inspect the stated scope and both sides before resolving the claim."})
    elif "insufficient" not in assessments and not dropped:
        if direct and not any(row["role"] in {"supports", "qualifies"} for row in unverified):
            status = "inferred" if claim["knowledge"] == "inferred" else "supported"
        elif unverified:
            status = "needs_review"
    quantity = claim.get("quantity")
    if status == "supported" and claim["knowledge"] in {"observed", "reported"}:
        if quantity:
            for code, reason in quantity_issues(quantity, direct, support):
                status = "needs_review"
                queue.append({"code": code, "assertion_id": identifier, "reason": reason})
        values = contextual_numbers(fragment for row in support for fragment in condition_fragments(row))
        scope = scope_numbers(claim["scope"])
        statement = scientific_numbers(claim["statement"])
        for code, required in (("scope_number_not_anchored", scope), ("statement_number_not_anchored", statement)):
            missing = sorted(token for token in required if comparable_number(token) not in values)
            if missing:
                status = "needs_review"
                queue.append({"code": code, "assertion_id": identifier, "reason": ", ".join(missing)})
    for row in unverified:
        review = {"code": "evidence_review", "assertion_id": identifier, "evidence_id": row["id"],
                  "source": row["source"], "reason": row["verification"]}
        if (status in {"supported", "inferred"} and row["role"] == "context"
                and row["verification"] == "visual_review"):
            review["blocking"] = False
        queue.append(review)
    if status == "insufficient_evidence":
        queue.append({"code": "insufficient_evidence", "assertion_id": identifier,
                      "reason": "No accepted direct support for this scoped assertion."})
    claim["support_status"] = status
    claim["confidence"] = ("high" if status == "supported" and claim["knowledge"] in {"observed", "reported"}
                           else "moderate" if status in {"inferred", "supported"} else "low")


def flag_value_disagreements(case_id, claims, queue, changes):
    groups = defaultdict(list)
    for claim in claims:
        quantity = claim.get("quantity") or {}
        value = (quantity.get("value") or "").replace("−", "-")
        if (claim["relation"] != "measures" or claim["knowledge"] != "observed"
                or claim["support_status"] != "supported" or claim["polarity"] != "affirmed"
                or not claim["scope"] or not re.fullmatch(r"[-+]?\d+(?:\.\d+)?", value)):
            continue
        key = [claim["subject"], claim["object"], claim["scope"], quantity.get("unit"), quantity.get("metric")]
        groups[stable_id("c", [case_id, "value", key])].append((Decimal(value), claim))
    conflicts = []
    for identifier, group in groups.items():
        if len({value for value, _ in group}) < 2:
            continue
        readings = [{"assertion_id": claim["id"], "quantity": claim["quantity"],
                     "evidence": [row for row in claim["evidence"] if row["role"] == "supports"]}
                    for _, claim in group]
        ids = [row["assertion_id"] for row in readings]
        conflicts.append({"id": identifier, "kind": "different_reported_values", "assertion_ids": ids,
                          "readings": readings, "resolution": "review_scope_precision_and_versions"})
        changes.append({"action": "flagged_different_readings", "assertion_ids": ids})
        queue.append({"code": "different_reported_values", "conflict_id": identifier,
                      "reason": "Check comparable scope, measurement uncertainty, rounding, and revisions."})
    return conflicts


def flag_polarity_conflicts(case_id, claims, queue, changes):
    groups = defaultdict(list)
    for claim in claims:
        marked_disputed = claim["assessment"] == "disputed" and any(
            row["role"] == "supports" and row["verification"] == "anchored" for row in claim["evidence"]
        )
        if (claim["support_status"] not in {"supported", "disputed"} and not marked_disputed
                or claim["knowledge"] not in {"observed", "reported"}):
            continue
        key = [claim["subject"], claim["relation"], claim["object"], claim["scope"], claim.get("quantity"),claim.get("metric")]
        groups[stable_id("c", [case_id, key])].append(claim)
    conflicts = []
    for group, members in groups.items():
        if not {"affirmed", "negated"} <= {claim["polarity"] for claim in members}:
            continue
        relevant = [claim for claim in members if claim["polarity"] in {"affirmed", "negated"}]
        ids = [claim["id"] for claim in relevant]
        conflicts.append({"id": group, "kind": "opposing_polarity", "assertion_ids": ids})
        changes.append({"action": "flagged_opposing_polarities", "assertion_ids": ids})
        for claim in relevant:
            claim.update(support_status="disputed", confidence="low")
            queue.append({"code": "opposing_polarity", "assertion_id": claim["id"], "conflict_id": group,
                          "reason": "Compare the two observed claims and check that their scopes coincide."})
    return conflicts


def inline_metadata(case,index,metadata):
    """A single explicitly identified inline publication has source fields we can cite directly."""
    paper = case.get("paper")
    item = source_by_ref(index,"case.json")
    if not isinstance(paper,dict) or not item or item["extractor"]!="case-fields" or "case.json" in metadata:
        return metadata
    if any(not u.get("json_pointer","").startswith("/paper/") for u in item["units"]):
        return metadata
    info, evidence = {}, []
    for unit in item["units"]:
        ptr = unit["json_pointer"]
        key = ptr.split("/")[-1]
        if ptr != "/paper/"+key or key not in (*METADATA,"paper_id"):
            continue
        value = paper.get(key)
        if key=="authors" and (not isinstance(value,list) or not all(isinstance(t,str) for t in value)):
            continue
        if key=="year" and isinstance(value,str) and value.isdecimal():
            value=int(value)
        if key=="paper_id":
            key,value="identifiers",{"paper_id":str(value)}
        if value:
            info[key]=value
            evidence.append({"fields":[key],"json_pointer":ptr,"quote":" ".join(unit["lines"])})
    return {**metadata,"case.json":{**info,"metadata_evidence":evidence}}


def compile_ledger(case, index, draft):
    case_id = case_identifier(case)
    queue, changes, sources, claims = [], [], [], {}
    if index.get("index_version") != "1":
        raise ValueError("Source index version must be 1")
    metadata = inline_metadata(case,index,object_of(draft.get("sources", {}), "sources"))
    for source in inventory(index):
        ref = source["ref"]
        try:
            sources.append(metadata_for(source, metadata.get(ref), index, queue))
        except (ValueError, TypeError) as error:
            queue.append({"code": "invalid_source_metadata", "source": ref, "reason": str(error)})
            sources.append(metadata_for(source, None, index, queue))
    for ref in sorted(set(metadata) - {source["ref"] for source in sources}):
        queue.append({"code": "unindexed_metadata", "source": ref, "reason": "Index the material before binding metadata."})
    for position, row in enumerate(list_of(draft.get("assertions", []), "assertions"), 1):
        try:
            claim, assessment, dropped = claim_from_draft(case_id, row, index, queue)
        except (ValueError, TypeError) as error:
            queue.append({"code": "invalid_assertion", "position": position, "reason": str(error)})
            continue
        identifier = claim["id"]
        if identifier in claims:
            existing, assessments, prior_dropped = claims[identifier]
            existing["evidence"].extend(claim["evidence"])
            if "correction" in claim:
                if existing.setdefault("correction",claim["correction"]) != claim["correction"]:
                    dropped += 1
                    queue.append({"code":"inconsistent_revision_history","assertion_id":identifier,
                                  "reason":"Review the differing correction records before merging."})
            existing["targets"] = list(dict.fromkeys(existing["targets"] + claim["targets"]))
            if claim["confidence_basis"] != existing["confidence_basis"]:
                alternate = existing.setdefault("additional_confidence_bases", [])
                if claim["confidence_basis"] not in alternate:
                    alternate.append(claim["confidence_basis"])
            assessments.add(assessment)
            claims[identifier] = (existing, assessments, prior_dropped + dropped)
            changes.append({"action": "merged_exact_semantic_key", "assertion_id": identifier,
                            "draft_position": position})
        else:
            claims[identifier] = (claim, {assessment}, dropped)
    assertions = []
    for claim, assessments, dropped in claims.values():
        deduped = deduplicate_evidence(claim["evidence"])
        if len(deduped) != len(claim["evidence"]):
            changes.append({"action": "merged_duplicate_evidence", "assertion_id": claim["id"],
                            "removed": len(claim["evidence"]) - len(deduped)})
        claim["evidence"] = deduped
        assign_support(claim, assessments, dropped, queue)
        if "correction" in claim:
            changes.append(claim["correction"])
        assertions.append(claim)
    conflicts = flag_polarity_conflicts(case_id, assertions, queue, changes)
    conflicts.extend(check_orders(case_id,assertions,queue))
    conflicts.extend(flag_value_disagreements(case_id, assertions, queue, changes))
    uncertainties = list_of(draft.get("uncertainties", []), "uncertainties")
    uncertainties=list(uncertainties)
    for i,gap in enumerate(uncertainties):
        if not isinstance(gap,dict) or not isinstance(gap.get("evidence"),list):
            continue
        anchors=[]
        for raw in gap["evidence"]:
            try:
                item=anchor(index,raw)
                anchors.append(item)
                if item["verification"]!="anchored":
                    queue.append({"code":"uncertainty_review","position":i+1,"reason":item["verification"]})
            except (ValueError,TypeError) as error:
                queue.append({"code":"uncertainty_review","position":i+1,"reason":str(error)})
        uncertainties[i]={**gap,"evidence":anchors}
    for conflict in conflicts:
        uncertainties.append({"kind":"conflict","conflict_id":conflict["id"],
                              "reason":"Unresolved readings. Check conditions and the source versions."})
    coverage = reconcile(case, draft, assertions, sources, queue)
    supplied = list_of(draft.get("change_log", []), "change_log")
    changes = import_changes(supplied, assertions, index, anchor, queue) + changes
    status = choice(draft.get("status", "partial"), STATUSES, "status")
    status_reason = draft.get("status_reason")
    if status == "success" and any(item.get("blocking", True) for item in queue):
        status = "partial" if assertions else "undetermined"
        status_reason = "Some entries require source or support review. See review_queue."
    if status == "success" and not assertions and not (target_ids(case) or target_ids(draft)):
        status = "undetermined"
        status_reason = "No supported assertions or explicit target dispositions were returned."
    if not (isinstance(status_reason, str) and status_reason.strip()):
        status_reason = ("The requested work is recorded with its evidence and scope."
                         if status == "success"
                         else "Some requested results remain unresolved. See uncertainties and review_queue.")
    return {
        "schema_version": "nanopublication-ledger/2.1",
        "case_id": case_id,
        "status": status,
        "status_reason": status_reason,
        "assertions": assertions,
        "sources": sources,
        "coverage": coverage,
        "uncertainties": uncertainties,
        "conflicts": conflicts,
        "review_queue": queue,
        "change_log": changes,
        "artifacts": {"ledger": "ledger.json", "rdf_draft": "assertions.trig"},
    }


def literal(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def export_trig(ledger):
    rows = [
        "@prefix np: <http://www.nanopub.org/nschema#> .",
        "@prefix prov: <http://www.w3.org/ns/prov#> .",
        "@prefix dct: <http://purl.org/dc/terms/> .",
        "@prefix npl: <urn:nanopublication-ledger:v1:> .",
        "",
    ]
    source_map = {record["ref"]: record for record in ledger["sources"]}
    for claim in ledger["assertions"]:
        if claim["support_status"] not in {"supported", "inferred"}:
            continue
        revision = claim.get("correction")
        history = [revision["previous"],revision["notice"]] if revision else []
        provenance_fields = {
            item["source"]: source_map[item["source"]]["metadata"]
            for item in claim["evidence"]+history if item["verification"] == "anchored"
        }
        identifier = stable_id("np", [claim, provenance_fields])
        iri = f"urn:nanopublication-ledger:{identifier}"
        nanopub, head, assertion, provenance, info = (f"<{iri}{suffix}>"
                                                       for suffix in ("", ":head", ":assertion", ":provenance", ":info"))
        rows.extend([
            f"{head} {{",
            f"  {nanopub} a np:Nanopublication ; np:hasAssertion {assertion} ;",
            f"    np:hasProvenance {provenance} ; np:hasPublicationInfo {info} .",
            "}",
            f"{assertion} {{",
            f"  {nanopub} npl:statement {literal(claim['statement'])} ;",
            f"    npl:subjectLabel {literal(claim['subject'])} ; npl:relation npl:{claim['relation']} ;",
            f"    npl:objectLabel {literal(claim['object'])} ; npl:polarity {literal(claim['polarity'])} ;",
            f"    npl:knowledge {literal(claim['knowledge'])} ;",
            f"    npl:scopeJson {literal(json.dumps(claim['scope'], ensure_ascii=False, sort_keys=True))} .",
        ])
        if "quantity" in claim:
            quantity = json.dumps(claim["quantity"], ensure_ascii=False, sort_keys=True)
            rows.append(f"  {nanopub} npl:quantityJson {literal(quantity)} .")
        if "metric" in claim:
            rows.append(f"  {nanopub} npl:metric {literal(claim['metric'])} .")
        if "comparison" in claim:
            pair = claim["comparison"]
            for side in ("subject","comparator"):
                rows.append(f"  {nanopub} npl:{side}Value {literal(pair[side+'_value'])} ; "
                            f"npl:{side}Evidence <urn:nanopublication-ledger:{pair[side+'_evidence_id']}> .")
        rows.extend(["}", f"{provenance} {{"])
        if revision:
            for key,pred in (("previous","previousReading"),("notice","correctionNotice")):
                atom=revision[key]
                node=f"<urn:nanopublication-ledger:{atom['id']}>"
                where=literal(json.dumps(atom["locator"],ensure_ascii=False,sort_keys=True))
                rows.extend([f"  {assertion} npl:{pred} {node} .",
                             f"  {node} prov:wasQuotedFrom <urn:nanopublication-ledger:{atom['source_id']}> ;",
                             f"    npl:quote {literal(atom['quote'])} ; npl:locatorJson {where} ."])
        seen = set()
        for evidence in claim["evidence"]:
            key = (evidence["id"], evidence["role"])
            if evidence["verification"] != "anchored" or key in seen:
                continue
            seen.add(key)
            evidence_iri = f"<urn:nanopublication-ledger:{evidence['id']}>"
            source_iri = f"<urn:nanopublication-ledger:{evidence['source_id']}>"
            location = json.dumps(evidence["locator"], ensure_ascii=False, sort_keys=True)
            rows.extend([
                f"  {assertion} prov:wasDerivedFrom {evidence_iri} .",
                f"  {evidence_iri} prov:wasQuotedFrom {source_iri} ;",
                f"    npl:quote {literal(evidence['quote'])} ; npl:locatorJson {literal(location)} ;",
                f"    npl:evidenceRole {literal(evidence['role'])} .",
                f"  {source_iri} dct:identifier {literal(evidence['source'])} .",
            ])
        for ref, metadata in provenance_fields.items():
            record = source_map[ref]
            source_iri = f"<urn:nanopublication-ledger:{record['source_id']}>"
            rows.append(f"  {source_iri} npl:sha256 {literal(record['sha256'])} .")
            if metadata["title"] and "title" not in record["metadata_unlocated"]:
                rows.append(f"  {source_iri} dct:title {literal(metadata['title'])} .")
            for key,pred in (("version","npl:version"),("year","dct:issued"),("doi","npl:doi")):
                if metadata[key] and key not in record["metadata_unlocated"]:
                    rows.append(f"  {source_iri} {pred} {literal(str(metadata[key]))} .")
            if metadata["identifiers"] and "identifiers" not in record["metadata_unlocated"]:
                for value in metadata["identifiers"].values():
                    rows.append(f"  {source_iri} dct:identifier {literal(value)} .")
            for author in metadata["authors"] or []:
                if "authors" not in record["metadata_unlocated"]:
                    rows.append(f"  {source_iri} dct:creator {literal(author)} .")
        rows.extend([
            "}",
            f"{info} {{",
            f"  {nanopub} dct:identifier {literal(claim['id'])} ;",
            f"    npl:status {literal(claim['support_status'])} ;",
            f"    npl:confidenceBasis {literal(claim['confidence_basis'])} ; npl:formatVersion \"2.1-draft\" .",
            "}",
            "",
        ])
    return "\n".join(rows)


def compile_case(case, index, draft):
    ledger = compile_ledger(case, index, draft)
    explicit = draft.get("contract_values", {})
    status_labels = draft.get("status_labels")
    try:
        result, errors = assemble_result(case, ledger, explicit, status_labels)
        if errors and ledger["status"] == "success":
            ledger.update(status="partial", status_reason="Result fields need output contract review.")
            result, final_errors = assemble_result(case, ledger, explicit, status_labels)
            errors = list(dict.fromkeys(errors + final_errors))
    except (ValueError, TypeError, re.error) as error:
        if ledger["status"] == "success":
            ledger.update(status="partial", status_reason="Result fields need output contract review.")
        result, errors = dict(ledger), [str(error)]
    if errors:
        ledger["contract_issues"] = errors
    return ledger, result, export_trig(ledger), errors


def source_drift(index, root):
    issues = []
    for source in index["sources"]:
        ref = source["ref"]
        path = root / relative_source(root, ref)
        try:
            current = digest_file(path) if path.is_file() else None
        except OSError as error:
            issues.append(f"{ref}: {type(error).__name__}")
            continue
        if current != source["sha256"]:
            issues.append(f"{ref}: source bytes differ from the index")
    return issues


def report(ledger, errors, check_errors):
    counts = defaultdict(int)
    for claim in ledger["assertions"]:
        counts[claim["support_status"]] += 1
    lengthy = [{"assertion_id": claim["id"], "evidence_id": row["id"], "length": len(row["quote"])}
               for claim in ledger["assertions"] for row in claim["evidence"]
               if isinstance(row["quote"], str) and len(row["quote"]) > 340]
    return {"case_id": ledger["case_id"], "status": ledger["status"], "assertions": dict(counts),
            "review_items": len(ledger["review_queue"]), "review_preview": ledger["review_queue"][:10],
            "long_quotes_to_review": lengthy[:8],
            "contract_errors": errors, "check_errors": check_errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "check"))
    parser.add_argument("--case", required=True)
    parser.add_argument("--index", required=True)
    parser.add_argument("--draft", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--root", help="Rehash the original source files against the index")
    args = parser.parse_args()
    output = Path(args.out_dir)
    check_errors = []
    try:
        case, index, draft = (object_of(read_json(path), "input JSON")
                              for path in (args.case, args.index, args.draft))
        ledger, result, trig, errors = compile_case(case, index, draft)
        if args.root:
            check_errors.extend(source_drift(index, Path(args.root).resolve(strict=True)))
        if args.action == "build":
            if check_errors:
                raise ValueError("; ".join(check_errors))
            write_json(output / "ledger.json", ledger)
            write_text(output / "assertions.trig", trig)
            write_json(output / "result.json", result)
        else:
            for name, expected in (("ledger.json", ledger), ("result.json", result), ("assertions.trig", trig)):
                path = output / name
                try:
                    previous = read_json(path) if name.endswith(".json") else path.read_text(encoding="utf-8")
                    if previous != expected:
                        check_errors.append(f"{name}: differs from the draft replay")
                except (OSError, ValueError) as error:
                    check_errors.append(f"{name}: {type(error).__name__}")
        print(json.dumps(report(ledger, errors, check_errors), ensure_ascii=False))
    except (OSError, ValueError, TypeError) as error:
        parser.exit(2, f"{error}\n")
    return int(bool(args.action == "check" and (errors or check_errors)))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
