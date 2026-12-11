"""Command-line entry point for the latest-literature Skill (Python 3.10+)."""

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

from case_run import contract_projection, run_case, write_projected
from contract import check_result
from evidence import canonical, discover, first, load, write_json
from tracking import config_from, connect, registration, replay


def glance(value, depth=0):
    if isinstance(value, list):
        return {"type": "array", "length": len(value), "first": glance(value[0], depth + 1) if value and depth < 3 else None}
    if isinstance(value, dict):
        if depth >= 3:
            return {"type": "object", "keys": list(value)[:80]}
        return {key: glance(item, depth + 1) for key, item in list(value.items())[:80]}
    return type(value).__name__


def inventory(root):
    files = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        item = {"path": path.relative_to(root).as_posix(), "bytes": path.stat().st_size}
        if path.is_symlink():
            item["symlink"] = True
        if not path.resolve().is_relative_to(root.resolve()):
            item["read_error"] = "resolution outside the selected evidence directory"
            files.append(item)
            continue
        if item["bytes"] <= 20_000_000:
            item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            if path.suffix.lower() == ".json":
                try:
                    item["shape"] = glance(load(path))
                except (ValueError, UnicodeError, OSError) as error:
                    item["read_error"] = str(error)
        files.append(item)
    return {"root": str(root), "count": len(files), "files": files}


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    for name in ("replay", "discover"):
        child = commands.add_parser(name, help=f"{name} retained local evidence")
        child.add_argument("--manifest", required=True, type=Path)
        child.add_argument("--evidence-root", type=Path, help="base directory for relative source paths")
        child.add_argument("--out", required=True, type=Path)
        if name == "replay":
            child.add_argument("--state", required=True, type=Path)
    child = commands.add_parser("inspect", help="inventory the supplied input directory")
    child.add_argument("--root", required=True, type=Path)
    child.add_argument("--out", type=Path)
    child = commands.add_parser("check", help="check the original case_id and declared result fields")
    child.add_argument("--case", required=True, type=Path)
    child.add_argument("--result", required=True, type=Path)
    child.add_argument("--facts", type=Path, help="additional consistency check against verified projection facts")
    child.add_argument("--bindings", type=Path)
    child.add_argument("--out", type=Path)
    child = commands.add_parser("case", help="replay and project the actual retained case in one execution")
    child.add_argument("--case", required=True, type=Path)
    child.add_argument("--manifest", type=Path, help="explicit case-to-evidence mapping")
    child.add_argument("--evidence-root", type=Path)
    child.add_argument("--work", required=True, type=Path)
    child.add_argument("--out", required=True, type=Path, help="output directory")
    child.add_argument("--bindings", type=Path, help="explicit output projection for case-specific field names")
    child = commands.add_parser("project", help="write result.json from persisted case facts and explicit bindings")
    child.add_argument("--case", required=True, type=Path)
    child.add_argument("--facts", required=True, type=Path)
    child.add_argument("--bindings", type=Path)
    child.add_argument("--out", required=True, type=Path, help="output directory")
    child = commands.add_parser("add", help="register a subscription with configuration from a manifest")
    child.add_argument("--manifest", required=True, type=Path)
    child.add_argument("--state", required=True, type=Path)
    for name in ("pause", "resume", "view"):
        child = commands.add_parser(name, help=f"{name} a subscription")
        child.add_argument("--id", required=True)
        child.add_argument("--state", required=True, type=Path)
        if name == "view":
            child.add_argument("--out", type=Path)
    return root


