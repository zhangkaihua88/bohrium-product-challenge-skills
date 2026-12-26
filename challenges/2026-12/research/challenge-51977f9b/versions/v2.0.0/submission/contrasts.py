"""Arithmetic for comparable two-group differences. No CI imputation or pooling."""
from decimal import Decimal
import re
from material import ensure, normalize

# Unknown units are usable if identical. No implicit conversions of percentages,
# fractions, absolute change or relative change.
BASE = {"m":("length",0),"cm":("length",-2),"mm":("length",-3),"μm":("length",-6),
        "um":("length",-6),"nm":("length",-9),"s":("time",0),"ms":("time",-3),
        "μs":("time",-6),"us":("time",-6),"g":("mass",0),"mg":("mass",-3),
        "kg":("mass",3),"μg":("mass",-6),"ug":("mass",-6)}
NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?"

def dec(v):
    ensure(type(v) in (float,int) and Decimal(str(v)).is_finite(),f"数值无效 {v!r}")
    return Decimal(str(v))

def scale(src,target):
    src=src.replace("µ","μ")
    target=target.replace("µ","μ")
    if src==target:
        return Decimal(1)
    ensure(src in BASE and target in BASE and BASE[src][0]==BASE[target][0],
           f"单位无法同量纲换算 {src} → {target}。按不同指标分开报告")
    return Decimal(10)**(BASE[src][1]-BASE[target][1])

def validate(gate):
    if not gate:return
    ensure(gate.get("side") in ("C-T","T-C") and gate.get("unit") and gate.get("design") in ("random","all"),
           "gate 需 side(C-T或T-C)、unit、design(random或all)")
    dec(gate["lower"])
    ensure(type(gate.get("need")) is int and gate["need"]>0,"gate.need 应为正整数")

def estimate(key,a,gate,proof):
    ensure(isinstance(a,list) and len(a)==8, f"{key} contrast 应为 [层,原单位,T,C,误差标签,下界,上界,随机布尔]")
    group,unit,t,c,kind,lo,hi,random=a
    ensure(isinstance(group,str) and group.strip() and isinstance(unit,str) and unit.strip(),f"{key} 条件与单位缺失")
    ensure(type(random) is bool or random is None, f"{key} 随机性用 true/false/null")
    ratio=scale(unit,gate["unit"])
    text=normalize("\n".join(v["quote"] for v in proof)).replace("−","-")
    values=set(Decimal(x) for x in re.findall(NUMBER,text))
    ensure(dec(t) in values and dec(c) in values, f"{key} 组值不见于本研究原句")
    symbol=normalize(unit)
    token=rf"(?<![a-zμ]){re.escape(symbol)}(?![a-zμ])" if symbol.isascii() or "μ" in symbol else re.escape(symbol)
    ensure(re.search(token,text),f"{key} 请引含原始单位的短文")
    raw=dec(c)-dec(t) if gate["side"]=="C-T" else dec(t)-dec(c)
    kind=kind.upper().replace("%","").replace(" ","")
    ensure(kind in ("CI95","95CI","SD","SE","SEM","NA","UNKNOWN","OTHER","IQR"),f"{key} 未识别误差口径")
    interval=None
    if kind in ("CI95","95CI"):
        ll,hh=dec(lo),dec(hi)
        ensure(ll<=raw<=hh,f"{key} 核对效应方向、区间、量纲。非未调整差值请改用叙述综合")
        # A percentage and two detached numbers anywhere in the paper are not a CI.
        candidates=[normalize(v["quote"]).replace("−","-") for v in proof]
        def exact_pair(s):
            match=re.search(r"(?:95\s*%?\s*(?:ci\b|置信区间|区间|confidence interval)|ci\s*95\s*%?)",s)
            if not match:return False
            tail=s[match.end():].replace("–",",")[:100]
            nums=[Decimal(x) for x in re.findall(NUMBER,tail)]
            return nums[:2]==[ll,hh]
        ensure(any(exact_pair(s) for s in candidates), f"{key} 需同一短引明确标注 95% CI 和这对界限，不以 SD、其他版本或单组区间代替")
        interval=[float(ll*ratio),float(hh*ratio)]
    else:
        ensure(lo is None and hi is None,f"{key} 非95%差值置信区间，禁止填写下界/上界")
    eligible=random is True or gate["design"]=="all"
    if not eligible: status="design_ineligible_or_unknown"
    elif interval is None: status="interval_unknown"
    elif dec(lo)*ratio>=dec(gate["lower"]):status="met"
    elif dec(hi)*ratio<dec(gate["lower"]):status="below"
    else:status="threshold_uncertain"
    return dict(stratum=group,reported_unit=unit,T=t,C=c,error_kind=kind,randomized=random,
                difference=float(raw*ratio),unit=gate["unit"],factor=float(ratio),interval95=interval,
                criterion=status,side=gate["side"])

def assess(entries,grades,gate):
    grouped={}
    for row in entries:
        contrast=row["contrast"]
        grouped.setdefault(contrast["stratum"],{})[row["key"]]=contrast
    summary=[]
    for group,rows in grouped.items():
        def block(by):
            ok=[k for k in by if by[k]["criterion"]=="met"]
            pos=[k for k in by if by[k]["difference"]>0]
            neg=[k for k in by if by[k]["difference"]<0]
            return dict(studies=list(by),positive=pos,negative=neg,directions_conflict=bool(pos and neg),
                        qualified=ok,meets_rule=len(ok)>=gate["need"],shortfall=max(0,gate["need"]-len(ok)))
        all_rows=block(rows)
        without=block({k:v for k,v in rows.items() if grades[k]!="sensitivity"})
        summary.append(dict(stratum=group,all=all_rows,without_H=without,
            sensitive=all_rows["meets_rule"]!=without["meets_rule"],
            direction_change=all_rows["directions_conflict"]!=without["directions_conflict"],
            interval_unknown=[k for k,v in rows.items() if v["interval95"] is None]))
    return summary
