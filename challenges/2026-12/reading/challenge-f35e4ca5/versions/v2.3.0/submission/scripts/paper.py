"""Case-oriented interface: keep tables literal, add only observations and comparisons."""
import json
import re
import sys
from decimal import Decimal
from pathlib import Path

sys.dont_write_bytecode=True
from materials import read_json, text_of
from run import inventory, write, anchor, validate_rows
from vision import open_image, check_box, measure

FIG=re.compile(r"^\s*(?:\*{0,2})(?:fig(?:ure)?\.?|图)\s*([sS]?\d+[a-zA-Z]?)(?=[\s.:：、。()\]—-]|$)",re.I)
TABLE=re.compile(r"^\s*(?:table|表)\s*(?:\d|[IVX]|S\d)",re.I)
VAL=r"[+−-]?(?:\d+\.?\d*|\.\d+)(?:[Ee][+−-]?\d+)?"
VALUE=re.compile(rf"({VAL})(?:\s*±\s*({VAL}))?\s*(%)?")

def quote(raw,needle=""):
    loc=raw.find(needle)
    if loc<0:
        loc=0
    start=max(0,loc-26)
    return raw[start:start+116].strip()

def cell(ref):
    m=re.fullmatch(r"R(\d+)C(\d+)",ref.upper())
    if not m or min(int(m[1]),int(m[2]))<1:
        raise ValueError(f"Expected R1C1, got {ref}")
    return int(m[1])-1,int(m[2])-1

def parse_value(value):
    found=VALUE.fullmatch(value.strip())
    if found is None:
        raise ValueError(f"原始值 {value!r} 含缺测、区间、脚注或额外单位，不能简单相减。")
    return Decimal(found[1].replace("−","-")),found[2],found[3]

def unit(label):
    match=re.search(r"[(（\[]([^()（）\[\]]+)[)）\]](?:\s|$)",label)
    if match:
        return match[1]
    if "%" in label:
        return "%"
    return None

