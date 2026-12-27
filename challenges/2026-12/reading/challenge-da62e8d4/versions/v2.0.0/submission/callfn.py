"""Child process for a reviewed module exposing a JSON-compatible function."""
import importlib.util
import inspect
import json
import sys
from pathlib import Path
from caseio import load, inside, put, resolve

def simple(x):
    if hasattr(x,"tolist"):
        return x.tolist()
    if hasattr(x,"item"):
        return x.item()
    raise TypeError(f"Cannot serialize {type(x).__name__}, use a reviewed bridge")

def main():
    entry, project, out, plan = map(Path,sys.argv[1:5])
    run = load(plan)["runs"][sys.argv[5]]
    sys.path[:0] = [str(entry.parent), str(project)]
    spec = importlib.util.spec_from_file_location("reviewed_method", entry)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    fn = getattr(module,run["function"])
    args = run.get("positional",[])
    kwargs = run.get("kwargs",{})
    if "kwargs_from" in run:
        kwargs = resolve(load(inside(project,run["kwargs_from"])), run.get("pointer",""))
    sig = inspect.signature(fn)
    bound = sig.bind(*args,**kwargs)
    bound.apply_defaults()
    put(out/"invocation.json",{"entry":run["entry"],"function":run["function"],
         "signature":str(sig),"effective_arguments":{k:repr(v)[:500] for k,v in bound.arguments.items()}})
    result = fn(*args,**kwargs)
    (out/"return.json").write_text(json.dumps(result,default=simple,ensure_ascii=False,allow_nan=False),encoding="utf8")

if __name__ == "__main__":
    main()
