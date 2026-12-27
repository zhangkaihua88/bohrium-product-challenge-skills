"""Assay Trail 2.1.0. Deterministic replay on bounded local snapshots."""
import argparse
import collections
import contextlib
import csv
import hashlib
import io
import itertools
import json
import math
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import statistics as stat
import sys
import tempfile
import xml.etree.ElementTree as ET

from chart import make_svg

VERSION = '2.1.0'
LIMIT = 50000
DB = {'.db', '.sqlite', '.sqlite3', '.db3'}
DATA = DB | {'.csv', '.tsv', '.txt', '.data', '.json', '.jsonl', '.xls', '.xlsx'}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def js(x, indent=None):
    return json.dumps(x, ensure_ascii=False, allow_nan=False, indent=indent)


def load(path):
    def unique(items):
        check(len(dict(items)) == len(items), 'Duplicate JSON keys')
        return dict(items)
    return json.loads(path.read_text('utf-8-sig'), object_pairs_hook=unique)


def save(path, data):
    path.write_text(js(data, 2) + '\n', 'utf-8')


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(65536), b''):
            h.update(block)
    return h.hexdigest()


def source(root, name):
    p = (root / name).resolve()
    check(root.resolve() in p.parents and not Path(name).is_absolute(), 'Use relative input paths')
    if not p.is_file():
        raise FileNotFoundError(name)
    return p


def rows_to_csv(file, columns, rows):
    with file.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, columns, lineterminator='\n')
        writer.writeheader()
        for row in rows:
            writer.writerow({k: js(v) if isinstance(v, (dict, list)) else v for k, v in row.items()})


@contextlib.contextmanager
def connect(path):
    check(not any(Path(str(path)+s).exists() for s in ('-wal', '-journal')),
          'Database has a live journal. Request a consistent standalone backup.')
    db = sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True, timeout=2)
    try:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        ticks = iter(range(5000))
        db.set_progress_handler(lambda: next(ticks, None) is None, 10000)
        yield db
    finally:
        db.close()


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def schema(db):
    tables = {}
    for name, typ, ddl in db.execute(
            "SELECT name,type,sql FROM sqlite_master WHERE type IN ('table','view') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"):
        q = quote(name)
        item = {'kind': typ, 'ddl': ddl, 'fk': list(db.execute('PRAGMA foreign_key_list('+q+')'))}
        if typ == 'table' and 'VIRTUAL TABLE' not in (ddl or '').upper():
            item['rows'] = db.execute('SELECT COUNT(*) FROM '+q).fetchone()[0]
        tables[name] = item
    return tables


def read_db(path, p):
    with connect(path) as db:
        tables = schema(db)
        if 'sql' in p:
            sql = p['sql']
            check(sql.lstrip().split()[0].lower() in ('select', 'with'), 'Expected SELECT or WITH')
        else:
            table = p.get('table')
            check(table in tables, 'Choose table or sql from '+str(list(tables)))
            sql = 'SELECT * FROM ' + quote(table)
        params = p.get('params', [])
        allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
                   getattr(sqlite3, 'SQLITE_RECURSIVE', 33)}
        denied = {'load_extension', 'readfile', 'writefile', 'edit', 'fts3_tokenizer'}
        def auth(op, a, b, *args):
            if op in allowed and not (op == sqlite3.SQLITE_FUNCTION and (b or '').lower() in denied):
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY
        db.set_authorizer(auth)
        explain = list(db.execute('EXPLAIN QUERY PLAN ' + sql, params))
        cursor = db.execute(sql, params)
        columns = [x[0] for x in cursor.description]
        rows = cursor.fetchmany(LIMIT+1)
        info = {'schema': tables, 'sql': sql, 'params': params, 'query_plan': explain}
        if 'base_table' in p:
            entity = tables[p['base_table']]
            check(entity.get('rows') == len(rows), 'Base table / query size differs; check join or filter')
            check(p.get('locator') in columns, 'Use a unique source locator for join validation')
        return columns, rows, info


def at(obj, key):
    for k in key.split('.') if key else []:
        obj = obj[int(k)] if isinstance(obj, list) else obj[k]
    return obj


