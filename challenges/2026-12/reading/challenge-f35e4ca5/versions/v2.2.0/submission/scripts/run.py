"""Produce an early evidence packet, then compile reviewed observations atomically."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from materials import read_json, paragraph_index, scope_of, table_object, capture_context, text_of
from vision import inspect_image, measure, check_box, open_image, trace


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(root, work, case, prep):
    index = paragraph_index(read_json(root / "material.json"))
    scope = scope_of(case, root)
    ids = list(scope["required_literal_source_table_ids"])
    specs = [f if isinstance(f, dict) else {"file": f} for f in scope["required_actual_image_files"]]
    paths = [f["file"] for f in specs]
    if len(set(paths)) != len(paths) or len(set(ids)) != len(ids) or not (ids or paths):
        raise ValueError("Empty or duplicate scope")
    tables = {key: table_object(key, index.get(key)) for key in ids}
    images = {f["file"]: inspect_image(root, f, work, i, prep) for i, f in enumerate(specs, 1)}
    files = {name: digest(root / name) for name in ("case.json", "material.json", "organizer-supplied-scope.json", "task.md")
             if (root / name).is_file()}
    files.update({path: item.get("sha256") for path, item in images.items()})
    return index, tables, images, files


def template(case, tables, images, files):
    return {"case_id": case["case_id"], "input_sha256": files,
            "tables": {key: {"headers": [], "units": [], "groups_conditions": "", "findings": [],
                             "notes": [], "limits": [], "claims": []} for key in tables},
            "images": {path: {"type": "", "caption": "", "panels": [], "axes": "", "legend": "",
                              "observations": [], "plots": [], "errors_significance": "", "scale_bar": "",
                              "limits": [], "claims": []} for path in images},
            "caption_only": [], "unresolved": [], "synthesis": [], "extra_contract": {}}


def filled(obj, keys, owner):
    for key in keys:
        if key not in obj or obj[key] is None or obj[key] == [] or obj[key] == {} or not str(obj[key]).strip():
            raise ValueError(f"{owner}: missing {key}")


def anchor(index, raw, owner, paper, image=None):
    filled(raw, ["paragraph_id", "quote", "condition", "location", "text", "kind"], owner)
    key = raw["paragraph_id"]
    source = index.get(key)
    quote = raw["quote"]
    if raw["kind"] not in ("direct", "inference", "undetermined"):
        raise ValueError(f"{owner}: kind must be direct / inference / undetermined")
    if source is None or not isinstance(quote, str) or not quote.strip() or len(quote) > 300:
        raise ValueError(f"{owner}: unknown paragraph or invalid short quote {key}")
    if quote not in source["text"] and (source["table"] is None or quote not in text_of(source["table"])):
        raise ValueError(f"{owner}: quote must be a contiguous verbatim excerpt of {key}: {quote[:48]}")
    evidence = {"paragraph_id": key, "quote": quote, "pointer": source["location"]}
    if image:
        check_box(raw["box"], image["size_px"])
        evidence.update(file=owner, box_px=raw["box"], sha256=image["sha256"])
    return {**raw, "source_id": paper, "object": owner, "evidence": evidence}


def validate_rows(rows, raw, key):
    # Sequential alignment prevents inventing, editing, reordering or reusing source text.
    if not isinstance(rows, list) or not rows or not all(isinstance(row, list) and row for row in rows):
        raise ValueError(f"{key}: manual_rows must be a nonempty matrix of source strings")
    at = 0
    for r, row in enumerate(rows, 1):
        for c, val in enumerate(row, 1):
            if not isinstance(val, str):
                raise ValueError(f"{key} R{r}C{c}: preserve the original string")
            pos = raw.find(val, at)
            if pos == -1:
                raise ValueError(f"{key} R{r}C{c}: literal {val!r} absent or out of order")
            at = pos + len(val)


def compile_case(case, index, tables, images, files, review, final):
    if review["case_id"] != case["case_id"] or review["input_sha256"] != files:
        raise ValueError("Input changed. Re-scan before reusing any observations.")
    source = case.get("source") or {}
    paper = source.get("paper_id", case["case_id"]) if isinstance(source, dict) else case["case_id"]
    claims, issues, pending, done = [], [], [], []
    def note(obj, why, action):
        issues.append({"object": obj, "reason": why, "handoff": action})
    for category, inventory in (("tables", tables), ("images", images)):
        if set(review[category]) != set(inventory):
            raise ValueError(f"Review must cover precisely the supplied {category}")
        for key, item in inventory.items():
            data = review[category][key]
            if "error" in item or not final or data.get("pending"):
                pending.append(key)
                note(key, item.get("error") or data.get("pending") or "已建档，尚未完成证据复核",
                     "在提供的材料中检查该对象，修复后重新执行。")
                continue
            is_img = category == "images"
            expected = (["type", "caption", "panels", "axes", "legend", "observations", "errors_significance", "scale_bar"]
                        if is_img else ["headers", "units", "groups_conditions", "findings"])
            filled(data, expected + ["claims"], key)
            if not isinstance(data.get("limits"), list):
                raise ValueError(f"{key}: limits must be a list of boundary notes")
            extra = {k:v for k,v in data.items() if k not in ("claims", "pending", "plots", "manual_rows")}
            reserved = set(item) & set(extra)
            if reserved:
                raise ValueError(f"{key}: cannot overwrite {sorted(reserved)}")
            if is_img:
                item["plots"] = [measure(p, item["size_px"]) for p in data.get("plots", [])]
            elif data.get("manual_rows"):
                validate_rows(data["manual_rows"], item["raw"], key)
                item.update(rows=data["manual_rows"], layout="manually aligned with raw", span_origin={})
            elif not item["rows"] and not data.get("layout_limit"):
                raise ValueError(f"{key}: restore manual_rows or state layout_limit for an unsegmentable table")
            if not is_img and not any(c.get("paragraph_id") == key for c in data["claims"]):
                raise ValueError(f"{key}: at least one claim must cite the actual source table")
            item.update(extra)
            item["claim_indices"] = []
            for claim in data["claims"]:
                item["claim_indices"].append(len(claims))
                claims.append(anchor(index, claim, key, paper, item if is_img else None))
            for limitation in data["limits"] + [data.get("layout_limit")]:
                if limitation:
                    note(key, limitation, "核对该对象原图、脚注或正文条件。")
            done.append(key)
    gaps, synthesis = [], []
    for gap in review["caption_only"]:
        filled(gap, ["label", "paragraph_id", "quote"], "caption_only")
        pid = gap["paragraph_id"]
        if pid not in index or gap["quote"] not in index[pid]["text"]:
            raise ValueError(f"Caption quote must match {pid}")
        gaps.append({**gap, "source_id": paper, "location": index[pid]["location"],
                     "status": "caption_only", "limit": "仅有文字，无可用像素，不恢复坐标、数据或误差线。"})
        note(gap["label"], "未提供像素，属于清单外图注。", f"文字见 {pid}，若需数字化请补原图。")
    for summary in review["synthesis"]:
        synthesis.append(len(claims))
        claims.append(anchor(index, summary, "cross_check", paper))
    for remark in review["unresolved"]:
        note("case", remark, "回查涉及的原始段落，不擅改冲突数值。")
    status = "answered" if not pending else "partial"
    if pending and not done and all("error" in ob for ob in [*images.values(), *tables.values()]):
        status = "insufficient_evidence"
    result = {"case_id": case["case_id"], "status": status,
              "result": {"images": list(images.values()), "tables": list(tables.values()),
                         "caption_only": gaps, "synthesis_claim_indices": synthesis,
                         "coverage": {"required": list(images)+list(tables), "completed": done, "pending": pending}},
              "claims": claims, "uncertainties": issues, "sources": {"paper": source, "input_sha256": files},
              "status_reason": ("全部清单内对象完成有边界解析；仅有图注的其他图不计为缺交。" if not pending
                                else "部分对象待核对，见 pending 和 uncertainties。"),
              "change_records": ["原始文件只读，按清单提取原表并登记图片。"] +
                                (["逐字引文匹配、像素区域和可选标定复算，保留原始单位和疑点。"] if final else [])}
    for name in case.get("output_contract", {}):
        if name not in result:
            if final and name not in review["extra_contract"]:
                raise ValueError(f"Supply additional output field: extra_contract.{name}")
            result[name] = review["extra_contract"].get(name)
    return result


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["scan", "finish", "verify", "probe"])
    p.add_argument("--root", type=Path, help="local parent directory of input, work and output")
    p.add_argument("--image", type=int, default=1, help="one-based scope order")
    p.add_argument("--box", nargs=4, type=int)
    p.add_argument("--color")
    p.add_argument("--tolerance", type=float, default=36)
    p.add_argument("--step", type=int, default=4)
    args = p.parse_args()
    root, work, out = (tuple(args.root/d for d in ("input", "work", "output")) if args.root else
                       (Path("/input"), Path("/app/work"), Path("/app/output")))
    work.mkdir(parents=True, exist_ok=True)
    dest = out / "result.json"
    path = work / "review.json"
    scan = args.action == "scan"
    case = {}
    try:
        case = read_json(root/"case.json")
        filled(case, ["case_id"], "case.json")
        index, tables, images, files = inventory(root, work, case, scan)
        if args.action == "probe":
            if args.image < 1 or args.image > len(images) or not args.box:
                raise ValueError("Provide a valid --image index and --box left top right bottom")
            item = list(images.values())[args.image - 1]
            if item.get("error"):
                raise ValueError(item["error"])
            im = open_image(root/item["file"])
            check_box(args.box, im.size)
            crop = im.crop(tuple(args.box))
            zoom = 3 if max(crop.size) < 1100 else 1
            crop.resize((crop.width*zoom,crop.height*zoom)).save(work/"region.png")
            data = {"box": args.box, "zoom": zoom, "pixel_at_center": im.getpixel(tuple(
                (args.box[i]+args.box[i+2])//2 for i in (0,1)))}
            if args.color:
                data["samples"] = trace(im, args.box, args.color, args.tolerance, args.step)
            write(work/"probe.json", data)
            print("Review region.png and probe.json; all candidates require visual confirmation.")
            return
        if scan:
            review = template(case, tables, images, files)
            if not path.exists():
                write(path, review)
            else:
                old = read_json(path)
                if old["input_sha256"] != files:
                    write(work/"review.new.json", review)
                    raise ValueError("Input changed. Separate previous results and replace review.json with review.new.json.")
            write(work/"context.json", capture_context(index, tables))
            write(work/"inventory.json", {"images": images, "tables": tables})
        else:
            review = read_json(path)
        result = compile_case(case, index, tables, images, files, review, not scan)
        if args.action == "verify":
            if result != read_json(dest):
                raise ValueError("Different result on reconstruction. Run finish and inspect.")
        elif not scan or not dest.exists() or read_json(dest).get("status") == "input_error":
            write(dest, result)
        print(args.action, case["case_id"], f"{len(index)} paragraphs", f"{len(images)} images",
              f"{len(tables)} tables", f"{len(result['claims'])} claims", "inventory ready" if scan else result["status"])
        if not scan and result["status"] != "answered":
            print("pending", result["result"]["coverage"]["pending"])
    except (KeyError, TypeError, ValueError, OSError, OverflowError, IndexError) as exc:
        if scan and not dest.exists():
            write(dest, {"case_id": case.get("case_id") if isinstance(case, dict) else None,
                         "status":"input_error", "result":{}, "claims":[], "sources":["case.json","material.json"],
                         "uncertainties":[{"reason": str(exc), "handoff":"核实输入 JSON、材料路径和范围清单后重试。"}],
                         "change_records":[]})
        print(f"{args.action} blocked: {exc}", file=sys.stderr)
        sys.exit(2)

if __name__ == "__main__":
    cli()

