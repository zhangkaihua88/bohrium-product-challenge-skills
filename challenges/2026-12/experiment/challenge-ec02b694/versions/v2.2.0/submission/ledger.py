"""Finite-domain planning ledger. All thresholds, prices and science come from the case."""
import hashlib
import itertools
import json
import math
import operator
from collections import Counter
from fractions import Fraction
from pathlib import Path

OPS = {"<": operator.lt, "<=": operator.le, "==": operator.eq, ">": operator.gt,
       ">=": operator.ge, "!=": operator.ne}


def need(ok, message):
    if not ok:
        raise ValueError(message)


def q(x, denominator=None):
    """Exact decimal token or ratio. Pass strings for unrounded source decimals."""
    if denominator is not None:
        return q(x) / q(denominator)
    need(type(x) in (int, float, str, Fraction) or type(x).__name__ == 'Decimal', f"not a quantity: {x!r}")
    return Fraction(str(x))


def clean(x):
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, Fraction):
        if x.denominator == 1:
            return x.numerator
        value = float(x)
        need(value != 0, "nonzero value underflows display. Change units")
        return value
    if isinstance(x, float):
        need(math.isfinite(x), "non-finite value")
    if type(x).__name__ == "Decimal":
        return clean(q(x))
    return x


def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(clean(data), ensure_ascii=False, allow_nan=False,
                              separators=(',', ':')) + "\n", encoding='utf-8')
    tmp.replace(path)


# Factors to common bases. Ambiguous (e.g. GB vs GiB) and unknown units never inferred.
GROUPS = [
    {"s": 1, "min": 60, "h": 3600, "ms": "1/1000", "us": "1/1000000"},
    {"B": 1, "MB": 10**6, "GB": 10**9, "MiB": 2**20, "GiB": 2**30},
    {"m": 1, "cm": ".01", "mm": ".001", "um": ".000001", "nm": "1e-9"},
    {"Hz": 1, "kHz": 1000, "MHz": 10**6, "GHz": 10**9},
    {"W": 1, "mW": ".001", "kW": 1000},
    {"J": 1, "Wh": 3600, "kWh": 3600000},
    {"ratio": 1, "%": ".01", "ppm": ".000001"},
    {"g": 1, "mg": ".001", "kg": 1000},
    {"CNY": 1, "fen": ".01"},
]


def convert(value, src, dst):
    src, dst = (s.replace("μ", "u").replace("µ", "u") for s in (src, dst))
    for group in GROUPS:
        if src in group and dst in group:
            return q(value) * q(group[src]) / q(group[dst])
    raise ValueError(f"unknown or incompatible units: {src} -> {dst}")


