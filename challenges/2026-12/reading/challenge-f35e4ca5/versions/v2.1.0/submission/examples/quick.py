"""Generate a miniature engineering notebook entirely offline."""
import sys,json,hashlib
from pathlib import Path
from PIL import Image,ImageDraw
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from paper import Paper

def put(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf8")
def main(root):
    src=root/"input"
    src.mkdir(parents=True,exist_ok=False)
    image=Image.new("RGB",(390,160),"white")
    d=ImageDraw.Draw(image)
    for x,label,w in ((14,"A",52),(212,"B",98)):
        d.text((x+20,16),label,fill="black")
        d.rectangle((x+8,82,x+155,134),fill="#c6d4e0",outline="#345579")
        d.rectangle((x+82-w//2,44,x+82+w//2,82),fill="#337475")
    f=src/"assembly.png"
    image.save(f)
    put(src/"case.json",{"case_id":"example","organizer_supplied_scope":{
        "required_actual_image_files":[{"file":f.name,"sha256":hashlib.sha256(f.read_bytes()).hexdigest()}],
        "required_literal_source_table_ids":["p3"]}})
    put(src/"material.json",{"paragraphs":[
        {"paragraph_id":"p1","text":"Fig. 1. Two mounting pads in green. Schematic, not to scale."},
        {"paragraph_id":"p2","text":"Table 1. Mean ± SD of deflection under 25 N, n=5."},
        {"paragraph_id":"p3","text":"| Pad | Deflection (mm) |\n|---|---|\n| A | 0.80 ± 0.06 |\n| B | 0.35 ± 0.02 |"},
        {"paragraph_id":"p4","text":"Fig. 2. Loading fixture."}]})
    p=Paper(root)
    p.figure("p1","装配示意图",[("A",[16,9,180,146],"左侧为窄接触垫。"),("B",[215,9,375,146],"右侧接触垫画得更宽。")],
             legend="绿色为接触垫，灰蓝色为底座。",scale="示意图不按比例，不测实物宽度。")
    p.difference("p3","R2C2","R3C2")
    p.save()
    checked=json.loads((root/"output/result.json").read_text(encoding="utf8"))
    assert checked["status"]=="answered"
    assert checked["claims"][-1]["evidence"]["difference"]=={"second_minus_first":"-0.45","unit":"mm"}
    assert len(checked["result"]["caption_only"])==1
    assert (root/"output/evidence-1.png").is_file()
    print("Example only:",checked["claims"][-1]["text"])
if __name__=="__main__":
    main(Path(sys.argv[1]))

