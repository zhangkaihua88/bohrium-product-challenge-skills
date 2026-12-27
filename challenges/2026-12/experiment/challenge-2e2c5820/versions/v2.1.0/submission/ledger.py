"""Offline arithmetic helpers. All strings and data must be mapped by the reviewer."""
from fractions import Fraction
from itertools import combinations, product
from math import ceil, prod


def _amount(x):
    if isinstance(x, bool):
        raise ValueError("boolean amount")
    q = Fraction(str(x))
    if q < 0:
        raise ValueError("negative amount")
    return q


def _num(q):
    return int(q) if q.denominator == 1 else float(q)


def bill(lines, cap=None):
    """Each independent invoice row: [label, demand, unit size, price, stock=0, fixed if bought=0]."""
    total, detail = Fraction(0), {}
    for row in lines:
        if len(row) not in (4, 5, 6):
            raise ValueError("expected 4..6 fields per line")
        name = row[0]
        if not isinstance(name, str) or not name or name in detail:
            raise ValueError("missing/duplicate charge label")
        qty, unit, price, stock, fixed = map(_amount, list(row[1:]) + [0] * (6-len(row)))
        if not unit:
            raise ValueError("zero unit size")
        count = ceil(max(qty-stock, 0)/unit)
        cost = price*count + (fixed if count else 0)
        detail[name] = dict(units=count, left=_num(stock+count*unit-qty), cost=_num(cost))
        total += cost
    if not detail:
        raise ValueError("no charge lines")
    margin = None if cap is None else _amount(cap)-total
    return dict(lines=detail, total=_num(total), margin=None if margin is None else _num(margin),
                within=None if margin is None else margin >= 0)


def limits(rows):
    """[rule, actual, relation, threshold, unit, source]. Positive margin is headroom."""
    detail, violated, pending, binding = {}, [], [], []
    for name, got, op, target, unit, source in rows:
        if not name or name in detail or op not in {"<", "<=", ">", ">=", "=", "in"}:
            raise ValueError("bad or duplicate rule")
        margin = None
        if got is None or target is None or not source or not unit:
            ok = None
        elif op == "in":
            if not isinstance(target, (tuple, list, set)) or not target:
                raise ValueError("expected explicit nonempty finite set")
            ok = any(type(got) is type(x) and got == x for x in target)
        elif op == "=" and (isinstance(got, (str, bool)) or isinstance(target, (str, bool))):
            ok = type(got) is type(target) and got == target
        else:
            if isinstance(got, bool) or isinstance(target, bool):
                raise ValueError("boolean is not a numeric limit")
            a, b = Fraction(str(got)), Fraction(str(target))
            delta = a-b if op.startswith(">") else b-a
            if op == "=":
                delta = -abs(delta)
            ok = delta > 0 if op in {"<", ">"} else delta >= 0
            margin = _num(delta)
        if ok is False:
            violated.append(name)
        elif ok is None:
            pending.append(name)
        elif margin == 0:
            binding.append(name)
        detail[name] = dict(ok=ok, margin=margin, unit=unit, source=source)
    if not detail:
        raise ValueError("no constraints")
    return dict(lines=detail, violated=violated, pending=pending, binding=binding)


def _tick(n):
    if type(n) is not int or n < 0:
        raise ValueError("use nonnegative integer time ticks in one unit")
    return n


def _ids(x):
    seq = x.split() if isinstance(x, str) else list(x)
    if any(not isinstance(i, str) or not i for i in seq) or len(set(seq)) != len(seq):
        raise ValueError("bad/duplicate id")
    return tuple(seq)


def units(groups, repeats=1, reserve=0):
    """Number of distinct units by disjoint group; paired groups need their own independent pair count."""
    if not groups or any(_tick(v) == 0 for v in groups.values()) or _tick(repeats) == 0:
        raise ValueError("positive integer group counts and technical repeats required")
    n = sum(groups.values())
    return dict(items=n, reads=n*repeats, required_stock=n+_tick(reserve))


def _model(book, jobs, due):
    _tick(due)
    slots, tasks = {}, {}
    for r, windows in book.items():
        spans = sorted((_tick(a), _tick(b)) for a, b in windows)
        if any(a >= b or (i and a < spans[i-1][1]) for i, (a, b) in enumerate(spans)):
            raise ValueError("invalid/overlapping windows: "+str(r))
        slots[r] = spans
    for row in jobs:
        if len(row) not in (4, 5, 6):
            raise ValueError("job = [id, duration, resources, predecessors, release?, deadline?]")
        j, d, use, after, start, end = list(row) + [0, due][len(row)-4:]
        if not isinstance(j, str) or not j or j in tasks or not _tick(d):
            raise ValueError("bad/duplicate job or duration")
        use, after = _ids(use), _ids(after)
        absent = set(use)-set(slots)
        if absent:
            raise ValueError("unconfirmed calendar: "+str(sorted(absent)))
        tasks[j] = d, use, after, _tick(start), min(_tick(end), due)
    if not tasks:
        raise ValueError("no jobs")
    left = set(tasks)
    while left:
        ready = {j for j in left if all(p in tasks and p not in left for p in tasks[j][2])}
        if not ready:
            raise ValueError("cycle or missing predecessors: "+str(sorted(left)))
        left -= ready
    return slots, tasks


