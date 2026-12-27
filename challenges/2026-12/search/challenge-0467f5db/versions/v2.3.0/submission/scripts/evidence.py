"""Read retained evidence and attach exact locators to normalized records."""

import csv
import hashlib
import html
import io
import json
import re
import unicodedata
from calendar import monthrange
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urlsplit


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def pointer(value, path):
    if path and not path.startswith("/"):
        raise ValueError(f"expected a JSON pointer, got {path!r}")
    for field in path.split("/")[1:]:
        key = field.replace("~1", "/").replace("~0", "~")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def plain(value):
    if isinstance(value, list):
        return " ".join(filter(None, (plain(item) for item in value)))
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return ""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(value))).split())


def normalized(value):
    text = unicodedata.normalize("NFKC", plain(value)).casefold()
    return " ".join(re.findall(r"[^\W_]+", text, flags=re.UNICODE))


def phrase_in(term, field):
    if re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", term):
        return term in field
    return f" {term} " in f" {field} "


def identifier(namespace, value):
    value = plain(value).strip()
    if namespace == "doi":
        value = value.removeprefix("<").removesuffix(">").strip()
        value = re.sub(r"^doi\s*:\s*", "", value, flags=re.I)
        if re.match(r"^https?://(?:dx\.)?doi\.org/", value, flags=re.I):
            value = urlsplit(value).path.lstrip("/")
        value = unquote(value).casefold()
        return value if re.fullmatch(r"10\.\d{4,9}/[^\s<>]+", value) else ""
    if namespace == "pmid":
        value = re.sub(r"^(?:pmid\s*:\s*|https?://pubmed\.ncbi\.nlm\.nih\.gov/)", "", value, flags=re.I)
        value = value.strip("/")
        return value.lstrip("0") if re.fullmatch(r"\d+", value) else ""
    if namespace == "pmcid":
        value = re.sub(r"^(?:pmcid\s*:\s*|https?://(?:pmc\.ncbi\.nlm\.nih\.gov|www\.ncbi\.nlm\.nih\.gov)/(?:pmc/)?articles/)", "", value, flags=re.I)
        value = value.strip("/").upper()
        return value if re.fullmatch(r"PMC[1-9]\d*", value) else ""
    if namespace == "arxiv":
        value = re.sub(r"^(?:arxiv\s*:\s*|https?://arxiv\.org/(?:abs|pdf)/)", "", value, flags=re.I)
        value = value.removesuffix(".pdf").casefold()
        pattern = r"(?:\d{4}\.\d{4,5}|[a-z][a-z.\-]+/\d{7})(?:v\d+)?"
        return value if re.fullmatch(pattern, value) else ""
    if namespace.startswith("local."):
        return value
    return ""


def date_text(value):
    if isinstance(value, dict):
        parts = value.get("date-parts")
        if isinstance(parts, list) and parts and isinstance(parts[0], list) and parts[0]:
            try:
                return "-".join(f"{int(part):0{4 if i == 0 else 2}d}" for i, part in enumerate(parts[0]))
            except (TypeError, ValueError):
                return ""
        return plain(value.get("date-time"))
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return plain(value)


def date_span(text):
    match = re.fullmatch(r"(\d{4})(?:-(\d{2})(?:-(\d{2})(?:T\S+)?)?)?", text)
    if not match:
        return None
    year, month, day = [int(item) if item else None for item in match.groups()]
    try:
        lo = date(year, 1 if month is None else month, 1 if day is None else day)
        hi_month = 12 if month is None else month
        hi = date(year, hi_month, monthrange(year, hi_month)[1] if day is None else day)
    except (ValueError, OverflowError):
        return None
    return lo, hi


def author_names(value):
    if isinstance(value, list):
        return [name for person in value if (name := author_name(person))]
    return [name for segment in plain(value).split(";") if (name := plain(segment))]


def author_name(value):
    if isinstance(value, dict):
        return plain(value.get("fullName") or value.get("name")) or plain([
            value.get("given") or value.get("firstName"), value.get("family") or value.get("lastName")
        ])
    return plain(value)


