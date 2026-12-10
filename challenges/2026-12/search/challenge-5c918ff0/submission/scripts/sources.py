"""Read explicitly selected local evidence and map bibliographic source fields."""

import csv
import hashlib
import io
import json
import re
import unicodedata
from datetime import date
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote


UNKNOWN = {"unknown", "n/a", "null", "not available", "not reported", "未知", "不详"}
IDENTIFIERS = ("doi", "pmid", "pmcid", "europe_pmc_id")
CORE_FIELDS = ("doi", "pmid", "title", "authors", "year", "venue", "type", "abstract", "url")


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                         encoding="utf-8", newline="\n")
    temporary.replace(path)


def local_path(root, name):
    root = Path(root).resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"Path is outside the supplied input root: {name}")
    return path


def escape(value):
    return str(value).replace("~", "~0").replace("/", "~1")


def at(value, pointer):
    if pointer == "":
        return value
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise ValueError(f"Invalid JSON pointer: {pointer!r}")
    for part in pointer[1:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list):
            if not re.fullmatch(r"0|[1-9][0-9]*", key):
                raise KeyError(key)
            value = value[int(key)]
        else:
            value = value[key]
    return value


def get(value, pointer, default=None):
    try:
        return at(value, pointer)
    except (KeyError, IndexError, TypeError):
        return default


# Structured failures put the transport code in different places per provider.
# Explicit code keys are trusted; bare "status"/"code" are only read when the
# payload has no row hints, so a data envelope is not misread as a failure.
STRONG_STATUS_POINTERS = (
    "/http_status", "/httpStatus", "/http-status", "/status_code", "/statusCode",
    "/error/code", "/error/status", "/error/http_status", "/error/status_code",
    "/error/statusCode", "/errorResponse/code",
)
WEAK_STATUS_POINTERS = ("/status", "/code", "/response/status", "/response/code", "/meta/status")
ERROR_STATUS = {"error", "failed", "failure", "unauthorized", "forbidden", "timeout", "rate_limited",
                "permission_denied", "unavailable", "not_provided", "not_run"}
ROW_HINTS = {"doi", "DOI", "pmid", "PMID", "title", "author", "authors", "items",
             "resultList", "referenceList", "members"}


def _status_code(raw):
    if type(raw) is int and 400 <= raw <= 599:
        return raw
    if isinstance(raw, str) and re.fullmatch(r"[45][0-9]{2}", raw.strip()):
        return int(raw.strip())
    return None


def response_http_status(value):
    """Return an observed HTTP failure code, independent of the row shape."""
    for pointer in STRONG_STATUS_POINTERS:
        code = _status_code(get(value, pointer))
        if code is not None:
            return code
    if isinstance(value, dict) and not (ROW_HINTS & set(value)):
        for pointer in WEAK_STATUS_POINTERS:
            code = _status_code(get(value, pointer))
            if code is not None:
                return code
    return None


def error_only(value):
    """True for a provider error envelope that carries no bibliographic rows."""
    if not isinstance(value, dict):
        return False
    status = get(value, "/status")
    if not (isinstance(status, str) and status.strip().casefold() in ERROR_STATUS):
        return False
    if ROW_HINTS & set(value):
        return False
    if any(isinstance(item, list) and item and key not in {"message", "errors"}
           for key, item in value.items()):
        return False
    message = value.get("message")
    return not (isinstance(message, dict) and ROW_HINTS & set(message))


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag.split(":")[-1] in {"p", "sec", "div", "br", "title"}:
            self.parts.append(" ")


def clean(value):
    if not isinstance(value, str):
        return ""
    if re.search(r"</?[a-zA-Z][^<>]*>", value):
        parser = VisibleText()
        parser.feed(value)
        value = "".join(parser.parts)
    return " ".join(unicodedata.normalize("NFKC", unescape(value)).split())


def search_key(value):
    return " ".join(re.findall(r"[^\W_]+", clean(value).casefold()))


def doi(value):
    if not isinstance(value, str):
        return None
    value = unquote(value.strip())
    value = re.sub(r"^doi\s*:\s*", "", value, flags=re.I)
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value, flags=re.I)
    value = value.strip().casefold()
    return value if re.fullmatch(r"10\.[0-9]{4,9}/[^\s\x00-\x1f]+", value) else None


