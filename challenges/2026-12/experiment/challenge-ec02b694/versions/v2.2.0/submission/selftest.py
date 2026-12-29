"""Deterministic, offline diagnostics. No input, output or external files needed."""
import unittest
from ledger import compact, Ledger, q, levels, solve, convert, clean
from caseio import check
from example import run, GRID, DRAFTS, assess, independent


class Tests(unittest.TestCase):
    def test_example(self):
        a = run()
        self.assertEqual((a['total'], a['feasible'], a['cross_rows']), (12, 6, 12))
        self.assertEqual(a['best']['metrics']['cost'], 50)
        self.assertEqual(a['best']['p'], dict(edge=96, scenes=5))
        self.assertEqual(a['one_at_a_time']['scenes'], [3, 4, 5])
        self.assertEqual(a['audit']['s1.2']['fail'], ['capacity', 'screen.end', 'budget'])
        self.assertEqual(a['audit']['s2']['fail'], ['domain:edge', 'proxy floor'])
        self.assertEqual(a['audit']['s2']['fewest_edits']['count'], 1)
        self.assertEqual(a['grid_sha256'], run()['grid_sha256'])

    def test_compact(self):
        p = compact(run())
        self.assertEqual(p["audit"]["s1.2"]["duration_min"]["screen"], 14.8)
        self.assertEqual(len(p["audit"]["s1.2"]["violations"]), 3)
        self.assertEqual(p["search"]["cross_rows"], 12)
        self.assertEqual(p["plan"]["best"]["metrics"]["cost"], 50)

    def test_capped_price(self):
        a = run()
        limits = compact(a)["search"]["budget_thresholds"]
        self.assertEqual(limits["original_cap_inclusive"], 52)
        rows = limits["segments"]
        self.assertEqual([r["lower_inclusive"] for r in rows], [42,44,46,50])
        self.assertEqual([r["upper_exclusive"] for r in rows], [44,46,50,None])
        self.assertEqual(rows[-1]["winners"], [a["best"]["p"]])
        with self.assertRaises(ValueError):
            solve(GRID, DRAFTS, assess, ["-proxy","cost"], ["-proxy","cost"], budget_rule="capacity")
        with self.assertRaises(ValueError):
            solve(GRID, DRAFTS, assess, ["-proxy","time"], ["-proxy","cost"], budget_rule="budget")

    def test_margin(self):
        p = compact(run())
        self.assertEqual(p["plan"]["best"]["charges"]["screen"]["qty_unit"], "min")
        self.assertEqual(p["plan"]["best"]["charges"]["screen"]["qty_to_next_block"], 0.4)
        self.assertEqual(p["plan"]["single_move_count"], 3)
        self.assertEqual({v["metrics"]["proxy"] for v in p["plan"]["single_moves"]}, {176, 156, 164})
        self.assertEqual(p["changes"]["s1.2"]["best_minus_original"]["cost"], -8)
        with self.assertRaises(ValueError):
            solve({"x":range(10**8)}, {}, assess, ["-proxy"], expected=0)

    def test_measurement(self):
        self.assertEqual(levels("0.11", "0.31", ".1", 0), [q("0.2"), q("0.3")])
        self.assertEqual(q(90,60), q("1.5"))
        self.assertEqual(q("4.2", "0.05"), 84)
        with self.assertRaises(ZeroDivisionError):
            q(1, 0)
        self.assertEqual(convert("1.5", "GiB", "MiB"), 1536)
        self.assertEqual(convert("1.5", "GB", "MB"), 1500)
        self.assertEqual(convert("25", "µm", "mm"), q(".025"))
        with self.assertRaises(ValueError):
            convert(1, "min", "mm")
        with self.assertRaises(ValueError):
            q(True)
        with self.assertRaises(ValueError):
            levels(1, 2, 0)

    def test_time_and_rounding(self):
        r = Ledger()
        r.slot("screen", "09:00", "09:10", 10, "W")
        r.slot("overlap", "09:08", "09:12", 3, "W")
        r.slot("fixed", "09:12", "09:17", 1, "W", at="09:12")
        r.slot("parallel", "09:02", "09:07", 5, "W", machine="2")
        self.assertEqual([k for k,v in r.tests.items() if not v["ok"]],
                         ["overlap.end", "fixed.release"])
        r.item("exact", q(".1") + q(".2"), 5, "P", lot=".3")
        r.item("spill", ".301", 5, "P", lot=".3")
        self.assertEqual(r.total, 15)
        self.assertFalse(r.check("strict", r.total, "<", 15, "CNY", "P"))
        self.assertTrue(r.check("inclusive", r.total, "<=", 15, "CNY", "P"))
        with self.assertRaises(ValueError):
            r.item("exact", 1, 5, "P")

    def test_conflict(self):
        def f(p, r):
            r.check("lo", p["x"], ">=", 3, "px", "D")
            r.check("hi", p["x"], "<=", 2, "px", "W")
            r.check("irrelevant", p["x"], "<", 6, "px", "D")
            return dict(quality=p["x"] ** 2)
        a = solve(dict(x=[1,2,3]), {}, f, ["-quality"], expected=0)
        self.assertIsNone(a["best"])
        self.assertEqual(set(a["conflict_witnesses"]), {"lo","hi"})
        self.assertEqual(a["conflict_witnesses"]["hi"]["x"], 3)
        self.assertLessEqual(a["conflict_witnesses"]["lo"]["x"], 2)

    def test_equal_points(self):
        def f(p, r):
            r.check("ok", p["x"], ">", 0, "px", "D")
            return dict(cost=5, quality=min(p["x"], 2))
        a = solve(dict(x=[1,2,3]), {"a":{"x":0}, "b":{}, "c":{"x":1}}, f,
                  ["-quality", "cost"], ["-quality", "cost"])
        self.assertEqual(a["ties"], 2)
        self.assertEqual([x["p"]["x"] for x in a["front"]], [2,3])
        self.assertEqual(a["audit"]["b"]["status"], "unknown")
        self.assertEqual(a["audit"]["a"]["fail"], ["domain:x","ok"])

    def test_bad_model(self):
        def wrong(p):
            x = independent(p)
            if p["edge"] == 128:
                x["cost"] -= 1
            return x
        for kwargs in [dict(cross=wrong), dict(limit=11), dict(sources={"W":"schedule"})]:
            with self.assertRaises(ValueError):
                solve(GRID, DRAFTS, assess, ["-proxy"], **kwargs)
        with self.assertRaises(ValueError):
            solve(GRID, {}, assess, ["-proxy"])
        with self.assertRaises(ValueError):
            clean(float("inf"))

    def test_schema(self):
        schema = dict(type="object",required=["points"],properties={"points":dict(type="array",
                      items=dict(type="object",required=["x"],properties={"x":dict(type="number")}))})
        c = {"case_id":"t", "output_contract":schema}
        self.assertFalse(check(c,dict(case_id="t", points=[{"x":1.2}])))
        warnings = check(c,dict(case_id="t", points=[{"x":True}, {}]))
        self.assertEqual(len(warnings), 2)

    def test_partial_evidence(self):
        def f(p,r):
            r.check("paired",int(p["x"]!=1),"==",1,"bool","pilot")
            if p["x"]==1:
                return {"n":1}
            return {"n":2,"score":4-p["x"]}
        z=solve({"x":[1,2,3]}, {"A":{"x":1},"B":{"x":2},"C":{"x":3}},f,["-score"])
        self.assertEqual((z["feasible"],z["best"]["p"]["x"]),(2,2))
        self.assertNotIn("score",z["audit"]["A"]["metrics"])
        with self.assertRaises(ValueError):
            solve({"x":[2]}, {},f,["missing_score"],expected=0)

    def test_rescheduling(self):
        from decisions import demo
        z=demo()
        self.assertEqual(z["plan"]["common_extra_max"],{"s":0,"t":3})
        self.assertEqual(z["plan"]["stress"]["audit"]["s"]["cost"],22)
        self.assertEqual(z["plan"]["after_first"]["first_window_slack"],-2)

    def test_paired_rounds(self):
        from decisions import paired,choose
        # Two software latency batches. A smaller number is better.
        log=[dict(id=k, group=g, batch=b, ms=x)
             for k,series in (("ctrl",[80,160,100,400]),("s",[68,136,85,340]),
                              ("t",[74,144,92,368]),("u",[64,None,80,320]))
             for g,b,x in zip("LLRR","1212",series) if x is not None]
        slots=[dict(id=k,run=10,verify=5,fee=i+2) for i,k in enumerate("stu")]
        def plan(fee):
            pairs=paired(log,"id","group","ms","ctrl",["L","R"],higher=False,within=("batch",["1","2"]))
            return choose(slots,"id",{"a":"s","b":"t","c":"u"},pairs,5,
                          [("run",15,5,4),("verify",10,5,4)],"fee",20,
                          unit="min",currency="CNY",review_cost=fee)
        r=plan(4)
        self.assertEqual(r["plan"]["best"],["s"])
        self.assertIsNone(r["audit"]["u"]["gain_pct"]["L"])
        a=r["plan"]["review"]["eligible_checks"][0]
        self.assertEqual((a["threshold"],a["qualified"],a["criterion"]),(143,176,"<="))
        self.assertEqual((a["switch"]["total"],a["neighbor"]["total"]),(20,18))
        self.assertEqual(a["after_query"][0]["best"],["u"])
        self.assertEqual(a["after_query"][1]["best"],["s"])
        self.assertEqual(a["after_query"][1]["backup"],["u"])
        self.assertEqual(a["after_query"][-1]["backup"],["t"])
        self.assertEqual(plan(5)["plan"]["review"]["action"],"skip")
        slots[2]["fee"]=1
        self.assertEqual(plan(4)["plan"]["review"]["eligible_checks"][0]["threshold"],144)
        log.append(dict(id="u",group="L",batch="2",ms=144))
        self.assertEqual(plan(4)["plan"]["best"],["u"])

    def test_actual_parameters_and_pooled_slots(self):
        from decisions import _align,_spec,table,paired,choose
        domain={"cores":[1,2,4],"mode":["zip","raw"]}
        forbidden=[{"cores":4,"mode":"zip"}]
        limits=[("peak_MiB","<=",1024)]
        prices=[
            dict(id="s",cores=2,mode="raw",peak_MiB=1024,run=10,test=6,fee=1),
            dict(id="t",cores=4,mode="zip",peak_MiB=1152,run=5,test=3,fee=2),
            dict(id="u",cores=1,mode="zip",peak_MiB=768,run=5,test=10,fee=2)]
        history=[dict(id=k,cores=a,mode=b,job=j,ms=v)
                 for k,a,b,lo,hi in [("ctrl",1,"ref",100,200),("s",2,"raw",90,180),
                                    ("t",4,"zip",72,160),("u",4,"raw",60,120)]
                 for j,v in zip(("small","big"),(lo,hi))]
        normalize,_=_spec(domain,forbidden,limits)
        aligned,evidence=_align(history,table(prices)[1],"id","ctrl",list(domain),normalize)
        self.assertEqual(evidence["unmatched"],[7,8])
        pairs=paired(aligned,"id","job","ms","ctrl",["small","big"],higher=False)
        x=choose(prices,"id",{"draft1":"s","draft2":"t","draft3":"u"},pairs,5,
                 [("run",20,4,5),("test",10,4,5)],"fee",38,unit="min",currency="CNY",
                 domain=domain,forbid=forbidden,limits=limits,explore=True,extra=1)
        self.assertEqual(x["plan"]["best"],["s"])
        self.assertEqual(x["audit"]["t"]["fail"],["forbidden.1","limit.peak_MiB"])
        self.assertIsNone(x["audit"]["u"]["worst_pct"])
        probe=x["plan"]["explore"]
        self.assertEqual(probe["choice"],["u"])
        self.assertEqual(probe["candidates"]["u"]["cost"],38)
        self.assertEqual(probe["candidates"]["u"]["if_locked"],{"s":33,"u":38})
        self.assertEqual(x["plan"]["stress"]["explore"]["choice"],[])

    def test_contract(self):
        c = {"case_id":"x", "output_contract":{"required":["decision","budget"]}}
        self.assertEqual(check(c,dict(case_id="x",decision=False,budget=0)), [])
        self.assertTrue(check(c,dict(case_id="x",decision=False)))
        with self.assertRaises(ValueError):
            check(c,dict(case_id="wrong"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
