"""Prepare an auditable candidate inventory and validate and rank evidence-based assessments."""

import argparse
from collections import defaultdict
from fractions import Fraction
from itertools import combinations
import json
from operator import ge, gt, le, lt
from pathlib import Path, PurePosixPath
import re
import tempfile
import unicodedata
from urllib.parse import unquote, urlsplit


RECORD_FIELDS = ("candidates", "candidate_records", "candidate_set", "records", "papers")
ID_FIELDS = ("record_id", "candidate_id", "paper_id", "doc_id", "id", "source_id")
BIBLIOGRAPHIC_FIELDS = (
    "authors", "author", "year", "publication_year", "publication_date", "published_at",
    "journal", "venue", "DOI", "doi", "pmid", "arxiv_id", "url", "source",
    "source_id", "source_locator", "source_ref", "version_type", "publication_type",
)
STATES = {"match", "mismatch", "unclear"}
RELEVANCE = ("direct", "indirect", "undetermined", "irrelevant")
DECISIONS = ("keep", "review", "exclude", "unassessed")
PUBLISHED_STAGES = {"published", "version of record", "journal", "journal-article", "journal article"}
PREPRINT_STAGES = {"preprint", "pre-print", "draft", "submitted manuscript", "submitted version"}
ACCEPTED_STAGES = {
    "accepted manuscript", "author accepted manuscript", "author's accepted manuscript",
    "accepted author manuscript", "accepted version", "aam", "postprint",
}
NUMBER = r"[+\-−]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+\-−]?[0-9]{1,3})?"
CUTOFFS = {">=": ge, ">": gt, "<=": le, "<": lt}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError(f"invalid JSON number: {value}")


def read_json(path):
    return json.loads(
        path.read_text(encoding="utf-8-sig"),
        object_pairs_hook=unique_object,
        parse_constant=reject_constant,
    )


