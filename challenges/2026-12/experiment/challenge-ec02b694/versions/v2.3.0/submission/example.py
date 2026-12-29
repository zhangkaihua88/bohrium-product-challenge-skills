"""Synthetic offline image-simulation example. No measured outcomes."""
from ledger import solve, levels, save, convert, q, clean
from pathlib import Path
import json
import sys

SOURCES = {
    "D": "example.py#D synthetic simulator settings and utility, not a calibration",
    "W": "example.py#W synthetic one machine, minutes, includes validation",
    "P": "example.py#P hypothetical prices in CNY"
}
# D: pixels per edge, independent scenes. Capacity is 64 Ki-pixels across all scenes.
GRID = {"edge": levels(64, 128, 32), "scenes": [2, 3, 4, 5]}
DRAFTS = {"s1": {"edge": 96, "scenes": 3}, "s1.2": {"edge": 128, "scenes": 5},
          "s2": {"edge": 100, "scenes": 2}}
UNITS = dict(edge="px", scenes="count", proxy="index", cost="CNY", time="min")


def assess(p, r):
    e, n = p["edge"], p["scenes"]
    work = e * e * n
    score = e + 20 * n
    r.check("capacity", work, "<=", 65536, "px", "D")
    r.check("proxy floor", score, ">=", 145, "index", "D")
    # W: one reference plus n scenes, independently replay two scenes.
    per = convert(e, "s", "min")
    a, b = 2 + (n + 1)*per, 1 + 2*per
    r.slot("screen", "09:00", "09:14", a, "W")
    r.slot("replay", "10:00", "10:06", b, "W")
    # P: each window billed separately by started 4 min, 8 CNY/block. Storage per scene.
    r.item("screen", a, 8, "P", lot=4, unit="min")
    r.item("replay", b, 8, "P", lot=4, unit="min")
    r.item("storage", n, 2, "P", unit="scene")
    r.check("budget", r.total, "<=", 52, "CNY", "P")
    return dict(proxy=score, time=a+b)


def independent(p):
    # Different arithmetic: integer seconds and blocks. No ledger or unit API.
    e, n = int(p["edge"]), int(p["scenes"])
    t = 120 + (n+1)*e
    u = 60 + 2*e
    paid = 8 * ((239+t)//240 + (239+u)//240) + n*2
    return dict(proxy=e+20*n, time=q(t+u)/60, cost=paid,
                ok=(e*e*n <= 2**16 and e+20*n >= 145 and t <= 840 and u <= 360 and paid <= 52))


def run():
    return solve(GRID, DRAFTS, assess, ["-proxy", "cost", "time"], ["-proxy", "cost"],
                 sources=SOURCES, units=UNITS, cross=independent, budget_rule="budget")


if __name__ == "__main__":
    x = run()
    save(Path(sys.argv[1] if len(sys.argv) > 1 else 'work/example.json'), x)
    print(json.dumps(clean({k: x[k] for k in ("total", "feasible", "front", "one_at_a_time")})))