def normalize_row(original, locator, source, fields=None):
    row = dict(original)
    for name, path in (fields or {}).items():
        try:
            row[name] = pointer(original, path)
        except (KeyError, IndexError, TypeError):
            row[name] = None
    raw_ids = {key: value for key, value in dict(row.get("identifiers") or {}).items() if value}
    supplied_ids = [(key.casefold(), value) for key, value in raw_ids.items()]
    for key in ("doi", "pmid", "pmcid", "arxiv"):
        for label in (key, key.upper()):
            if value := row.get(label):
                raw_ids.setdefault(label, value)
                supplied_ids.append((key, value))
    # A DOI resolver URL identifies this work. Do not mine links, prose,
    # cited DOIs or generic landing-page paths for identifiers.
    for label in ("url", "URL", "doi_url"):
        url = plain(row.get(label))
        if re.match(r"^https?://(?:dx\.)?doi\.org/10\.\d{4,9}/", url, re.I):
            supplied_ids.append(("doi", url))
            raw_ids[label] = url
        elif re.fullmatch(r"https?://pubmed\.ncbi\.nlm\.nih\.gov/\d+/?", url, re.I):
            supplied_ids.append(("pmid", url))
            raw_ids[label] = url
    if row.get("source") == "MED" and row.get("id"):
        raw_ids.setdefault("pmid", row["id"])
        supplied_ids.append(("pmid", row["id"]))
    if row.get("source") == "PMC" and row.get("id"):
        raw_ids.setdefault("pmcid", row["id"])
        supplied_ids.append(("pmcid", row["id"]))
    ids, problems = {}, []
    for key, value in supplied_ids:
        parsed = identifier(key, value)
        if parsed:
            if key in ids and ids[key] != parsed:
                problems.append(f"conflicting_{key}")
                continue
            ids[key] = parsed
        else:
            problems.append(f"unrecognized_{key}")
    titles = row.get("title") or row.get("articleTitle")
    if isinstance(titles, list):
        titles = next((item for item in titles if plain(item)), "")
    authors = author_names(row.get("authors") or row.get("author") or (
        (row.get("authorList") or {}).get("author") if isinstance(row.get("authorList"), dict) else None
    ))
    supplied_first = row.get("first_author") or row.get("firstAuthor")
    first = author_name(supplied_first) or (authors[0] if authors else "")
    if not authors and row.get("authorString"):
        authors = [piece.strip() for piece in plain(row["authorString"]).split(",") if piece.strip()]
        first = first or (authors[0] if authors else "")
    dates = {
        "published": date_text(row.get("published") or row.get("firstPublicationDate") or row.get("publication_date") or row.get("date") or row.get("issued") or row.get("year") or row.get("pubYear")),
        "online": date_text(row.get("online") or row.get("published-online")),
        "print": date_text(row.get("print") or row.get("published-print")),
        "indexed": date_text(row.get("indexed")),
        "imported": date_text(row.get("imported")),
    }
    spans = {key: date_span(value) for key, value in dates.items() if value}
    problems.extend(f"invalid_date:{key}" for key, span in spans.items() if span is None)
    explicit_year = date_span(date_text(row.get("year") or row.get("pubYear")))
    year = (spans.get("published") or explicit_year or [None])[0]
    declared_type = row.get("record_type") or row.get("type") or row.get("pubType")
    if not declared_type and isinstance(row.get("pubTypeList"), dict):
        declared_type = row["pubTypeList"].get("pubType")
    kind = normalized([declared_type, row.get("subtype"), row.get("version_type")])
    version = ("preprint" if "preprint" in kind or "预印本" in kind else
               "posted" if kind in {"posted content", "working paper"} or kind.startswith("posted content ") else
               "published" if any(word in kind for word in ("journal article", "version of record", "正式版", "期刊论文"))
               else "unknown")
    abstract = plain(row.get("abstract") or row.get("abstractText"))
    raw_keywords = row.get("keywords") or row.get("subject") or []
    if isinstance(row.get("keywordList"), dict):
        raw_keywords = raw_keywords or row["keywordList"].get("keyword")
    keywords = [plain(item.get("term") if isinstance(item, dict) else item) for item in (
        raw_keywords if isinstance(raw_keywords, list) else [raw_keywords]
    )]
    references = []
    for index, entry in enumerate(row.get("reference") or []):
        doi = identifier("doi", entry.get("DOI")) if isinstance(entry, dict) else ""
        if doi:
            references.append({"target": f"doi:{doi}", "index": index})
    return {
        "record_type": plain(declared_type), "version": version,
        "record_id": plain(row.get("record_id") or row.get("ref_id") or row.get("paper_id") or row.get("id")),
        "locator": locator, "origin_locator": plain(row.get("locator") or row.get("evidence")),
        "source": source, "ids": ids, "raw_ids": raw_ids, "title": plain(titles),
        "authors": authors, "first_author": first, "year": year.year if year else None,
        "dates": {key: value for key, value in dates.items() if value},
        "venue": plain(row.get("venue") or row.get("journalTitle") or row.get("container-title")),
        "abstract": abstract, "keywords": [term for term in keywords if term],
        "url": plain(row.get("url") or row.get("URL")),
        "eligibility": plain(row.get("eligibility")), "reason": plain(row.get("reason") or row.get("inclusion_reason")),
        "publication_status": plain(row.get("publication_status") or row.get("notice_status")) or "unknown",
        "access": plain(row.get("access") or row.get("full_text_access")) or "unknown",
        "problems": sorted(set(problems)), "references": references,
        "identifier_observations": [{"namespace": key, "value": value} for key, value in supplied_ids],
    }


