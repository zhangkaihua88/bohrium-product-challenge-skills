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
TABLE=re.compile(r"^\s*(?:table|表)\s*(?:\d+\w*|[IVX]+\b|S\d+)\s*(?:[.：、:。]|$)",re.I)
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
    if re.search(r"(?:train|test|validation|config(?:uration)?\.?)\s*\([A-Za-z]\)\s*$",label,re.I):
        return None
    for token in re.findall(r"(?<!\^)[(（\[]([^()（）\[\]]+)[)）\]]",label):
        if re.search(r"^(?:mean|std|sd|sem|se|ci|n\s*=|test|val|training|model|units? unknown|table |fig\.? |n/a)|^\d+$",token,re.I):
            continue
        if re.search(r"[\s,;]",token) and not re.fullmatch(r"[A-Za-zµμ°Ω]+(?:\s+[A-Za-z/]+[-−]?\d*)+",token):
            continue
        if re.search(r"[A-Za-zµμ°Ω%]",token):
            return token
    if re.search(r"(?:^|\s)%\s*$",label):
        return "%"
    return None

def marker(text):
    tags=re.findall(r"\^\(([a-z†‡*])\)|([†‡])|(?<=\d)(\*)(?=\s|$)",text)
    return list(dict.fromkeys(a or b or c for a,b,c in tags))

def structured(tab,depth,context):
    """Only interpret explicit printed notation. Keep every original in the grid."""
    special={}
    rows=tab["rows"]
    for i,row in enumerate(rows,1):
        for j,raw in enumerate(row,1):
            ref=f"R{i}C{j}"
            if ref in tab["span_origin"]:
                continue
            tags=marker(raw)
            item={"markers":tags} if tags else {}
            if i>depth:
                pair=re.fullmatch(rf"({VAL})\s*\(\s*({VAL})\s*±\s*({VAL})\s*\)",raw)
                asym=re.fullmatch(rf"({VAL})\^\(({VAL})\)_\(({VAL})\)\s*(.*)",raw)
                symmetric=VALUE.fullmatch(raw)
                if pair:
                    a,b,c=pair.groups()
                    item.update(outside=a,parenthesized_center=b,parenthesized_spread=c)
                    if re.search(r"best\s*\(\s*mean\s*±\s*(?:std|sd)\s*\)",context,re.I):
                        item["printed_form"]="best (mean ± SD)"
                elif asym:
                    item.update(center=asym[1],upper_offset=asym[2],lower_offset=asym[3],suffix=asym[4])
                elif symmetric and symmetric[2]:
                    item.update(center=symmetric[1],spread=symmetric[2])
                if "spread" in item or "parenthesized_spread" in item:
                    meanings=set()
                    for name,pattern in (("SD",r"\b(?:SD|std|standard deviation)\b|标准差"),
                                      ("SE",r"\b(?:SE|SEM|standard error)\b|标准误"),
                                      ("CI",r"\b(?:CI|confidence interval)\b|置信区间")):
                        if re.search(pattern,context,re.I):
                            meanings.add(name)
                    item["spread_definition"]=next(iter(meanings)) if len(meanings)==1 else "未明确或定义不唯一"
                if raw.strip() in ("","—","–","-","NR","NA","N/A","ND"):
                    item["missing_token"]=raw
            if item:
                special[ref]=item
    return special

