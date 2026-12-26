"""Per-statement evidence, constrained designs and compact public views. No model or network."""
from decimal import Decimal
from fractions import Fraction
import re
from materials import clean, need


def number(x):
    need(not isinstance(x, bool), 'numeric operand required')
    d = Decimal(str(x))
    need(d.is_finite(), 'finite numbers only')
    return d


def readings(span):
    for raw in re.findall(r'(?<![\d.])[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+-]?\d+)?', clean(span['quote'])):
        yield number(raw.replace('−', '-'))


def cite(item, ids, matrix):
    """Optional 1-based span indices prevent unrelated quotes from following a claim."""
    selectors = item.get('spans', {})
    need(isinstance(selectors, dict) and not set(selectors)-set(ids), 'spans must point to a cited ID')
    map_at = {}
    for rid in ids:
        row = matrix[rid]
        evidence = row['evidence']
        picks = selectors.get(rid, list(range(1, len(evidence)+1)))
        if type(picks) is int:
            picks = [picks]
        need(isinstance(picks, list) and picks and all(type(i) is int and 1 <= i <= len(evidence) for i in picks),
             'spans for '+rid+' need 1-based quote numbers')
        coords = []
        for i in dict.fromkeys(picks):
            span = evidence[i-1]
            a, b = span['lines']
            loc = span['at']+':L'+str(a)+('-'+str(b) if a != b else '')
            coords.append(row['step']+'#'+str(i)+' '+loc)
        map_at[rid] = coords
    return map_at


def difference(spec, locations, matrix):
    """Bind each raw operand to its own exact quotation, including cross-paper contrasts."""
    values = []
    for side in ('left', 'right'):
        rid, i, raw = spec[side]
        need(rid in locations and type(i) is int and any(
            loc.startswith(matrix[rid]['step']+'#'+str(i)+' ') for loc in locations[rid]),
            side+' operand outside selected spans')
        value = number(raw)
        need(value in set(readings(matrix[rid]['evidence'][i-1])),
             side+' operand absent from selected span '+rid+'#'+str(i))
        values.append(value)
    scale = number(spec.get('scale', 1))
    need(scale > 0 and spec.get('meaning') and spec.get('unit'), 'difference needs meaning, unit and positive scale')
    return dict(spec, formula='(left - right) * scale', delta=float((values[0]-values[1])*scale))


def capacities(scenarios):
    """Independent linear resource ceilings. Integer floors are computed exactly."""
    need(isinstance(scenarios, list) and scenarios, 'budgets must be a non-empty list')
    results = []
    for scenario in scenarios:
        need(scenario.get('scenario') and scenario.get('unit') and scenario.get('resources'),
             'budget needs scenario, unit and resources')
        bounds = []
        for r in scenario['resources']:
            cap, fixed = number(r['available']), number(r.get('fixed', 0))
            per = r['per_unit']
            factors = per if isinstance(per, list) else [per]
            need(factors and cap >= 0 and fixed >= 0 and r.get('name'), 'check resource and nonnegative amounts')
            unit = Decimal(1)
            for x in factors:
                need(number(x) > 0, 'positive per_unit factors required')
                unit *= number(x)
            n = max(0, (Fraction(cap)-Fraction(fixed)) // Fraction(unit))
            bounds.append(dict(r, cost_per_unit=float(unit), capacity=n, fixed_affordable=fixed <= cap))
        n = min(r['capacity'] for r in bounds)
        result = dict(scenario, resources=bounds, max_complete_units=n,
                      bottlenecks=[r['name'] for r in bounds if r['capacity']==n])
        for r in bounds:
            used = number(r.get('fixed', 0)) + n*number(r['cost_per_unit'])
            r['balance_at_max'] = float(number(r['available'])-used)
        if 'target' in scenario:
            t = scenario['target']
            need(type(t) is int and t>0, 'target needs a positive number of whole units')
            result.update(target_feasible=n>=t, shortfall_units=max(0,t-n))
        results.append(result)
    return results


def identity(key, value):
    s = clean(value).casefold()
    return re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', s) if key=='doi' else s


def succinct_log(log):
    """Retain all actual parameters, returns and retries. A step names a source only once."""
    rows = []
    for entry in log:
        row = dict(entry)
        if 'groups' in row:
            row.pop('first_match_per_group', None)
            if row.get('origin')==row.get('step'):
                row.pop('origin')
            if not row.get('within'):
                row.pop('within', None)
        if 'sha256' in row:
            for key in ('empty_units', 'failures'):
                if not row.get(key):
                    row.pop(key, None)
        rows.append(row)
    return rows


def compact(data, aliases, rules, required, closed):
    """Keep material references in the matrix. Full machine diagnostics remain in work/."""
    out = dict(data)
    explicit = set(rules)|required
    if not closed:
        for key in ('dependence','discordance','leave_one_unit_out'):
            if key not in explicit:
                out.pop(key, None)
        if not out.get('limits') and 'limits' not in explicit:
            out.pop('limits', None)
        for alias, original in aliases.items():
            if alias in explicit and original not in explicit and original in out:
                out.pop(original, None)
    for key in list(out):
        source = aliases.get(key,key)
        if source=='search_log':
            out[key] = succinct_log(out[key])
        if source=='evidence_matrix':
            matrix = []
            for row in out[key]:
                item = dict(row)
                if row.get('original_id')==row.get('record_id'):
                    item.pop('original_id', None)
                if row.get('id')==row.get('record_id'):
                    item.pop('id', None)
                if row.get('ref')==row.get('record'):
                    item.pop('ref', None)
                if 'search_log' in out and (not closed or 'search_log' in explicit):
                    item.pop('sha256',None)
                matrix.append({k:v for k,v in item.items() if v is not None})
            out[key] = matrix
    return out
