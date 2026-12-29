"""Execute only the two fixed local counting implementations. No input code or subprocesses."""
from pathlib import Path
from random import Random
from time import perf_counter_ns
from threading import active_count
import platform,sys
from plan import save
from paired import orders,replay_file

def count_python(xs):
    return sum(value==7 for value in xs)

def count_native(xs):
    return xs.count(7)

def demo(path):
    path.mkdir(parents=True,exist_ok=True)
    seeds=[17,29,41,53]
    ids=["set-"+str(seed) for seed in seeds]
    # Pre-register before generating the four held-out arrays. start/each denote order ticks only.
    lock=dict(case_id="synthetic-count",arms=["A","B"],metric="ns per call",machine="local",
              implementations=["Python generator sum","list.count"],n=len(ids),r=3,threshold=10,lower=True,
              ids=ids,groups=seeds,band=None,config={"threads":[1,1]},start=0,setup=0,each=1,
              calls=12,clock="perf_counter_ns",limit_seconds=2)
    save(path/"lock.json",lock)
    byid={}
    for name,seed in zip(ids,seeds):
        rng=Random(seed)
        byid[name]=[rng.randrange(32) for _ in range(2048)]
    functions={"A":count_python,"B":count_native}
    row=dict(id="local",case_id=lock["case_id"],ids=ids,arms=lock["arms"],machine="local",metric=lock["metric"],
             A=[[] for _ in ids],B=[[] for _ in ids],threads=[active_count(),active_count()],
             correct=True,errors=[],timeouts=[],python=platform.python_version())
    started=perf_counter_ns()
    for f in functions.values():
        if f([7,7,1])!=2:
            row["correct"]=False
    events=[]
    for arm,unit,rep,_,_ in orders(lock):
        idx=ids.index(unit)
        arr=byid[unit]
        f=functions[arm]
        row["threads"][int(arm=="B")]=max(row["threads"][int(arm=="B")],active_count())
        begin=perf_counter_ns()
        for _ in range(lock["calls"]):
            got=f(arr)
        stop=perf_counter_ns()
        if stop-started>lock["limit_seconds"]*10**9:
            row["timeouts"].append([arm,unit,rep])
            break
        if got!=len([v for v in arr if v==7]) or stop<=begin:
            row["correct"]=False
            break
        row[arm][idx].append((stop-begin)/lock["calls"])
        events.append([arm,unit,rep,begin-started,stop-started,got])
    row["events"]=events
    row["elapsed_ns"]=perf_counter_ns()-started
    save(path/"measurements.json",row)
    report=replay_file(path/"lock.json",path/"measurements.json",path/"replay.json")
    print("local synthetic data",len(events),"timings",row["elapsed_ns"],"ns",report)
    return report

if __name__=="__main__":
    demo(Path(sys.argv[1]) if len(sys.argv)>1 else Path("work/measure"))
