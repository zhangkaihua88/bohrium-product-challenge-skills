"""Scalar decisions with declared reference orientation, no implicit thresholds."""
from decimal import Decimal, localcontext
import math
import csv
from caseio import require, resolve, load, inside

OPS = {"close","le","ge","lt","gt","observe","incomparable"}

def number(v):
    require(type(v) in (float,int) and (type(v) == int or math.isfinite(v)), "finite number required")
    return Decimal(str(v))

def bounded(d):
    y = float(d)
    return y if math.isfinite(y) and (y or not d) else str(d)

def validate(rows, runs, sources):
    require(isinstance(rows,list) and rows,"missing checks")
    seen, covered = set(),set()
    for row in rows:
        name = row["id"]
        require(isinstance(name,str) and name.strip() and name not in seen, f"duplicate/empty id {name!r}")
        seen.add(name)
        conditions = row.get("conditions", {})
        require(isinstance(conditions,dict) and all(isinstance(k,str) and k.strip("/ ").strip() and v is not None
                                                   for k,v in conditions.items()), f"{name}: invalid conditions")
        for k in ("left","why","unit","op"):
            require(isinstance(row.get(k),str) and row[k].strip(),f"{name}: missing {k}")
        require(row.get("source") in sources, f"{name}: cite a source id")
        op = row["op"]
        require(op in OPS, f"{name}: unknown op {op}")
        for k in ("left","ref"):
            v = row.get(k)
            if isinstance(v,str):
                a = v.lstrip("/").split("/",1)[0]
                require(a in runs,f"{name}: unknown run {a}")
                if k=="left":
                    covered.add(a)
            elif k=="ref" and v is None:
                require(op in ("observe","incomparable"), f"{name}: missing reference")
            else:
                number(v)
        if op not in ("observe","incomparable") and isinstance(row.get("ref"),str):
            require(row["left"].lstrip("/") != row["ref"].lstrip("/"),"no self-comparison")
        if op in ("close","le","ge"):
            for t in ("atol","rtol"):
                require(number(row.get(t)) >= 0, f"{name}: negative {t}")
        else:
            require(not row.get("atol") and not row.get("rtol"), f"{name}: {op} does not accept tolerances")
    require(set(runs) <= covered, f"runs missing left-hand checks: {set(runs)-covered}")

def same(a, b):
    """Exact, type-aware condition equality. Keep bool distinct from integer."""
    if type(a) in (int,float) and type(b) in (int,float):
        return number(a) == number(b)
    if type(a) != type(b):
        return False
    if isinstance(a, list):
        return len(a)==len(b) and all(same(x,y) for x,y in zip(a,b))
    if isinstance(a, dict):
        return a.keys()==b.keys() and all(same(a[k],b[k]) for k in a)
    return a == b

def qualification(row, data, result):
    """Keep the arithmetic result but withhold interpretation outside its stated domain."""
    conditions = row.get("conditions")
    if not conditions or row["op"] in ("observe","incomparable"):
        return
    result["numeric_decision"] = result["decision"]
    issues = []
    seen = set()
    for field in (row["left"],row.get("ref")):
        if not isinstance(field,str):
            continue
        run = field.lstrip("/").split("/",1)[0]
        if run in seen:
            continue
        seen.add(run)
        for path, expected in conditions.items():
            k = run + "/" + path.lstrip("/")
            try:
                value = resolve(data,k)
                if value is None:
                    raise KeyError(path)
                if not same(value,expected):
                    issues.append({"path":k, "actual":value, "expected":expected, "state":"different"})
            except (KeyError,TypeError,IndexError,ValueError):
                issues.append({"path":k, "expected":expected, "state":"missing"})
    if not issues:
        return
    result["condition_issues"] = issues
    if result["decision"]=="unknown":
        return
    different = any(it["state"]=="different" for it in issues)
    result.update(decision="incomparable" if different else "unknown",
                  reason="effective conditions differ" if different else "effective conditions unverified")
    result["pass"] = None

def conclusions(rows):
    """Report only checked claims. Never infer whole-paper success from a program exit."""
    by_method = {}
    for row in rows:
        if not row.get("conditions") or row["op"] in ("observe","incomparable"):
            continue
        name = row["left"].lstrip("/").split("/",1)[0]
        part = by_method.setdefault(name, {k:[] for k in ("pass","fail","incomparable","unknown")})
        part[row["decision"]].append(row["id"])
    for method in by_method.values():
        ok, bad, diff, miss = (method[k] for k in ("pass","fail","incomparable","unknown"))
        if ok:
            level = "partially_supported" if (bad or diff or miss) else "supported"
        elif bad:
            level = "failed_checks"
        elif diff:
            level = "conditions_differ"
        else:
            level = "insufficient_evidence"
        method["scope_result"] = level
    return by_method

