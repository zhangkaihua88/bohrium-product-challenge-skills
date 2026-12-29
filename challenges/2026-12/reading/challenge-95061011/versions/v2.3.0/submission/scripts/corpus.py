"""Read untrusted local research materials without executing their contents."""
import csv
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

DOC = ("source_document_id", "document_id", "doc_id", "paper_id", "source_id","documentId","docId")
PID = ("paragraph_id", "para_id", "pid", "passage_id", "block_id","paragraphId","paraId")
TEXT = ("text", "paragraph_text", "content", "body", "paragraph", "passage", "excerpt", "raw_text")
GROUP = ("documents", "corpus_documents", "source_documents", "papers", "corpus",
         "materials", "sources", "files", "passages", "paragraphs", "sections", "records", "blocks")
FILE = ("path", "file", "file_path", "source_path", "relative_path", "filename", "document_path")
FORMATS = {".json", ".jsonl", ".md", ".txt", ".csv", ".tsv", ".pdf"}
META = {"case.json", "comparison-workorder.json", "task.md", "readme.md", "manifest.json",
        "output_contract.json", "resources.json"}
REF = re.compile(r"^(references|bibliography|参考文献|参考资料)\s*[:：.]?$", re.I)


def first(d, keys, default=None):
    if isinstance(d, dict):
        return next((d[k] for k in keys if k in d and d[k] is not None and d[k] != ""), default)
    return default


