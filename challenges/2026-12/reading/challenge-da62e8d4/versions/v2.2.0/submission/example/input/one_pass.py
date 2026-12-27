import json, sys
from pathlib import Path
offset = int(sys.argv[1])
x = [float(z+offset) for z in json.loads(Path("data.json").read_text("utf-8"))]
s = sum(v*v for v in x) - sum(x)**2 / len(x)
print(json.dumps({"S":s, "offset":offset, "n":len(x)}))
