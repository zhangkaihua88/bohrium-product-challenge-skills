"""Read retained bibliographic evidence without requesting remote records."""

import csv
import hashlib
import json
import re
import tempfile
import unicodedata
from collections import defaultdict, deque
from datetime import date, datetime, time, timedelta, timezone
from html import unescape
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
NOTICE_RECORD_KINDS = {
    "retraction", "retracted publication", "retraction of publication", "erratum", "published erratum",
    "correction", "corrigendum", "withdrawal", "expression of concern",
}
IDENTITY_ORDER = ("doi", "pmid", "arxiv", "pmcid")
SOURCE_READ_ERRORS = (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError)
SEARCH_FIELDS = {"title", "abstract", "authors", "venue", "publisher", "kind", "publication_date", "source", "access"}
READABLE_CAPTURE = {"ok", "empty", "complete"}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as temp:
        temp_path = Path(temp.name)
        try:
            temp.write(content)
        except OSError:
            temp.close()
            temp_path.unlink(missing_ok=True)
            raise
    try:
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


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
        raw = unquote(urlsplit(raw).path.lstrip("/"))
    raw = re.sub(r"^doi:\s*", "", raw, flags=re.I)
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
    if kind == "doi" or (not kind and doi_key(raw)):
        return doi_key(raw)
    if kind == "pmid" or raw.lower().startswith("pmid:"):
        number = raw.split(":")[-1].strip()
        return "pmid:" + number if number.isdigit() else None
    if kind == "pmcid" or raw.upper().startswith("PMC"):
        number = raw.upper().removeprefix("PMCID:").removeprefix("PMC").strip()
        return "pmcid:PMC" + number if number.isdigit() else None
    return arxiv_keys(raw)[0] if kind == "arxiv" or (not kind and raw.lower().startswith("arxiv:")) else None


def record_id(row):
    ids = row["ids"]
    strong = first(*(ids.get(field) for field in IDENTITY_ORDER))
    return strong or ("source:" + canonical(row["source_key"]) if row.get("source_key") is not None else None)


def field_locator(locator, path):
    if "#" in locator and "#line=" not in locator and "#page=" not in locator and "#section=" not in locator:
        return locator + "/" + path.lstrip("/")
    return locator


