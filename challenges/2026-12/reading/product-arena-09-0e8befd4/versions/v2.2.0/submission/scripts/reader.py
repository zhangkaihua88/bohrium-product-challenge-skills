"""Link an existing answer to literal source ranges, or query it without changing any files."""
import argparse
from array import array
import json
from pathlib import Path
import sys
import unicodedata

from case_run import material_refs
from inline_material import add_inline_material
from output_contract import case_identifier, contract_schema, shape_errors
from source_index import LIGATURES, completes_token, index_files, normalize, read_json, stable_id, write_json


def folded(text):
    """Map each searchable code point back to an original code point. No case or sign folding."""
    letters, at = [], array("I")
    for i, c in enumerate(text):
        for part in unicodedata.normalize("NFD", c.translate(LIGATURES)):
            if part.isspace():
                if not letters or letters[-1] == " ":
                    continue
                part = " "
            letters.append(part)
            at.append(i)
    return "".join(letters), at


def fields(case, root, index):
    for src in index["sources"]:
        for u in src["units"]:
            loc = {k:u[k] for k in ("page", "paragraph_id", "json_pointer") if u.get(k) is not None}
            if "json_pointer" in loc:
                raw = case
                for token in loc["json_pointer"][1:].split("/"):
                    raw = raw[int(token)] if isinstance(raw, list) else raw[token.replace("~1","/").replace("~0","~")]
                if not isinstance(raw, str):
                    continue
            elif u["page"]:
                if u["method"] != "pdf_text":
                    continue
                raw = "\n".join(u["lines"])
            else:
                raw = (root / src["ref"]).read_bytes().decode("utf-8-sig")
            yield {**loc,"source":src["ref"],"source_id":src["source_id"]}, raw, folded(raw)


def locate(piece, units):
    item = {"quote":piece} if isinstance(piece, str) else dict(piece)
    exact = item.get("quote")
    if not isinstance(exact,str) or not normalize(exact):
        raise ValueError("Each evidence item needs a nonempty quote")
    needle = folded(normalize(exact))[0]
    hits = []
    for loc, raw, (text, offsets) in units:
        if any(item.get(k) is not None and item[k]!=loc.get(k)
               for k in ("source","source_id","page","paragraph_id","json_pointer")):
            continue
        pos = text.find(needle)
        while pos >= 0:
            stop = pos+len(needle)
            a, b = offsets[pos], offsets[stop-1]+1
            segment = raw[a:b]
            if completes_token(text,pos,stop) and normalize(segment)==normalize(exact):
                # Offsets count Unicode code points in the original field, text file or extracted page.
                hit = {**item,**loc,"start":a,"end":b,"quote":segment}
                hit["id"] = item.get("id") or stable_id("ev",[loc,a,b])
                hits.append(hit)
            pos = text.find(needle,pos+1)
    if len(hits)>1 and type(item.get("start")) is int and type(item.get("end")) is int:
        hits = [x for x in hits if (x["start"],x["end"])==(item["start"],item["end"])]
    if len(hits)!=1:
        raise ValueError(f"{len(hits)} matching spans for {exact[:75]!r}. Check source, page, paragraph_id or position.")
    return hits[0]


def statement(row):
    return next((row[k] for k in ("statement","claim","claim_text","text") if isinstance(row.get(k),str)
                 and row[k].strip()), "")


def source_rows(data):
    provided=data.get("sources") or []
    return [dict(value,ref=key) for key,value in provided.items()] if isinstance(provided,dict) else provided


def sources(data, case, index, cited):
    by_ref = {}
    for row in source_rows(data):
        ref = row.get("ref",row.get("source"))
        if ref is None and len(cited)==1:
            ref = next(iter(cited))
        if not ref or ref in by_ref:
            raise ValueError("Give each external source its own ref path")
        by_ref[ref]=row
    for src in index["sources"]:
        ref = src["ref"]
        if ref not in cited:
            continue
        row = dict(by_ref.get(ref,{}))
        if row.get("sha256") not in (None,src["sha256"]):
            raise ValueError(f"{ref} changed since citation. Recheck this version before binding.")
        row.update(ref=ref,source_id=src["source_id"],sha256=src["sha256"])
        if ref=="case.json" and isinstance(case.get("paper"),dict) and all(
                unit.get("json_pointer","").startswith("/paper/") for unit in src["units"]):
            for key in ("title","authors","year","version","doi","paper_id","data_origin"):
                if key in case["paper"]:
                    row[key]=case["paper"][key]
            row["record"]="/paper"
        if src["format"]=="pdf":
            row["extractor"]=src["extractor"]
        by_ref[ref]=row
    return list(by_ref.values())


