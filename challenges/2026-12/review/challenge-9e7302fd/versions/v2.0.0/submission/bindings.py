"""Ground optional numerical calculations in original rows; keep source order and identifiers."""
import csv
import operator
import re
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statscheck import NUM, paired

KEY=re.compile(r"(?:id|code|(?:[a-z]+[_ -])?id|unit|rank|sample|site|label|participant|subject|station|terminal|lot|pair|machine|cluster|batch|node|region|item|name|编号|标签|对象|序号|样本|分组|站点|地区|批次|名称|个体|组别|学校|设备)",re.I)
ORDER=re.compile(r"(?<![0-9A-Za-z])([A-Za-z])\s*[-–—~至]\s*([A-Za-z])(?![0-9A-Za-z])")
SEP=re.compile(r"\s*[,，、;；\t]\s*")
OPS={'>=':operator.ge,'<=':operator.le,'>':operator.gt,'<':operator.lt,'=':operator.eq}
def dec(x):
    if not isinstance(x,str) or not re.fullmatch(NUM,x.strip()):
        raise ValueError("numeric value required")
    d=Decimal(x.strip().replace('−','-'))
    if not d.is_finite() or abs(d.adjusted())>300:
        raise ValueError("nonfinite or extreme value")
    return d

def locator(row):
    return row["file"]+(" p."+str(row["page"]) if "page" in row else
        " "+row.get("sheet",row.get("pointer","")) if "sheet" in row or "pointer" in row else "")+" L"+str(row["line"])

def tables(rows):
    """A conservative view; never complete, drop, join, or infer missing identifiers."""
    groups=defaultdict(list)
    for row in rows:
        groups[(row["file"],row.get("sheet"),row.get("page"),row.get("pointer"))].append(row)
    series={}
    skipped=[]
    def add(header,name,cells):
        key=locator(header)+' '+name
        ids=[c[0] for c in cells]
        if len(cells)<2 or len(cells)>2000:
            return
        if any(not re.fullmatch(r"[\w.@-]{1,48}",i) or i.lower() in ("na","null","nan") for i in ids):
            skipped.append(key+" 编号为空或格式不明确")
            return
        if len(set(ids))!=len(ids):
            skipped.append(key+" 编号重复，核对重复测量和分层")
            return
        try:
            for _,raw,_ in cells:
                dec(raw)
        except (ValueError, ArithmeticError):
            skipped.append(key+" 数值缺失或混合类型，未自动删行")
            return
        tag="T"+str(len(series)+1)
        series[tag]={"header":header["id"],"field":name,"where":key,
            "observations":[dict(key=k,raw=val,row=r["id"],location=locator(r)) for k,val,r in cells]}
    for (file,sheet,page,pointer),g in groups.items():
        if len(series)>=40:
            skipped.append("已截短结构化表索引，请直接核查其余原件")
            break
        ext=Path(file).suffix.lower()
        if ext in (".csv",".tsv",".xlsx",".xlsm"):
            try:
                matrix=[[v.strip() for v in next(csv.reader([r["text"]],delimiter="," if ext==".csv" else "\t",strict=True))] for r in g]
                keys=matrix[0]
                keycols=[j for j,v in enumerate(keys) if KEY.fullmatch(v)]
                if not keycols or len(keycols)>1 or len(keys)!=len(set(keys)) or not all(keys):
                    skipped.append(file+" 唯一编号列或表头不明")
                    continue
                if not all(len(r)==len(keys) for r in matrix):
                    skipped.append(file+" 列长不一致")
                    continue
                idx=keycols[0]
                for j,k in enumerate(keys):
                    if j!=idx and len(series)<40 and any(re.fullmatch(NUM,r[j]) for r in matrix[1:]):
                        add(g[0],k,[(r[idx],r[j],src) for r,src in zip(matrix[1:],g[1:])])
            except (csv.Error,IndexError,StopIteration):
                skipped.append(file+" 表格不可读")
            continue
        for first,second in zip(g,g[1:]):
            s=first['text']
            if not re.search(r"in (?:that )?order|respectively|依次|按序|顺序|次序",s,re.I):
                continue
            m=ORDER.findall(s)
            if len(m)!=1 or not s.rstrip().endswith((':','：')):
                continue
            a,b=map(ord,m[0])
            if not (a<b and chr(a).isupper()==chr(b).isupper()):
                continue
            values=SEP.split(second['text'].strip())
            if len(values)!=b-a+1:
                skipped.append(locator(first)+" 顺序与数目不符")
                continue
            add(first,'ordered',[(chr(a+i),v,second) for i,v in enumerate(values)])
    return {"series":series,"skipped":skipped[:25]}

