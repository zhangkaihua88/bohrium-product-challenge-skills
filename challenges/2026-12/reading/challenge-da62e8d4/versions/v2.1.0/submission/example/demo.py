"""Illustrative synthetic run only. Never use these paths or fields for a new case."""
from pathlib import Path
from datetime import datetime, timezone
import sys

base = Path(__file__).resolve().parent
sys.path.insert(0,str(base.parent))
from caseio import inventory, load, put, require, check, hashfile
from pair import run,verify

def main():
    out = Path(sys.argv[1]).resolve()
    require(not out.exists(),"choose a fresh example directory")
    root,plan = base/"input",base/"plan.json"
    evidence = out/"output"/"evidence"
    put(out/"work"/"index.json",inventory(root))
    run(root,plan,evidence,out/"work"/"pair",45,180)
    audit = verify(root,evidence,out/"work"/"repeat")
    obs = load(evidence/"observations.json")
    spec = load(evidence/"protocol"/"plan.json")
    receipts = {n:load(evidence/"runs"/n/"receipt.json") for n in spec["runs"]}
    details = {n:{"status":r["status"],"code":r["entry"],"entry_sha256":r.get("entry_sha256"),
                  "raw":f"evidence/runs/{n}/stdout.txt","log":f"evidence/runs/{n}/receipt.json",
                  "values":obs.get(n)} for n,r in receipts.items()}
    table = {r["id"]:r for r in audit["comparisons"]}
    report = []
    for name in ("A","B"):
        primary,control = table[name+"_S"],table[name+"0_S"]
        if primary["pass"] is None or control["pass"] is None:
            report.append({"method":name,"evidence":"见各自 receipt 及 stderr","finding":"证据不足，检查依赖和输出。"})
            continue
        effect = primary["observed"]-control["observed"]
        finding = f"仅改变平移量，S 改变 {effect:+g}，与精确参考之差从 {control['delta']:+g} 变为 {primary['delta']:+g}。"
        if name=="B" and not primary["pass"] and control["pass"] and table["A_S"]["pass"]:
            finding += "B 在大偏置下先求二次矩再减近等大数，观察与浮点消减一致。可用更高精度复核，不能归因于作者运行环境。"
        report.append({"method":name,"finding":finding,"evidence":[name+"_S",name+"0_S","code"+name]})
    result = {"case_id":spec["case_id"],"status":audit["execution"],"scope":spec["scope"],
              "sources":load(evidence/"protocol"/"sources.json"),"parameters":spec["parameters"],
              "environment":"evidence/environment.json","runs":details,"checks":audit["comparisons"],
              "uncertainty":spec["gaps"],"attribution":report,"changes":[{"time":datetime.now(timezone.utc).isoformat(),
              "event":"事前冻结并独立重算，仅在两个控制组将偏置归零。","lock":audit["lock_sha256"]}],
              "verdict":{"numeric_failures":audit["failed_checks"],"unresolved":audit["unadjudicated"],
                         "scope":"仅教学合成输入及本次实现，可复查差异。无法判定原实验可复现性。"}}
    put(out/"work"/"draft.json",result)
    checked = check(load(root/"case.json"),result,source_root=root)
    final = out/"output"/"result.json"
    put(final,result)
    require(load(final)==result,"JSON roundtrip")
    print(result["verdict"],checked,hashfile(final))

if __name__=="__main__":
    main()