def bind(data, root, case):
    cid = case_identifier(case)
    if data.setdefault("case_id",cid)!=cid:
        raise ValueError("case_id differs from the supplied case")
    paths, _ = material_refs(root,case,None)
    index = index_files(root,paths)
    add_inline_material(index,root/"case.json",case)
    all_sources=index["sources"]
    # Retain a caller's foreign keys, including a previously chosen local bibliography ID.
    for row in source_rows(data):
        ref=row.get("ref",row.get("source"))
        alias=row.get("source_id",row.get("id"))
        for src in all_sources:
            if alias and (src["ref"]==ref or (ref is None and len(all_sources)==1)):
                src["source_id"]=alias
    units = list(fields(case,root,index))
    claims = data.get("assertions",data.get("claims"))
    if not isinstance(claims,list):
        raise ValueError("Expected assertions[] or claims[]. For a different contract use its own fields directly.")
    used, ids = set(), set()
    for key,items in [("assertions",claims),("uncertainties",data.get("uncertainties",[])),("change_log",data.get("change_log",[]))]:
        if not isinstance(items,list):
            continue
        for i,row in enumerate(items):
            if key=="assertions":
                if not isinstance(row,dict) or not statement(row):
                    raise ValueError(f"assertions[{i}] needs a statement")
                row["id"] = row.get("id") or row.get("assertion_id") or stable_id("a",[cid,statement(row),row.get("scope"),row.get("knowledge")])
                if row["id"] in ids:
                    raise ValueError(f"Repeated assertion id at row {i}. Merge identical findings or distinguish scopes.")
                ids.add(row["id"])
            if not isinstance(row,dict) or "evidence" not in row:
                continue
            group=row["evidence"]
            if not isinstance(group,list):
                raise ValueError(f"{key}[{i}].evidence must be an array")
            try:
                linked=[locate(e,units) for e in group]
            except ValueError as exc:
                raise ValueError(f"{key}[{i}] {exc}") from exc
            used.update(e["source"] for e in linked)
            row["evidence"]=linked
    if used:
        data["sources"]=sources(data,case,index,used)
        for record in data["sources"]:
            if "metadata_evidence" in record:
                record["metadata_evidence"]=[locate({"source":record["ref"],**e},units)
                                             for e in record["metadata_evidence"]]
        aliases=[r["source_id"] for r in data["sources"] if r.get("source_id")]
        if len(aliases)!=len(set(aliases)):
            raise ValueError("Distinguish sources with separate identifiers")
    spec=case.get("output_contract")
    if isinstance(spec,(dict,list)):
        problems=shape_errors(data,contract_schema(spec))
        if problems:
            raise ValueError("Check case contract: "+" | ".join(problems[:4]))
    return claims


def lookup(rows, args):
    selected=[]
    for row in rows:
        if args.find and args.find.casefold() not in statement(row).casefold():
            continue
        for condition in args.where:
            path,sep,expected=condition.partition("=")
            if not sep:
                raise ValueError("Use --where scope.field=value")
            cur=row
            for part in path.split("."):
                cur=cur.get(part) if isinstance(cur,dict) else None
            if cur is None or str(cur)!=expected:
                break
        else:
            selected.append(row)
    return selected


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("bind","query"))
    local=Path("input/case.json").is_file() and not Path("/input/case.json").is_file()
    p.add_argument("--input",type=Path,default=Path("input" if local else "/input"))
    p.add_argument("--result",type=Path,default=Path("output/result.json" if local else "/app/output/result.json"))
    p.add_argument("--where",action="append",default=[])
    p.add_argument("--find")
    args=p.parse_args()
    try:
        root=args.input.resolve(strict=True)
        data=read_json(args.result)
        claims=bind(data,root,read_json(root/"case.json"))
        if args.action=="bind":
            if args.find or args.where:
                raise ValueError("Filters are only for query")
            write_json(args.result,data)
            if read_json(args.result)!=data:
                raise ValueError("Saved JSON differs from the checked content")
            print(json.dumps({"file":str(args.result),"case_id":data["case_id"],"claims":len(claims),
                "linked_spans":sum(len(a.get("evidence",[])) for a in claims),
                "without_evidence":[a["id"] for a in claims if not a.get("evidence")],
                "answer":str(data.get("answer",""))[:300]},ensure_ascii=False))
        else:
            if data!=read_json(args.result):
                raise ValueError("Result has missing or changed anchors. Review and bind again.")
            selected=lookup(claims,args)
            refs={e["source"] for a in selected for e in a.get("evidence",[])}
            print(json.dumps({"case_id":data["case_id"],"status":data.get("status"),"matches":len(selected),
                "assertions":selected,"sources":[s for s in source_rows(data) if s.get("ref") in refs],
                "case_limits":data.get("uncertainties",[])},ensure_ascii=False))
    except (KeyError,IndexError,TypeError,ValueError,AttributeError,OSError) as exc:
        p.exit(2,f"{exc}\n")


if __name__=="__main__":
    sys.stdout.reconfigure(encoding="utf8")
    sys.stderr.reconfigure(encoding="utf8")
    main()