def read_table(path, p):
    ext = path.suffix.lower()
    info = {}
    if ext in DB:
        names, rows, info = read_db(path, p)
    elif ext in {'.json', '.jsonl'}:
        body = (load(path) if ext == '.json' else
                [json.loads(x) for x in path.read_text('utf-8-sig').splitlines() if x.strip()])
        records = at(body, p.get('key', ''))
        check(isinstance(records, list) and records, 'Choose a nonempty JSON array via key')
        if all(isinstance(row, dict) for row in records):
            names = list(dict.fromkeys(k for row in records for k in row))
            rows = [[row.get(k) for k in names] for row in records]
            info['absent_keys'] = {k: sum(k not in r for r in records) for k in names}
        else:
            names, rows = p['headers'], records
    else:
        if ext in {'.xls', '.xlsx'}:
            import pandas as pd
            table = pd.read_excel(path, header=None, dtype=object, keep_default_na=False,
                                  sheet_name=p.get('sheet', 0))
            cells = table.values.tolist()
            info['pandas'] = pd.__version__
        else:
            sep = p.get('delimiter', '\t' if ext == '.tsv' else ',')
            with path.open(encoding=p.get('encoding', 'utf-8-sig'), newline='') as f:
                cells = list(itertools.islice(csv.reader(f, delimiter=sep, strict=True), LIMIT+2))
            info.update(delimiter=sep, encoding=p.get('encoding', 'utf-8-sig'))
        check(cells, 'Empty table')
        names = p['headers'] if 'headers' in p else cells.pop(0)
        rows = [r for r in cells if r]
        info['blank_records_skipped'] = len(cells) - len(rows)
        check(len(cells) <= LIMIT, 'Input exceeds record limit')
    check(len(rows) and len(rows) <= LIMIT, 'Empty table or over record limit')
    check(names and all(isinstance(n, str) and n.strip() for n in names)
          and len(set(names)) == len(names), 'Empty or duplicate header; use explicit aliases')
    records = []
    for i, r in enumerate(rows, 1):
        check(isinstance(r, (list, tuple)) and len(r) == len(names), f'Width mismatch at record {i}')
        check(all(x is None or isinstance(x, (int, str, float, bool)) for x in r),
              f'Non-scalar field at record {i}. Select or flatten explicitly.')
        records.append(dict(zip(names, r)))
    if p.get('locator'):
        locs = [str(r[p['locator']]) if r[p['locator']] is not None else '' for r in records]
        check(all(x.strip() for x in locs) and len(set(locs)) == len(locs),
              'Locator is missing or not unique; check join multiplication')
    return names, records, info


def inspect(root):
    for f in sorted(root.rglob('*')):
        if not f.is_file() or f.is_symlink():
            continue
        ext = f.suffix.lower()
        data = dict(path=f.relative_to(root).as_posix(), bytes=f.stat().st_size, sha256=digest(f))
        try:
            if ext in DB:
                with connect(f.resolve()) as db:
                    data['schema'] = schema(db)
                    for table,details in data['schema'].items():
                        if details.get('rows'):
                            details['sample']=[[None if v is None else str(v)[:70] for v in row]
                                               for row in db.execute('SELECT * FROM '+quote(table)+' LIMIT 2')]
            elif ext == '.json':
                j = load(f)
                if isinstance(j, dict):
                    data.update(keys=list(j), case_id=j.get('case_id'), output_contract=j.get('output_contract'))
                    data['arrays'] = {k: len(v) for k, v in j.items() if isinstance(v, list)}
                else:
                    data.update(length=len(j), sample=str(j[:1])[:450])
            elif ext in {'.xls', '.xlsx'}:
                import pandas as pd
                data['sheets'] = pd.ExcelFile(f).sheet_names
            elif ext in DATA or ext in {'.md', '.yaml', '.yml'}:
                with f.open(encoding='utf-8-sig') as src:
                    data['preview'] = src.read(900)
        except Exception as e:
            data['warning'] = str(e)
        print(js(data))


def keys_used(contract):
    if isinstance(contract, dict):
        if 'required' in contract and isinstance(contract['required'], list):
            return keys_used(contract['required'])
        for alias in ('fields', 'required_fields', 'properties'):
            if isinstance(contract.get(alias), (list, dict)):
                return keys_used(contract[alias])
        return list(contract)
    if isinstance(contract, list):
        return [v if isinstance(v, str) else v.get('name', v.get('key', '')) for v in contract
                if isinstance(v, (str, dict))]
    return []


def contract_gaps(value, spec, prefix=''):
    gaps = []
    if isinstance(spec, dict) and spec.get('type') in ('object', 'array', 'number', 'integer', 'boolean', 'string'):
        t = spec['type']
        if not isinstance(value, {'object':dict, 'array':list, 'number':(int,float), 'integer':int,
                                  'boolean':bool,'string':str}[t]):
            return [prefix + ' (type)']
        if t == 'array':
            spec = [spec.get('items', '')]
        elif t != 'object':
            return []
    if isinstance(spec, list) and len(spec)==1 and isinstance(spec[0], dict) and isinstance(value, list):
        for n, member in enumerate(value):
            gaps.extend(contract_gaps(member, spec[0], prefix+str(n)+'.'))
    elif isinstance(spec, dict) and isinstance(value, dict):
        for k in keys_used(spec):
            if not k:
                continue
            if k not in value or value[k] in (None, '', [], {}):
                gaps.append(prefix+k)
            else:
                gaps.extend(contract_gaps(value[k], spec.get('properties', spec).get(k), prefix+k+'.'))
    elif isinstance(spec,dict) and spec and not isinstance(value,dict):
        gaps.append(prefix+' (expected object)')
    elif isinstance(spec,list) and spec and isinstance(spec[0],dict) and not isinstance(value,list):
        gaps.append(prefix+' (expected array)')
    return gaps


def resolve(node, facts):
    if isinstance(node, str) and node.startswith('$.'):
        return at(facts, node[2:])
    if isinstance(node, list):
        return [resolve(item, facts) for item in node]
    if isinstance(node, dict):
        if '$map' in node:
            items = resolve(node['$map'], facts)
            check(isinstance(items,list), 'Expected list in $map')
            return [{key: at(item,path) for key,path in node['columns'].items()} for item in items]
        return {k: resolve(v, facts) for k, v in node.items()}
    return node


def fmt(x):
    return '—' if x is None else format(x, '.7g')


def cell(x):
    return str(x).replace('|', r'\|').replace('\n',' ').replace('<','&lt;')