def pmid(value):
    value = re.sub(r"^(?:pmid\s*:\s*|https?://pubmed\.ncbi\.nlm\.nih\.gov/)", "",
                   str(value).strip(), flags=re.I).rstrip("/")
    return value if re.fullmatch(r"[1-9]\d*", value, flags=re.ASCII) else None


def pmcid(value):
    value = re.sub(r"^pmcid\s*:\s*", "", str(value).strip(), flags=re.I).upper()
    return value if re.fullmatch(r"PMC[1-9]\d*", value, flags=re.ASCII) else None


def as_date(value):
    if type(value) is int:
        value = [value]
    if isinstance(value, list):
        parts = value
    elif isinstance(value, str) and re.fullmatch(r"\d{4}(?:[-/]\d{1,2}(?:[-/]\d{1,2})?)?", value.strip()):
        parts = re.split(r"[-/]", value.strip())
    else:
        return None
    try:
        if not 1 <= len(parts) <= 3 or any(type(part) not in {int, str} for part in parts):
            return None
        parts = [int(part) for part in parts]
        if not 1000 <= parts[0] <= 2999:
            return None
        full = date(*(parts + [1] * (3 - len(parts)))).isoformat()
    except (ValueError, OverflowError):
        return None
    return full[:{1: 4, 2: 7, 3: 10}[len(parts)]]


def name(value):
    if isinstance(value, dict):
        family = clean(value.get("family") or value.get("lastName"))
        given = clean(value.get("given") or value.get("firstName") or value.get("initials"))
        return (clean(value.get("name") or value.get("fullName") or value.get("collectiveName"))
                or " ".join(part for part in (given, family) if part))
    return clean(value)


def authors(value, source):
    if isinstance(value, str):
        separator = r"\s*;\s*|\s+and\s+|、"
        if source == "europe_pmc":
            separator += r"|\s*,\s*"
        value = re.split(separator, value)
    if isinstance(value, dict):
        value = [value]
    return [person for item in value if (person := name(item))] if isinstance(value, list) else None


