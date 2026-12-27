"""Single-pass image + literal table reading. Offline, no answers or lookup files."""
import argparse
import json
import re
import sys
from pathlib import Path
sys.dont_write_bytecode=True
from materials import read_json, text_of, capture_context
from run import inventory, write, anchor, template, compile_case
from series import sample, NUM

FIG=re.compile(r"^\s*(?:\*{0,2})(?:fig(?:ure)?\.?|图)\s*([sS]?\d+[a-zA-Z]?)(?=\s|[.:：、。()\]—-]|$)",re.I)
TAB=re.compile(r"^\s*(?:table|表)\s*[sS]?\d+",re.I)
NUMERIC=re.compile(NUM)
def snippet(text,n=110):
    return text.strip()[:n]

def make_claim(pid,quote,condition,location,text,**fields):
    return dict(paragraph_id=pid,quote=snippet(quote,180),condition=condition,location=location,
                text=text,kind="direct",**fields)

def row_quote(raw,row):
    found=next((line for line in raw.splitlines() if line.strip() and
                all(t in line for t in row if t)),None)
    if found:
        return snippet(found,165)
    pos=raw.find(row[-1]) if row else -1
    return snippet(raw[max(0,pos-55):max(pos,0)+95],150) or snippet(raw)

def table_evidence(index,key,item,review):
    if item.get("error"):
        return
    data=review["tables"][key]
    src=index[key]
    raw=src["text"] if src["table"] is None else text_of(src["table"])
    rows=item["rows"]
    if len(rows)<2 or len({len(row) for row in rows})>1 or not raw.strip():
        data["pending"]="原表未稳定分列，请对照 raw 核对表头、空格及脚注。"
        return
    before=list(index).index(key)
    above=list(index)[before-1] if before else None
    caption=next((snippet(t,170) for t in [item["raw"].splitlines()[0] if item["raw"] else "",
                    index[above]["text"] if above else ""] if TAB.match(t)),None)
    nh=1
    while nh<len(rows)-1 and any(k.startswith("R"+str(nh+1)+"C") and v.startswith("R1C")
                                 for k,v in item["span_origin"].items()):
        nh+=1
    headers=rows[:nh]
    labels=[" / ".join(dict.fromkeys(t.strip() for t in c if t.strip())) for c in zip(*headers)]
    if not labels or not any(labels):
        data["pending"]="表头为空，不能推断单位和数据对应关系。"
        return
    condition=caption or f"{key}，按原表列和分组；表外条件请回查上下文。"
    unit=[]
    for lab in labels:
        suffix=re.search(r"[(（\[]([^()（）\[\]]+)[)）\]]\s*$",lab)
        unit.append(suffix[1] if suffix else "%" if lab.endswith("%") else "无独立单位标注，见原表头")
    findings,claims,limits=[],[],[]
    if any(u.startswith("无独立") for u in unit):
        limits.append("未单列单位的列保留原标签，不推断为无量纲。")
    if re.search(r"±|\+/-",raw):
        limits.append("保留 ± 字面值，需据原注确认统计含义。")
    if re.search(r"\b(?:NR|ND|NA|N/A)\b|[—–]",raw):
        limits.append("保留缩写或横线，不作为零值参与比较。")
    for c,label in enumerate(labels):
        if not label:
            continue
        values=[]
        for i,row in enumerate(rows[nh:],nh+1):
            cell=row[c].strip().replace("−","-")
            if not NUMERIC.fullmatch(cell) or len(cell)>40:
                continue
            values.append((float(cell),i,row))
        if not values or c==0 and len(labels)>1:
            continue
        lo,hi=min(values,key=lambda v:v[0]),max(values,key=lambda v:v[0])
        pairs=[lo,hi] if lo[0]!=hi[0] else [lo]
        for _,i,row in pairs:
            focus=f"R{i}C{c+1}"
            where=f"{key} {focus}（列名见 R1C{c+1}）"
            role="" if len(values)==1 else ("纯数字单元格最小值" if len(pairs)>1 and i==lo[1] else
                  "纯数字单元格最大值" if len(pairs)>1 else "纯数字单元格同值示例")
            msg=f"{label} {role} {row[c]}（首列 {row[0]}，{focus}）"
            findings.append(msg)
            claims.append(make_claim(key,row_quote(raw,row),condition,where,msg))
        if len(claims)>=10:
            break
    if not claims:
        msg=f"原表 {len(rows)-nh} 行，{len(labels)} 列，见保留的逐格内容。"
        findings.append(msg)
        claims.append(make_claim(key,raw,condition,f"{key} R1C1",msg))
    if item["layout"]=="aligned_whitespace_candidate":
        limits.append("按空白对齐的候选列，须复核行列。")
        data["pending"]=limits[-1]
    data.update(headers=headers,units=unit,groups_conditions=condition,findings=findings,claims=claims,limits=limits)
    if caption and above and caption in index[above]["text"]:
        claims.append(make_claim(above,caption,condition,f"{above} 表题",caption))