def fig_captions(index,tables):
    grouped={}
    for key,record in index.items():
        text=record["text"]
        m=FIG.match(text)
        if not m or key in tables:
            continue
        tail=text[m.end():].lstrip()
        if re.match(r"(?:shows?|illustrates?|presents?|depicts?|is\b|reproduces?|provides?|summarizes?|展示|显示|给出|可见|表明|中)",tail,re.I):
            continue
        number=m[1].lower()
        score=int(bool(re.match(r"^[.:：。]",tail))) + int("caption" in str(record["record"].get("type","")).lower())
        if number not in grouped or score>grouped[number][0]:
            grouped[number]=(score,key,text)
    return {key:text for score,key,text in grouped.values()}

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
        self.captions=fig_captions(self.ix,self.tables)
        source=case.get("source") or {}
        self.paper=source.get("paper_id",case["case_id"]) if isinstance(source,dict) else case["case_id"]
        self.sources={"paper":source,"input_sha256":hashes}
        self.pending={f:im.get("error","请查看图像并解释面板。") for f,im in self.images.items()}
        for pid,item in self.tables.items():
            if "error" in item:
                self.pending[pid]=item["error"]
                continue
            pos=list(self.ix).index(pid)
            keys=list(self.ix)
            neighbors=[keys[k] for k in (pos-1,pos+1) if 0<=k<len(keys) and keys[k] not in self.tables]
            candidates=[k for k in neighbors if TABLE.search(self.ix[k]["text"])]
            caption=candidates[0] if candidates and not item.get("embedded_caption") else None
            self.table(pid,caption)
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
        n=tab.get("header_depth",1) if header_rows is None else header_rows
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
        caption_text=self._raw(caption) if caption else tab.get("embedded_caption","")
        foot=list(tab.get("footnotes",[]))
        keys=list(self.ix)
        next_index=keys.index(pid)+1
        if next_index<len(keys) and keys[next_index] not in self.tables:
            k=keys[next_index]
            t=self._raw(k)
            if re.match(r"^\s*(?:notes?\s*[:.]|footnotes?\b|注[:：]|[†‡*]|[a-z]\s*[:：])",t,re.I):
                foot.append(t)
                tab["footnote_id"]=k
        context=condition or (caption_text[:220] if caption_text else f"{pid} 原表各行条件，其他条件未在相邻表题中识别。")
        notes=list(dict.fromkeys(foot+list(notes or [])))
        tab["cell_annotations"]=structured(tab,n,context+" "+" ".join(notes))
        caption_percent=bool(re.search(r"(?:error|accuracy|rate|yield|precision|recall|效率|误差率|准确率)[^.;]{0,16}[(（]\s*%\s*[,，)）]",caption_text,re.I))
        cols=[]
        for j,h in enumerate(heads):
            rec={"index":j+1,"header":h,"unit_in_header":unit(h)}
            if caption_percent and not rec["unit_in_header"] and re.search(r"\berr(?:or)?\b|top[- ]?\d|率",h,re.I):
                rec["unit_in_caption"]="%"
            if marker(h):
                rec["markers"]=marker(h)
            cols.append(rec)
        bound=[]
        if any(not (d["unit_in_header"] or d.get("unit_in_caption")) for d in cols[1:]):
            bound.append("部分列未单列单位；保留原表头，不认定无量纲。")
        if any(v.strip() in ("","—","–","-","NR","NA","N/A","ND") for row in grid[n:] for v in row):
            bound.append("空格、横线或未报告符号原样保留，不替换成零。")
        if "±" in source and not re.search(r"\b(SD|std|SE|SEM|CI)\b|标准[差误]|置信区间",context+" "+" ".join(notes),re.I):
            bound.append("未确认 ± 定义，不能据此推断显著性。")
        if tab["layout"]=="aligned_whitespace_candidate" and header_rows is None:
            self.pending[pid]="空白分列仅供参考，确认后用 table 指定表头行数。"
        tab.update(headers=grid[:n],columns=cols,
                   groups_conditions=context,caption_id=caption,notes=notes,limits=bound,
                   coordinates="R1C1 起，含表头。空值及合并来源见 rows、span_origin。")
        previous=tab.pop("source_claim",None)
        if previous:
            self.claims.remove(previous)
        raw=quote(source,grid[n][0])
        c=self.claim(pid,f"表有 {len(grid)-n} 个数据行，列为 {'；'.join(heads)}。",f"R1C1:R{len(grid)}C{len(heads)}",
                     context,excerpt=raw)
        if caption:
            c["evidence"]["caption"]={"paragraph_id":caption,"quote":quote(caption_text)}
        if notes:
            c["evidence"]["notes"]=[{"paragraph_id":tab.get("footnote_id",pid) if t not in foot[:len(tab.get("footnotes",[]))] else pid,
                                     "text":t} for t in foot]
        tab["source_claim"]=c
        return tab

    def difference(self,pid,first,second,*,condition=None,unit_label=None,column=None):
        """Compute second minus first in the original displayed unit. No imputation or pooling."""
        tab=self.tables[pid]
        if pid in self.pending:
            raise ValueError(f"{pid} 尚未完成分列核对。")
        if column is not None:
            cols=[c["index"] for c in tab["columns"] if str(column)==str(c["index"]) or
                  str(column).strip() in c["header"].split(" / ") or str(column)==c["header"]]
            def at(name):
                rr=[i for i,values in enumerate(tab["rows"],1) if i>len(tab["headers"]) and values[0]==name]
                if len(rr)!=1 or len(cols)!=1:
                    raise ValueError(f"{pid} 行或列不唯一，先查看 rows，再用 R行C列，须计入 {len(tab['headers'])} 层表头。")
                return f"R{rr[0]}C{cols[0]}"
            first,second=at(first),at(second)
        r0,c0=cell(first)
        r1,c1=cell(second)
        if min(r0,r1)<len(tab["headers"]) or (r0!=r1 and c0!=c1) or (r0,c0)==(r1,c1):
            raise ValueError(f"{pid} 数据自 R{len(tab['headers'])+1} 开始。请选同一行或同一列的两个不同数据格。")
        labels=tab["columns"]
        u0,u1=[labels[c]["unit_in_header"] or labels[c].get("unit_in_caption") for c in (c0,c1)]
        if c0!=c1 and (u0!=u1 or u0 is None and not unit_label):
            raise ValueError("Columns have different or unverified units. Keep them separate.")
        if unit_label and u0 and u0!=unit_label:
            raise ValueError("Do not override a printed unit.")
        a,b=tab["rows"][r0][c0],tab["rows"][r1][c1]
        def marks(r,c):
            return set(marker(" ".join([labels[c]["header"],tab["rows"][r][0],tab["rows"][r][c]])))
        changed=marks(r0,c0)!=marks(r1,c1)
        ctx=condition or tab["groups_conditions"]
        pieces=[{"ref":ref,"row_label":tab["rows"][r][0],"column":labels[c]["header"],"literal":val}
                for ref,r,c,val in ((first,r0,c0,a),(second,r1,c1,b))]
        for piece,r,c in zip(pieces,(r0,r1),(c0,c1)):
            fields={}
            for idx,desc in enumerate(labels):
                if idx==0 or idx==c:
                    continue
                if re.search(r"\b(?:train|test|scale|temperature|batch|group|layers|params|run|condition|n)\b|工况|温度|条件|批次|档位",desc["header"],re.I):
                    fields[f"R{r+1}C{idx+1}"]=[desc["header"],tab["rows"][r][idx]]
            if fields:
                piece["row_conditions"]=fields
        if changed:
            msg=f"{first} 和 {second} 的脚注标记不同，不能直接解释为同条件差值。"
            status=self.claim(pid,msg,f"{pid} {first} 与 {second}",ctx,"undetermined",quote(self._raw(pid),a))
            status["evidence"].update(cells=pieces,notes=tab["notes"])
            tab["limits"].append(msg)
            return status
        if c0!=c1:
            if labels[c0]["header"].split(" / ")[0]!=labels[c1]["header"].split(" / ")[0] and not condition:
                msg=f"{first} 与 {second} 的量或表头不同。先确认比较目的和条件，不能只按单位相同相减。"
                status=self.claim(pid,msg,f"{pid} {first} 与 {second}",ctx,"undetermined",quote(self._raw(pid),a))
                status["evidence"]["cells"]=pieces
                return status
        va,sa,pa=parse_value(a)
        vb,sb,pb=parse_value(b)
        if pa!=pb:
            raise ValueError("Mixed percentage and numeric cells")
        unit_text="百分点" if pa or u0=="%" else unit_label or u0 or "（原单位未标注）"
        if not va.is_finite() or not vb.is_finite() or max(abs(va.adjusted()),abs(vb.adjusted()))>500:
            raise ValueError("Numeric range requires separate review")
        delta=vb-va
        describe=lambda v:f"{v['row_label']} · {v['column']} {v['literal']}"
        text=f"{describe(pieces[1])} 减去 {describe(pieces[0])}，差值为 {delta} {unit_text}。"
        if sa or sb:
            text+="仅比较中心值，不将 ± 直接相减，不判断显著性。"
        if c0==c1 and list(pieces[0].get("row_conditions",{}).values())!=list(pieces[1].get("row_conditions",{}).values()):
            text+="两行条件字段不同，仅报告观测差，不能据此归因为单一因素。"
        status=self.claim(pid,text,f"{pid} {second} − {first}",ctx,"inference",quote(self._raw(pid),a))
        status["evidence"]["cells"]=pieces
        status["evidence"]["difference"]={"second_minus_first":str(delta),"unit":unit_text}
        status["evidence"]["second_quote"]=quote(self._raw(pid),b)
        if tab["caption_id"]:
            status["evidence"]["condition_anchor"]={"paragraph_id":tab["caption_id"],"quote":quote(self._raw(tab["caption_id"]))}
        return status

    def figure(self,pid,kind,regions,*,file=None,axes=None,legend=None,uncertainty=None,scale=None,
               plots=None,limits=None,condition=None,partial=None):
        """regions is a list of (panel, [x0,y0,x1,y1], visible fact). None means whole image."""
        from ink import overlay,sample
        if file is None and len(self.images)!=1:
            raise ValueError("Specify the image file if several were supplied")
        file=file or next(iter(self.images))
        if file not in self.images:
            candidates=[f for f in self.images if str(file).replace("\\","/") in ("input/"+f,"/input/"+f)]
            if len(candidates)==1:
                file=candidates[0]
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
            from outline import inspect_region
            inspect_region(pixels,panels[-1])
        calibrated=[sample(pixels,p) if "columns" in p else measure(p,pixels.size) for p in plots or []]
        dest=self.out/f"evidence-{list(self.images).index(file)+1}.png"
        overlay(pixels,panels,calibrated,dest)
        self.claims=[c for c in self.claims if c["object"]!=file]
        for region in panels:
            name=region["label"]
            c=self.claim(pid,region["visible"],f"{file} · {name} · 区域 {region['region']}",ctx,
                         excerpt=quote(cap,name),owner=file,box=region["box"])
            if "contour" in region:
                c["evidence"]["contour"]=region["contour"]
        for i,p in enumerate(calibrated,1):
            for k in dict.fromkeys(v["series"] for v in p["points"]):
                samples=[v for v in p["points"] if v["series"]==k]
                c=self.claim(pid,f"{k} 的图上估读值见 plots[{i-1}].points，共 {len(samples)} 个可辨位置。",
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
            matched=FIG.match(raw)[1].lower()
            linked={m[1].lower() for key in self.used if (m:=FIG.match(self._raw(key)))}
            if k in self.used or matched in linked or not self.used:
                continue
            m=FIG.match(raw)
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