def verify(book, jobs, due, spans):
    """Independent audit of a concrete witness. Returns [] iff all modeled obligations hold."""
    slots, tasks = _model(book, jobs, due)
    if set(tasks) != set(spans):
        return ["job set differs"]
    used, errors = {r: [] for r in slots}, []
    for j, (d, use, after, start, end) in tasks.items():
        a, b = map(_tick, spans[j])
        if b-a != d or a < start or b > end:
            errors.append(j+":duration/release/deadline")
        for p in after:
            if spans[p][1] > a:
                errors.append(j+":dependency "+p)
        for r in use:
            if not any(x <= a and b <= y for x, y in slots[r]):
                errors.append(j+":outside "+r)
            used[r].append((a, b, j))
    for r, rows in used.items():
        rows.sort()
        for t, u in zip(rows, rows[1:]):
            if t[1] > u[0]:
                errors.append(r+":collision "+t[2]+" "+u[2])
    return errors


def _first(slots, task, spans, free):
    d, use, after, start, end = task
    release = max([start] + [spans[p][1] for p in after] + [free.get(r, 0) for r in use])
    # Any earliest common start occurs at release or some calendar opening.
    tests = {release} | {a for r in use for a, b in slots[r] if a >= release}
    widths = []
    for a in sorted(tests):
        stop = min([end] + [next((y for x, y in slots[r] if x <= a < y), a) for r in use])
        if stop-a >= d:
            return a, None
        widths.append(max(0, stop-a))
    return None, dict(ready=release, need=d, longest=max(widths), gap=d-max(widths))


def schedule(book, jobs, due, limit=20000):
    """Search nonpreemptive calendars by ordered starts. Unit resource per name, no cross-slot jobs."""
    jobs = list(jobs)
    slots, tasks = _model(book, jobs, due)
    if _tick(limit) == 0 or len(tasks) > 250:
        raise ValueError("positive limit, at most 250 jobs")
    # A predecessor must finish before its latest possible successor start.
    # The bound ignores resource contention, so it can only be optimistic.
    ends = {j:t[4] for j,t in tasks.items()}
    starts = {}
    while len(starts) < len(tasks):
        for j,(d,use,after,start,end) in tasks.items():
            if j not in starts and all(p in starts for p in after):
                starts[j] = max([start]+[starts[p]+tasks[p][0] for p in after])
    for j in reversed(starts):
        d,use,after,start,end = tasks[j]
        for p in after:
            ends[p] = min(ends[p], ends[j]-d)
    floor = max(starts[j]+t[0] for j,t in tasks.items())
    for r in slots:
        consumers = [j for j,t in tasks.items() if r in t[1]]
        if consumers:
            opened = slots[r][0][0] if slots[r] else 0
            available = max(opened,min(starts[j] for j in consumers))
            floor = max(floor, available + sum(tasks[j][0] for j in consumers))
    count, cut, best, finish, example = 0, False, {}, due+1, None
    memo = set()

    def visit(spans, free):
        nonlocal count, cut, best, finish, example
        if count >= limit:
            cut = True
            return
        count += 1
        time = max((b for a, b in spans.values()), default=0)
        if time >= finish:
            return
        if len(spans) == len(tasks):
            best, finish = spans, time
            return
        key = tuple(sorted((j, b) for j, (a, b) in spans.items()))
        if key in memo:
            return
        memo.add(key)
        choices = []
        for j, task in tasks.items():
            d, use, after, start, end = task
            if j in spans or any(p not in spans for p in after):
                continue
            a, reason = _first(slots, task, spans, free)
            if a is not None and a+d > ends[j]:
                reason = dict(ready=a, need=d, finish_by=ends[j], gap=a+d-ends[j])
                a = None
            if a is None:
                if example is None:
                    example = dict(job=j, prefix=spans, **reason)
                return
            choices.append((ends[j]-d-a, a, j, d, use))
        for _, a, j, d, use in sorted(choices):
            if cut or finish == floor:
                return
            visit({**spans, j: [a, a+d]}, {**free, **{r: a+d for r in use}})
    visit({}, {})
    result = dict(state="fits" if best else ("unknown" if cut else "blocked"),
                  nodes=count, complete=not cut)
    if not best:
        result["example_branch_only"] = example
        return result
    bad = verify(slots, jobs, due, best)
    if bad:
        raise RuntimeError(str(bad))
    # Backward pass fixes the witness's resource order and chosen windows.
    latest, nxt, slack = {}, {}, {}
    for j in sorted(best, key=lambda j: best[j][0], reverse=True):
        a, b = best[j]
        d, use, after, start, end = tasks[j]
        bounds = [end]+[latest[q] for q in latest if j in tasks[q][2]]
        for r in use:
            bounds += [min(nxt.get(r, due), next(y for x, y in slots[r] if x <= a and b <= y))]
        latest[j] = min(bounds)-d
        slack[j] = latest[j]-a
        for r in use:
            nxt[r] = latest[j]
    result.update(spans=best, finish=finish, due_margin=due-finish, fixed_order_slack=slack)
    return result


