"""Offline regression checks, including an independent tick-by-tick reference."""
from copy import deepcopy
from pathlib import Path
from random import Random
import tempfile
import example
from plan import finish, revision_changes,review_notes, compare, Trial, search, grid, free, units, num, read, replay, verify, cite

def test():
    if not __debug__:
        raise RuntimeError("do not disable Python assertions")
    rand=Random(72)
    for _ in range(500):
        def span():
            a=rand.randrange(30)
            return (a,rand.randrange(a+1,31))
        opened=[span() for i in range(3)]
        busy=[(*span(),rand.randint(1,2)) for i in range(4)]
        cap,need=rand.randint(1,4),rand.randint(1,3)
        expected={x for x in range(30) if any(a<=x<b for a,b in opened)
                  and need+sum(v for a,b,v in busy if a<=x<b)<=cap}
        available=free(opened,busy,cap,need)
        assert expected=={x for a,b in available for x in range(a,b)}
        assert all(a[1]<b[0] for a,b in zip(available,available[1:]))
    assert units("10",5)==2 and units("10.01",5)==3
    assert units("10000000000000000000000000000.01",1)==10**28+1
    w={"desk":[(0,20)],"cpu":[(0,30)]}
    b={"desk":[(4,7)],"cpu":[(0,8)]}
    cap={"cpu":2}
    t=Trial("6.10",w,b,cap)
    t.fee("fixed",1,"0.10")
    t.fee("packs",7,"3.00",4)
    assert t.slot("cal",4,{"desk":1,"cpu":1},start=0)==4
    assert t.slot("job",6,{"desk":1,"cpu":2},earliest=4,latest=14)==14
    r=t.result()
    assert not replay(r,w,b,cap) and r["margin"]==0
    forged=deepcopy(r)
    forged["items"]["packs"]["cost"]="5.99"
    forged["schedule"]["job"].update(start=7,end=13)
    problems=replay(forged,w,b,cap)
    assert "charge:packs" in problems and "capacity:cpu[7,8)" in problems
    t.check("stock",None)
    assert t.result()["status"]=="unknown"
    t.slot("collision",2,"desk",start=3)
    assert t.result()["violations"]==["slot:collision"]
    u=Trial(None,{"desk":None})
    u.fee("missing",5,None)
    u.slot("inspect",3,"desk")
    assert u.result()["status"]=="unknown" and u.result()["total"] is None
    u.slot("late",5,"desk",start=3,latest=6)
    assert u.result()["status"]=="infeasible"
    f=Trial("1.00",{"desk":[]})
    f.fee("one",1,"1.01")
    f.slot("full",5,"desk")
    assert f.result()["violations"]==["slot:full","budget"]
    s=search(grid(k=[1,2]),lambda x:f,lambda x,r:0,limit=1)
    assert s["truncated"] and s["best"] is None
    Path("work").mkdir(exist_ok=True)
    def edge_trial(x):
        tr=Trial("9",{"R":[(0,5)]})
        tr.fee("cost",1,x["cost"])
        tr.slot("print",x["duration"],"R")
        return tr
    items=grid(cost=[11,10,9],duration=[4,5,6,7])
    edges=search(items,edge_trial,lambda x,r:r["total"])
    assert edges["top_count"]==2 and edges["fits"]==2
    assert edges["single_violation_edges"]["budget"]["gap"]==1
    assert edges["single_violation_edges"]["slot:print"]["gap"]==1
    notes=review_notes(dict(changes={"fields":{"begin":[15,10]}},terms="可结转",metric="变化率"))
    assert len(notes)==3 and "-5" in notes[0]
    rows=compare(example.case["plans"],example.run)
    assert rows[1]["before"]["status"]=="fits" and rows[1]["after"]["status"]=="infeasible"
    assert rows[1]["common"]["total"]==10
    with tempfile.TemporaryDirectory(dir="work") as folder:
        dst=Path(folder)
        example.main(dst)
        data=read(dst/"result.json")
        sweep=data["revision"]
        assert (sweep["checked"],sweep["fits"])==(12,2)
        assert sweep["best"]["params"]=={"n":4,"dpi":300}
        assert num(sweep["best"]["audit"]["total"])==10
        assert [x["before"]["status"] for x in data["audit"]]==["infeasible","fits","infeasible"]
        assert all(x["after"]["status"]=="infeasible" for x in data["audit"])
        from unittest.mock import patch
        with patch.dict(example.terms,cap="1"):
            example.main(dst)
            assert read(dst/"result.json")["status"]=="no_fit"
        with patch.dict(example.terms,price_per_print=None):
            example.main(dst)
            assert read(dst/"result.json")["status"]=="unknown"
        data.pop("risk")
        assert "absent or empty: risk" in verify(data,example.case)
        before=(dst/"result.json").read_bytes()
        assert finish(data,dst,example.case)
        assert (dst/"result.json").read_bytes()==before
        try:
            cite("example.json","absent claim",root=example.ROOT)
        except ValueError:
            pass
        else:
            raise AssertionError("unverified claim")
    move=revision_changes({"id":"one","start":18},{"start":13})
    assert move["time_changes"]["start"]["direction"]=="提前"
    assert move["time_changes"]["start"]["delta"]==-5
    assert r["items"]["packs"]["unused"]==1 and r["items"]["packs"]["surplus_policy"].startswith("待确认")
    assert "stock" not in r["checks"] and "collision" not in r["schedule"]
    dep=Trial(1,w)
    dep.fee("fixed",1,1)
    dep.slot("setup",2,"cpu")
    dep.slot("readout",2,"desk",after="setup")
    stale=dep.result()
    stale["schedule"]["setup"].update(start=3,end=5)
    assert "precedence:readout" in replay(stale,w)
    schema={"case_id":"sample","output_contract":{"type":"object","required":["rows"],
        "properties":{"rows":{"type":"array","minItems":1,"items":{"type":"object",
        "required":["fee"],"properties":{"fee":{"type":"number","minimum":0}}}}}}}
    assert verify({"case_id":"sample","rows":[{"fee":-1}]},schema)
    assert verify({"case_id":"sample","rows":[{}]},schema)
    assert not verify({"case_id":"sample","rows":[{"fee":0}]},schema)
    with tempfile.TemporaryDirectory(dir="work") as folder:
        dst=Path(folder)
        (dst/"source.txt").write_text("Total 31.2 mm.\nScale −1.2 mm.\nSelected 1.2 mm.",encoding="utf8")
        proof=cite("source.txt","1.2 mm",root=dst)
        assert proof["lines"]==[3,3] and proof["occurrences"]==1
    from paired import sequence, paired
    t=Trial(9,{"prepare":[[0,20]],"machine":[[8,30]]})
    t.fee("run",1,1)
    assert sequence(t,[("prep",2,"prepare"),("render",7,"machine")])==15
    assert t.tasks["prep"]["start"]==6 and not replay(t.result(),t.windows)
    shape={"n":2,"r":2,"start":0}
    c=dict(case_id="tiles",goal="新渲染器能否提高吞吐量 5%？",
           candidates=[dict(id="a",**shape)],domains=dict(n=[2],r=[2],start=[0,8]),
           dry_runs=[dict(id="synthetic",ref=1,A=[[10,10],[20,20]],B=[[10,12],[20,20]])])
    result=paired(c,machine="node",window=[(0,30)],busy=[],extra=[(0,8)],setup=1,each=2,
                  cap=50,fixed=5,rate=2,pack=(3,1),band=(1,2),threshold=5,lower=False,
                  metric="吞吐量",sources=["synthetic"])
    assert result["revision"]["start_end"]==[8,27]
    assert result["validation"]["dry_runs"][0]["status"]=="met"
    assert result["validation"]["dry_runs"][0]["effect_pct"]==5
    assert len(result["protocol"]["rows"])==10
    print("PASS continuous hand-off, paired order and threshold equality")
    from allocation import parallel
    opts=dict(windows={"red":[(0,16)],"blue":[(0,16)]},busy={},
              extra={"red":[(8,16)],"blue":[(0,8)]},
              setup=2,each=1,block=4,charge=2,per_input=1,cap=50,minutes=20)
    plan=dict(id="example",n=4,r=1,p=1,start=0)
    schedule=parallel([plan],dict(n=[4],r=[1],p=[1,2],start=[0,8]),**opts)
    assert schedule["versions"][0]["before"]["state"]=="fits"
    assert schedule["versions"][0]["after"]["state"]=="infeasible"
    assert schedule["decision"]["params"] is None
    opts.update(extra={"red":[(10,16)],"blue":[(0,4)]})
    choices=parallel([plan],dict(n=[4],r=[1],p=[1,2],start=[0,4,8]),**opts)
    assert choices["validation"]["replayed"] and choices["decision"]["nodes"]==["red"]
    assert choices["decision"]["cost"]==10 and choices["decision"]["node_minutes"]==10
    two=dict(plan,p=2,start=4)
    alt=parallel([two],dict(n=[4],r=[1],p=[2],start=[4]),**opts)
    import json
    from allocation import assignment,eligible
    single=assignment(two,dict(n=[4],r=[1],p=[2],start=[4]),(2,1,4,1.35,0.5,7.40,20,0,0),
                      eligible(opts["windows"],opts["extra"]))
    assert json.loads(json.dumps(single))["cost"]==7.4 and single["state"]=="fits"
    assert json.loads(json.dumps(alt))==alt
    unknown=parallel([two],dict(n=[4],r=[1],p=[2],start=[4]),**dict(opts,charge=None))
    assert json.loads(json.dumps(unknown))["status"]=="unknown"
    assert alt["decision"]["cost"]==12 and alt["decision"]["billed_blocks"]==4
    assert alt["decision"]["node_minutes"]==12
    from paired import evaluate
    assert evaluate(dict(id="bad",A=[5],B=[3],timeouts=["U"]),1,1,None,10)["status"]=="invalid"
    assert evaluate(dict(id="bad",A=[5],B=[3],threads=[4,4]),1,1,None,10,
                    config={"threads":[2,2]})["status"]=="invalid"
    print("PASS continuous host identity, per-machine billing and log gates")
    from billing import problems as price_problems
    sample=dict(id="balance",n=3,r=1,p=2,start=2)
    quote=parallel([sample],dict(n=[3],r=[1],p=[2],start=[2]),windows={"x":[(0,16)],"y":[(0,16)]},
        busy={},extra={},setup=1,each=1,block=3,charge=2.25,per_input=0.25,per_test=0.35,
        fixed=1.20,cap=13.05,minutes=10)
    assert quote["decision"]["cost"]==13.05 and not price_problems(quote)
    assert not price_problems(result)
    for message in ("每台 13.05 元","每次运行费 13.05 元","整批合计 4.50 元"):
        quote["decision"]["selection_reason"]=message
        assert price_problems(quote)
    quote["decision"]["selection_reason"]="每台 4.50 元，每次运行费 0.35 元，整批合计 13.05 元。"
    assert not price_problems(quote)
    print("PASS scope checks and a mixed-rate charge",quote["decision"]["recommendation"])
    print("PASS 500 calendars, fees, shared slots, tampering, unknowns, infeasibility, truncation, time shifts, unknown pack balance, prior output protection, schema and signed source")

if __name__=="__main__":
    test()
