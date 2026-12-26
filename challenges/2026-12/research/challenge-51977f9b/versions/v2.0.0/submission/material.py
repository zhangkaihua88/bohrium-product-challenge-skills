"""Read only the supplied corpus. All locators are relative to its root."""
from pathlib import Path
from functools import lru_cache
import csv
import hashlib
import json
import re
import subprocess
import unicodedata


def ensure(test, message):
    if not test:
        raise ValueError(message)


def compact(x):
    return json.dumps(x, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def read(path):
    def unique(pairs):
        ensure(len(pairs) == len(dict(pairs)), f"{path.name}: JSON 键重复")
        return dict(pairs)
    return json.loads(path.read_text("utf-8-sig"), object_pairs_hook=unique)


def write(path, data, raw=False):
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text((data if raw else compact(data)) + "\n", "utf8")
    temp.replace(path)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inventory(root):
    info = {}
    for path in sorted(root.rglob("*")):
        ensure(not path.is_symlink(), "输入有符号链接，请核实授权范围")
        if path.is_file():
            h = hashlib.sha256()
            with path.open("rb") as f:
                for block in iter(lambda: f.read(1024*1024), b""):
                    h.update(block)
            info[path.relative_to(root).as_posix()] = h.hexdigest()
    return info


def child(pointer, key):
    return pointer + "/" + str(key).replace("~", "~0").replace("/", "~1")


def at(data, pointer):
    if pointer:
        ensure(pointer.startswith("/"), f"{pointer}: 使用 / 开头的 JSON Pointer")
        for part in pointer[1:].split("/"):
            key = part.replace("~1", "/").replace("~0", "~")
            if isinstance(data, list):
                ensure(key.isdigit(), f"{pointer}: 数组下标应为非负整数")
                key = int(key)
            data = data[key]
    return data


@lru_cache(maxsize=16)
def document(root, name):
    path = (root/name).resolve()
    ensure(root in path.parents and path.is_file(), f"文件不在输入目录或不存在 {name}")
    ext = path.suffix.lower()
    if ext == ".json":
        return read(path)
    if ext == ".pdf":
        r = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45)
        ensure(r.returncode == 0 and r.stdout.strip(), f"{name}: PDF 需复核图像或 OCR")
        return {f"page{i}": page for i, page in enumerate(r.stdout.decode().split("\f"), 1)
                if page.strip()}
    if ext in (".csv", ".tsv"):
        with path.open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f, delimiter="\t" if ext == ".tsv" else ","))
    text = path.read_text("utf-8-sig")
    if ext == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    return text


def locate(root, route):
    name, ptr = route.split("#", 1) if "#" in route else ("case.json", route)
    return name + "#" + ptr, at(document(root, name), ptr)


