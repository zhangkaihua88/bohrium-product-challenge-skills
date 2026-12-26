"""Conditional checks for transcribed summaries. No assumption that a study used these models."""
import argparse
import itertools
import json
import math
import re
import statistics
from decimal import Decimal, InvalidOperation

def number(text):
    if isinstance(text, bool):
        raise ValueError("boolean is not a measurement")
    v = float(str(text).replace("−", "-"))
    if not math.isfinite(v):
        raise ValueError("nonfinite value")
    return v

def cell(text):
    """Closed envelope permits ties either way. Preserve trailing zeros as reported."""
    s = str(text).strip().replace("−", "-")
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", s):
        raise ValueError("expected signed decimal, got " + s[:60])
    x = Decimal(s)
    if abs(x.as_tuple().exponent) > 300:
        raise ValueError("unsupported precision")
    h = Decimal(5).scaleb(x.as_tuple().exponent-1)
    return number(x-h), number(x+h)

def pcell(s):
    s = str(s).strip().lstrip("pP").strip().replace("≤","<=").replace("≥",">=")
    m = re.match(r"(<=|>=|<|>|=)?\s*(.+)$", s)
    op, value = m.groups() if m else ("", "")
    p = number(value)
    if not 0 <= p <= 1:
        raise ValueError("p outside [0,1]")
    if op in ("<", "<="):
        return (0.,p),op
    if op in (">",">="):
        return (p,1.),op
    a,b = cell(value)
    return (max(0.,a),min(1.,b)),op or "="

def distribution(test, dfs):
    count = dict(z=0,t=1,r=1,f=2,chi2=1)[test]
    if len(dfs) != count or any(x <= 0 for x in dfs):
        raise ValueError(f"{test} needs {count} positive df, r uses n-2")
    if test == "z":
        return lambda x: math.erfc(x/math.sqrt(2))/2
    from scipy import stats
    if test == "r":
        def rsf(x):
            if abs(x) >= 1:
                return 0. if x > 0 else 1.
            return float(stats.t.sf(x*math.sqrt(dfs[0]/(1-x*x)),dfs[0]))
        return rsf
    dist = {"t":stats.t,"f":stats.f,"chi2":stats.chi2}[test]
    return lambda x: float(dist.sf(x,*dfs))

def test(kind, statistic, p, *df, tail="auto", p_kind="raw"):
    """Compare rounded statistic and p; df fixed as supplied, no multiplicity correction."""
    if p_kind!="raw":
        return {"status":"needs_material","not_checked":"need raw p, tail and complete adjustment family before comparing"}
    x = number(statistic)
    lo, hi = cell(statistic)
    dfs = list(map(number,df))
    reported, op = pcell(p)
    sf = distribution(kind,dfs)
    if kind in ("f","chi2"):
        if tail not in ("auto","upper") or x < 0:
            raise ValueError("only nonnegative upper-tail F and chi-square")
        tail, lo = "upper",max(0.,lo)
    if kind == "r":
        if abs(x)>1:
            raise ValueError("invalid correlation")
        lo,hi = max(-1.,lo),min(1.,hi)
    if tail not in ("auto","upper","lower","two"):
        raise ValueError("unknown tail")
    out = dict(test=kind,stat=str(statistic),df=dfs,raw_p=str(p),
               displayed_p_band=reported,rule="fixed df, nearest rounding, unadjusted only",
               tails={})
    if not op or op=="=":
        if reported[0]==0:
            out["note"]="A displayed zero may be rounding. Request more digits or a bound."
    for t in (["two","upper","lower"] if tail=="auto" else [tail]):
        calc = {"two":lambda v:2*sf(abs(v)), "upper":sf,"lower":lambda v:sf(-v)}[t]
        values = [calc(lo),calc(hi)]
        if lo<=0<=hi and t=="two":
            values.append(1.)
        a,b=min(values),max(values)
        if not all(math.isfinite(y) and 0<=y<=1 for y in values):
            raise ValueError("tail failed")
        match = a<=reported[1] and b>=reported[0]
        if op=="<" and a>=reported[1] or op==">" and b<=reported[0]:
            match=False
        label="compatible" if match else "disjoint"
        if a==0 and reported[1]==0 or b==1 and reported[0]==1:
            label="boundary: check precision/inequality"
        out["tails"][t]=dict(p=calc(x),p_band=[a,b],comparison=label)
    return out

