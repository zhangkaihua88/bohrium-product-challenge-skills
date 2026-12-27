"""Conservative checks against the current draft and its research record."""
from collections import defaultdict
import re

DEC = r"\d+(?:\.\d+)?"
PVAL = re.compile(r"(?<![A-Za-z])p\s*([<>=≤≥])\s*("+DEC+r")",re.I)
SIGNED = re.compile(r"(?<![\d.])([+−-])\s*("+DEC+r")")
ARM = re.compile(r"([A-Za-z0-9\u4e00-\u9fff]{1,10}组)\s*(?:为|是|[:：=])?\s*("+DEC+r")")
NONRANDOM = re.compile(r"未(?:经|作|做|进行|予|按)?随机|非随机|没有随机|未采用随机|not randomi[zs]ed|non[- ]random",re.I)
RANDOM = re.compile(r"随机(?:分配|分组|抽样)|randomi[zs]ed",re.I)
NULL = re.compile(r"未(?:见|达到?|观察到|发现|呈现|显示)(?:统计学|统计上)?显著|"
                  r"不显著|无(?:统计学)?显著|无统计学意义|未见差异|not (?:statistically )?significant",re.I)
POSITIVE = re.compile(r"(?:差异|结果|变化|效应)(?:已)?(?:为|达到?|具有|呈)?(?:统计学)?显著|"
                      r"差异(?:有|具有)统计学意义|statistically significant",re.I)
EQUIV = re.compile(r"(?:两组|二者|二者的效果|两者)(?:完全|已|结果|可视为|是)?(?:等效|等同|完全相同|没有区别)|"
                   r"(?:证明|证实|确认|认为)(?:两组)?等效|proves? equivalence",re.I)
DENIAL = re.compile(r"不能|无法|并不|不足以|尚难|未能|未(?:证明|证实)|不(?:说明|意味|证明|代表|等于|足以)|"
                    r"\b(?:not|never|cannot)\b",re.I)


def asserted(pattern,text):
    for m in pattern.finditer(text):
        left=re.split(r"[,，。：!！?？;；\n]",text[:m.start()])[-1]
        if not DENIAL.search(left[-25:]):
            return True
    return False


def anchored_values(pattern, text):
    return {(number, "-" if sign=="−" else sign) for sign,number in pattern.findall(text)}


def arms(text):
    values=defaultdict(set)
    for raw,value in ARM.findall(text):
        name=re.split(r"为|是|与|和|及|比|而",raw)[-1]
        if len(name)>1:
            values[name].add(value)
    return {name:next(iter(vals)) for name,vals in values.items() if len(vals)==1}


def contradictions(original,record,revised):
    """Only flag new, explicit contradictions. Do not infer truth from silence."""
    if original==revised:
        return []
    problems=[]
    for label,pattern in [("P 值比较符",PVAL),("差值正负号",SIGNED)]:
        old=anchored_values(pattern,original)
        ref=anchored_values(pattern,record)
        new=anchored_values(pattern,revised)
        for number,sign in sorted((old & ref) - new):
            if any(n==number for n,_ in (new-old-ref)):
                problems.append(f"{label}与原稿、记录不一致，核对 {sign}{number}")
    before,source,after=map(arms,(original,record,revised))
    common={name:v for name,v in before.items() if source.get(name)==v and name in after}
    moved=[n for n,v in common.items() if after[n]!=v]
    if len(moved)>1 and sorted(common[n] for n in moved)==sorted(after[n] for n in moved):
        problems.append("组名与数值配对改变，复查"+"、".join(moved))
    # Restrict direction checks to records with an unambiguous design or null.
    if (all(NONRANDOM.search(s) and not RANDOM.search(NONRANDOM.sub("",s)) for s in (original,record))
            and RANDOM.search(NONRANDOM.sub("",revised)) and not NONRANDOM.search(revised)):
        problems.append("非随机设计被写成了随机设计")
    if all(NULL.search(s) for s in (original,record)):
        if (not NULL.search(revised) and asserted(POSITIVE,revised)
                and all(not POSITIVE.search(NULL.sub("",s)) for s in (original,record))):
            problems.append("阴性结果改成了显著结果")
        if asserted(EQUIV,revised) and not any(asserted(EQUIV,s) for s in (original,record)):
            problems.append("未显著不能推出等效，请核对结论的力度")
    return problems
