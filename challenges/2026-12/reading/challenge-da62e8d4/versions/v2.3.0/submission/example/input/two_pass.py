import json, sys
from pathlib import Path
offset = int(sys.argv[1])
x = [float(z+offset) for z in json.loads(Path("data.json").read_text("utf-8"))]
mean = sum(x)/len(x)
s = sum((v - mean)**2 for v in x)
print(json.dumps({"S":s, "offset":offset, "n":len(x)}))