def percentile(values, q):
    t = q * (len(values)-1)
    j = math.floor(t)
    return (1-(t-j))*values[j] + (t-j)*values[math.ceil(t)]


def numeric(v, col, spec, raw, missing):
    s = '' if v is None else str(v).strip()
    if not s or s in missing or s in spec.get('missing', []):
        return None, 'missing'
    try:
        x = float(s)
    except ValueError:
        return None, 'non_numeric'
    if 'unit_col' in spec:
        unit = str(raw[spec['unit_col']]).strip()
        factor = spec['factors'].get(unit)
        if factor is None:
            return None, 'unit_unmapped'
        check(isinstance(factor, (int, float)) and factor != 0, 'Bad conversion for '+col)
        x *= factor
    if not math.isfinite(x):
        return None, 'nonfinite'
    if ('min' in spec and x < spec['min']) or ('max' in spec and x > spec['max']):
        return None, 'outside_bounds'
    return x, None


def parse(p, names):
    settings = set('source encoding delimiter sheet headers key table sql params base_table locator '
                   'case_id references group id measures dedup missing filters bins required '
                   'correlations welch contrast notes bind expected_rows'.split())
    check(not set(p)-settings, 'Unknown options: '+str(set(p)-settings))
    cols = p['measures']
    check(isinstance(cols, dict) and cols, 'Choose at least one numeric measure')
    for k, spec in list(cols.items()):
        if isinstance(spec, str):
            cols[k] = spec = {'unit':spec}
        check(not set(spec)-set('unit unit_col factors min max missing label'.split()), 'Unknown measure option: '+k)
        if 'unit_col' in spec:
            check(spec['unit_col'] in names and spec.get('factors'), 'Missing conversion definition')
    used = list(cols) + [p[k] for k in ('group','id','locator') if k in p]
    check(all(x in names for x in used), 'Missing fields: '+str(set(used)-set(names)))
    check(not set(cols) & {'_record','_locator','_sample','_group','_flags'}, 'Reserved clean column')
    dedup = p.get('dedup', [])
    check(dedup == 'exact' or (isinstance(dedup, list) and set(dedup) <= set(names)),
          'dedup should be "exact" or a list of key columns')
    if 'bins' in p:
        b = p['bins']
        check('group' in p and sorted(set(b['cuts'])) == b['cuts'] and
              len(b['labels']) == len(b['cuts'])+1 and len(set(b['labels'])) == len(b['labels']), 'Invalid bins')
    check(set(p.get('required', [])) <= set(cols), 'Required measure absent')
    for spec in p.get('filters', []):
        check(spec['field'] in names and ('in' in spec or 'not_in' in spec), 'Invalid filter')
    return cols


def clean(records, columns, p):
    measures = parse(p, columns)
    missing = p.get('missing', ['NA', 'N/A', '?', 'NaN', 'null'])
    dedup = p.get('dedup', [])
    keys = ([k for k in columns if k != p.get('locator')] if dedup=='exact' else dedup)
    compare = [k for k in columns if k != p.get('locator')]
    clusters = collections.defaultdict(list)
    unique = collections.Counter()
    normal = lambda x: '' if x is None else str(x).strip()
    def payload(raw):
        return js([raw[k] for k in compare])
    for i, raw in enumerate(records, 1):
        unique[payload(raw)] += 1
        if keys:
            token = js([raw[k] for k in keys])
            clusters[token].append((i,payload(raw)))
    conflicts = {token for token, group in clusters.items() if len({item[1] for item in group}) > 1}
    count = collections.Counter(raw=len(records), extra=0, conflict=0, unlinked=0, filtered=0, invalid=0, kept=0)
    kept, audit = [], []
    issues = collections.Counter()
    for i, raw in enumerate(records, 1):
        location = raw[p['locator']] if 'locator' in p else i
        sample = normal(raw[p['id']]) if 'id' in p else str(i)
        group = normal(raw[p['group']]) if 'group' in p else 'All'
        base = dict(_record=i, _locator=location, _sample=sample, _group=group)
        row = dict(base, _flags=[])
        reasons, disposition = [], 'kept'
        if keys:
            token = js([raw[k] for k in keys])
            if dedup!='exact' and any(not normal(raw[k]) or normal(raw[k]) in missing for k in keys):
                disposition, reasons = 'conflict', ['missing_duplicate_key']
            elif token in conflicts:
                disposition, reasons = 'conflict', ['key_payload_conflict']
            elif clusters[token][0][0] != i:
                disposition, reasons = 'extra', ['repeat_of_record='+str(clusters[token][0][0])]
        if disposition == 'kept' and (not group or group in missing):
            disposition, reasons = 'unlinked', ['group_missing']
        if disposition == 'kept':
            for rule in p.get('filters', []):
                v = normal(raw[rule['field']])
                if ('in' in rule and v not in rule['in']) or v in rule.get('not_in', []):
                    disposition, reasons = 'filtered', ['filter:'+rule['field']]
                    break
        if disposition == 'kept':
            if 'bins' in p:
                import bisect
                b = p['bins']
                cut = bisect.bisect_left if b.get('right',False) else bisect.bisect_right
                try:
                    g = float(group)
                    if not math.isfinite(g):
                        raise ValueError()
                    row['_group'] = b['labels'][cut(b['cuts'], g)]
                except ValueError:
                    disposition, reasons = 'invalid', ['invalid_group_number']
            if 'id' in p and (not sample or sample in missing):
                disposition = 'invalid'
                reasons.append('missing_id')
            for name, spec in measures.items():
                value, issue = numeric(raw[name], name, spec, raw, missing)
                row[name] = value
                if issue:
                    reasons.append(name+':'+issue)
                    issues[reasons[-1]] += 1
            if not any(row[k] is not None for k in measures) or any(row[k] is None for k in p.get('required', [])):
                disposition = 'invalid'
        if disposition == 'kept':
            kept.append(row)
        count[disposition] += 1
        audit.append(dict(base, disposition=disposition, reasons=reasons, raw=raw))
    check(count['raw'] == sum(v for k,v in count.items() if k!='raw'), 'Flow mismatch')
    ids = collections.Counter(r['_sample'] for r in kept)
    qc = dict(raw_equal_excess=len(records)-len(unique), issues=dict(issues),
              repeated_ids={k:v for k,v in ids.items() if v>1}, raw_profiles={})
    for k in columns:
        cells = [normal(row[k]) for row in records]
        qc['raw_profiles'][k] = dict(distinct=len(set(cells)), missing=sum(not v or v in missing for v in cells))
    return kept, audit, dict(count), qc


