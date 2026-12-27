"""Freeze work identity and resolve retrieved rows against the frozen set."""

from collections import defaultdict
from difflib import SequenceMatcher

from evidence import fingerprint, normalized


def bib_key(row):
    author = row["first_author"]
    if author.count(",") == 1:
        family, given = author.split(",")
        author = f"{given} {family}"
    title, author, year = normalized(row["title"]), normalized(author), row["year"]
    return (title, author, year) if len(title) >= 12 and author and year else None


def different_versions(left, right):
    values = {left["version"], right["version"]}
    return "published" in values and bool(values & {"preprint", "posted"})


def identity_keys(row):
    keys = [("id", namespace, value) for namespace, value in row["ids"].items()]
    if key := bib_key(row):
        keys.append(("bib", *key))
    return keys


def conflicts(left, right):
    return sorted(key for key in left.keys() & right.keys() if left[key] != right[key])


def shares_id(left, right):
    return any(left[key] == right[key] for key in left.keys() & right.keys())


def identifier_conflict(row):
    return any(problem.startswith("conflicting_") for problem in row["problems"])


def evidence_locations(row):
    return list(dict.fromkeys(filter(None, [row["locator"], row["origin_locator"]])))


def cluster(rows, doi_only=False):
    """Form components before merging so a bridge cannot hide conflicting IDs."""
    parents = list(range(len(rows)))
    index = {}

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    bibliographic = defaultdict(list)
    for position, row in enumerate(rows):
        for key in identity_keys(row):
            if doi_only and key[:2] != ("id", "doi"):
                continue
            if key[0] == "bib":
                bibliographic[key].append(position)
                continue
            other = index.setdefault(key, position)
            parents[root(position)] = root(other)
    # A title tuple alone cannot bridge two distinct publication forms.
    # In a mixed bucket, leave untyped rows unassigned unless an ID tied them.
    for members in bibliographic.values():
        forms = {rows[i]["version"] for i in members}
        mixed = "published" in forms and bool(forms & {"preprint", "posted"})
        first = {}
        for position in members:
            form = rows[position]["version"] if mixed else "any"
            if form != "unknown":
                parents[root(position)] = root(first.setdefault(form, position))
    components = defaultdict(list)
    for position in range(len(rows)):
        components[root(position)].append(position)

    groups, ambiguous = [], []
    for component in components.values():
        ids = defaultdict(set)
        for i in component:
            for namespace, value in rows[i]["ids"].items():
                ids[namespace].add(value)
        conflicting = sorted(namespace for namespace, values in ids.items() if len(values) > 1)
        forms = {rows[i]["version"] for i in component}
        if "published" in forms and forms & {"preprint", "posted"}:
            conflicting.append("publication_version")
        if conflicting or any(identifier_conflict(rows[i]) for i in component):
            ambiguous.append({"locations": [rows[i]["locator"] for i in component], "namespaces": conflicting})
            groups.extend([[i] for i in component])
        else:
            groups.append(component)
    return sorted(groups, key=lambda members: members[0]), ambiguous


def link_ids(rows, links):
    """Join only independent one-to-one identity components, never search hits."""
    graph, locations = defaultdict(set), defaultdict(set)
    for link in links:
        keys = {(k,v) for k,v in link["ids"].items() if k in ("doi","pmid","pmcid")}
        if len(keys) < 2 or identifier_conflict(link):
            continue
        for key in keys:
            graph[key].update(keys)
            locations[key].add(link["locator"])
    resolved = {}
    for anchor in graph:
        if anchor in resolved:
            continue
        seen, stack, sources = set(), [anchor], set()
        while stack:
            key = stack.pop()
            if key not in seen:
                seen.add(key)
                stack.extend(graph[key]-seen)
                sources.update(locations[key])
        for key in seen:
            resolved[key] = seen, sources
    for row in rows:
        evidence, related = set(), set(row["ids"].items())
        for key in row["ids"].items():
            if key in resolved:
                related.update(resolved[key][0])
                evidence.update(resolved[key][1])
        if not evidence:
            continue
        row["id_sources"] = sorted(evidence)
        if len(dict(related)) != len(related) or identifier_conflict(row):
            row["uncertain_aliases"] = [list(t) for t in sorted(related-set(row["ids"].items()))]
        else:
            row["direct_ids"] = row["ids"].copy()
            row["ids"] = dict(sorted(related))


