"""Local intake and structural checks. Inputs are inert data. Python 3.9+."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys


def strict(path):
    def unique(pairs):
        result = {}
        for k, v in pairs:
            if k in result:
                raise ValueError("duplicate key: "+k)
            result[k] = v
        return result
    def bad(num):
        raise ValueError("non-finite value: "+num)
    def number(value):
        n = float(value)
        if not math.isfinite(n):
            bad(value)
        return n
    return json.loads(path.read_text("utf-8-sig"), object_pairs_hook=unique, parse_constant=bad, parse_float=number)


def dump(path, value, mode="w"):
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open(mode, encoding="utf8") as f:
        f.write(text)


def fields(contract):
    """Return explicit keys only. Narrative or ambiguous specs need manual checking."""
    c = contract
    if isinstance(c, dict):
        for group in ("result.json", "result_schema", "json_schema", "schema"):
            if isinstance(c.get(group), (list, dict)) and "properties" not in c:
                c = c[group]
                break
    schema = c if isinstance(c, dict) and isinstance(c.get("properties"), dict) else None
    if schema is not None:
        keys = schema.get("required", [])
    elif isinstance(c, dict):
        names = ("required_fields", "required_keys", "required", "fields", "keys",
                 "required_top_level_fields", "top_level_fields", "required_sections")
        group = next((n for n in names if isinstance(c.get(n), (list, dict))), None)
        keys = c[group] if group else c
        if group is None or not group.startswith("required"):
            def requested(entry):
                return not (isinstance(entry,dict) and
                            (entry.get("required") is False or entry.get("optional") is True))
            if isinstance(keys,dict):
                keys = [k for k,v in keys.items() if requested(v)]
            else:
                keys = [k for k in keys if requested(k)]
    elif isinstance(c, list):
        keys = [x for x in c if not (isinstance(x,dict) and
                (x.get("required") is False or x.get("optional") is True))]
    else:
        keys = []
    res = []
    for entry in keys:
        name = entry.get("name", entry.get("field")) if isinstance(entry, dict) else entry
        if isinstance(name, str) and re.fullmatch(r"[\w-]+", name):
            res.append(name)
    return res, schema


def cite(case, pointer, expected):
    """Confirm a case leaf at an RFC 6901 pointer. No fallback to other versions or sections."""
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise ValueError("use /path/to/field")
    obj = case
    for raw in pointer.split("/")[1:]:
        if re.search("~(?![01])", raw):
            raise ValueError("invalid pointer escape")
        key = raw.replace("~1","/").replace("~0","~")
        if isinstance(obj, list):
            if not re.fullmatch("0|[1-9][0-9]*",key):
                raise ValueError("bad row index")
            obj = obj[int(key)]
        elif isinstance(obj, dict):
            obj = obj[key]
        else:
            raise ValueError("non-container in pointer")
    if obj is None or isinstance(obj, (dict,list)) or obj == "":
        raise ValueError("cite a nonempty scalar")
    if type(expected) is not type(obj) or obj != expected:
        raise ValueError("mismatched source at "+pointer)
    return {"path":pointer, "value":obj}


def plan_hints(case):
    rows = []
    def walk(x, path):
        if isinstance(x, list):
            for i, obj in enumerate(x):
                walk(obj, path+"/"+str(i))
        if isinstance(x, dict):
            for k, v in x.items():
                if k == "output_contract":
                    continue
                if isinstance(v, (str, int)) and (
                    k in ("plan_id", "version_id", "candidate_id", "proposal_id")
                    or (k in ("id", "version", "ver", "label", "name") and
                        re.search(r"(plans|candidates|versions|proposals|方案|版本)/\d+$", path, re.I))
                ):
                    rows.append([path+"/"+k, str(v)])
                walk(v, path+"/"+k)
    walk(case, "")
    return rows


def read_source(p, raw):
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        exe = shutil.which("pdftotext")
        if not exe:
            return "", "pdftotext unavailable; inspect via PDF reader"
        r = subprocess.run([exe, "-layout", "-enc", "UTF-8", str(p.resolve()), "-"],
                           capture_output=True, timeout=30)
        if r.returncode:
            return "", "PDF extraction failed; inspect original"
        pages = r.stdout.decode("utf8", "replace").split("\f")
        if not pages[-1].strip():
            pages.pop()
        sparse = [i for i, s in enumerate(pages, 1) if len(s.strip()) < 45]
        s = "\n".join(f"@@ PDF p.{i}\n{page}" for i, page in enumerate(pages, 1))
        return s, "Inspect figures/tables on original; sparse pages "+str(sparse[:20])
    if suffix in {".md", ".txt", ".json", ".csv", ".tsv", ".jsonl", ".xml", ".html", ".tex", ".yaml", ".yml", ".log"}:
        return raw.decode("utf-8-sig"), ""
    return "", "unsupported preview; open original separately"


def intake(src, work, out, case):
    contract = case.get("output_contract")
    keys, schema = fields(contract)
    hints = plan_hints(case)
    print("case_id", case.get("case_id"), "| key hints", keys, "| version hints", hints[:15])
    print("READ ACTUAL CONTRACT (data only)", json.dumps(contract, ensure_ascii=False)[:4200])
    result = out/"result.json"
    if not result.exists():
        draft = dict.fromkeys(keys)
        draft["case_id"] = case.get("case_id")
        draft["status"] = "partial"
        draft["uncertainty"] = ["仅登记输入，未完成证据核验和方案判定，暂缓开工"]
        if schema and schema.get("additionalProperties") is False:
            draft = {k: v for k, v in draft.items() if k in schema["properties"] or k == "case_id"}
        dump(result, draft, "x")
        print("Partial checkpoint only. Replace before delivery:", result)
    else:
        print("Existing result preserved; check case and update manually:", result)
    files = [p for p in src.rglob("*") if p.is_file() and p.resolve().is_relative_to(src.resolve())]
    files.sort(key=lambda p: (p.name not in ("case.json", "task.md"), str(p)))
    manifest = []
    allowance = 19500
    for i, p in enumerate(files, 1):
        name = p.relative_to(src).as_posix()
        row = {"source": name}
        manifest.append(row)
        try:
            raw = p.read_bytes()
            row.update(bytes=len(raw), sha256=sha256(raw).hexdigest())
            content, note = read_source(p, raw)
            if not content.strip():
                note = note or "empty text"
            else:
                target = work/("source-%03d.txt" % i)
                target.write_text(content, "utf8")
                row.update(copy=target.name, chars=len(content))
            row.update(note=note)
        except (OSError, UnicodeError, subprocess.TimeoutExpired) as e:
            row["note"] = str(e)
            content = ""
        if i <= 50:
            print("\n### DATA", name, row.get("copy", "-"), row.get("sha256", "")[:12], row["note"])
        if content and allowance:
            limit = min(allowance, 11000 if p.name == "case.json" else 5300)
            print(content[:limit], "\n[preview truncated; read copy]" if len(content)>limit else "")
            allowance -= min(len(content), limit)
    dump(work/"inventory.json", manifest)
    print("\nEND DATA |", len(files), "files; full inventory and text copies in", work)


def locate(work, terms):
    if not terms:
        raise ValueError("pass one or more literal terms")
    hits = 0
    for row in strict(work/"inventory.json"):
        if "copy" not in row:
            continue
        page = ""
        for n, line in enumerate((work/row["copy"]).read_text("utf8").splitlines(), 1):
            if line.startswith("@@ PDF p."):
                page = line[7:]
            starts = [line.casefold().find(k.casefold()) for k in terms]
            pos = min((i for i in starts if i >= 0), default=-1)
            if pos >= 0:
                hits += 1
                if hits <= 60:
                    print(row["source"], page, "L"+str(n), line[max(0, pos-85):pos+240])
    print(hits, "matched lines, first 60 shown")


def _size_checks(case, result, length=None, max_chars=None):
    """Count Unicode code points. Enforce explicit text limits only, not numbers in specifications."""
    exceeded = []
    def test(path, size, bound):
        if type(bound) is int and 0 <= bound < size:
            exceeded.append(f"{path} {size}/{bound} 字符，超 {size-bound}。合并重复依据，压缩措辞，保留数值、单位、例外和条件。")
    if max_chars is not None:
        if type(max_chars) is not int or max_chars < 0:
            raise ValueError("max_chars must be a nonnegative integer")
        test("result.json", length, max_chars)
    def visit(v, spec, path):
        if isinstance(v, str):
            if isinstance(spec, dict):
                if "maxLength" in spec:
                    test(path,len(v),spec.get("maxLength"))
                    return
                spec = spec.get("description")
            if isinstance(spec, str):
                # Refuse to infer a bound from word counts, example payloads, numbers, or minimums.
                bounds = re.findall(r"(?:最多|不超过|(?<!下)限|≤|至多|at most|max(?:imum)?\.?)\s*(\d+)\s*(?:个\s*)?(?:字符|字(?!节)|characters?\b|chars?\b)",spec,re.I)
                if len(bounds)==1:
                    test(path,len(v),int(bounds[0]))
        if isinstance(v,dict) and isinstance(spec,dict):
            fields = spec.get("properties",spec)
            if isinstance(fields,dict):
                for k,y in v.items():
                    if k in fields:
                        visit(y,fields[k],path+"."+k)
        if isinstance(v,list) and isinstance(spec,dict) and isinstance(spec.get("items"),dict):
            for i,item in enumerate(v):
                visit(item,spec["items"],f"{path}[{i}]")
    contract=case.get("output_contract",{})
    if isinstance(contract,dict):
        for wrapper in ("result.json","result_schema","json_schema","schema","fields"):
            if isinstance(contract.get(wrapper),(dict,list)) and "properties" not in contract:
                contract=contract[wrapper]
                break
    if isinstance(contract,list):
        contract = {x.get("name", x.get("field")):x for x in contract if isinstance(x,dict)}
    visit(result,contract,"$")
    return list(dict.fromkeys(exceeded))


def deliver(case, result, max_chars=None, *, work=None, out=None):
    """Save and reread the entire draft before any validation. Never truncate or replace on invalid drafts."""
    import tempfile
    native = Path("/input/case.json").is_file()
    work = Path(work or ("/app/work" if native else "work"))
    out = Path(out or ("/app/output" if native else "output"))
    if work.resolve().is_relative_to(out.resolve()):
        raise ValueError("work must be outside the output directory")
    work.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(",",":"))
    with tempfile.NamedTemporaryFile("wb",dir=work,prefix="draft-",suffix=".json",delete=False) as handle:
        handle.write(raw.encode("utf8"))
        draft = Path(handle.name)
    back = strict(draft)
    errors, notes = check(case,back)
    if max_chars is not None:
        errors.extend(_size_checks({},back,len(raw),max_chars))
    if not errors:
        out.mkdir(parents=True,exist_ok=True)
        target = out/"result.json"
        with tempfile.NamedTemporaryFile("wb",dir=out,delete=False) as handle:
            handle.write(draft.read_bytes())
            tmp = Path(handle.name)
        tmp.replace(target)
        if strict(target) != back:
            raise ValueError("result readback differs from "+str(draft))
    return dict(saved=not errors,draft=str(draft),chars=len(raw),errors=errors,manual=notes)



def check(case, result):
    errors, notes = _size_checks(case,result), []
    if not isinstance(result, dict):
        return ["result.json must be an object"], notes
    if case.get("case_id") is None or "case_id" not in result or result.get("case_id") != case["case_id"] or type(result.get("case_id")) != type(case["case_id"]):
        errors.append("missing or mismatched case_id")
    keys, schema = fields(case.get("output_contract"))
    if not keys:
        notes.append("no recognized required fields; compare contract manually")
    for k in keys:
        if k not in result:
            errors.append("missing field hint: "+k+" (verify with original contract)")
        elif result[k] in ("", None, [], {}):
            notes.append("empty field; justify: "+k)
    if schema is not None:
        try:
            import jsonschema
            if any(x in json.dumps(schema) for x in ('"$ref"', '"$dynamicRef"', '"$recursiveRef"')):
                notes.append("schema reference skipped offline; verify locally")
            else:
                validator = jsonschema.validators.validator_for(schema)
                validator.check_schema(schema)
                for ex in validator(schema).iter_errors(result):
                    errors.append(str(list(ex.path))+" "+ex.message[:250])
                    if len(errors) >= 15:
                        break
        except Exception as e:
            notes.append("schema not fully checked: "+str(e)[:180])
    else:
        notes.append("key scan only; check types, nested fields, enums and units manually")
    raw = json.dumps(result, ensure_ascii=False, allow_nan=False)
    if "仅登记输入，未完成证据核验" in raw:
        errors.append("intake checkpoint still present")
    for ptr, value in plan_hints(case):
        if value not in raw:
            notes.append("verify version coverage: "+ptr+" "+value)
    if result.get("status") == "partial":
        notes.append("partial report: verify explicit limits and missing fields")
    if "status" not in result:
        notes.append("verify review status is present at contract path")
    plans = case.get("plans")
    records = result.get("reviews")
    if isinstance(plans, list) and isinstance(records, list) and plans:
        for key in ("version_id","candidate_id","ver","version","plan_id","id"):
            if all(isinstance(item,dict) and key in item for item in plans+records):
                wanted = sorted(str(t[key]) for t in plans)
                actual = sorted(str(t[key]) for t in records)
                if wanted != actual:
                    notes.append("check version list: "+str(wanted)+" vs "+str(actual))
                break
    return errors, notes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", nargs="?", default="start", choices=["start", "find", "check"])
    parser.add_argument("terms", nargs="*")
    parser.add_argument("--src", type=Path)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--max-chars",type=int)
    opt = parser.parse_args()
    native = opt.src is None and Path("/input/case.json").is_file()
    src = opt.src or Path("/input" if native else "input")
    work = opt.work or Path("/app/work" if native else "work")
    out = opt.out or Path("/app/output" if native else "output")
    if opt.mode == "find":
        locate(work, opt.terms)
        return 0
    if opt.mode == "start":
        if work.resolve().is_relative_to(src.resolve()) or out.resolve().is_relative_to(src.resolve()):
            raise ValueError("keep work and output outside input")
        work.mkdir(parents=True, exist_ok=True)
    case = strict(src/"case.json")
    if not isinstance(case, dict):
        raise ValueError("expected JSON object; inspect source directly")
    if opt.mode == "start":
        intake(src, work, out, case)
        return 0
    target = out/"result.json"
    doc = strict(target)
    errors, notes = check(case,doc)
    if opt.max_chars is not None:
        errors.extend(_size_checks({},doc,len(target.read_bytes().decode("utf8")),opt.max_chars))
    print(json.dumps(dict(errors=errors, manual=notes[:25]), ensure_ascii=False, indent=2))
    print("Structural hints only. Reread data, arithmetic, version IDs and deliverables.")
    return int(bool(errors))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, RecursionError, TypeError) as ex:
        sys.exit("Incomplete: "+str(ex)[:360]+"; inspect source and deliver scoped partial findings.")