def write_json(path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
        ) as handle:
            temporary = Path(handle.name)
            json.dump(result, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def at_pointer(value, pointer):
    require(isinstance(pointer, str), "JSON pointer must be a string")
    if not pointer:
        return value
    require(pointer.startswith("/"), f"invalid JSON pointer: {pointer}")
    for part in pointer[1:].split("/"):
        require(not re.search(r"~(?![01])", part), f"invalid JSON pointer escape: {pointer}")
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", key) and int(key) < len(value):
            value = value[int(key)]
        else:
            raise ValueError(f"missing field at JSON pointer {pointer}")
    return value


def identifier(record):
    for field in ID_FIELDS:
        value = record.get(field)
        if (isinstance(value, str) and value.strip()) or type(value) is int:
            return value
    return None


def text_field(record, *fields):
    for field in fields:
        value = record.get(field)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def canonical_doi(value):
    # Mirrors the DOI identity convention in PaperAgent, without its server dependency.
    value = value.strip()
    if re.match(r"^https?://", value, re.I):
        try:
            parsed = urlsplit(value)
        except ValueError:
            return ""
        if parsed.netloc.casefold() not in {"doi.org", "dx.doi.org"}:
            return ""
        value = parsed.path.removeprefix("/")
    value = re.sub(r"^doi\s*:\s*", "", unquote(value), flags=re.I).strip()
    return value.casefold() if re.fullmatch(r"10\.\d{4,9}/[^\s<>]+", value) else ""


def title_key(value):
    value = unicodedata.normalize("NFKC", value).casefold()
    return "".join(character for character in value if character.isalnum())


def folded(value):
    return " ".join(value.split())


def make_inventory(case, source, source_name, pointer=None, top_k=None):
    require(isinstance(case, dict), "case must be a JSON object")
    case_id = case.get("case_id", case.get("id"))
    require(
        (isinstance(case_id, str) and case_id.strip()) or type(case_id) is int,
        "supply the case identifier declared by the task as case_id",
    )
    if pointer is None:
        if isinstance(source, list):
            pointer = ""
        else:
            require(isinstance(source, dict), "candidate source must be an object or array")
            arrays = [field for field in RECORD_FIELDS if isinstance(source.get(field), list)]
            require(len(arrays) == 1, "use --records-pointer to identify the exact candidate array")
            pointer = "/" + arrays[0]
    candidates = at_pointer(source, pointer)
    require(isinstance(candidates, list), "candidate source must resolve to a JSON array")
    if top_k is None:
        top_k = case.get("top_k", case.get("k", 10))
    require(type(top_k) is int and top_k >= 0, "top-k must be a non-negative integer")
    worklist = []
    for index, record in enumerate(candidates):
        require(isinstance(record, dict), f"{source_name}#{pointer}/{index} must be an object")
        title = text_field(record, "title", "paper_title", "name")
        supplied_dois = [text_field(record, field) for field in ("doi", "DOI") if text_field(record, field)]
        normalized_dois = [canonical_doi(value) for value in supplied_dois]
        doi_url = canonical_doi(text_field(record, "url"))
        distinct_dois = set(normalized_dois + [doi_url]) - {""}
        stage = text_field(record, "version_type", "publication_type", "type", "version").strip().casefold()
        warnings = []
        if "" in normalized_dois:
            warnings.append("Invalid DOI in the input record.")
        identity_conflict = len(distinct_dois) > 1
        if identity_conflict:
            warnings.append("DOI fields or DOI resolver URL disagree. Verify identity before merging.")
        doi = "" if identity_conflict else next(iter(distinct_dois), "")
        if not title:
            warnings.append("Title is missing.")
        worklist.append({
            "key": f"r{index + 1:04d}",
            "record_id": identifier(record),
            "location": f"{source_name}#{pointer}/{index}",
            "title": title,
            "doi": doi or None,
            "stage": stage or None,
            "metadata": {field: record[field] for field in BIBLIOGRAPHIC_FIELDS if field in record},
            "metadata_warnings": warnings,
            "identity_conflict": identity_conflict,
            "record": record,
        })
    query_context = {
        key: case[key] for key in ("query", "queries", "search_query", "filters", "source_scope")
        if key in case
    }
    return {"case_id": case_id, "top_k": top_k, "query_context": query_context, "records": worklist}


def validate_criteria(criteria):
    require(isinstance(criteria, list) and criteria, "define at least one case criterion")
    by_id = {}
    for rule in criteria:
        require(isinstance(rule, dict), "criterion must be an object")
        rule_id = rule.get("id")
        require(isinstance(rule_id, str) and rule_id.strip(), "criterion id is required")
        require(rule_id not in by_id, f"duplicate criterion: {rule_id}")
        require(rule.get("role") in ("required", "priority"), f"{rule_id}: unsupported role")
        require(bool(text_field(rule, "description")), f"{rule_id}: describe the criterion")
        weight = rule.get("weight", 1)
        require(type(weight) is int and weight >= 1, f"{rule_id}: weight must be a positive integer")
        scope = rule.get("scope", "work")
        require(scope in ("work", "version"), f"{rule_id}: scope must be work or version")
        by_id[rule_id] = {**rule, "weight": weight, "scope": scope}
    return by_id


def evidence_path(name):
    require(isinstance(name, str) and name.strip(), "evidence file must be a relative path")
    path = PurePosixPath(name.replace("\\", "/"))
    require(not path.is_absolute() and ".." not in path.parts and not re.match(r"^[A-Za-z]:", name),
            f"evidence needs an input-relative path: {name}")
    return path.as_posix()


def candidate_sources(records, explicit):
    """Bind file excerpts to candidate occurrences before accepting file evidence."""
    require(isinstance(explicit, dict) and explicit.keys() <= records.keys(), "invalid source_bindings")
    declared_by_key = defaultdict(set)
    owners_by_file = defaultdict(set)
    for key, row in records.items():
        raw = row["record"]
        named = raw.get("source_files", [])
        listed = named if isinstance(named, list) else [named]
        for named_file in [raw.get("source_file"), *listed]:
            if isinstance(named_file, str) and named_file and "://" not in named_file:
                try:
                    local_file = evidence_path(named_file)
                except ValueError:
                    continue
                declared_by_key[key].add(local_file)
                owners_by_file[local_file].add(key)

    bound = defaultdict(lambda: defaultdict(list))
    ranges_by_file = defaultdict(list)
    for key, files in declared_by_key.items():
        for local_file in files:
            if len(owners_by_file[local_file]) == 1:
                locator = text_field(records[key]["record"], "source_locator") or local_file
                bound[key][local_file].append((None, None, locator, None))
    for key, entries in explicit.items():
        require(isinstance(entries, list), f"{key}: source bindings must be an array")
        named_files = declared_by_key[key]
        for entry in entries:
            require(isinstance(entry, dict), f"{key}: each source binding must be an object")
            local_file = evidence_path(entry.get("file"))
            original = entry.get("derived_from")
            if original is not None:
                original = evidence_path(original)
            for candidate_file in {local_file, original} - {None}:
                owners = owners_by_file.get(candidate_file, set())
                require(not owners or key in owners,
                        f"{key}: source {candidate_file} is declared for another candidate")
            require(not named_files or local_file in named_files or original in named_files,
                    f"{key}: {local_file} conflicts with the candidate's named source")
            first, last = entry.get("start_line"), entry.get("end_line")
            require(type(first) is int and type(last) is int and 1 <= first <= last,
                    f"{key}: source binding needs a valid line range")
            locator = text_field(entry, "source_locator")
            require(locator, f"{key}: source binding needs the original source locator")
            origin = original or local_file
            for previous_first, previous_last, previous_origin in ranges_by_file[local_file]:
                require(
                    previous_origin == origin or last < previous_first or previous_last < first,
                    f"{key}: {local_file} binds overlapping lines to different originals "
                    f"({previous_origin} and {origin})",
                )
            ranges_by_file[local_file].append((first, last, origin))
            ranges = bound[key][local_file]
            if ranges and ranges[0][0] is None:
                ranges.clear()
            ranges.append((first, last, locator, original))
    return bound


def audit_evidence(raw, records, members, source_root, bindings, text_matches=None):
    require(isinstance(raw, list), "evidence must be an array")
    verified = []
    for item in raw:
        require(isinstance(item, dict), "evidence entries must be objects")
        quote = text_field(item, "quote")
        require(bool(quote), "evidence quote is required")
        key = item.get("record_key", members[0] if len(members) == 1 else None)
        require(key in members, f"evidence must refer to an assessed record: {key}")
        require(("file" in item) != ("pointer" in item), "choose exactly one evidence locator: file or pointer")
        if "file" in item:
            file_name = evidence_path(item["file"])
            require(source_root is not None, "file evidence requires --source-root")
            target = (source_root / file_name).resolve()
            require(target.is_relative_to(source_root), f"file evidence leaves input root: {file_name}")
            start, end = item.get("start_line"), item.get("end_line")
            require(type(start) is int and type(end) is int and 1 <= start <= end,
                    f"invalid evidence line range in {file_name}")
            match = next(((locator, original) for lo, hi, locator, original in bindings.get(key, {}).get(file_name, [])
                          if lo is None or lo <= start <= end <= hi), None)
            require(match, f"{key}: file excerpt is not bound to this candidate: {file_name}:L{start}-L{end}")
            source_locator, original = match
            lines = target.read_text(encoding="utf-8-sig").splitlines()
            require(end <= len(lines), f"invalid evidence line range in {file_name}")
            snippet = "\n".join(lines[start - 1:end])
            location = f"{file_name}:L{start}-L{end}"
            anchor = {**item, "record_key": key, "source_locator": source_locator}
            anchor.pop("derived_from", None)
            if original is not None:
                anchor["derived_from"] = original
        else:
            pointer = item["pointer"]
            value = at_pointer(records[key]["record"], pointer)
            require(type(value) in (str, int, float, bool), "evidence must point to a scalar")
            location = records[key]["location"] + pointer
            anchor = item
            snippet = value if isinstance(value, str) else None
        if snippet is None:
            matches = quote.strip() == json.dumps(value)
        elif text_matches is not None:
            matches = text_matches(folded(quote), folded(snippet))
        else:
            matches = folded(quote) in folded(snippet)
        require(matches, f"quote not found in {location}: {quote!r}")
        verified.append({**anchor, "location": location})
    return verified


def exact_decimal(value):
    require(isinstance(value, str) and len(value) <= 80 and re.fullmatch(NUMBER, value),
            "use a finite decimal string")
    return Fraction(value.replace("−", "-"))


def metric_settings(rule):
    require(isinstance(rule, dict) and text_field(rule, "label"), "rank_metric needs a label")
    require(rule.get("direction") in ("asc", "desc"), "rank_metric direction must be asc or desc")
    require(rule.get("formula") in ("value", "reported_mean", "reduction_pct"), "unknown rank_metric formula")
    unit = rule.get("unit")
    require(isinstance(unit, str) and unit == folded(unit), "rank_metric needs an explicit comparison unit")
    conversions = rule.get("unit_scales", {})
    require(isinstance(conversions, dict) and unit not in conversions
            and all(name and name == folded(name) for name in conversions), "invalid rank_metric unit_scales")
    scales = {name: exact_decimal(scale) for name, scale in conversions.items()}
    require(all(scale > 0 for scale in scales.values()), "unit scales must be positive")
    scales[unit] = Fraction(1)
    cutoff = rule.get("cutoff")
    if cutoff is None:
        return scales, None, None
    require(isinstance(cutoff, dict) and cutoff.get("op") in CUTOFFS, "invalid rank_metric cutoff")
    return scales, CUTOFFS[cutoff["op"]], exact_decimal(cutoff.get("value"))


def whole_measurement(quote, text):
    for match in re.finditer(re.escape(quote), text):
        before, after = text[:match.start()], text[match.end():]
        if (re.search(r"[\w.,+/\-−–±]$", before)
                or re.match(r"[\w/⁰¹²³⁴⁵⁶⁷⁸⁹^%]", after)
                or re.search(rf"{NUMBER}\s*(?:±|\+/-|[−–—-]|\bto)\s+$", before)
                or re.match(rf"(?:\s*[,.:]?\s*(?:±|\+/-|[−–—-]|\bto)\s*{NUMBER}|[.,][0-9])", after)):
            continue
        return True
    return False


def measure(raw, key, records, source_root, bindings, rule, scales):
    require(isinstance(raw, dict), "missing measurement for this record")
    units = "|".join(re.escape(unit) for unit in sorted(scales, key=len, reverse=True))
    spread = rf"(?:\s*(?:±|\+/-)\s*{NUMBER})?" if rule["formula"] == "reported_mean" else ""
    pattern = re.compile(rf"(?P<value>{NUMBER}){spread}\s*(?P<unit>{units})")
    fields = ("value", "baseline") if rule["formula"] == "reduction_pct" else ("value",)
    amounts = {}
    proofs = {}
    for field in fields:
        proof, = audit_evidence([raw.get(field)], records, [key], source_root, bindings, whole_measurement)
        amount = pattern.fullmatch(folded(proof["quote"]))
        require(amount, f"{field}: cite the whole amount and a declared unit")
        amounts[field] = exact_decimal(amount["value"]) * scales[amount["unit"]]
        proofs[field] = {**proof, "value_in_comparison_unit": str(amounts[field])}
    value = amounts["value"]
    if "baseline" in amounts:
        baseline = amounts["baseline"]
        require(baseline > 0, "relative reduction requires a positive baseline")
        value = 100 * (baseline - value) / baseline
    return value, proofs


def order_by_metric(groups, observations, version_keys, rule, cutoff_op, cutoff, positions):
    scores = {}
    for group in groups:
        if group["decision"] != "keep":
            continue
        key = group["canonical_key"]
        comparable = [
            member for member in group["member_keys"]
            if version_keys[member] == version_keys[key] and member in observations
        ]
        values = {observations[member] for member in comparable}
        if len(values) != 1:
            reason = "conflicting observations in the selected edition" if values else "no verified value for the selected edition"
            group["rank_metric"] = {"status": "review", "reason": reason, "evidence_keys": comparable}
            continue
        value = values.pop()
        status = "comparable" if cutoff_op is None or cutoff_op(value, cutoff) else "outside_cutoff"
        group["rank_metric"] = {"status": status, "value": str(value), "evidence_keys": comparable}
        if status == "comparable":
            scores[key] = value
    # Stable sorting leaves the baseline order intact for rows outside the comparable shortlist.
    direction = -1 if rule["direction"] == "desc" else 1
    native_order = sorted(
        (group for group in groups if group["canonical_key"] in scores),
        key=lambda group: (direction * scores[group["canonical_key"]], positions[group["canonical_key"]]),
    )
    return native_order + [group for group in groups if group["canonical_key"] not in scores], scores


def audit_adjudication(value, key, records, criteria, decision, source_root, bindings):
    require(isinstance(value, dict), f"{key}: adjudication must be an object")
    status = value.get("status")
    reason = text_field(value, "reason")
    require(status in ("resolved", "unresolved") and reason, f"{key}: adjudication needs a status and reason")
    pointers = value.get("prior_label_pointers")
    require(isinstance(pointers, list) and pointers, f"{key}: give the locations of the original labels")
    prior = [
        {"location": records[key]["location"] + pointer, "value": at_pointer(records[key]["record"], pointer)}
        for pointer in pointers
    ]
    rules = value.get("criterion_ids")
    require(isinstance(rules, list) and rules and all(isinstance(rule, str) and rule in criteria for rule in rules),
            f"{key}: adjudication must name its governing criteria")
    evidence = audit_evidence(value.get("evidence", []), records, [key], source_root, bindings)
    require(status != "resolved" or evidence, f"{key}: state what evidence resolved the conflict")
    return {**value, "prior_labels": prior, "evidence": evidence, "final_decision": decision}


def audit_queries(runs, records):
    require(isinstance(runs, list), "query_runs must be an array")
    ids = set()
    checked = []
    for run in runs:
        require(isinstance(run, dict), "query run must be an object")
        query_id = text_field(run, "id")
        require(query_id and query_id not in ids and "input" in run and text_field(run, "source"),
                "give every query a distinct ID, exact input and source")
        ids.add(query_id)
        scope = run.get("scope_keys", list(records))
        hits = run.get("hits")
        omissions = run.get("omissions")
        for keys in (scope, hits):
            require(isinstance(keys, list) and all(isinstance(key, str) and key in records for key in keys)
                    and len(keys) == len(set(keys)), f"{query_id}: scope and hits need distinct worklist keys")
        require(isinstance(omissions, list), f"{query_id}: omissions must be an array")
        reasons = {}
        for omitted in omissions:
            require(isinstance(omitted, dict), f"{query_id}: omission must be an object")
            key = omitted.get("key")
            require(isinstance(key, str) and key in records and key not in reasons and text_field(omitted, "reason"),
                    f"{query_id}: omission needs a distinct worklist key and reason")
            reasons[key] = omitted["reason"]
        require(not (set(hits) & reasons.keys()) and set(hits) | reasons.keys() == set(scope),
                f"{query_id}: hits and omissions must account for every row in the query scope once")
        checked.append({**run, "scope_keys": scope})
    return checked


def assess_record(raw, records, criteria, include_indirect, source_root, bindings):
    key = raw["key"]
    relevance = raw.get("relevance")
    reason = text_field(raw, "reason")
    require(relevance in RELEVANCE and reason, f"{key}: supply relevance and a decision reason")
    checks = raw.get("checks")
    require(isinstance(checks, dict) and checks.keys() == criteria.keys(), f"{key}: check each criterion once")
    audited_checks = {}
    for rule_id, item in checks.items():
        require(isinstance(item, dict), f"{key}/{rule_id}: check must be an object")
        state = item.get("state")
        require(state in STATES, f"{key}/{rule_id}: invalid state")
        proof = audit_evidence(item.get("evidence", []), records, [key], source_root, bindings)
        if state in {"match", "mismatch"}:
            require(proof, f"{key}/{rule_id}: match and mismatch require verifiable evidence")
        else:
            require(text_field(item, "note"), f"{key}/{rule_id}: explain what is unknown")
        audited_checks[rule_id] = {**item, "evidence": proof}
    relevance_proof = audit_evidence(raw.get("relevance_evidence", []), records, [key], source_root, bindings)

    required = [rule_id for rule_id, rule in criteria.items() if rule["role"] == "required"]
    mismatches = [rule_id for rule_id in required if checks[rule_id]["state"] == "mismatch"]
    unresolved = [rule_id for rule_id in required if checks[rule_id]["state"] == "unclear"]
    if mismatches:
        decision = "exclude"
    elif relevance == "irrelevant" and relevance_proof:
        decision = "exclude"
    elif unresolved or relevance in {"undetermined", "irrelevant"}:
        decision = "review"
    elif relevance == "direct" or include_indirect:
        require(
            relevance_proof or any(x["state"] == "match" for x in audited_checks.values()),
            f"{key}: keep requires affirmative evidence",
        )
        decision = "keep"
    else:
        decision = "review"

    priority = sum(
        rule["weight"] for rule_id, rule in criteria.items()
        if rule["role"] == "priority" and checks[rule_id]["state"] == "match"
    )
    notes = raw.get("uncertainties", [])
    require(isinstance(notes, list) and all(isinstance(note, str) for note in notes), f"{key}: invalid uncertainties")
    result = {
        "key": key,
        "decision": decision,
        "relevance": relevance,
        "reason": reason,
        "checks": audited_checks,
        "relevance_evidence": relevance_proof,
        "excluded_by": mismatches,
        "unresolved_required": unresolved,
        "uncertainties": notes,
        "priority_score": priority,
    }
    if "adjudication" in raw:
        result["adjudication"] = audit_adjudication(
            raw["adjudication"], key, records, criteria, decision, source_root, bindings
        )
    return result


def lead_author_tokens(row):
    value = row["record"].get("authors") or row["record"].get("author")
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, dict):
        value = text_field(value, "family", "last_name", "name", "literal")
    if not isinstance(value, str):
        return set()
    author = value.split(";")[0].split(" and ")[0]
    normalized = unicodedata.normalize("NFKD", author).casefold()
    normalized = "".join(letter for letter in normalized if not unicodedata.combining(letter))
    return {token for token in re.findall(r"[^\W_]+", normalized) if len(token) > 1 and token.isalpha()}


