"""Index paper inputs, audit a finished draft, and optionally render Word output."""
from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal, DecimalException
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from zipfile import BadZipFile, ZipFile

from contract import case_files, check_result, result_files, result_schema
from sources import load, local_file, prepare, sha256, word_records, write_json


NUMBER = r"[+\-−]?(?:[0-9]+(?:[,.][0-9]+)*|\.[0-9]+)(?:[eE][+\-−]?[0-9]+)?"
NUMBERS = re.compile(rf"(?<![0-9A-Za-z_.]){NUMBER}(?![0-9])")
METRICS = re.compile(
    rf"{NUMBER}\s*(?:%|℃|°C|°F|ms\b|min\b|kg\b|mm\b|cm\b|µm\b|μm\b|m/s\b|m\b|mg\b|Hz\b|"
    rf"seconds?\b|minutes?\b|hours?\b|纳秒|微秒|毫秒|秒|分钟|小时|微米|毫米|摄氏度|"
    rf"(?:(?:matched|complete|valid|retained|included)\s+)?(?:samples?|pairs?|runs?|storms?|sites?)\b)"
    rf"|\b[PNpn]\s*[=<>≤≥]\s*{NUMBER}"
)
DOI = re.compile(r"10\.\d{4,9}/[-._;()/:a-z0-9]+", re.IGNORECASE)
PRIOR_DRAFT = re.compile(r"(?:^|[_.-])(?:old|prior|draft)(?:[_.-]|$)|初稿|旧稿", re.IGNORECASE)
UNTESTED = re.compile(r"\bno (?:\w+ ){0,4}(?:validation|evaluation|assessment|testing|measurements?)\b"
                      r"|\b(?:has|have|was|were) not (?:been )?(?:tested|evaluated|assessed|measured)\b"
                      r"|未(?:开展|进行)?(?:测试|验证|评估|测量)", re.IGNORECASE)
SCOPE_VERDICT = re.compile(r"\b(?:does not|do not|fails? to|cannot) "
                            r"(?:carry over|transfer|generalize|generalise|hold) "
                            r"(?:across|beyond|outside|in other)\b|(?:无法|不能)(?:泛化|外推)至", re.IGNORECASE)
COMPARATIVE = re.compile(r"\b(?:reduc(?:e[sd]?|tion)|improv(?:e[sd]?|ement)|outperform(?:s|ed)?)\b"
                         r"|改善|降低|提高|提升", re.IGNORECASE)
UNIT_GROUPS = {
    "mm/yr": ("mm/yr", "mm/year", "毫米/年"),
    "m/s": ("m/s", "米/秒"),
    "µs": ("µs", "μs", "microsecond", "microseconds", "微秒"),
    "ms": ("ms", "millisecond", "milliseconds", "毫秒"),
    "s": ("s", "second", "seconds", "秒"),
    "min": ("min", "minute", "minutes", "分钟"),
    "h": ("h", "hour", "hours", "小时"),
    "mm": ("mm", "millimetre", "millimetres", "millimeter", "millimeters", "毫米"),
    "cm": ("cm", "centimetre", "centimetres", "厘米"),
    "m": ("m", "metre", "metres", "meter", "meters", "米"),
    "°C": ("°c", "℃", "摄氏度"), "K": ("k", "kelvin"), "%": ("%", "percent", "百分比"),
}
UNIT_ALIASES = {alias: name for name, aliases in UNIT_GROUPS.items() for alias in aliases}
UNIT_PATTERN = "|".join(re.escape(value) for value in sorted(UNIT_ALIASES, key=len, reverse=True))
TYPED_VALUES = re.compile(rf"(?<![A-Za-z0-9_.])({NUMBER})\s*({UNIT_PATTERN})(?![A-Za-z0-9_/])",
                          re.IGNORECASE)
FIGURE_LABEL = re.compile(r"(?:\bfig(?:ure)?\.?\s*|图\s*)([0-9]+[a-z]?)", re.IGNORECASE)
CLAIM_STATUS = {"direct", "derived", "limited", "conflict", "missing"}
ISSUE_KINDS = {"missing_material", "cannot_determine", "conflict", "execution_error", "manual_confirmation"}


def norm(value):
    return " ".join(unicodedata.normalize("NFKC", value).split())


def nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def decimal(value):
    text = str(value).replace("−", "-")
    if re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", text):
        text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")
    return Decimal(text)