def date_parts(value):
    if isinstance(value, dict):
        groups = value.get("date-parts")
        parts = groups[0] if isinstance(groups, list) and groups else None
        if isinstance(parts, list) and parts and len(parts) <= 3 and all(type(piece) is int for piece in parts):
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
                  (journal_detail.get("journal") or {}).get("title"))
    dates = {field: value for field in (
        "publication_date", "firstPublicationDate", "published-online", "published-print", "published", "issued",
        "pubYear", "created", "deposited", "indexed", "firstIndexDate", "imported_at", "observed_at",
    ) if (value := first((raw.get(field) or {}).get("date-time")
                          if field in ("created", "deposited", "indexed") and isinstance(raw.get(field), dict) else None,
                          date_parts(raw.get(field)), str(raw[field]) if field == "pubYear" and type(raw.get(field)) is int else None,
                          (raw.get(field) or {}).get("date-time")
                          if isinstance(raw.get(field), dict) else None)) is not None}
    pub_field = next((field for field in ("publication_date", "firstPublicationDate", "published-online",
                      "published", "published-print", "issued", "pubYear") if field in dates), None)
    raw_type = str(first(raw.get("kind"), raw.get("type"), raw.get("pubType")) or "").lower()
    pub_types = (raw.get("pubTypeList") or {}).get("pubType", [])
    kinds = [raw_type, *[str(item).lower() for item in values(pub_types)]]
    notice_kind = next((item for item in kinds if item in NOTICE_RECORD_KINDS), None)
    if notice_kind:
        kind = notice_kind
    elif any(item in kinds for item in ("preprint", "posted-content", "posted content")):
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
    arxiv_id = first(raw.get("arxiv_id"), raw.get("arxiv"), raw.get("id") if "arxiv" in ids else None,
                     ids.get("doi") if "arxiv" in ids else None)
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
                references.append({"from": citing, "to": target, "locator": field_locator(locator, f"reference/{index}")})
    reference_list = raw.get("referenceList") or {}
    references_in = reference_list.get("reference") if isinstance(reference_list, dict) else reference_list
    for index, entry in enumerate(values(references_in)):
        if isinstance(entry, dict) and citing:
            target = doi_key(first(entry.get("doi"), entry.get("DOI")))
            if not target and entry.get("source") == "MED":
                target = identifier(entry.get("id"), "pmid")
            if target:
                references.append({"from": citing, "to": target, "locator": field_locator(locator, f"referenceList/reference/{index}")})
    provenance = dict(raw.get("field_evidence") or {})
    original_fields = {
        "doi": ("doi", "DOI"), "pmid": ("pmid", "PMID", "id" if raw.get("source") == "MED" else ""),
        "pmcid": ("pmcid", "PMCID"), "arxiv": ("arxiv_id", "arxiv", "id" if "arxiv" in ids else ""),
        "source_id": ("source_id", "record_id", "id"), "title": ("title", "articleTitle"),
        "authors": ("authors", "author", "authorList/author", "authorString"),
        "venue": ("venue", "journalTitle", "container-title", "journalInfo/journal/title"),
        "kind": ("kind", "type", "pubType", "pubTypeList/pubType"),
        "publication_date": (pub_field,), "publisher": ("publisher",), "abstract": ("abstract", "abstractText"),
        "version": ("version", "arxiv_id", "arxiv", "id" if "arxiv" in ids else ""),
        "imported_at": ("imported_at",), "modified_at": ("modified_at",), "access": ("access",),
        "selection": ("selection",), "selection_reason": ("selection_reason",), "quality_flags": ("quality_flags",),
    }
    for field, fields in original_fields.items():
        if field in provenance:
            continue
        for candidate in fields:
            if candidate and raw.get(candidate.split("/")[0]) not in (None, "", [], {}):
                provenance[field] = field_locator(locator, candidate)
                break
    if notice_kind and notice_kind in [str(item).lower() for item in values(pub_types)] and notice_kind != raw_type:
        provenance["kind"] = field_locator(locator, "pubTypeList/pubType")
    return {
        "source": source, "source_key": source_key, "ids": ids, "title": title, "authors": authors, "venue": venue,
        "kind": kind, "version": int(match[1]) if match else version, "publication_date": dates.get(pub_field),
        "publisher": raw.get("publisher"),
        "dates": dates, "publication_date_field": pub_field, "imported_at": raw.get("imported_at"),
        "import_basis": raw.get("import_basis") or ("explicit_snapshot_imported_at" if raw.get("imported_at") else None),
        "modified_at": raw.get("modified_at"), "relations": rels, "references": references, "locator": locator,
        "url": first(raw.get("url"), raw.get("URL"), "https://doi.org/" + ids["doi"][4:] if "doi" in ids else None),
        "abstract": first(raw.get("abstract"), raw.get("abstractText")),
        "selection": raw.get("selection", "include"), "selection_reason": raw.get("selection_reason"),
        "access": raw.get("access"), "quality_flags": values(raw.get("quality_flags")),
        "field_evidence": provenance,
    }


def pointer(value, path):
    if path in ("", None):
        return value
    if not path.startswith("/"):
        raise ValueError(f"expected a JSON pointer, received {path!r}")
    for part in path[1:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list):
            if not re.fullmatch(r"0|[1-9]\d*", key):
                raise ValueError("JSON pointer does not name a valid array index")
            value = value[int(key)]
        else:
            value = value[key]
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
        if isinstance(content, dict):
            api_status = str(content.get("status", "")).casefold()
            if ((api_status in {"error", "failed", "failure"} and ("message" in content or "error" in content))
                    or str(content.get("message-type", "")).casefold() in {"api-error", "error"}):
                raise ValueError(f"retained API response reports failure in {name}")
        if explicit is None and isinstance(content, dict):
            if isinstance(content.get("resultList"), dict) and "result" in content["resultList"]:
                explicit = "/resultList/result"
            elif content.get("hitCount") == 0 and content.get("resultList") in ({}, None):
                return [], hashlib.sha256(raw).hexdigest()
            elif isinstance(content.get("message"), dict):
                message = content["message"]
                if content.get("message-type") == "work-list" and not isinstance(message.get("items"), list):
                    raise ValueError(f"work-list has no valid items array in {name}")
                explicit = "/message/items" if "items" in message else "/message"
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
                locations[destination] = field_locator(locator, source_field)
        if locations:
            selected["field_evidence"] = locations
        mapped.append((selected, locator))
    return mapped, hashlib.sha256(raw).hexdigest()


