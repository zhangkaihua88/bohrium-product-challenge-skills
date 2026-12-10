"""Read retained bibliographic evidence without requesting remote records."""

import csv
import hashlib
import json
import re
import unicodedata
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

UTC = timezone.utc
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
DOI = re.compile(r"10\.\d{4,9}/[^\s<>]+", re.I)
ARXIV = re.compile(r"(\d{4}\.\d{4,5}|[a-z.-]+/\d{7})(v\d+)?", re.I)
VERSION_RELATIONS = {
    "is-preprint-of", "has-preprint", "is-version-of", "has-version",
    "is-new-version-of", "is-previous-version-of",
}
NOTICE_TYPES = {
    "retraction": "retraction", "withdrawal": "withdrawal",
    "correction": "correction", "corrigendum": "correction", "erratum": "correction",
    "expression-of-concern": "expression_of_concern",
}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def zone(name):
    if name in (None, "", "UTC", "Z"):
        return UTC
    if re.fullmatch(r"[+-]\d{2}:\d{2}", name):
        sign = -1 if name[0] == "-" else 1
        return timezone(sign * timedelta(hours=int(name[1:3]), minutes=int(name[4:])))
    return ZoneInfo(name)


def localize(value, tz):
    first = value.replace(tzinfo=tz, fold=0)
    second = value.replace(tzinfo=tz, fold=1)
    if first.utcoffset() != second.utcoffset():
        raise ValueError("ambiguous or nonexistent local time; supply an explicit offset")
    return first.astimezone(UTC)


def point(value, tz=UTC):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing timestamp")
    parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    return localize(parsed, tz) if parsed.tzinfo is None else parsed.astimezone(UTC)


def iso(value):
    return value.isoformat().replace("+00:00", "Z") if value is not None else None


def time_range(value, tz):
    start = point(value, tz)
    value = value.strip()
    if DAY.fullmatch(value):
        next_day = date.fromisoformat(value) + timedelta(days=1)
        return start, localize(datetime.combine(next_day, time()), tz), "day"
    return start, start, "timestamp"


def publication_range(value, tz):
    if isinstance(value, str):
        value = value.strip()
        if re.fullmatch(r"\d{4}", value) and int(value) < 9999:
            return point(value + "-01-01", tz), point(str(int(value) + 1) + "-01-01", tz)
        if re.fullmatch(r"\d{4}-\d{2}", value):
            year, month = map(int, value.split("-"))
            next_month = date(year + (month == 12), month % 12 + 1, 1)
            return point(value + "-01", tz), point(next_month.isoformat(), tz)
        start, end, _ = time_range(value, tz)
        return start, end
    raise ValueError("publish date unavailable")


def text_key(text):
    normalized = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return " ".join(re.findall(r"[^\W_]+", normalized, re.UNICODE))


def values(value):
    if value is None or value == "":
        return []
    return value if isinstance(value, list) else [value]


def first(*items):
    return next((value for value in items if value not in (None, "", [], {})), None)


def doi_key(value):
    raw = str(value or "").strip()
    if re.match(r"^https?://(?:dx\.)?doi\.org/", raw, re.I):
        raw = urlsplit(raw).path.lstrip("/")
    raw = re.sub(r"^doi:\s*", "", unquote(raw), flags=re.I)
    return "doi:" + raw.casefold() if DOI.fullmatch(raw) else None


def arxiv_keys(value):
    raw = str(value or "").strip()
    raw = re.sub(r"^(?:https?://(?:www\.)?arxiv\.org/(?:abs|pdf)/|arxiv:\s*|doi:10\.48550/arxiv\.)", "", raw, flags=re.I)
    raw = re.sub(r"\.pdf$", "", raw, flags=re.I)
    match = ARXIV.fullmatch(raw)
    if match:
        return "arxiv:" + match[1].lower(), int(match[2][1:]) if match[2] else None
    return None, None


def identifier(value, kind=None):
    raw = str(value or "").strip()
    kind = str(kind or "").lower()
    if kind == "doi" or doi_key(raw):
        return doi_key(raw)
    if kind == "pmid" or raw.lower().startswith("pmid:"):
        number = raw.split(":")[-1].strip()
        return "pmid:" + number if number.isdigit() else None
    if kind == "pmcid" or raw.upper().startswith("PMC"):
        number = raw.upper().removeprefix("PMCID:").removeprefix("PMC").strip()
        return "pmcid:PMC" + number if number.isdigit() else None
    return arxiv_keys(raw)[0] if kind == "arxiv" or raw.lower().startswith("arxiv:") else None


def date_parts(value):
    if isinstance(value, dict):
        parts = (value.get("date-parts") or [[]])[0]
        if parts and len(parts) <= 3 and all(isinstance(piece, int) for piece in parts):
            return "-".join(str(piece).zfill(4 if index == 0 else 2) for index, piece in enumerate(parts))
        return None
    return value if isinstance(value, str) else None


