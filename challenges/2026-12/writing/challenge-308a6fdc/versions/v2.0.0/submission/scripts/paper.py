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
CLAIM_STATUS = {"direct", "derived", "limited", "conflict", "missing"}
ISSUE_KINDS = {"missing_material", "cannot_determine", "conflict", "execution_error", "manual_confirmation"}
MEASURE = re.compile(
    rf"(?<![0-9A-Za-z_.])({NUMBER})(?:\s*±\s*({NUMBER}))?\s*"
    r"(percentage points?|个百分点|%|°[CF]|[kMGmμn]?Pa|[kMGmμn]?Hz|[kcmμn]?m(?:/[sm])?|"
    r"[kmμn]?g|[mμn]?s|min|h|K|[mμn]?L|[mμn]?mol(?:/L)?|毫秒|微秒|分钟|秒|小时)(?![a-zA-Z0-9/])")
UNCERTAINTY = re.compile(r"\b(?:SD|SEM|SE)\b|标准差|标准误(?:差)?", re.I)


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


def measurements(text):
    for match in MEASURE.finditer(norm(text)):
        mean, error, unit = match.groups()
        try:
            value = decimal(mean)
            spread = decimal(error) if error else None
        except DecimalException:
            continue
        unit = {"毫秒": "ms", "微秒": "μs", "秒": "s", "分钟": "min", "小时": "h",
                "个百分点": "pp", "percentage point": "pp", "percentage points": "pp"}.get(unit, unit)
        yield value, spread, unit, match.group()


def compare_measures(sentence, source):
    """Surface transcription conflicts, never infer an error model or convert units."""
    observed = list(measurements(source))
    for value, spread, unit, printed in measurements(sentence):
        candidates = [item for item in observed if item[0] == value]
        if not candidates:
            continue
        if not any(item[2] == unit for item in candidates):
            yield f"unit: {printed} vs source {candidates[0][3]}"
        if spread is not None and all(item[1] is not None and item[1] != spread for item in candidates):
            yield f"uncertainty pairing: {printed} vs source {candidates[0][3]}"
    def kinds(text):
        return {"SD" if item.upper() in ("SD", "标准差") else "SE" for item in UNCERTAINTY.findall(text)}
    before, after = kinds(source), kinds(sentence)
    if before and after and before.isdisjoint(after):
        yield f"error definition: manuscript {sorted(after)} vs source {sorted(before)}"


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


def brief(args, inventory):
    """Print the actual task and compact, copyable locations in one read."""
    budget = 14000
    for entry in sorted(inventory, key=lambda e: e["kind"] == "material"):
        name = entry["file"]
        print(f"\n[{name}] {entry['status']} {entry['index'] or ''} {entry['hint']}")
        if name == "case.json" and entry["sha256"]:
            with (args.input / name).open(encoding="utf-8-sig") as stream:
                raw = stream.read(5001)
            print(raw[:5000] + ("\n… read full case.json" if len(raw) > 5000 else ""))
            continue
        if not entry["index"]:
            continue
        remaining = 4500 if entry["kind"] == "instruction" else min(budget, 2400)
        with (args.work / entry["index"]).open(encoding="utf-8") as stream:
            for line in stream:
                item = json.loads(line)
                if "/col:" in item["at"] and item["at"].startswith(("row:", "table:")):
                    continue
                line = f"{name}@{item['at']} {item['text']}"
                if len(line) > remaining:
                    print(line[:max(0, remaining)] + "… see index or original")
                    break
                print(line)
                remaining -= len(line)
                if entry["kind"] == "material":
                    budget -= len(line)


def evidence_rows(value):
    if isinstance(value, dict):
        if any(key in value for key in ("sentence", "claim", "text")):
            yield value
        for item in value.values():
            yield from evidence_rows(item)
    elif isinstance(value, list):
        for item in value:
            yield from evidence_rows(item)


