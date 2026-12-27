"""Run prepare, fill the evidence ledger, build, then independently replay from disk."""

import argparse
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from material import read, save, sha, encode, load, cards, readback
from contract import apply_contract, contract_fields
from trends import analyze
from brief import expand, check_main


def project(value, data):
    if isinstance(value, str) and value.startswith("@/"):
        x = data
        for key in value[2:].split("/"):
            x = x[int(key)] if isinstance(x, list) else x[key]
        return x
    if isinstance(value, list):
        return [project(v, data) for v in value]
    if isinstance(value, dict):
        return {k: project(v, data) for k, v in value.items()}
    return value


def fingerprint(inv):
    return sha(encode(sorted((k, info.get("sha256")) for k, info in inv["files"].items())).encode())


def prepare(case, inv, docs, rows, w, out, locs):
    preview = []
    for i, (name, pages) in enumerate(docs.items()):
        f = w / "text" / f"{i+1}.txt"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(
            "\n".join(f"=== {name} p{j} ===\n" + p for j, p in enumerate(pages, 1)), encoding="utf-8"
        )
        inv["files"][name]["copy"] = f.relative_to(w).as_posix()
    declarations = inv["output_contract"]
    _, required, _ = contract_fields(declarations)
    inv["required"] = sorted(required)
    save(w / "inventory.json", inv)
    excerpts = {}
    for row in rows:
        excerpts[row["id"]] = {
            "dates": row["dates"],
            "read": cards(row, docs, locs),
            **{
                k: row[k]
                for k in (
                    "title",
                    "same_title",
                    "same_doi",
                    "source_id",
                    "source_ambiguity",
                    "date_warnings",
                )
                if row.get(k)
            },
        }
    save(w / "reading.json", excerpts)
    available = [
        k for k in ("online", "reported", "print", "preprint") if any(k in r["dates"] for r in rows)
    ]
    draft = dict(
        selected=inv["selected"],
        intake_sha256=fingerprint(inv),
        question=case.get("question", case.get("research_question", "")),
        protocol="",
        basis=[(available or ["reported"])[0]],
        range=None,
        windows=[],
        queries=[],
        aliases={},
        alias_notes="",
        rows=rows,
        evolution=[],
        conflicts=[],
        gaps=[],
        synthesis="",
        uncertainty=[],
        changes=[],
        fields={},
    )
    if isinstance(case.get("basis"), str) and case["basis"] in available:
        draft["basis"] = [case["basis"]]
    windows = case.get("windows")
    if (
        isinstance(windows, list)
        and windows
        and all(isinstance(v, list) and len(v) == 2 and all(type(y) is int for y in v) for v in windows)
    ):
        draft.update(windows=windows, range=[windows[0][0], windows[-1][1]])
    if not (w / "draft.json").exists():
        save(w / "draft.json", draft)
    else:
        save(w / "fresh.json", draft)
        preview.append("preserved existing draft, see fresh.json")
    if not (out / "result.json").exists():
        skeleton, _ = apply_contract(
            dict(
                case_id=case["case_id"],
                status="partial",
                uncertainty=["inventory only; screening pending"],
                changes=["inventory"],
                sources=list(inv["files"]),
            ),
            declarations,
            {},
        )
        save(out / "result.json", skeleton)
    return dict(
        records=inv["rows"],
        selected=inv["selected"],
        choices=inv["choices"],
        required=sorted(required),
        basis=draft["basis"],
        read_errors={k: v["error"] for k, v in inv["files"].items() if "error" in v},
        notes=preview,
        reading=(
            excerpts
            if len(encode(excerpts)) <= 5500
            else "See work/frontier/reading.json and originals"
        ),
    )


def statistics_only(case, inv, src, d):
    """Only short reports with a declared contract may rely on tabulated changes."""
    if not d.get("topics") or d.get("evolution") or "change" in d or not src:
        return False
    _, required, _ = contract_fields(inv["output_contract"])
    if "synthesis" not in required or {"change", "changes", "evolution"} & required:
        return False
    text = [str(case.get(k, "")) for k in
            ("question", "research_question", "task", "instructions", "requirements")]
    task = src / "task.md"
    if task.is_file() and not task.is_symlink():
        text.append(task.read_text("utf-8-sig", errors="replace"))
    text.extend(required)
    return not re.search(
        r"演化|演进|演变|脉络|变迁|趋势|驱动|为什么|为何|原因分析|动因|如何改变|如何变化|更迭|兴衰|"
        r"(?:解释|分析|说明).{0,24}(?:转变|变化|改变)|(?:改变|变化|转变).{0,16}(?:原因|解释|机制)|"
        r"evolut|trajector|trend|transition|shift|how.{0,30}chang|why|explain.{0,30}chang",
        "\n".join(text), re.I,
    )