def sweep(domain, evaluate, limit=50000):
    """evaluate(parameter_dict) returns a list of violation codes. [] means modeled pass only."""
    if not domain or _tick(limit) == 0:
        raise ValueError("finite nonempty domain and positive limit required")
    values = [tuple(v) for v in domain.values()]
    if any(not v for v in values):
        raise ValueError("empty dimension")
    total, tested, failures, feasible, witnesses = prod(map(len, values)), 0, {}, 0, []
    for point in product(*values):
        if tested == limit:
            break
        row = dict(zip(domain, point))
        issues = evaluate(row)
        if not isinstance(issues, (list, tuple)) or any(not isinstance(i, str) or not i for i in issues):
            raise ValueError("expected list of violation codes")
        tested += 1
        for code in sorted(set(issues)):
            failures[code] = failures.get(code, 0)+1
        if not issues:
            feasible += 1
            if feasible <= 5:
                witnesses.append(row)
    return dict(total=total, tested=tested, complete=tested == total, passes=feasible,
                failures=failures, first_five=witnesses)


def resume(book, jobs, due, *, approved, changed, recover, rates, paid, cap, limit=128):
    """Small paused DAG. Only if the contract requires invalidating all downstream outputs.
    Recoverable receipts may be secured before time zero. Costs per resource per tick.
    """
    if not _tick(limit):
        raise ValueError("positive evidence search limit required")
    jobs = list(jobs)
    # Missing calendars on work already completed must not block safe reuse.
    if any(len(row) not in (4,5,6) for row in jobs):
        raise ValueError("check job rows")
    resources = {r for row in jobs for r in _ids(row[2])}
    _, tasks = _model({r:book.get(r,[]) for r in resources}, jobs, due)
    ok, changed, recover = (set(_ids(x)) for x in (approved,changed,recover))
    if (ok | changed | recover)-tasks.keys() or ok & recover:
        raise ValueError("unknown or contradictory evidence identifiers")
    common, budget = _amount(paid), _amount(cap)

    def evaluate(extra):
        redo = (set(tasks)-(ok | set(extra))) | changed
        while True:
            pending = {j for j in tasks if j not in redo and redo.intersection(tasks[j][2])}
            if not pending:
                break
            redo.update(pending)
        rows = []
        total = common
        for j,(d,use,after,a,b) in tasks.items():
            if j in redo:
                rows.append([j,d,use,[p for p in after if p in redo],a,b])
                if any(rates.get(r) is None for r in use):
                    raise ValueError("missing resource rate for "+j)
                total += sum(_amount(rates[r])*d for r in use)
        time = schedule(book,rows,due) if rows else dict(state="fits",spans={},finish=0,complete=True)
        state = "blocked" if total > budget else time["state"]
        return dict(need=list(extra), todo=[r[0] for r in rows], remaining=rows, cost=_num(total),
                    margin=_num(budget-total), time=time, state=state)

    now = evaluate(())
    tested, tied, uncertain = 1, [], False
    if now["state"] == "fits":
        return dict(now=now, decision="fits", options=[], tested=tested)
    if now["state"] == "unknown":
        return dict(now=now, decision="unknown", options=[], tested=tested)
    docs = sorted(recover-changed)
    for size in range(1,len(docs)+1):
        for subset in combinations(docs,size):
            if tested >= limit:
                return dict(now=now, decision="unknown", options=tied, tested=tested)
            item = evaluate(subset)
            tested += 1
            if item["state"] == "fits":
                tied.append(item)
            if item["state"] == "unknown":
                uncertain = True
        if tied or uncertain:
            break
    result = "unknown" if uncertain else "conditional" if tied else "blocked"
    return dict(now=now, decision=result, options=tied, tested=tested)