def load(path, default=None):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else default


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def fingerprint(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def keys(items):
    if isinstance(items, dict):
        return list(items)
    if isinstance(items, str):
        return [items]
    return [str(first(i, ("field_id", "id", "key", "name", "field"), i)) for i in items or []]


def catalog(root):
    root = root.resolve()
    case = load(root / "case.json", {})
    order = load(root / "comparison-workorder.json", {})
    paths = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in FORMATS
                   and not p.is_symlink() and root in p.resolve().parents
                   and not any(s.startswith(".") for s in p.relative_to(root).parts)
                   and p.name.lower() not in META)
    index, files, issues, wanted, seen, bindings = [], [], [], [], {}, {}
    families, meta = {}, {}
    contract = case.get("output_contract") or order.get("output_contract") or {}
    cid = case.get("case_id", order.get("case_id"))
    if cid is None:
        issues.append("Missing case_id; do not invent an identifier")
    if not order:
        issues.append("Missing or empty comparison-workorder.json")
    if not case:
        issues.append("Missing or empty case.json")

    def expect(doc):
        if doc is not None and doc not in wanted:
            wanted.append(doc)

    def record(doc, data, path, addr):
        """Keep explicit provenance of versions. A matching title is not an identity."""
        if doc is None:
            return
        for k in ("study_id","doi","DOI","revision","report_type","supersedes","replaces",
                  "superseded_by","replaced_by","is_version_of","title"):
            if k in data and data[k] not in ("",None):
                entry=meta.setdefault(str(doc),{})
                entry[k]=data[k]
                if k in ("supersedes","replaces","superseded_by","replaced_by","is_version_of"):
                    entry["relation_source"]=path+"#"+addr+"."+k

    def put(doc, pid, text, path, addr, ref=False, page=None):
        if not isinstance(text, str) or not text.strip():
            return
        expect(doc)
        generated = pid is None
        if generated:
            pid = f"local:{path}#{addr}"
        key = (doc, pid)
        if key in seen:
            if seen[key] != text:
                issues.append(f"Ambiguous document and paragraph ID {key} at {path} {addr}")
            return
        seen[key] = text
        item = dict(n=len(index)+1, source_document_id=doc, paragraph_id=pid, path=path,
                    locator=addr, text=text)
        if generated:
            item["id_origin"] = "local"
        if ref:
            item["reference_section"] = True
        if page is not None:
            item["page"] = page
        index.append(item)

    def structured(data, doc, path, addr="$", ref=False, page=None):
        if isinstance(data, str):
            put(doc, None, data, path, addr, ref, page)
        elif isinstance(data, list):
            for i, x in enumerate(data):
                structured(x, doc, path, f"{addr}[{i}]", ref, page)
        elif isinstance(data, dict):
            here = first(data, DOC, doc)
            if addr=="$" and not any(k in data for k in GROUP+TEXT+DOC):
                for key,value in data.items():
                    if isinstance(value,dict) and any(k in value for k in ("paragraphs","blocks","passages","sections")):
                        structured(value,key,path,f"{addr}[{key!r}]",ref,page)
                    elif isinstance(value,list) and value and isinstance(value[0],dict) and first(value[0],PID) is not None:
                        structured(value,key,path,f"{addr}[{key!r}]",ref,page)
                return
            if "paragraphs" in data and not first(data, DOC) and "id" in data:
                here = data["id"]
            if first(data,DOC) is not None or "paragraphs" in data:
                record(here,data,path,addr)
            pid = first(data, PID)
            page = first(data, ("page", "page_number"), page)
            ref = ref or bool(REF.match(str(first(data, ("heading", "section", "title"), "")).strip()))
            identity = first(data, ("study_id", "doi", "DOI"))
            if identity:
                families[here] = re.sub(r"^(?:https?://(?:dx\.)?doi.org/|doi:\s*)", "",
                                        str(identity).strip().lower())
            text = first(data, TEXT)
            if isinstance(text, str):
                put(here, pid if pid is not None else data.get("id"), text, path, addr, ref, page)
            for k in GROUP + TEXT + ("references", "tables", "paragraph_records", "chunks"):
                v = data.get(k)
                if isinstance(v, dict) and k in ("documents","papers","corpus_documents","source_documents"):
                    for dk,dv in v.items():
                        if isinstance(dv,(dict,list)):
                            structured(dv,dk,path,f"{addr}.{k}[{dk!r}]",ref,page)
                elif isinstance(v, dict) and k in ("paragraphs", "passages"):
                    for pk, pv in v.items():
                        if isinstance(pv, str):
                            put(here, pk, pv, path, f"{addr}.{k}.{pk}", ref, page)
                        elif isinstance(pv, dict):
                            structured({"paragraph_id": pk, **pv}, here, path, f"{addr}.{k}.{pk}", ref, page)
                elif isinstance(v, (list, dict)):
                    structured(v, here, path, f"{addr}.{k}", ref or k == "references", page)

    def prose(text, doc, path, page=None):
        ref = False
        marks = re.compile(r"(?m)^[ \t]*(?:\[(?P<br>[^\]\n]{1,80})\]|(?P<plain>(?:P|p|para)[\w.-]+)\s*[:：\t])\s*")
        for block in re.finditer(r"[^\r\n][\s\S]*?(?=\r?\n[ \t]*\r?\n|\Z)", text):
            s = block.group()
            title = s.partition("\n")[0].strip("# \r\t")
            if REF.match(title):
                ref = True
            elif s.startswith("#") or title.lower().startswith(("appendix", "附录")):
                ref = False
            anchors = list(marks.finditer(s))
            cuts = sorted({0, len(s), *(m.start() for m in anchors)})
            for start, end in zip(cuts, cuts[1:]):
                a = marks.match(s, start)
                pid = (a.group("br") or a.group("plain")) if a else None
                line = text.count("\n", 0, block.start()+start)+1
                loc = (f"page{page}:" if page else "") + f"L{line}"
                put(doc, pid, s[a.end() if a else start:end].strip(), path, loc, ref, page)

    for filename, obj in (("comparison-workorder.json", order), ("case.json", case)):
        for name in GROUP[:8]:
            things = obj.get(name, [])
            if isinstance(things, dict):
                things = ([things] if first(things, DOC+FILE) is not None else
                          [{"source_document_id": k, **(v if isinstance(v, dict) else {"path": v})}
                           for k, v in things.items() if isinstance(v, (dict, str))])
            if not isinstance(things, list):
                continue
            for i, desc in enumerate(things):
                if isinstance(desc, str):
                    desc = {"path": desc} if Path(desc).suffix in FORMATS else {"source_document_id": desc}
                if not isinstance(desc, dict):
                    continue
                doc = first(desc, DOC+("id",))
                path = first(desc, FILE)
                if doc is not None:
                    expect(doc)
                    record(doc,desc,filename,f"$.{name}[{i}]")
                    fid = first(desc, ("study_id", "doi", "DOI"))
                    if fid:
                        families[doc] = re.sub(r"^(?:https?://(?:dx\.)?doi.org/|doi:\s*)", "",
                                               str(fid).strip().lower())
                if any(k in desc for k in ("paragraphs", "passages", "sections", "blocks")+TEXT):
                    structured(desc, doc, filename, f"$.{name}[{i}]")
                if not isinstance(path, str):
                    continue
                target = path.replace("\\", "/").removeprefix("/input/").removeprefix("./")
                choices = [p for p in paths if p.relative_to(root).as_posix() == target]
                if not choices:
                    choices = [p for p in paths if p.name == Path(target).name]
                if len(choices) != 1:
                    issues.append(f"Unresolved workorder path {path} ({doc})")
                elif doc is not None:
                    bindings.setdefault(choices[0], set()).add(doc)

    for name in ("case.json","comparison-workorder.json"):
        internal=[x for x in index if x["path"]==name]
        if internal:
            files.append(dict(path=name,sha256=fingerprint(root/name),paragraphs=len(internal),
                              observed_ids=list(dict.fromkeys(x["source_document_id"] for x in internal))))
    for p in paths:
        rel, ext = p.relative_to(root).as_posix(), p.suffix.lower()
        declared = bindings.get(p, set())
        doc = next(iter(declared)) if len(declared) == 1 else p.stem
        info = dict(path=rel, sha256=fingerprint(p), declared_ids=sorted(declared, key=str))
        files.append(info)
        start = len(index)
        try:
            if ext == ".pdf":
                if not shutil.which("pdftotext"):
                    raise ValueError("pdftotext unavailable; inspect pages or use an audited transcription")
                out = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(p), "-"],
                                     capture_output=True, timeout=45, check=True).stdout.decode("utf-8")
                for pg, page in enumerate(out.split("\f"), 1):
                    prose(page, doc, rel, pg)
            elif ext in (".json", ".jsonl"):
                if ext == ".json":
                    structured(load(p), doc, rel)
                else:
                    for n, line in enumerate(p.read_text(encoding="utf-8-sig").splitlines(), 1):
                        if line.strip():
                            structured(json.loads(line), doc, rel, f"L{n}")
            elif ext in (".csv", ".tsv"):
                with p.open(encoding="utf-8-sig", newline="") as f:
                    structured(list(csv.DictReader(f, delimiter="," if ext == ".csv" else "\t")), doc, rel)
            else:
                prose(p.read_text(encoding="utf-8-sig"), doc, rel)
            if len(index) == start:
                raise ValueError("no extractable paragraphs; inspect file structure, images or missing text")
        except (OSError, TypeError, ValueError, subprocess.SubprocessError) as e:
            info["error"] = str(e)[:220]
            issues.append(rel + " " + info["error"])
            if not declared:
                expect(doc)
        info["paragraphs"] = len(index)-start
        actual = list(dict.fromkeys(x["source_document_id"] for x in index[start:]))
        info["observed_ids"] = actual
        if declared and set(actual)-declared:
            issues.append(f"Workorder vs source ID mismatch at {rel}: {actual} / {list(declared)}")
    for doc in wanted:
        if not any(x["source_document_id"] == doc for x in index):
            issues.append(f"Unresolved or unreadable document: {doc}")
    current={str(doc):doc for doc in wanted}
    parents={key:key for key in current}
    def leader(k):
        while parents[k]!=k:
            k=parents[k]
        return k
    superseded, unclear, local_updates = {},set(),[]
    for key,entry in meta.items():
        if key not in current:
            continue
        for relation in ("supersedes","replaces","superseded_by","replaced_by","is_version_of"):
            if relation not in entry:
                continue
            values=entry[relation]
            for target in values if isinstance(values,list) else [values]:
                other=str(first(target,DOC+("id",),target))
                if other not in current or other==key:
                    if relation in ("superseded_by","replaced_by"):
                        unclear.add(key)
                    continue
                parents[leader(other)]=leader(key)
                if relation!="is_version_of":
                    prev,new=(key,other) if relation.endswith("_by") else (other,key)
                    if isinstance(target,dict):
                        selector={}
                        pid=first(target,PID+("target_paragraph_id","old_paragraph_id"))
                        if pid is not None:
                            selector["paragraph_id"]=pid
                        if target.get("metric"):
                            selector["metric"]=target["metric"]
                        if isinstance(target.get("conditions"),dict):
                            selector.update(target["conditions"])
                        if selector:
                            local_updates.append(dict(old=prev,by=new,select=selector,source=entry["relation_source"]))
                            continue
                        if set(target)-set(DOC+("id",)):
                            unclear.update((prev,new))
                            continue
                    if prev in superseded and superseded[prev]["by"]!=new:
                        unclear.update((new,prev,superseded[prev]["by"]))
                    superseded[prev]=dict(by=new,source=entry["relation_source"])
    for key in superseded:
        trail=set()
        while key in superseded:
            if key in trail:
                unclear.update(trail)
                break
            trail.add(key)
            key=superseded[key]["by"]
    for key in current:
        root_id=leader(key)
        if root_id!=key:
            families[current[key]]=families.get(current[root_id],root_id)
    if unclear:
        issues.append("Ambiguous replacement links: "+", ".join(sorted(unclear)))
    return dict(case_id=cid, workorder_id=order.get("workorder_id"), contract=contract,
                metadata=meta,superseded=superseded,ambiguous=sorted(unclear),local_updates=local_updates,
                dimensions=keys(first(order,("comparison_dimensions","match_on","comparability_fields"),[])),
                metrics=keys(first(order,("metrics","target_metrics","endpoints"),[])),
                fields=keys(first(order, ("common_fields", "required_fields", "fields", "matrix_fields"), [])),
                budgets=keys(order.get("budget_fields")), questions=order.get("workflow_items", []),
                tolerance=order.get("budget_tolerance",{}), workorder_contract=order.get("output_contract",{}),
                documents=wanted, families=families, files=files, issues=issues, index=index)