def read_native(audit, result, files):
    """Reuse the author's own evidence mappings, leaving the output schema intact."""
    audit.inventory()
    docs = {name: norm(audit.target_text(name)) for name in files}
    for i, row in enumerate(evidence_rows(result), 1):
        sentence = next((row[k] for k in ("sentence", "claim", "text") if nonblank(row.get(k))), "")
        refs = json.dumps(row, ensure_ascii=False)
        if not sentence or "@" not in refs:
            continue
        quotes = []
        for name, entry in audit.entries.items():
            if name + "@" not in refs or entry["kind"] == "instruction":
                continue
            _, _, anchors = audit.get_source(name)
            for tail in refs.split(name + "@")[1:]:
                anchor = re.split(r'[\s",;，；。\]\)}]', tail)[0].rstrip(".")
                if anchor not in anchors:
                    audit.risks.append(f"map {i}: verify position {name}@{anchor} in source")
                    continue
                quotes.append({"file": name, "at": anchor, "quote": anchors[anchor]})
        if not quotes:
            continue
        target = next((name for name, body in docs.items() if norm(sentence) in body), None)
        if not target:
            audit.risks.append(f"map {i}: wording differs from manuscript: {sentence[:100]}")
            continue
        source = "\n".join(item["quote"] for item in quotes)
        audit.risks.extend(f"map {i}: {warning}" for warning in compare_measures(sentence, source))
        if dois(sentence) - dois(source):
            audit.risks.append(f"map {i}: verify DOI against the cited position")
        audit.verified.append({"target": target, "text": sentence, "evidence": quotes})
    if not audit.verified:
        audit.risks.append("No verbatim sentence and indexed position paired automatically. Review native evidence manually.")


OBSERVATIONAL = re.compile(r"non[ -]?random|not random|observational|retrospective|cross-sectional|观察性|非随机|回顾性|横断面", re.I)
UNMEASURED = re.compile(r"unmeasured|not (?:measured|recorded|collected)|未(?:测|记录|收集|观测)", re.I)
OVERCLAIM = re.compile(r"\b(?:this|the|our) (?:benefit|protection|advantage|gain)\b|"
                       r"\b(?:because|caused|explains?|attributable to|resulted in|led to|driven by|"
                       r"reflects? [\w -]{0,30}confounding|is confounded)\b|归因于|导致|证明了|这一获益|这种改善", re.I)


def observation_times(text):
    """Normalize follow-up units but do not equate calendar months and fixed day counts."""
    unit = r"(?:hours?|days?|weeks?|months?|years?)\b|小时|天|日|周|个?月|年"
    aliases = {"天":"day", "日":"day", "小时":"hour", "周":"week", "月":"month", "个月":"month", "年":"year"}
    for m in re.finditer(rf"(\d+(?:\.\d+)?)[\s‐‑-]*({unit})|\b({unit})[\s‐‑-]*(\d+(?:\.\d+)?)", norm(text), re.I):
        key = (m[2] or m[3]).lower().rstrip("s")
        yield (decimal(m[1] or m[4]), aliases.get(key, key)), m[0]