def describe(pairs, name, spec, group, size, mark=False):
    """One denominator per measure. Keep flags separate from decisions."""
    xs = sorted(x for x,r in pairs)
    n = len(xs)
    obj = dict(group=group, field=name, unit=spec.get('unit',''), rows=size, n=n, missing=size-n)
    if n == 0:
        return dict(obj, mean=None, median=None, sd=None, reason='no_numeric_values')
    q1, median, q3 = (percentile(xs, q) for q in (.25, .5, .75))
    obj.update(mean=stat.fmean(xs), sd=stat.stdev(xs) if n>1 else None, min=xs[0], q1=q1, median=median,
               q3=q3, max=xs[-1], iqr=q3-q1, total=math.fsum(xs))
    if n >= 4:
        lo = q1 - 1.5*(q3-q1)
        hi = q3 + 1.5*(q3-q1)
        out = [r for x,r in pairs if x < lo or x > hi]
        trimmed = [x for x in xs if lo<=x<=hi]
        obj.update(fences=[lo,hi], flagged_records=[r['_record'] for r in out],
                   n_inside=len(trimmed), mean_inside=stat.fmean(trimmed) if trimmed else None)
        if mark:
            for r in out:
                r['_flags'].append(name)
    if n > 1:
        obj.update(loo_mean_range=[math.fsum(xs[:-1])/(n-1),math.fsum(xs[1:])/(n-1)])
    return obj


def compare(items, measure, left, right, welch, concerns):
    d = {r['group']:r for r in items if r['field']==measure}
    out = dict(field=measure, left=left, right=right, sign='left minus right')
    check(left != right, 'Contrast requires two distinct groups')
    if not d.get(left,{}).get('n') or not d.get(right,{}).get('n'):
        concerns.append('组别缺失或无有效值，无法比较 '+str((measure,left,right)))
        return dict(out, reason='empty_group')
    a,b = d[left],d[right]
    diff = a['mean']-b['mean']
    out.update(delta=diff, unit=a['unit'], n_left=a['n'], n_right=b['n'])
    if a.get('mean_inside') is not None and b.get('mean_inside') is not None:
        out['delta_inside'] = a['mean_inside'] - b['mean_inside']
    if a['n']>1 and b['n']>1:
        values = [m-b['mean'] for m in a['loo_mean_range']]+[a['mean']-m for m in b['loo_mean_range']]
        out['loo_delta_range'] = [min(values),max(values)]
    if welch:
        if a['n']<2 or b['n']<2 or (a['sd']==0 and b['sd']==0):
            concerns.append('Welch 不可估计，样本不足或零标准误 '+str((measure,left,right)))
            return dict(out, reason='insufficient_n_or_zero_se')
        try:
            from scipy.stats import t
        except ImportError:
            concerns.append('SciPy 缺失，Welch 仅返回均值差')
            return out
        v1 = a['sd']**2/a['n']
        v2 = b['sd']**2/b['n']
        se = math.sqrt(v1+v2)
        df = (v1+v2)**2 / (v1**2/(a['n']-1)+v2**2/(b['n']-1))
        margin = float(t.ppf(.975,df))*se
        out.update(test='Welch two-sided', t=diff/se, df=df, se=se,
                   p=float(2*t.sf(abs(diff/se),df)), ci95=[diff-margin,diff+margin])
    return out


def holm(items):
    level = 0
    for i,row in enumerate(sorted(items, key=lambda r:r.get('p',1.0))):
        if 'p' in row:
            level = max(level,min(1.,row['p']*(len(items)-i)))
            row.update(p_holm=level, family_size=len(items))


def association(rows, x, y, g):
    paired = [(r[x],r[y]) for r in rows if r[x] is not None and r[y] is not None]
    d = dict(group=g, x=x, y=y, n=len(paired))
    if len(paired)<2:
        return dict(d,reason='fewer_than_two_pairs')
    a,b = zip(*paired)
    if min(a)==max(a) or min(b)==max(b):
        return dict(d,reason='constant')
    ax,by = stat.fmean(a),stat.fmean(b)
    sxx = math.fsum((u-ax)**2 for u in a)
    syy = math.fsum((v-by)**2 for v in b)
    sxy = math.fsum((u-ax)*(v-by) for u,v in paired)
    r = max(-1.,min(1.,sxy/math.sqrt(sxx*syy)))
    def ranks(z):
        pos = collections.defaultdict(list)
        for i,t in enumerate(sorted(z),1):
            pos[t].append(i)
        scores = {k:stat.fmean(v) for k,v in pos.items()}
        return [scores[k] for k in z]
    return dict(d, pearson=r, spearman=stat.correlation(ranks(a),ranks(b)),
                ols_y_on_x=dict(slope=sxy/sxx, intercept=by-ax*sxy/sxx, r2=r*r))