def snapshot_rows(snapshot, base, context):
    rows, fingerprints, issues = snapshot_evidence(snapshot, base, context)
    if issues:
        raise ValueError(issues[0]["error"])
    return rows, fingerprints


def snapshot_evidence(snapshot, base, context):
    """Keep the positive evidence even if a different file or row is malformed."""
    pairs, rows, fingerprints, issues = [], [], [], []
    records = snapshot.get("records", [])
    specs = snapshot.get("files", [])
    if not isinstance(records, list) or not isinstance(specs, list):
        return [], [], [{"locator": context, "error": "snapshot records and files must be arrays"}]
    pairs.extend((row, f"{context}/records/{index}") for index, row in enumerate(records))
    for spec in specs:
        spec = {"path": spec} if isinstance(spec, str) else spec
        name = spec.get("path") if isinstance(spec, dict) else None
        try:
            if not isinstance(name, str):
                raise ValueError("source file requires a relative path")
            hits, sha = from_file(spec, base)
        except SOURCE_READ_ERRORS as error:
            issues.append({"locator": name or context, "error": f"{type(error).__name__}: {error}"})
            if isinstance(name, str):
                fingerprints.append(failed_fingerprint(base, name))
        else:
            pairs.extend(hits)
            fingerprints.append({"path": name, "sha256": sha})
    for raw, locator in pairs:
        try:
            if not isinstance(raw, dict):
                raise ValueError("expected a record object")
            rows.append(normalize(raw, snapshot["source"], locator))
        except SOURCE_READ_ERRORS as error:
            issues.append({"locator": locator, "error": f"{type(error).__name__}: {error}"})
    return rows, fingerprints, issues


def failed_fingerprint(base, name):
    try:
        sha = hashlib.sha256(evidence_path(base, name).read_bytes()).hexdigest()
    except SOURCE_READ_ERRORS:
        sha = None
    return {"path": name, "sha256": sha, "readable": False}


def pages_incomplete(snapshot):
    pages = snapshot.get("pages")
    return bool(snapshot.get("truncated") or (
        isinstance(pages, dict) and (pages.get("complete") is False or
            type(pages.get("collected")) is int and type(pages.get("expected")) is int
            and pages["collected"] < pages["expected"])))


def lexical(query, row):
    fields = query.get("fields", ["title", "abstract"])
    texts = {field: text_key(unescape(re.sub(r"<[^>]+>", " ", str(row.get(field) or "")))) for field in fields}

    def found(term, text):
        word = text_key(term)
        return bool(word) and (word in text if re.search(r"[\u3400-\u9fff]", word) else f" {word} " in f" {text} ")

    def hits_in(term):
        return [field for field, text in texts.items() if found(term, text)]

    groups = [values(group) for group in query.get("must", [])]
    hits = [term for term in query.get("any", []) if hits_in(term)]
    term_hits = [[term for term in group if hits_in(term)] for group in groups]
    excluded = [term for term in query.get("exclude", []) if hits_in(term)]
    match = all(term_hits) and (bool(hits) or not query.get("any")) and not excluded
    witnesses = {term: [{"field": field, "locator": row["field_evidence"].get(field, row["locator"])}
                        for field in hits_in(term)]
                 for term in dict.fromkeys([item for group in term_hits for item in group] + hits + excluded)}
    return {"matched": match, "must_hits": term_hits, "any_hits": hits, "excluded_terms": excluded,
            "term_evidence": witnesses}


def alias_index(rows):
    claims = defaultdict(set)
    for row in rows:
        if key := record_id(row):
            for alias in set(row["ids"].values()) | {key}:
                claims[alias].add(key)
    def strength(value):
        kind = value.partition(":")[0]
        return IDENTITY_ORDER.index(kind) if kind in IDENTITY_ORDER else len(IDENTITY_ORDER)
    mapping, ambiguous = {}, {}
    for alias, options in claims.items():
        strongest = sorted(value for value in options if strength(value) == min(map(strength, options)))
        if len(strongest) == 1:
            mapping[alias] = strongest[0]
        else:
            ambiguous[alias] = strongest
    return mapping, ambiguous


