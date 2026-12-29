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
from sources import atomic_text, load, local_file, prepare, sha256, word_records, write_json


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
    report = {"schema": "paper-audit/v1", "status": status,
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


def text_slot(record, field):
    """A direct contract field or a JSON Pointer to a nested text field."""
    parts = ([key.replace("~1", "/").replace("~0", "~") for key in field[1:].split("/")]
             if field.startswith("/") else [field])
    if any(not key for key in parts) or parts[0] == "case_id":
        raise ValueError(f"Invalid text field {field!r}")
    for key in parts[:-1]:
        if isinstance(record, dict):
            record = record[key]
        elif isinstance(record, list) and key.isdecimal() and int(key) < len(record):
            record = record[int(key)]
        else:
            raise ValueError(f"Missing parent for {field!r}")
    if not isinstance(record, dict):
        raise ValueError(f"Expected an object containing {parts[-1]!r}")
    return record, parts[-1]


def finish(args):
    """Fill only explicitly requested identical text copies. Preserve existing disagreements."""
    src = args.folder / "input" if args.folder else Path("/input")
    out = args.folder / "output" if args.folder else Path("/app/output")
    case = load(src / "case.json")
    result_path = out / "result.json"
    if result_path.is_symlink():
        raise ValueError("Use a regular result.json.")
    result = load(result_path)
    if not isinstance(result, dict) or not isinstance(case, dict):
        raise ValueError("Expected case and result objects.")
    changed = "case_id" not in result
    result.setdefault("case_id", case["case_id"])
    pending, copies = {}, []
    for field, name in args.text:
        holder, key = text_slot(result, field)
        path = out / name
        if (Path(name).is_absolute() or ".." in Path(name).parts or ":" in name
                or not path.resolve().is_relative_to(out.resolve()) or path.is_symlink()
                or path.suffix.lower() not in {".txt", ".md", ".tex", ".rst", ".csv"}):
            raise ValueError(f"Use a relative editable text path under output: {name!r}")
        value = holder.get(key)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{field} must hold the full text, not structured data.")
        saved = path.read_bytes().decode("utf-8") if path.exists() else pending.get(path)
        if not nonblank(saved) and not nonblank(value):
            raise ValueError(f"Write text in {field} or {name} first.")
        if not nonblank(value):
            holder[key] = saved
            changed = True
        elif saved is None:
            if value.strip() in {name, str(path), path.name}:
                raise ValueError(f"{field} looks like a filename, not a text field.")
            pending[path] = value
        elif value != saved:
            i = next((i for i,(a,b) in enumerate(zip(value,saved)) if a != b), min(len(value),len(saved)))
            raise ValueError(f"{field} and {name} diverge at line {saved[:i].count(chr(10))+1}, character {i+1}. "
                             "Preserved both. Reconcile the text before delivery.")
        copies.append((holder, key, path, name))
    errors = check_result(case, result)
    if errors:
        raise ValueError(" | ".join(errors[:8]))
    contract = case.get("output_contract")
    required = set(case_files(contract)) | set(result_files(result, result_schema(contract)))
    for name in sorted(required):
        if out / name not in pending and not output_path(out, name):
            raise ValueError(f"Missing declared artifact: {name}")
    for path, text in pending.items():
        atomic_text(path, text)
    if changed:
        write_json(result_path, result)
    if load(result_path) != result:
        raise ValueError("Check result.json after saving.")
    for holder, key, path, name in copies:
        if path.read_bytes().decode("utf-8") != holder[key]:
            raise ValueError(f"Text readback failed for {name}.")
    print(json.dumps({"case_id": result["case_id"], "fields": list(result),
                      "identical_text": args.text}, ensure_ascii=False))
    for path in sorted(out.rglob("*")):
        if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(out.resolve()):
            print(path.relative_to(out).as_posix(), path.stat().st_size, "bytes")
            if path.suffix.lower() in {".md", ".txt", ".tex", ".rst"}:
                text = path.read_text(encoding="utf-8-sig")
                sections = re.split(r"(?m)^#{1,6}[ \t]+([^\n]+)$", text)
                counts = [(h.strip(), len(s.split())) for h, s in zip(sections[1::2], sections[2::2])]
                print("Whitespace words:", counts or len(text.split()))
                if counts:
                    print("Excluding headings and references:", sum(n for h,n in counts
                          if h.casefold() not in {"references","bibliography","参考文献"}))
                print(text[:2400] + ("…" if len(text) > 2400 else ""))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    final = modes.add_parser("finish", help="Check result.json and materialize identical editable copies only when requested.")
    final.add_argument("folder", nargs="?", type=Path, help="local job directory containing input/ and output/")
    final.add_argument("--text", nargs=2, action="append", default=[], metavar=("FIELD", "FILE"))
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
        if args.mode == "finish":
            return finish(args)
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