def execute(args):
    if args.command == "inspect":
        if not args.root.is_dir():
            raise ValueError("input root does not exist")
        return inventory(args.root)
    if args.command == "check":
        case, result = load(args.case), load(args.result)
        report = check_result(case, result)
        if args.facts and isinstance(result, dict):
            facts = load(args.facts)
            expected = contract_projection(case, facts, load(args.bindings) if args.bindings else None)
            mismatches = sorted(name for name, value in expected.items()
                                if name not in result or canonical(result[name]) != canonical(value))
            report["projection_fields"] = sorted(expected)
            if mismatches:
                report["status"] = "invalid"
                report["errors"].append("projected fields differ from retained facts: " + ", ".join(mismatches))
        return report
    if args.command == "case":
        return run_case(args.case, args.manifest, args.evidence_root or args.case.resolve().parent,
                        args.work, args.out, load(args.bindings) if args.bindings else None)
    if args.command == "project":
        case, facts = load(args.case), load(args.facts)
        if case.get("case_id", case.get("id")) != facts.get("case_id"):
            raise ValueError("fact book belongs to another case")
        return write_projected(case, facts, args.out, load(args.bindings) if args.bindings else None)
    if args.command == "discover":
        return discover(load(args.manifest), args.evidence_root or args.manifest.resolve().parent)
    args.state.parent.mkdir(parents=True, exist_ok=True)
    db = connect(args.state)
    try:
        if args.command == "replay":
            return replay(db, load(args.manifest), args.evidence_root or args.manifest.resolve().parent)
        if args.command == "add":
            config = config_from(load(args.manifest))
            with db:
                registration(db, config)
            return {"status": "registered", "subscription": config}
        stored = db.execute("SELECT config, state, paused FROM subscriptions WHERE id = ?", (args.id,)).fetchone()
        if stored is None:
            raise ValueError(f"subscription {args.id!r} was not found")
        if args.command in ("pause", "resume"):
            paused = args.command == "pause"
            with db:
                db.execute("UPDATE subscriptions SET paused = ? WHERE id = ?", (paused, args.id))
            return {"id": args.id, "status": "paused" if paused else "active"}
        return {
            "subscription": json.loads(stored[0]), "status": "paused" if stored[2] else "active",
            "watermarks": json.loads(stored[1])["watermarks"],
            "windows": [json.loads(row[0]) for row in db.execute(
                "SELECT report FROM windows WHERE subscription = ? ORDER BY start, window", (args.id,))],
            "outbox": [json.loads(row[0]) for row in db.execute(
                "SELECT event FROM outbox WHERE subscription = ? ORDER BY window, event_id", (args.id,))],
        }
    finally:
        db.close()


def command_summary(command, result, out):
    summary = {"status": result.get("status", "written"), "output": str(out)}
    if command == "replay":
        summary["case_id"] = result["case_id"]
        summary["windows"] = []
        for window in result["windows"]:
            events = []
            for event in window["events"][:20]:
                ids = event["record"]["ids"]
                events.append({"type": event["type"], "identifier": first(ids.get("doi"), ids.get("arxiv"), ids.get("pmid"), ids.get("pmcid")),
                               "evidence": event["evidence"], "notification": event["notification"]})
            summary["windows"].append({
                "id": window["id"], "status": window["status"], "row_count": len(window["ledger"]),
                "event_count": len(window["events"]), "events": events,
                "queued": sum(len(digest["event_ids"]) for digest in window["digest"]),
                "newly_queued": window["newly_queued"], "uncertainty": window["uncertainty"],
                "source_status": {source["source"]: source["status"] for source in window["sources"]},
            })
    if command == "discover":
        summary["queries"] = {query["query"]["id"]: {"scanned": query["scanned"], "identifiers": query["selected_identifiers"]}
                              for query in result["queries"] if query["query"].get("id")}
    return summary


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    args = parser().parse_args()
    try:
        result = execute(args)
        if args.command in ("case", "project"):
            print(canonical(result))
            status = result.get("contract_status", result["status"])
            return {"checked": 0, "invalid": 1}.get(status, 3)
        if getattr(args, "out", None):
            write_json(args.out, result)
            print(canonical(command_summary(args.command, result, args.out)))
        else:
            print(canonical(result))
        if args.command == "check":
            return {"checked": 0, "invalid": 1}.get(result["status"], 3)
        return 0
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error) as error:
        print(canonical({"status": "error", "error": f"{type(error).__name__}: {error}"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
