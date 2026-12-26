"""Local systematic review, Python 3.9+. Use start, full and build for staged access."""
import argparse
import datetime
from decimal import Decimal
import re
import sys
import subprocess
from collections import Counter
from pathlib import Path
from material import (at, anchor, compact, document, ensure, inventory, matrix,
                      read, sha, summary, write)
import prospective as phase
import contrasts


SCALE = "依次评设计/可比性、测量与缺失、精度与报告。L有直接保障，U保障不明，H实质偏倚。任H仅敏感性，余有U谨慎解释，全L仍限当前设计。"
POLICY = "重复先归并，题录仅据明确不符排除，其余进复筛。缺材料与判不清分列。检索漏项照筛。规则按书写顺序，原任务优先。"
CODES = {"I": ("advance", "include"), "T": ("exclude", "not_reached"),
         "V": ("advance", "companion"),
         "F": ("advance", "exclude"), "D": ("duplicate", "not_reached"),
         "U": ("advance", "unavailable"), "P": ("advance", "unclear")}


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def check_numbers(k, facts, quotes):
    """Raw numeric fields must occur literally as numbers. Formulas belong in derived."""
    corpus = "\n".join(a["quote"].replace("−", "-") for a in quotes)
    nums = set(Decimal(x) for x in re.findall(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?", corpus))

    def visit(v, name):
        if isinstance(v, dict):
            for field, value in v.items():
                if field not in ("derived", "推算"):
                    visit(value, field)
        elif isinstance(v, list):
            for x in v:
                visit(x, name)
        elif type(v) in (int, float):
            ensure(Decimal(str(v)) in nums, f"{k}: {name}={v} 未见于复筛或结果引文，请查原值、补引文，推算放 derived 附公式")
    visit(facts,"facts")


def brief(root, case):
    """Narrow preview for planning; the corpus is still unhashed and unscreened."""
    allowed = {"case_id", "question", "research_question", "research_questions", "scope",
               "constraints", "protocol", "search_protocol", "screening_protocol",
               "output_contract", "instructions", "objective", "research_problem",
               "requirements", "eligibility", "task_description", "task"}
    for k, v in case.items():
        if k in allowed:
            print(k, compact(phase.control(v)))
        elif isinstance(v, (dict, list)):
            sample = next(iter(v.values()), None) if isinstance(v, dict) else next(iter(v), None)
            print(k, type(v).__name__, len(v), "row fields", list(sample) if isinstance(sample, dict) else "-")
        else:
            print(k, type(v).__name__)
    print("files", [f.relative_to(root).as_posix() for f in root.rglob("*") if f.is_file()][:100])


def freeze(root, work, case, staged=False):
    plan = read(work/"plan.json")
    for k in ("question", "scope", "rules", "fields", "terms", "synthesis", "version"):
        ensure(plan.get(k), f"plan.json 缺 {k}")
    ensure(isinstance(plan["rules"], dict) and all(plan["rules"].values()), "rules 需为条款编号→非空条款")
    ensure(isinstance(plan["fields"], list) and all(isinstance(s, str) and s.strip() for s in plan["fields"]), "fields 需为字段数组")
    groups = plan["terms"]
    ensure(isinstance(groups, dict) and all(isinstance(g, list) and g and all(
        isinstance(w, str) and w.strip() for w in g) for g in groups.values()), "terms 需为概念→同义词数组")
    plan.setdefault("records", "/records")
    plan.setdefault("quality_scale", SCALE)
    plan.setdefault("priority", POLICY)
    contrasts.validate(plan.get("gate"))
    if staged:
        phase.register(work,root,plan,case)
    query = " AND ".join("(" + " OR ".join(compact(w) for w in g) + ")" for g in groups.values())
    stamp = dict(case_id=case["case_id"], plan=plan, input_sha256=inventory(root))
    digest = sha(compact(stamp).encode())
    lock = work/"lock.json"
    exists = lock.exists()
    if exists:
        old = read(lock)
        ensure(old["sha256"] == digest and old["stamp"] == stamp, "输入或协议变化，请保留历史，换 work 目录重筛并记变更")
        locked = old["locked_utc"]
    else:
        locked = now()
    # Resolve collection/column paths before committing an unusable plan.
    rows, orphan = matrix(root, plan)
    if not exists:
        write(lock, dict(sha256=digest, stamp=stamp, locked_utc=locked))
    by_db, hints = summary(rows)
    search = dict(query=query, fields=plan["fields"], engine="review.py lock / local snapshot",
                  logic="同组OR，跨组AND，可跨字段；NFKC+casefold+折叠空白，英文数字词边界。时间/语言留筛选判定。",
                  timestamp_utc=locked, by_database=by_db)
    return plan, rows, dict(sha256=digest, locked_utc=locked, search=search), hints, orphan


def compile_review(data, root, case, plan, rows, header, orphan):
    picks = data["screen"]
    studies = data.get("studies", {})
    claims = data.get("claims", [])
    ensure(set(picks) == set(rows), f"screen 缺少或多出 {sorted(set(rows) ^ set(picks))[:15]}")
    selected = {r for r in rows if picks[r][0] == "I"}
    ensure(set(studies) == selected, f"studies 与纳入不符 {sorted(set(studies) ^ selected)}")
    attached = data.get("attach", {})
    ensure(set(attached) <= rows.keys(), "attach 含未知记录")
    protected = {root/"case.json", root/"task.md"}
    for source in ("records", "sources"):
        if "#" in plan.get(source, ""):
            protected.add((root/plan[source].split("#")[0]).resolve())
    for group in attached.values():
        ensure(isinstance(group, list), "attach 的每个值应为附件路径数组")
        for route in group:
            name, sep, ptr = route.partition("#")
            ensure(sep and name and (root/name).resolve() not in protected, "attach 仅限独立附件，如 article.txt#，不可指回题录、来源表或任务")
    screening, evidence, quality = [], [], []
    totals, reasons, used, grades = Counter(), Counter(), {}, {}
    linked, identity = [], {}
    for k, item in rows.items():
        a = picks[k]
        ensure(isinstance(a, list) and len(a) in (4, 5, 6, 7), f"{k}: screen 格式不符")
        code, rule, why, q = a[:4]
        ensure(code in CODES and rule in plan["rules"] and why, f"{k}: 无效判定、条款或理由")
        allowed = plan.get("rule_stage", {}).get(rule, [rule] if rule in CODES else CODES)
        ensure(code in allowed, f"{k}: {rule} 条款不能用于 {code}，请复查方案")
        meta = item["meta"]

        def quote(spec, stage=""):
            return anchor(root, meta, spec, attached.get(k, []), stage, plan["fields"])

        t, f = CODES[code]
        title = dict(decision=t, why=why, evidence=quote(q, "title"))
        full = dict(decision=f)
        if code in ("D", "T"):
            title["rule"] = rule
            if code == "D":
                ensure(len(a) == 5 and a[4] in rows and picks[a[4]][0] != "D", f"{k}: 重复项需指向保留行")
                other = rows[a[4]]["meta"]
                overlap = any(meta.get(fld) and str(meta[fld]).casefold() == str(other.get(fld)).casefold()
                              for fld in ("source_id", "doi", "pmid"))
                for field in ("trial_id","study_id","doi","pmid"):
                    left,right=meta.get(field),other.get(field)
                    if left and right:
                        norm=lambda x:re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)","",str(x).lower())
                        ensure(norm(left)==norm(right),f"{k} 重复项 {field} 冲突，不可据同名合并")
                        if field in ("doi","pmid"):overlap=True
                if not overlap:
                    proof = data.get("duplicate_basis", {}).get(k)
                    ensure(proof, f"{k}: 重复项无相同来源、题名或标识；请复核并用 duplicate_basis 逐对说明")
                    title["crosswalk"] = proof
                title["duplicate_of"] = a[4]
            else:
                ensure(len(a) == 4, f"{k}: 题录排除不应含复筛数据")
        else:
            ensure(len(a) == (7 if code=="V" else 6) and a[4], f"{k}: 缺复筛依据或关联目标")
            full.update(rule=rule, why=a[4])
            if code=="V":
                ensure(a[6] in selected, f"{k} 同研究附属报告需指向主分析行")
                main=rows[a[6]]["meta"]
                for field in ("trial_id","study_id"):
                    if meta.get(field) and main.get(field):
                        ensure(meta[field]==main[field],f"{k} {field} 不同，请核对报告关系")
                full["primary"]=a[6]
                linked.append({"report":k,"primary":a[6],"source_id":meta["source_id"]})
            if a[5]:
                full["evidence"] = quote(a[5], "full" if plan.get("full_required") else "")
            else:
                ensure(code in ("U", "P"), f"{k}: 请给复筛原句")
        screening.append(dict(**meta, title_screen=title, full_screen=full))
        totals[code] += 1
        if code != "I":
            reasons[rule] += 1
            continue
        s = studies[k]
        unit = str(s.get("study",meta.get("trial_id",meta.get("study_id",meta["source_id"]))))
        for field in ("trial_id","study_id","source_id","pmid","doi"):
            x=meta.get(field)
            if not x:continue
            v=str(x).strip().lower()
            if v in ("unknown","none","n/a","na","nr","null","-","未知","未报告"):continue
            if field=="doi": v=re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)","",v)
            ensure((field,v) not in identity,f"{k} 和 {identity.get((field,v))} 共用 {field}，请核对独立性并用 V/D 关联")
            identity[field,v]=k
        ensure(unit and s["facts"] and s["anchors"], f"{k}: 缺独立研究编号、事实或原句")
        ensure(unit not in used.values(), f"{k}: 主分析重复计算同一研究，请合并成一个 study，保留其他报告的贡献")
        used[k] = unit
        ensure(isinstance(s["anchors"], list), f"{k}: anchors 必须为数组")
        anchors = [quote(v, "full" if plan.get("full_required") else "") for v in s["anchors"]]
        check_numbers(k, s["facts"], [full["evidence"]] + anchors)
        evidence.append(dict(key=k, study=unit, source_id=meta["source_id"], facts=s["facts"], anchors=anchors))
        if plan.get("gate"):
            evidence[-1]["contrast"]=contrasts.estimate(k,s.get("contrast"),plan["gate"],[full["evidence"]]+anchors)
        qa = s["qa"]
        ensure(len(qa) == 4 and len(qa[0]) == 3 and set(qa[0]) <= set("LUH") and all(qa[1:]),
               f"{k}: qa=[三个LUH字母,设计依据,测量依据,精度依据]")
        text = " ".join(a["quote"] for a in [full["evidence"]] + anchors)
        complete = r"均纳入|全部纳入|全部完成|无失访|无脱落|均完成|无缺失|未见缺失"
        if re.search(complete, str(qa[2])) and not re.search(complete, text):
            ensure(qa[0][1] != "L", f"{k}: 分配数不等于完成数。未证实完整性请删无依据表述，测量与缺失记 U 或 H")
        g = "sensitivity" if "H" in qa[0] else ("caution" if "U" in qa[0] else "primary")
        grades[k] = g
        quality.append(dict(key=k, study=unit, grade=g, design=qa[0][0]+" "+qa[1],
                            measurement=qa[0][1]+" "+qa[2], precision=qa[0][2]+" "+qa[3],
                            basis=f"screening[{k}].full_screen + evidence[{k}].anchors (按记录键)"))
    covered = set()
    for c in claims:
        yes, no = c["support"], c.get("counter", [])
        ensure(isinstance(yes, list) and isinstance(no, list) and yes and c["text"] and c["limit"],
               "论断需有 text、support 数组、limit")
        ensure(set(yes+no) <= selected and len(yes+no) == len(set(yes+no)), "论断引用未纳入或重复记录")
        covered.update(yes+no)
        c["without_H"] = {side: [r for r in ids if grades[r] != "sensitivity"]
                          for side, ids in [("support", yes), ("counter", no)]}
    ensure(covered == selected, f"综合未涉及纳入记录 {sorted(selected-covered)}")
    ensure(data.get("synthesis") and data.get("uncertainty") and data.get("status"), "写明综合、局限和状态")
    flow = dict(records=len(rows), distinct_source_keys=len({m["meta"]["source_id"] for m in rows.values()}),
                duplicate=totals["D"], title_assessed=len(rows)-totals["D"],
                title_excluded=totals["T"], sought=sum(totals[c] for c in "IFUPV"),
                unavailable=totals["U"], assessed_or_pending=sum(totals[c] for c in "IFPV"),
                companion=totals["V"], linked_reports=linked, full_assessed=sum(totals[c] for c in "IFV"),
                full_excluded=totals["F"], unclear=totals["P"], included=len(selected),
                included_keys=list(used), reasons=dict(reasons),
                included_query_misses=[k for k in used if not rows[k]["matched"]])
    header["orphan_sources"] = orphan
    header["reviewer"] = data.get("reviewer", "Agent（单人，两轮）")
    synthesis=dict(claims=claims, interpretation=data["synthesis"])
    if plan.get("gate"):
        synthesis["strata"]=contrasts.assess(evidence,grades,plan["gate"])
    return dict(case_id=case["case_id"], status=data["status"], protocol={**plan, **header},
                flow=flow, screening=screening, evidence=evidence, quality=quality,
                synthesis=synthesis,
                uncertainty=data["uncertainty"], changes=data.get("changes", []))