def leaves(obj, p):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from leaves(v, child(p, k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from leaves(v, child(p, i))
    elif obj is not None:
        yield p, obj if isinstance(obj, str) else compact(obj)


def table(root, route, keys):
    p, items = locate(root, route)
    ensure(isinstance(items, (list, dict)), f"{route}: 用数组或按 ID 索引的对象")
    rows = {}
    for k, item in (enumerate(items) if isinstance(items, list) else items.items()):
        ensure(isinstance(item, dict), f"{route}/{k} 非对象，请指定恰当的题录路径")
        fallback = str(k) if isinstance(items, dict) else child(p, k)
        ident = str(first(item, keys, fallback))
        # Never overwrite a reused ID. Keep an explicit row locator as the working key.
        key = ident if ident not in rows else child(p, k)
        ensure(key not in rows, f"{key}: 请先给行分配唯一编号")
        rows[key] = (child(p, k), item, ident)
    return rows


def first(obj, keys, default=""):
    return next((obj[k] for k in keys if k in obj and obj[k] not in (None, "")), default)


def normalize(s):
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())


def matches(text, term):
    # Short tokens like L must not match unrelated English words. Chinese needs substring matching.
    w = normalize(term)
    left = r"(?<![a-z0-9])" if re.match("[a-z0-9]", w) else ""
    right = r"(?![a-z0-9])" if re.search("[a-z0-9]$", w) else ""
    return re.search(left + re.escape(w) + right, text) is not None


def matrix(root, plan):
    rid = [plan["rid"]] if plan.get("rid") else ["record_id", "id", "source_id", "uid"]
    sid = [plan["sid"]] if plan.get("sid") else ["source_id", "id", "uid"]
    rows = table(root, plan["records"], rid)
    sources = table(root, plan["sources"], sid) if "sources" in plan else {}
    links = plan.get("join", {})
    ensure(set(links) <= rows.keys(), "join 含未知记录")
    out = {}
    for k, (ptr, row, rid0) in rows.items():
        src = str(links.get(k, first(row, [plan.get("fk", "source_id"), "sourceId", "paper_id"], rid0)))
        node = sources.get(src)
        obj = node[1] if node else {}
        db = str(first(row, [plan.get("db", "database"), "index", "collection", "db"], "local"))
        texts, present = [], {}
        for field in plan["fields"]:
            vals = []
            for record in (row, obj):
                try:
                    val = at(record, field if field.startswith("/") else child("", field))
                    vals += [normalize(t) for _, t in leaves(val, "") if t]
                except (KeyError, TypeError, IndexError):
                    pass
                if vals:
                    break
            present[field] = bool(vals)
            texts.extend(vals)
        got = {g: [w for w in words if any(matches(t, w) for t in texts)]
               for g, words in plan["terms"].items()}
        meta = dict(record_id=rid0, source_id=src, database=db, row=ptr)
        if node:
            meta["source"] = node[0]
        elif "sources" in plan:
            meta["join_missing"] = True
        if k != rid0:
            meta["key"] = k
        for field in ("title", "year", "doi", "pmid", "version", "trial_id", "study_id","cohort_id"):
            v = first(row, [field], obj.get(field))
            if v is not None:
                meta[field] = v
        out[k] = dict(meta=meta, matched=all(got.values()), terms=got, fields_found=bool(texts), present=present)
    return out, sorted(set(sources) - {a["meta"]["source_id"] for a in out.values()})


def anchor(root, meta, spec, attached=(), stage="", fields=()):
    """Find a verbatim quote within this record or its linked source only."""
    q = spec if isinstance(spec, str) else spec["quote"]
    ensure(isinstance(q, str) and q.strip(), f"{meta['record_id']}: 需要连续原句")
    where = "" if isinstance(spec, str) else spec.get("at", "")
    choices = [meta["row"]] + ([meta["source"]] if "source" in meta else [])
    if stage != "title":
        choices += list(attached)
    hits = []
    for route in choices:
        ptr, obj = locate(root, route)
        for loc, raw in leaves(obj, ptr):
            if where and loc != where:
                continue
            name = loc[len(ptr):].lower().strip("/").split("/")[0]
            if stage == "title" and name not in fields and name not in {
                "title","abstract","keywords","authors","author","journal","year","lang","language",
                "year_published","date","date_published","source_id","record_id","id","pmid","doi",
                "publication_type","type","version","title_zh","title_en","题名","标题","摘要","年份","文献类型"
            }:
                continue
            if stage == "full" and name in {
                "title", "abstract", "year", "keywords", "summary", "citation", "标题", "题名", "摘要",
                "source_id","record_id","doi","version","study_id","trial_id","pmid","id","cohort_id"
            }:
                continue
            j = raw.find(q)
            if j >= 0:
                hits.append((loc, j, raw))
                if raw.find(q, j+1) >= 0:
                    hits.append((loc, raw.find(q, j+1), raw))
    ensure(hits, f"{meta['record_id']}: 原句未命中当前记录/关联来源 {q[:70]}")
    p, start, text = hits[0]
    result = {"at": p, "quote": q, "chars": [start, start+len(q)]}
    if len(hits) > 1:
        result["matches"] = len(hits)
    if "\n" in text:
        result["line"] = text.count("\n", 0, start) + 1
    return result


def summary(rows):
    by_db = {}
    hints = {}
    for k, item in rows.items():
        m = item["meta"]
        group = by_db.setdefault(m["database"], dict(total=0, hits=[], misses=[], no_fields=[], field_coverage={}))
        group["total"] += 1
        for field, found in item["present"].items():
            group["field_coverage"][field] = group["field_coverage"].get(field, 0) + int(found)
        group["hits" if item["matched"] else "misses"].append(k)
        if not item["fields_found"]:
            group["no_fields"].append(k)
        for key in ("source_id", "doi", "pmid", "title","trial_id","study_id","cohort_id"):
            val = m.get(key)
            if val:
                value = normalize(str(val))
                if key == "doi":
                    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value)
                hints.setdefault(key + "=" + value, []).append(k)
    for group in by_db.values():
        group["hit_count"] = len(group["hits"])
    return by_db, {key: group for key, group in hints.items() if len(group) > 1}
