"""Index paper inputs, audit a finished draft, and optionally render Word output."""
from __future__ import annotations

import argparse
import csv
import io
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


# Match an explicit value and its object together. A shared digit is not a shared result.
CODE = r"(?<![A-Za-z0-9_-])(?=[A-Za-z0-9_-]*[0-9])[A-Z][A-Za-z0-9_-]*(?![A-Za-z0-9_-])"
UNIT = r"°[CF]|%|ms|[kMG]?Hz|[μmnk]?m|[kmμ]?g|[kMG]?Pa|[μn]?s|[mk]?W|[mk]?V|[kM]?J|毫秒|毫米|秒|摄氏度"
AMOUNT = rf"({NUMBER})\s*({UNIT})(?![A-Za-z0-9/])"
FOR_CODE = re.compile(rf"{AMOUNT}\s+(?:for|with|on|in)\s+({CODE})")
BY_CODE = re.compile(rf"({CODE})(?:\s*(?:[:=：]|was|at|为|耗时|measured|took)\s*|\s+){AMOUNT}")


def paired_values(line):
    for amount, unit, label in FOR_CODE.findall(norm(line)):
        yield label, unit, decimal(amount)
    for label, amount, unit in BY_CODE.findall(norm(line)):
        yield label, unit, decimal(amount)


def check_locations(audit, result):
    """Check explicit line numbers without requiring an intermediate citation format."""
    evidence = json.dumps(result, ensure_ascii=False)
    for path in sorted(audit.input.glob("*")):
        if path.name not in evidence or path.is_symlink() or not path.is_file():
            continue
        if path.suffix.lower() not in {".md", ".txt", ".tex", ".rst", ".bib"} or path.stat().st_size > 300000:
            continue
        try:
            n = len(path.read_text(encoding="utf-8-sig").splitlines())
        except (OSError, UnicodeError):
            continue
        pattern = (re.escape(path.name) + r"\s*(?:[@#: ]*(?:lines?[:. ]*|L|第)|:)\s*"
                   r"(\d+(?:\s*(?:[,，、–—-]|and|to|至)\s*(?:L)?\d+)*)(?![\d.]\d)")
        bad = {int(i) for group in re.findall(pattern,evidence,re.I) for i in re.findall(r"\d+",group)
               if not 1 <= int(i) <= n}
        if bad:
            audit.risks.append(f"{path.name}: lines {sorted(bad)} outside 1..{n}. Verify locations against the file.")


def read_proofs(audit, manuscripts, artifacts):
    """Surface localized disagreements. No edits or assumptions about which section is correct."""
    values, sizes = {}, {}

    def add(label, unit, value, at):
        values.setdefault((label, unit), {}).setdefault(value, at)

    def collect(path, name):
        if path.suffix.lower() in {".csv", ".tsv"}:
            with path.open(encoding="utf-8-sig", newline="") as stream:
                table = csv.reader(stream, delimiter="\t" if path.suffix.lower() == ".tsv" else ",")
                header = next(table, [])
                cols = [re.search(rf"[\[(]({UNIT})[\])]\s*$", norm(h)) for h in header]
                for i, row in enumerate(table, 2):
                    if i > 20000:
                        break
                    if not row or not re.fullmatch(CODE, row[0].strip()):
                        continue
                    for j, (cell, match) in enumerate(zip(row, cols), 1):
                        if match and re.fullmatch(NUMBER, cell.strip()):
                            add(row[0].strip(), match[1], decimal(cell.strip()), f"{name} R{i}C{j}")
            return
        if path.suffix.lower() not in {".md", ".txt", ".tex", ".docx", ".rst"}:
            return
        if name.startswith("input/"):
            if path.stat().st_size > 300000 or path.suffix.lower() == ".docx":
                return
            text = path.read_text(encoding="utf-8-sig")
        else:
            text = audit.target_text(name)
            parts = re.split(r"(?m)^#{1,6}[ \t]+(.+?)\s*$", text)
            sizes[name] = [(h, len(s.split())) for h,s in zip(parts[1::2],parts[2::2])] or [
                ("total",len(text.split()))]
        for i, line in enumerate(text.splitlines(), 1):
            for entry in paired_values(line):
                add(*entry, f"{name} L{i}")

    for name in sorted(set(manuscripts) | set(artifacts)):
        try:
            path = output_path(audit.output, name)
            if path is not None:
                collect(path, name)
        except (ValueError, OSError, KeyError, BadZipFile, DecimalException, csv.Error) as exc:
            audit.risks.append(f"{name}: inspect manually ({exc})")
    if values:
        for path in sorted(audit.input.glob("*")):
            if path.is_file() and not path.is_symlink() and path.name != "task.md" and not PRIOR_DRAFT.search(path.stem):
                try:
                    collect(path, "input/" + path.name)
                except (ValueError, OSError, csv.Error, DecimalException):
                    continue
        for (label, unit), hits in values.items():
            if len(hits) > 1 and any(not at.startswith("input/") for at in hits.values()):
                items = ", ".join(f"{v} at {at}" for v,at in list(hits.items())[:5])
                audit.risks.append(f"{label} ({unit}): {items}. Check object, condition and version.")
    return sizes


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
        present = numbers(text)
        if quantities and Path(target).suffix.lower() in {".csv", ".tsv"}:
            # A delimiter between adjacent numeric cells is not a decimal or thousands mark.
            delimiter = "\t" if target.lower().endswith(".tsv") else ","
            try:
                present = {value for cells in csv.reader(io.StringIO(text), delimiter=delimiter, strict=True)
                           for cell in cells for value in number_list(cell)}
            except csv.Error as exc:
                self.errors.append(f"{claim_id}: cannot read the cited table row ({exc}).")
        for value in quantities:
            try:
                amount = decimal(value)
                if not amount.is_finite() or amount not in present:
                    self.errors.append(f"{claim_id}: listed quantity {value!r} is absent from the claim.")
                elif amount not in supported | calculated:
                    self.errors.append(f"{claim_id}: quantity {value!r} is absent from matched excerpts or calculations.")
            except DecimalException:
                self.errors.append(f"{claim_id}: invalid quantity {value!r}.")
        if status in {"direct", "derived"}:
            uncovered = numbers(" ".join(METRICS.findall(norm(text)))) - supported - calculated
            if uncovered:
                self.risks.append(f"{claim_id}: quantitatively unbound values {', '.join(sorted(map(str, uncovered)))}.")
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
    result = None
    try:
        case = load(args.input / "case.json")
        result = load(args.output / "result.json")
        audit.errors.extend(check_result(case, result))
        contract = case.get("output_contract")
        artifacts.update(case_files(contract))
        artifacts.update(result_files(result, result_schema(contract)))
    except (ValueError, OSError, TypeError, AttributeError) as exc:
        audit.errors.append(f"Cannot read the case/result contract: {exc}")
    if args.mode == "proof":
        check_locations(audit, result)
        artifacts.update(path.relative_to(args.output).as_posix() for path in args.output.rglob("*")
                         if path.is_file() and not path.is_symlink())
        if isinstance(result, dict):
            for key in ("paper", "supplement", "manuscript", "draft", "deliverable"):
                link = result.get(key)
                if isinstance(link, str) and re.fullmatch(r"[^\n\r]{1,260}\.(?:md|tex|txt|docx|csv|tsv|pdf)", link, re.I):
                    artifacts.add(link)
    else:
        detailed_audit(args, audit)
    sizes = read_proofs(audit, args.manuscript, artifacts)
    return report_results(args, audit, artifacts, sizes)