def catalog_edges(manifest, rows, base):
    items = [(edge, f"manifest#/edges/{index}") for index, edge in enumerate(manifest.get("edges", []))]
    items.extend((edge | {"source": row["source"], "capture_status": row["capture_status"]}, edge["locator"])
                 for row in rows for edge in row["references"])
    files, issues = [], []
    for spec in manifest.get("edge_files", []):
        spec = {"path": spec} if isinstance(spec, str) else spec
        try:
            edge_rows, sha = from_file(spec, base)
        except SOURCE_READ_ERRORS as error:
            name = spec.get("path") if isinstance(spec, dict) else None
            source = spec.get("source") if isinstance(spec, dict) else None
            issues.append({"locator": name, "source": source, "error": str(error)})
            if isinstance(name, str):
                files.append(failed_fingerprint(base, name))
        else:
            files.append({"path": spec["path"], "sha256": sha})
            items.extend((edge | {"source": spec.get("source", edge.get("source")), "raw_locator": loc,
                                  "capture_status": spec.get("status", "ok")}, loc) for edge, loc in edge_rows)
    result = {}
    for edge, loc in items:
        if not isinstance(edge, dict):
            issues.append({"locator": loc, "error": "citation edge must be an object"})
            continue
        if edge.get("type") not in (None, "citation", "cites", "reference", "references"):
            issues.append({"locator": loc, "source": edge.get("source"),
                           "error": "a non-citation relation was excluded from citation paths"})
            continue
        origin = identifier(edge.get("from"), edge.get("from_type"))
        target = identifier(edge.get("to"), edge.get("to_type"))
        locator = edge.get("locator") or loc
        if origin and target and locator:
            result[(origin, target, locator, edge.get("source"), edge.get("capture_status"))] = {
                "from": origin, "to": target, "locator": locator, "source": edge.get("source"),
                "capture_status": edge.get("capture_status", "ok"), "raw_locator": edge.get("raw_locator", loc),
            }
        else:
            issues.append({"locator": loc, "error": "citation edge lacks two supported identifiers"})
    return list(result.values()), files, issues


def citation_routes(edges, seeds, aliases, ambiguous, direction, hops):
    routes = defaultdict(list)
    for move in ("references", "citing") if direction == "both" else (direction,):
        graph = defaultdict(list)
        for edge in edges:
            if edge["from"] in ambiguous or edge["to"] in ambiguous:
                continue
            origin, target = (aliases.get(edge[field], edge[field]) for field in ("from", "to"))
            start, end = (origin, target) if move == "references" else (target, origin)
            graph[start].append((end, edge))
        for seed in sorted(seeds):
            seen = {seed}
            frontier = deque([(seed, [])])
            while frontier:
                at, path = frontier.popleft()
                if len(path) >= hops:
                    continue
                for linked, edge in sorted(graph.get(at, ()), key=lambda hit: (hit[0], hit[1]["locator"])):
                    if linked in seen:
                        continue
                    seen.add(linked)
                    next_path = path + [edge]
                    if linked not in seeds:
                        routes[linked].append({"seed": seed, "direction": move, "hops": len(next_path), "edges": next_path})
                    frontier.append((linked, next_path))
    return routes


def candidate_metadata(rows):
    candidates = []
    fields = ("title", "authors", "venue", "publisher", "kind", "publication_date", "version", "url", "access")
    groups = defaultdict(list)
    for row in rows:
        if row["selected"]:
            groups[row["identifier"] or ("unidentified:" + row["locator"])].append(row)
    for identity, matches in groups.items():
        observations = defaultdict(list)
        for candidate in matches:
            for field in fields:
                value = candidate["title"] if field == "title" else candidate["metadata"].get(field)
                if value not in (None, "", []):
                    loc = candidate["field_evidence"].get(field, candidate["locator"])
                    observations[field].append({"value": value, "source": candidate["source"], "locator": loc})
        conflicts = {field: items for field, items in observations.items()
                     if len({canonical(item["value"]) for item in items}) > 1}
        candidates.append({
            "identifier": identity, "rank_score": matches[0]["rank_score"],
            "sources": sorted({row["source"] for row in matches}),
            "locators": list(dict.fromkeys(row["locator"] for row in matches)),
            "metadata": {field: items[0] for field, items in observations.items() if field not in conflicts},
            "missing": [field for field in fields if field not in observations],
            "conflicts": conflicts,
        })
    return candidates


