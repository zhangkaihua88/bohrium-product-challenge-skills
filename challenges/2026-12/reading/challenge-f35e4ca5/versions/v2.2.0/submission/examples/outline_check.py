"""Small offline marker example. The coordinates identify regions, not shape labels."""
from pathlib import Path
import hashlib,json,sys
from PIL import Image,ImageDraw
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from paper import Paper
root=Path(sys.argv[1])
src=root/"input"
src.mkdir(parents=True,exist_ok=False)
im=Image.new("RGB",(310,130),"white")
d=ImageDraw.Draw(im)
d.line((32,75,272,75),fill="#253867",width=3)
d.ellipse((19,62,45,88),fill="#253867")
d.rectangle((138,62,164,88),fill="#253867")
d.ellipse((259,62,285,88),outline="#253867",width=2)
im.save(src/"symbols.png")
scope={"required_actual_image_files":[{"file":"symbols.png","sha256":hashlib.sha256((src/"symbols.png").read_bytes()).hexdigest()}],
       "required_literal_source_table_ids":[]}
(src/"case.json").write_text(json.dumps({"case_id":"markers","organizer_supplied_scope":scope}),encoding="utf8")
(src/"material.json").write_text(json.dumps({"paragraphs":[{"paragraph_id":"m","text":"Fig. 1. Three marks on a horizontal line."}]}),encoding="utf8")
p=Paper(root)
p.figure("m","绘图标记",[
    ("左端点",[10,48,55,103],"位于线的左端。"),
    ("中间节点",[125,48,182,103],"位于线的中间。"),
    ("右端点",[246,48,299,103],"位于线的右端。")])
p.save()
r=json.loads((root/"output/result.json").read_text(encoding="utf8"))
panel=r["result"]["images"][0]["panels"]
for item in panel:
    print(item["label"],item["contour"])
assert [p["contour"]["shape"] for p in panel]==["circle","square","undetermined"]
assert len(r["claims"])==3
print("Example OK, inspect output/evidence-1.png and output/result.json")