def project(result, case):
    """Adapt explicit field names only. Keep evidence in line and avoid duplicate full matrices."""
    spec=case.get("output_contract",{})
    if isinstance(spec,list):
        names=spec; props={}
    elif isinstance(spec,dict):
        props=spec.get("properties",spec.get("fields",spec))
        names=spec.get("required",spec.get("required_fields",props))
    else:return result
    if not isinstance(names,(list,dict)):return result
    names={k if isinstance(k,str) else k.get("name",k.get("field")) for k in names if isinstance(k,(dict,str))}
    def required_type(name):
        spec=props.get(name,{}) if isinstance(props,dict) else {}
        return spec.get("type") if isinstance(spec,dict) else spec
    aliases=dict(research_product="synthesis",review="synthesis",main_result="synthesis",
                 evidence_matrix="evidence",uncertainties="uncertainty",screening_records="screening",
                 quality_assessment="quality",change_log="changes",search_protocol="protocol",
                 change_records="changes",run_status="status")
    if not names.intersection(set(aliases)|{"sources","search_strategy","claims"}):
        return result
    out=result.copy()
    if "search_strategy" in names:out["search_strategy"]=result["protocol"]["search"]
    if "claims" in names:out["claims"]=result["synthesis"]["claims"]
    if "sources" in names:
        out["sources"]=[{k:r[k] for k in ("record_id","source_id","row","source") if k in r}
                        for r in result["screening"]]
    for alias,key in aliases.items():
        if alias not in names:continue
        val=result[key]
        if key=="synthesis" and required_type(alias)=="object" and isinstance(spec,dict) and spec.get("additionalProperties") is False:
            val=val.copy()
            if not {"protocol","search_protocol"}.intersection(names):val["protocol"]=result["protocol"]
            if "flow" not in names:val["flow"]=result["flow"]
        if key=="synthesis" and required_type(alias) in ("string","str"):
            val=val["interpretation"]
            if "claims" not in names:
                out["claims"]=result["synthesis"]["claims"]
        if alias=="evidence_matrix" and "screening" not in names and "screening_records" not in names:
            evidence={r["key"]:r for r in result["evidence"]}
            quality={r["key"]:r for r in result["quality"]}
            val=[]
            for row in result["screening"]:
                k=row.get("key",row["record_id"])
                item=dict(row)
                if k in evidence:
                    item["study_result"]=evidence[k]
                    if "quality" not in names and "quality_assessment" not in names:
                        item["quality"]=quality[k]
                val.append(item)
            out.pop("screening",None)
            if "quality" not in names:out.pop("quality",None)
        if key not in names:out.pop(key,None)
        out[alias]=val
    if isinstance(spec,dict) and spec.get("additionalProperties") is False and isinstance(props,dict):
        return {k:v for k,v in out.items() if k in props or k=="case_id"}
    return out


