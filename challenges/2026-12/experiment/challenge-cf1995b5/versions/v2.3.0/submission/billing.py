"""Build selected-plan summaries from the bill. Check explicit CNY claims, never infer a price from a cap."""
from decimal import Decimal, InvalidOperation
import re


def amount(x):
    if x is None or isinstance(x,bool):
        return None
    try:
        value=Decimal(str(x))
        return value if value.is_finite() else None
    except (InvalidOperation,ValueError):
        return None


def money(x):
    text=format(amount(x),"f")
    whole,_,fraction=text.partition(".")
    return whole+"."+fraction.rstrip("0").ljust(2,"0")


def mapping(x):
    return x if isinstance(x,dict) else {}


def accounts(record):
    """Selected plan only. Tool reports and common explicit per-node/per-run breakdowns."""
    decision=mapping(record.get("decision"))
    revision=mapping(record.get("revision"))
    fees=mapping(decision.get("fees"))
    params=mapping(decision.get("params") or decision.get("selected_params"))
    pricing=mapping(mapping(record.get("protocol")).get("pricing") or decision.get("pricing") or record.get("pricing"))
    per_node=mapping(pricing.get("per_node"))
    all_nodes=mapping(pricing.get("all_nodes"))
    basis=mapping(mapping(record.get("validation")).get("basis"))
    terms=mapping(basis.get("prices"))
    charges=mapping(revision.get("charges"))
    item=mapping(charges.get("runs"))
    def first(*values):
        return next((v for v in map(amount,values) if v is not None),None)
    count=first(params.get("p"),pricing.get("node_count"))
    blocks=first(decision.get("billed_blocks"),all_nodes.get("billed_blocks"))
    rate=first(terms.get("charge"),pricing.get("charge_per_node_block_yuan"))
    subtotal=first(fees.get("node"),all_nodes.get("booking_yuan"))
    per_host=first(per_node.get("booking_yuan"))
    if count and count>0 and subtotal is not None:
        per_host=subtotal/count
    fixed=first(fees.get("fixed"),mapping(charges.get("batch")).get("cost"),pricing.get("batch_fee_yuan"))
    trial_price=first(item.get("rate"),pricing.get("per_run_yuan"),pricing.get("per_test_yuan"),terms.get("per_test"))
    total=first(decision.get("cost"),revision.get("cost"),pricing.get("total_yuan"))
    return dict(total=total,host=per_host,hosts=subtotal,run=trial_price,block=rate,
                runs=first(item.get("cost"),fees.get("tests"),pricing.get("runs_total_yuan")),
                tests=first(item.get("qty"),pricing.get("run_count")),
                text=first(terms.get("per_input"),pricing.get("per_text_fee_yuan")),
                count=count,blocks=blocks,fixed=fixed,stated_host=first(per_node.get("booking_yuan")))


def recommendation(record,unit="元"):
    """Single source for amounts used in the final narrative. Unknown charges are not zero."""
    d=mapping(record.get("decision") or record.get("revision"))
    if d.get("cost") is None:
        return ""
    facts=accounts(record)
    def fmt(x):
        return money(x)+unit
    parts=[]
    if d.get("params"):
        x=d["params"]
        parts.append(f'建议在 {", ".join(d["nodes"])} 按 [{d["interval"][0]},{d["interval"][1]}) 运行，覆盖 {x["n"]} 份输入，每个版本各 {x["r"]} 次')
        if facts["host"] is not None:
            parts.append(f'每台机时费 {fmt(facts["host"])}，{x["p"]} 台机时费小计 {fmt(facts["hosts"])}')
        if d["fees"].get("tests") and facts["run"] is not None:
            tests=2*x["n"]*x["r"]
            parts.append(f'每次运行费 {fmt(facts["run"])}，{tests} 次测试费小计 {fmt(d["fees"]["tests"])}')
        for name,key in (("批次固定费","fixed"),("输入费小计","inputs")):
            if d["fees"].get(key):
                parts.append(name+" "+fmt(d["fees"][key]))
    elif d.get("charges"):
        x=d["best"]["params"]
        parts.append(f'建议从第 {d["start_end"][0]} 分钟开始，覆盖 {x["n"]} 份输入，每个版本各 {x["r"]} 次')
        if facts["run"] is not None:
            parts.append(f'每次运行费 {fmt(facts["run"])}，{facts["tests"]} 次测试费小计 {fmt(facts["runs"])}')
        for key,label in (("batch","批次固定费"),("packs","整包费"),("clock","机时费")):
            if key in d["charges"]:
                parts.append(label+" "+fmt(d["charges"][key]["cost"]))
    parts.append("整批合计 "+fmt(facts["total"]))
    return "。".join(parts)+"。"