def number_list(text):
    for token in NUMBERS.findall(norm(text)):
        try:
            yield decimal(token)
        except DecimalException:
            continue


def numbers(text):
    return set(number_list(text))


def typed_values(text):
    for value, unit in TYPED_VALUES.findall(norm(text)):
        try:
            yield decimal(value), UNIT_ALIASES[unit.casefold()]
        except DecimalException:
            continue


def markdown_tables(text):
    rows = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if line.count("|") < 2:
            if len(rows) > 2:
                yield rows
            rows = []
            continue
        columns = [item.strip() for item in re.split(r"(?<!\\)\|", line.strip("|"))]
        rows.append((number, columns))
    if len(rows) > 2:
        yield rows


def table_contrasts(text):
    """Replay explicitly named mean differences from the editable table itself."""
    for rows in markdown_tables(text):
        headings = [norm(label).strip("*").casefold() for label in rows[0][1]]
        if not all(re.fullmatch(r":?-{2,}:?", cell) for cell in rows[1][1]):
            continue
        means = {}
        for index, label in enumerate(headings):
            matched = re.fullmatch(r"(.+?) mean(?: \([^()]+\))?", label)
            if matched:
                means.setdefault(matched.group(1).strip(), []).append(index)
        for index, label in enumerate(headings):
            contrast = re.fullmatch(
                r"(.+?) (?:mean )?(?:change|difference|delta) (?:vs\.?|minus|relative to) (.+?)(?: \([^()]+\))?",
                label,
            )
            if not contrast:
                continue
            left, right = [means.get(name, []) for name in contrast.groups()]
            if len(left) != 1 or len(right) != 1 or left == right:
                continue
            for line, cells in rows[2:]:
                if len(cells) != len(headings):
                    continue
                excerpts = [re.match(rf"^({NUMBER})(.*)$", norm(cells[column]).strip("*"))
                            for column in (left[0], right[0], index)]
                if not all(excerpts) or excerpts[2].group(2).lstrip().startswith("%"):
                    continue
                try:
                    a, b, reported = (decimal(item.group(1)) for item in excerpts)
                    precision = sum(Decimal(1).scaleb(min(0, n.as_tuple().exponent)) for n in (a, b, reported)) / 2
                    if abs((a - b) - reported) > precision:
                        yield f"table line {line}: {label} is {reported}, but the displayed means give {a - b}."
                except DecimalException:
                    continue


def figure_crosscheck(material):
    """Surface competing caption and plotted values for the same figure and unit."""
    readings = {}
    for item in material:
        location = item["at"] + " " + item["quote"]
        if item.get("method") == "visual" or re.search(r"\bplot labels?\b|图面", location, re.I):
            category = "plot"
        elif re.search(r"\bcaption\b|图注", item["file"] + " " + location, re.I):
            category = "caption"
        else:
            continue
        plotted = FIGURE_LABEL.search(location) or FIGURE_LABEL.search(item["file"])
        values = set(typed_values(item["quote"]))
        if plotted and len(values) == 1:
            value, unit = values.pop()
            group = readings.setdefault((plotted.group(1).casefold(), unit), {})
            group.setdefault(category, set()).add(value)
    for (figure, unit), values in readings.items():
        if set(values) == {"caption", "plot"} and values["caption"] != values["plot"]:
            yield f"Figure {figure}: caption and plot give different {unit} values. Check the panel and measure before choosing."


def observed_numbers(evidence):
    """Count independent observed occurrences, without reusing an excerpt."""
    by_row, by_cell = {}, {}
    for item in evidence:
        if item["proof"] != "exact_excerpt":
            continue
        location = item["at"]
        row, separator, column = location.partition("/col:")
        key = (item["file"], row)
        found = Counter(number_list(item["quote"]))
        if separator and not item.get("to"):
            cells = by_cell.setdefault(key, {})
            cells[column] = cells.get(column, Counter()) | found
        else:
            by_row[key] = by_row.get(key, Counter()) | found
    totals = Counter()
    for key in by_row.keys() | by_cell.keys():
        cells = sum(by_cell.get(key, {}).values(), Counter())
        totals.update(cells | by_row.get(key, Counter()))
    return totals


def dois(text):
    return {found.group().rstrip(".;,").removesuffix(")").casefold()
            for found in DOI.finditer(text)}