class RecordGroups:
    def __init__(self, keys):
        self.parents = {key: key for key in keys}
        self.members = {key: {key} for key in keys}

    def root(self, key):
        while self.parents[key] != key:
            self.parents[key] = self.parents[self.parents[key]]
            key = self.parents[key]
        return key

    def join(self, left, right):
        first, second = sorted((self.root(left), self.root(right)))
        if first != second:
            self.parents[second] = first
            self.members[first].update(self.members.pop(second))

    def crosses(self, left, right, prohibited):
        first, second = self.root(left), self.root(right)
        return first != second and any(prohibited[key] & self.members[second] for key in self.members[first])


def stage_class(stage):
    if stage in PUBLISHED_STAGES:
        return "published"
    if stage in PREPRINT_STAGES:
        return "preprint"
    if stage in ACCEPTED_STAGES:
        return "accepted"
    return None


def reconcile(records, relations, source_root, bindings):
    """Respect distinct-report evidence and track versions separately from export copies."""
    require(isinstance(relations, list), "relations must be an array")
    declared = []
    separate_reports = defaultdict(set)
    separate_versions = defaultdict(set)
    for relation in relations:
        require(isinstance(relation, dict), "relation must be an object")
        members, kind = relation.get("members"), relation.get("kind")
        require(
            isinstance(members, list) and len(members) == 2
            and all(isinstance(key, str) and key in records for key in members)
            and members[0] != members[1],
            "each relation must identify two distinct worklist keys",
        )
        require(kind in ("duplicate", "version", "related", "distinct", "possible"), f"invalid relation: {kind}")
        require(text_field(relation, "reason"), "give a reason for each relation")
        evidence = audit_evidence(relation.get("evidence", []), records, members, source_root, bindings)
        left, right = members
        if kind in {"duplicate", "version", "distinct"}:
            require(evidence, f"{kind} relation requires explicit evidence")
        if kind in {"related", "distinct", "version"}:
            edges = separate_versions if kind == "version" else separate_reports
            edges[left].add(right)
            edges[right].add(left)
        declared.append({**relation, "evidence": evidence})

    works = RecordGroups(records)
    versions = RecordGroups(records)

    def buckets(field, transform):
        values = defaultdict(list)
        for key, row in records.items():
            token = transform(row[field] or "")
            if token:
                values[token].append(key)
        return values

    links = [relation for relation in declared if relation["kind"] in {"related", "distinct", "possible"}]

    def merge(relation, inferred=False):
        kind = relation["kind"]
        left, right = relation["members"]
        crosses_report = works.crosses(left, right, separate_reports)
        crosses_version = kind == "duplicate" and (
            versions.crosses(left, right, separate_versions)
            or (inferred and works.root(left) == works.root(right) and versions.root(left) != versions.root(right))
        )
        if crosses_report or crosses_version:
            links.append({
                **relation,
                "kind": "possible",
                "requested_kind": kind,
                "reason": "Identity evidence conflicts with a separate report or verified version. "
                          + relation["reason"],
            })
        else:
            works.join(left, right)
            if kind == "duplicate":
                versions.join(left, right)
            links.append(relation)

    for kind in ("duplicate", "version"):
        for relation in declared:
            if relation["kind"] == kind:
                merge(relation)

    for doi, keys in buckets("doi", str).items():
        if len(keys) < 2:
            continue
        titles = defaultdict(list)
        for key in keys:
            titles[title_key(records[key]["title"])].append(key)
        known_titles = {title for title in titles if title}
        if len(known_titles) > 1:
            links.append({"members": keys, "kind": "possible", "reason": f"conflicting titles for DOI {doi}"})
            duplicate_sets = [titles[title] for title in sorted(known_titles)]
        else:
            duplicate_sets = [keys]
        version_sets = []
        for candidates in duplicate_sets:
            stages = defaultdict(list)
            for key in candidates:
                stages[stage_class(records[key]["stage"])].append(key)
            known = [keys for stage, keys in stages.items() if stage is not None]
            if len(known) > 1:
                if len({works.root(keys[0]) for keys in known}) > 1 or stages.get(None):
                    links.append({"members": candidates, "kind": "possible", "reason": f"same DOI {doi} appears on different stages"})
                version_sets.extend(known)
            else:
                version_sets.append(candidates)
        for candidates in version_sets:
            authors = [lead_author_tokens(records[key]) for key in candidates]
            known_authors = [tokens for tokens in authors if tokens]
            if any(first.isdisjoint(second) for first, second in combinations(known_authors, 2)):
                links.append({"members": candidates, "kind": "possible", "reason": f"conflicting lead authors for DOI {doi}"})
                continue
            if any(works.crosses(left, right, separate_reports)
                   or (works.root(left) == works.root(right) and versions.root(left) != versions.root(right))
                   for left, right in combinations(candidates, 2)):
                links.append({"members": candidates, "kind": "possible", "requested_kind": "duplicate",
                              "reason": f"DOI {doi} alone cannot resolve these separately documented works or versions"})
                continue
            for key in candidates[1:]:
                merge(
                    {"members": [candidates[0], key], "kind": "duplicate", "reason": f"same normalized DOI {doi}"},
                    inferred=True,
                )

    for keys in buckets("title", title_key).values():
        matching_roots = sorted({works.root(key) for key in keys})
        ambiguous = set()
        for first, second in combinations(matching_roots, 2):
            if not works.crosses(first, second, separate_reports):
                ambiguous.update((first, second))
        if ambiguous:
            links.append({
                "members": [key for key in keys if works.root(key) in ambiguous],
                "kind": "possible", "reason": "matching normalized title needs identity review",
            })
    grouped = defaultdict(list)
    for key in records:
        grouped[works.root(key)].append(key)
    return list(grouped.values()), links, {key: versions.root(key) for key in records}


