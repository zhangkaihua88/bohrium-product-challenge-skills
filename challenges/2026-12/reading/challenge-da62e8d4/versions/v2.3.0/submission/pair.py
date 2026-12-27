"""Execute two reviewed Python methods under a predeclared numerical protocol."""
import argparse
from datetime import datetime, timezone
import importlib.metadata as dist
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import time

from caseio import anchors, files, hashfile, inside, load, manifest, put, require, unique
from metrics import compare, validate, conclusions

SETTINGS = {"PYTHONHASHSEED","OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS",
            "NUMEXPR_NUM_THREADS","VECLIB_MAXIMUM_THREADS","BLIS_NUM_THREADS"}
PASS = SETTINGS | {"PATH","SystemRoot","SYSTEMROOT","WINDIR","ComSpec","PATHEXT","LD_LIBRARY_PATH",
                    "LANG","LC_ALL","CONDA_PREFIX","VIRTUAL_ENV","CUDA_VISIBLE_DEVICES","CUDA_HOME",
                    "DYLD_LIBRARY_PATH","PYTHONUSERBASE","APPDATA","LOCALAPPDATA"}

def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")

def child_env(spec, tmp):
    tmp.mkdir(exist_ok=True)
    e = {k:v for k,v in os.environ.items() if k in PASS}
    e.update(spec.get("settings", {}))
    e.update({k:str(tmp) for k in ("TMP","TEMP","TMPDIR","MPLCONFIGDIR","HOME","USERPROFILE",
                                    "XDG_CACHE_HOME")})
    e.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", MPLBACKEND="Agg")
    return e

def snapshot(spec, tmp):
    packages = {}
    for pkg in dict.fromkeys(["numpy","scipy","pandas","scikit-learn","matplotlib","torch", *spec.get("dependencies",[]) ]):
        try:
            packages[pkg] = dist.version(pkg)
        except dist.PackageNotFoundError:
            packages[pkg] = None
    env = child_env(spec,tmp)
    cpu = platform.processor()
    if Path("/proc/cpuinfo").is_file():
        for ln in Path("/proc/cpuinfo").read_text(errors="replace").splitlines():
            if ln.startswith("model name"):
                cpu = ln.partition(":")[2].strip()
                break
    info = {"measured_at":now(),"python":sys.version,"executable":sys.executable,
            "python_implementation":platform.python_implementation(),"os":platform.platform(),
            "machine":platform.machine(),"cpu":cpu or None,"cpus":os.cpu_count(),
            "cpu_affinity_count":len(os.sched_getaffinity(0)) if hasattr(os,"sched_getaffinity") else None,
            "byte_order":sys.byteorder,"float_eps":sys.float_info.epsilon,"packages_installed":packages,
            "child_settings":{k:env.get(k) for k in sorted(SETTINGS|{"MPLBACKEND"})},
            "driver_and_gpu":None,"package_note":"Distribution metadata only. Probe shares interpreter and filtered child settings, not a record of imports inside candidate."}
    gpu = shutil.which("nvidia-smi")
    if gpu:
        try:
            p = subprocess.run([gpu,"--query-gpu=name,driver_version","--format=csv,noheader"],cwd=tmp,
                               env=env,capture_output=True,timeout=5)
            if p.returncode==0:
                info["driver_and_gpu"] = p.stdout.decode("utf8","replace").strip().splitlines()
        except Exception as e:
            info["gpu_probe_error"] = str(e)
    if packages.get("numpy"):
        try:
            cmd = [sys.executable,"-B","-X","utf8","-c",
                   "import numpy as n; print(n.__version__); print(n.dtype(float)); n.show_config()"]
            res = subprocess.run(cmd,cwd=tmp,env=env,capture_output=True,timeout=10)
            info["numpy_probe"] = {"exit":res.returncode,"stdout":res.stdout.decode("utf8","replace")[:12000],
                                   "stderr":res.stderr.decode("utf8","replace")[:1000]}
        except Exception as e:
            info["numpy_probe_error"] = str(e)
    return info