def review_inference(audit, name):
    """Check study-specific evidence against prose, excluding references and future proposals."""
    if Path(name).suffix.lower() == ".json" or name not in audit.targets:
        return
    body = re.split(r"(?im)^(?:#+\s*)?(?:References|Bibliography|参考文献)\s*$", audit.targets[name])[0]
    study = {}
    for row in audit.verified:
        if row["target"] != name:
            continue
        for src in row["evidence"]:
            if src.get("role", "content") == "content":
                study.setdefault(src["file"], {})[src["at"]] = src["quote"]
    observational = {f:lines for f,lines in study.items() if OBSERVATIONAL.search(" ".join(lines.values()))}
    if not observational:
        return
    sentences = re.split(r"(?<=[.!?。！？])\s+|(?<=[。！？])|\n", body)
    actual = " ".join(s for s in sentences if not re.search(r"\b(?:would|propose|future|should|could test)\b|拟开展|未来|建议",s,re.I))
    seen = dict(observation_times(actual))
    for filename, lines in observational.items():
        windows = {key:(label, at) for at, quote in lines.items() for key,label in observation_times(quote)}
        for key, (label, at) in list(windows.items())[:4]:
            if key not in seen:
                audit.risks.append(f"{name}: verify observation window {label} from {filename}@{at}. State the actual endpoint time in the result, separate from proposed tests.")
        if not OBSERVATIONAL.search(actual):
            audit.risks.append(f"{name}: identify the observational design or nonrandom assignment in the manuscript ({filename}).")
        if UNMEASURED.search(" ".join(lines.values())) and not re.search(r"residual confounding|残余混杂", actual, re.I) and not UNMEASURED.search(actual):
            audit.risks.append(f"{name}: state which unmeasured factors ({filename}) could still confound the comparison in the discussion.")
    for sentence in sentences:
        match = OVERCLAIM.search(sentence)
        if match and not re.search(r"\b(?:may|might|cannot|possibly|uncertain)\b|可能|无法|不确定", sentence, re.I):
            audit.risks.append(f"{name}: review '{match[0]}'. Report the observed contrast and composition separately. Do not assume a causal mechanism or established benefit, even in a proposal.")


def inspect_draft(audit, name):
    text = audit.target_text(name)
    parts = re.split(r"(?m)^#{1,6}[ \t]+(.+?)\s*$", text)
    sizes = {}
    for heading, body in zip(parts[1::2], parts[2::2]):
        sizes[heading] = {"words": len(body.split()), "han": len(re.findall(r"[\u3400-\u9fff]", body))}
        if not body.strip():
            audit.risks.append(f"{name}: check empty section {heading}")
    pieces = re.split(r"(?im)^(?:#+[ \t]+)?(?:References|Bibliography|参考文献)\s*$", text, maxsplit=1)
    if len(pieces) == 2:
        refs = Counter(re.findall(r"(?m)^[ \t]*\[(\d+)\]", pieces[1]))
        cited = set(re.findall(r"\[(\d+)\]", pieces[0]))
        if refs and not re.search(r"\[\d+\s*[,–\-]", pieces[0]):
            for key in sorted(cited | set(refs)):
                if key not in cited or refs[key] != 1:
                    audit.risks.append(f"{name}: [{key}] cited={key in cited}, bibliography entries={refs[key]}")
    return sizes


class Audit:
    """Cache source ranges and final artifacts while reviewing the ledger."""

    def __init__(self, input_root, output_root, work_root):
        self.input = input_root
        self.output = output_root
        self.work = work_root
        self.errors = []
        self.risks = []
        self.verified = []
        self.targets = {}
        self.cache = {}
        self.entries = {}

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
            if norm(text) not in norm(self.target_text(target)):
                self.errors.append(f"{claim_id}: wording is absent from final {target}.")
        except (ValueError, OSError, BadZipFile, KeyError) as exc:
            self.errors.append(f"{claim_id}: {exc}")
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
                self.risks.append(f"{claim_id}: quantitatively unbound values {', '.join(sorted(map(str, uncovered)))}.")
        if status == "direct":
            joined = "\n".join(item["quote"] for item in material)
            self.risks.extend(f"{claim_id}: {warning}" for warning in compare_measures(text, joined))
        if SCOPE_VERDICT.search(norm(text)) and any(UNTESTED.search(norm(item["quote"])) for item in material):
            self.risks.append(f"{claim_id}: evidence describes missing evaluation. Check that the draft leaves those settings unresolved.")
        if dois(text) - dois(" ".join(item["quote"] for item in proof)):
            self.errors.append(f"{claim_id}: a DOI in the claim is absent from its evidence.")
        if len(self.errors) == start:
            self.verified.append({"id": claim_id, "target": target, "text": text, "status": status, "evidence": proof})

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
            selected = [row for row in claimed if row["target"] == filename]
            proof_dois = set().union(*(dois(source["quote"]) for row in selected for source in row["evidence"]))
            for doi in sorted(dois(text) - proof_dois):
                self.risks.append(f"{filename}: DOI {doi} has no verified supporting excerpt.")
            for index, line in enumerate(text.splitlines(), 1):
                for sentence in re.split(r"(?<=[.!?。！？])\s+|(?<=[。！？])", line):
                    if COMPARATIVE.search(sentence) and not any(
                        norm(sentence) in norm(row["text"]) for row in selected
                    ):
                        self.risks.append(f"{filename} line {index}: comparative wording without a mapped claim; verify its baseline.")
                if not METRICS.search(norm(line)):
                    continue
                covered = " ".join(row["text"] for row in selected if norm(row["text"]) in norm(line))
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