class Paper:
    def __init__(self,root=None):
        if root is None and not Path("/input/case.json").exists() and Path("input/case.json").exists():
            root=Path(".")
        self.src,self.work,self.out=([Path(root)/p for p in ("input","work","output")] if root is not None else
                                     [Path("/input"),Path("/app/work"),Path("/app/output")])
        self.out.mkdir(parents=True,exist_ok=True)
        self.work.mkdir(parents=True,exist_ok=True)
        case=self.case=read_json(self.src/"case.json")
        self.ix,self.tables,self.images,hashes=inventory(self.src,self.work,case,False)
        self.claims=[]
        self.notes=[]
        self.used=set()
        self.extras={}
        self.captions={pid:item["text"] for pid,item in self.ix.items() if FIG.search(item["text"]) and pid not in self.tables}
        source=case.get("source") or {}
        self.paper=source.get("paper_id",case["case_id"]) if isinstance(source,dict) else case["case_id"]
        self.sources={"paper":source,"input_sha256":hashes}
        self.pending={f:im.get("error","请查看图像并解释面板。") for f,im in self.images.items()}
        for pid,item in self.tables.items():
            if "error" in item:
                self.pending[pid]=item["error"]
                continue
            pos=list(self.ix).index(pid)
            above=list(self.ix)[pos-1] if pos>0 else None
            if above and not TABLE.search(self.ix[above]["text"]):
                above=None
            if not above and pos+1<len(self.ix):
                below=list(self.ix)[pos+1]
                if below not in self.tables and TABLE.search(self.ix[below]["text"]):
                    above=below
            self.table(pid,above)
        if not (self.out/"result.json").exists():
            self.save(silent=True)

    def _raw(self,pid):
        record=self.ix[pid]
        return record["text"] or text_of(record["table"])

    def claim(self,pid,text,location,condition,kind="direct",excerpt=None,owner=None,box=None):
        target=owner or pid
        raw={"paragraph_id":pid,"text":text,"condition":condition,"quote":excerpt or quote(self._raw(pid)),
             "location":location,"kind":kind}
        image=self.images.get(target)
        if image:
            raw["box"]=box
        c=anchor(self.ix,raw,target,self.paper,image)
        self.claims.append(c)
        return c

    def table(self,pid,caption=None,header_rows=None,rows=None,notes=None,condition=None):
        tab=self.tables[pid]
        if "error" in tab:
            return
        if rows is not None:
            validate_rows(rows,tab["raw"],pid)
            tab.update(rows=rows,span_origin={},layout="原文字面顺序复核")
        grid=tab["rows"]
        if not grid or len(grid)<2 or len({len(r) for r in grid})!=1:
            self.pending[pid]="行列不够明确，原表已保留。核查注释、缺失和压平文本。"
            return
        n=1 if header_rows is None else header_rows
        record=self.ix[pid]["record"]
        labels=record.get("headers") or record.get("columns")
        if header_rows is None:
            if isinstance(labels,list) and labels and isinstance(labels[0],list):
                n=len(labels)
            while n<len(grid)-1 and any(k.startswith(f"R{n+1}C") and v.startswith("R1C") for k,v in tab["span_origin"].items()):
                n+=1
        if not 0<=n<len(grid):
            raise ValueError("Review table header depth")
        heads=[" / ".join(dict.fromkeys(v for v in col if v)) for col in zip(*grid[:n])]
        if not n:
            heads=["未提供表头"]*len(grid[0])
        source=self._raw(pid)
        if not source:
            self.pending[pid]="未找到可引用的表格内容。"
            return
        self.pending.pop(pid,None)
        caption_text=self._raw(caption) if caption else ""
        context=condition or (caption_text[:220] if caption_text else f"{pid} 原表各行条件，其他条件未在相邻表题中识别。")
        bound=[]
        if any(not unit(h) for h in heads[1:]):
            bound.append("部分列未单列单位；保留原表头，不认定无量纲。")
        if any(v.strip() in ("","—","–","-","NR","NA","N/A","ND") for row in grid[n:] for v in row):
            bound.append("空格、横线或未报告符号原样保留，不替换成零。")
        if "±" in source and not re.search(r"\b(SD|SE|SEM|CI)\b|标准[差误]|置信区间",context,re.I):
            bound.append("未确认 ± 定义，不能据此推断显著性。")
        if tab["layout"]=="aligned_whitespace_candidate" and header_rows is None:
            self.pending[pid]="空白分列仅供参考，确认后用 table 指定表头行数。"
        tab.update(headers=grid[:n],columns=[{"index":i+1,"header":h,"unit_in_header":unit(h)} for i,h in enumerate(heads)],
                   groups_conditions=context,caption_id=caption,notes=notes or [],limits=bound,
                   coordinates="R1C1 起，含表头。空值及合并来源见 rows、span_origin。")
        previous=tab.pop("source_claim",None)
        if previous:
            self.claims.remove(previous)
        sample=next((j for j in range(n,len(grid)) if any(re.search(r"\d",x) for x in grid[j][1:])),n)
        raw=quote(source,grid[sample][0])
        label=grid[sample][0]
        if label and label in source:
            raw=source[source.index(label):source.index(label)+116].strip()
        example="；".join(f"{h}={v}" for h,v in zip(heads[1:5],grid[sample][1:5]) if v)
        message=f"表有 {len(grid)-n} 个数据行。"+(f"原表 {label} 行记为 {example}。" if example else f"列为 {'；'.join(heads)}。")
        c=self.claim(pid,message,f"R{sample+1}C1:R{sample+1}C{len(heads)}",
                     context,excerpt=raw)
        if caption:
            c["evidence"]["caption"]={"paragraph_id":caption,"quote":quote(caption_text)}
        tab["source_claim"]=c
        return tab

    def difference(self,pid,first,second,*,condition=None,unit_label=None):
        """Compute second minus first in the original displayed unit. No imputation or pooling."""
        tab=self.tables[pid]
        if pid in self.pending:
            raise ValueError(f"{pid} 尚未完成分列核对。")
        r0,c0=cell(first)
        r1,c1=cell(second)
        if min(r0,r1)<len(tab["headers"]) or (r0!=r1 and c0!=c1) or (r0,c0)==(r1,c1):
            raise ValueError("Select two distinct data cells in one column or row.")
        labels=tab["columns"]
        u0,u1=[labels[c]["unit_in_header"] for c in (c0,c1)]
        if c0!=c1 and (u0!=u1 or u0 is None and not unit_label):
            raise ValueError("Columns have different or unverified units. Keep them separate.")
        if unit_label and u0 and u0!=unit_label:
            raise ValueError("Do not override a printed unit.")
        a,b=tab["rows"][r0][c0],tab["rows"][r1][c1]
        va,sa,pa=parse_value(a)
        vb,sb,pb=parse_value(b)
        if pa!=pb:
            raise ValueError("Mixed percentage and numeric cells")
        unit_text="百分点" if pa or u0=="%" else unit_label or u0 or "（原单位未标注）"
        if not va.is_finite() or not vb.is_finite() or max(abs(va.adjusted()),abs(vb.adjusted()))>500:
            raise ValueError("Numeric range requires separate review")
        delta=vb-va
        ctx=condition or tab["groups_conditions"]
        pieces=[]
        for ref,r,c,val in ((first,r0,c0,a),(second,r1,c1,b)):
            pieces.append({"ref":ref,"row_label":tab["rows"][r][0],"column":labels[c]["header"],"literal":val})
        describe=lambda v:f"{v['row_label']} · {v['column']} {v['literal']}"
        text=f"{describe(pieces[1])} 减去 {describe(pieces[0])}，差值为 {delta} {unit_text}。"
        if sa or sb:
            text+="仅比较中心值，不将 ± 直接相减，不判断显著性。"
        status=self.claim(pid,text,f"{pid} {second} − {first}",ctx,"inference",quote(self._raw(pid),a))
        status["evidence"]["cells"]=pieces
        status["evidence"]["difference"]={"second_minus_first":str(delta),"unit":unit_text}
        status["evidence"]["second_quote"]=quote(self._raw(pid),b)
        if tab["caption_id"]:
            status["evidence"]["condition_anchor"]={"paragraph_id":tab["caption_id"],"quote":quote(self._raw(tab["caption_id"]))}
        return status

    def bars(self,pid,groups,ticks,quantity,unit,*,box=None,series=None,scale="linear",condition=None,
             legend=None,uncertainty=None,file=None):
        """One panel convenience call. Provide printed scale labels, never nominal bar values."""
        spec=dict(groups=groups,box=box,y=dict(label=quantity,unit=unit,ticks=ticks,scale=scale),
                  series=series or quantity)
        self.figure(pid,"实心柱状图",[(series or quantity,box,"横轴从左到右为 "+"、".join(map(str,groups))+"。")],
             file=file,condition=condition,axes=f"横轴类别，纵轴 {quantity}（{unit}），{scale}。",legend=legend,
             uncertainty=uncertainty,plots=[spec])
        return self.images[file] if file in self.images else next(iter(self.images.values()))

    def figure(self,pid,kind,regions,*,file=None,axes=None,legend=None,uncertainty=None,scale=None,
               plots=None,limits=None,condition=None,partial=None):
        """regions is a list of (panel, [x0,y0,x1,y1], visible fact). None means whole image."""
        from ink import overlay,sample
        if file is None and len(self.images)!=1:
            raise ValueError("Specify the image file if several were supplied")
        file=file or next(iter(self.images))
        if file not in self.images:
            options=[f for f in self.images if str(file).replace("\\","/") in ("input/"+f,"/input/"+f)]
            if len(options)==1:
                file=options[0]
        im=self.images[file]
        if "error" in im:
            raise ValueError(im["error"])
        pixels=open_image(self.src/file)
        cap=self._raw(pid)
        if not regions or not cap:
            raise ValueError("Identify a visible object and its caption or text anchor.")
        ctx=condition or quote(cap,kind)
        if plots and not axes:
            raise ValueError("Describe actual axis names, scale and units.")
        panels=[]
        for i,(name,box,text) in enumerate(regions,1):
            box=box or [0,0,*pixels.size]
            check_box(box,pixels.size)
            panels.append({"region":i,"label":name,"box":box,"visible":text})
        from bars import read_bars,summary
        calibrated=[]
        limits=list(limits or [])
        for i,spec in enumerate(plots or [],1):
            try:
                if "groups" in spec:
                    panel=read_bars(pixels,spec)
                    limits.append(f"{panel['series']} 的读数由柱顶和刻度估得，不能替代原始观测。")
                    if any(v["y"]["approx"] is None for v in panel["points"]):
                        limits.append("部分柱顶超出给定刻度，保留像素位置而不外推。")
                    calibrated.append(panel)
                else:
                    calibrated.append(sample(pixels,spec) if "columns" in spec else measure(spec,pixels.size))
            except (ValueError,IndexError,TypeError,KeyError,ArithmeticError) as exc:
                message=f"面板 {i} 需复核：{exc}"
                limits.append(message)
                partial=partial or message
                print(message)
        dest=self.out/f"evidence-{list(self.images).index(file)+1}.png"
        overlay(pixels,panels,calibrated,dest)
        self.claims=[c for c in self.claims if c["object"]!=file]
        for region in panels:
            name=region["label"]
            self.claim(pid,region["visible"],f"{file} · {name} · 区域 {region['region']}",ctx,
                       excerpt=quote(cap,name),owner=file,box=region["box"])
        for i,p in enumerate(calibrated,1):
            for k in dict.fromkeys(v["series"] for v in p["points"]):
                samples=[v for v in p["points"] if v["series"]==k]
                description=summary(p) if "baseline_px" in p else f"{k} 的图上估读值见 plots[{i-1}].points，共 {len(samples)} 个可辨位置。"
                c=self.claim(pid,description,
                      f"{file} 子图 {i}，{k}，标记 {samples[0]['mark']} 至 {samples[-1]['mark']}",ctx,
                      owner=file,box=p["box"])
                c["evidence"]["point_ids"]=[a["mark"] for a in samples]
            if p.get("unread"):
                limits=list(limits or [])+["未能辨认的采样列已单列在 unread。"]
        im.update(caption_id=pid,caption=quote(cap),type=kind,panels=panels,legend=legend or "无已确认的独立图例。",
              axes=axes or "非坐标对象，数值刻度、单位、数据点与坐标趋势不适用。",scale_bar=scale or "无已核实的长度比例尺，不推算尺寸。",
              errors_significance=uncertainty or "未作统计显著性判断，图表之外的误差信息不推断。",
              plots=calibrated,limits=list(limits or []),overlay=dest.name)
        self.used.add(pid)
        self.pending.pop(file,None)
        if partial:
            self.pending[file]=partial
        self.save(silent=True)

    def save(self,silent=False):
        gaps=[]
        for k,raw in self.captions.items():
            if k in self.used or not self.used:
                continue
            m=FIG.match(raw)
            if re.match(r"\s*(?:shows?|describes?|depicts?|illustrates?|demonstrates?|中|给出|表示|说明|显示)",raw[m.end():],re.I):
                continue
            if any(FIG.match(self._raw(v)) and FIG.match(self._raw(v))[1]==m[1] for v in self.used):
                continue
            if any(g["label"].lower()==m[0].strip().lower() for g in gaps):
                continue
            gaps.append({"label":m[0].strip(),"paragraph_id":k,"quote":quote(raw),"location":self.ix[k]["location"],
                         "limit":"这里只提供文字，未读取其像素，不恢复图上点、轴或误差。"})
        tabs=[{k:v for k,v in item.items() if k!="source_claim"} for item in self.tables.values()]
        required=[*self.images,*self.tables]
        pending=dict(self.pending)
        issues=list(self.notes)
        for item in tabs+list(self.images.values()):
            owner=item.get("paragraph_id") or item.get("file")
            for why in item.get("limits",[]):
                issues.append(dict(object=owner,reason=why))
        for key,why in pending.items():
            issues.append(dict(object=key,reason=why,handoff="复查清单和原件，再补充该对象。"))
        if gaps:
            issues.append(dict(object=[g["label"] for g in gaps],reason="仅有图注，已列于 caption_only，不作为必做对象。"))
        done=[k for k in required if k not in pending]
        status="partial" if pending else "answered"
        if not done and all("error" in x for x in list(self.images.values())+tabs):
            status="insufficient_evidence"
        result={"case_id":self.case["case_id"],"status":status,"claims":self.claims,"uncertainties":issues,
                "result":{"tables":tabs,"images":list(self.images.values()),"caption_only":gaps,
                          "coverage":dict(required=required,completed=done,pending=pending)},
                "sources":self.sources,"change_records":["原件只读。表格按原行列保留，HTML 上下标另以 ^(...) 与 _(...) 表示。"]+
                    (["在副本标注可核查区域。原始坐标从左上角开始，证据图原点位于 (43,43)。"] if self.used else [])}
        for key in self.case.get("output_contract",{}):
            if key not in result:
                result[key]=self.extras.get(key)
                if result[key] is None:
                    result["status"]="partial"
                    issues.append(dict(object=key,reason="需补自定义契约字段。"))
        write(self.out/"result.json",result)
        if not silent:
            print(result["status"],result["case_id"],len(self.claims),"claims",pending)
        return result

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root")
    args=parser.parse_args()
    book=Paper(args.root)
    print("caption candidates:",{k:v[:130] for k,v in book.captions.items()})
    for key,tab in book.tables.items():
        print(key,tab.get("rows",[])[:3],tab.get("groups_conditions",book.pending.get(key)))
    print("next:",book.pending)