def output_path(root, filename):
    """Accept output-root paths and lossless references to the same root."""
    name = filename.replace("\\", "/")
    prefix = root.resolve().as_posix().rstrip("/") + "/"
    if name.startswith(prefix):
        name = name.removeprefix(prefix)
    elif name.startswith("/app/output/") and root.resolve().as_posix() == "/app/output":
        name = name.removeprefix("/app/output/")
    path = local_file(root, name)
    if path is None and name.startswith("output/"):
        path = local_file(root, name.removeprefix("output/"))
    return path


class Audit:
    """Cache source ranges and final artifacts while reviewing the ledger."""

    def __init__(self, input_root, output_root, work_root, strict_claims=False):
        self.input = input_root
        self.output = output_root
        self.work = work_root
        self.errors = []
        self.risks = []
        self.verified = []
        self.targets = {}
        self.cache = {}
        self.entries = {}
        self.strict_claims = strict_claims

    def inventory(self):
        manifest = load(self.work / "inventory.json")["files"]
        self.entries = {entry["file"]: entry for entry in manifest}

    def target_text(self, filename):
        path = output_path(self.output, filename)
        if path is None:
            raise ValueError(f"Missing or unsafe output path {filename!r}")
        if filename not in self.targets:
            if path.suffix.lower() == ".docx":
                records, _ = word_records(path)
                text = "\n".join(value for _, value in records)
            elif path.suffix.lower() in {".md", ".txt", ".tex", ".rst", ".csv", ".tsv", ".json", ".html"}:
                text = path.read_text(encoding="utf-8-sig")
            else:
                raise ValueError(f"Cannot replay text of {filename!r}; map text in an editable file.")
            self.targets[filename] = text
        return self.targets[filename]

    def get_source(self, filename):
        if not isinstance(filename, str):
            raise ValueError("Evidence file must be a relative input path.")
        if filename not in self.cache:
            path = local_file(self.input, filename)
            entry = self.entries.get(filename)
            if path is None or not entry or not entry["sha256"]:
                raise ValueError(f"Unknown or unreadable indexed source {filename!r}.")
            if sha256(path) != entry["sha256"]:
                raise ValueError(f"{filename}: input changed after prepare. Reindex and recheck all affected evidence.")
            anchors = {}
            if entry["index"]:
                index_path = local_file(self.work, entry["index"])
                if not index_path:
                    raise ValueError(f"{filename}: index file missing. Rerun prepare.")
                if sha256(index_path) != entry.get("index_sha256"):
                    raise ValueError(f"{filename}: source index changed after prepare. Rebuild it.")
                for line in index_path.read_text(encoding="utf-8").splitlines():
                    row = json.loads(line)
                    anchors[row["at"]] = row["text"]
            self.cache[filename] = entry, list(anchors), anchors
        return self.cache[filename]

    def evidence(self, item, label):
        if not isinstance(item, dict):
            raise ValueError("Expected an evidence object.")
        filename, location, quote = (item.get(key) for key in ("file", "at", "quote"))
        entry, order, anchors = self.get_source(filename)
        method = item.get("method", "text")
        role = item.get("role", "content")
        if role not in ("content", "metadata", "instruction", "prior_draft"):
            raise ValueError(f"Unknown evidence role {role!r}.")
        if not nonblank(location) or not nonblank(quote):
            raise ValueError("Both a source location and a source excerpt or visual observation are required.")
        if method == "visual":
            if Path(filename).suffix.lower() not in {".pdf", ".docx", ".png", ".jpg", ".jpeg",
                                                     ".tif", ".tiff", ".webp", ".svg", ".bmp"}:
                raise ValueError("A visual observation must point to the actual visual source.")
            if not nonblank(item.get("region")):
                raise ValueError("Record the visible panel, axis, or specific region.")
            self.risks.append(f"{label}: visual witness at {filename} {location}; confirm by opening the image.")
            return {**item, "proof": "visual_witness", "sha256": entry["sha256"],
                    "role": "instruction" if entry["kind"] == "instruction" else role}
        if method != "text":
            raise ValueError(f"Unknown evidence method {method!r}.")
        last = item.get("to", location)
        if not isinstance(last, str) or location not in anchors or last not in anchors:
            raise ValueError(f"{filename}: anchor {location!r} or {last!r} absent from the index.")
        begin, end = order.index(location), order.index(last)
        if end < begin or end - begin > 100:
            raise ValueError("Choose a short forward span of at most 101 indexed records.")
        excerpt = norm("\n".join(anchors[key] for key in order[begin:end + 1]))
        if norm(quote) not in excerpt:
            raise ValueError(f"{filename}: excerpt cannot be replayed at {location}.")
        return {**item, "proof": "exact_excerpt", "sha256": entry["sha256"],
                "role": "instruction" if entry["kind"] == "instruction" else role}

    def claim(self, row, seen):
        if not isinstance(row, dict):
            self.errors.append("Claim must be an object.")
            return
        claim_id = row.get("id")
        if not nonblank(claim_id) or claim_id in seen:
            self.errors.append(f"Missing or duplicate claim id {claim_id!r}.")
            return
        seen.add(claim_id)
        start = len(self.errors)
        text, target, status = (row.get(key) for key in ("text", "target", "status"))
        if not nonblank(text) or not nonblank(target):
            self.errors.append(f"{claim_id}: text and target are required.")
            return
        try:
            manuscript_text = self.target_text(target)
            if norm(text) not in norm(manuscript_text):
                self.errors.append(f"{claim_id}: wording is absent from final {target}.")
        except (ValueError, OSError, BadZipFile, KeyError) as exc:
            self.errors.append(f"{claim_id}: {exc}")
            return
        if not isinstance(status, str) or status not in CLAIM_STATUS:
            self.errors.append(f"{claim_id}: unsupported claim status {status!r}.")
            return
        proof = []
        evidence = row.get("evidence", [])
        if not isinstance(evidence, list):
            self.errors.append(f"{claim_id}: evidence must be an array.")
            evidence = []
        for item in evidence:
            try:
                proof.append(self.evidence(item, claim_id))
            except (ValueError, OSError, KeyError) as exc:
                self.errors.append(f"{claim_id}: {exc}")
        material = [item for item in proof if item["role"] == "content" or status == "limited"
                    and item["role"] == "prior_draft" or row.get("kind") == "bibliography"
                    and item["role"] == "metadata"]
        if status in {"direct", "derived", "limited"} and not material:
            self.errors.append(f"{claim_id}: final assertion lacks material support of the right kind.")
        if status in {"direct", "derived"} and material and all(
            PRIOR_DRAFT.search(Path(item["file"]).stem) for item in material
        ):
            self.risks.append(f"{claim_id}: prior draft appears to be the only source; corroborate or mark the limit.")
        if status in {"conflict", "missing", "limited"} and not nonblank(row.get("boundary")):
            self.errors.append(f"{claim_id}: state the concrete limit or review question.")
        supported = set(number for item in material for number in number_list(item["quote"]))
        quantities = row.get("quantities", [])
        if not isinstance(quantities, list):
            self.errors.append(f"{claim_id}: quantities must be an array of numbers.")
            quantities = []
        calculated = self.calculations(row.get("calculations", []), observed_numbers(material), claim_id)
        for value in quantities:
            try:
                amount = decimal(value)
                if not amount.is_finite() or amount not in numbers(text):
                    self.errors.append(f"{claim_id}: listed quantity {value!r} is absent from the claim.")
                elif amount not in supported | calculated:
                    self.errors.append(f"{claim_id}: quantity {value!r} is absent from matched excerpts or calculations.")
            except DecimalException:
                self.errors.append(f"{claim_id}: invalid quantity {value!r}.")
        if status in {"direct", "derived"}:
            uncovered = numbers(" ".join(METRICS.findall(norm(text)))) - supported - calculated
            if uncovered:
                signed_errors = {value for value in uncovered if value and -value in supported} if self.strict_claims else set()
                if signed_errors:
                    self.errors.append(f"{claim_id}: values have signs opposite to the cited operands: "
                                       f"{', '.join(sorted(map(str, signed_errors)))}.")
                remaining = uncovered - signed_errors
                if remaining:
                    self.risks.append(f"{claim_id}: quantitatively unbound values {', '.join(sorted(map(str, remaining)))}.")
            source_units = {}
            for item in material:
                for value, unit in typed_values(item["quote"]):
                    source_units.setdefault(value, set()).add(unit)
            for value, unit in dict.fromkeys(typed_values(text)):
                candidates = source_units.get(value)
                if candidates and unit not in candidates:
                    notes = self.errors if self.strict_claims and len(candidates) == 1 else self.risks
                    notes.append(f"{claim_id}: {value} {unit} differs from source units "
                                 f"{', '.join(sorted(candidates))}; verify the quantity or conversion.")
        if SCOPE_VERDICT.search(norm(text)) and any(UNTESTED.search(norm(item["quote"])) for item in material):
            self.risks.append(f"{claim_id}: evidence describes missing evaluation. Check that the draft leaves those settings unresolved.")
        if dois(text) - dois(" ".join(item["quote"] for item in proof)):
            self.errors.append(f"{claim_id}: a DOI in the claim is absent from its evidence.")
        if row.get("kind") != "bibliography" and dois(text):
            bibliography = {item["file"] for item in proof
                            if item["role"] == "metadata" and dois(item["quote"]) & dois(text)}
            if bibliography and bibliography.isdisjoint(item["file"] for item in material):
                self.risks.append(f"{claim_id}: DOI is tied to a bibliographic record. Check body evidence from that work.")
        self.risks.extend(f"{claim_id}: {message}" for message in figure_crosscheck(material))
        parallels = row.get("parallel", [])
        checked_parallels = []
        if not isinstance(parallels, list):
            self.errors.append(f"{claim_id}: parallel must be an array of equivalent claim sentences.")
        else:
            primary_values, primary_units = numbers(text), set(typed_values(text))
            for translation in parallels:
                if not nonblank(translation) or norm(translation) not in norm(manuscript_text):
                    self.errors.append(f"{claim_id}: equivalent-language line is absent from the draft.")
                    continue
                translated_units = set(typed_values(translation))
                if numbers(translation) != primary_values or (
                    primary_units and translated_units and translated_units != primary_units
                ):
                    notes = self.errors if self.strict_claims else self.risks
                    notes.append(f"{claim_id}: equivalent-language statements disagree on signed values or units.")
                elif translated_units == primary_units:
                    checked_parallels.append(translation)
        if len(self.errors) == start:
            verified = {"id": claim_id, "target": target, "text": text, "status": status, "evidence": proof}
            if checked_parallels:
                verified["parallel"] = checked_parallels
            self.verified.append(verified)

    def calculations(self, items, source_values, claim_id):
        results = Counter()
        if not isinstance(items, list):
            self.errors.append(f"{claim_id}: calculations must be an array.")
            return set()
        for record in items:
            try:
                op, operands, expected = record["op"], [decimal(v) for v in record["operands"]], decimal(record["value"])
                if not all(value.is_finite() for value in (*operands, expected)):
                    raise ValueError("nonfinite operands or value")
                if not Counter(operands) <= source_values + results:
                    raise ValueError("operand occurrences lack distinct indexed observations or prior calculations")
                if op == "count" and operands:
                    answer = Decimal(len(operands))
                elif op == "sum" and operands:
                    answer = sum(operands, Decimal(0))
                elif op == "mean" and operands:
                    answer = sum(operands) / len(operands)
                elif op == "product" and len(operands) == 2:
                    answer = operands[0] * operands[1]
                elif op in {"difference", "ratio", "percent_change"} and len(operands) == 2:
                    left, right = operands
                    answer = left - right if op == "difference" else left / right
                    if op == "percent_change":
                        answer = (answer - 1) * 100
                else:
                    raise ValueError("unknown or ill-formed calculation")
                places = record.get("places")
                if places is not None:
                    if type(places) is not int or not 0 <= places <= 12:
                        raise ValueError("places must be an integer from 0 to 12")
                    answer = answer.quantize(Decimal(1).scaleb(-places))
                if answer != expected:
                    raise ValueError(f"arithmetic gives {answer}, ledger reports {expected}")
                results.update((answer,))
            except (KeyError, TypeError, ValueError, DecimalException) as exc:
                self.errors.append(f"{claim_id}: invalid calculation: {exc}")
        return set(results)

    def scan(self, sections, claimed, changes):
        """Flag unmapped measured values and DOI strings in editable manuscripts."""
        for filename in sections:
            try:
                text = self.target_text(filename)
            except (ValueError, OSError, BadZipFile, KeyError) as exc:
                self.errors.append(str(exc))
                continue
            if Path(filename).suffix.lower() == ".md":
                self.errors.extend(f"{filename} {issue}" for issue in table_contrasts(text))
            selected = [row for row in claimed if row["target"] == filename]
            mapped = [norm(passage) for row in selected for passage in (row["text"], *row.get("parallel", []))]
            proof_dois = set().union(*(dois(source["quote"]) for row in selected for source in row["evidence"]))
            for doi in sorted(dois(text) - proof_dois):
                self.risks.append(f"{filename}: DOI {doi} has no verified supporting excerpt.")
            for index, line in enumerate(text.splitlines(), 1):
                for sentence in re.split(r"(?<=[.!?。！？])\s+|(?<=[。！？])", line):
                    if COMPARATIVE.search(sentence) and not any(norm(sentence) in passage for passage in mapped):
                        self.risks.append(f"{filename} line {index}: comparative wording without a mapped claim; verify its baseline.")
                if not METRICS.search(norm(line)):
                    continue
                covered = " ".join(passage for passage in mapped if passage in norm(line))
                unmapped = numbers(" ".join(METRICS.findall(norm(line)))) - numbers(covered)
                if unmapped:
                    self.risks.append(f"{filename} line {index}: unmapped measured value(s) "
                                      + ", ".join(sorted(map(str, unmapped))) + ".")
            for row in changes:
                if not isinstance(row, dict):
                    continue
                retired = row.get("retired", [])
                if isinstance(retired, list):
                    for phrase in retired:
                        if nonblank(phrase) and norm(phrase).casefold() in norm(text).casefold():
                            self.risks.append(f"{filename}: retired wording {phrase!r} remains in the new manuscript.")


