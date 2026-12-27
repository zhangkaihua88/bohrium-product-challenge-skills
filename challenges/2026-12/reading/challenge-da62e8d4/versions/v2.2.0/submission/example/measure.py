"""Derive an independent rational reference from the actual unshifted integers."""
from fractions import Fraction
import json
from pathlib import Path
import sys

runs, root = map(Path,sys.argv[1:])
x = json.loads((root/"data.json").read_text("utf-8"))
results = {}
for here in sorted(runs.iterdir()):
    receipt = json.loads((here/"receipt.json").read_text("utf-8"))
    if receipt["status"] != "ok":
        continue
    raw = json.loads((here/"stdout.txt").read_text("utf-8"))
    if raw["offset"] != int(receipt["command"][-1]) or raw["n"] != len(x):
        raise ValueError("run parameters differ")
    z = [v + raw["offset"] for v in x]
    # Sum of pairwise squared differences over unordered pairs, divided by n.
    s = Fraction(sum((v-u)**2 for i,v in enumerate(z) for u in z[:i]), len(z))
    results[here.name] = {**raw,"exact":float(s),"fraction":str(s)}
print(json.dumps(results, allow_nan=False))