class EvidenceStore:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.files = {}
        self._contents = {}

    def path(self, relative):
        relative = Path(relative)
        if relative.is_absolute():
            raise ValueError("evidence paths must be relative to --root")
        candidate = (self.root / relative).resolve()
        if not candidate.is_relative_to(self.root):
            raise ValueError("evidence path leaves --root")
        return candidate

    def read(self, relative):
        path = self.path(relative)
        key = path.relative_to(self.root).as_posix()
        if key not in self._contents:
            data = path.read_bytes()
            self.files[key] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
            self._contents[key] = data.decode("utf-8-sig")
        return key, self._contents[key]

    def page(self, spec):
        if "rows" in spec:
            if not spec.get("locator") or not isinstance(spec["rows"], list):
                raise ValueError("inline rows need a locator and a list")
            return [(f"{spec['locator']} [row {i + 1}]", row) for i, row in enumerate(spec["rows"])]
        key, body = self.read(spec["path"])
        file_type = spec.get("format") or Path(key).suffix.lower().lstrip(".")
        if file_type in {"csv", "tsv"}:
            reader = csv.DictReader(io.StringIO(body, newline=""), delimiter="\t" if file_type == "tsv" else ",")
            if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
                raise ValueError("table needs unique column headers")
            return [(f"{key}#record={i + 1}", item) for i, item in enumerate(reader)]
        if file_type in {"jsonl", "ndjson"}:
            items = []
            for i, line in enumerate(body.splitlines(), 1):
                if line.strip():
                    try:
                        items.append((f"{key}#line={i}", json.loads(line)))
                    except ValueError:
                        items.append((f"{key}#line={i}", None))
            return items
        if file_type != "json":
            raise ValueError(f"unsupported record format {file_type!r}")
        document = json.loads(body)
        location = spec.get("at")
        if spec.get("database") == "pubmed" and isinstance(document,dict) and "esearchresult" in document:
            ids = pointer(document,"/esearchresult/idlist")
            if not isinstance(ids,list) or any(not identifier("pmid",v) for v in ids):
                raise ValueError("invalid PubMed ESearch response")
            return [(f"{key}#/esearchresult/idlist/{i}", {"pmid":item}) for i,item in enumerate(ids)]
        if location is None:
            location = self.default_location(document)
        rows = pointer(document, location)
        if isinstance(rows, dict) and (spec.get("singleton") or location == "/message"):
            return [(f"{key}#{location}", rows)]
        if not isinstance(rows, list):
            raise ValueError("record selector did not resolve to a list")
        return [(f"{key}#{location}/{i}", row) for i, row in enumerate(rows)]

    @staticmethod
    def default_location(document):
        if isinstance(document, list):
            return ""
        if not isinstance(document, dict):
            raise ValueError("record JSON must be an object or array")
        for location in ("/message/items", "/resultList/result", "/records", "/items", "/results"):
            try:
                if isinstance(pointer(document, location), list):
                    return location
            except (KeyError, TypeError):
                continue
        if isinstance(document.get("message"), dict) and document["message"].get("DOI"):
            return "/message"
        raise ValueError("unrecognized record container, supply an explicit JSON pointer")

    def pages(self, specs, source, normalize=True):
        rows, errors = [], []
        seen = set()
        for spec in specs:
            try:
                page = self.page(spec)
            except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
                errors.append({"location": spec.get("path", spec.get("locator")), "issue": str(error)})
                continue
            for locator, row in page:
                if locator in seen:
                    errors.append({"location": locator, "issue": "duplicate evidence page or selector overlap"})
                    continue
                seen.add(locator)
                if not isinstance(row, dict) or None in row:
                    errors.append({"location": locator, "issue": "malformed record"})
                    continue
                try:
                    item = normalize_row(row, locator, source, spec.get("fields")) if normalize else {**row, "row_locator": locator}
                except (TypeError, ValueError, KeyError) as error:
                    errors.append({"location": locator, "issue": f"invalid record: {error}"})
                    continue
                rows.append(item)
        return rows, errors

    def page_details(self, specs):
        details = []
        for spec in specs:
            locator = spec.get("path", spec.get("locator"))
            entry = {"locator": locator, "page": spec.get("page"), "at": spec.get("at")}
            if "path" in spec and (spec.get("format") or Path(locator).suffix.lower().lstrip(".")) == "json":
                try:
                    location, body = self.read(locator)
                    document = json.loads(body)
                    entry["sha256"] = self.files[location]["sha256"]
                    if isinstance(document, dict):
                        entry["reported_total"] = document.get("hitCount")
                        if spec.get("database") == "pubmed" and "esearchresult" in document:
                            result = document["esearchresult"]
                            entry.update(reported_total=int(result["count"]),offset=int(result["retstart"]),
                                         source_warning=result.get("warninglist"),translation=result.get("querytranslation"))
                        message = document.get("message")
                        if isinstance(message, dict) and "total-results" in message:
                            entry["reported_total"] = message["total-results"]
                        entry["next_page_token_present"] = bool(document.get("nextCursorMark") or (
                            isinstance(message, dict) and message.get("next-cursor")))
                except (OSError, ValueError, TypeError, KeyError):
                    pass  # The primary page reader records the error.
            details.append(entry)
        return details