def verify_artifact(root, filename):
    path = output_path(root, filename)
    if not path or not path.stat().st_size:
        raise ValueError("file missing or empty")
    if path.suffix.lower() == ".docx":
        records, hint = word_records(path)
        if not any(value.strip() for _, value in records) and not hint:
            raise ValueError("Word document has no readable content")
    if path.suffix.lower() == ".pdf":
        with path.open("rb") as stream:
            if stream.read(5) != b"%PDF-":
                raise ValueError("missing PDF signature")
    if path.suffix.lower() == ".png":
        with path.open("rb") as stream:
            if stream.read(8) != b"\x89PNG\r\n\x1a\n":
                raise ValueError("missing PNG signature")
    return path


def apply_ledger(audit, ledger, manuscripts):
    if not isinstance(ledger, dict):
        raise ValueError("evidence.json must be an object.")
    audit.inventory()
    claims = ledger.get("claims")
    if not isinstance(claims, list) or not claims:
        audit.errors.append("Evidence ledger requires a claims array. For an evidence-free partial run, explain the gap.")
    else:
        seen = set()
        for row in claims:
            audit.claim(row, seen)
    for key in ("changes", "issues"):
        rows = ledger.get(key)
        if not isinstance(rows, list):
            audit.errors.append(f"Evidence ledger requires an array named {key}.")
            continue
        for index, row in enumerate(rows, 1):
            if not isinstance(row, dict):
                audit.errors.append(f"{key}[{index}]: expected an object.")
            elif key == "changes" and (not all(nonblank(row.get(field)) for field in ("before", "reason"))
                                       or not isinstance(row.get("after"), str)):
                audit.errors.append(f"{key}[{index}]: change requires before, after and reason.")
            elif key == "issues" and (not isinstance(row.get("kind"), str) or row["kind"] not in ISSUE_KINDS
                                      or not nonblank(row.get("detail"))):
                audit.errors.append(f"{key}[{index}]: issue requires a recognized kind and specific detail.")
    changes = ledger.get("changes")
    audit.scan(manuscripts, audit.verified, changes if isinstance(changes, list) else [])


