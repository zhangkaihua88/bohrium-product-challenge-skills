"""Exercise CLI and original-source pointers in temporary copies of the synthetic example."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def exercise(root, split):
    def run(action, annotation=None, expect=0):
        command = [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(SKILL / "scripts/frontier.py"),
            action,
            "--root",
            str(root),
        ]
        if annotation is not None:
            save(root / "annotation.json", annotation)
            command += ["--fill", str(root / "annotation.json")]
        p = subprocess.run(command, capture_output=True, encoding="utf-8", timeout=30)
        check(p.returncode == expect, f"{action}: {p.returncode} {p.stderr[:250]} {p.stdout[-500:]}")
        return json.loads(p.stdout)

    case = read(SKILL / "examples/input/case.json")
    fill = read(SKILL / "examples/fill.json")
    if split:
        case["sources"] = []
        for rec in case["records"]:
            rec["source_id"] = "document-" + rec["id"]
            case["sources"].insert(0, {"source_id": rec["source_id"], "text": rec.pop("text")})
        for row in fill["rows"]:
            row["quote"] = 1
    (root / "input").mkdir(parents=True)
    save(root / "input/case.json", case)
    run("prepare")
    check(read(root / "output/result.json")["status"] == "partial", "inventory status")
    check(run("finish", fill)["annual_n"] == [1, 0, 1], "unexpected annual counts")
    result = root / "output/result.json"
    original = result.read_bytes()
    payload = read(result)
    check(payload["annual"][-1]["growth"] is None, "zero denominator")
    check(payload["gap_checks"][0]["verdict"] == "none_match_in_scope", "condition screen")
    resolved = 0
    for row in payload["evidence_matrix"]:
        for hit in row["evidence"]:
            where = hit["locator"].split(":L")[0]
            table, index, field = where.split("#/")[1].split("/")
            check(table == ("sources" if split else "records"), "wrong table")
            item = case[table][int(index)]
            check(
                item.get("source_id", item.get("id")) == (row.get("source_id") or row["id"]),
                "wrong row",
            )
            start, end = hit["span"]
            check(item[field][start:end] == hit["quote"], "wrong excerpt")
            resolved += 1
    check(resolved == len(case["records"]), "check all rows")
    bad = {"rows": [{"id": fill["rows"][0]["id"], "quote": "No such text in the example."}]}
    rejected = run("finish", bad, expect=2)
    check(not rejected["saved"] and result.read_bytes() == original, "complete result overwritten")
    check(not run("verify")["mismatches"], "replay mismatch")
    return {"joined": split, "verified_quotes": resolved, "complete_result_preserved": True}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        checks = [
            exercise(Path(directory) / label, mode)
            for label, mode in (("inline", False), ("linked", True))
        ]
    print(json.dumps(checks, ensure_ascii=False))
