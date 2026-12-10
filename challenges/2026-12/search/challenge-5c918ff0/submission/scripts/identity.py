"""Conservative edition identity, provenance-preserving merge and coverage."""

import hashlib
import json
import re
from collections import defaultdict
from difflib import SequenceMatcher
from itertools import combinations

from sources import CORE_FIELDS, IDENTIFIERS, adapt_source, doi, pmcid, pmid, search_key, value_at


# Self-carried local identifiers saved by sources.map_row as aliases. Their
# pointer (/doc_id, /record_id, ...) is their namespace: a bare number from a
# local collection is not the same claim as a PMID, even when the digits match.
LOCAL_ID_KEYS = ("record_id", "doc_id", "paper_id", "work_id", "uid")


def id_values(row, field):
    return {item["value"] for item in row["observations"].get(field, []) if item["state"] == "present"}


def edition(row):
    value = value_at(row, "type", [])
    types = {search_key(item) for item in (value if isinstance(value, list) else [value])}
    if types & {"retraction of publication", "retraction notice", "retraction"}:
        return "retraction_notice"
    if types & {"published erratum", "erratum", "corrigendum", "correction", "correction notice"}:
        return "correction_notice"
    if "preprint" in types or search_key(value_at(row, "subtype")) == "preprint":
        return "preprint"
    if "posted content" in types:
        return "posted_content"
    if types & {"journal article", "research article", "review article", "scholarlyarticle",
                "retracted publication", "proceedings article", "book chapter"}:
        return "publication"
    return None


def conflicts(rows):
    keys = [field for field in IDENTIFIERS[:3] if len(set().union(*(id_values(row, field) for row in rows))) > 1]
    kinds = {kind for row in rows if (kind := edition(row))}
    if len(kinds) > 1 and kinds != {"preprint", "posted_content"}:
        keys.append("edition_type")
    return keys


class Groups:
    def __init__(self, rows):
        self.rows = {row["id"]: row for row in rows}
        self.owner = {key: key for key in self.rows}
        self.members = {key: [key] for key in self.rows}
        self.joins = []
        self.review = []

    def propose(self, keys, basis, evidence):
        roots = sorted({self.owner[key] for key in keys})
        if len(roots) < 2:
            return
        members = sorted(key for root in roots for key in self.members[root])
        blocked = conflicts([self.rows[key] for key in members])
        claim = {"basis": basis, "evidence": evidence, "witnesses": sorted(keys), "members": members}
        if blocked:
            self.review.append(claim | {"reason": "incompatible_identity", "conflicts": blocked})
            return
        root = roots[0]
        for alias in roots[1:]:
            del self.members[alias]
        for member in members:
            self.owner[member] = root
        self.members[root] = members
        self.joins.append(claim)


def title_signature(row):
    return search_key(value_at(row, "title"))


def informative(title):
    return (len(title) >= 18 and len(title.split()) >= 3) or len(re.findall(r"[\u3400-\u9fff]", title)) >= 8