def query_definition_error(query):
    if query.get("mode", "lexical") not in {"lexical", "retained"}:
        return "Expected lexical or retained query mode"
    for field in ("fields", "must", "any", "exclude", "sources", "graph_sources", "seed_ids", "returned_ids"):
        if field in query and not isinstance(query[field], list):
            return f"Expected array for {field}"
        for term in query.get(field, []):
            parts = term if field == "must" and isinstance(term, list) else [term]
            if not parts or not all(isinstance(part, str) and part.strip() for part in parts):
                return f"Invalid term or identifier in {field}"
    if set(query.get("fields", [])) - SEARCH_FIELDS:
        return "Query fields must use normalized evidence names"
    return None


def discovery_query(query, rows, edges, graph_issues, catalogs):
    error = query_definition_error(query)
    sources = query.get("sources", []) if not error else []
    scope = sorted(set(sources) or {item["source"] for item in catalogs})
    scoped = [row for row in rows if row["source"] in scope]
    graph_scope = set(query.get("graph_sources", scope)) if not error else set()
    scope_edges = [edge for edge in edges if not edge.get("source") or edge["source"] in graph_scope]
    usable_edges = [edge for edge in scope_edges if edge["capture_status"] in READABLE_CAPTURE]
    aliases, ambiguous = alias_index([row for row in rows if row["source"] in set(scope) | graph_scope
                                     and row["capture_status"] in READABLE_CAPTURE])
    available = {item["source"] for item in catalogs}
    incomplete = sorted((set(scope) - available) | {item["source"] for item in catalogs
                         if item["source"] in scope and item["status"] not in READABLE_CAPTURE})
    direction, hops = query.get("direction"), query.get("max_hops", 1)
    seeds = {key for value in query.get("seed_ids", []) if (key := identifier(value))} if not error else set()
    graph = direction is not None or bool(query.get("seed_ids"))
    if graph and (direction not in ("references", "citing", "both") or not seeds or type(hops) is not int or not 1 <= hops <= 5):
        error = error or "Graph queries require retained seed identifiers, a direction and 1 to 5 hops"
    relevant_graph_issues = [issue for issue in graph_issues if not issue.get("source") or issue["source"] in graph_scope]
    graph_partial = graph and (len(scope_edges) != len(usable_edges) or relevant_graph_issues or any(
        item["source"] in graph_scope and item["status"] not in READABLE_CAPTURE for item in catalogs))
    routes = citation_routes(usable_edges, {aliases.get(seed, seed) for seed in seeds if seed not in ambiguous},
                             aliases, ambiguous, direction, hops) if graph and not error else {}
    retained = query.get("mode") == "retained"
    if retained and (not isinstance(query.get("returned_ids"), list) or not query.get("locator")):
        error = error or "Retained results need an explicit returned_ids array and response locator"
    hits = {key for raw in query.get("returned_ids", []) if (key := identifier(raw))} if retained and not error else set()
    if retained and not error and any(identifier(raw) is None for raw in query["returned_ids"]):
        error = "The retained response contains unsupported identifiers"
    hits = {aliases.get(key, key) for key in hits if key not in ambiguous}
    raw_ids = {aliases.get(key, key) for row in scoped for key in row["ids"].values() if key not in ambiguous}
    any_scope_ids = {aliases.get(key, key) for row in rows for key in row["ids"].values() if key not in ambiguous}
    candidates = []
    for row in scoped:
        identity = record_id(row)
        key = aliases.get(identity, identity)
        paths = routes.get(key, [])
        terms = lexical(query, row) if not error and not retained else {"matched": None}
        matched = (key in hits) if retained else terms["matched"]
        positive = bool(not error and matched and (paths or not graph) and row["selection"] == "include")
        inclusion = positive and row["capture_status"] in READABLE_CAPTURE
        if error:
            reason = "invalid_query"
        elif row["selection"] != "include":
            reason = "excluded" if row["selection"] == "exclude" else "relevance_review"
        elif not matched:
            reason = "outside_retained_hits" if retained else "terms_not_matched"
        elif graph and not paths:
            reason = "no_retained_path"
        elif positive and not inclusion:
            reason = "partial_source_match"
        else:
            reason = "retained_hit" if retained else "matched"
        candidates.append({
            "title": row["title"], "ids": row["ids"], "identifier": key, "source": row["source"], "locator": row["locator"],
            "selected": inclusion, "decision": reason, "selection_reason": row["selection_reason"],
            "capture_status": row["capture_status"],
            "relevance": terms, "query_membership_locator": query.get("locator") if retained and matched else None,
            "retained_edges": list({(edge["from"], edge["to"], edge["locator"]): edge
                                    for path in paths for edge in path["edges"]}.values()),
            "retained_paths": paths, "field_evidence": row["field_evidence"],
            "rank_score": sum(bool(group) for group in terms.get("must_hits", [])) + len(terms.get("any_hits", [])),
            "metadata": {field: row[field] for field in ("authors", "venue", "publisher", "kind", "version",
                                                        "publication_date", "url", "access", "quality_flags")},
        })
    candidates.sort(key=lambda row: (not row["selected"], -row["rank_score"], str(row["title"] or ""), row["locator"]))
    return {
        "query": query, "status": "invalid_query" if error else "partial" if incomplete or graph_partial else "ok", "error": error,
        "scope_sources": scope, "incomplete_sources": incomplete, "scanned": len(scoped),
        "graph_sources": sorted(graph_scope) if graph else [], "graph_issues": relevant_graph_issues if graph else [],
        "positive_partial_identifiers": sorted({row["identifier"] for row in candidates
                                                if row["decision"] == "partial_source_match" and row["identifier"]}),
        "selected": sum(row["selected"] for row in candidates), "rows": candidates, "candidates": candidate_metadata(candidates),
        "edge_targets_missing_metadata": sorted(routes.keys() - any_scope_ids),
        "edge_targets_outside_query_scope": sorted(routes.keys() & (any_scope_ids - raw_ids)),
        "ambiguous_seeds": {key: ambiguous[key] for key in sorted(seeds) if key in ambiguous},
        "retained_hits_missing_metadata": sorted(hits - raw_ids),
        "selected_identifiers": sorted({row["identifier"] for row in candidates if row["selected"] and row["identifier"]}),
    }