def detailed_audit(args, audit):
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


def report_results(args, audit, artifacts, sizes):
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
    report = {"schema": "paper-audit/v1", "status": status, "mode": args.mode, "section_words": sizes,
              "errors": audit.errors, "review": audit.risks, "replayed_claims": audit.verified}
    if args.mode == "proof":
        report["body_words"] = {
            name: sum(count for title, count in rows
                      if title.casefold() not in {"references", "bibliography", "参考文献"})
            for name, rows in sizes.items()
        }
    write_json(args.work / "audit.json", report)
    visible = {**report, "replayed_claims": len(audit.verified)}
    if args.mode == "proof":
        visible.pop("replayed_claims")
        visible["checked_files"] = sorted(artifacts)
        # Show the saved files in one pass. No need to build a second word counter or preview.
        visible["scope"] = "Whitespace counts exclude Markdown headings and References. Apply the journal's actual rules."
    print(json.dumps(visible, ensure_ascii=False, indent=2))
    if args.mode == "proof":
        left = 4800
        for name in sorted(sizes) + sorted(s for s in artifacts if s.lower().endswith((".csv", ".tsv"))):
            if left <= 0:
                break
            if name in audit.targets:
                text = audit.targets[name]
            else:
                path = output_path(args.output, name)
                if path is None:
                    continue
                with path.open(encoding="utf-8-sig",errors="replace") as stream:
                    text = stream.read(left+1)
            print(f"\n--- {name} ---\n{text[:left]}", end="\n…\n" if len(text) > left else "\n")
            left -= len(text)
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
    for mode in ("prepare", "audit", "proof"):
        command = modes.add_parser(mode)
        command.add_argument("--input", type=Path, default=Path("/input"))
        command.add_argument("--work", type=Path, default=Path("/app/work/paper-write"))
        if mode == "prepare":
            command.add_argument("--seconds", type=int, default=90)
        else:
            command.add_argument("--output", type=Path, default=Path("/app/output"))
            if mode == "proof":
                command.add_argument("folder", type=Path, nargs="?", help="local case folder with input/, output/, work/")
            if mode == "audit":
                command.add_argument("--ledger", type=Path)
            command.add_argument("--manuscript", action="append", default=[])
            command.add_argument("--artifact", action="append", default=[])
    renderer = modes.add_parser("render")
    renderer.add_argument("--markdown", type=Path)
    renderer.add_argument("--reference-doc", type=Path)
    renderer.add_argument("--docx", type=Path, required=True)
    renderer.add_argument("--pdf", type=Path, required=True)
    args = parser.parse_args()
    if args.mode == "proof" and args.folder is not None:
        args.input, args.output, args.work = (args.folder / part for part in ("input", "output", "work"))
    try:
        if args.mode == "prepare":
            manifest = prepare(args.input, args.work, args.seconds)
            print(json.dumps({"inventory": str(args.work / "inventory.json"),
                              "files": [{k: entry[k] for k in ("file", "index", "status", "records")}
                                        for entry in manifest]}, ensure_ascii=False, indent=2))
            return 0
        return render(args) if args.mode == "render" else run_audit(args)
    except (ValueError, OSError, RuntimeError, KeyError, subprocess.SubprocessError, BadZipFile) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