GENERIC = {
    "doi": ("/doi", "/DOI", "/article_doi"), "pmid": ("/pmid", "/PMID"),
    "pmcid": ("/pmcid", "/PMCID"), "title": ("/title", "/article_title", "/headline"),
    "authors": ("/authors", "/author"), "first_author_family": ("/first_author_family",),
    "venue": ("/venue", "/journal", "/journal_title", "/container-title/0"),
    "venue_abbreviation": ("/venue_abbreviation", "/journal_abbreviation"),
    "year": ("/year", "/pub_year", "/publication_year", "/publication_date"),
    "publication_date": ("/publication_date", "/datePublished"),
    "online_date": ("/online_date", "/datePublishedOnline"), "print_date": ("/print_date",),
    "posted_date": ("/posted_date",), "indexed_date": ("/indexed_date",),
    "type": ("/type", "/publication_type", "/document_type", "/@type"),
    "volume": ("/volume",), "issue": ("/issue",), "pages": ("/pages", "/page"),
    "first_page": ("/first_page",), "last_page": ("/last_page",),
    "article_number": ("/article_number", "/article-number"),
    "abstract": ("/abstract", "/abstractText"), "url": ("/url", "/URL", "/landing_page"),
    "publication_status": ("/publication_status",),
    "access_status": ("/access_status",), "full_text_links": ("/full_text_links",),
    "citation_count": ("/citation_count",),
}
CROSSREF = {
    "title": ("/title/0", "/title"), "authors": ("/author", "/authors"),
    "first_author_family": ("/author/0/family", "/first_author_family"),
    "venue": ("/container-title/0", "/venue"), "venue_abbreviation": ("/short-container-title/0",),
    "publication_date": ("/published/date-parts/0", "/publication_date"),
    "online_date": ("/published-online/date-parts/0", "/online_date"),
    "print_date": ("/published-print/date-parts/0", "/print_date"),
    "posted_date": ("/posted/date-parts/0", "/posted_date"),
    "issued_date": ("/issued/date-parts/0",),
    "indexed_date": ("/indexed/date-time", "/indexed_date"),
    "year": ("/published/date-parts/0", "/published-online/date-parts/0", "/published-print/date-parts/0",
             "/issued/date-parts/0", "/posted/date-parts/0", "/year"),
    "citation_count": ("/is-referenced-by-count", "/citation_count"),
    "subtype": ("/subtype",),
}
EUROPE_PMC = {
    "authors": ("/authorList/author", "/authorString", "/authors"),
    "first_author_family": ("/authorList/author/0/lastName", "/first_author_family"),
    "venue": ("/journalInfo/journal/title", "/journalTitle", "/venue"),
    "venue_abbreviation": ("/journalInfo/journal/medlineAbbreviation", "/journalAbbreviation"),
    "year": ("/pubYear", "/journalInfo/yearOfPublication", "/firstPublicationDate", "/year"),
    "publication_date": ("/firstPublicationDate", "/publication_date"),
    "online_date": ("/electronicPublicationDate", "/online_date"),
    "print_date": ("/journalInfo/printPublicationDate", "/printPublicationDate", "/print_date"),
    "indexed_date": ("/firstIndexDate", "/indexed_date"),
    "type": ("/pubTypeList/pubType", "/pubType", "/citationType", "/type"),
    "abstract": ("/abstractText", "/abstract"), "issue": ("/journalInfo/issue", "/issue"),
    "volume": ("/journalInfo/volume", "/volume"), "pages": ("/pageInfo", "/pages"),
    "full_text_links": ("/fullTextUrlList/fullTextUrl", "/full_text_links"),
    "access_status": ("/isOpenAccess", "/access_status"), "citation_count": ("/citedByCount",),
}
PUBLISHER = {
    "doi": ("/citation_doi/0", "/doi", "/DOI"), "title": ("/citation_title/0", "/title", "/headline"),
    "authors": ("/citation_author", "/authors", "/author"),
    "venue": ("/citation_journal_title/0", "/prism.publicationname/0", "/venue", "/journal"),
    "year": ("/citation_publication_date/0", "/citation_date/0", "/prism.publicationdate/0", "/year",
             "/publication_date", "/datePublished"),
    "publication_date": ("/citation_publication_date/0", "/citation_date/0", "/prism.publicationdate/0",
                         "/publication_date", "/datePublished"),
    "online_date": ("/citation_online_date/0", "/online_date"),
    "type": ("/citation_article_type/0", "/type", "/@type"),
    "abstract": ("/citation_abstract/0", "/dc.description/0", "/abstract"),
    "url": ("/citation_public_url/0", "/og:url/0", "/url"),
    "full_text_links": ("/citation_pdf_url", "/full_text_links"),
    "volume": ("/citation_volume/0", "/volume"), "issue": ("/citation_issue/0", "/issue"),
    "first_page": ("/citation_firstpage/0", "/first_page"), "last_page": ("/citation_lastpage/0", "/last_page"),
}