def check_plan(spec, root):
    case = load(root/"case.json")
    require(spec.get("case_id") is not None and spec.get("case_id") == case.get("case_id"), "case_id mismatch")
    for k in ("scope","seed","sources","runs","parameters"):
        require(spec.get(k) is not None and spec[k] != "" and spec[k] != [] and spec[k] != {},f"missing {k}")
    require(isinstance(spec.get("gaps"),list),"include explicit gaps list")
    require(all(k in SETTINGS and isinstance(v,str) and v.isdigit() for k,v in spec.get("settings",{}).items()),
            "settings accept digit strings for hash seed and thread counts only")
    for item in spec["parameters"]:
        require(item["source"] in spec["sources"] and item["name"] and "value" in item and item["note"],
                f"missing parameter provenance: {item}")
        require(item["kind"] in ("paper","appendix","package","code","inferred","chosen"),"invalid parameter kind")
    runs = spec["runs"]
    principal = []
    for name, run in runs.items():
        require(re.fullmatch(r"[A-Za-z][a-zA-Z0-9_-]{0,39}",name), "bad run id")
        require(run["entry"].endswith(".py"),"entry must be an input Python file")
        inside(root,run["entry"])
        require(isinstance(run.get("args",[]),list) and all(type(a)==str for a in run.get("args",[])), "args must be a list of strings")
        require(isinstance(run.get("collect",[]),list),"collect must be file list")
        if "function" in run:
            require(run["function"].isidentifier() and not any(k in run for k in ("bridge","args","file")),
                    "function mode uses positional/kwargs only")
            require(not ("kwargs" in run and "kwargs_from" in run), "choose kwargs or kwargs_from")
        if "base" in run:
            ref = runs[run["base"]]
            require("base" not in ref and run.get("change") and run["entry"]==ref["entry"] and
                    run.get("bridge")==ref.get("bridge"),"probe must name principal method and change")
        else:
            principal.append(name)
    require(len(principal)==2, "declare exactly two principal methods, use base for additional probes")
    a,b = [runs[n] for n in principal]
    require(any(a.get(k)!=b.get(k) for k in ("entry","args","bridge","cwd","function","positional","kwargs","kwargs_from","pointer")), "identical principal invocations")
    validate(spec["checks"],runs,spec["sources"])
    return anchors(root,spec["sources"])

