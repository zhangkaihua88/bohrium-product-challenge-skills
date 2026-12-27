"""Prepare local evidence and write, validate and replay one case."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

from inline_material import add_inline_material
from nanopub import compile_case, report, source_drift
from output_contract import contract_schema
from source_index import (TEXT_SUFFIXES, digest_file, index_files, inventory, read_json, relative_source,
                          source_by_ref, write_json, write_text)
from table_cells import locate_pdf_tables
from target_coverage import target_ids


SOURCE_FIELDS = ("material_files", "source_files", "input_files", "materials", "documents", "files", "sources")
PATH_FIELDS = ("path", "file", "filename", "local_path", "relative_path", "ref")
SKIP_FILES = {"case.json", "task.md", "resources.yaml", "readme.md"}
MEDIA = TEXT_SUFFIXES | {".pdf"}


def material_refs(root, case, explicit):
    if explicit is not None:
        proposed = explicit
    else:
        proposed = []
        for key in SOURCE_FIELDS:
            raw = case.get(key)
            items = raw if isinstance(raw, list) else [raw]
            for item in items:
                if isinstance(item, dict):
                    item = next((item[name] for name in PATH_FIELDS if isinstance(item.get(name), str)), None)
                if isinstance(item, str) and not re.match(r"[A-Za-z][A-Za-z0-9+.-]*://", item):
                    proposed.append(item)
        if not proposed:
            proposed = [path.relative_to(root).as_posix() for path in sorted(root.rglob("*"))
                        if path.is_file() and path.suffix.casefold() in MEDIA
                        and path.name.casefold() not in SKIP_FILES
                        and not any(part.startswith(".") for part in path.relative_to(root).parts)]
    chosen, skipped = [], []
    for entry in proposed:
        try:
            ref = relative_source(root, entry)
        except ValueError:
            skipped.append(entry)
            continue
        if ref not in chosen:
            chosen.append(ref)
    return chosen, skipped


def locate_case(root):
    case = read_json(root / "case.json")
    if not isinstance(case, dict):
        raise ValueError("case.json must contain an object")
    return case


def index_payload(args, case):
    index_path = args.work / "index.json"
    if args.action != "prepare" and (index_path.exists() or args.action == "check"):
        return read_json(index_path)
    paths, skipped = material_refs(args.input, case, args.sources)
    records = index_files(args.input, paths, ocr=args.ocr, language=args.ocr_lang, ocr_limit=args.ocr_limit)
    if args.sources is None or "case.json" in paths:
        add_inline_material(records, args.input / "case.json", case)
    if skipped:
        records["skipped_references"] = skipped
    write_json(index_path, records)
    return records


def contract_outline(case):
    try:
        schema = contract_schema(case.get("output_contract"))
    except ValueError:
        return {"form": "case-defined prose"}
    return {"required": schema.get("required", []), "fields": list(schema.get("properties", {})),
            "strict": schema.get("additionalProperties") is False}


def file_options(parser):
    local = not Path("/input/case.json").is_file() and Path("input/case.json").is_file()
    parser.add_argument("--input", type=Path, default=Path("input" if local else "/input"))
    parser.add_argument("--work", type=Path, default=Path("work" if local else "/app/work"))
    parser.add_argument("--out", type=Path, default=Path("output" if local else "/app/output"))
    parser.set_defaults(sources=None, ocr=False, ocr_lang="eng", ocr_limit=3)


def local_stage():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    prepare = actions.add_parser("prepare", help="Index the material and summarize case fields")
    file_options(prepare)
    prepare.add_argument("--sources", nargs="+")
    prepare.add_argument("--read", action="store_true", help="Show compact original text with citation coordinates")
    prepare.add_argument("--ocr", action="store_true")
    prepare.add_argument("--ocr-lang", default="eng")
    prepare.add_argument("--ocr-limit", type=int, default=3)
    find = actions.add_parser("find", help="Find several context windows without dumping the document")
    file_options(find)
    find.add_argument("--source")
    find.add_argument("--page", type=int, action="append", default=[])
    find.add_argument("--context", type=int, default=1, choices=range(0, 7))
    find.add_argument("--limit", type=int, default=5, choices=range(1, 21))
    find.add_argument("terms", nargs="+")
    table = actions.add_parser("table", help="Read selected PDF page tables and retain cell geometry")
    file_options(table)
    table.add_argument("--source", required=True)
    table.add_argument("--page", type=int, action="append", required=True)
    table.add_argument("--contains", action="append", default=[], help="Show rows containing any given text")
    table.add_argument("--limit", type=int, default=24, choices=range(1, 61))
    for name in ("checkpoint", "finish", "check"):
        stage = actions.add_parser(name)
        file_options(stage)
        stage.add_argument("--draft", type=Path)
    return parser


def show_preview(index):
    # Bounded view, never a surrogate answer. Long papers need targeted page/section search.
    budget = 5000
    for source in index["sources"]:
        print("SOURCE", source["ref"], source["state"])
        for unit in source["units"]:
            label = unit.get("paragraph_id") or unit.get("json_pointer") or (
                f"P{unit['page']}" if unit.get("page") else "")
            for i, line in enumerate(unit["lines"], 1):
                if not line.strip():
                    continue
                text = f"{label} L{i} {line.strip()}"
                print(text[:min(600,budget)])
                budget -= min(600,len(text)) + 1
                if len(text) > 600:
                    print("[line truncated, inspect original]")
                if budget <= 0:
                    print("[preview truncated, use find or table]")
                    return


def show_hits(index, args):
    sources = [source for source in index["sources"] if args.source in (None, source["ref"])]
    for term in args.terms:
        print(f"SEARCH {term}")
        texts = 0
        for source in sources:
            for unit in source["units"]:
                if args.page and unit["page"] not in args.page:
                    continue
                lines = unit["lines"]
                covered = 0
                for number, line in enumerate(lines, 1):
                    if texts >= args.limit:
                        break
                    if number <= covered or term.casefold() not in line.casefold():
                        continue
                    start, end = max(1, number - args.context), min(len(lines), number + args.context)
                    field = unit.get("json_pointer")
                    location = f"field={field}" if field else f"page={unit['page']}"
                    if unit.get("paragraph_id"):
                        location += f" paragraph={unit['paragraph_id']}"
                    print(f"{source['ref']} {location} [{unit['method']}]")
                    for row in range(start, end + 1):
                        print(f"L{row:04d} {lines[row - 1]}")
                    covered = end
                    texts += 1
        if not texts:
            print("No indexed matching line. Check another term, the page renderer, or source coverage.")


def show_tables(index, args):
    ref = relative_source(args.input, args.source)
    source = source_by_ref(index, ref)
    if not source or source["format"] != "pdf" or not source["sha256"]:
        raise ValueError("The requested PDF must be indexed before locating table cells")
    path = args.input / ref
    if digest_file(path) != source["sha256"]:
        raise ValueError("PDF differs from the indexed source")
    saved = source.setdefault("pdf_tables", {})
    for page in dict.fromkeys(args.page):
        tables = locate_pdf_tables(path, page)
        saved[str(page)] = tables
        for table in tables:
            print(f"PAGE {page} TABLE {table['number']} | " + " | ".join(table["columns"]))
            displayed = 0
            for row in table["rows"]:
                values = " | ".join(cell["value"] for cell in row["cells"])
                if args.contains and not any(token.casefold() in values.casefold() for token in args.contains):
                    continue
                if displayed == args.limit:
                    print("More rows indexed. Apply --contains to display the relevant rows.")
                    break
                print(f"ROW {row['number']:03d} | {values}")
                displayed += 1
        if not tables:
            print(f"PAGE {page}: no structured tables. Use the original page and text anchors.")
    write_json(args.work / "index.json", index)


def save_case(args, case, index):
    draft_path = args.draft or (args.work / "draft.json")
    draft = read_json(draft_path) if draft_path.exists() else None
    if draft is None and args.action != "checkpoint":
        raise ValueError(f"Draft missing: {draft_path}")
    if draft is None:
        draft = {"status": "undetermined", "status_reason": "Sources indexed. Evidence assessment is pending.",
                 "assertions": [], "uncertainties": [{"kind": "pending", "reason": "Assessment has not run."}]}
    if not isinstance(draft, dict):
        raise ValueError("The case draft must be an object")
    ledger, result, trig, errors = compile_case(case, index, draft)
    issues = source_drift(index, args.input)
    files = {"ledger.json": ledger, "result.json": result, "assertions.trig": trig}
    if args.action == "check":
        for name, expected in files.items():
            file = args.out / name
            try:
                actual = read_json(file) if isinstance(expected, dict) else file.read_text(encoding="utf-8")
                if actual != expected:
                    issues.append(f"{name}: differs from replay")
            except (OSError, ValueError) as error:
                issues.append(f"{name}: {type(error).__name__}")
    elif not issues:
        write_json(args.out / "ledger.json", ledger)
        write_text(args.out / "assertions.trig", trig)
        write_json(args.out / "result.json", result)
        try:
            if read_json(args.out / "result.json") != result:
                issues.append("result.json: saved content differs from the generated case")
        except (OSError, ValueError) as error:
            issues.append(f"result.json: {type(error).__name__}")
    state = report(ledger, errors, issues)
    states = Counter(row.get("state") for row in ledger["coverage"] if isinstance(row, dict)
                     and isinstance(row.get("state"), str)) if isinstance(ledger["coverage"], list) else {}
    state.update(coverage_states=dict(states), output=str(args.out / "result.json"),
                 contract_ok=not errors, saved=not issues)
    state["metadata_to_verify"] = {s["ref"]:s["metadata_unlocated"] for s in ledger["sources"]
                                   if s["metadata_unlocated"]}
    print(json.dumps(state, ensure_ascii=False))
    return int(bool(issues or (errors and args.action != "checkpoint")))


def main():
    parser = local_stage()
    args = parser.parse_args()
    args.input = args.input.resolve(strict=True)
    try:
        case = locate_case(args.input)
        if args.action == "prepare" and (args.ocr_limit < 0 or not re.fullmatch(
            r"[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*", args.ocr_lang
        )):
            raise ValueError("Invalid OCR language or page limit")
        index = index_payload(args, case)
        if args.action == "prepare":
            print(json.dumps({"case_id": case.get("case_id"), "contract": contract_outline(case),
                              "targets": target_ids(case), "sources": inventory(index),
                              "skipped_references": index.get("skipped_references", [])}, ensure_ascii=False))
            if args.read:
                show_preview(index)
            return 0
        if args.action == "find":
            show_hits(index, args)
            return 0
        if args.action == "table":
            show_tables(index, args)
            return 0
        return save_case(args, case, index)
    except (OSError, ValueError, TypeError, ImportError, RuntimeError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