def describe(item):
    obs=item['observations']
    preview=", ".join(f"{o['key']}={o['raw']}@{o['row']}" for o in obs[:16])
    return f"{item['where']} n={len(obs)} {preview}"+(" …" if len(obs)>16 else "")

def resolve(series,action,tag,arg=''):
    if tag not in series:
        raise ValueError("no verified series "+tag+"; inspect bindings.json")
    item=series[tag]
    obs=item['observations']
    if action=="value":
        entry=next((o for o in obs if o['key']==arg),None)
        if not entry:
            raise ValueError(f"{tag}: unknown label {arg}")
        return f"{arg}={entry['raw']} ({entry['location']})"
    if action=="cut":
        m=re.fullmatch(r"(>=|<=|<|>|=)("+NUM+r")",arg)
        if m is None:
            raise ValueError("use a threshold such as >=0.5")
        op,target=m.groups()
        selected=[o['key'] for o in obs if OPS[op](dec(o['raw']),dec(target))]
        equal=[o['key'] for o in obs if dec(o['raw'])==dec(target)]
        def names(xs):
            return ','.join(xs[:14])+("…" if len(xs)>14 else "") if xs else "无"
        return (f"{item['where']} 按 {op}{target} 得 {len(selected)}/{len(obs)}"
                f"（{100*len(selected)/len(obs):.4g}%），编号 {names(selected)}，边界 {names(equal)}")
    if action=="pair" and not arg:
        d=paired(*(o['raw'] for o in obs))
        lo,hi=d["ci95"]
        return (f"{item['where']} 按原列差值，n={d['pairs']}，均差={d['difference']:.6g}，"
                f"SD={d['sd']:.6g}，SE={d['se']:.6g}，配对 t({d['df']})={d['t']:.6g}，"
                f"双侧 p={d['p_two']:.6g}，95% CI [{lo:.6g}, {hi:.6g}]")
    raise ValueError(f"invalid {action} {arg}")

CALC=re.compile(r"\{\{(pair|cut|value):(T\d+)(?::([^{}\n]+))?\}\}")
def compute(text,series):
    return CALC.sub(lambda m:resolve(series,m[1],m[2],m[3] or ""),text)