def independent_relevance_exclusion(row, criteria):
    if row["relevance"] != "irrelevant":
        return False
    version_evidence = [
        proof for rule in row["excluded_by"] if criteria[rule]["scope"] == "version"
        for proof in row["checks"][rule]["evidence"]
    ]

    def repeats_version_proof(proof):
        for prior in version_evidence:
            same_source = proof["location"] == prior["location"]
            if "file" in proof and proof["file"] == prior.get("file"):
                same_source = same_source or (
                    prior["start_line"] <= proof["start_line"] <= proof["end_line"] <= prior["end_line"]
                )
            if same_source and folded(proof["quote"]) in folded(prior["quote"]):
                return True
        return False

    return any(not repeats_version_proof(proof) for proof in row["relevance_evidence"])


def choose_groups(records, audited, groups, version_keys, criteria, tie_positions):
    def stable_key(key):
        row = records[key]
        original = row["record_id"]
        if type(original) is int:
            identity = (0, original)
        elif isinstance(original, str):
            identity = (1, original.casefold(), original)
        else:
            identity = (2, "")
        return (identity, row["doi"] or "", title_key(row["title"]), key)

    def representative_key(key):
        judgment = audited[key]
        return (
            DECISIONS.index(judgment["decision"]),
            RELEVANCE.index(judgment["relevance"]),
            -judgment["priority_score"],
            records[key]["stage"] not in PUBLISHED_STAGES,
            tie_positions.get(key, 0),
            stable_key(key),
        )

    result = []
    for members in groups:
        canonical = min(members, key=representative_key)
        judgment = audited[canonical]
        kept_versions = {version_keys[key] for key in members if audited[key]["decision"] == "keep"}
        eligibility_conflicts = []
        version_exclusions = []
        if kept_versions:
            for key in members:
                row = audited[key]
                if row["decision"] != "exclude":
                    continue
                if (version_keys[key] not in kept_versions and not independent_relevance_exclusion(row, criteria)
                        and row["excluded_by"] and all(criteria[rule]["scope"] == "version" for rule in row["excluded_by"])):
                    version_exclusions.append(key)
                else:
                    eligibility_conflicts.append(key)
        conflict = bool(eligibility_conflicts)
        decision = "review" if conflict else judgment["decision"]
        result.append({
            "canonical_key": canonical,
            "member_keys": members,
            "decision": decision,
            "relevance": judgment["relevance"],
            "priority_score": judgment["priority_score"],
            "reason": "Linked records have conflicting study or same-version eligibility evidence." if conflict else judgment["reason"],
            "needs_identity_or_decision_review": conflict,
            "eligibility_conflict_keys": eligibility_conflicts,
            "version_exclusion_keys": version_exclusions,
        })
    result.sort(key=lambda group: (
        DECISIONS.index(group["decision"]),
        RELEVANCE.index(group["relevance"]),
        -group["priority_score"],
        tie_positions.get(group["canonical_key"], 0),
        stable_key(group["canonical_key"]),
    ))
    return result