def save_audit(audit):
    status = "needs_revision" if audit.errors else "needs_review" if audit.risks else "passed"
    report = {"schema": "paper-audit/v1", "status": status,
              "errors": audit.errors, "review": list(dict.fromkeys(audit.risks)), "replayed_claims": audit.verified}
    write_json(audit.work / "audit.json", report)
    return {**report, "replayed_claims": len(audit.verified)}


def run_audit(args):
    audit = Audit(args.input, args.output, args.work)
    artifacts = set(args.artifact) | set(args.manuscript)
    try:
        case = load(args.input / "case.json")
        result = load(args.output / "result.json")
        audit.errors.extend(check_result(case, result))
        contract = case.get("output_contract")
        artifacts.update(case_files(contract))
        artifacts.update(result_files(result, result_schema(contract)))
    except (ValueError, OSError, TypeError, AttributeError) as exc:
        audit.errors.append(f"Cannot read the case/result contract: {exc}")
    try:
        ledger = load(args.ledger or args.output / "evidence.json")
        apply_ledger(audit, ledger, args.manuscript)
    except (ValueError, OSError, KeyError) as exc:
        audit.errors.append(f"Cannot read evidence ledger or source index: {exc}")
    for filename in sorted(artifacts):
        try:
            verify_artifact(args.output, filename)
        except (ValueError, OSError, KeyError, BadZipFile) as exc:
            audit.errors.append(f"{filename}: {exc}")
    print(json.dumps(save_audit(audit), ensure_ascii=False, indent=2))
    return 2 if audit.errors else 0