def analyze(cleaned, qc, p, concerns):
    groups = collections.defaultdict(list)
    for row in cleaned:
        groups[row['_group']].append(row)
    fields = p['measures']
    by_group, overall, tests, corr = [], [], [], []
    for g,rows in groups.items():
        for k,spec in fields.items():
            by_group.append(describe([(r[k],r) for r in rows if r[k] is not None], k,spec,g,len(rows),True))
    for k,spec in fields.items():
        overall.append(describe([(r[k],r) for r in cleaned if r[k] is not None], k,spec,None,len(cleaned)))
        if not overall[-1]['n']:
            concerns.append('字段无可用数值 '+k)
    pairs = p.get('contrast', [])
    welch = p.get('welch',False)
    if welch and not pairs:
        check(len(groups)<=12, 'Specify contrasts for more than 12 groups')
        pairs = list(itertools.combinations(sorted(groups),2))
        if not pairs:
            concerns.append('Welch 需要至少两组')
    if qc['repeated_ids'] and welch:
        concerns.append('同一独立样品 ID 重复，仅给行水平描述，未执行独立样本检验')
        welch = False
    for a,b in pairs:
        for k in fields:
            tests.append(compare(by_group,k,str(a),str(b),welch,concerns))
    holm(tests)
    for x,y in p.get('correlations', []):
        check(x in fields and y in fields and x!=y, 'Invalid correlation fields')
        corr.append(association(cleaned,x,y,None))
        if 'reason' in corr[-1]:
            concerns.append('相关性不可估计 '+str((x,y))+': '+corr[-1]['reason'])
        if 'group' in p:
            corr.extend(association(rows,x,y,g) for g,rows in groups.items())
    return dict(overall=overall, by_group=by_group, contrasts=tests, correlations=corr)