def _samples(row, observation, root, result):
    """Score a complete one-to-one match. A failed match never uses the reported score."""
    options = row["samples"]
    if isinstance(options,str):
        options = {"file":options}
    require(isinstance(options,dict) and set(options)<=
            {"file","rows","id","prediction_id","actual","pred","weight","where","metric"},
            "unknown samples option")
    path = inside(root, options["file"])
    key = options.get("id","id")
    pred_key = options.get("prediction_id",key)
    actual = options.get("actual","y")
    prediction = options.get("pred","pred")
    weights = options.get("weight")
    filters = options.get("where",{})
    require(isinstance(filters,dict),"where must be a field-value mapping")
    require(key != actual and pred_key != prediction, "independent ID and value fields required")
    if path.suffix.lower()==".json":
        records = load(path)
        require(isinstance(records,list),"reference JSON must be an array")
        truth = [("index "+str(i),r) for i,r in enumerate(records)]
    else:
        with path.open(encoding="utf-8-sig",newline="") as f:
            reader=csv.DictReader(f,delimiter="\t" if path.suffix.lower()==".tsv" else ",",strict=True)
            cols=reader.fieldnames
            require(cols and len(cols)==len(set(cols)),"missing/duplicate column header")
            truth=[("L"+str(reader.line_num),r) for r in reader]
    def indexed(pairs, id_key, label):
        out={}
        for pos,r in pairs:
            require(isinstance(r,dict) and None not in r, f"bad {label} record at {pos}")
            if label=="reference" and not all(r[k]==v for k,v in filters.items()):
                continue
            raw=r[id_key]
            require(type(raw) in (str,int) and str(raw).strip(), f"bad {label} ID at {pos}")
            k=str(raw)
            require(k not in out,f"duplicate {label} ID {k!r} at {pos}")
            out[k]=(pos,r)
        return out
    target=indexed(truth,key,"reference")
    require(target,"no applicable reference records")
    run = row["left"].lstrip("/").split("/")[0]
    items = resolve(observation[run],options.get("rows","predictions"))
    require(isinstance(items,list),"expected an array of predictions")
    outputs=indexed(enumerate(items),pred_key,"prediction")
    missing,extra=target.keys()-outputs.keys(),outputs.keys()-target.keys()
    require(not missing and not extra,
            f"ID mismatch: missing {len(missing)} {sorted(missing)[:4]}, extra {len(extra)} {sorted(extra)[:4]}")
    metric=options.get("metric",row["left"].split("/")[-1]).lower()
    def numeric(v):
        if isinstance(v,str):
            v=Decimal(v)
            require(v.is_finite(),"nonfinite sample")
            return v
        return number(v)
    with localcontext() as ctx:
        ctx.prec=60
        total=mae=bias=sse=positional=Decimal(0)
        worst=None
        ties=[]
        for i,(k,(loc,t)) in enumerate(target.items()):
            j,p=outputs[k]
            y,z=numeric(t[actual]),numeric(p[prediction])
            w=numeric(t[weights]) if weights else Decimal(1)
            require(w>=0,f"negative weight for {k}")
            total+=w
            err=z-y
            mae+=w*abs(err)
            bias+=w*err
            sse+=w*err*err
            positional+=w*(numeric(items[i][prediction])-y)**2
            if w and (worst is None or abs(err)>worst):
                worst=abs(err)
                ties=[k]
                evidence={"reference_location":loc,"prediction_index":j,
                          "actual":bounded(y),"predicted":bounded(z),"residual":bounded(err)}
            elif w and abs(err)==worst:
                ties.append(k)
        require(total>0,"zero total weight")
        scores={"rmse":(sse/total).sqrt(),"mae":mae/total,"mse":sse/total,"bias":bias/total,"max_abs":worst}
        require(metric in scores,"metric must be rmse, mse, mae, bias or max_abs")
        value=scores[metric]
        result.update(worst_id=ties[0],sample_audit={"metric":metric,"n":len(target),
                      "weight_sum":bounded(total),"sse":bounded(sse),"same_order":list(target)==list(outputs),
                      "positional_rmse":bounded((positional/total).sqrt()),
                      "worst_count":len(ties),"worst_ids":ties[:5],"worst":evidence})
        return value

def compare(rows, observations, root=None):
    out = []
    for row in rows:
        result = {**row,"decision":"unknown","pass":None}
        out.append(result)
        stage = "check definition"
        try:
            require(row.get("op") in OPS and isinstance(row.get("left"),str) and row["left"],"invalid op/selector")
            stage = "observation"
            if "samples" in row:
                stage="sample recomputation"
                result["reported"]=None
                try:
                    raw=resolve(observations,row["left"])
                    number(raw)
                    result["reported"]=raw
                except (KeyError,IndexError,TypeError,ValueError):
                    pass
                require(root is not None and not isinstance(row.get("ref"),str),"need input root and independent numeric target")
                obs=_samples(row,observations,root,result)
                result["observed"]=bounded(obs)
            else:
                x = resolve(observations,row["left"])
                obs = number(x)
                result["observed"] = x
            if row["op"] in ("incomparable","observe"):
                result["decision"] = row["op"]
                continue
            stage = "reference"
            r = row["ref"]
            y = resolve(observations,r) if isinstance(r,str) else r
            target = number(y)
            with localcontext() as ctx:
                stage = "tolerance"
                ctx.prec = 10000
                delta = obs-target
                tol = number(row.get("atol",0)) + number(row.get("rtol",0))*abs(target)
                passed = {"close":abs(delta)<=tol, "le":delta<=tol,"ge":delta>=-tol,
                          "lt":delta<0, "gt":delta>0}[row["op"]]
                result.update(reference=y, delta=bounded(delta), absolute=bounded(abs(delta)),
                              relative=None if not target else bounded(abs(delta/target)),
                              tolerance=bounded(tol), decision="pass" if passed else "fail")
                result["pass"] = passed
                result["decimal"] = {"delta":str(delta), "tolerance":str(tol)}
        except (KeyError,ValueError,IndexError,TypeError,ArithmeticError,OSError,csv.Error,AttributeError) as exc:
            result["reason"] = f"{stage} unavailable or invalid: {exc}"
        qualification(row, observations, result)
    return out