def interval(scale,low,high,p,level="0.95",same_test=False):
    """Check printed confidence limits vs p ONLY for inversions of the same two-sided test."""
    if scale not in ("ratio","difference"):
        raise ValueError("scale = difference or ratio")
    left,right=number(low),number(high)
    if not 0<number(level)<1 or left>right or (scale=="ratio" and left<0):
        raise ValueError("invalid confidence limit or level")
    null=1 if scale=="ratio" else 0
    alpha=float(Decimal(1)-Decimal(str(level)))
    a,b=cell(low),cell(high)
    band,op=pcell(p)
    if a[0]>null or b[1]<null:
        ci="outside"
    elif a[1]<null<b[0]:
        ci="inside"
    else:
        ci="boundary"
    if band[1]<alpha or band[1]==alpha and op=="<":
        decision="below"
    elif band[0]>alpha or band[0]==alpha and op==">":
        decision="above"
    else:
        decision="boundary"
    detail=dict(null=null,alpha=alpha,ci_null=ci,p_relation=decision,
                ci_display_bands=[a,b],p_band=band)
    if not same_test:
        detail.update(comparison="needs_material",reason="confirm same model, sample, adjustment and inverse two-sided test")
    elif ci=="boundary" or decision=="boundary":
        detail.update(comparison="uncertain",reason="rounding includes the cutoff")
    else:
        detail.update(comparison="compatible" if (ci=="outside")== (decision=="below") else "disjoint",
                      reason="polarity only, equality and magnitude require original output")
    return detail

def paired(*differences):
    """One exact difference per independent matched unit, given direction, H0 mean=0."""
    from scipy import stats
    x=list(map(number,differences))
    if len(x)<2 or len(set(x))<2:
        raise ValueError("need >=2 nonconstant paired differences")
    df=len(x)-1
    mean=statistics.mean(x)
    sd=statistics.stdev(x)
    se=sd/math.sqrt(len(x))
    t=mean/se
    margin=float(stats.t.ppf(.975,df))*se
    return dict(pairs=len(x),difference=mean,sd=sd,se=se,t=t,df=df,
                p_two=float(2*stats.t.sf(abs(t),df)),ci95=[mean-margin,mean+margin],
                requires="independent pairs, t model for differences, zero null")

def welch(n1,m1,s1,n2,m2,s2):
    from scipy import stats
    n1,m1,s1,n2,m2,s2=map(number,(n1,m1,s1,n2,m2,s2))
    if not n1.is_integer() or not n2.is_integer() or min(n1,n2)<2 or min(s1,s2)<0 or s1+s2==0:
        raise ValueError("need independent groups with n>=2 and sample SD")
    a,b=s1*s1/n1,s2*s2/n2
    se=math.sqrt(a+b)
    df=(a+b)**2/(a*a/(n1-1)+b*b/(n2-1))
    delta=m1-m2
    t=delta/se
    width=float(stats.t.ppf(.975,df))*se
    return dict(diff_1_minus_2=delta,se=se,t=t,df=df,p_two=float(2*stats.t.sf(abs(t),df)),
                ci95=[delta-width,delta+width],requires="independent groups, sample SD, Welch model, no adjustment")

def holm(*raw,family_size=None):
    if family_size is not None and family_size!=len(raw):
        raise ValueError("incomplete or mismatched family: supply every raw p")
    if len(raw)<2:
        raise ValueError("need at least 2 raw p for a multiple testing family")
    p=list(map(number,raw))
    if not p or min(p)<0 or max(p)>1:
        raise ValueError("need complete family of raw p in [0,1]")
    order=sorted(range(len(p)),key=p.__getitem__)
    def adjust(xs):
        adj=[0.]*len(p)
        high=0.
        for rank,i in enumerate(sorted(range(len(xs)),key=xs.__getitem__)):
            high=min(1.,max(high,xs[i]*(len(xs)-rank)))
            adj[i]=high
        return adj
    bands=[pcell(v)[0] for v in raw]
    # Holm adjusted p is monotone in each input, re-sort both vectors for rounded bounds.
    low=adjust([a for a,b in bands])
    high=adjust([b for a,b in bands])
    adjusted=adjust(p)
    steps=[]
    previous=0.
    for rank,i in enumerate(order):
        multiplier=len(p)-rank
        steps.append(f"#{i+1} max({previous:.8g}, min(1, {p[i]:.8g} * {multiplier})) = {adjusted[i]:.8g}")
        previous=adjusted[i]
    return dict(raw=p,steps=steps,ascending_indices_1_based=[i+1 for i in order],adjusted=adjusted,
                adjusted_rounding_bands=list(zip(low,high)),
                note="complete family only, input order, nearest rounding; verify against unrounded p")