def assemble(inventory, annotations, source_root=None, allow_partial=False, include_ties=False):
    require(isinstance(inventory, dict) and isinstance(annotations, dict), "expected two JSON objects")
    records = {row["key"]: row for row in inventory["records"]}
    require(len(records) == len(inventory["records"]), "duplicate worklist keys")
    if "case_id" in annotations:
        expected = inventory["case_id"]
        supplied = annotations["case_id"]
        require(type(supplied) is type(expected) and supplied == expected, "assessment belongs to a different case")
    criteria = validate_criteria(annotations.get("criteria"))
    bindings = candidate_sources(records, annotations.get("source_bindings", {}))
    include_indirect = annotations.get("include_indirect", False)
    require(type(include_indirect) is bool, "include_indirect must be true or false")
    metric = annotations.get("rank_metric")
    observations = {}
    if metric is not None:
        scales, cutoff_op, threshold = metric_settings(metric)
    items = annotations.get("assessments")
    require(isinstance(items, list), "assessments must be an array")
    audited = {}
    for raw in items:
        require(isinstance(raw, dict), "assessment must be an object")
        key = raw.get("key")
        require(isinstance(key, str) and key in records, f"unknown worklist key: {key!r}")
        require(key not in audited, f"duplicate assessment: {key}")
        audited[key] = assess_record(raw, records, criteria, include_indirect, source_root, bindings)
        if metric is not None and audited[key]["decision"] == "keep" and "measurement" in raw:
            try:
                value, proofs = measure(raw["measurement"], key, records, source_root, bindings, metric, scales)
            except (ValueError, OSError) as exc:
                audited[key]["measurement_issue"] = str(exc)
            else:
                observations[key] = value
                audited[key]["measurement"] = {"value": str(value), "evidence": proofs}
    missing = [key for key in records if key not in audited]
    require(allow_partial or not missing, f"missing assessments: {', '.join(missing)}")
    for key in missing:
        audited[key] = {
            "key": key, "decision": "unassessed", "relevance": "undetermined",
            "reason": "Assessment incomplete.", "checks": {}, "priority_score": 0,
            "relevance_evidence": [], "excluded_by": [], "unresolved_required": [], "uncertainties": [],
        }

    tie_order = annotations.get("tie_break_order")
    tie_basis = text_field(annotations, "tie_break_basis")
    tie_positions = {}
    if tie_order is not None:
        require(isinstance(tie_order, list) and all(isinstance(key, str) for key in tie_order)
                and len(tie_order) == len(records) and set(tie_order) == records.keys() and tie_basis,
                "tie_break_order must list all worklist keys once with a tie_break_basis")
        tie_positions = {key: index for index, key in enumerate(tie_order)}
    groups, connections, version_keys = reconcile(records, annotations.get("relations", []), source_root, bindings)
    ordered = choose_groups(records, audited, groups, version_keys, criteria, tie_positions)
    requested_k = inventory["top_k"]
    retained = [group for group in ordered if group["decision"] == "keep"]
    metric_review = []
    if metric is not None:
        positions = tie_positions or {key: index for index, key in enumerate(records)}
        ordered, scores = order_by_metric(ordered, observations, version_keys, metric, cutoff_op, threshold, positions)
        metric_review = [group["canonical_key"] for group in retained if group["rank_metric"]["status"] == "review"]
        retained = ordered[:len(scores)]

    def tie_score(group):
        if metric is not None:
            return scores[group["canonical_key"]]
        return group["relevance"], group["priority_score"]

    cutoff = None
    if 0 < requested_k < len(retained):
        cutoff = tie_score(retained[requested_k - 1])
    first_positions = {}
    for rank, group in enumerate(retained, start=1):
        score = tie_score(group)
        group["rank"] = rank
        group["selected"] = rank <= requested_k or (include_ties and cutoff == score)
        if metric is not None:
            group["rank_metric"]["shared_rank"] = first_positions.setdefault(score, rank)

    group_by_record = {key: group for group in ordered for key in group["member_keys"]}
    identity_review_keys = {
        group_by_record[key]["canonical_key"] for key, row in records.items() if row.get("identity_conflict")
    }
    for connection in connections:
        if connection["kind"] == "possible":
            canonical_keys = {group_by_record[key]["canonical_key"] for key in connection["members"]}
            if len(canonical_keys) > 1:
                identity_review_keys.update(canonical_keys)
    ledger = []
    for key, row in records.items():
        group = group_by_record[key]
        ledger.append({
            **{field: row[field] for field in (
                "key", "record_id", "location", "title", "doi", "stage", "metadata", "metadata_warnings"
            )},
            **audited[key],
            "canonical_key": group["canonical_key"],
            "group_decision": group["decision"],
        })

    source_issues = annotations.get("source_issues", [])
    require(isinstance(source_issues, list) and all(isinstance(issue, dict) for issue in source_issues), "invalid source_issues")
    return {
        "case_id": inventory["case_id"],
        "status": "partial" if missing or source_issues or metric_review else ("complete" if records else "empty"),
        "coverage": {
            "input_records": len(records),
            "assessed_records": len(records) - len(missing),
            "distinct_groups": len(ordered),
            "scope": "provided candidate snapshot",
            "source_issues": source_issues,
        },
        "method": {
            "criteria": list(criteria.values()),
            "query_context": inventory.get("query_context", {}),
            "query_runs": audit_queries(annotations.get("query_runs", []), records),
            "include_indirect": include_indirect,
            "requested_top_k": requested_k,
            "include_boundary_ties": include_ties,
            "tie_at_boundary": cutoff is not None and tie_score(retained[requested_k]) == cutoff,
            "order": (["eligibility", metric["label"], tie_basis if tie_positions else "original occurrence order"]
                      if metric is not None else ["decision", "relevance", "weighted confirmed priority",
                                                  tie_basis if tie_positions else "stable record identifier"]),
            **({"rank_metric": metric} if metric is not None else {}),
        },
        "selected_keys": [group["canonical_key"] for group in retained if group["selected"]],
        "groups": ordered,
        "review_keys": [group["canonical_key"] for group in ordered if group["decision"] == "review"],
        "identity_review_keys": sorted(identity_review_keys),
        **({"metric_review_keys": metric_review} if metric is not None else {}),
        "unassessed_keys": missing,
        "relations": connections,
        "ledger": ledger,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    prepare = commands.add_parser("prepare", help="inventory candidate records")
    prepare.add_argument("--case", type=Path, required=True)
    prepare.add_argument("--records-file", type=Path)
    prepare.add_argument("--records-pointer")
    prepare.add_argument("--source-label", help="original input path to display in provenance")
    prepare.add_argument("--top-k", type=int)
    prepare.add_argument("--out", type=Path, required=True)

    rank = commands.add_parser("rank", help="verify assessments and produce an auditable ranking")
    rank.add_argument("--inventory", type=Path, required=True)
    rank.add_argument("--assessments", type=Path, required=True)
    rank.add_argument("--source-root", type=Path)
    rank.add_argument("--allow-partial", action="store_true")
    rank.add_argument("--include-ties", action="store_true")
    rank.add_argument("--out", type=Path, required=True)

    args = parser.parse_args()
    try:
        if args.command == "prepare":
            case = read_json(args.case)
            source_path = args.records_file or args.case
            source = read_json(source_path) if args.records_file else case
            result = make_inventory(case, source, args.source_label or source_path.name, args.records_pointer, args.top_k)
        else:
            root = args.source_root.resolve() if args.source_root else None
            result = assemble(
                read_json(args.inventory), read_json(args.assessments), root,
                args.allow_partial, args.include_ties,
            )
        write_json(args.out, result)
    except (KeyError, ValueError, TypeError, OSError) as exc:
        parser.exit(2, f"screening: {exc}\n")


if __name__ == "__main__":
    main()