def levels(lo, hi, step, anchor=None):
    """Closed interval intersected with anchor + integer * step."""
    lo, hi, step = map(q, (lo, hi, step))
    anchor = lo if anchor is None else q(anchor)
    need(step > 0 and lo <= hi, "invalid interval or step")
    first = anchor + math.ceil((lo - anchor) / step) * step
    n = int((hi - first) // step) + 1
    need(0 < n <= 100000, "empty or excessive intersection")
    return [first + i * step for i in range(n)]


def minute(t):
    if isinstance(t, str) and ":" in t:
        h, m = map(int, t.split(":"))
        need(h >= 0 and 0 <= m < 60, "bad time")
        return q(60 * h + m)
    return q(t)


class Ledger:
    """One independent scenario, one currency, absolute minutes on one time axis."""
    def __init__(self):
        self.tests = {}
        self.charges = {}
        self.windows = {}
        self.total = q(0)

    def check(self, name, value, op, bound, unit, src):
        need(name and name not in self.tests and src and unit and op in OPS,
             f"duplicate or incomplete test {name!r}")
        a, b = q(value), q(bound)
        passed = OPS[op](a, b)
        slack = b - a if op.startswith('<') else a - b if op.startswith('>') else None
        self.tests[name] = dict(value=a, op=op, bound=b, slack=slack, unit=unit, src=src, ok=passed)
        return passed

    def item(self, name, count, rate, src, lot=None, unit=None):
        """No rounding unless a lot size is given. Rate is per billed unit/lot."""
        need(name and name not in self.charges and src, f"duplicate or incomplete item {name}")
        count, rate = q(count), q(rate)
        need(count >= 0 and rate >= 0, "negative count or rate")
        if lot is not None:
            lot = q(lot)
            need(lot > 0, "non-positive lot")
        billed = math.ceil(count / lot) if lot else count
        cost = billed * rate
        self.charges[name] = dict(qty=count, qty_unit=unit, lot=lot, billed=billed, rate=rate, cost=cost, src=src)
        if lot:
            self.charges[name].update(qty_to_next_block=billed * lot - count,
                                      next_block_cost=rate)
        self.total += cost
        return cost

    def slot(self, name, start, end, duration, src, *, machine="1", ready=None, at=None):
        """Fixed or earliest placement in a named window. Call in actual machine order."""
        need(name and name not in self.windows and machine, f"duplicate or incomplete slot {name}")
        start, end, duration = minute(start), minute(end), q(duration)
        need(0 <= start < end and duration >= 0, f"bad window/duration at {name}")
        prev = max((w['finish'] for w in self.windows.values() if w['machine'] == machine), default=0)
        earliest = max(start, prev, minute(ready) if ready is not None else start)
        begin = earliest if at is None else minute(at)
        if at is not None:
            self.check(name + ".release", begin, ">=", earliest, "min", src)
        finish = begin + duration
        self.windows[name] = dict(machine=machine, window=[start, end], start=begin,
                                  duration=duration, finish=finish, src=src)
        self.check(name + ".end", finish, "<=", end, "min", src)
        return finish


def _key(metrics, params, terms):
    def field(k):
        name = k.lstrip('+-')
        return q(metrics[name] if name in metrics else params[name]) * (-1 if k.startswith('-') else 1)
    return tuple(field(k) for k in terms)


def _front(rows):
    """Sorted sweep, two minimization coordinates. All identities at equal coordinates survive."""
    keep = []
    low = None
    for pair, group in itertools.groupby(sorted(rows, key=lambda z: z[1]), key=lambda z: z[1]):
        if low is None or pair[1] < low:
            keep.extend(group)
            low = pair[1]
    return keep


def _conflict(patterns):
    # A hitting set by deletion. Every retained test has a witness for its necessity.
    core = set().union(*patterns)
    for rule in sorted(core):
        if all((core - {rule}) & p for p in patterns):
            core.remove(rule)
    return {k: next(x for p, x in patterns.items() if p & core == {k}) for k in sorted(core)}


def tighter_cap(a, cap):
    """Inclusive total budget can only tighten. No other inputs or objective weights change."""
    axis = a['pareto_axes']
    need(axis and axis[0].lstrip("+-") != "cost" and axis[1] == "cost" and list(axis) == list(a["rank"][:2]),
         "requires same primary objective and cost secondary in ranking and 2D front")
    need(a["status"] in {"computed", "infeasible"}, "unknown base result")
    cap = q(cap)
    need(cap >= 0, "negative cap")
    grouped = {}
    for row in a.get("front", []):
        price = q(row["metrics"]["cost"])
        need(0 <= price <= cap, "supply original inclusive cap before tightening")
        grouped.setdefault(price, []).append((_key(row["metrics"], row["p"], a["rank"]), row["p"]))
    segments = []
    for low in sorted(grouped):
        ranked = grouped[low]
        best = min(key for key, _ in ranked)
        if segments:
            segments[-1]["upper_exclusive"] = low
        segments.append(dict(lower_inclusive=low, winners=[p for key,p in ranked if key == best],
                             upper_exclusive=None))
    return dict(original_cap_inclusive=cap, segments=segments)


def compact(a):
    """Derived, editable pieces for a contract-specific payload. Does not imply approval."""
    keys = ("status", "total", "feasible", "failures", "rank", "pareto_axes", "units", "currency",
            "front", "grid_sha256", "cross_rows", "conflict_witnesses", "budget_thresholds")
    search = {k: a[k] for k in keys if a.get(k) is not None}
    audits, changes = {}, {}
    for k, row in a['audit'].items():
        audits[k] = {n: row[n] for n in ("status", "p", "metrics", "fail", "error") if n in row}
        audits[k]["violations"] = {name: rule for name, rule in row.get("checks", {}).items()
                                    if not rule['ok']}
        if row.get("slots"):
            audits[k]['duration_min'] = {w: v["duration"] for w, v in row["slots"].items()}
        changes[k] = {n: row[n] for n in ("to_best", "fewest_edits", "best_minus_original") if n in row}
    plan = {k: a[k] for k in ("best", "alternate", "ties", "alternate_ties",
                                     "one_at_a_time", "single_move_count", "single_moves") if k in a}
    return clean(dict(audit=audits, search=search, plan=plan, changes=changes))


def _norm(x):
    if isinstance(x, str):
        need(x.strip(), "empty factor level")
        return x
    if type(x) is int:
        return x
    return q(x)


def solve(domain, drafts, assess, rank, pareto=None, *, units=None, sources=None,
          cross=None, limit=100000, currency="CNY", expected=3, budget_rule=None):
    """
    assess(p, r) adds all hard checks, returns numeric metrics.
    cross(p) optionally supplies independently derived metrics, and 'ok' for feasibility.
    rank: lexicographic, '-' maximizes. pareto: two signed terms, no scalarization.
    """
    need(domain and drafts is not None and rank and callable(assess), "missing model")
    need(expected is None or len(drafts) == expected, "preserve all original version IDs")
    need(all(isinstance(d, str) and d.strip() for d in drafts), "missing version ID")
    need(pareto is None or len(pareto) == 2, "pareto requires two signed terms")
    names = tuple(domain)
    need(all(isinstance(v, (list, tuple, range)) for v in domain.values()), "use ordered axes")
    total = math.prod(map(len, domain.values()))
    need(0 < total <= limit, f"{total} points outside 1..{limit}, inspect domain or partition")
    axis = {k: tuple(_norm(v) for v in values) for k, values in domain.items()}
    need(all(len(set(v)) == len(v) for v in axis.values()), "duplicated level")
    if units is not None:
        need(all(units.get(k) for k in names), "missing axis units")
    need(all(isinstance(k, str) and k for k in names), "use nonempty factor names")
    need(isinstance(rank, (list, tuple)) and
         (pareto is None or isinstance(pareto, (list, tuple))), "use ordered objective lists")
    allowed = {k: set(v) for k, v in axis.items()}

    def params(x):
        return dict(zip(names, x))

    budget = set()

    def evaluate(p, on_grid):
        rec = Ledger()
        metrics = assess(dict(p), rec)
        need(isinstance(metrics, dict) and metrics and rec.tests, "missing metric or test")
        for name in metrics.keys() & p.keys():
            need(metrics[name]==p[name], f"conflicting metric and factor: {name}")
        metrics = {k: q(v) for k, v in metrics.items()}
        if rec.charges:
            need(metrics.get('cost', rec.total) == rec.total, "cost and charges disagree")
            need('cost' not in p, "automatic cost shadows factor")
            metrics['cost'] = rec.total
        # No synthetic score for an already excluded, unmeasured setting.
        # Missing objectives on an otherwise eligible setting still block certification.
        if all(v["ok"] for v in rec.tests.values()):
            _key(metrics, p, rank)
            _key(metrics, p, pareto or [])
        if units is not None:
            need(all(units.get(k) for k in metrics), "missing metric units")
        if sources is not None:
            for rule in itertools.chain(rec.tests.values(), rec.charges.values(), rec.windows.values()):
                need(sources.get(rule["src"]), f"source missing for {rule['src']}")
        if budget_rule is not None and on_grid:
            rule = rec.tests.get(budget_rule)
            need(rule and rule["op"] == "<=" and rule["value"] == metrics.get("cost"),
                 "budget_rule must name an inclusive total cost check")
            budget.add(rule["bound"])
            need(len(budget) == 1, "not a single common total cost cap")
        bad = [k for k, v in rec.tests.items() if not v['ok']]
        if on_grid and cross:
            other = cross(dict(p))
            need(isinstance(other, dict) and other, "empty independent check")
            for key, value in other.items():
                good = value is (not bad) if key == "ok" else metrics[key] == q(value)
                need(good, f"cross-check mismatch {key} at {p}. For ok return actual feasibility, or omit ok.")
        return dict(p=p, metrics=metrics, fail=bad, checks=rec.tests, charges=rec.charges,
                    slots=rec.windows)

    def project(x):
        r = evaluate(params(x), False)
        return dict(p=r['p'], metrics=r['metrics'])

    audits = {}
    for version, draft in drafts.items():
        need(isinstance(draft, dict), "draft must be a mapping")
        missing = [k for k in names if k not in draft or draft[k] is None]
        extra = sorted(set(draft) - set(names))
        issues = []
        p = {}
        for k in names:
            if k in missing:
                issues.append("missing:" + k)
            else:
                try:
                    p[k] = _norm(draft[k])
                    if p[k] not in allowed[k]:
                        issues.append("domain:" + k)
                except (ValueError, TypeError, ZeroDivisionError):
                    issues.append("invalid:" + k)
        issues.extend("unmapped:" + k for k in extra)
        a = dict(p=draft, fail=issues, status="unknown")
        if not missing and not extra and len(p) == len(names):
            try:
                detail = evaluate(p, False)
                issues += detail['fail']
                a.update(detail, fail=issues, status="reject" if issues else "feasible")
            except (ValueError, KeyError, TypeError, ArithmeticError) as e:
                a['error'] = str(e)
                if issues:
                    a['status'] = "reject (incomplete arithmetic)"
        audits[version] = a

    failures = Counter()
    patterns = {}
    evidence = hashlib.sha256()
    feasible = []
    for x in itertools.product(*axis.values()):
        p = params(x)
        try:
            row = evaluate(p, True)
            bad = row["fail"]
            failures.update(bad)
            if bad:
                patterns.setdefault(frozenset(bad), p)
            else:
                key = _key(row["metrics"], p, rank)
                pair = _key(row["metrics"], p, pareto or [])
                feasible.append((key, pair, x))
            evidence.update((repr((x, sorted(row['metrics'].items()), sorted(bad))) + '\n').encode())
        except (ValueError, TypeError, ArithmeticError, LookupError) as e:
            raise ValueError(f"unresolved grid row {p}: {e}; no optimum certified") from e

    feasible.sort(key=lambda z: z[0])
    out = dict(status="computed" if feasible else "infeasible", total=total,
               feasible=len(feasible), rejected=total-len(feasible), failures=dict(failures),
               rank=rank, pareto_axes=pareto, units=units or {}, currency=currency,
               sources=sources or {}, audit=audits, grid_sha256=evidence.hexdigest(),
               cross_rows=total if cross else 0, best=None, alternate=None)
    if not feasible:
        out['conflict_witnesses'] = _conflict(patterns)
        if budget_rule is not None:
            out["budget_thresholds"] = tighter_cap(out, next(iter(budget)))
        return out
    winner = feasible[0][2]
    best = evaluate(params(winner), False)
    out['best'] = best
    out['ties'] = sum(k == feasible[0][0] for k, _, _ in feasible)
    if len(feasible) > 1:
        out['alternate'] = project(feasible[1][2])
        out["alternate_ties"] = [project(x) for k, _, x in feasible[2:] if k == feasible[1][0]]
    if pareto:
        front = _front(feasible)
        out['front'] = [project(x) for _, _, x in front]
    if budget_rule is not None:
        out["budget_thresholds"] = tighter_cap(out, next(iter(budget)))
    # Joint moves are not included. Calculate changes from rows instead of hand-copying.
    allowed_moves = {k: {best["p"][k]} for k in names}
    details = []
    move_count = 0
    for _, _, x in feasible:
        diff = [i for i, (a, b) in enumerate(zip(x, winner)) if a != b]
        if len(diff) == 1:
            i = diff[0]
            allowed_moves[names[i]].add(x[i])
            move_count += 1
            if move_count <= 32:
                details.append(dict(axis=names[i], to=x[i], metrics=project(x)["metrics"]))
    out["single_move_count"] = move_count
    if move_count <= 32:
        out["single_moves"] = details
    out["one_at_a_time"] = {k: [v for v in axis[k] if v in vals] for k, vals in allowed_moves.items()}
    for version, audit in audits.items():
        before = audit.get("p", drafts[version])
        audit['to_best'] = {k: [before.get(k), val] for k, val in best['p'].items()
                            if val != before.get(k)}
        if audit.get("metrics"):
            audit["best_minus_original"] = {k: best["metrics"][k]-v for k,v in audit["metrics"].items()
                                             if k in best["metrics"]}
        if audit['status'].startswith("reject"):
            def distance(row):
                return sum(before.get(k) != v for k, v in zip(names, row[2]))
            near = min(feasible, key=distance)
            audit['fewest_edits'] = dict(count=distance(near), **project(near[2]))
    return out
