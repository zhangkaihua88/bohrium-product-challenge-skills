"""Case intake, bounded evidence excerpts and structural read-back. No external services."""
import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from ledger import need, save


def read(path):
    def pairs(kv):
        need(len(dict(kv)) == len(kv), "duplicate keys in " + str(path))
        return dict(kv)

    def bad(token):
        raise ValueError("invalid number " + token)
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=pairs, parse_constant=bad)


def fields(contract):
    """Conservative list of required keys. Source instructions remain authoritative."""
    if isinstance(contract, list):
        return [f if isinstance(f, str) else f.get('name', f.get('field'))
                for f in contract if isinstance(f, str) or isinstance(f, dict) and (f.get('name') or f.get('field'))]
    if not isinstance(contract, dict):
        return []
    for k in ("required", "required_fields", "fields", "required_keys", "result_json_fields"):
        if isinstance(contract.get(k), list):
            return fields(contract[k])
    for k in ("result.json", "result_json", "properties"):
        if isinstance(contract.get(k), dict):
            return fields(contract[k])
    return list(contract)


def schema_issues(value, spec, key="$"):
    """Shallow JSON Schema dialect only. Never mutate the payload or infer extra facts."""
    if not isinstance(spec, dict):
        return
    types = {"object":dict, "array":list, "string":str, "integer":int,
             "number":(int,float), "boolean":bool, "null":type(None)}
    kind = spec.get("type")
    if isinstance(kind,str) and kind in types:
        if not isinstance(value,types[kind]) or (kind in {"number","integer"} and type(value) is bool):
            yield f"{key}: expected {kind}"
            return
    if isinstance(spec.get("enum"),list) and value not in spec["enum"]:
        yield f"{key}: value not in enum"
    if isinstance(value, dict) and isinstance(spec.get("properties"),dict):
        props = spec["properties"]
        for k in (spec["required"] if isinstance(spec.get("required"), list) else []):
            if isinstance(k,str) and k not in value:
                yield f"{key}.{k}: missing"
        for k,v in value.items():
            if k in props:
                yield from schema_issues(v, props[k], key+"."+k)
            elif spec.get("additionalProperties") is False:
                yield f"{key}.{k}: unlisted"
    if isinstance(value, list) and isinstance(spec.get("items"),dict):
        for i,v in enumerate(value):
            yield from schema_issues(v,spec["items"],f"{key}[{i}]")


def check(case, result):
    need(isinstance(result, dict), "expected object result")
    need(case.get('case_id') is not None and type(case['case_id']) is type(result.get('case_id')) and case['case_id'] == result.get('case_id'), "case_id mismatch")
    contract = case.get('output_contract', {})
    required = fields(contract)
    spec = contract
    if isinstance(contract, dict):
        spec = contract.get("result.json",contract.get("result_json",contract))
    problems = list(schema_issues(result,spec))
    for k in required:
        if k not in result:
            problems.append("missing: " + k)
        elif result[k] is None or isinstance(result[k], str) and not result[k].strip():
            problems.append("unfilled: " + k)
    return problems


def locate(root, rel):
    root = Path(root).resolve()
    path = (root / rel).resolve()
    need(root in path.parents and path.is_file(), "invalid input path")
    return path


def view(root, rel, page=1, end=None):
    """Read supplied text or text layer of specific physical PDF page(s)."""
    p = locate(root, rel)
    if p.suffix.lower() == '.pdf':
        tool = shutil.which('pdftotext')
        need(tool, "pdftotext unavailable, inspect original page separately")
        need(1 <= page <= (end or page) < page + 20, "request 1-20 PDF pages")
        proc = subprocess.run([tool, "-layout", "-enc", "UTF-8", "-f", str(page), "-l",
                               str(end or page), str(p), "-"], timeout=20, capture_output=True, check=True)
        text = proc.stdout.decode('utf8')
        need(text.strip(), "empty PDF text, inspect the rendered page")
        return text
    need(p.stat().st_size <= 12_000_000, "inspect large source in chunks")
    return p.read_text(encoding='utf-8-sig')


def find(root, rel, terms, start=1, limit=18):
    """Keyword hints for visual verification, never promoted to verified citations."""
    need(terms and all(t.strip() for t in terms), "need literal search terms")
    pdf = str(rel).lower().endswith(".pdf")
    text = view(root,rel,start,start+19 if pdf else None)
    hits = []
    for page, body in enumerate(text.split(chr(12)) if pdf else [text], start=start):
        for line, s in enumerate(body.splitlines(),start=1):
            if not pdf and line < start:
                continue
            positions = [s.casefold().find(t.casefold()) for t in terms]
            pos = min((i for i in positions if i >= 0),default=-1)
            if pos >= 0:
                hits.append({"page":page if pdf else None, "line":line,
                             "context":s[max(0,pos-80):pos+160].strip()})
                if len(hits) == limit:
                    return hits
    return hits


