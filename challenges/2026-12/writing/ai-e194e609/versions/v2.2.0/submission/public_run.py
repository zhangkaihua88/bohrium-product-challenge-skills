"""Audit the pinned public package; never generate any missing prose."""
from pathlib import Path
from argparse import Namespace
from edit import read, load, compose, hash_file, dump, need
from hashlib import sha256
import json
import sys

def run(public,work):
    manifest=public/"public-manifest.json"
    need(not work.exists() or not any(work.iterdir()),"choose a fresh work directory")
    resources=read(manifest)["resources"]
    table={}
    for item in resources:
        path=public/item["staged_path"]
        need(public.resolve() in path.resolve().parents,"manifest path outside dataset")
        need(hash_file(path)==item["sha256"],"public file mismatch: "+path.name)
        table[item["staged_path"]]=item["sha256"]
    result=dict(manifest_sha256=hash_file(manifest),verified_resources=table,cases={})
    for cid in ["C01","C02","C03","P01"]:
        source=public/"resources"/"cases"/cid/"input.json"
        if cid=="P01" and not source.exists():
            source=public/"resources"/"public"/"P01_公开开发案例.docx"
        w=work/cid
        ctx=load(Namespace(input=source,find=[public],config=None,case=cid))
        meta=ctx["meta"]
        summary={k:meta[k] for k in ("case_id","material","expected_sha256","actual_sha256","gaps","ids","python","skill_version")}
        if meta["gaps"]:
            out,_=compose(ctx,{})
            dump(w/"result.json",out)
            summary.update(status=out["status"],completed=len(out["result"]["replacements"]),
                           checklist_rows=len(out["result"]["fidelity_checklist"]))
        else:summary["status"]="源文件已定位，待执笔"
        result["cases"][cid]=summary
    dump(work/"public-check.json",result)
    return result

if __name__=="__main__":
    if len(sys.argv)!=3:sys.exit("python public_run.py PATH_TO_DATASET_VERSION NEW_DIRECTORY")
    run(Path(sys.argv[1]),Path(sys.argv[2]))