def authors_from(raw):
    names = []
    listed = first(raw.get("authors"), raw.get("author"), (raw.get("authorList") or {}).get("author"))
    for author in values(listed):
        if isinstance(author, dict):
            name = first(author.get("fullName"), author.get("name"), " ".join(filter(None, [
                first(author.get("given"), author.get("firstName")), first(author.get("family"), author.get("lastName")),
            ])))
        else:
            name = str(author).strip()
        if name:
            names.append(name)
    return names or values(raw.get("authorString"))


def relations_from(raw, locator):
    items = []
    for kind, targets in (raw.get("relation") or {}).items():
        for index, target in enumerate(values(targets)):
            if isinstance(target, dict):
                items.append({
                    "type": kind, "target": target.get("id"), "id_type": target.get("id-type"),
                    "locator": f"{locator}/relation/{kind}/{index}",
                })
    for index, target in enumerate(values(raw.get("update-to"))):
        if isinstance(target, dict):
            items.append({
                "type": target.get("type"), "target": target.get("DOI"), "id_type": "doi",
                "locator": f"{locator}/update-to/{index}", "date": date_parts(target.get("updated")),
            })
    items.extend(rel for rel in values(raw.get("relations")) if isinstance(rel, dict))
    if raw.get("preprint_doi"):
        items.append({"type": "has-preprint", "target": raw["preprint_doi"], "id_type": "doi", "locator": locator + "/preprint_doi"})
    if raw.get("published_doi"):
        items.append({"type": "is-preprint-of", "target": raw["published_doi"], "id_type": "doi", "locator": locator + "/published_doi"})
    normalized = []
    for rel in items:
        kind = str(rel.get("type") or "").lower().replace("_", "-").replace(" ", "-")
        target = identifier(first(rel.get("target"), rel.get("target_doi")), rel.get("id_type"))
        location = first(rel.get("locator"), rel.get("evidence"))
        if kind and target and location:
            asserted = target
            if target.startswith("doi:10.48550/arxiv."):
                target = arxiv_keys(target)[0] or target
            normalized.append({"type": kind, "target": target, "asserted_target": asserted, "locator": location, "date": rel.get("date")})
    return normalized


def normalize(raw, source, locator):
    locator = raw.get("locator") or locator
    ids = {}
    for name, raw_id in (
        ("doi", first(raw.get("doi"), raw.get("DOI"))),
        ("pmid", first(raw.get("pmid"), raw.get("PMID"), raw.get("id") if raw.get("source") == "MED" else None)),
        ("pmcid", first(raw.get("pmcid"), raw.get("PMCID"))),
        ("arxiv", first(raw.get("arxiv_id"), raw.get("arxiv"))),
    ):
        key = identifier(raw_id, name)
        if key:
            ids[name] = key
    if "doi" in ids and ids["doi"].startswith("doi:10.48550/arxiv."):
        arxiv, _ = arxiv_keys(ids["doi"])
        if arxiv:
            ids.setdefault("arxiv", arxiv)
    if "arxiv" not in ids:
        arxiv, _ = arxiv_keys(raw.get("id"))
        if arxiv and source.lower() == "arxiv":
            ids["arxiv"] = arxiv

    title = first(*values(first(raw.get("title"), raw.get("articleTitle"))))
    authors = authors_from(raw)
    journal_detail = raw.get("journalInfo") or {}
    venue = first(raw.get("venue"), raw.get("journalTitle"), *values(raw.get("container-title")),
                  (journal_detail.get("journal") or {}).get("title"), raw.get("publisher"))
    dates = {field: value for field in (
        "publication_date", "firstPublicationDate", "published-online", "published-print", "published", "issued",
        "pubYear", "created", "deposited", "indexed", "firstIndexDate", "imported_at", "observed_at",
    ) if (value := first(date_parts(raw.get(field)), (raw.get(field) or {}).get("date-time")
                          if isinstance(raw.get(field), dict) else None)) is not None}
    pub_field = next((field for field in ("publication_date", "firstPublicationDate", "published-online",
                      "published", "published-print", "issued", "pubYear") if field in dates), None)
    raw_type = str(first(raw.get("kind"), raw.get("type"), raw.get("pubType")) or "").lower()
    pub_types = (raw.get("pubTypeList") or {}).get("pubType", [])
    kinds = [raw_type, *[str(item).lower() for item in values(pub_types)]]
    if any(item in kinds for item in ("preprint", "posted-content", "posted content")):
        kind = "preprint"
    elif any(item in kinds for item in ("journal", "journal-article", "journal article", "research article", "version-of-record")):
        kind = "journal"
    else:
        kind = raw_type or (kinds[-1] if len(kinds) > 1 else None)
    rels = relations_from(raw, locator)
    if kind is None and any(rel["type"] == "has-preprint" for rel in rels):
        kind = "journal"
    if kind is None and any(rel["type"] == "is-preprint-of" for rel in rels):
        kind = "preprint"
    arxiv_id = first(raw.get("arxiv_id"), raw.get("arxiv"), raw.get("id") if "arxiv" in ids else None)
    _, arxiv_version = arxiv_keys(arxiv_id)
    version = first(raw.get("version"), arxiv_version)
    match = re.fullmatch(r"v?(\d+)", str(version or ""), re.I)
    raw_source_id = first(raw.get("source_id"), raw.get("record_id"), raw.get("id"))
    native_namespace = str(raw.get("source") or "").upper()
    source_key = (source, native_namespace, str(raw_source_id)) if raw_source_id is not None else None
    references = []
    citing = first(ids.get("doi"), ids.get("pmid"), ids.get("arxiv"), ids.get("pmcid"))
    for index, entry in enumerate(values(raw.get("reference"))):
        if isinstance(entry, dict) and citing:
            target = doi_key(first(entry.get("DOI"), entry.get("doi")))
            if target:
                references.append({"from": citing, "to": target, "locator": f"{locator}/reference/{index}"})
    return {
        "source": source, "source_key": source_key, "ids": ids, "title": title, "authors": authors, "venue": venue,
        "kind": kind, "version": int(match[1]) if match else version, "publication_date": dates.get(pub_field),
        "dates": dates, "publication_date_field": pub_field, "imported_at": raw.get("imported_at"),
        "import_basis": raw.get("import_basis") or ("explicit_snapshot_imported_at" if raw.get("imported_at") else None),
        "modified_at": raw.get("modified_at"), "relations": rels, "references": references, "locator": locator,
        "url": first(raw.get("url"), raw.get("URL"), "https://doi.org/" + ids["doi"][4:] if "doi" in ids else None),
        "abstract": first(raw.get("abstract"), raw.get("abstractText")),
        "selection": raw.get("selection", "include"), "selection_reason": raw.get("selection_reason"),
        "access": raw.get("access"), "quality_flags": values(raw.get("quality_flags")),
        "field_evidence": raw.get("field_evidence") or {},
    }