def cite(rel, fragment, page=None, root=None):
    """Find the exact fragment in actual text. Does not validate scientific interpretation."""
    need(0 < len(fragment.strip()) <= 240, "use a short specific fragment")
    root = Path(root) if root else paths()[0]
    if str(rel).lower().endswith(".pdf"):
        need(page, "name physical PDF page")
    text = view(root, rel, page or 1)
    idx = text.find(fragment)
    need(idx >= 0 and text.find(fragment, idx+1) < 0, f"missing or ambiguous fragment in {rel}")
    return dict(file=str(rel), page=page, line=1+text[:idx].count('\n'), quote=fragment)


def paths():
    return ((Path("/input"), Path("/app/work"), Path("/app/output"))
            if Path("/input/case.json").is_file() else (Path("input"), Path("work"), Path("output")))


def deliver(payload, root=None, out=None):
    base, _, default = paths()
    case = read(locate(root or base, "case.json"))
    path = Path(out or default) / "result.json"
    if isinstance(payload,dict) and "case_id" not in payload:
        payload = dict(case_id=case.get("case_id"),**payload)
    need(isinstance(payload, dict) and case.get("case_id") is not None and
         type(payload.get("case_id")) is type(case["case_id"]) and payload.get("case_id")==case["case_id"],
         "check case_id")
    save(path, payload)
    issues = check(case, read(path))
    print(f"{path}: {path.stat().st_size} bytes. Contract key warnings: {issues or 'none'}")
    return issues


def intake(root, work, out):
    case = read(locate(root, "case.json"))
    need(isinstance(case, dict) and case.get("case_id") is not None, "case_id missing")
    manifest = {}
    files = [p for p in root.rglob("*") if p.is_file() and not p.is_symlink()]
    for p in sorted(files):
        name = p.relative_to(root).as_posix()
        p = locate(root, name)
        size = p.stat().st_size
        manifest[name] = {"bytes": size}
        if size <= 16_000_000:
            manifest[name]["sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
    save(work / "sources.json", manifest)
    partial = out / "result.json"
    if not partial.exists():
        skeleton = dict.fromkeys(fields(case.get('output_contract', {})))
        skeleton.update(case_id=case['case_id'], status='partial', sources=[], changes=[],
                        uncertainty=['Intake only. No model, booking or recommendation validated.'])
        save(partial, skeleton)
    else:
        old = read(partial)
        need(isinstance(old,dict) and old.get("case_id")==case["case_id"],
             "output holds another case, use a separate output directory")
    print('Contract', json.dumps(case.get("output_contract"), ensure_ascii=False)[:2500])
    print('Files (first 80)', list(manifest)[:80], 'see', work/'sources.json')
    budget = 12000
    for rel in sorted(manifest, key=lambda n: (n != "case.json", n != "task.md", n)):
        if Path(rel).suffix.lower() not in {'.json', '.md', '.txt', '.csv', '.tsv', '.yaml', '.yml'}:
            continue
        limit = min(budget, 5600 if rel in ("case.json", "task.md") else 2100)
        if limit <= 0:
            break
        try:
            text = view(root, rel)
        except (UnicodeError, ValueError, OSError) as e:
            print(rel, str(e)[:150])
            continue
        print(f"\n--- {rel} {'[partial]' if len(text)>limit else ''}")
        print(text[:limit])
        budget -= min(limit, len(text))


if __name__ == '__main__':
    i, w, o = paths()
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', type=Path, default=i)
    ap.add_argument('--work', type=Path, default=w)
    ap.add_argument('--output', type=Path, default=o)
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--view')
    ap.add_argument('--find', nargs="+")
    ap.add_argument('--page', type=int, default=1)
    ap.add_argument('--line', type=int, default=1)
    args = ap.parse_args()
    if args.check:
        result = read(args.output / 'result.json')
        issues = check(read(locate(args.input, 'case.json')), result)
        print("Status:", result.get('status'), "Contract warnings:", issues[:40] or "none",
              "Review nested structure, evidence and numeric claims independently.")
        raise SystemExit(int(bool(issues)))
    elif args.view and args.find:
        start = args.page if args.view.lower().endswith(".pdf") else args.line
        print(json.dumps(find(args.input,args.view,args.find,start),ensure_ascii=False))
    elif args.view:
        lines = view(args.input, args.view, args.page).split('\n')
        print('\n'.join(f"{j+1} {lines[j]}" for j in range(max(0, args.line-1),
                                                           min(len(lines), args.line+99)))[:15000])
    else:
        intake(args.input, args.work, args.output)
