"""Offline input inventory, source anchors and result preflight, Python 3.9+."""
import argparse
import ast
import csv
from decimal import Decimal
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

def anchors(root, refs, table_keys=(), rule_keys=()):
    """Anchor to exactly one physical PDF page or a closed UTF-8 line interval."""
    cache, result = {}, {}
    for key, ref in refs.items():
        require(isinstance(ref,(tuple,list)) and len(ref) in (2,3), f"invalid source {key}")
        name,loc=ref[:2]
        quote=ref[2] if len(ref)==3 else None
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
                require(len(block.strip())<=800, "choose a shorter passage or supply a literal excerpt")
                quote=block.strip()
            require(isinstance(quote,str) and quote.strip(),"empty source excerpt")
            if quote not in block:
                match=re.search(r"\s+".join(re.escape(x) for x in quote.split()),block)
                require(match is not None,"quote absent at anchor")
                quote=match.group()
            if key in rule_keys:
                # A clipped number such as '2.5' inside '12.50' is not a rule.
                require(block.count(quote)==1, "rule excerpt must be unique in its locator")
                i=block.index(quote)
                j=i+len(quote)
                require(not (quote[0].isdigit() and i and block[i-1] in "0123456789.+-−eE")
                        and not (quote[-1].isdigit() and j<len(block) and block[j] in "0123456789.eE"),
                        "incomplete numeric token in rule")
            if key in table_keys:
                lines = [ln for ln in block.splitlines() if quote in ln]
                require(len(lines)==1 and len(lines[0])<=800, "table anchor needs one identifiable row")
                quote=lines[0].strip()
            result[key] = {"file":name,"locator":loc,"quote":quote,"sha256":hashfile(path)}
        except Exception as e:
            raise ValueError(f"source {key} {name} {loc}: {e}") from e
    return result

def exact_number(raw):
    number=raw.replace("−","-").replace(" "," ").replace(" "," ")
    number=re.sub(r"\s*([EeDd])\s*", "e",number)
    form=r"[+-]?(?:(?:\d{1,3}(?: \d{3})+|\d+)(?:\.(?:\d{3}(?: \d{3})* \d{1,3}|\d*))?|\.\d+)(?:e[+-]?\d+)?"
    require(re.fullmatch(form,number), f"ambiguous/non-numeric cell {raw!r}")
    value=Decimal(number.replace(" ",""))
    native=int(value) if value==value.to_integral() and abs(value)<Decimal("1e50") else float(value)
    require(native==native and abs(native)!=float("inf") and Decimal(str(native))==value,
            "preserve high-precision data with a scaled integer reduction")
    return native

def from_token(row,key,raw,origin):
    value=exact_number(raw)
    require(key=="ref" or value>=0, f"negative {key}")
    if key in row:
        require(type(row[key]) in (int,float) and Decimal(str(row[key]))==Decimal(str(value)),
                f"{row['id']}: {key} differs from {origin['file']} {origin['locator']}")
    row[key]=value
    row[key+"_cell"]=raw

def source_values(rows, refs):
    """Read explicitly selected cells from raw sources, before running either method."""
    for row in rows:
        for dest in ("atol","rtol"):
            key = row.get(dest+"_from")
            if key is not None:
                anchor=refs[key]
                raw=anchor["quote"]
                tokens=re.findall(r"[+\-−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[EeDd][+\-−]?\d+)?",raw)
                require(len(tokens)==1 and "%" not in raw and "％" not in raw,
                        f"{dest}: cite a single literal in the comparison unit, convert percentages separately")
                from_token(row,dest,tokens[0],anchor)
        if "ref_column" not in row:
            require("uncertainty_column" not in row, "an uncertainty column needs its reference column")
            continue
        anchor = refs[row["source"]]
        raw = anchor["quote"]
        require(len(raw.splitlines())==1, "choose a single complete table line")
        sep = row.get("delimiter")
        if sep is not None:
            require(sep in (",",";","|","\t"), "explicit delimiter must be comma, tab, semicolon or pipe")
            fields = next(csv.reader([raw], delimiter=sep, strict=True))
        else:
            fields = re.split(r" {2,}|\t",raw.strip())
        if "uncertainty_column" in row:
            require(row["ref_column"]!=row["uncertainty_column"],"uncertainty must be a separate cell")
        for key,dest in (("ref_column","ref"),("uncertainty_column","reference_uncertainty")):
            if key not in row:
                continue
            k=row[key]
            require(type(k)==int and 0<=k<len(fields),f"{key} outside source row")
            token=fields[k].strip()
            from_token(row,dest,token,anchor)

def check_quotes(data,root):
    """Verify literal input quotes in the finished document, including nested objects."""
    found={}
    def walk(obj,path):
        if isinstance(obj,list):
            for i,v in enumerate(obj):
                walk(v,f"{path}/{i}")
        if isinstance(obj,dict):
            if "quote" in obj:
                for field in ("file","locator","quote"):
                    require(isinstance(obj.get(field),str) and obj[field].strip(),f"{path}: missing {field}")
                found[path]=(obj["file"],obj["locator"],obj["quote"])
            for key,v in obj.items():
                walk(v,f"{path}/{key}")
    walk(data,"")
    require(found,"no located quotes to check")
    actual=anchors(Path(root),found)
    for path,(_,_,quote) in found.items():
        require(quote==actual[path]["quote"], f"{path}: use literal source spacing")
    return len(found)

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

def check(case, result, extra=None, *, source_root=None):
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
    stats={"validated":mode,"keys":keys,"empty_review":empty}
    if source_root is not None:
        stats["verified_quotes"]=check_quotes(result,source_root)
    return stats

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
    p.add_argument("--source-root",type=Path,help="verify exact file/locator/quote entries against this input root")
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
        stat = check(load(a.case),draft,load(a.keys) if a.keys else None,source_root=a.source_root)
        if a.publish:
            put(a.publish,draft)
            require(load(a.publish) == draft,"written JSON differs")
            stat["published_sha256"] = hashfile(a.publish)
        print(json.dumps(stat, ensure_ascii=False))

if __name__ == "__main__":
    main()