def freeze(spec, store):
    if spec.get("basis") not in {"provided", "review", "guideline", "expert", "prior_protocol", "other_independent"}:
        raise ValueError("reference.basis must identify an independent reference source")
    for field in ("version", "locator", "description"):
        if not isinstance(spec.get(field), str) or not spec[field].strip():
            raise ValueError(f"reference.{field} is required")
    if "pages" not in spec or not isinstance(spec["pages"], list):
        raise ValueError("reference.pages must be an explicit list")
    default = spec.get("default_eligibility", "pending")
    if default not in {"include", "exclude", "pending"}:
        raise ValueError("invalid default eligibility")
    rows, issues = store.pages(spec["pages"], "reference")
    maps = spec.get("identifier_map", [])
    if not isinstance(maps,list):
        raise ValueError("reference.identifier_map expects independent page descriptors")
    links, errors = store.pages(maps,"identifier_map")
    if {r["locator"] for r in links} & {r["locator"] for r in rows}:
        raise ValueError("An identity map must be independent of the reference records")
    link_ids(rows,links)
    issues.extend(errors)
    for row in rows:
        decision = row["eligibility"] or default
        if decision not in {"include", "exclude", "pending"}:
            issues.append({"location": row["locator"], "issue": "unknown eligibility decision"})
            decision = "pending"
        if decision == "exclude" and not row["reason"]:
            issues.append({"location": row["locator"], "issue": "exclusion needs a reason"})
            decision = "pending"
        row["eligibility"] = decision
        row["reason"] = row["reason"] or spec.get("default_reason", "")
        if decision == "include" and not row["reason"]:
            issues.append({"location": row["locator"], "issue": "inclusion rationale missing"})
    groups, ambiguous = cluster(rows)
    ambiguous_locations = {loc for group in ambiguous for loc in group["locations"]}
    refs, used = [], set()
    for members in groups:
        records = [rows[i] for i in members]
        first = records[0]
        ids = {key: value for row in records for key, value in row["ids"].items()}
        ref_id = first["record_id"] or f"R{members[0] + 1:04d}"
        if ref_id in used:
            issues.append({"location": first["locator"], "issue": f"reference ID reused: {ref_id}"})
            base = f"{ref_id}@{members[0] + 1}"
            ref_id = base
            while ref_id in used:
                ref_id += "_"
        used.add(ref_id)
        decisions = {row["eligibility"] for row in records}
        eligibility = next(iter(decisions)) if len(decisions) == 1 else "pending"
        if len(decisions) > 1:
            issues.append({"location": first["locator"], "issue": "duplicate reference rows disagree on eligibility"})
        matchable = bool(ids or any(bib_key(row) for row in records))
        if not matchable:
            issues.append({"location": first["locator"], "issue": "reference has limited identity metadata"})
        ref = {"ref_id": ref_id, "ids": ids, "title": next((row["title"] for row in records if row["title"]), ""),
               "eligibility": eligibility, "matchable": matchable,
               "identity_conflict": any(row["locator"] in ambiguous_locations for row in records),
               "members": records}
        refs.append(ref)
    payload = {"basis": spec["basis"], "version": spec["version"], "locator": spec["locator"],
               "description": spec["description"], "raw_rows": len(rows), "records": refs,
               "map_rows": [r["locator"] for r in links],
               "ambiguous_components": ambiguous, "issues": issues, "source_files": dict(store.files),
               "reference_spec_sha256": fingerprint(spec)}
    payload["sha256"] = fingerprint(payload)
    return payload


