"""Read a case, bind one evidence ledger, and deliver the native result atomically."""
from __future__ import annotations

import argparse
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import sys
from zipfile import BadZipFile

from contract import case_files, check_result, result_files, result_schema
from paper import Audit, PRIOR_DRAFT, apply_ledger, nonblank, norm, output_path, save_audit, table_contrasts, verify_artifact
from sources import load, prepare, read_text, write_json


REFERENCE = re.compile(r"(S\d{3,})@(.+?)(?:\s+\.\.\s+(.+))?$")
EDITABLE = {".md", ".docx", ".tex", ".txt", ".rst", ".html"}
SKIP_SAMPLE = re.compile(r"/col:|/cell:|/formula:")
TABLE_EXT = {".csv", ".tsv", ".xlsx"}


def entries_from(work):
    return load(work / "inventory.json")["files"]


def index_rows(work, entry):
    if not entry["index"]:
        return
    with (work / entry["index"]).open(encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def compact(entry, row, limit=300):
    value = " ".join(row["text"].split())
    if len(value) > limit:
        value = value[:limit] + " …"
    return f'{entry["id"]}@{row["at"]} {value}'


def sample(work, entry, budget):
    path = Path(entry["file"])
    if entry["kind"] == "instruction":
        return []
    result, used = [], 0
    for row in index_rows(work, entry):
        anchor = row["at"]
        if path.suffix.lower() in TABLE_EXT and SKIP_SAMPLE.search(anchor):
            continue
        line = compact(entry, row)
        if used + len(line) > budget:
            break
        result.append(line)
        used += len(line)
    return result


def orient(args):
    case = load(args.input / "case.json")
    if not isinstance(case, dict) or "case_id" not in case:
        raise ValueError("Read the original case.json to locate its case_id.")
    contract = case.get("output_contract")
    manifest = prepare(args.input, args.work, args.seconds)
    task = args.input / "task.md"
    if not task.is_file():
        task = Path.cwd() / "task.md"
    if task.is_file():
        text = read_text(task)
        print(f"TASK {task}\n{text[:6500]}")
        if len(text) > 6500:
            print("Read the remaining instructions in the original task.md before delivery.")
    else:
        print("Read the task instructions from the supplied case.json or task.md.")
    exact = json.dumps(contract, ensure_ascii=False, separators=(",", ":"))
    print(f"\nCASE_ID {case['case_id']!r}")
    print(f"FINAL RESULT {(args.output.resolve() / 'result.json').as_posix()}")
    print("OUTPUT CONTRACT", exact if len(exact) < 5000 else "See original case.json (long contract).")
    files = list(dict.fromkeys(case_files(contract)))
    if files:
        print("FILES NAMED IN CONTRACT", ", ".join(files))
    print("\nINDEXED ORIGINALS")
    for entry in manifest:
        print(f"{entry['id']} {entry['file']}  [{entry['status']}, {entry['records']} anchors]")
        if entry["status"] != "indexed":
            print(" ", entry["hint"])
    active = [entry for entry in manifest if entry["index"] and entry["kind"] != "instruction"]
    if active and args.preview > 0:
        per_source = max(1, args.preview // len(active))
        print("\nINITIAL EXCERPTS. Use show for further pages/rows, and open visual originals.")
        for entry in active:
            cap = min(per_source, 1050) if Path(entry["file"]).suffix.lower() == ".pdf" else per_source
            for line in sample(args.work, entry, cap):
                print(line)
    return 0


def show(args):
    candidate = next((entry for entry in entries_from(args.work)
                      if args.source in (entry["id"], entry["file"])), None)
    if not candidate:
        raise ValueError(f"Unknown source {args.source!r}.")
    if not candidate["index"]:
        print(f"{candidate['file']}: {candidate['hint']}")
        return 2
    rows = [row for row in index_rows(args.work, candidate)
            if (args.page is None or row["at"].startswith(f"page:{args.page}/"))]
    if not (args.anchor or args.cells) and Path(candidate["file"]).suffix.lower() in TABLE_EXT:
        rows = [row for row in rows if not SKIP_SAMPLE.search(row["at"])]
    patterns = [needle.casefold() for needle in args.match]
    matches = set()
    for index, row in enumerate(rows):
        if args.anchor and row["at"] != args.anchor:
            continue
        if patterns and not any(term in row["text"].casefold() for term in patterns):
            continue
        matches.update(range(max(0, index - args.around), min(len(rows), index + args.around + 1)))
        if len(matches) >= args.limit:
            break
    for index in sorted(matches)[:args.limit]:
        print(compact(candidate, rows[index], 700))
    if not matches:
        print("No records match. Try a shorter literal term or open the original.")
    return 0


def sequence(mapping, field):
    data = mapping.get(field, [])
    if not isinstance(data, list):
        raise ValueError(f"{field} must be an array")
    return data


class DraftLedger:
    """Resolve short source references before the shared manuscript audit."""

    def __init__(self, audit):
        self.audit = audit
        audit.inventory()
        self.files = {key: key for key in audit.entries}
        self.files.update({entry["id"]: path for path, entry in audit.entries.items()})

    def ref(self, item):
        if isinstance(item, str):
            match = REFERENCE.fullmatch(item)
            if match is None:
                raise ValueError(f"Use an indexed location such as S001@line:2, got {item!r}")
            source, start, end = match.groups()
            row = {"ref": source, "at": start, **({"to": end} if end else {})}
        elif isinstance(item, dict):
            row = dict(item)
        else:
            raise ValueError("Source reference must be a string or object.")
        name = row.pop("ref", row.get("file"))
        if not isinstance(name, str) or name not in self.files:
            raise ValueError(f"Unknown source {name!r}")
        row["file"] = self.files[name]
        location = row.get("at")
        if not nonblank(location):
            raise ValueError("Choose an exact source location.")
        path = Path(row["file"])
        if path.suffix.lower() in {".bib", ".ris"}:
            row.setdefault("role", "metadata")
        elif PRIOR_DRAFT.search(path.stem):
            row.setdefault("role", "prior_draft")
        if row.get("method", "text") == "text" and not nonblank(row.get("quote")):
            _, order, anchors = self.audit.get_source(row["file"])
            end = row.get("to", location)
            if not isinstance(end, str) or location not in anchors or end not in anchors:
                raise ValueError(f"{row['file']}: source span {location!r} through {end!r} was not indexed.")
            first, last = order.index(location), order.index(end)
            if not 0 <= last - first <= 12:
                raise ValueError("Use a short, forward span or provide a continuous exact excerpt.")
            row["quote"] = "\n".join(anchors[key] for key in order[first:last + 1])
        return row

    def build(self, release, draft):
        original_claims = sequence(release, "claims")
        claims = []
        for index, claim in enumerate(original_claims, 1):
            if not isinstance(claim, dict):
                raise ValueError(f"claims[{index}] must be an object.")
            data = {key: val for key, val in claim.items() if key != "refs"}
            data.setdefault("id", f"C{index}")
            data.setdefault("target", draft)
            data.setdefault("status", "direct")
            if "refs" in claim:
                try:
                    data["evidence"] = [self.ref(row) for row in sequence(claim, "refs")]
                except ValueError as exc:
                    raise ValueError(f"{data['id']}: {exc}") from exc
            claims.append(data)
        changes, issues = sequence(release, "changes"), sequence(release, "issues")
        for index, change in enumerate(changes, 1):
            if isinstance(change, dict) and "refs" in change:
                change["evidence"] = [
                    self.audit.evidence(self.ref(ref), f"change {index}")
                    for ref in sequence(change, "refs")
                ]
                change.pop("refs")
        return {"claims": claims, "changes": changes, "issues": issues}


def assign(target, pointer, value):
    if not isinstance(pointer, str) or not pointer.startswith("/") or pointer == "/":
        raise ValueError("Binding paths must be JSON Pointers, for example /result/manuscript.")
    parts = [token.replace("~1", "/").replace("~0", "~") for token in pointer[1:].split("/")]
    if parts[0] == "case_id":
        raise ValueError("The case ID always comes from the original input.")
    current = target
    for token in parts[:-1]:
        if not isinstance(current, dict):
            raise ValueError(f"{pointer}: create the array or object explicitly in result.")
        current = current.setdefault(token, {})
    key = parts[-1]
    if not isinstance(current, dict):
        raise ValueError(f"{pointer}: use an object field or put the array in result explicitly.")
    if key in current and current[key] != value:
        raise ValueError(f"{pointer}: both the handwritten result and a binding assign this field.")
    current[key] = deepcopy(value)


def local_output_name(value):
    if not nonblank(value) or "\\" in value or ":" in value or Path(value).is_absolute() or ".." in Path(value).parts:
        raise ValueError(f"Use an output-relative path, got {value!r}")
    return value


def check_native(case, result, output, names, pending=()):
    issues = check_result(case, result)
    contract = case.get("output_contract")
    schema = result_schema(contract)
    artifacts = {*case_files(contract), *result_files(result, schema), *names}
    for item in sorted(artifacts - {"result.json", *pending}):
        try:
            verify_artifact(output, item)
        except (ValueError, KeyError, OSError, BadZipFile) as exc:
            issues.append(f"{item}: {exc}")
    return issues


def close_sections(text, names):
    """Find required named sections in the actual editable manuscript."""
    labels = set()
    for line in text.splitlines():
        line = norm(line)
        if not line:
            continue
        for prefix in (r"^#{1,6}\s+(.+?)\s*#*$", r"^\*\*([^*]+)\*\*", r"^([^:：]{1,45})[:：]"):
            match = re.match(prefix, line)
            if match:
                labels.add(match.group(1).rstrip(":：.。").casefold())
        if len(line) < 50:
            labels.add(line.rstrip(":：.。").casefold())
    return [name for name in names if norm(name).rstrip(":：.。").casefold() not in labels]


def check_saved(args):
    case = load(args.input / "case.json")
    result = load(args.output / "result.json")
    names = [*args.artifact, *([args.manuscript] if args.manuscript else [])]
    issues = check_native(case, result, args.output, names)
    sections = args.section or declared_sections(result)
    if sections and not args.manuscript:
        issues.append("Pass --manuscript to check its requested section names.")
    elif sections and output_path(args.output, args.manuscript):
        audit = Audit(args.input, args.output, args.work)
        missing = close_sections(audit.target_text(args.manuscript), sections)
        issues.extend(f"Required section absent: {name}" for name in missing)
    if args.manuscript and args.manuscript.lower().endswith(".md"):
        path = output_path(args.output, args.manuscript)
        if path:
            issues.extend(table_contrasts(read_text(path)))
    print(json.dumps({"case_id": case.get("case_id"), "ready": not issues, "errors": issues}, ensure_ascii=False))
    return 2 if issues else 0


def declared_sections(result):
    """A native simple array of section names refers to the actual manuscript."""
    candidate = result.get("sections") if isinstance(result, dict) else None
    if isinstance(candidate, list) and candidate and all(nonblank(value) for value in candidate):
        return candidate
    return []


def assemble(args):
    release = load(args.spec or args.work / "release.json")
    case = load(args.input / "case.json")
    if not isinstance(release, dict):
        raise ValueError("release.json must be an object.")
    draft = local_output_name(release.get("draft"))
    target = output_path(args.output, draft)
    if not target or target.suffix.lower() not in EDITABLE:
        raise ValueError(f"{draft}: save an editable manuscript in the output folder first.")
    audit = Audit(args.input, args.output, args.work, strict_claims=True)
    ledger = DraftLedger(audit).build(release, draft)
    result = release.get("result", {})
    bindings = release.get("bind", {})
    if not isinstance(result, dict) or not isinstance(bindings, dict):
        raise ValueError("result and bind must be JSON objects.")
    result.setdefault("case_id", case["case_id"])
    manuscripts = [draft]
    for candidate in ledger["claims"]:
        if nonblank(candidate.get("target")) and candidate["target"] not in manuscripts:
            manuscripts.append(candidate["target"])
    apply_ledger(audit, ledger, manuscripts)
    if audit.errors:
        normalized = ledger["claims"]
    else:
        normalized = [{**original, **verified} for original, verified in zip(ledger["claims"], audit.verified)]
        ledger["claims"] = normalized
    values = {**ledger, "draft": draft}
    for pointer, key in bindings.items():
        if key == "draft_text":
            value = audit.target_text(draft)
        elif isinstance(key, str) and key in values:
            value = values[key]
        else:
            raise ValueError(f"{pointer}: binding must use draft, draft_text, claims, changes or issues.")
        assign(result, pointer, value)
    sidecar = release.get("ledger_file")
    if sidecar is not None:
        sidecar = local_output_name(sidecar)
        path = (args.output / sidecar).resolve()
        if not path.is_relative_to(args.output.resolve()) or path.suffix.lower() != ".json" \
                or sidecar in ("result.json", draft):
            raise ValueError("ledger_file must name an independent JSON artifact in output.")
    artifacts = {*manuscripts, *(local_output_name(item) for item in sequence(release, "artifacts"))}
    audit.errors.extend(check_native(case, result, args.output, artifacts, [sidecar] if sidecar else []))
    sections = sequence(release, "sections") or declared_sections(result)
    if any(not nonblank(item) for item in sections):
        raise ValueError("sections must list nonempty heading names required by the case.")
    if sections:
        audit.errors.extend(f"Required section absent: {name}" for name in close_sections(audit.target_text(draft), sections))
    write_json(args.work / "result-candidate.json", result)
    report = save_audit(audit)
    if not audit.errors:
        if sidecar:
            write_json(args.output / sidecar, ledger)
        write_json(args.output / "result.json", result)
    print(json.dumps({**report, "result_written": not audit.errors}, ensure_ascii=False, indent=2))
    return 2 if audit.errors else 0


def table(args):
    """Explicit group means from source rows. Preserve the complete inclusion ledger."""
    report = args.work / args.save_as
    if not re.fullmatch(r"[\w.-]+\.json", args.save_as, re.I) or not report.resolve().is_relative_to(args.work.resolve()):
        raise ValueError("Choose a JSON filename in the prepared workspace, such as reference.json.")
    if report.name.casefold() in {"inventory.json", "release.json", "audit.json", "result-candidate.json"}:
        raise ValueError("Choose a separate name for the table report.")
    entry = next((entry for entry in entries_from(args.work)
                  if args.source in (entry["id"], entry["file"])), None)
    if entry is None or Path(entry["file"]).suffix.lower() not in TABLE_EXT:
        raise ValueError("Use a discovered CSV, TSV or XLSX source.")
    audit = Audit(args.input, args.output, args.work)
    audit.inventory()
    _, order, anchors = audit.get_source(entry["file"])
    sheet = args.sheet
    is_xlsx = Path(entry["file"]).suffix.lower() == ".xlsx"
    if is_xlsx and not sheet:
        raise ValueError("For XLSX choose --sheet with its indexed sheet name.")
    row_prefix = f"sheet:{sheet}/row:" if is_xlsx else "row:"
    rows = [(anchor, json.loads(anchors[anchor])) for anchor in order
            if anchor.startswith(row_prefix) and "/" not in anchor[len(row_prefix):]]
    if not rows:
        raise ValueError("No matching rows. Check the index or choose another sheet.")
    filters = dict(part.split("=", 1) for part in args.where)
    columns = [args.group, args.value, *filters]
    header_rows = [(i, row) for i, (anchor, row) in enumerate(rows) if int(anchor.rsplit(":", 1)[1]) == args.header]
    if len(header_rows) != 1:
        raise ValueError("Choose the original header row number with --header.")
    start, header = header_rows[0]
    if is_xlsx:
        positions = {value: re.match(r"[A-Z]+", key).group() for key, value in header.items()}
    else:
        positions = {value: offset for offset, value in enumerate(header)}
    if any(column not in positions for column in columns) or any(
        list(header.values() if is_xlsx else header).count(column) != 1 for column in columns
    ):
        raise ValueError(f"Group, value and filter headers must each match one column. Available: {list(positions)}")
    readings = {}
    excluded = []
    for anchor, row in rows[start + 1:]:
        row_number = anchor.rsplit(":", 1)[1]
        def cell(column):
            position = positions[column]
            return (row.get(f"{position}{row_number}", "") if is_xlsx else
                    row[position] if position < len(row) else "").strip()
        group = cell(args.group)
        if not group:
            excluded.append({"at": anchor, "reason": "group missing"})
            continue
        bucket = readings.setdefault(group, {"attempted": 0, "included": []})
        bucket["attempted"] += 1
        failed_filters = [name for name, wanted in filters.items() if cell(name) != wanted]
        if failed_filters:
            excluded.append({"at": anchor, "group": group, "reason": "filters: " + ", ".join(failed_filters)})
            continue
        try:
            value = Decimal(cell(args.value).replace("−", "-"))
            if not value.is_finite():
                raise InvalidOperation
        except InvalidOperation:
            excluded.append({"at": anchor, "group": group, "reason": "value missing or nonnumeric"})
            continue
        address = positions[args.value]
        at = f"sheet:{sheet}/cell:{address}{row_number}" if is_xlsx else f"{anchor}/col:{address + 1}"
        bucket["included"].append({"at": at, "value": str(value)})
    for group in readings.values():
        values = [Decimal(item["value"]) for item in group["included"]]
        group["n"] = len(values)
        group["mean"] = str(sum(values) / len(values)) if values else None
    data = {"file": entry["file"], "source": entry["id"], "header": args.header, "group_column": args.group,
            "value_column": args.value, "filters": filters, "groups": readings, "excluded": excluded}
    write_json(report, data)
    summary = {key: {field: info[field] for field in ("attempted", "n", "mean")} for key, info in readings.items()}
    print(json.dumps({"file": str(report), "groups": summary, "excluded": len(excluded)},
                     ensure_ascii=False, indent=2))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    commands_by_name = {name: commands.add_parser(name) for name in ("prepare", "show", "table", "deliver", "check")}
    for name, item in commands_by_name.items():
        if name != "show":
            item.add_argument("--input", type=Path, default=Path("/input"))
        item.add_argument("--work", type=Path, default=Path("/app/work/paper-write"))
        if name in {"prepare", "table", "deliver", "check"}:
            item.add_argument("--output", type=Path, default=Path("/app/output"))
    orient_cmd = commands_by_name["prepare"]
    orient_cmd.add_argument("--seconds", type=int, default=90)
    orient_cmd.add_argument("--preview", type=int, default=8400)
    show_cmd = commands_by_name["show"]
    show_cmd.add_argument("--source", required=True)
    show_cmd.add_argument("--page", type=int)
    show_cmd.add_argument("--anchor")
    show_cmd.add_argument("--match", action="append", default=[])
    show_cmd.add_argument("--around", type=int, choices=range(0, 6), default=0)
    show_cmd.add_argument("--limit", type=int, choices=range(1, 101), default=30)
    show_cmd.add_argument("--cells", action="store_true")
    table_cmd = commands_by_name["table"]
    table_cmd.add_argument("--source", required=True)
    table_cmd.add_argument("--sheet")
    table_cmd.add_argument("--header", type=int, default=1)
    table_cmd.add_argument("--group", required=True)
    table_cmd.add_argument("--value", required=True)
    table_cmd.add_argument("--where", action="append", default=[])
    table_cmd.add_argument("--save-as", default="table.json",
                           help="Report filename inside --work. Use separate names for separate calculations.")
    commands_by_name["deliver"].add_argument("--spec", type=Path)
    check_cmd = commands_by_name["check"]
    check_cmd.add_argument("--manuscript")
    check_cmd.add_argument("--section", action="append", default=[])
    check_cmd.add_argument("--artifact", action="append", default=[])
    args = parser.parse_args()
    try:
        return {"prepare": orient, "show": show, "table": table, "deliver": assemble, "check": check_saved}[args.mode](args)
    except (OSError, ValueError, TypeError, KeyError, IndexError, BadZipFile) as exc:
        print(f"{args.mode}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