def render(args):
    """Convert Markdown when requested, then export a real preview of the saved Word file."""
    docx, pdf = args.docx.resolve(), args.pdf.resolve()
    if docx.suffix.lower() != ".docx" or pdf.suffix.lower() != ".pdf":
        raise ValueError("The render command requires a .docx path and a .pdf path.")
    docx.parent.mkdir(parents=True, exist_ok=True)
    pdf.parent.mkdir(parents=True, exist_ok=True)
    if args.markdown:
        pandoc = shutil.which("pandoc")
        if not pandoc:
            raise ValueError("Pandoc is required to convert Markdown. Alternatively pass an existing DOCX.")
        with tempfile.TemporaryDirectory(dir=docx.parent) as directory:
            candidate = Path(directory) / "editable.docx"
            command = [pandoc, "--from=markdown", "--to=docx", str(args.markdown.resolve(strict=True)),
                       "--output", str(candidate)]
            if args.reference_doc:
                command.extend(("--reference-doc", str(args.reference_doc.resolve(strict=True))))
            subprocess.run(command, check=True, capture_output=True, timeout=45)
            with ZipFile(candidate) as archive:
                archive.getinfo("word/document.xml")
            candidate.replace(docx)
    if not docx.is_file():
        raise ValueError("The editable DOCX is missing.")
    engine = shutil.which("soffice") or shutil.which("libreoffice")
    if not engine:
        raise ValueError("Word file exists, but no LibreOffice command is available for a PDF preview.")
    with tempfile.TemporaryDirectory(dir=pdf.parent) as directory:
        root = Path(directory)
        command = [engine, "-env:UserInstallation=" + (root / "profile").as_uri(), "--headless",
                   "--convert-to", "pdf:writer_pdf_Export", "--outdir", str(root), str(docx)]
        subprocess.run(command, check=True, capture_output=True, timeout=80)
        candidate = root / docx.with_suffix(".pdf").name
        if not candidate.is_file() or candidate.stat().st_size < 1000:
            raise ValueError("LibreOffice did not produce a nonempty PDF preview.")
        with candidate.open("rb") as stream:
            if stream.read(5) != b"%PDF-":
                raise ValueError("LibreOffice output does not open as PDF.")
        candidate.replace(pdf)
    print(json.dumps({"docx": str(docx), "pdf": str(pdf)}, ensure_ascii=False))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for mode in ("prepare", "audit"):
        command = modes.add_parser(mode)
        command.add_argument("--input", type=Path, default=Path("/input"))
        command.add_argument("--work", type=Path, default=Path("/app/work/paper-write"))
        if mode == "prepare":
            command.add_argument("--seconds", type=int, default=90)
        else:
            command.add_argument("--output", type=Path, default=Path("/app/output"))
            command.add_argument("--ledger", type=Path)
            command.add_argument("--manuscript", action="append", default=[])
            command.add_argument("--artifact", action="append", default=[])
    renderer = modes.add_parser("render")
    renderer.add_argument("--markdown", type=Path)
    renderer.add_argument("--reference-doc", type=Path)
    renderer.add_argument("--docx", type=Path, required=True)
    renderer.add_argument("--pdf", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.mode == "prepare":
            manifest = prepare(args.input, args.work, args.seconds)
            print(json.dumps({"inventory": str(args.work / "inventory.json"),
                              "files": [{k: entry[k] for k in ("file", "index", "status", "records")}
                                        for entry in manifest]}, ensure_ascii=False, indent=2))
            return 0
        return run_audit(args) if args.mode == "audit" else render(args)
    except (ValueError, OSError, RuntimeError, KeyError, subprocess.SubprocessError, BadZipFile) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
