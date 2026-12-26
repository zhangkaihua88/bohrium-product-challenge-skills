"""A disposable, original instrument-calibration example. Needs only Python 3.10+."""
import json
import sys
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

from evidence import write_json, read_json
from numbers_check import replay
from reading import read_case
from audit import check


def run(root):
    case = root/"input"/"case.json"
    write_json(case, {"case_id":"scale-demo","output_contract":{"formula":"object","variables":"array",
                       "status":"string","calculation":"object","sources":"array","uncertainty":"array"}})
    material = """<article><body>
    <p id="terms">s is a dimensionless contrast, h and b are positive lengths in mm.</p>
    <disp-formula id="contrast"><label>(1)</label><math><mi>s</mi><mo>=</mo>
      <mfrac><mrow><mi>h</mi><mo>−</mo><mi>b</mi></mrow>
             <mrow><mi>h</mi><mo>+</mo><mi>b</mi></mrow></mfrac></math></disp-formula>
    <p id="observation">s=25 %, b=3 cm, h=50 mm.</p>
    <p id="missing">s=20 %.</p>
    <p id="singular">s=100 %, b=2 cm.</p>
    <p id="ambiguous">s=11 %, b=2 cm, b=7 cm.</p>
    </body></article>"""
    (case.parent/"calibration.xml").write_text(material, encoding="utf-8")
    sheet, index, rows = read_case(case, root/"work", ["contrast"], 2)
    plan = {"formula_key":"contrast","solve_for":"h","result_unit":"mm"}
    runs = {name:replay({**plan,"row":name}, index, rows)
            for name in ("observation","missing","singular","ambiguous")}
    first = runs["observation"]
    b, s = Fraction(3*10), Fraction(25,100)
    truth = b * (1+s) / (1-s)
    assert first["status"] == "matched" and Fraction(first["exact"]) == truth
    assert first["substitution"]["left_si_exact"] == first["substitution"]["right_si_exact"] == str(s)
    assert runs["missing"]["status"] == "insufficient_evidence"
    assert runs["singular"]["status"] == "no_solution"
    assert runs["ambiguous"]["status"] == "needs_review"
    form = sheet["equations"][0]
    observation = next(r for r in rows.values() if r.get("node_id")=="observation")
    terms = next(r for r in rows.values() if r.get("node_id")=="terms")
    cropped = {"formula_key":"contrast", "solve_for":"h","result_unit":"mm","inputs":dict(first["inputs"])}
    cropped["inputs"]["s"] = {"value":"25","unit":"1","basis":"reported",
                              "evidence":{"id":observation["id"],"quote":"s=25"}}
    runs["unit_cut"] = replay(cropped, index, rows)
    assert runs["unit_cut"]["status"] == "unit_mismatch"
    result = {"case_id":sheet["case_id"],"status":"success",
              "formula":{"formula_id":form["id"],"latex":form["latex"],"source":form["key"]},
              "variables":[{"symbol":symbol,"unit":unit,"definition":meaning,"basis":"reported","locator":terms["id"]}
                           for symbol,unit,meaning in [("h","mm","positive length"),
                           ("b","mm","positive length"),("s","1","dimensionless contrast")]],
              "calculation":{"reading":first["exact"],"unit":first["unit"],"check":first["substitution"],
                             "steps":["h+b != 0","s(h+b) = h-b","(1-s)h = (1+s)b","h=b(1+s)/(1-s), s != 1"],
                             "basis":"Eq. (1), positive lengths; b=3 cm=30 mm, s=0.25"},
              "sources":[{"id":r["id"],"quote":r["text"]} for r in (terms,observation)],"uncertainty":[]}
    location = root/"output"/"result.json"
    write_json(location,result)
    audit = check(read_json(case),read_json(location),index,rows)
    assert audit["status"]=="checks_passed" and audit["read_back"]["quotes"]==2
    assert audit["read_back"]["transcriptions"]==1
    write_json(root/"work"/"checks.json",runs)
    return {"example":True,"h_mm":str(truth),"original_sides":first["substitution"],
            "checks":{k:v["status"] for k,v in runs.items()},"audit":audit["read_back"]}


if __name__=="__main__":
    if len(sys.argv)==2:
        dest=Path(sys.argv[1])
        dest.mkdir(parents=True,exist_ok=False)
        print(json.dumps(run(dest)))
    elif len(sys.argv)==1:
        with TemporaryDirectory() as tmp:
            print(json.dumps(run(Path(tmp))))
    else:
        raise SystemExit("example.py [new-directory]")