def discover(manifest, base):
    """Recompute query decisions and directional paths from retained evidence."""
    rows, files, catalogs = [], [], []
    for index, snap in enumerate(manifest.get("catalogs", [])):
        context = f"manifest#/catalogs/{index}"
        found_rows, hashes, issues = snapshot_evidence(snap, base, context)
        files.extend(hashes)
        reported_status = str(snap.get("status", "ok")).lower()
        available = reported_status in READABLE_CAPTURE
        if available and reported_status == "empty" and found_rows:
            issues.append({"locator": context, "error": "a declared empty catalog contains retained rows"})
        status = ("source_parse_error" if available and issues else "truncated_pages" if available and pages_incomplete(snap)
                  else reported_status)
        if reported_status != "empty":
            rows.extend(row | {"capture_status": status} for row in found_rows)
        catalogs.append({"source": snap["source"], "status": status,
                         "rows_retained": len(found_rows), "locator": snap.get("locator") or context,
                         "issues": issues, "files": hashes, "reason": snap.get("reason"), "pages": snap.get("pages")})
    edges, edge_files, edge_issues = catalog_edges(manifest, rows, base)
    _, ambiguous = alias_index([row for row in rows if row["capture_status"] in READABLE_CAPTURE])
    reports = [discovery_query(query, rows, edges, edge_issues, catalogs) for query in manifest.get("queries", [])]
    index = defaultdict(list)
    for report in reports:
        if label := report["query"].get("id"):
            index[label].append(report)
    for report in reports:
        earlier = report["query"].get("compare_to")
        if not earlier:
            continue
        baseline = index.get(earlier, [])
        report["comparison"] = {"previous_id": earlier, "status": "scope_or_evidence_differs"}
        if (len(baseline) == 1 and baseline[0] is not report and report["status"] == baseline[0]["status"] == "ok"
                and report["query"].get("mode", "lexical") == baseline[0]["query"].get("mode", "lexical")
                and report["scope_sources"] == baseline[0]["scope_sources"]):
            before, now = set(baseline[0]["selected_identifiers"]), set(report["selected_identifiers"])
            report["comparison"].update(status="comparable", added=sorted(now - before),
                                        removed=sorted(before - now), retained=sorted(now & before))
    partial = edge_issues or any(item["status"] not in ("ok", "empty", "complete") for item in catalogs)
    partial = partial or any(report["status"] != "ok" for report in reports)
    return {
        "case_id": manifest.get("case_id"), "scope": "retained_local_catalogs", "files": files + edge_files, "edges": edges,
        "status": "partial" if partial else "ok" if catalogs else "missing_catalogs", "queries": reports,
        "catalogs": catalogs, "graph_issues": edge_issues, "ambiguous_aliases": ambiguous,
        "limitations": ["Query and graph results describe retained catalog rows and located edges within the declared scope."],
    }