def fig_no(s):
    m=re.search(r"(?:fig(?:ure)?|图)[\W_]*([sS]?\d+[a-z]?)(?:\b|_)",Path(s).stem,re.I)
    return m[1].lower().lstrip("0") if m else None

def run(args):
    root,work,out=([args.root/d for d in ("input","work","output")] if args.root else
                  [Path("/input"),Path("/app/work"),Path("/app/output")])
    dest=out/"result.json"
    work.mkdir(exist_ok=True,parents=True)
    out.mkdir(exist_ok=True,parents=True)
    case=read_json(root/"case.json")
    ix,tables,images,files=inventory(root,work,case,False)
    draft=template(case,tables,images,files)
    if not dest.exists():
        write(dest,compile_case(case,ix,tables,images,files,draft,False))
    captions={}
    for key,record in ix.items():
        m=FIG.match(record["text"])
        if m and key not in tables:
            captions.setdefault(m[1].lower().lstrip("0"),[]).append(key)
    for key,table in tables.items():
        table_evidence(ix,key,table,draft)
    if set(case.get("output_contract",{}))-{"case_id","claims","status","result","uncertainties","sources","change_records","status_reason"}:
        for key in case["output_contract"]:
            draft["extra_contract"][key]=None
    used=set()
    uncertain=[]
    evidence={}
    for i,(file,image) in enumerate(images.items(),1):
        data=draft["images"][file]
        spec=fig_no(file)
        candidates=captions.get(spec,[])
        pid=args.caption if i==args.image and args.caption else candidates[0] if len(candidates)==1 else None
        if not pid or pid not in ix or not ix[pid]["text"].strip():
            data["pending"]="文件和图注不能唯一关联，请检查原图后指定 --caption 段落ID。"
            uncertain.append(file)
            continue
        used.add(pid)
        if image.get("error"):
            continue
        cap=ix[pid]["text"]
        condition=snippet(cap,170)
        region=args.box if i==args.image and args.box else [0,0,*image["size_px"]]
        if i==args.image and args.describe:
            desc=args.describe
            data.update(type="非坐标图，按原图内容说明",caption=condition,panels=[desc],axes="不适用，无数值坐标轴或数据点。",
                       observations=[desc],legend=args.legend or "未确认独立系列图例。",errors_significance="不适用，未据此推断统计显著性。",
                       scale_bar=args.scale or "无已核实比例尺，不换算实物尺寸。",limits=["仅描述可见特征和图注明示的关系。"],
                       claims=[make_claim(pid,cap,condition,f"{file} 原图观察",desc,box=region)])
            continue
        if i!=args.image:
            data["pending"]="请单独核查此图。"
            continue
        try:
            extra,series,issues=sample(root/file,cap,args,out/f"evidence-{i}.png")
        except (ValueError,KeyError,TypeError,ImportError,OverflowError,IndexError,OSError) as err:
            extra,series,issues={},[],[str(err)]
        evidence[file]=dict(caption=condition,paragraph_id=pid,**extra)
        if not series or not any(s["points"] for s in series):
            try:
                from vision import open_image, preview
                preview(open_image(root/file),work/f"image{i}")
            except (OSError,ImportError,ValueError):
                pass
            data["pending"]="；".join(issues) or "未能恢复可读的数值点。"
            continue
        obs=[]
        claims=[]
        for curve in series:
            if not curve["points"]:
                continue
            text=curve["series"]+" "+curve["trend"]
            points=curve["points"]
            obs.append(text)
            claims.append(make_claim(pid,cap,condition,f"{file} {curve['color']}，标记 {points[0]['index']}–{points[-1]['index']}，色带中心",
                             text,box=region))
        limits=["仅代表明确标定范围内的刻度采样，不推断刻度之间的峰值、曲线外推或显著性。"]+issues
        data.update(type="定量图，按颜色和刻度读数",caption=condition,panels=[dict(box=region,caption_id=pid)],axes=extra["axes"],
                    legend=extra["legend"],observations=obs,errors_significance="仅传播读图误差。实验误差条、比较组和显著性须另据图注核实。",
                    scale_bar="按坐标轴换算。",limits=limits,claims=claims)
        if issues or args.box and args.box!=[0,0,*image["size_px"]]:
            data["pending"]="；".join(issues+["保留已读点，复查其余区域和色带。"])
            data["pending_claims"]=claims
    for label,ids in captions.items():
        if set(ids)&used or label in {fig_no(f) for f in images}:
            continue
        if uncertain:
            draft["unresolved"].append(f"{ids[0]} 对应图片未确认，核对图号。")
        else:
            draft["caption_only"].append(dict(label=f"Fig. {label}",paragraph_id=ids[0],quote=snippet(ix[ids[0]]["text"])))
    result=compile_case(case,ix,tables,images,files,draft,True)
    for image in result["result"]["images"]:
        key=image["file"]
        if key in evidence:
            image.update(evidence[key])
        data=draft["images"][key]
        for c in data.get("pending_claims",[]):
            image.setdefault("claim_indices",[]).append(len(result["claims"]))
            source=case.get("source") or {}
            paper=source.get("paper_id",case["case_id"]) if isinstance(source,dict) else case["case_id"]
            result["claims"].append(anchor(ix,c,key,paper,image))
    for name in draft["extra_contract"]:
        if result[name] is None:
            result["status"]="partial"
            result["status_reason"]=f"补齐额外输出字段 {name}"
            result["uncertainties"].append(dict(object=name,reason="待人工补充其余契约要求。"))
    result["change_records"]=["读取原图与原表，按图号和段落号定位，保留原始精度。","图像数值为像素估读；仅列有出处的读数，保留未确认项。"]
    write(work/"context.json",capture_context(ix,tables))
    write(dest,result)
    print(result["status"],case["case_id"],result["result"]["coverage"])
    for im in result["result"]["images"]:
        print(im["file"], im.get("caption",""),im.get("tick_candidates_px",""))
        for s in im.get("series",[]):
            print(s["series"],len(s["points"]),s["trend"])
    for item in result["uncertainties"]:
        if item.get("object") in result["result"]["coverage"]["pending"]:
            print(item.get("reason"))
    print("复核 output/result.json 和 evidence-*.png（若生成）。")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path(".") if Path("input/case.json").is_file() else None)
    parser.add_argument("--image",type=int,default=1)
    parser.add_argument("--caption")
    parser.add_argument("--describe")
    parser.add_argument("--scale")
    parser.add_argument("--box",type=int,nargs=4)
    parser.add_argument("--x")
    parser.add_argument("--y")
    parser.add_argument("--legend")
    args=parser.parse_args()
    try:
        run(args)
    except (OSError,KeyError,IndexError,ValueError,TypeError) as err:
        loc=(args.root/"output" if args.root else Path("/app/output"))/"result.json"
        if not loc.exists():
            try:
                src=read_json((args.root/"input" if args.root else Path("/input"))/"case.json")
            except (OSError,ValueError):
                src={}
            write(loc,dict(case_id=src.get("case_id") if isinstance(src,dict) else None,status="input_error",
                       result={},claims=[],uncertainties=[str(err)],sources=["case.json","material.json"],change_records=[]))
        raise SystemExit(f"核对材料与读取参数：{err}")