def launch(source, argv, cwd, env, out, seconds):
    command = [sys.executable, "-B","-X","utf8",str(source),*argv]
    result = {"command":command,"cwd":str(cwd),"started_at":now(),"status":"error","timeout_s":round(seconds,3)}
    start = time.monotonic()
    with (out/"stdout.txt").open("wb") as so, (out/"stderr.txt").open("wb") as se:
        try:
            p = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                 stdout=so,stderr=se,start_new_session=(os.name=="posix"))
            try:
                p.wait(timeout=seconds)
                result["status"] = "ok" if p.returncode==0 else "failed"
            except subprocess.TimeoutExpired:
                if os.name=="posix":
                    try:
                        os.killpg(p.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                else:
                    p.kill()
                p.wait()
                result["status"] = "timeout"
            result["exit"] = p.returncode
        except OSError as e:
            result["error"] = str(e)
    result["elapsed_s"] = round(time.monotonic()-start,6)
    result["ended_at"] = now()
    if result["status"]!="ok":
        with (out/"stderr.txt").open("rb") as f:
            f.seek(max(0,os.fstat(f.fileno()).st_size-1200))
            result["stderr_tail"] = f.read().decode("utf8","replace")
    return result

def code_files(spec):
    return sorted(set([r["bridge"] for r in spec["runs"].values() if r.get("bridge")] +
                      ([spec["reducer"]] if spec.get("reducer") else [])))

def save_lock(root, plan, spec, dest, refs):
    save = dest/"protocol"
    save.mkdir()
    shutil.copyfile(plan,save/"plan.json")
    for n in code_files(spec):
        require(n.endswith(".py"), "bridge/reducer must be Python")
        p = inside(save/"adapters",n)
        p.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(inside(plan.parent,n),p)
    put(save/"sources.json",refs)
    put(save/"inputs.json",manifest(root))
    put(save/"tool.json",{n:hashfile(Path(__file__).with_name(n)) for n in ("caseio.py","pair.py","metrics.py","callfn.py")})
    lock = {"frozen_at":now(),"sha256":manifest(save)}
    put(dest/"lock.json",lock)
    digest = hashfile(dest/"lock.json")
    print("LOCK",digest,lock["frozen_at"],flush=True)
    return digest

def execute(name, run, spec, root, scratch, dest, frozen, seconds):
    result = {"id":name,"protocol_sha256":frozen,"entry":run["entry"],"status":"error"}
    work = scratch/name
    here = dest/"runs"/name
    here.mkdir(parents=True)
    gen = here/"generated"
    gen.mkdir()
    try:
        source = inside(root,run["entry"])
        if not source.is_file():
            result.update(status="missing",error=f"missing input entry {run['entry']}")
            return result
        result["entry_sha256"] = hashfile(source)
        if seconds<=0:
            result.update(status="skipped", error="time budget exhausted")
            return result
        work.mkdir()
        project = work/"src"
        shutil.copytree(root,project)
        cwd = inside(project,run.get("cwd","."))
        script = inside(project,run["entry"])
        require(hashfile(script)==result["entry_sha256"], "copy changed")
        if run.get("bridge"):
            script = inside(dest/"protocol"/"adapters",run["bridge"])
            result["bridge_sha256"] = hashfile(script)
        def expand(s):
            return s.replace("{src}",str(project)).replace("{out}",str(gen)).replace("{entry}",str(inside(project,run["entry"])))
        argv = [expand(v) for v in run.get("args",[])]
        if "function" in run:
            argv = [str(script),str(project),str(gen),str(dest/"protocol"/"plan.json"),name]
            script = Path(__file__).with_name("callfn.py").resolve()
            result["function"] = run["function"]
        result.update(launch(script,argv,cwd,child_env(spec,work/"tmp"),here,seconds))
        for rel in run.get("collect",[]):
            p = inside(project,rel)
            require(not inside(root,rel).exists(),"collect only newly created files: "+rel)
            q = inside(gen,rel)
            require(not q.exists(),"duplicate generated file: "+rel)
            q.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(p,q)
        result["generated_sha256"] = manifest(gen)
        require(hashfile(inside(project,run["entry"]))==result["entry_sha256"],"candidate source changed")
    except Exception as e:
        result.update(status="error",error=f"{type(e).__name__}: {e}")
    finally:
        put(here/"receipt.json",result)
    return result

def read_run(run, here, warnings):
    """Only the output of a zero-exit candidate is eligible for field-wise recovery."""
    if "function" in run:
        p=here/"generated"/"return.json"
    elif run.get("file"):
        p=inside(here/"generated",run["file"])
    else:
        p=here/"stdout.txt"
    try:
        return load(p)
    except ValueError as err:
        if not str(err).startswith("Non-finite JSON value"):
            raise
    # JSON has no tuple type, so this marker cannot collide with a real input value.
    raw=json.loads(p.read_text("utf-8-sig"),object_pairs_hook=unique,parse_constant=lambda token:(token,))
    bad=[]
    def clean(v,path):
        if isinstance(v,tuple):
            bad.append({"path":path,"token":v[0]})
            return None
        if isinstance(v,list):
            return [clean(x,f"{path}/{i}") for i,x in enumerate(v)]
        if isinstance(v,dict):
            return {k:clean(x,path+"/"+k.replace("~","~0").replace("/","~1")) for k,x in v.items()}
        return v
    obj=clean(raw,"")
    json.dumps(obj,allow_nan=False)
    warnings[here.name]={"kind":"nonfinite","fields":bad[:10],"count":len(bad),
        "evidence":p.relative_to(here.parent.parent).as_posix(),
        "next":"仅复核与异常项无依赖的有限值。查该项定义与所缺输入，再补算；不可把无定义值当作零。"}
    return obj

def blockers(receipts, errors, rows):
    """Turn an observed failure into a local checkpoint, never guess missing scientific data."""
    result={}
    for k,r in receipts.items():
        status=r["status"]
        info=errors.get(k)
        if isinstance(info,dict):
            result[k]=info
            continue
        if status=="ok" and not info:
            continue
        issue={"kind":status,"evidence":f"runs/{k}/receipt.json",
               "next":"查原始报错和运行条件，排除执行阻断后按冻结命令重跑。"}
        if status=="ok":
            issue.update(kind="unreadable",next="核对真实输出路径、字段及格式，修复读取后再比较。")
        elif status=="missing":
            issue.update(item=r["entry"],next="确认包内入口与版本，缺失时补同版程序。")
        elif status in ("timeout","skipped"):
            issue.update(next="核查资源和时间上限，保留未完成状态。")
        elif status=="failed":
            tail=r.get("stderr_tail","").strip().splitlines()
            if tail:
                issue["evidence"]=f"runs/{k}/stderr.txt"
                line=tail[-1]
                hit=re.search(r"""^FileNotFoundError: .*?['"]([^'"]+)['"]$""",line)
                dep=re.search(r"""^ModuleNotFoundError: No module named ['"]([^'"]+)['"]$""",line)
                if hit:
                    issue.update(kind="file_not_found",item=hit[1],next="核对工作目录及失败行的读写方向。确认缺输入后补同版原件。")
                if dep:
                    issue.update(kind="module_not_found",item=dep[1],next="核对解释器及锁定依赖版本，确认模块来源再恢复。")
        result[k]=issue
    for row in rows:
        if row["decision"]!="unknown":
            continue
        key=row["left"].lstrip("/").split("/",1)[0]
        note=result.setdefault(key,{"kind":"unverified","evidence":"audit.json",
            "next":"回查该项的输入、实际输出与参考位置，补足缺失条件或可计算的指标。"})
        note.setdefault("unverified",[]).append(row["id"])
    return result

def current(root, dest, digest):
    require(hashfile(dest/"lock.json")==digest,"protocol lock changed")
    lock = load(dest/"lock.json")
    save = dest/"protocol"
    require(manifest(save)==lock["sha256"],"frozen protocol changed")
    require(manifest(root)==load(save/"inputs.json"),"input drift")
    require(all(hashfile(Path(__file__).with_name(n))==v for n,v in load(save/"tool.json").items()),"tool version drift")
    return lock

def read_evidence(spec, dest, receipts, errors):
    data = {}
    measured = {}
    if spec.get("reducer"):
        try:
            require(load(dest/"reduction"/"receipt.json")["status"]=="ok","reducer failed")
            measured = load(dest/"reduction"/"stdout.txt")
            require(isinstance(measured,dict) and set(measured)<=set(receipts),"reducer must emit run-keyed object")
        except Exception as e:
            errors["reducer"] = str(e)
            return {}
    for name,rec in receipts.items():
        if rec["status"]!="ok":
            continue
        try:
            data[name] = measured[name] if spec.get("reducer") else read_run(spec["runs"][name],dest/"runs"/name,errors)
        except Exception as e:
            errors[name] = f"{type(e).__name__}: {e}"
    return data

def summarize(spec, receipts, data, errors, digest):
    rows = compare(spec["checks"],data)
    blocked = blockers(receipts, errors, rows)
    partial = bool(errors or len(receipts)<len(spec["runs"]) or any(r["status"]!="ok" for r in receipts.values())
                   or any(r["decision"]=="unknown" for r in rows))
    return {"case_id":spec["case_id"],"scope":spec["scope"],"lock_sha256":digest,
            "execution":"partial" if partial else "complete","gaps":spec["gaps"],
            "run_status":{k:r["status"] for k,r in receipts.items()},"errors":{k:v for k,v in errors.items() if isinstance(v,str)},
            "blockers":blocked,
            "decision_counts":{s:sum(r["decision"]==s for r in rows) for s in ("pass","fail","unknown","incomparable","observe")},
            "conditioned_claims":conclusions(rows),
            "comparisons":rows, "failed_checks":[r["id"] for r in rows if r["decision"]=="fail"],
            "unadjudicated":[r["id"] for r in rows if r["pass"] is None]}

def run(root, plan, dest, scratch, timeout, budget):
    start = time.monotonic()
    spec = load(plan)
    for a,b in ((root,dest),(root,scratch),(dest,scratch)):
        require(not a.is_relative_to(b) and not b.is_relative_to(a),"input, work and evidence directories must be separate")
    require(not dest.exists() and not scratch.exists(),"fresh output and work paths required")
    refs = check_plan(spec,root)
    dest.mkdir(parents=True)
    scratch.mkdir(parents=True)
    digest = save_lock(root,plan,spec,dest,refs)
    put(dest/"environment.json",snapshot(spec,scratch/"probe"))
    jobs = sorted(spec["runs"].items(),key=lambda x:"base" in x[1])
    receipts = {}
    for i,(key,job) in enumerate(jobs):
        require(hashfile(dest/"lock.json")==digest,"lock changed")
        remaining = budget-(time.monotonic()-start)
        seconds = min(timeout,remaining/max(1,min(len(jobs)-i,2-i)))
        receipt = execute(key,job,spec,root,scratch,dest,digest,seconds)
        receipts[key] = receipt
        print("RUN",key,receipt["status"],receipt.get("error",""), flush=True)
        put(dest/"audit.json",summarize(spec,receipts,{},{"phase":"collecting"},digest))
    current(root,dest,digest)
    if spec.get("reducer"):
        d = dest/"reduction"
        d.mkdir()
        before = manifest(dest/"runs")
        reducer = inside(dest/"protocol"/"adapters",spec["reducer"])
        rec = launch(reducer,[str(dest/"runs"),str(root)],scratch,child_env(spec,scratch/"measure"),
                     d,max(0.01,min(timeout,budget-(time.monotonic()-start))))
        put(d/"receipt.json",rec)
        require(manifest(dest/"runs")==before,"reducer modified raw evidence")
    errors = {}
    data = read_evidence(spec,dest,receipts,errors)
    put(dest/"observations.json",data)
    audit = summarize(spec,receipts,data,errors,digest)
    put(dest/"audit.json",audit)
    current(root,dest,digest)
    put(dest/"manifest.json",manifest(dest))
    return audit

def verify(root,dest,replay=None):
    recorded = load(dest/"manifest.json")
    actual = manifest(dest)
    actual.pop("manifest.json")
    require(actual==recorded,"evidence manifest differs")
    spec = load(dest/"protocol"/"plan.json")
    digest = hashfile(dest/"lock.json")
    lock = current(root,dest,digest)
    receipts = {}
    for name in spec["runs"]:
        rec = load(dest/"runs"/name/"receipt.json")
        require(rec["id"]==name and rec["protocol_sha256"]==digest, "run/lock mismatch")
        if "started_at" in rec:
            require(lock["frozen_at"]<=rec["started_at"]<=rec["ended_at"], "time order mismatch")
            require(hashfile(inside(root,rec["entry"]))==rec["entry_sha256"], "entry drift")
        receipts[name] = rec
    errors = {}
    data = read_evidence(spec,dest,receipts,errors)
    recomputed = summarize(spec,receipts,data,errors,digest)
    require(data==load(dest/"observations.json") and recomputed==load(dest/"audit.json"),"observations/decision drift")
    if replay is not None and spec.get("reducer"):
        require(not replay.exists() and not replay.is_relative_to(root) and not replay.is_relative_to(dest),
                "recompute path must be fresh and outside evidence and input")
        replay.mkdir(parents=True)
        reducer = inside(dest/"protocol"/"adapters",spec["reducer"])
        rec = launch(reducer,[str(dest/"runs"),str(root)],replay,child_env(spec,replay/"tmp"),replay,90)
        put(replay/"receipt.json",rec)
        require(rec["status"]=="ok" and load(replay/"stdout.txt")==load(dest/"reduction"/"stdout.txt"),
                "reducer replay failed or results differ")
        current(root,dest,digest)
        require(manifest(dest)=={**recorded,"manifest.json":hashfile(dest/"manifest.json")},"evidence changed during replay")
        print("REDUCTION REPLAY MATCH")
    return recomputed

def study(inputs, workspace, evidence, methods, targets, *, source, scope, conditions=None,
          seed="未声明", gaps=(), timeout=90, budget=390, reducer=None, dependencies=()):
    """Small direct API. Expand shared assumptions once, freeze, execute both and re-read."""
    root, work, dest = (Path(x).resolve() for x in (inputs,workspace,evidence))
    require(not work.exists() and not dest.exists(), "choose fresh work and evidence directories")
    require(not work.is_relative_to(root) and not dest.is_relative_to(root) and
            not dest.is_relative_to(work) and not work.is_relative_to(dest), "keep paths separate")
    require(timeout>0 and budget>0 and scope, "invalid budget or scope")
    require(isinstance(methods,dict) and isinstance(targets,dict) and targets, "provide methods and targets")
    require(conditions is None or isinstance(conditions,dict),"conditions must be a mapping")
    refs = source if isinstance(source,dict) else {"basis":source}
    citation = next(iter(refs))
    runs,rows = {},[]
    for key,cmd in methods.items():
        if isinstance(cmd,str):
            cmd = [cmd]
        runs[key] = cmd if isinstance(cmd,dict) else {"entry":cmd[0],"args":list(cmd[1:])}
        for path,target in targets.items():
            if isinstance(target,dict):
                options = dict(target)
            else:
                require(isinstance(target,(tuple,list)) and len(target) in (2,3), "target requires (ref, atol[, rtol])")
                options = {"ref":target[0],"atol":target[1],"rtol":target[2] if len(target)==3 else 0}
            require(not ({"left","id"} & options.keys()), "use relative output path for each target")
            rows.append({"id":key+"/"+path, "left":key+"/"+path,"source":citation,
                         "unit":"按原始输出单位","why":scope,"op":"close",
                         "conditions":conditions or {},**options})
    spec = {"case_id":load(root/"case.json")["case_id"],"scope":scope,"seed":seed,"sources":refs,
            "parameters":[{"name":"comparison_basis","value":conditions or scope,"kind":"chosen",
                           "source":citation,"note":"分析者按所引依据指定的可比条件，实际值须核据"}],
            "runs":runs,"checks":rows,"gaps":list(gaps),"dependencies":list(dependencies)}
    if reducer:
        spec["reducer"] = "measure.py"
    work.mkdir(parents=True)
    if reducer:
        shutil.copyfile(reducer,work/"measure.py")
    plan = work/"plan.json"
    put(plan,spec)
    run(root,plan,dest,work/"jobs",timeout,budget)
    audit = verify(root,dest)
    audit["sources"]=load(dest/"protocol"/"sources.json")
    return load(dest/"observations.json"),audit

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    actions = ap.add_subparsers(dest="action",required=True)
    for action in ("run","verify"):
        sub = actions.add_parser(action)
        sub.add_argument("input",type=Path)
        if action=="run":
            sub.add_argument("plan",type=Path)
            sub.add_argument("--work",type=Path,required=True)
            sub.add_argument("--timeout",type=float,default=90)
            sub.add_argument("--budget",type=float,default=390)
        else:
            sub.add_argument("--recompute",type=Path,help="run the reviewed frozen reducer again under this new work path")
        sub.add_argument("out",type=Path)
    a = ap.parse_args()
    root,dest = a.input.resolve(),a.out.resolve()
    if a.action=="run":
        require(a.timeout>0 and a.budget>0, "positive seconds required")
        run(root,a.plan.resolve(),dest,a.work.resolve(),a.timeout,a.budget)
    replay = getattr(a,"recompute",None)
    audit = verify(root,dest,replay.resolve() if replay else None)
    print(json.dumps({k:v for k,v in audit.items() if k!="comparisons"}, ensure_ascii=False))
    if audit["execution"]!="complete":
        sys.exit(2)

if __name__=="__main__":
    main()