def report(facts, p):
    flow, qc, results = facts['flow'],facts['quality'],facts['analysis']
    lines = ['# '+cell(facts['case_id'])+' · 分析报告','', '**主要观察**','']
    for t in results['contrasts'][:8]:
        if 'delta' not in t:
            continue
        lines.append(f"- {cell(t['field'])}，{cell(t['left'])} − {cell(t['right'])} = "
                     f"{fmt(t['delta'])} {cell(t['unit'])}（n = {t['n_left']}、{t['n_right']}）。")
        if 'loo_delta_range' in t:
            lo,hi = t['loo_delta_range']
            lines[-1] += f" 逐一删一条记录后的差值范围 [{fmt(lo)}, {fmt(hi)}]，" + (
                '方向可能改变。' if lo<=0<=hi else '方向保持。')
        if 'delta_inside' in t:
            lines[-1] += f" 仅作敏感性核对，排除组内 IQR 标记后差值为 {fmt(t['delta_inside'])}。"
        if 'p' in t:
            lo,hi = t['ci95']
            lines[-1] += (f" 双侧 Welch t = {fmt(t['t'])}，df = {fmt(t['df'])}，"
                          f"未校正 95% CI [{fmt(lo)}, {fmt(hi)}]，p = {fmt(t['p'])}，"
                          f"Holm p = {fmt(t['p_holm'])}。")
    for k in results['overall']:
        groups = [r for r in results['by_group'] if r['field']==k['field'] and r['n']]
        if not groups:
            continue
        low, high = [fn(groups,key=lambda r:r['mean']) for fn in (min,max)]
        sentence = (f"- {cell(k['field'])} 可用 {k['n']} 条，整体均值 {fmt(k['mean'])} {cell(k['unit'])}，"
                    f"中位数 {fmt(k['median'])}。")
        if len(groups)>1:
            sentence += (f" 组均值从 {cell(low['group'])} 的 {fmt(low['mean'])} 到 "
                         f"{cell(high['group'])} 的 {fmt(high['mean'])}。")
        lines.append(sentence)
    for c in results['correlations']:
        if c['group'] is None and 'pearson' in c:
            lines.append(f"- {cell(c['x'])} 与 {cell(c['y'])} 在 {c['n']} 组成对记录上，"
                         f"Pearson r = {fmt(c['pearson'])}，Spearman ρ = {fmt(c['spearman'])}。"
                         "同一对变量的分层结果见 analysis.json，混合不同组可能改变方向。")
    lines += ['', '## 口径与清洗', '',
              f"来源 {cell(p['source'])}。原始查询或表记录 {flow['raw']} 条，按优先级依次排除"
              f"重复 {flow['extra']}、冲突 {flow['conflict']}、缺分组 {flow['unlinked']}、"
              f"不符合筛选 {flow['filtered']} 和无效 {flow['invalid']} 条，最终保留 {flow['kept']} 条。",
              f"去重设置 {cell(js(p.get('dedup',[])))}，空列表表示全部保留。忽略定位列后的整行相同多余数 "
              f"{qc['raw_equal_excess']}。重复样品 ID 数 {len(qc['repeated_ids'])}。"
              f"按 {cell(p.get('group','All'))} 分组。原值、处理原因与源记录编号见 audit.csv，"
              "逐字段单位、筛选与必填规则见 plan.json。", '',
              '非空且可换算的有限数值按字段进入分析，相关按成对完整值计算。未插补。'
              '样本 SD 用 n−1，分位数用 (n−1)p 线性插值。组内有效 n≥4 才标记严格超出'
              ' [Q1−1.5 IQR, Q3+1.5 IQR] 的值，主分析保留。破折号表示无法估计。','']
    for name,spec in p['measures'].items():
        if 'unit_col' in spec:
            lines.append(f"- {cell(name)} 按 {cell(spec['unit_col'])} 乘 {cell(js(spec['factors']))}，"
                         f"统一到 {cell(spec.get('unit',''))}。")
    if qc['issues']:
        lines.append('- 字段问题（可能重叠） '+cell(js(qc['issues']))+'。')
    flagged = [(r,i) for r in results['by_group'] for i in r.get('flagged_records',[])]
    if flagged:
        lines.append('- 组内 IQR 标记共 '+str(len(flagged))+' 个测量。'+
                     '、'.join(f"{cell(r['group'])} · {cell(r['field'])} 原记录 {i}" for r,i in flagged[:8])+
                     '。完整样品和实测值见 flagged.csv。')
    lines += ['', '## 分组统计','', '|组|指标|单位|n/组行|均值|样本 SD|中位数|Q1|Q3|标记条数|',
              '|---|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in results['by_group']:
        cells = [r['group'],r['field'],r['unit'],str(r['n'])+'/'+str(r['rows'])]
        cells += [fmt(r.get(k)) for k in ('mean','sd','median','q1','q3')]
        cells.append(len(r['flagged_records']) if 'flagged_records' in r else '—')
        lines.append('|'+'|'.join(map(cell,cells))+'|')
    lines += ['', '![实测值和组分布](figure.svg)', '', '## 解释边界与复算','']
    lines.extend('- '+cell(x) for x in facts['uncertainty'])
    if any('p' in x for x in results['contrasts']):
        lines.append('- Welch 允许方差不齐，要求组间及观测独立，小样本依赖近似正态且易受极端值影响。'
                     '全部计划比较作为一族做 Holm 校正，区间未作同时覆盖校正。')
    lines.extend('- '+cell(x) for x in p.get('notes',[]))
    lines.extend(['', '核对 analysis.json 的完整精度、clean.csv 的样本与 audit.csv 的来源。'
                  '在本目录运行 python -B trail.py verify INPUT .，将 INPUT 替换为同版原始材料目录。'])
    return '\n'.join(lines)+'\n'


def reconcile(folder, flow, stats, fields):
    def read(name):
        with (folder/name).open('r', encoding='utf-8', newline='') as f:
            return list(csv.DictReader(f))
    clean_rows = read('clean.csv')
    audit = read('audit.csv')
    check(len(audit)==flow['raw'] and len(clean_rows)==flow['kept'], 'Record count mismatch')
    check([r['_record'] for r in clean_rows] == [a['_record'] for a in audit if a['disposition']=='kept'],
          'Kept source records disagree')
    seen = collections.Counter()
    with contextlib.closing(sqlite3.connect(':memory:')) as db:
        db.execute('CREATE TABLE obs(g TEXT, k TEXT, v REAL)')
        for r in clean_rows:
            for k in fields:
                if r[k]!='':
                    v = float(r[k])
                    db.execute('INSERT INTO obs VALUES (?,?,?)',(r['_group'],k,v))
                    seen[r['_record'],k,v] += 1
        for item in stats['by_group']+stats['overall']:
            where = 'k=?'
            args = [item['field']]
            if item['group'] is not None:
                where += ' AND g=?'
                args.append(item['group'])
            n, avg = db.execute('SELECT COUNT(*),AVG(v) FROM obs WHERE '+where,args).fetchone()
            check(n==item['n'], 'Count mismatch in '+str(args))
            if n:
                check(math.isclose(item['mean'],avg,rel_tol=1e-10,abs_tol=1e-10), 'Mean mismatch in '+str(args))
                xs = [r[0] for r in db.execute('SELECT v FROM obs WHERE '+where,args)]
                check(math.isclose(item['median'],stat.median(xs),abs_tol=1e-10), 'Median mismatch')
                if n>1:
                    sd = math.sqrt(math.fsum((x-avg)**2 for x in xs)/(n-1))
                    check(math.isclose(sd,item['sd'],rel_tol=1e-9,abs_tol=1e-10), 'SD mismatch')
    svg = ET.parse(folder/'figure.svg')
    dots = collections.Counter((c.get('data-record'),c.get('data-field'),float(c.get('data-value')))
                               for c in svg.iter('{http://www.w3.org/2000/svg}circle'))
    check(dots==seen, 'SVG point to record mismatch')
    return dict(kept=len(clean_rows), audited=len(audit), points=sum(dots.values()),
                checked_groups=len(stats['by_group']), methods=['clean vs audit','SQLite AVG and count',
                'median and sample SD','SVG record, field and value multiset'])


def build(root, plan, out, progress):
    progress.update(stage='input', case_id=None)
    task = load(root/'case.json') if (root/'case.json').exists() else {}
    case_id = task.get('case_id',plan.get('case_id'))
    progress.update(case_id=case_id)
    check(case_id is not None and case_id!='', 'Missing case_id')
    contract = task.get('output_contract', {})
    loc = plan['source']
    path = source(root,loc)
    refs = [loc]+plan.get('references',[])
    refs += [f for f in ('task.md','case.json') if (root/f).exists()]
    hashes = {k:digest(source(root,k)) for k in dict.fromkeys(refs)}
    save(out/'plan.json',plan)
    for script in ('trail.py','chart.py'):
        shutil.copyfile(Path(__file__).with_name(script),out/script)
    progress.update(stage='query/read')
    names, records, info = read_table(path,plan)
    check('expected_rows' not in plan or len(records)==plan['expected_rows'], 'Unexpected record count')
    info.update(path=loc, hashes=hashes, columns=names, records=len(records),
                location='Data record index starts at 1, after header and empty-record removal. '
                         'For SQL use locator or declared keys from raw field.')
    save(out/'source.json',info)
    if info.get('sql'):
        (out/'query.sql').write_text(info['sql']+'\n','utf-8')
    with (out/'snapshot.jsonl').open('w',encoding='utf-8') as f:
        for record in records:
            f.write(js(record)+'\n')
    progress.update(stage='clean',raw=len(records))
    concerns = []
    cleaned, audit, flow, qc = clean(records,names,plan)
    if flow['conflict']:
        concerns.append('键缺失或同键内容冲突，已隔离，需回查原始记录')
    save(out/'quality.json',dict(flow=flow,quality=qc))
    rows_to_csv(out/'audit.csv',list(audit[0]),audit)
    check(cleaned, 'No analyzable rows; see quality.json and audit.csv')
    progress.update(stage='statistics',kept=len(cleaned))
    stats = analyze(cleaned,qc,plan,concerns)
    rows_to_csv(out/'clean.csv',list(cleaned[0]),cleaned)
    rows_to_csv(out/'flagged.csv',list(cleaned[0]),(r for r in cleaned if r['_flags']))
    save(out/'analysis.json',stats)
    progress.update(stage='plot')
    (out/'figure.svg').write_text(make_svg(cleaned,stats,plan),'utf-8')
    progress.update(stage='reconcile')
    checks = reconcile(out,flow,stats,plan['measures'])
    save(out/'checks.json',checks)
    uncertainty = ['仅描述所给观测，独立性与缺失机制需由实验设计确认，关联不能单独支持因果推断。']
    if any(v['n']<5 for v in stats['by_group']):
        uncertainty.append('部分组有效观测不足五条，均值及离散程度对个别记录敏感。')
    if qc['repeated_ids']:
        uncertainty.append('有重复样品 ID，表中 n 是有效记录数。请核对重复测量设计。')
    if qc['raw_equal_excess'] and not plan.get('dedup'):
        uncertainty.append('完全相同记录保留，无法仅凭数值判定误录。')
    if qc['issues'] or flow['unlinked']:
        uncertainty.append('存在字段或组别缺失、无法定量或单位问题，相关分母见 quality.json 与 analysis.json。')
    facts = dict(case_id=case_id, flow=flow, quality=qc, analysis=stats,
                 sources=[dict(file=k,sha256=v) for k,v in hashes.items()],
                 evidence={'source':'source.json','record':'snapshot.jsonl + audit.csv: _record',
                           'analysis':'clean.csv → analysis.json → figure.svg + report.md','validation':'checks.json'},
                 uncertainty=uncertainty+concerns, changes={'counts':flow,'rules':'plan.json','rows':'audit.csv'},
                 artifacts=sorted([f.name for f in out.iterdir()]+['report.md','run.json','result.json','manifest.json']))
    progress.update(stage='render')
    (out/'report.md').write_text(report(facts,plan),'utf-8')
    progress.update(stage='contract')
    facts['status'] = 'partial' if concerns else 'ok'
    result = {k:v for k,v in facts.items() if k!='quality'}
    if 'analysis' not in keys_used(contract) and len(js(stats))>12000:
        result['analysis']=dict(file='analysis.json',overall=stats['overall'][:3],
                                group_entries=len(stats['by_group']),contrasts=stats['contrasts'][:3])
    for name,expression in plan.get('bind',{}).items():
        try:
            result[name]=resolve(expression,facts)
        except (IndexError,KeyError,TypeError,ValueError) as trouble:
            result[name]=None
            concerns.append('结果无法计算或字段路径无效 '+name+' '+str(trouble))
    check(result['case_id']==case_id, 'Do not change case_id')
    required = keys_used(contract)
    gaps = [k for k in required if k and k not in result] + contract_gaps(result,contract)
    gaps = sorted(set(gaps))
    if gaps:
        concerns.append('契约缺字段或类型待核验 '+', '.join(gaps))
    if concerns:
        result.update(status='partial', limitations=concerns)
    save(out/'result.json',result)
    versions = dict(engine=VERSION,python=platform.python_version(),sqlite=sqlite3.sqlite_version)
    for name in ('scipy','pandas','openpyxl','xlrd'):
        if name in sys.modules:
            versions[name] = sys.modules[name].__version__
    log = dict(status=result['status'], versions=versions,
               stages=[dict(step='read', rows=len(records), source='source.json'),
                       dict(step='clean', counts=flow, records='audit.csv'),
                       dict(step='analyze', denominators='analysis.json', groups=len(stats['by_group'])),
                       dict(step='figure', points=checks['points'],file='figure.svg'),
                       dict(step='report', file='report.md', depends_on=['quality.json','analysis.json']),
                       dict(step='reconcile', file='checks.json')],
               required=required, contract_gaps=gaps, concerns=concerns)
    save(out/'run.json',log)
    check(all(digest(source(root,k))==v for k,v in hashes.items()), 'Source changed during execution')
    save(out/'manifest.json',{f.name:digest(f) for f in sorted(out.iterdir())})
    return dict(case_id=case_id,status=result['status'],flow=flow, checks=checks, gaps=gaps,
                concerns=concerns,overall=stats['overall'][:3],contrasts=stats['contrasts'][:3])


def run(root, planfile, out):
    out.mkdir(parents=True,exist_ok=True)
    check(out.resolve()!=root.resolve() and root.resolve() not in out.resolve().parents, 'Keep output outside input')
    check(not (out/'paired.py').exists(),'Choose a separate folder for paired outputs')
    state = dict(stage='plan')
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp)
        try:
            plan=load(planfile)
            if (out/'manifest.json').is_file() and not (out/'failure.json').exists():
                try:
                    manifest=load(out/'manifest.json')
                    required={'plan.json','source.json','run.json','trail.py','chart.py','result.json','analysis.json',
                              'clean.csv','snapshot.jsonl','figure.svg','audit.csv','checks.json','report.md'}
                    intact=(required<=manifest.keys() and all(digest(source(out,n))==v for n,v in manifest.items()))
                    if intact and js(plan)==js(load(out/'plan.json')):
                        meta=load(out/'source.json')
                        refs=meta['hashes']
                        names={plan['source'],*plan.get('references',[])}
                        names.update(k for k in ('case.json','task.md') if (root/k).exists())
                        same=set(refs)==names and all(digest(source(root,n))==v for n,v in refs.items())
                        pure=not plan.get('welch') and Path(plan['source']).suffix.lower() not in DB|{'.xls','.xlsx'}
                        versions=load(out/'run.json')['versions']
                        if (same and pure and versions['python']==platform.python_version() and
                                versions['sqlite']==sqlite3.sqlite_version and
                                all(digest(Path(__file__).with_name(k))==manifest[k] for k in ('trail.py','chart.py'))):
                            status=load(out/'run.json')['status']
                            print(js(dict(status=status,reused='unchanged inputs, code and outputs',rewritten=[])))
                            return 0 if status=='ok' else 1
                except (ValueError,TypeError,KeyError,OSError):
                    pass
            summary = build(root,plan,stage,state)
        except Exception as e:
            err = dict(state,status='failed',error=type(e).__name__,detail=str(e),
                       category='missing_material' if isinstance(e,FileNotFoundError) else
                       'access_denied' if isinstance(e,PermissionError) else
                       'unresolved' if isinstance(e,(KeyError,ValueError)) else 'execution_error')
            previous = (out/'manifest.json').exists()
            if not previous:
                for f in stage.iterdir():
                    os.replace(f,out/f.name)
                save(out/'result.json',err)
            save(out/'failure.json',dict(err,prior_outputs_preserved=previous))
            print(js(err),file=sys.stderr)
            return 2
        summary['rewritten']=[]
        for f in sorted(stage.iterdir(),key=lambda f:f.name=='manifest.json'):
            dst=out/f.name
            if not dst.is_file() or digest(dst)!=digest(f):
                os.replace(f,dst)
                summary['rewritten'].append(dst.name)
        for k in ('failure.json','query.sql'):
            if (out/k).is_file() and k not in load(out/'manifest.json'):
                (out/k).unlink()
        print(js(summary))
        return 0 if summary['status']=='ok' else 1


