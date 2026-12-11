"""Read explicitly labelled bibliographic observations from the first physical page."""

from datetime import date
import re

from identity import application, document_id, publication, stage
from pdf_pages import identifier_pattern


MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december")
MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
DATE = re.compile(rf"\b(?:(?P<m1>{MONTH})\.?\s+(?P<d1>\d{{1,2}}),?\s+(?P<y1>\d{{4}})"
                  rf"|(?P<d2>\d{{1,2}})\s+(?P<m2>{MONTH})\.?\s+(?P<y2>\d{{4}})"
                  r"|(?P<d3>\d{1,2})[.](?P<m3>\d{1,2})[.](?P<y3>\d{4}))\b", re.I)
US_SERIAL = r"\d{2}\s*/\s*\d{3}[,.]?\d{3}"
PCT_SERIAL = r"PCT\s*/\s*[A-Z]{2}\s*\d{4}\s*/\s*\d{6}"


def dates(text):
    values = []
    for match in DATE.finditer(text):
        parts = match.groupdict()
        try:
            month = parts["m1"] or parts["m2"]
            month = next(index for index, name in enumerate(MONTHS, 1) if name.startswith(month[:3].lower())) if month else int(parts["m3"])
            values.append(date(int(parts["y1"] or parts["y2"] or parts["y3"]), month,
                               int(parts["d1"] or parts["d2"] or parts["d3"])).isoformat())
        except ValueError:
            continue
    return list(dict.fromkeys(values))


def cover_observations(text, known, method):
    if not known or not identifier_pattern(known).search(text):
        return {}
    office, _, _ = publication(known)
    grant = stage(publication(known)) == "grant_document"
    lines = text.splitlines()
    observations = {}

    def record(field, value, first, last=None):
        if value:
            observations.setdefault(field, []).append({
                "value": value, "locator": {"page": 1, "field": field, "extracted_line_from": first + 1,
                                            "extracted_line_through": (first if last is None else last) + 1,
                                            "capture": method, "basis": "labelled_cover_observation"},
            })

    def near_date(field, index, before=False):
        values = dates(lines[index])
        if not values and before and index:
            values = dates(lines[index - 1])
            if len(values) == 1:
                record(field, values[0], index - 1, index)
                return
        if len(values) == 1:
            record(field, values[0], index)
            return
        if values:
            return
        following = next((j for j in range(index + 1, min(len(lines), index + 4)) if lines[j].strip()), None)
        if following is not None and len(dates(lines[following])) == 1:
            record(field, dates(lines[following])[0], index, following)
            return
        if before:
            for nearby in range(index - 2, max(-1, index - 6), -1):
                earlier = dates(lines[nearby])
                if len(earlier) == 1:
                    record(field, earlier[0], nearby, index)
                    return

    for i, line in enumerate(lines):
        date_label = r"\bdate of patent\b" if office == "US" and grant else \
            r"^(?:\(\s*43\s*\)\s*)?pub\.\s*date\b" if office == "US" else \
            r"\b(?:international publication date|veröffentlichungstag)\b"
        if re.search(date_label, line.strip(), re.I):
            near_date("document_date", i, before=office == "US")
        if re.search(r"(?i)\b(?:international filing date|anmeldetag|PCT filed)\b", line):
            near_date("filing_date", i)
        if office == "WO" and re.search(r"(?i)\binternational application number\b", line):
            found = re.search(PCT_SERIAL, " ".join(lines[i:i + 2]), re.I)
            if found:
                record("application_number", application(found[0]), i, min(i + 1, len(lines) - 1))
        if office == "US" and re.search(r"(?i)^\s*(?:\(\s*21\s*\)\s*)?(?:appl\.|application)\s*no\b", line):
            for j in range(i, min(i + 16, len(lines))):
                found = re.search(US_SERIAL, lines[j])
                if found:
                    normalized = application("US" + found[0].replace(".", ","))
                    record("application_number", normalized, i, j)
                    break
        if office == "US" and grant and re.search(r"(?i)\bprior publication data\b", line):
            for j in range(i, min(i + 4, len(lines))):
                cited = re.search(r"\bUS\s*\d{4}\s*/\s*\d{7}\s*A[129]\b", lines[j], re.I)
                if cited:
                    record("prior_publication_number", document_id(cited[0]), i, j)
                    break
        if office in {"US", "WO"} and re.search(r"(?i)\b(?:provisional application|priority data)\b", line):
            excerpt = " ".join(lines[i:i + (6 if office == "WO" else 4)])
            found = re.search(US_SERIAL, excerpt)
            country = re.search(r"(?m)^\s*US\s*$", "\n".join(lines[i + 1:i + 6])) if office == "WO" else True
            if found and country:
                value = application("US" + found[0].replace(".", ","))
                if value:
                    window_dates = dates(excerpt[found.end():])
                    record("priority", {"number": value, "date": window_dates[0] if len(window_dates) == 1 else None},
                           i, min(i + (5 if office == "WO" else 3), len(lines) - 1))
        if office == "US":
            found = re.fullmatch(rf"\s*({PCT_SERIAL})\s*", line, re.I)
            if found and i > 0:
                area = " ".join(lines[max(0, i - 15):i])
                if re.search(r"(?i)\(\s*86\s*\)|PCT\s+(?:filed|no\b)|\b371\b", area):
                    record("pct_application", application(found[1]), i)
                    if len(dates(lines[i - 1])) == 1 and re.search(r"(?i)\bPCT\s+filed\b", area):
                        record("filing_date", dates(lines[i - 1])[0], i - 1, i)
                    if i + 1 < len(lines) and re.search(r"\b371\b", area) and len(dates(lines[i + 1])) == 1:
                        record("national_stage_date", dates(lines[i + 1])[0], i, i + 1)
    return observations
