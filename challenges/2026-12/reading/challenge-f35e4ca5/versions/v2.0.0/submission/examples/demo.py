"""Synthetic teaching example. All generated values are fixtures, never case answers."""
import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from PIL import Image, ImageDraw

def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def demo(root):
    script = Path(__file__).resolve().parents[1] / "scripts" / "run.py"
    src = root/"input"
    src.mkdir(parents=True, exist_ok=False)
    (src/"artifacts").mkdir()
    filename = "artifacts/synthetic.png"
    img = Image.new("RGB",(335,275),"white")
    draw = ImageDraw.Draw(img)
    draw.line([(60,24),(60,220),(285,220)],fill="black",width=1)
    for x, label in [(70,"0"),(170,"1"),(270,"2")]:
        draw.line([(x,220),(x,224)],fill="black")
        draw.text((x-3,226),label,fill="black")
    for y, label in [(210,"1"),(130,"10"),(50,"100")]:
        draw.line([(56,y),(60,y)],fill="black")
        draw.text((32,y-6),label,fill="black")
    draw.text((14,5),"Response (mV), log10",fill="black")
    draw.text((150,248),"Time (s)",fill="black")
    draw.text((212,14),"Series A",fill="#1a69dd")
    quick = "--quick" in sys.argv
    markers = [(70,194),(170,130),(270,66)] if quick else [(70,210),(170,130),(270,50)]
    draw.line(markers,fill="#1a69dd",width=3)
    for x,y in markers:
        draw.ellipse((x-3,y-3,x+3,y+3),fill="#1a69dd")
    if not quick:
        for p in [[(170,119),(170,141)],[(165,119),(175,119)],[(165,141),(175,141)]]:
            draw.line(p,fill="black")
    img.save(src/filename)
    scope = {"required_actual_image_files":[{"file":filename, "sha256":hashlib.sha256((src/filename).read_bytes()).hexdigest()}],
             "required_literal_source_table_ids":["D-P02","D-P03"]}
    save(src/"case.json", {"case_id":"teaching-example","source":{"paper_id":"synthetic"},
         "task_instruction":"Recover supplied image, source tables and evidence limits from example only.",
         "output_contract":dict.fromkeys(["case_id","status","result","claims","uncertainties"],"required"),
         "organizer_supplied_scope":scope})
    paragraphs = [
        {"paragraph_id":"D-P01","text":"Figure 1. Series A response (mV) versus time (s), log ordinate. Vertical whiskers at one second."},
        {"paragraph_id":"D-P02","text":"<table><tr><th rowspan='2'>t (s)</th><th colspan='2'>mV</th></tr><tr><th>A</th><th>B</th></tr><tr><td>1.0</td><td>10.00</td><td>NR</td></tr></table>"},
        {"paragraph_id":"D-P03","text":"|batch|index|\n|---|---|\n|x|0.0030|\n|y|0.0050|"},
        {"paragraph_id":"D-P04","text":"Figure 2. Control images (not supplied)."}]
    if quick:
        paragraphs[0]["text"]="Figure 1. Series A response (mV) versus time (s), log ordinate."
    save(src/"material.json", {"paragraphs":paragraphs})
    if quick:
        subprocess.run([sys.executable,"-B","-X","utf8",str(script.with_name("read.py")),"--root",str(root),
                        "--x","Time (s)|linear|70:0,170:1,270:2",
                        "--y","Response (mV)|log10|210:1,130:10,50:100",
                        "--legend","blue=A","--caption","D-P01"],check=True)
        new=load(root/"output"/"result.json")
        assert new["status"]=="answered"
        print("Synthetic example only. Check output/result.json and output/evidence-1.png.")
        return
    def cmd(*parts, fail=False):
        proc = subprocess.run([sys.executable,"-B","-X","utf8",str(script),*parts,"--root",str(root)],capture_output=True,text=True,encoding="utf-8")
        assert proc.returncode == (2 if fail else 0),proc.stderr+proc.stdout
        print((proc.stderr if fail else proc.stdout).strip())
    cmd("scan")
    output = root/"output"/"result.json"
    assert load(output)["status"] == "partial"
    cmd("probe","--box","62","35","284","218","--color","1a69dd","--step","4")
    assert any(len(row["candidate_y_ranges"])>0 for row in load(root/"work"/"probe.json")["samples"])
    review_file = root/"work"/"review.json"
    review = load(review_file)
    def claim(pid, q, text, location, **kw):
        return dict(paragraph_id=pid,quote=q,text=text,condition="合成示例，相同图表的指定分组",
                    kind="direct",location=location,**kw)
    a,b = review["tables"].values()
    a.update(headers=[["t (s)","mV"],["A","B"]],units=["s","mV","mV"],groups_conditions="按时刻比较 A 和 B",
             findings=["1.0 s 时 A 为 10.00 mV，B 为 NR。"],limits=["未给出 NR 定义，不视作零。"],
             claims=[claim("D-P02","<td>1.0</td><td>10.00</td><td>NR</td>", "1.0 s 时 A 为 10.00 mV，B 为 NR。","R3C1:R3C3")])
    b.update(headers=["batch","index"],units=["分类","未标明"],groups_conditions="batch 分组",
             findings=["x 的 index 为 0.0030，y 为 0.0050。"],limits=["index 未标明单位，无法判为无量纲。"],
             claims=[claim("D-P03","|x|0.0030|\n|y|0.0050|","批次 y 的 index 高于 x。","R2C1:R3C2")])
    panel = {"box":[54,30,290,224],"axes":{
        "x":{"label":"Time","unit":"s","scale":"linear","ticks":[[70,0],[170,1],[270,2]]},
        "y":{"label":"Response","unit":"mV","scale":"log10","ticks":[[210,1],[130,10],[50,100]]}},
        "points":[{"series":"A","pixel":[70,210]},{"series":"A","pixel":[170,130],"bar_y_px":[119,141]},
                  {"series":"A","pixel":[270,50]}]}
    im = review["images"][filename]
    im.update(type="折线图",caption="Figure 1",panels=["单一面板"],axes="横轴秒，纵轴 mV 对数刻度",
              legend="蓝色实线与圆点表示 A", observations=["A 随时间单调上升。"], plots=[panel],
              errors_significance="1 s 有竖直误差线，含义未报告。未见显著性标记。",scale_bar="不适用",
              limits=["仅数字化可见标记，读数误差不代表统计误差。","误差线定义未报告。"],
              claims=[claim("D-P01","Series A response (mV) versus time (s), log ordinate.",
                            "A 从约 1 mV 上升到约 100 mV，1 s 时约 10 mV。","Figure 1, single panel, A markers at log-calibrated pixel centers",box=panel["box"])])
    review["caption_only"].append(dict(label="Figure 2",paragraph_id="D-P04",quote="Figure 2. Control images"))
    save(review_file,review)
    cmd("finish")
    cmd("verify")
    result = load(output)
    assert result["status"] == "answered"
    assert result["result"]["tables"][0]["span_origin"] == {"R1C3":"R1C2","R2C1":"R1C1"}
    assert result["result"]["tables"][0]["rows"][2] == ["1.0","10.00","NR"]
    assert result["result"]["tables"][1]["rows"][1][1] == "0.0030"
    points = result["result"]["images"][0]["plots"][0]["points"]
    assert [p["y"]["approx"] for p in points] == [1,10,100]
    assert points[1]["y"]["reading_interval"][0] < 10 < points[1]["y"]["reading_interval"][1]
    assert len(points[1]["bar_endpoints"]) == 2
    for defect in ("misquote","linearized","out_of_bounds","dual_unbound","fractional_box"):
        bad = copy.deepcopy(review)
        target = bad["images"][filename]
        if defect == "misquote":
            target["claims"][0]["quote"] = "Series A in V"
        elif defect == "linearized":
            target["plots"][0]["axes"]["y"]["scale"] = "linear"
        elif defect == "dual_unbound":
            target["plots"][0]["axes"]["y2"] = {"label":"B","unit":"mV","scale":"linear","ticks":[[210,0],[130,20],[50,40]]}
        elif defect == "fractional_box":
            target["claims"][0]["box"][0] = 54.5
        else:
            target["plots"][0]["points"][0]["pixel"][0] = 65
        save(review_file,bad)
        cmd("finish", fail=True)
        assert load(output) == result
    save(review_file,review)
    cmd("verify")
    print("Synthetic example only: three known points recovered; five altered reviews rejected.")
if __name__ == "__main__":
    demo(Path(sys.argv[1]))