def correlate(rows, allow_title_match):
    groups = Groups(rows)
    secondary = []
    for field in IDENTIFIERS:
        by_id = defaultdict(list)
        for row in rows:
            for key in id_values(row, field):
                by_id[key].append(row["id"])
        for key, witnesses in sorted(by_id.items()):
            if field == "doi":
                groups.propose(witnesses, "exact_identifier", {"field": field, "value": key})
            elif len({groups.owner[item] for item in witnesses}) > 1:
                secondary.append({"field": field, "value": key, "witnesses": sorted(witnesses)})

    # Review competing secondary links together before either assigns an ambiguous bridge.
    by_root = defaultdict(set)
    for index, claim in enumerate(secondary):
        for witness in claim["witnesses"]:
            by_root[groups.owner[witness]].add(index)
    processed = set()
    for index in range(len(secondary)):
        if index in processed:
            continue
        component, queue = set(), [index]
        while queue:
            current = queue.pop()
            if current in component:
                continue
            component.add(current)
            for witness in secondary[current]["witnesses"]:
                queue.extend(by_root[groups.owner[witness]] - component)
        processed.update(component)
        evidence = [secondary[item] for item in sorted(component)]
        witnesses = sorted({witness for claim in evidence for witness in claim["witnesses"]})
        groups.propose(witnesses, "linked_secondary_identifiers", {"links": evidence})

    by_title = defaultdict(list)
    by_author = defaultdict(list)
    for row in rows:
        title, year = title_signature(row), value_at(row, "year")
        family = search_key(value_at(row, "first_author_family"))
        if informative(title):
            by_title[title].append(row)
            if family and year:
                for close_year in (year, year + 1):
                    by_author[(family, close_year)].append(row)

    if allow_title_match:
        for title, items in sorted(by_title.items()):
            # Treat the whole exact-title bucket as a possible ambiguity before assigning a weak match.
            keys = {(value_at(row, "year"), search_key(value_at(row, "first_author_family"))) for row in items}
            if len(keys) != 1 or len({row["source"] for row in items}) < 2:
                continue
            year, family = next(iter(keys))
            if year and family:
                groups.propose([row["id"] for row in items], "exact_title_first_family_year",
                               {"title_key": title, "first_family_key": family, "year": year})

    reviewed = set()

    def review(left, right, reason, similarity):
        pair = tuple(sorted((left["id"], right["id"])))
        if pair in reviewed or groups.owner[pair[0]] == groups.owner[pair[1]]:
            return
        reviewed.add(pair)
        groups.review.append({"reason": reason, "witnesses": list(pair), "similarity": round(similarity, 4),
                              "conflicts": conflicts([left, right])})

    for items in by_title.values():
        for left, right in combinations(items, 2):
            review(left, right, "same_title_review", 1.0)
    for items in by_author.values():
        for left, right in combinations(items, 2):
            if left["source"] == right["source"]:
                continue
            first, second = sorted((title_signature(left), title_signature(right)))
            ratio = SequenceMatcher(a=first, b=second, autojunk=False).ratio()
            if ratio >= 0.9:
                review(left, right, "similar_title_same_first_family_near_year", ratio)
    return groups


def preferred_id(rows):
    for field in IDENTIFIERS:
        values = set().union(*(id_values(row, field) for row in rows))
        if len(values) == 1:
            return f"{field}:{next(iter(values))}"
    aliases = {alias["value"] for row in rows for alias in row["aliases"]}
    if len(aliases) == 1:
        return f"local:{next(iter(aliases))}"
    return "local:" + compact_id([row["id"] for row in rows])