def compute(case, inv, docs, locs, initial, d, src=None):
    original = d
    d, extra = expand(d, docs, locs)
    core, issues = analyze(d, docs, locs, initial, descriptive=statistics_only(case, inv, src, d))
    issues.extend(extra)
    issues.extend(check_main(core, d, docs, locs))
    if d.get("intake_sha256") and d["intake_sha256"] != fingerprint(inv):
        issues.append("input changed since prepare; check quotes and rebuild in a new root")
    if src:
        issues.extend(readback(core["evidence_matrix"], src, docs))
    for path, info in inv["files"].items():
        if info.get("error") and not d.get("file_notes", {}).get(path):
            issues.append(path + " " + info["error"])
    core.update(
        case_id=case["case_id"],
        sources=inv["files"],
        file_notes=d.get("file_notes", {}),
        status="partial" if issues or d.get("partial") else "complete",
    )
    fields = project(d.get("fields", {}), core)
    for key in ("annual", "stages", "sensitivity", "evidence_matrix", "screening", "trajectories"):
        if key in fields and fields[key] != core[key] and not d.get("projection_note"):
            raise ValueError("custom projection for " + key + " needs projection_note")
    result, errors = apply_contract(core, inv["output_contract"], fields)
    if d.get("decision_anchors") and "synthesis" in result and result["synthesis"] != core["synthesis"]:
        errors.append("synthesis projection would disconnect the selected source quotations")
    if d.get("topics") and not contract_fields(inv["output_contract"])[2]:
        rules, required, _ = contract_fields(inv["output_contract"])
        order = [
            "case_id",
            "status",
            "question",
            "synthesis",
            "decision_evidence",
            "protocol",
            "time_policy",
            "screening",
            "sample_size",
            "annual",
            "stages",
            "evolution",
            "representatives",
            "conflicts",
            "gaps",
            "uncertainty",
            "evidence_matrix",
            "sources",
            "changes",
        ]
        order.extend(
            k
            for k in (
                "search_log",
                "aliases",
                "alias_notes",
                "proposal",
                "resource_check",
                "undated",
                "outside",
            )
            if core.get(k)
        )
        keep = set(order) | set(rules) | required | set(fields)
        result = {k: result[k] for k in order + list(result) if k in result and k in keep}
    for key in ("annual", "yearly"):
        projected = result.get(key)
        if not isinstance(projected, list) or not projected:
            continue
        gold = {r["year"]: r for r in core["annual"]}
        for line in projected:
            if not isinstance(line, dict) or not {"year", "n", "ids"} <= line.keys():
                continue
            ref = gold.get(line["year"])
            if not ref or line["n"] != ref["n"] or sorted(line["ids"]) != sorted(ref["ids"]):
                errors.append(f"{key} {line['year']}: n/ids inconsistent with evidence")
            elif "share" in line and isinstance(line["share"], dict):
                for topic, val in line["share"].items():
                    if topic in ref["share"] and val != ref["share"][topic]:
                        errors.append(f"{key} {line['year']}: share {topic} inconsistent")
    if set(fields) - set(result):
        errors.append("unmapped fields: " + str(sorted(set(fields) - set(result))))
    if errors:
        core["status"] = "partial"
        if "status" in result and "status" not in fields:
            result["status"] = "partial"
    core["review"] = issues + errors
    if (
        "status" in fields
        and core["status"] == "partial"
        and fields["status"] in ("complete", "completed", "ok", "success")
    ):
        raise ValueError("status override hides outstanding issues")
    if not contract_fields(inv["output_contract"])[2]:
        result["review"] = core["review"]
    elif core["review"]:
        note = "待核查（frontier-audit.json） " + ", ".join(core["review"][:6])
        limits = result.get("uncertainty")
        if isinstance(limits, list) and all(isinstance(x, str) for x in limits):
            result["uncertainty"] = limits + [note]
        elif isinstance(limits, str):
            result["uncertainty"] = limits + " " + note
    audit = dict(
        version="2.3.0",
        records=inv["selected"],
        draft_sha256=sha(encode(original).encode()),
        analysis=core,
        contract_errors=errors,
        projection_note=d.get("projection_note"),
    )
    return result, audit


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("prepare", "build", "verify", "finish"))
    cli.add_argument("--root", type=Path, help="local sandbox containing input/, work/, output/")
    cli.add_argument("--records", help="candidate path in inventory.json, prepare only")
    cli.add_argument("--fill", type=Path, help="build: merge compact annotations into draft")
    args = cli.parse_args()
    root = args.root
    src = root / "input" if root else Path("/input")
    app = root or Path("/app")
    w = app / "work" / "frontier"
    out = app / "output"
    target = out / "result.json"
    audit_path = out / "frontier-audit.json"
    draft = w / "draft.json"
    bootstrap = args.action == "finish" and args.fill and not draft.exists()
    d = read(draft) if args.action != "prepare" and not bootstrap else {}
    case, inv, docs, locs, initial = load(src, d.get("selected") or args.records)
    if args.action == "prepare":
        print(encode(prepare(case, inv, docs, initial, w, out, locs)))
        return 0
    if bootstrap:
        prepare(case, inv, docs, initial, w, out, locs)
        d = read(draft)
        for v in inv["files"].values():
            v.pop("copy", None)
    if args.fill:
        if args.action not in ("build", "finish"):
            raise ValueError("--fill belongs to build or finish")
        update = read(args.fill)
        edits = update.pop("rows", [])
        index = {str(r["id"]): r for r in d["rows"]}
        if len({str(u["id"]) for u in edits}) != len(edits):
            raise ValueError("repeated edit id")
        if edits:
            d["unmatched_rows"] = []
        for u in edits:
            key = str(u["id"])
            if key not in index:
                d["unmatched_rows"].append(key)
                continue
            index[key].update(u)
        d.update(update)
    result, audit = compute(case, inv, docs, locs, initial, d, src)
    core = audit["analysis"]
    if args.action in ("build", "finish"):
        if target.exists():
            prev = read(audit_path).get("analysis", {}) if audit_path.exists() else {}
            old = read(target)
            if old.get("case_id") != case["case_id"]:
                raise ValueError("different case already in output; use a clean root")
            good = prev.get("status") == "complete" or old.get("status") in (
                "complete",
                "completed",
                "ok",
                "success",
            )
            if good and core["status"] == "partial":
                save(w / "pending-draft.json", d)
                save(w / "pending.json", audit)
                print(
                    encode(
                        dict(
                            saved=False,
                            reason="retained previous complete result; see pending.json",
                            review=core["review"],
                        )
                    )
                )
                return 2
        if args.fill:
            save(draft, d)
        save(audit_path, audit)
        save(target, result)
        if args.action == "finish":
            saved_draft = read(draft)
            result, audit = compute(*load(src, saved_draft.get("selected")), saved_draft, src)
            core = audit["analysis"]
    diff = []
    for path, expected in ((target, result), (audit_path, audit)):
        actual = read(path)
        if actual != expected:
            diff.extend(
                path.name + "/" + k
                for k in set(actual) | set(expected)
                if k not in actual or k not in expected or actual[k] != expected[k]
            )
    print(
        encode(
            dict(
                status=core["status"],
                final_text=(
                    result.get("synthesis", core["synthesis"])
                    if d.get("topics") and core["status"] == "complete" and not diff
                    else None
                ),
                screening=core["screening"],
                sample_size=core["sample_size"],
                contrasts=core["contrasts"][:20],
                gap_checks=[
                    (x["gap_index"], x["verdict"], x["counterexamples"], x["unresolved"][:15])
                    for x in core["gap_checks"]
                ],
                matched=[m for m in core["matched_evidence"] if m["cross_method"] or m["opposite"]][:6],
                changed_windows=core["changed_windows"],
                resource_check=core["resource_check"][:10],
                undated=core["undated"],
                stages=[(s["years"], s["n"], s["ids"][:30]) for s in core["stages"]],
                annual_n=[r["n"] for r in core["annual"]],
                review=core["review"][:30],
                mismatches=diff[:20],
                result_sha256=sha(target.read_bytes()),
            )
        )
    )
    return 2 if diff or core["review"] or core["status"] == "partial" else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, ValueError, TypeError, IndexError, OSError, AttributeError) as exc:
        print(
            f"ERROR {type(exc).__name__}: {exc}. Check current files and draft. Prior results retained on input errors.",
            file=sys.stderr,
        )
        sys.exit(1)