class CitationMeta(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.values = {}
        self.lines = {}

    def handle_starttag(self, tag, attrs):
        if tag != "meta":
            return
        attrs = dict(attrs)
        key = (attrs.get("name") or attrs.get("property") or "").casefold()
        value = attrs.get("content")
        if key.startswith(("citation_", "prism.", "dc.", "og:")) and value is not None:
            values = self.values.setdefault(key, [])
            line = self.getpos()[0]
            self.lines[f"/{escape(key)}/{len(values)}"] = [line]
            self.lines.setdefault(f"/{escape(key)}", []).append(line)
            values.append(value)


def adapt_source(name):
    key = re.sub(r"[^a-z0-9]+", "", name.casefold())
    return {"crossref": "crossref", "europepmc": "europe_pmc", "epmc": "europe_pmc",
            "publisher": "publisher"}.get(key, "generic")


def embedded_query(fetch, adapter):
    """Find an executed query in the saved response, with its original pointer."""
    if adapter == "crossref":
        query = fetch("/message/query")
        if isinstance(query, dict):
            keys = ("search-terms", "bibliographic", "title", "author", "container-title",
                    "query.bibliographic", "query.title", "query.author", "query.container-title")
            terms = {key: query[key] for key in keys
                     if isinstance(query.get(key), str) and query[key].strip()}
            if set(terms) == {"search-terms"}:
                return {"query": terms["search-terms"]}, "/message/query"
            if terms:
                return {"params": terms}, "/message/query"
    if adapter == "europe_pmc":
        for where in ("/request/queryString", "/searchRequest/queryString"):
            query = fetch(where)
            if isinstance(query, str) and query.strip():
                return {"query": query}, where
    query = fetch("/request/query")
    return ({"query": query}, "/request/query") if isinstance(query, str) and query.strip() else (None, None)


def read_rows(root, spec, adapter="generic"):
    """Return rows with original coordinates, transport evidence, and unreadable lines."""
    path = local_path(root, spec["file"])
    data = path.read_bytes()
    text = data.decode("utf-8-sig")
    metadata = {"file": path.relative_to(root).as_posix(), "sha256": hashlib.sha256(data).hexdigest()}
    kind = spec.get("format", path.suffix.lower().lstrip("."))
    rows, issues = [], []
    if kind == "json":
        payload = json.loads(text)
        receipts = ("/status", "/status_code", "/http_status", "/httpStatus", "/message-type", "/message/query",
                    "/message/query/search-terms", "/message/total-results", "/message/next-cursor",
                    "/hitCount", "/nextCursorMark", "/request", "/request/query", "/request/queryString",
                    "/searchRequest/queryString", "/searchRequest", "/requestParameters")
        metadata["observed_response"] = {key: value for key in receipts if (value := get(payload, key)) is not None}
        status = response_http_status(payload)
        if status is not None or error_only(payload):
            # An error body is not a data row: expose the transport code and
            # leave the row count genuinely unknown instead of counting it as 1.
            if status is not None:
                metadata["observed_response"]["/http_status"] = status
            metadata["response_unavailable"] = True
            metadata["selector"] = spec.get("pointer")
            rows = []
        else:
            pointer = spec.get("pointer")
            if pointer is None:
                pointer = ""
                if adapter == "crossref" and isinstance(payload, dict) and "message" in payload:
                    pointer = "/message/items" if isinstance(get(payload, "/message/items"), list) else "/message"
                    if pointer == "/message" and not isinstance(get(payload, "/message"), dict):
                        raise ValueError("Crossref response has neither a works list nor a work object")
                if adapter == "europe_pmc" and isinstance(payload, dict) and "resultList" in payload:
                    pointer = "/resultList/result"
            selected = at(payload, pointer)
            if isinstance(selected, list):
                rows = [(f"{pointer}/{index}", row, {}) for index, row in enumerate(selected)]
            elif isinstance(selected, dict):
                rows = [(pointer, selected, {})]
            else:
                raise ValueError(f"Selected value at {pointer!r} is neither a row nor a row array")
            metadata["selector"] = pointer
            if "context" in spec:
                metadata["context"] = {key: {"pointer": where, "value": at(payload, where)}
                                       for key, where in spec["context"].items()}
    elif kind in {"csv", "tsv"}:
        reader = csv.DictReader(io.StringIO(text, newline=""), delimiter="\t" if kind == "tsv" else ",", strict=True)
        if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("Missing or duplicate table column names")
        try:
            for row in reader:
                line = f"line_end:{reader.line_num}"
                if None in row or None in row.values():
                    issues.append({"locator": line, "reason": "wrong_number_of_columns"})
                else:
                    rows.append((line, row, {}))
        except csv.Error as exc:
            issues.append({"locator": f"line:{reader.line_num}", "reason": str(exc)})
    elif kind in {"jsonl", "ndjson"}:
        for line, content in enumerate(text.splitlines(), 1):
            if not content.strip():
                continue
            pointer = f"line:{line}"
            try:
                rows.append((pointer, json.loads(content), {}))
            except ValueError as exc:
                issues.append({"locator": pointer, "reason": str(exc)})
    elif kind in {"html", "htm"}:
        parser = CitationMeta()
        parser.feed(text)
        if not any(key in parser.values for key in ("citation_doi", "citation_title")):
            raise ValueError("Saved HTML has no citation_doi or citation_title metadata")
        rows = [("html:meta", parser.values, parser.lines)]
    else:
        raise ValueError(f"Unsupported response format: {kind}")
    return rows, metadata, issues


def normalized(field, value, adapter):
    if field in {"doi", "pmid", "pmcid"}:
        return {"doi": doi, "pmid": pmid, "pmcid": pmcid}[field](value)
    if field == "authors":
        return authors(value, adapter)
    if field == "year" or field.endswith("_date"):
        original = value
        if field == "indexed_date" and isinstance(value, str):
            value = value.split("T", 1)[0]
        converted = as_date(value)
        if field == "year":
            return int(converted[:4]) if converted else None
        return original if converted and field == "indexed_date" else converted
    if field == "type" and isinstance(value, list):
        return [item for raw in value if (item := clean(raw))]
    if field == "full_text_links":
        return value if isinstance(value, list) else ([value] if clean(value) else None)
    if field == "citation_count":
        return int(value) if re.fullmatch(r"[0-9]+", str(value)) else None
    if field == "access_status" and adapter == "europe_pmc" and value in ("Y", "N"):
        return "open_access_flag" if value == "Y" else "not_open_access_flag"
    return clean(value) or (str(value) if type(value) is int else None)


def map_row(row, adapter, overrides, locator, file, batch_id, source, lines, occurrence_id):
    info = {"id": occurrence_id, "batch": batch_id, "source": source, "file": file, "locator": locator,
            "aliases": [], "observations": {}, "assertions": [], "issues": []}
    if not isinstance(row, dict):
        info["issues"].append("record_is_not_an_object")
        return info
    mapping = GENERIC | {"crossref": CROSSREF, "europe_pmc": EUROPE_PMC, "publisher": PUBLISHER}.get(adapter, {})
    mapping |= overrides
    observations = info["observations"]

    def observe(field, pointer, raw, value=None):
        evidence = {"pointer": pointer, "raw": raw}
        if pointer in lines:
            evidence["lines"] = lines[pointer]
        if raw in ("", [], {}):
            evidence["state"] = "empty"
        elif raw is None or (isinstance(raw, str) and clean(raw).casefold() in UNKNOWN):
            evidence["state"] = "unknown"
        else:
            value = normalized(field, raw, adapter) if value is None else value
            evidence.update({"state": "present", "value": value} if value or value == 0 else {"state": "invalid"})
        observations.setdefault(field, []).append(evidence)

    for field, pointers in mapping.items():
        for pointer in (pointers,) if isinstance(pointers, str) else pointers:
            try:
                raw = at(row, pointer)
            except (KeyError, IndexError, TypeError):
                continue
            observe(field, pointer, raw)
            if observations[field][-1]["state"] == "present" and field not in IDENTIFIERS:
                break

    namespace, entry_id = clean(row.get("source")).upper(), row.get("id")
    if adapter == "europe_pmc" and namespace and re.fullmatch(r"[A-Z0-9]+", namespace):
        if isinstance(entry_id, (str, int)) and str(entry_id).strip():
            observe("europe_pmc_id", "/id", entry_id, f"{namespace}:{entry_id}")
            observations["europe_pmc_id"][-1]["namespace"] = {"pointer": "/source", "raw": row["source"]}
            if namespace == "MED" and pmid(entry_id):
                observe("pmid", "/id", entry_id, pmid(entry_id))
            if namespace == "PMC" and pmcid(entry_id):
                observe("pmcid", "/id", entry_id, pmcid(entry_id))
    for key in ("record_id", "doc_id", "paper_id", "work_id", "uid", "id"):
        value = row.get(key)
        if isinstance(value, (str, int)) and str(value).strip() and not (adapter == "europe_pmc" and key == "id"):
            info["aliases"].append({"value": str(value).strip(), "pointer": f"/{key}"})

    if adapter == "crossref":
        updates = row.get("update-to")
        for index, update in enumerate(updates if isinstance(updates, list) else []):
            if isinstance(update, dict) and doi(update.get("DOI") or update.get("doi")):
                info["assertions"].append({"kind": "update", "pointer": f"/update-to/{index}", "raw": update})
        relations = row.get("relation")
        for relation, items in relations.items() if isinstance(relations, dict) else ():
            if isinstance(items, list):
                for index, item in enumerate(items):
                    if isinstance(item, dict) and item.get("id") and relation in {
                        "is-preprint-of", "has-preprint", "is-version-of", "has-version", "is-identical-to",
                        "is-manuscript-of", "is-correction-of", "is-retraction-of",
                    }:
                        info["assertions"].append({"kind": relation, "pointer": f"/relation/{escape(relation)}/{index}",
                                                   "raw": item})
    if not any(value_at(info, field) for field in ("title",) + IDENTIFIERS):
        info["issues"].append("missing_bibliographic_identity")
    return info


def value_at(row, field, default=None):
    return next((item["value"] for item in row["observations"].get(field, []) if item["state"] == "present"), default)
