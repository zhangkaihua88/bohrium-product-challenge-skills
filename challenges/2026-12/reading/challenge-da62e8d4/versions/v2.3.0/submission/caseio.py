"""Offline input inventory, source anchors and result preflight, Python 3.9+."""
import argparse
import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

def require(test, message):
    if not test:
        raise ValueError(message)

def reject(t):
    raise ValueError("Non-finite JSON value " + t)

def unique(pairs):
    d = {}
    for k, v in pairs:
        require(k not in d, f"duplicate key {k!r}")
        d[k] = v
    return d

def load(p):
    obj = json.loads(Path(p).read_text("utf-8-sig"), parse_constant=reject, object_pairs_hook=unique)
    json.dumps(obj, allow_nan=False)
    return obj

def put(p, data):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as t:
        t.write(content.encode())
    os.replace(t.name, p)

def hashfile(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()

def inside(base, rel):
    base = Path(base).resolve()
    require(isinstance(rel, str) and rel and not Path(rel).is_absolute(), f"relative path required: {rel!r}")
    p = base / rel
    require(".." not in Path(rel).parts and p.resolve().is_relative_to(base), f"outside root: {rel}")
    require(not p.is_symlink(), f"symlink: {rel}")
    return p

def files(root):
    for p in sorted(root.rglob("*")):
        require(not p.is_symlink(), "symlink in input: " + str(p))
        if p.is_file():
            yield p.relative_to(root).as_posix(), p

def manifest(root):
    return {n: hashfile(p) for n, p in files(root)}

def inventory(root):
    items = {}
    for n,p in files(root):
        row = items[n] = {"bytes":p.stat().st_size, "sha256":hashfile(p)}
        if p.suffix.lower() == ".py" and row["bytes"] <= 2_000_000:
            try:
                tree = ast.parse(p.read_bytes())
                row["functions"] = {f"{a.lineno}:{a.name}":ast.unparse(a.args)[:500]
                                    for a in ast.walk(tree) if isinstance(a, (ast.FunctionDef, ast.AsyncFunctionDef))}
                row["cli"] = [f"{a.lineno} {ast.unparse(a)[:300]}" for a in ast.walk(tree)
                              if isinstance(a, ast.Call) and getattr(a.func,"attr","") == "add_argument"]
                row["imports"] = [ast.unparse(a)[:200] for a in ast.walk(tree) if isinstance(a,(ast.Import,ast.ImportFrom))]
            except Exception as e:
                row["parse_error"] = str(e)
    return items

def pages(p):
    if p.suffix.lower() != ".pdf":
        return [p.read_text("utf-8-sig")]
    if shutil.which("pdftotext"):
        raw = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(p), "-"],
                             check=True, capture_output=True, timeout=30).stdout.decode()
        return raw.rstrip("\f").split("\f")
    import fitz
    with fitz.open(p) as f:
        return [page.get_text() for page in f]

def squeeze(s):
    return " ".join(s.split())

def anchors(root, refs):
    """Anchor to exactly one physical PDF page or a closed UTF-8 line interval."""
    cache, result = {}, {}
    for key, item in refs.items():
        name,loc=item[:2]
        quote=item[2] if len(item)==3 else None
        require(len(item) in (2,3), "use file, locator and optional quote")
        path = inside(root, name)
        try:
            if name not in cache:
                cache[name] = pages(path)
            parts = cache[name]
            if path.suffix.lower() == ".pdf":
                require(re.fullmatch(r"p[1-9]\d*",loc), "PDF anchor must be pN")
                block = parts[int(loc[1:])-1]
            else:
                area = re.fullmatch(r"L([1-9]\d*)(?:-L?([1-9]\d*))?",loc)
                require(area, "text anchor must be LN or LN-M")
                a,b = int(area[1]), int(area[2] or area[1])
                lines = parts[0].splitlines()
                require(a <= b <= len(lines), "line out of range")
                block = "\n".join(lines[a-1:b])
            if quote is None:
                require(len(block.strip())<=500,"select a short literal excerpt")
                quote=block.strip()
            require(quote and squeeze(quote),"missing quote")
            if quote not in block:
                match=re.search(r"\s+".join(re.escape(t) for t in quote.split()),block)
                require(match is not None,"quote absent at anchor")
                quote=match[0]
            result[key] = {"file":name,"locator":loc,"quote":quote,"sha256":hashfile(path)}
        except Exception as e:
            raise ValueError(f"source {key} {name} {loc}: {e}") from e
    return result