def ratio(events,total,percent):
    n,k=number(total),number(events)
    if not (n.is_integer() and k.is_integer() and 0<=k<=n and n>0):
        raise ValueError("need integer 0<=events<=total, total>0")
    text=str(percent).strip().rstrip("%％")
    if not 0<=number(text)<=100:
        raise ValueError("percentage outside [0,100]")
    a,b=cell(text)
    return dict(fraction=f"{int(k)}/{int(n)}",percent=100*k/n,displayed_band=[a,b],
                compatible=a<=100*k/n<=b,note="ordinary unweighted counts and nearest rounding only")

NUM=r"[+-−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?"
PATTERN=re.compile(r"(?<![A-Za-z0-9_])(t|z|r|F|χ²|χ2|chi2)\s*(?:\(([\d.,\s]+)\))?\s*=\s*("+NUM+
                   r")\s*[,，;；]?\s*(?:(?:two[- ]sided|one[- ]sided|双侧|单侧|校正后?|调整后?|adjusted|corrected)\s*)?p\s*([<>=≤≥]{1,2}\s*"+NUM+r")",re.I)

# Reverse ordering also occurs in tables and parenthetical test labels.
REVERSE=re.compile(r"(?<![.A-Za-z0-9_])(?:p\s*([<>=≤≥]{1,2}\s*"+NUM+r")|(0?\.\d+))"
                   r"\s*[,;，；(（]\s*(?:(?:paired|welch|two[- ]sided|双侧|配对)\s+)?"
                   r"(t|z|r|F|χ²|χ2|chi2)\s*(?:\(([\d.,\s]+)\))?\s*=\s*("+NUM+r")",re.I)
RATIO=re.compile(r"(?<![A-Za-z0-9_./])(\d+)\s*/\s*(\d+)\s*[(（]\s*([\d.]+)\s*[%％]\s*[)）]")
def leads(rows,limit=50):
    """Shortlist only. Do not join different rows, guess the null or classify issues."""
    found=[]
    for row in rows:
        for m in itertools.chain(PATTERN.finditer(row["text"]), REVERSE.finditer(row["text"]), RATIO.finditer(row["text"])):
            try:
                if m.re is RATIO:
                    result=ratio(*m.groups())
                else:
                    if m.re is REVERSE:
                        explicit,possible,kind,df,stat=m.groups()
                        p=explicit or possible
                    else:
                        kind,df,stat,p=m.groups()
                    k=kind.lower().replace("χ²","chi2").replace("χ2","chi2")
                    context=row["text"][max(0,m.start()-16):m.end()]
                    if re.search(r"校正|调整后|(?<!un)adjusted|(?<!un)corrected|Holm|FDR|Bonferroni",context,re.I):
                        result={"not_checked":"possible adjusted p. Check the raw test and full family separately"}
                    else:
                        result=test(k,stat,p,*(df.split(",") if df else []))
            except (ValueError,ArithmeticError,ImportError) as exc:
                result={"not_checked":str(exc)}
            if m.re is REVERSE and not m.group(1):
                result["note"]="Check that preceding decimal is a raw p from this same test"
            found.append(dict(row=row["id"],printed=m.group(),conditional=result))
            if len(found)>=limit:
                return found
    return found

if __name__=="__main__":
    parser=argparse.ArgumentParser(description="Recompute nominal summaries. Preserve decimal places.")
    parser.add_argument("check",choices=["test","paired","ratio","welch","holm","ci"])
    parser.add_argument("values",nargs="+")
    parser.add_argument("--tail",choices=["auto","upper","lower","two"],default="auto")
    parser.add_argument("--p-kind",choices=["raw","adjusted","unknown"],default="raw",help="test assumes nominal p unless specified")
    parser.add_argument("--family-size",type=int,help="number of hypotheses specified for Holm")
    parser.add_argument("--same-test",action="store_true",help="CI inverts this exact two-sided test")
    args=parser.parse_args()
    try:
        if args.check=="ci":
            if args.tail!="auto" or args.p_kind!="raw" or args.family_size is not None:
                raise ValueError("CI requires an explicitly matching two-sided test")
            result=interval(*args.values,same_test=args.same_test)
        elif args.check=="test":
            result=test(*args.values,tail=args.tail,p_kind=args.p_kind)
        else:
            if args.tail!="auto":
                raise ValueError("tail applies to test only")
            if args.check=="holm":
                result=holm(*args.values,family_size=args.family_size)
            else:
                result={"paired":paired,"ratio":ratio,"welch":welch}[args.check](*args.values)
        print(json.dumps(result,ensure_ascii=False,allow_nan=False))
    except (KeyError,TypeError,ValueError,ArithmeticError,InvalidOperation,ImportError) as e:
        parser.error("not checked: "+str(e))