def compact_id(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def signature(field, value):
    if field in {"title", "venue", "venue_abbreviation", "first_author_family"}:
        return search_key(value)
    if field == "authors":
        return tuple(search_key(person) for person in value)
    if field == "type":
        return tuple(sorted({search_key(item) for item in (value if isinstance(value, list) else [value])}))
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def precedence(field, row, priorities):
    default = ("publisher", "crossref", "europe_pmc")
    if field in IDENTIFIERS:
        default = ("crossref", "publisher", "europe_pmc") if field == "doi" else ("europe_pmc", "publisher", "crossref")
    if field in {"abstract", "access_status", "full_text_links"}:
        default = ("publisher", "europe_pmc", "crossref")
    order = priorities.get(field, priorities.get("*", default))
    source = row["source"]
    family = row["adapter"]
    rank = next((index for index, name in enumerate(order)
                 if name == source or (family != "generic" and adapt_source(name) == family)), len(order))
    return rank, row["id"]


def pointer(row, observation):
    return {"occurrence": row["id"], "batch": row["batch"], "source": row["source"],
            "file": row["file"], "locator": row["locator"], **observation}


def merge_fields(rows, priorities):
    values = {}
    field_set = set(CORE_FIELDS) | {field for row in rows for field in row["observations"]}
    for field in sorted(field_set):
        ordered = sorted(rows, key=lambda row: precedence(field, row, priorities))
        observations = [pointer(row, item) for row in ordered for item in row["observations"].get(field, [])]
        present = [item for item in observations if item["state"] == "present"]
        signatures = {signature(field, item["value"]) for item in present}
        differing = len(signatures) > 1
        if field in {"citation_count", "indexed_date"} and present:
            values[field] = {"state": "source_specific", "observations": observations,
                             "reason": "Providers measured or indexed this record separately."}
        elif field in IDENTIFIERS[:3] and differing:
            values[field] = {"state": "conflict", "observations": observations,
                             "reason": "Incompatible identifier claims require review."}
        elif present:
            values[field] = {"state": "present", "value": present[0]["value"], "selected": present[0],
                             "observations": observations, "has_alternatives": differing,
                             "rule": "case_field_priority" if field in priorities or "*" in priorities else "field_priority"}
        else:
            state = next((key for key in ("unknown", "invalid", "empty") if any(item["state"] == key for item in observations)),
                         "missing")
            values[field] = {"state": state, "observations": observations}
    return values


def merge(rows, priorities, allow_title_match=True):
    candidates = [row for row in rows if not row["issues"]]
    groups = correlate(candidates, allow_title_match)
    proposals = {}
    choices = defaultdict(list)
    for root, members in groups.members.items():
        key = preferred_id([groups.rows[item] for item in members])
        choices[key].append(root)
        proposals[root] = key
    membership = {}
    works = []
    for root, members in sorted(groups.members.items()):
        key = proposals[root]
        if len(choices[key]) > 1:
            key += "@" + compact_id(members)
        items = [groups.rows[item] for item in members]
        fields = merge_fields(items, priorities)
        works.append({"id": key, "members": members, "sources": sorted({row["source"] for row in items}),
                      "fields": fields, "edition_types": sorted({kind for row in items if (kind := edition(row))}),
                      "identity_conflicts": conflicts(items)})
        membership.update({member: key for member in members})
    for join in groups.joins:
        join["work"] = membership[join["members"][0]]
    return works, membership, groups.joins, groups.review


def id_tokens(value):
    if isinstance(value, dict):
        parts = {key: value[key] for key in ("doi", "pmid", "pmcid", "id", *LOCAL_ID_KEYS)
                 if value.get(key) is not None}
        if value.get("source") and "id" in parts:
            parts["id"] = f"{str(value['source']).upper()}:{parts['id']}"
        tokens = set()
        for key, item in parts.items():
            if key in LOCAL_ID_KEYS:
                # Keep the local namespace; never reduce an explicit doc_id to
                # a bare number that could compete with an observed PMID.
                tokens.update(id_tokens(f"local:{item}"), id_tokens(f"{key}:{item}"))
            else:
                tokens.update(id_tokens(f"{key}:{item}" if key in IDENTIFIERS else item))
        return tokens
    if not isinstance(value, (str, int)):
        return set()
    raw = str(value).strip()
    result = {raw} if raw else set()
    if key := doi(raw):
        result.add(f"doi:{key}")
    if raw.casefold().startswith(("pmid:", "https://pubmed.ncbi.nlm.nih.gov/")) and (key := pmid(raw)):
        result.add(f"pmid:{key}")
    if key := pmcid(raw):
        result.add(f"pmcid:{key}")
    return result


def bare_pmid(value):
    """A scalar identifier with no DOI or provider prefix that reads as a PMID."""
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return None
    key = pmid(value)
    return key if key == str(value).strip() else None


class Resolver:
    def __init__(self, rows, membership):
        self.by_key = defaultdict(set)
        self.identifiers = defaultdict(lambda: defaultdict(set))
        # Bare PMIDs are evidence-bound, not keys in by_key: they must never
        # become peers of explicit local identifiers or typed source+id tokens.
        self.pmid_evidence = defaultdict(set)
        for row in rows:
            if row["id"] not in membership:
                continue
            work = membership[row["id"]]
            keys = {work, row["id"]}
            for alias in row["aliases"]:
                value = str(alias["value"]).strip()
                keys.add(value)  # v1.2: previously resolved raw aliases stay resolvable
                namespace = str(alias.get("pointer", "")).lstrip("/")
                if namespace in LOCAL_ID_KEYS:
                    keys.add(f"local:{value}")
                    keys.add(f"{namespace}:{value}")
            observed = {field: id_values(row, field) for field in IDENTIFIERS}
            for field, values in observed.items():
                for value in values:
                    keys.add(f"{field}:{value}")
                    self.identifiers[work][field].add(value)
                    if field in {"doi", "pmcid", "europe_pmc_id"}:
                        keys.add(value)
            # Only a saved MED record (source + id) and its observed PMID claim
            # can justify reading an otherwise bare number as a PMID.
            for value in observed["pmid"]:
                if f"MED:{value}" in observed["europe_pmc_id"]:
                    self.pmid_evidence[value].add(work)
            for key in keys:
                self.by_key[key].add(work)

    def resolve(self, value):
        tokens = id_tokens(value)
        if isinstance(value, dict):
            tokens = {token for token in tokens if not token.startswith("local:")}
            for field in LOCAL_ID_KEYS:
                raw = value.get(field)
                if not isinstance(raw, (str, int)):
                    continue
                if not self.by_key.get(f"{field}:{raw}"):
                    # Check fallback for each asserted field, so a matched DOI
                    # cannot suppress a conflicting local alias in the same ID.
                    tokens.add(f"local:{raw}")
                    if field == "work_id":
                        tokens.update(id_tokens(raw))
        candidates = sorted({work for token in tokens for work in self.by_key.get(token, ())})
        if not candidates and (key := bare_pmid(value)) is not None:
            # Fallback only after a direct match is absent; several MED records
            # claiming the same PMID remain an explicit ambiguity.
            candidates = sorted(self.pmid_evidence.get(key, ()))
        state = "resolved" if len(candidates) == 1 else "ambiguous" if candidates else "unmatched"
        if state == "resolved" and isinstance(value, dict):
            known = self.identifiers[candidates[0]]
            for field, normalize in (("doi", doi), ("pmid", pmid), ("pmcid", pmcid)):
                key = normalize(value.get(field))
                if key and known[field] and key not in known[field]:
                    state = "conflicting_identifiers"
                    break
        return {"input": value, "work": candidates[0] if state == "resolved" else None,
                "state": state, "candidates": candidates}


def coverage(batches, rows, works, membership):
    summaries = {}
    by_batch = defaultdict(list)
    for row in rows:
        by_batch[row["batch"]].append(row)
    for batch in batches:
        family = summaries.setdefault(batch["source"], {"batches": [], "states": {}, "row_count": 0,
                                                         "works": set(), "fields_present_on_rows": dict.fromkeys(CORE_FIELDS, 0)})
        keys = {membership[row["id"]] for row in by_batch[batch["id"]] if row["id"] in membership}
        family["batches"].append(batch["id"])
        family["states"][batch["id"]] = batch["state"]
        family["row_count"] += len(by_batch[batch["id"]])
        family["works"].update(keys)
        for field in CORE_FIELDS:
            family["fields_present_on_rows"][field] += sum(value_at(row, field) is not None for row in by_batch[batch["id"]])
    sources_by_work = defaultdict(set)
    for source, family in summaries.items():
        for work_id in family["works"]:
            sources_by_work[work_id].add(source)
    overlaps = [{"sources": [a, b], "shared_works": len(summaries[a]["works"] & summaries[b]["works"])}
                for a, b in combinations(sorted(summaries), 2)]
    for source, family in summaries.items():
        family["works"] = sorted(family["works"])
        family["exclusive_in_inputs"] = sorted(work_id for work_id in family["works"]
                                              if len(sources_by_work[work_id]) == 1)
    return {"raw_occurrences": len(rows), "assigned_occurrences": len(membership), "unique_editions": len(works),
            "collapsed_occurrences": len(membership) - len(works), "per_source": summaries, "overlaps": overlaps,
            "per_field_in_union": {field: {"present": sum(work["fields"][field]["state"] == "present" for work in works),
                                           "total_editions": len(works)} for field in CORE_FIELDS},
            "scope": "supplied_responses_only"}