def contract_errors(result, case):
    """Lightweight shape/type check. Human-readable constraints still need review."""
    errors = []
    if result.get("case_id") != case["case_id"]:
        errors.append("case_id changed")
    types = {"string": str, "str": str, "object": dict, "dict": dict, "array": list,
             "list": list, "integer": int, "boolean": bool, "number": (float, int), "null": type(None)}

    def check(x, spec, path):
        if isinstance(spec, list):
            spec = {"required": [s if isinstance(s, str) else s.get("name", s.get("field"))
                                 for s in spec if isinstance(s, (dict, str))]}
        if isinstance(spec, str):
            spec = {"type": spec.lower().strip()}
        if not isinstance(spec, dict):
            return
        t = spec.get("type")
        if isinstance(t, str) and t in types:
            if not isinstance(x, types[t]) or (type(x) is bool and t in ("number", "integer")):
                errors.append(f"{path} 需要 {t}")
                return
        if "enum" in spec and x not in spec["enum"]:
            errors.append(path+" 枚举不符")
        if isinstance(x, list) and "items" in spec:
            for i, y in enumerate(x):
                check(y, spec["items"], path+"/"+str(i))
        if not isinstance(x, dict):
            return
        props = spec.get("properties", spec.get("fields", {}))
        names = spec.get("required", spec.get("required_fields"))
        if isinstance(props, list):
            names = props if names is None else names
            props = {p["name"]: p for p in props if isinstance(p, dict) and "name" in p}
        if path == "$" and not props and names is None and "type" not in spec:
            props = spec
        if not isinstance(props, dict):
            props = {}
        if names is None:
            names = list(props) if path == "$" else []
        if isinstance(names, (list, dict)):
            for name in names:
                k = name.get("name", name.get("field")) if isinstance(name, dict) else name
                if k and k not in x:
                    errors.append(f"缺 {path}/{k}")
        for k in props.keys() & x.keys():
            check(x[k], props[k], path+"/"+k)
        if spec.get("additionalProperties") is False and set(x)-set(props):
            errors.append(path+" 多余 "+str(sorted(set(x)-set(props))))
    check(result, case.get("output_contract", {}), "$")
    return errors


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("brief", "lock", "build", "check","start","full"))
    parser.add_argument("--records")
    parser.add_argument("--sources")
    parser.add_argument("--full-required",action="store_true")
    parser.add_argument("--gate",nargs=5,metavar=("SIDE","UNIT","LOWER","NEED","DESIGN"))
    parser.add_argument("input", type=Path)
    parser.add_argument("work", nargs="?", type=Path, default=Path("work"))
    parser.add_argument("output", nargs="?", type=Path, default=Path("output"))
    args = parser.parse_args()
    root, work, out = [p.resolve() for p in (args.input, args.work, args.output)]
    ensure(len({root, work, out}) == 3 and root not in work.parents and root not in out.parents,
           "输入、工作与交付目录须隔离")
    case = document(root, "case.json")
    if args.stage == "brief":
        brief(root, case)
        return
    if args.stage == "check":
        final = read(out/"result.json")
        issues = contract_errors(final, case)
        ensure(not issues, compact(issues[:24]))
        print("case_id 和识别到的契约结构通过。另核语义、数量、单位、附件与引文归属。")
        return
    if args.stage=="start":
        if not phase.setup(root,work,case,args):
            brief(root,case)
            print("仅显示任务约束。先写 work/plan.json 并重跑 start，未展示题录。")
            return
    if args.stage=="full":
        ensure((work/"pre.json").is_file(),"先执行 start")
    staged=(work/"pre.json").exists() or args.stage=="start"
    if args.stage == "build":
        ensure((work/"lock.json").is_file(), "先执行 lock")
    plan, rows, header, hints, orphan = freeze(root, work, case, staged)
    if args.stage=="start":
        phase.publish_titles(root,work,out,case,rows,header,plan,hints)
        return
    if args.stage=="full":
        phase.first_pass(work,root,rows,plan,header,True)
        return
    if args.stage == "lock":
        ensure(not staged,"分阶段模式用 start / full")
        write(work/"index.json", dict(rows=rows, hints=hints, orphan=orphan, **header))
        print(len(rows), "条；仅为查重提示，务必核对")
        print(compact(dict(keys=list(rows)[:60], hints=hints, orphan=orphan, **header))[:3600])
        return
    data = read(work/"picks.json")
    if staged:
        decisions=phase.first_pass(work,root,rows,plan,header)
        data=phase.expand(rows,decisions,data)
    result = compile_review(data, root, case, plan, rows, header, orphan)
    write(work/"review.json", result)
    if "map" in data:
        result = {"case_id": case["case_id"], **{key: at(result, ptr) for key, ptr in data["map"].items()}}
    elif not data.get("extra"):
        result=project(result,case)
    ensure(not result.keys() & data.get("extra", {}).keys(), "extra 不可覆盖已生成字段，改用 map 指定子集")
    result.update(data.get("extra", {}))
    issues = contract_errors(result, case)
    if issues:
        print("已保存 work/review.json。按原契约映射后再 check。")
        raise ValueError(compact(issues[:20]))
    write(out/"result.json", result)
    final=read(out/"result.json")
    ensure(final==result,"保存回读不一致")
    detail=read(work/"review.json")
    print("已写入并回读 result.json", compact(detail["flow"])[:1600])
    if "strata" in detail["synthesis"]:
        print("分层复算",compact(detail["synthesis"]["strata"])[:2300])


if __name__ == "__main__":
    try:
        run()
    except (KeyError, IndexError, AttributeError, TypeError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print(type(exc).__name__, str(exc), file=sys.stderr)
        raise SystemExit(2)