def verify(root,out):
    check(not (out/'failure.json').exists(),'Latest run failed; see failure.json')
    manifest = load(out/'manifest.json')
    mismatches = [n for n,v in manifest.items() if not (out/n).is_file() or digest(source(out,n))!=v]
    check(not mismatches, 'Modified or absent outputs: '+str(mismatches))
    original = load(out/'source.json')['hashes']
    check(all(digest(source(root,n))==v for n,v in original.items()),'Input hash mismatch')
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        replay = Path(tmp)
        summary = build(root,load(out/'plan.json'),replay,{})
        second = load(replay/'manifest.json')
        changed = [n for n in set(manifest)|set(second) if second.get(n)!=manifest.get(n)]
        check(not changed,'Replay mismatch: '+str(changed))
    print(js(dict(replay='identical',files=len(manifest),status=summary['status'],checks=summary['checks'],
                  contract_gaps=summary['gaps'],concerns=summary['concerns'])))
    return 0 if summary['status']=='ok' else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command',required=True)
    for cmd in ('inspect','run','verify'):
        a = commands.add_parser(cmd)
        a.add_argument('input',type=Path)
        if cmd=='run':
            a.add_argument('plan',type=Path)
        if cmd!='inspect':
            a.add_argument('output',type=Path)
    args = parser.parse_args()
    try:
        if args.command=='inspect':
            return inspect(args.input)
        if args.command=='run':
            return run(args.input,args.plan,args.output)
        return verify(args.input,args.output)
    except Exception as e:
        print(js(dict(status='failed',stage=args.command,detail=str(e))),file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())