def names(spec):
    if isinstance(spec, dict):
        return list(spec)
    if isinstance(spec, list):
        keys = []
        for f in spec:
            if isinstance(f,dict):
                f = next((f[k] for k in ("name","field","key","id","path") if k in f), None)
            if isinstance(f,str):
                keys.append(f)
        return keys
    return []

def fields(c):
    if not isinstance(c,dict):
        return names(c)
    for k in ("result.json","result_json","schema","json_schema","result_schema"):
        if isinstance(c.get(k),dict):
            return fields(c[k])
    if isinstance(c.get("properties"),dict):
        return list(dict.fromkeys([*names(c.get("required")), *c["properties"]]))
    for k in ("required_fields","fields","required_keys","output_fields","required","keys"):
        if names(c.get(k)):
            return names(c[k])
    return []  # unrecognized object might be notes rather than fields

def resolve(obj, selector):
    if selector in ("",None):
        return obj
    for k in selector.lstrip("/").split("/"):
        k = k.replace("~1","/").replace("~0","~")
        obj = obj[int(k)] if isinstance(obj,list) and k.isdecimal() else obj[k]
    return obj

def check(case, result, extra=None):
    require(isinstance(result,dict) and "case_id" in case and result.get("case_id") == case["case_id"]
            and type(result.get("case_id")) == type(case["case_id"]), "case_id mismatch")
    contract = case.get("output_contract")
    keys = fields(contract) if extra is None else extra
    require(isinstance(keys,list) and keys, "read output_contract and provide explicit actual field list via --keys file")
    empty = []
    for key in keys:
        require(isinstance(key,str) and key.strip() and key.strip("./"), "empty/invalid required key")
        try:
            # Dots in a schema property or an explicit JSON Pointer are literal.
            if isinstance(contract,dict) and key in contract.get("properties",{}):
                value = result[key]
            else:
                value = resolve(result, key if key.startswith("/") else key.replace(".","/"))
            if value in ([],{},None,""):
                empty.append(key)
        except Exception as e:
            raise ValueError("missing result field: " + key) from e
    schema = contract
    if isinstance(contract,dict):
        for k in ("result.json","result_json","schema","json_schema","result_schema"):
            if isinstance(contract.get(k),dict):
                schema = contract[k]
                break
    mode = "key presence only"
    if isinstance(schema,dict) and "properties" in schema and isinstance(schema["properties"],dict):
        try:
            import jsonschema
        except ImportError:
            mode += ", jsonschema unavailable"
        else:
            require(not re.search(r'"\$ref"\s*:\s*"(?!#)',json.dumps(schema)),"external schema references need offline review")
            jsonschema.validate(result,schema)
            mode = "jsonschema and keys"
    return {"validated":mode,"keys":keys,"empty_review":empty}

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    s = ap.add_subparsers(dest="action",required=True)
    p = s.add_parser("scan")
    p.add_argument("input",type=Path)
    p.add_argument("out",type=Path)
    p = s.add_parser("check")
    p.add_argument("case",type=Path)
    p.add_argument("draft",type=Path)
    p.add_argument("--keys",type=Path)
    p.add_argument("--publish",type=Path)
    a = ap.parse_args()
    if a.action == "scan":
        require(not a.out.resolve().is_relative_to(a.input.resolve()),"write inventory outside input")
        require((a.input/"case.json").is_file(),"missing case.json")
        case = load(a.input/"case.json")
        result = {"case_id":case.get("case_id"), "output_contract": case.get("output_contract"),
                  "inferred_keys":fields(case.get("output_contract")), "inventory":inventory(a.input)}
        put(a.out,result)
        print(json.dumps({**result, "inventory":list(result["inventory"])}, ensure_ascii=False)[:5000])
    else:
        draft = load(a.draft)
        stat = check(load(a.case),draft,load(a.keys) if a.keys else None)
        if a.publish:
            put(a.publish,draft)
            require(load(a.publish) == draft,"written JSON differs")
            stat["published_sha256"] = hashfile(a.publish)
        print(json.dumps(stat, ensure_ascii=False))

if __name__ == "__main__":
    main()