def pointer(value, path):
    if path in ("", None):
        return value
    if not path.startswith("/"):
        raise ValueError(f"expected a JSON pointer, received {path!r}")
    for part in path[1:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def evidence_path(base, name):
    root = base.resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"source reference is outside the evidence root: {name}")
    return path


def from_file(spec, base):
    """Return (row, evidence locator) pairs and a file digest."""
    name = spec["path"]
    path = evidence_path(base, name)
    raw = path.read_bytes()
    suffix = path.suffix.lower()
    explicit = spec.get("pointer")
    if suffix in (".csv", ".tsv"):
        text = raw.decode("utf-8-sig").splitlines(keepends=True)
        table = csv.DictReader(text, delimiter="\t" if suffix == ".tsv" else ",")
        pairs = [(row, f"{name}#line={table.line_num}") for row in table]
    elif suffix in (".jsonl", ".ndjson"):
        pairs = [(json.loads(line), f"{name}#line={index}") for index, line in
                 enumerate(raw.decode("utf-8-sig").splitlines(), 1) if line.strip()]
    else:
        content = json.loads(raw.decode("utf-8-sig"))
        if explicit is None and isinstance(content, dict):
            if isinstance(content.get("resultList"), dict) and "result" in content["resultList"]:
                explicit = "/resultList/result"
            elif isinstance(content.get("message"), dict):
                explicit = "/message/items" if "items" in content["message"] else "/message"
            else:
                explicit = next((f"/{field}" for field in ("records", "items", "results", "works")
                                 if isinstance(content.get(field), list)), None)
                root_fields = {"doi", "DOI", "pmid", "PMID", "pmcid", "PMCID", "id", "source_id", "record_id",
                               "arxiv_id", "title", "articleTitle"} | set(spec.get("field_map", {}).values())
                if explicit is None and not root_fields.intersection(content):
                    raise ValueError(f"unrecognized record envelope in {name}; supply the retained row pointer")
        data = pointer(content, explicit)
        pairs = ([(row, f"{name}#{explicit or ''}/{index}") for index, row in enumerate(data)]
                 if isinstance(data, list) else [(data, f"{name}#{explicit or ''}")])
    field_map = spec.get("field_map", {})
    mapped = []
    for row, locator in pairs:
        if not isinstance(row, dict):
            raise ValueError(f"expected object at {locator}")
        selected = dict(row)
        locations = dict(selected.get("field_evidence") or {})
        for destination, source_field in field_map.items():
            try:
                value = pointer(row, source_field) if source_field.startswith("/") else row.get(source_field)
            except (KeyError, IndexError, TypeError):
                value = None
            if value not in (None, ""):
                selected[destination] = value
                locations[destination] = locator + (source_field if source_field.startswith("/") else "/" + source_field)
        if locations:
            selected["field_evidence"] = locations
        mapped.append((selected, locator))
    return mapped, hashlib.sha256(raw).hexdigest()


