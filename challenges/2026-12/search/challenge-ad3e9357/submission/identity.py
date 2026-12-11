"""Conservative identifiers for a finite patent corpus. Never invent an alias."""

import re
import unicodedata


def folded(value):
    value = unicodedata.normalize("NFKC", str(value or "")).upper()
    return re.sub(r"[‐‑‒–—−]", "-", value).strip()


def application(value):
    """Typed application/priority field. Keep check digits and PCT namespace."""
    value = re.sub(r"[\s,]", "", folded(value))
    pct = re.fullmatch(r"PCT[/\-]?([A-Z]{2})(\d{4})[/\-]?(\d{6})", value)
    if pct:
        office, year, serial = pct.groups()
        return f"PCT/{office}{year}/{serial}"
    us = re.fullmatch(r"US(\d{2})[/\-]?(\d{6})", value)
    if us:
        series, serial = us.groups()
        return f"US{series}/{serial}"
    if value.startswith(("US", "PCT")):
        return None
    ep = re.fullmatch(r"EP(\d{8})(?:[.\-]?(\d))?", value)
    if ep:
        return f"EP{ep[1]}.{ep[2]}" if ep[2] else f"EP{ep[1]}"
    if re.fullmatch(r"[A-Z]{2}\d[\d/.-]{3,20}[\dX]", value):
        # The field supplies its role. A check digit is never dropped.
        return value.replace("-", "")
    return None


def typed_application_query(value, jurisdiction=None):
    raw = folded(value)
    if jurisdiction == "US" and re.fullmatch(r"\d{2}\s*[/\-]\s*\d{1,3}(?:,\d{3}|\d{3})", raw):
        return application("US" + raw)
    if jurisdiction is None and re.fullmatch(r"\d{2}\s*/\s*\d{3},\d{3}", raw):
        return application("US" + raw)
    return application(raw)


def publication(value):
    """Return (authority, number, kind) or None. Empty authority is a query only."""
    raw = folded(value)
    if re.match(r"^US\s*\d{2}\s*[/\-]", raw):
        return None
    value = re.sub(r"[\s,./-]", "", raw)
    match = re.fullmatch(r"([A-Z]{2})?((?:RE|PP|D|H|T)?\d{4,13})([A-Z]\d?)?", value)
    if not match:
        return None
    office, serial, kind = match.groups()
    if office in {"RE", "PP"}:
        office, serial = "", office + serial
    if office == "US":
        pregrant = {"A1", "A2", "A9", "P1", "P4", "P9"}
        if len(serial) == 11 and serial[:2] in {"19", "20"}:
            if kind and kind not in pregrant:
                return None
        elif serial.isdigit():
            # USPTO grant facsimiles print an additional zero-filled barcode ID.
            serial = serial.lstrip("0")
            if kind in pregrant or not 4 <= len(serial) <= 8:
                return None
    return office or "", serial, kind or ""


def document_id(value):
    parts = publication(value)
    return "".join(parts) if parts and all(parts) else None


def stage(parts):
    if parts is None:
        return "unknown"
    office, serial, kind = parts
    if office == "WO" and kind in {"A1", "A2", "A3", "A8", "A9"}:
        return "international_publication"
    if office == "US":
        if kind in {"A1", "A2", "A9", "P1", "P4", "P9"} and len(serial) == 11:
            return "application_publication"
        if kind in {"A", "B1", "B2", "B9", "E", "S", "S1", "P", "P2", "P3"}:
            return "grant_document"
        if re.fullmatch(r"[CF]\d", kind):
            return "post_grant_document"
    if office in {"EP", "CN", "JP", "KR", "DE", "FR", "GB", "CA", "AU"}:
        if kind in {"A", "A1", "A2"}:
            return "application_publication"
        if kind in {"B", "B1", "B2"}:
            return "grant_document"
    return "unknown"


def number_hits(value, role, records, jurisdiction=None):
    """Find exact or explicitly underspecified matches by role, preserving versions."""
    roles = {"auto", "document", "publication", "grant", "application", "priority"}
    if role not in roles:
        raise ValueError(f"Unsupported number role: {role}")
    if jurisdiction is not None:
        jurisdiction = folded(jurisdiction)
        if not re.fullmatch(r"[A-Z]{2}", jurisdiction):
            raise ValueError("Query jurisdiction must be a two-letter office")
    parts = publication(value) if role in {"auto", "document", "publication", "grant"} else None
    if parts and jurisdiction:
        parts = publication(jurisdiction + parts[1] + parts[2]) if not parts[0] else parts if parts[0] == jurisdiction else None
    raw = folded(value)
    appears_typed = raw.startswith("PCT") or bool(re.fullmatch(r"(?:US\s*\d{2}\s*[/\-]|\d{2}\s*/)\s*\d{3},?\d{3}", raw))
    app = typed_application_query(value, jurisdiction) if role in {"application", "priority"} or (role == "auto" and appears_typed) else None
    if app and jurisdiction and not app.startswith(jurisdiction) and not app.startswith("PCT/"):
        app = None
    if role == "auto" and appears_typed:
        parts = None
    hits = []
    for record in records:
        comparison = []
        observed = publication(record["document_id"])
        if parts and observed:
            office, serial, kind = parts
            known_office, known_serial, known_kind = observed
            role_matches = role not in {"publication", "grant"} or (
                role == "grant" and record["document_stage"] == "grant_document"
            ) or (role == "publication" and record["document_stage"] in {
                "application_publication", "international_publication",
            })
            if role_matches and serial == known_serial and (not office or office == known_office) and (not kind or kind == known_kind):
                match = "exact_document" if office and kind else "underspecified_document"
                comparison.append({"role": "document", "match": match, "raw": record["document_number_raw"],
                                   "evidence": record.get("evidence")})
        if app and role != "priority" and app == record["application_number"]:
            comparison.append({"role": "application", "match": "typed_application", "raw": record["application_number_raw"],
                               "evidence": record.get("application_evidence")})
        if app and role != "application":
            for item in record["priorities"]:
                if item["number"] == app:
                    comparison.append({"role": "priority", "match": "claimed_priority", "raw": item["raw"],
                                       "evidence": item["evidence"]})
        if comparison:
            hits.append({"record_id": record["record_id"], "document_id": record["document_id"], "matches": comparison})
    ambiguous = len(hits) > 1 and any(
        match["match"] == "underspecified_document" for hit in hits for match in hit["matches"]
    ) and len({hit["document_id"] for hit in hits}) > 1
    different_roles = {match["role"] for hit in hits for match in hit["matches"]}
    if role == "auto" and len(different_roles) > 1:
        ambiguous = True
    return {
        "normalized_query": app or ("".join(parts) if parts else None),
        "status": "ambiguous" if ambiguous else "matched" if hits else "no_match" if (app or parts) else "unsupported_format",
        "hits": hits,
    }
