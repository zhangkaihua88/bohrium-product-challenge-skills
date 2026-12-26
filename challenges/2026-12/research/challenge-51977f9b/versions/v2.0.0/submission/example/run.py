"""Run the synthetic example or test that an invented CI is rejected. No network."""
from pathlib import Path
import argparse
import json
import shutil
import subprocess
import sys

def run():
    parser=argparse.ArgumentParser()
    parser.add_argument("destination",type=Path)
    parser.add_argument("--negative",action="store_true")
    args=parser.parse_args()
    src=Path(__file__).resolve().parent
    w=args.destination/"work"
    out=args.destination/"output"
    if w.exists() or out.exists():
        raise SystemExit("示例请使用未占用的新目录，已有结果保留")
    w.mkdir(parents=True)
    def step(command,fail=False):
        p=subprocess.run([sys.executable,"-B","-X","utf8",str(src.parent/"review.py"),command,
                          str(src/"input"),str(w),str(out)],capture_output=True)
        message=p.stderr.decode()
        if fail:
            if p.returncode!=2 or "95% CI" not in message:
                raise SystemExit(f"错误区间未按预期拒绝 {message}")
            print("反例被拒绝",message.strip())
        elif p.returncode:raise SystemExit(message)
    for name,stage in (("plan","start"),("round1","full"),("picks","build")):
        shutil.copy(src/(name+".json"),w)
        step(stage)
    step("check")
    result=out/"result.json"
    old=result.read_bytes()
    d=json.loads(old)
    assert d["flow"]["included_keys"]==["p1"] and d["flow"]["duplicate"]==1
    print(json.dumps(dict(example=d["case_id"],flow=d["flow"],contrast=d["evidence"][0]["contrast"],
                          synthesis=d["synthesis"],file=str(result)),ensure_ascii=False))
    if args.negative:
        original=(w/"picks.json").read_bytes()
        invalid=json.loads(original)
        invalid["studies"]["p1"]["contrast"][4:7]=["CI95",0,2]
        (w/"picks.json").write_text(json.dumps(invalid,ensure_ascii=False),"utf8")
        try:
            step("build",True)
            assert result.read_bytes()==old
            print("上次有效结果未被覆盖")
        finally:
            (w/"picks.json").write_bytes(original)
if __name__=="__main__":
    run()