# Deliberately narrow: an affirmative numeric amount and monetary unit are required.
_LABEL=re.compile(r"(?P<hosts>(?:全部节点|各台|机时费|节点费|节点预订费)(?:小计|合计))"
                  r"|(?P<runs>(?:测试费|运行费|测次费)(?:小计|合计))"
                  r"|(?P<block>每(?:个)?计费块|每块单价)"
                  r"|(?P<fixed>批次固定费|每批固定费)"
                  r"|(?P<host>每台(?:节点|主机|机器)?(?:的)?(?:机时费|预订费|租金|费用|收费|成本|单价|总价|计费|费)?)"
                  r"|(?P<run>每次(?:测试|运行|调用|测量)?(?:的)?(?:收费|费用|成本|单价|计费|费)?)"
                  r"|(?P<text>每份(?:输入|文本|文件)(?:的)?(?:费用|单价|收费|费)?)"
                  r"|(?P<total>(?:整批|全批|本批|本方案|本次)(?:费用|成本|总价)?(?:合计|共计|总计|应付|总价|总额)|整批总价|整批总额|整批|全批|总价|应付总额)")
_PRICE=re.compile(r"\s*(?:为|是|收取|收|计|共|:|：|=)?\s*(?:人民币|[¥￥])?\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*元")
_EXEMPT=re.compile(r"(?:不是|并非|不能按|不应写成|非|若|假设|例如|错误示例|禁用)\s*$")


def problems(result):
    if not isinstance(result,dict):
        return []
    decision=mapping(result.get("decision"))
    revision=mapping(result.get("revision"))
    if (decision or revision).get("currency","元") not in ("元","CNY","人民币"):
        return []
    facts=accounts(result)
    faults=[]
    def issue(path,topic,actual,expected):
        if expected is not None and actual is not None and actual!=expected:
            faults.append(f"price_scope {path} {topic} 写为 {money(actual)} 元，账本为 {money(expected)} 元")
    fees=mapping(decision.get("fees"))
    if set(fees)=={"fixed","node","inputs","tests"} and all(amount(v) is not None for v in fees.values()):
        issue("/decision/cost","整批总价",facts["total"],sum(amount(v) for v in fees.values()))
        params=mapping(decision.get("params"))
        n,r=amount(params.get("n")),amount(params.get("r"))
        if n is not None and r is not None and facts["run"] is not None:
            issue("/decision/fees/tests","逐次费用小计",facts["runs"],2*n*r*facts["run"])
    charges=mapping(revision.get("charges"))
    if charges and all(amount(mapping(v).get("cost")) is not None for v in charges.values()):
        issue("/revision/cost","整批总价",facts["total"],sum(amount(v["cost"]) for v in charges.values()))
    if facts["blocks"] is not None and facts["block"] is not None:
        issue("/pricing","全部节点机时费",facts["hosts"],facts["blocks"]*facts["block"])
    issue("/pricing","每台机时费",facts["stated_host"],facts["host"])
    if facts["tests"] is not None and facts["run"] is not None:
        issue("/pricing","测试费小计",facts["runs"],facts["tests"]*facts["run"])
    for path,d in (("decision",decision),("revision",revision),("",result)):
        for field in ("selection_reason","recommendation","reason","summary","rationale","pricing_note","结论","推荐理由","费用说明"):
            s=d.get(field)
            if not isinstance(s,str):
                continue
            for match in _LABEL.finditer(s):
                a=_PRICE.match(s,match.end())
                if not a or _EXEMPT.search(s[:match.start()]):
                    continue
                # Do not compare a quoted alternative, conditional, limit, rate or formula as a batch amount.
                prefix=re.split(r"[。；;\n]",s[:match.start()])[-1]
                if re.search(r"备选|原方案|旧方案|若|假设|例如|示例|不应|并非|不是|上限|限额",prefix):
                    continue
                if re.match(r"\s*(?:[/／×*]|每|以内|以下|以上|上限|封顶|的预算)",s[a.end():]):
                    continue
                issue("/"+"/".join(filter(None,(path,field))),match.group(),amount(a[1].replace(",","")),facts.get(match.lastgroup))
    return list(dict.fromkeys(faults))