def run_audit(args):
    audit = Audit(args.input, args.output, args.work)
    artifacts = set(args.artifact) | set(args.manuscript)
    result, sizes = {}, {}
    try:
        case = load(args.input / "case.json")
        result = load(args.output / "result.json")
        audit.errors.extend(check_result(case, result))
        contract = case.get("output_contract")
        artifacts.update(case_files(contract))
        artifacts.update(result_files(result, result_schema(contract)))
    except (ValueError, OSError, TypeError, AttributeError) as exc:
        audit.errors.append(f"Cannot read the case/result contract: {exc}")
    for name in args.manuscript:
        try:
            sizes[name] = inspect_draft(audit, name)
        except (ValueError, OSError, BadZipFile, KeyError) as exc:
            audit.errors.append(str(exc))
    if args.native:
        try:
            read_native(audit, result, args.manuscript)
        except (ValueError, OSError, BadZipFile, KeyError) as exc:
            audit.errors.append(str(exc))
    else:
        audit_ledger(args, audit)
    for name in args.manuscript:
        review_inference(audit, name)
    return report_audit(args, audit, artifacts, sizes)


def audit_ledger(args, audit):
    try:
        ledger = load(args.ledger or args.output / "evidence.json")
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
        audit.scan(args.manuscript, audit.verified, changes if isinstance(changes, list) else [])
    except (ValueError, OSError, KeyError) as exc:
        audit.errors.append(f"Cannot read evidence ledger or source index: {exc}")


def report_audit(args, audit, artifacts, sizes):
    for filename in sorted(artifacts):
        try:
            path = output_path(args.output, filename)
            if not path or not path.stat().st_size:
                raise ValueError("file missing or empty")
            if path.suffix.lower() == ".docx":
                with ZipFile(path) as archive:
                    archive.getinfo("word/document.xml")
            if path.suffix.lower() == ".pdf":
                with path.open("rb") as stream:
                    if stream.read(5) != b"%PDF-":
                        raise ValueError("missing PDF signature")
        except (ValueError, OSError, KeyError, BadZipFile) as exc:
            audit.errors.append(f"{filename}: {exc}")
    status = "needs_revision" if audit.errors else "needs_review" if audit.risks else "passed"
    report = {"schema": "paper-audit/v1", "status": status, "sections": sizes,
              "errors": audit.errors, "review": audit.risks, "replayed_claims": audit.verified}
    write_json(args.work / "audit.json", report)
    print(json.dumps({**report, "replayed_claims": len(audit.verified)}, ensure_ascii=False, indent=2))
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
            command.add_argument("--brief", action="store_true", help="show task and located source passages")
        else:
            command.add_argument("--output", type=Path, default=Path("/app/output"))
            ledger = command.add_mutually_exclusive_group()
            ledger.add_argument("--ledger", type=Path)
            ledger.add_argument("--native", action="store_true", help="read mappings from result.json without a second ledger")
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
            if args.brief:
                brief(args, manifest)
                return 0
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