class Matcher:
    def __init__(self, refs, decisions=()):
        self.refs = {ref["ref_id"]: ref for ref in refs}
        self.index = defaultdict(set)
        self.title_index = defaultdict(set)
        self.author_year_index = defaultdict(set)
        self.decisions = defaultdict(list)
        self.uncertain = defaultdict(set)
        for decision in decisions:
            self.decisions[decision["location"]].append(decision)
        for ref in refs:
            ref_id = ref["ref_id"]
            for row in ref["members"]:
                for key, value in row.get("uncertain_aliases",[]):
                    self.uncertain[key,value].add(ref_id)
                for key in identity_keys(row):
                    self.index[key].add(ref_id)
                if title := normalized(row["title"]):
                    self.title_index[title].add(ref_id)
                if row["first_author"] and row["year"]:
                    self.author_year_index[normalized(row["first_author"]), row["year"]].add(ref_id)

    def _decision(self, row, ref_id):
        ref = self.refs[ref_id]
        decision = [item for item in self.decisions[row["locator"]] if item.get("ref_id") == ref_id]
        if len(decision) != 1:
            return None
        decision = decision[0]
        ref_locations = {loc for member in ref["members"] for loc in evidence_locations(member)}
        evidence = decision.get("evidence", [])
        if (decision.get("decision") in {"accept", "reject"} and decision.get("reason") and isinstance(evidence, list)
                and all(isinstance(loc, str) for loc in evidence)
                and ref_locations.intersection(evidence) and set(evidence_locations(row)).intersection(evidence)):
            return decision
        return None

    def evaluate(self, row):
        ids, bibliography, weak = set(), set(), set()
        for key in identity_keys(row):
            (ids if key[0] == "id" else bibliography).update(self.index[key])
        title = normalized(row["title"])
        if title:
            weak.update(self.title_index[title])
        author = normalized(row["first_author"])
        # Fuzzy suggestions are a fallback, not extra evidence against every
        # sibling in a same-author, same-year series with an exact anchor.
        if not (ids or bibliography or weak) and len(title) >= 20 and author and row["year"]:
            for ref_id in self.author_year_index[author, row["year"]]:
                if any(SequenceMatcher(None, title, normalized(member["title"]), autojunk=False).ratio() >= 0.90
                       for member in self.refs[ref_id]["members"]):
                    weak.add(ref_id)
        manual = {item.get("ref_id") for item in self.decisions[row["locator"]]} & self.refs.keys()
        uncertain = {ref_id for key in row["ids"].items() for ref_id in self.uncertain.get(key,())}
        matches = []
        for ref_id in sorted(ids | bibliography | weak | manual | uncertain):
            ref = self.refs[ref_id]
            overlap = sorted(namespace for namespace in row["ids"].keys() & ref["ids"].keys()
                             if row["ids"][namespace] == ref["ids"][namespace])
            incompatible = conflicts(row["ids"], ref["ids"])
            decision = self._decision(row, ref_id)
            alignment = {"ref_id": ref_id, "location": row["locator"], "source": row["source"],
                         "common_identifiers": overlap, "conflicting_identifiers": incompatible}
            if decision:
                alignment.update(state="hit" if decision["decision"] == "accept" else "rejected",
                                 method="adjudicated", decision=decision)
            elif any(different_versions(row, member) for member in ref["members"]):
                alignment.update(state="review", method="publication_version", retrieved_version=row["version"],
                                 reference_versions=sorted({member["version"] for member in ref["members"]}))
            elif incompatible or identifier_conflict(row) or (ref["identity_conflict"] and ref_id in ids | bibliography):
                alignment.update(state="review", method="identifier_conflict")
            elif ref_id in ids:
                direct = any(shares_id(row["ids"],r.get("direct_ids",r["ids"])) for r in ref["members"])
                alignment.update(state="hit",method="exact_identifier" if direct else "mapped_identifier")
                if not direct:
                    alignment["map_evidence"] = sorted({loc for r in ref["members"] for loc in r.get("id_sources",[])})
            elif ref_id in uncertain:
                alignment.update(state="review",method="ambiguous_identifier_map",
                                 map_evidence=sorted({loc for r in ref["members"] for loc in r.get("id_sources",[])}))
            elif ref_id in bibliography:
                alignment.update(state="hit", method="exact_title_first_author_year")
            elif ref_id in weak or ref_id in manual:
                alignment.update(state="review", method="bibliographic_review")
            matches.append(alignment)
        confirmed = [match for match in matches if match["state"] == "hit"]
        possible = [match for match in matches if match["ref_id"] in ids | bibliography and match["state"] == "review"
                    and not (match["method"] == "publication_version" and match["ref_id"] not in ids)]
        adjudicated = [match for match in confirmed if match["method"] == "adjudicated"]
        if len(confirmed) + len(possible) > 1:
            for match in confirmed:
                if len(adjudicated) != 1 or match is not adjudicated[0]:
                    match.update(state="review", method="ambiguous_work_identity")
        return matches