def find_issues(result,index):
    """Review hypotheses, with both routes and counterevidence. Never edit the finding."""
    series=index.get('bindings',{}).get('series',{})
    refs={r['id']:r for r in index['rows']}
    issues=[]
    def flag(i,code,field,msg,source=()):
        issues.append({"finding":i,"code":code,"path":field,"why":msg,"source_rows":list(source)})
    ids=set()
    for group in ('findings','issues','reviews','audit_findings','review_items','checks'):
        entries=result.get(group)
        if not isinstance(entries,list):
            continue
        for j,f in enumerate(entries):
            if not isinstance(f,dict):
                continue
            route=f"{group}[{j}]"
            i=f.get('id',route)
            if isinstance(i,str) and i in ids and group!='checks':
                flag(i,'duplicate_id',route,'两条复核意见共用编号，请拆分或合并')
            if isinstance(i,str):
                ids.add(i)
            ev=f.get('evidence',f.get('sources',[]))
            ev=ev if isinstance(ev,list) else [ev]
            source=[]
            linked=set()
            for e in ev:
                if not isinstance(e,dict):
                    continue
                q=e.get('quote','')
                if not isinstance(q,str) or not q:
                    continue
                hit=[k for k,r in refs.items() if q in r['text'] and
                    all(x not in e or r.get(x)==e[x] for x in ('file','page','sheet','pointer','line'))]
                if len(hit)==1:
                    linked.add(hit[0])
                    source.append(q)
            if group=='findings' and 'evidence' in f and not any(ev):
                flag(i,'no_evidence',route,'未给定位，标明范围与缺件或补引')
            if group=='findings' and 'revision' in f and not str(f.get('revision') or '').strip():
                flag(i,'no_revision',route,'补一条可回查的修订，注明要改的数或措辞')
            if not linked:
                continue
            quotes='\n'.join(source)
            candidates=defaultdict(list)
            for item in series.values():
                obs=item['observations']
                if item['header'] in linked or any(o['row'] in linked for o in obs):
                    for o in obs:
                        candidates[o['key']].append(o)
            for field in ('basis','reason','rationale','impact','revision','recommendation','issue','claim','description','judgment'):
                t=f.get(field)
                if not isinstance(t,str):
                    continue
                where=route+'.'+field
                for m in re.finditer(r'(?<![A-Za-z0-9@_.-])([A-Za-z][A-Za-z0-9._-]{0,47})\s*(?:=|＝|恰为|实际为|为)\s*('+NUM+r')(?![\d%％])',t):
                    key,value=m.groups()
                    found=candidates.get(key,[])
                    if len(found)!=1 or m[0] in quotes:
                        continue
                    origin=found[0]
                    try:
                        mismatch=dec(value)!=dec(origin['raw'])
                    except (ArithmeticError,ValueError):
                        continue
                    if mismatch:
                        flag(i,'label_value',where,f"核对 {m[0]}，同表 {origin['location']} 为 {key}={origin['raw']}。核实单位或是否在引述原稿。",[origin['row']])
                if field in ('revision','recommendation'):
                    for m in re.finditer(r'(?:删除|删去|移除|将|把|remove\s+|replace\s+)["“‘「]([^"”’」]{3,100})["”’」]',t,re.I):
                        fragment=m[1]
                        if fragment not in quotes:
                            matches=[k for k,r in refs.items() if fragment in r['text']]
                            flag(i,'revision_target',where,
                                 ('原句未绑定此意见，回查并补引 ' if matches else '未找到所引原句，改为意译或补实际出处 ')+fragment[:65],matches[:3])
                    continue
                for m in re.finditer(r'(?:未曾|并未|没有|未)(?:做过?|实施|预设|预先设定|进行|执行|开展|比较|考虑|采用|校正|调整|控制|设置|随机化|盲法|收集|验证|分层|剔除|提供任何数据)|\b(?:did not|never|failed to) (?:perform|run|adjust|preregister|conduct|use|compare|measure|collect|evaluate|control|randomize)\b',t,re.I):
                    clause=re.split(r'[。；，,;!\n]',t[m.start():])[0][:36]
                    pre=re.split(r'[。；，,;!？?\n]',t[max(0,m.start()-32):m.start()])[-1]
                    if re.search(r'若|是否|假如|如|假设|不代表|不等于|无法判断|不能(?:证明|确定|断言|据此)|尚不清楚|\bif\b|unclear',pre,re.I):
                        continue
                    if re.search(r'说明|报告|提及|交代|披露|描述|列明|记录',clause[:9]):
                        continue
                    if len(clause.strip('.'))>=3 and clause.lower().strip('.') in quotes.lower():
                        continue
                    flag(i,'absence',where,'可能把未报告写成未实施。查明是否直接说明“'+clause+'”，否则列为待核并写明所需材料。',sorted(linked))
                    break
                if re.search(r'无法|不能|不可',t) and re.search(r'复算|重算|复核|复现',t):
                    text=' '.join(str(f.get(k,'')) for k in ('basis','impact','reason','description'))
                    if re.search(r'(?:t|p|均值|均差|Holm|校正|检验|统计量)',t,re.I) and re.search(r'(?:复算|重算|校正|t\(|p\s*=|均值).{0,18}\d',text,re.I):
                        flag(i,'scope',where,'拆开写明由已报数可复核的量和缺少原始数据不能复现的步骤',sorted(linked))
    return issues

def inspect_contract(value,schema,path='$'):
    """Read explicit type/required information only, without inventing requirements."""
    errors=[]
    if not isinstance(schema,dict):
        return errors
    typ=schema.get('type')
    if isinstance(typ,str) and typ in ('string','array','integer','number','object','boolean','null'):
        checks={'string':isinstance(value,str),'array':isinstance(value,list),
                'integer':type(value) is int,'number':type(value) in (int,float),
                'object':isinstance(value,dict),'boolean':type(value) is bool,'null':value is None}
        if not checks[typ]:
            return [path+' expected '+typ]
    if isinstance(schema.get('enum'),list) and value not in schema['enum']:
        errors.append(path+' outside enum')
    if isinstance(value,dict):
        keys=schema.get('required',schema.get('required_fields',[]))
        if isinstance(keys,list):
            errors += [path+'.'+k+' missing' for k in keys if isinstance(k,str) and k not in value]
        props=schema.get('properties',schema)
        if isinstance(props,dict):
            for key,item in value.items():
                if key in props:
                    errors+=inspect_contract(item,props[key],path+'.'+key)
                elif schema.get('additionalProperties') is False and 'properties' in schema:
                    errors.append(path+'.'+key+' extra')
    if isinstance(value,list):
        for i,v in enumerate(value):
            errors+=inspect_contract(v,schema.get('items'),path+f'[{i}]')
        if isinstance(schema.get('minItems'),int) and len(value)<schema['minItems']:
            errors.append(path+' too few rows')
    if isinstance(value,str) and isinstance(schema.get('maxLength'),int) and len(value)>schema['maxLength']:
        errors.append(path+' exceeds length')
    return errors