def snapshot_rows(snapshot, base, context):
    source = snapshot["source"]
    pairs = [(row, f"{context}/records/{index}") for index, row in enumerate(snapshot.get("records", []))]
    fingerprints = []
    for spec in snapshot.get("files", []):
        pairs_in_file, sha = from_file({"path": spec} if isinstance(spec, str) else spec, base)
        pairs.extend(pairs_in_file)
        fingerprints.append({"path": spec if isinstance(spec, str) else spec["path"], "sha256": sha})
    return [normalize(row, source, locator) for row, locator in pairs], fingerprints


def lexical(query, row):
    haystack = " " + text_key(" ".join(str(row.get(field) or "") for field in query.get("fields", ["title", "abstract"]))) + " "
    def found(term):
        normalized = text_key(term)
        return bool(normalized) and " " + normalized + " " in haystack
    groups = [values(group) for group in query.get("must", [])]
    hits = [term for term in query.get("any", []) if found(term)]
    term_hits = [[term for term in group if found(term)] for group in groups]
    excluded = [term for term in query.get("exclude", []) if found(term)]
    match = all(term_hits) and (bool(hits) or not query.get("any")) and not excluded
    return {"matched": match, "must_hits": term_hits, "any_hits": hits, "excluded_terms": excluded}


def discover(manifest, base):
    """Explain retained query matches and citation reachability with actual edge locations."""
    catalogs = manifest.get("catalogs", [])
    rows = []
    files = []
    for index, snapshot in enumerate(catalogs):
        found_rows, hashes = snapshot_rows(snapshot, base, f"manifest#/catalogs/{index}")
        rows.extend(found_rows)
        files.extend(hashes)
    raw_edges = values(manifest.get("edges")) + [edge for row in rows for edge in row["references"]]
    edges_by_key = {}
    for edge in raw_edges:
        origin = identifier(edge.get("from"))
        target = identifier(edge.get("to"))
        locator = edge.get("locator")
        if origin and target and locator:
            edges_by_key[(origin, target, locator)] = {"from": origin, "to": target, "locator": locator}
    edges = list(edges_by_key.values())
    reports = []
    for query in manifest.get("queries", []):
        source_scope = query.get("sources", [])
        scoped = [row for row in rows if not source_scope or row["source"] in source_scope]
        seeds = {key for value in query.get("seed_ids", []) if (key := identifier(value))}
        direction = query.get("direction")
        routes = {}
        for edge in edges:
            if edge["from"] in seeds and direction in ("references", "both"):
                routes.setdefault(edge["to"], []).append(edge)
            if edge["to"] in seeds and direction in ("citing", "both"):
                routes.setdefault(edge["from"], []).append(edge)
        candidates = []
        for row in scoped:
            terms = lexical(query, row)
            paths = [edge for key in row["ids"].values() for edge in routes.get(key, [])]
            graph_required = direction in ("references", "citing", "both")
            include = terms["matched"] and (bool(paths) or not graph_required)
            candidates.append({
                "title": row["title"], "ids": row["ids"], "source": row["source"], "locator": row["locator"],
                "selected": include, "relevance": terms, "retained_edges": paths,
                "rank_score": sum(bool(group) for group in terms["must_hits"]) + len(terms["any_hits"]),
                "metadata": {field: row[field] for field in ("authors", "venue", "kind", "publication_date", "url", "access", "quality_flags")},
            })
        candidates.sort(key=lambda row: (not row["selected"], -row["rank_score"], row["title"] or "", row["locator"]))
        retained_ids = {key for row in scoped for key in row["ids"].values()}
        reports.append({
            "query": query, "scanned": len(scoped), "selected": sum(row["selected"] for row in candidates),
            "rows": candidates, "edge_targets_missing_metadata": sorted(routes.keys() - retained_ids),
            "selected_identifiers": sorted({key for row in candidates if row["selected"] and
                (key := first(row["ids"].get("doi"), row["ids"].get("pmid"), row["ids"].get("arxiv"), row["ids"].get("pmcid")))}),
        })
    return {
        "case_id": manifest.get("case_id"), "scope": "retained_local_catalogs", "files": files, "edges": edges,
        "status": "ok" if catalogs else "missing_catalogs", "queries": reports,
        "limitations": ["One-hop results reflect only the retained, explicitly located graph and catalog rows."],
    }
