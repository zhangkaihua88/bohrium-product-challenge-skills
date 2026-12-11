"""Freeze work identity and resolve retrieved rows against the frozen set."""

from collections import defaultdict
from difflib import SequenceMatcher

from evidence import fingerprint, normalized


def bib_key(row):
    title, name, year = normalized(row["title"]), row["first_author"], row["year"]
    if name.count(",") == 1:
        family, given = name.split(",")
        name = f"{given} {family}"
    author = normalized(name)
    return (title, author, year) if len(title) >= 12 and author and year else None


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


def malformed_identifier(row):
    return any(problem in {"unrecognized_doi", "unrecognized_pmid", "unrecognized_pmcid", "unrecognized_arxiv"}
               for problem in row["problems"])


def publication_form(row):
    kind = normalized(row["record_type"])
    if kind in {"preprint", "posted content", "working paper"}:
        return "preprint"
    if kind in {"journal article", "research article", "version of record", "published article"}:
        return "published"
    return None


def author_tokens(value):
    words = normalized(value).split()
    if len(words) < 2:
        return {tuple(words)} if words else set()
    # These keys only propose an identity review, never a confirmed alignment.
    return {(words[-1], words[0][0]), (words[0], words[-1][0]), tuple(words)}


def near_title(left, right):
    if not left or not right:
        return False
    shorter, longer = sorted((left, right), key=len)
    return (len(shorter) >= 22 and longer.startswith(shorter + " ")) or (
        SequenceMatcher(None, left, right, autojunk=False).ratio() >= 0.90)


def doi_review_key(doi):
    # A punctuation variant is a review hint. Literal DOI suffixes remain distinct.
    stem = doi.rstrip(".,;:")
    for closing, opening in ((")", "("), ("]", "["), ("}", "{")):
        if stem.endswith(closing) and stem.count(closing) > stem.count(opening):
            stem = stem[:-1]
    return stem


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

    for position, row in enumerate(rows):
        for key in identity_keys(row):
            if doi_only and key[:2] != ("id", "doi"):
                continue
            other = index.setdefault(key, position)
            parents[root(position)] = root(other)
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
        guarded = [i for i in component if malformed_identifier(rows[i]) or publication_form(rows[i])]
        unsupported = []
        for i in guarded:
            others = [rows[j] for j in component if j != i and not shares_id(rows[i]["ids"], rows[j]["ids"])]
            if others and malformed_identifier(rows[i]):
                unsupported.append("malformed_identifier_bridge")
            if publication_form(rows[i]) and any(publication_form(row) and publication_form(row) != publication_form(rows[i]) for row in others):
                unsupported.append("publication_form_bridge")
        if conflicting or unsupported or any(identifier_conflict(rows[i]) for i in component):
            ambiguous.append({"locations": [rows[i]["locator"] for i in component], "namespaces": conflicting,
                              "issues": sorted(set(unsupported))})
            groups.extend([[i] for i in component])
        else:
            groups.append(component)
    return sorted(groups, key=lambda members: members[0]), ambiguous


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
    material_status = ("partial" if rows else "unavailable") if issues or not spec["pages"] else "complete"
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
               "description": spec["description"], "raw_rows": len(rows), "material_status": material_status, "records": refs,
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
        self.doi_review = defaultdict(set)
        self.decisions = defaultdict(list)
        for decision in decisions:
            self.decisions[decision["location"]].append(decision)
        for ref in refs:
            ref_id = ref["ref_id"]
            if doi := ref["ids"].get("doi"):
                self.doi_review[doi_review_key(doi)].add(ref_id)
            for row in ref["members"]:
                for key in identity_keys(row):
                    self.index[key].add(ref_id)
                if title := normalized(row["title"]):
                    self.title_index[title].add(ref_id)
                if row["year"]:
                    for author in author_tokens(row["first_author"]):
                        self.author_year_index[author, row["year"]].add(ref_id)

    def _decision(self, row, ref_id):
        ref = self.refs[ref_id]
        decision = [item for item in self.decisions[row["locator"]] if item.get("ref_id") == ref_id]
        if len(decision) != 1:
            return None
        decision = decision[0]
        ref_locations = {member["locator"] for member in ref["members"]} - {row["locator"]}
        evidence = decision.get("evidence", [])
        if (decision.get("decision") in {"accept", "reject"} and decision.get("reason") and isinstance(evidence, list)
                and all(isinstance(loc, str) for loc in evidence)
                and row["locator"] in evidence and ref_locations.intersection(evidence)):
            return decision
        return None

    def evaluate(self, row):
        ids, bibliography, weak = set(), set(), set()
        for key in identity_keys(row):
            (ids if key[0] == "id" else bibliography).update(self.index[key])
        doi = row["ids"].get("doi", "")
        punctuation = self.doi_review.get(doi_review_key(doi), set()) - ids if doi else set()
        title = normalized(row["title"])
        if title:
            weak.update(self.title_index[title])
        if len(title) >= 20 and row["year"]:
            possible = set().union(*(self.author_year_index[author, row["year"]] for author in author_tokens(row["first_author"])))
            for ref_id in possible:
                if any(near_title(title, normalized(member["title"])) for member in self.refs[ref_id]["members"]):
                    weak.add(ref_id)
        manual = {item.get("ref_id") for item in self.decisions[row["locator"]]} & self.refs.keys()
        matches = []
        for ref_id in sorted(ids | bibliography | weak | manual | punctuation):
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
            elif ref_id in punctuation and incompatible == ["doi"]:
                alignment.update(state="review", method="doi_punctuation_review")
            elif incompatible or identifier_conflict(row) or (ref["identity_conflict"] and ref_id in ids | bibliography):
                alignment.update(state="review", method="identifier_conflict")
            elif ref_id in ids:
                alignment.update(state="hit", method="exact_identifier")
            elif ref_id in bibliography:
                members = ref["members"]
                if malformed_identifier(row) or any(malformed_identifier(member) for member in members):
                    alignment.update(state="review", method="identifier_anomaly")
                elif publication_form(row) and any(publication_form(member) and publication_form(member) != publication_form(row) for member in members):
                    alignment.update(state="review", method="publication_version_review")
                else:
                    alignment.update(state="hit", method="exact_title_first_author_year")
            elif ref_id in weak or ref_id in manual:
                alignment.update(state="review", method="bibliographic_review")
            matches.append(alignment)
        confirmed = [match for match in matches if match["state"] == "hit"]
        possible = [match for match in matches if match["ref_id"] in ids | bibliography and match["state"] == "review"]
        adjudicated = [match for match in confirmed if match["method"] == "adjudicated"]
        if len(confirmed) + len(possible) > 1:
            for match in confirmed:
                if len(adjudicated) != 1 or match is not adjudicated[0]:
                    match.update(state="review", method="ambiguous_work_identity")
        return matches
