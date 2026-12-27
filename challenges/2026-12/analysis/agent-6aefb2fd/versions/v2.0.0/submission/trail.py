"""Assay Trail 2.0.0. Deterministic replay on bounded local snapshots."""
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

VERSION = '2.0.0'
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
                    for table,desc in data['schema'].items():
                        if desc.get('rows'):
                            desc['sample']=[[None if v is None else str(v)[:60] for v in row]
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


def register(root, names, raw, p, out, info):
    """At most one assignment per nonblank key. Keep the left source grain."""
    r = p.get('registry')
    if not r:
        return names, raw, {}
    obj = {'source':r} if isinstance(r,str) else r
    left, right = obj.get('on',[p.get('id')]*2)
    fields = obj.get('fields',[p.get('group')])
    check(left in names and fields and len(fields)==len(set(fields)), 'Specify registry on=[left,right] and fields')
    check(not set(fields) & set(names), 'Use distinct names for joined fields')
    other, rows, meta = read_table(source(root,obj['source']),obj)
    check(right in other and set(fields)<=set(other), 'Registry key or field not found')
    missing = p.get('missing',['NA','N/A','?','NaN','null'])
    def key(value):
        v = '' if value is None else str(value).strip()
        return v if v and v not in missing else None
    index = collections.defaultdict(list)
    blank = []
    for i,row in enumerate(rows,1):
        token = key(row[right])
        if token is None:
            blank.append(i)
        else:
            index[token].append(i)
    ambiguous = {k for k,seq in index.items()
                 if len({js([rows[i-1][f] for f in fields]) for i in seq})>1}
    joined, links, used = [], {}, set()
    for i,record in enumerate(raw,1):
        token = key(record[left])
        seq = index.get(token,[])
        if seq:
            used.add(token)
        state = ('missing_key' if token is None else 'unmatched' if not seq else
                 'ambiguous' if token in ambiguous else 'matched')
        values = {f:rows[seq[0]-1][f] if state=='matched' else None for f in fields}
        links[i] = dict(link=state,registry_records=seq)
        joined.append({**record,**values})
    meta.update(file=obj['source'],left=left,right=right,fields=fields,rows=len(rows),
                keys=len(index), duplicate_assignments=sum(len(v)-1 for k,v in index.items() if k not in ambiguous),
                ambiguous_keys=sorted(ambiguous),empty_key_rows=blank,unused_keys=sorted(set(index)-used),
                matches=dict(collections.Counter(x['link'] for x in links.values())))
    info['registry'] = meta
    rows_to_csv(out/'registry.csv',['record','raw'],(dict(record=i,raw=row) for i,row in enumerate(rows,1)))
    return names+fields,joined,links


def condition(value, rule, row, missing):
    if 'in' in rule and value not in [str(v) for v in rule['in']]:
        return 'not_selected'
    if value in [str(v) for v in rule.get('not_in',[])]:
        return 'excluded'
    if any(k in rule for k in ('min','max','gt','lt')):
        num,reason = numeric(value,rule['field'],rule,row,missing)
        if reason:
            return reason
        if ('gt' in rule and num<=rule['gt']) or ('lt' in rule and num>=rule['lt']):
            return 'outside_bounds'
    return None


def collapse(rows, measures):
    """Only reduce technical measurements after all conversions and gates."""
    buckets = collections.defaultdict(list)
    for r in rows:
        buckets[r['_sample']].append(r)
    units = []
    for key, members in buckets.items():
        check(len({r['_group'] for r in members})==1,
              'Sample assigned to multiple groups: '+key+'. Check identity or use a paired analysis.')
        first = members[0]
        data = dict(_record=first['_record'], _locator=first['_locator'], _sample=key,
                    _group=first['_group'], _flags=[], _members=[r['_record'] for r in members])
        for name in measures:
            xs=[r[name] for r in members if r[name] is not None]
            data[name]=stat.fmean(xs) if xs else None
        units.append(data)
    return units


def weighting(stats, readings):
    for row in stats['by_group']:
        k = row['field']
        vals = [r[k] for r in readings if r['_group']==row['group'] and r[k] is not None]
        row.update(measurements=len(vals), row_mean=stat.fmean(vals) if vals else None)
        if vals:
            units=collections.defaultdict(list)
            for r in readings:
                if r['_group']==row['group'] and r[k] is not None:
                    units[r['_sample']].append(r[k])
            terms=[dict(sample=sample,measurements=len(xs),mean=stat.fmean(xs),
                        shift=(len(xs)/len(vals)-1/len(units))*(stat.fmean(xs)-row['mean']))
                   for sample,xs in units.items()]
            check(math.isclose(math.fsum(v['shift'] for v in terms),row['row_mean']-row['mean'],
                               abs_tol=1e-10*max(1,max(map(abs,vals)))), 'Weighting decomposition mismatch')
            largest=max(terms,key=lambda v:abs(v['shift']))
            if largest['shift']:
                row['largest_weight_shift']=largest
    for t in stats['contrasts']:
        if 'delta' not in t:
            continue
        lookup = {r['group']:r['row_mean'] for r in stats['by_group'] if r['field']==t['field']}
        naive = lookup[t['left']]-lookup[t['right']]
        t.update(row_delta=naive, reversal=naive*t['delta']<0)
        choices=[]
        for group in stats['by_group']:
            if (group['field']==t['field'] and group['group'] in (t['left'],t['right'])
                    and 'largest_weight_shift' in group):
                term=group['largest_weight_shift']
                choices.append(dict(term,group=group['group'],delta_shift=term['shift']*(1 if group['group']==t['left'] else -1)))
        if choices:
            t['largest_weight_shift']=max(choices,key=lambda c:abs(c['delta_shift']))


def lead(stats, p):
    lines=[]
    for t in stats['contrasts'][:6]:
        if 'delta' not in t:
            continue
        delta=t['delta']
        phrase = '高' if delta>0 else '低' if delta<0 else '相等'
        how = '按独立样品等权' if p.get('equal') else '按有效观测'
        sentence = f"{how}，{t['field']} 在 {t['left']} 组与 {t['right']} 组的均值" + (
            f"相等。" if not delta else f"相差 {fmt(abs(delta))} {t['unit']}，{t['left']} 组更{phrase}。")
        if 'row_delta' in t:
            sentence += (f"直接按有效测试行平均，{t['left']} − {t['right']} 会变为 "
                         f"{fmt(t['row_delta'])} {t['unit']}。"
                         + ('方向反转，重复次数多的样品在按行计算时权重更高。' if t['reversal'] else
                            '两种口径未出现正负反转。'))
        if 'largest_weight_shift' in t:
            term=t['largest_weight_shift']
            sentence += (f" 对权重变化贡献最大的是 {term['group']} 组样品 {term['sample']}，"
                         f"有效测量 {term['measurements']} 次，样品均值 {fmt(term['mean'])} {t['unit']}，"
                         f"对差值变化贡献 {fmt(term['delta_shift'])} {t['unit']}。")
        lines.append(sentence)
    if not lines:
        for r in stats['overall'][:4]:
            if r['n']:
                lines.append(f"{r['field']} 有效数 {r['n']}，均值 {fmt(r['mean'])} {r['unit']}，中位数 {fmt(r['median'])}。")
    return lines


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
        mul,offset = factor if isinstance(factor,list) else (factor,0)
        check(all(type(n) in (float,int) and math.isfinite(n) for n in (mul,offset)) and mul!=0, 'Bad conversion for '+col)
        from decimal import Decimal
        x = float(Decimal(s)*Decimal(str(mul))+Decimal(str(offset)))
    if not math.isfinite(x):
        return None, 'nonfinite'
    if ('min' in spec and x < spec['min']) or ('max' in spec and x > spec['max']):
        return None, 'outside_bounds'
    return x, None


def parse(p, names):
    settings = set('source encoding delimiter sheet headers key table sql params base_table locator '
                   'case_id references group id measures dedup missing filters bins required '
                   'correlations welch contrast notes bind expected_rows registry equal'.split())
    check(not set(p)-settings, 'Unknown options: '+str(set(p)-settings))
    cols = p['measures']
    check(isinstance(cols, dict) and cols, 'Choose at least one numeric measure')
    for k, spec in list(cols.items()):
        if isinstance(spec, str):
            cols[k] = spec = {'unit':spec}
        check(not set(spec)-set('unit unit_col factors min max missing label'.split()), 'Unknown measure option: '+k)
        if 'unit_col' in spec:
            check(spec['unit_col'] in names,
                  f"Unit column {spec['unit_col']!r} not found for {k!r}. Replace the first argument after --units "
                  f"with the actual unit column (unit_col in plan.json). Available fields: {names}. "
                  "Do not infer units from the numeric values.")
            check(spec.get('factors'), 'Provide accepted units and conversion factors for '+k)
    used = list(cols) + [p[k] for k in ('group','id','locator') if k in p]
    check(all(x in names for x in used), 'Missing fields: '+str(set(used)-set(names)))
    check(not set(cols) & {'_record','_locator','_sample','_group','_flags','_members'}, 'Reserved clean column')
    dedup = p.get('dedup', [])
    check(dedup == 'exact' or (isinstance(dedup, list) and set(dedup) <= set(names)),
          'dedup should be "exact" or a list of key columns')
    if 'bins' in p:
        b = p['bins']
        check('group' in p and sorted(set(b['cuts'])) == b['cuts'] and
              len(b['labels']) == len(b['cuts'])+1 and len(set(b['labels'])) == len(b['labels']), 'Invalid bins')
    check(set(p.get('required', [])) <= set(cols), 'Required measure absent')
    for spec in p.get('filters', []):
        check(spec['field'] in names and set(spec)&{'in','not_in','min','max','lt','gt'}
              and set(spec)<={'field','in','not_in','min','max','lt','gt','unit_col','factors','unit','missing'},
              'Invalid filter')
        for key in ('in','not_in'):
            if key in spec:
                check(isinstance(spec[key],list),'Use an array of allowed filter values')
        if 'unit_col' in spec:
            check(spec['unit_col'] in names and spec.get('factors') and set(spec)&{'min','max','lt','gt'},
                  'Missing filter conversion definition')
    check(isinstance(p.get('equal',False),bool) and (not p.get('equal') or 'id' in p),
          'equal=true requires an independent sample id')
    check(isinstance(p.get('welch',False),bool),'welch must be true or false')
    return cols


def clean(records, columns, p, links):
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
        if disposition=='kept' and links and links[i]['link']!='matched':
            status=links[i]['link']
            disposition,reasons=('conflict' if status=='ambiguous' else 'unlinked'),['registry:'+status]
        if disposition == 'kept' and (not group or group in missing):
            disposition, reasons = 'unlinked', ['group_missing']
        if disposition == 'kept':
            for rule in p.get('filters', []):
                v = normal(raw[rule['field']])
                why = condition(v,rule,raw,missing)
                if why:
                    disposition, reasons = 'filtered', ['filter:'+rule['field']+':'+why]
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
        base.update(links.get(i,{}))
        if p.get('equal'):
            base.update(converted={k:row[k] for k in measures} if disposition=='kept' else {})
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
    if qc['repeated_ids'] and welch and not p.get('equal'):
        concerns.append('同一独立样品 ID 重复，仅给行水平描述，未执行独立样本检验')
        welch = False
    for a,b in pairs:
        for k in fields:
            tests.append(compare(by_group,k,str(a),str(b),welch,concerns))
    for contrast in tests:
        if 'loo_delta_range' not in contrast:
            continue
        cases=[]
        k=contrast['field']
        for side,sign in [('left',1),('right',-1)]:
            group=contrast[side]
            sample=[r for r in cleaned if r['_group']==group and r[k] is not None]
            values=[r[k] for r in sample]
            other=next(r['mean'] for r in by_group if r['field']==k and r['group']==contrast['right' if sign==1 else 'left'])
            for pick in (min,max):
                i=pick(range(len(values)),key=values.__getitem__)
                after=stat.fmean(values[:i]+values[i+1:])
                cases.append(dict(group=group,sample=sample[i]['_sample'],record=sample[i]['_record'],
                                  removed=values[i],group_mean_after=after,delta=sign*(after-other) or 0.0))
        ends=[fn(cases,key=lambda c:c['delta']) for fn in (min,max)]
        check(all(math.isclose(a['delta'],b,rel_tol=1e-9,abs_tol=1e-10)
                  for a,b in zip(ends,contrast['loo_delta_range'])), 'Delete-one contrast mismatch')
        contrast['loo_endpoints']=ends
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
    lines.extend('- '+cell(s) for s in facts['findings'])
    lines += ['', '## 数值与稳健性','']
    for t in results['contrasts'][:8]:
        if 'delta' not in t:
            continue
        lines.append(f"- {cell(t['field'])}，{cell(t['left'])} − {cell(t['right'])} = "
                     f"{fmt(t['delta'])} {cell(t['unit'])}（n = {t['n_left']}、{t['n_right']}）。")
        if 'loo_delta_range' in t:
            lo,hi = t['loo_delta_range']
            unit = '样品' if p.get('equal') else '记录'
            effect = '方向可反转。' if lo<0<hi else '可能无差异。' if lo==0 or hi==0 else '方向保持。'
            lines[-1] += f" 逐一删除一个{unit}后的差值范围 [{fmt(lo)}, {fmt(hi)}]，" + effect
            for label,trial in zip(('下限','上限'),t['loo_endpoints']):
                lines[-1] += (f" {label}示例为去掉 {cell(trial['group'])} 组 {cell(trial['sample'])}"
                              f"（源记录 {trial['record']}），该组均值变为 {fmt(trial['group_mean_after'])}，"
                              f"差值为 {fmt(trial['delta'])}。")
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
    if p.get('filters'):
        lines.append('- 纳入条件按下列规则同时执行 '+cell(js(p['filters']))+'。')
    if 'registry' in qc:
        reg=qc['registry']
        lines.append(f"- {cell(reg['file'])} 的 {reg['rows']} 行登记对应 {reg['keys']} 个非空键。"
                     f"匹配 {cell(reg['left'])} → {cell(reg['right'])}，合并同一赋值的额外登记 "
                     f"{reg['duplicate_assignments']} 行，冲突键 {len(reg['ambiguous_keys'])} 个，"
                     f"空键行 {len(reg['empty_key_rows'])} 条。各条测量最多计一次，登记行号见 audit.csv。")
    if p.get('equal'):
        lines.append(f"- {flow['kept']} 条有效测量按 {cell(p['id'])} 汇成 {qc['analysis_units']} 个独立样品。"
                     "每项指标先在样品内取算术均值，再对样品等权。组内离散性、异常标记和图点都按样品计算。")
    for name,spec in p['measures'].items():
        if 'unit_col' in spec:
            lines.append(f"- {cell(name)} 按 {cell(spec['unit_col'])} 换算（乘数或 [乘数,偏移]）  {cell(js(spec['factors']))}，"
                         f"统一到 {cell(spec.get('unit',''))}。")
    if qc['issues']:
        lines.append('- 字段问题（可能重叠） '+cell(js(qc['issues']))+'。')
    flagged = [(r,i) for r in results['by_group'] for i in r.get('flagged_records',[])]
    if flagged:
        lines.append('- 组内 IQR 标记共 '+str(len(flagged))+' 个分析值。'+
                     '、'.join(f"{cell(r['group'])} · {cell(r['field'])} 定位记录 {i}" for r,i in flagged[:8])+
                     '。完整样品和实测值见 flagged.csv。')
    lines += ['', '## 分组统计','', '|组|指标|单位|n/组行|均值|样本 SD|中位数|Q1|Q3|标记条数|',
              '|---|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in results['by_group']:
        cells = [r['group'],r['field'],r['unit'],str(r['n'])+'/'+str(r['rows'])]
        cells += [fmt(r.get(k)) for k in ('mean','sd','median','q1','q3')]
        cells.append(len(r['flagged_records']) if 'flagged_records' in r else '—')
        lines.append('|'+'|'.join(map(cell,cells))+'|')
    if p.get('equal'):
        lines += ['', '### 改按测试行加权的对照','','|组|指标|独立样品 n|有效测量 n|按行均值|',
                  '|---|---|---:|---:|---:|']
        for r in results['by_group']:
            lines.append(f"|{cell(r['group'])}|{cell(r['field'])}|{r['n']}|{r['measurements']}|{fmt(r['row_mean'])}|")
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
    valid = {int(a['_record']):a for a in audit if a['disposition']=='kept'}
    check(len(audit)==flow['raw'] and len(valid)==flow['kept'], 'Record count mismatch')
    walked=[]
    for r in clean_rows:
        seq=json.loads(r['_members']) if '_members' in r else [int(r['_record'])]
        walked.extend(seq)
        check(all(valid[j]['_sample']==r['_sample'] for j in seq),'Linked sample differs')
        if '_members' in r:
            for k in fields:
                vals=[json.loads(valid[j]['converted'])[k] for j in seq]
                xs=[v for v in vals if v is not None]
                check((not xs and not r[k]) or (xs and math.isclose(float(r[k]),sum(xs)/len(xs),abs_tol=1e-10)),
                      'Sample mean mismatch')
    check(sorted(walked)==sorted(valid),'Missing or duplicate measurement assignment')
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
    return dict(kept=len(valid),analysis_units=len(clean_rows), audited=len(audit), points=sum(dots.values()),
                checked_groups=len(stats['by_group']), methods=['clean vs audit','SQLite AVG and count',
                'median and sample SD','SVG record, field and value multiset'])


def build(root, plan, out, progress, cache=None):
    progress.update(stage='input', case_id=None)
    task = load(root/'case.json') if (root/'case.json').exists() else {}
    case_id = task.get('case_id',plan.get('case_id'))
    progress.update(case_id=case_id)
    check(case_id is not None and case_id!='', 'Missing case_id')
    contract = task.get('output_contract', {})
    loc = plan['source']
    path = source(root,loc)
    refs = [loc]+plan.get('references',[])
    if plan.get('registry'):
        reg=plan['registry']
        refs.append(reg if isinstance(reg,str) else reg['source'])
    refs += [f for f in ('task.md','case.json') if (root/f).exists()]
    hashes = {k:digest(source(root,k)) for k in dict.fromkeys(refs)}
    save(out/'plan.json',plan)
    for script in ('trail.py','chart.py'):
        shutil.copyfile(Path(__file__).with_name(script),out/script)
    progress.update(stage='query/read')
    if cache:
        progress.update(stage='resume')
        stamp=load(cache/'failure.json') if (cache/'failure.json').is_file() else {}
        saved=load(cache/'manifest.json') if (cache/'manifest.json').is_file() else stamp.get('checkpoint',{})
        for name in ('plan.json','source.json','snapshot.jsonl'):
            check(saved.get(name)==digest(cache/name),'Invalid checkpoint '+name)
        previous=load(cache/'plan.json')
        read_keys='source encoding delimiter sheet headers key table sql params base_table locator'.split()
        check(all(previous.get(k)==plan.get(k) for k in read_keys),'Reader changed; use run')
        info=load(cache/'source.json')
        info.pop('registry',None)
        check(info['hashes'][loc]==hashes[loc],'Source changed; use run')
        names=info['columns']
        records=[json.loads(row) for row in (cache/'snapshot.jsonl').read_text('utf8').splitlines()]
    else:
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
    progress.update(stage='registry',raw=len(records))
    names,records,links=register(root,names,records,plan,out,info)
    save(out/'source.json',info)
    progress.update(stage='clean',raw=len(records))
    concerns = []
    cleaned, audit, flow, qc = clean(records,names,plan,links)
    if 'registry' in info:
        qc['registry']=info['registry']
        if info['registry']['ambiguous_keys'] or info['registry']['empty_key_rows']:
            concerns.append('登记键冲突或为空，相关记录未参与分析，请回查 registry.csv')
    if qc['repeated_ids'] and not plan.get('equal') and not plan.get('welch'):
        concerns.append('独立样品编号重复，当前仅按行描述。若为技术重复，请指定 equal=true。')
    if flow['conflict']:
        concerns.append('键缺失或同键内容冲突，已隔离，需回查原始记录')
    qc['analysis_units']=len(set(r['_sample'] for r in cleaned)) if plan.get('equal') else len(cleaned)
    save(out/'quality.json',dict(flow=flow,quality=qc))
    rows_to_csv(out/'audit.csv',list(audit[0]),audit)
    check(cleaned, 'No analyzable rows; see quality.json and audit.csv')
    progress.update(stage='statistics',kept=len(cleaned))
    readings=cleaned
    if plan.get('equal'):
        cleaned=collapse(readings,plan['measures'])
    stats = analyze(cleaned,qc,plan,concerns)
    if plan.get('equal'):
        weighting(stats,readings)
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
    if qc['repeated_ids'] and not plan.get('equal'):
        uncertainty.append('有重复样品 ID，表中 n 是有效记录数。请核对重复测量设计。')
    if qc['raw_equal_excess'] and not plan.get('dedup'):
        uncertainty.append('完全相同记录保留，无法仅凭数值判定误录。')
    if qc['issues'] or flow['unlinked']:
        uncertainty.append('存在字段或组别缺失、无法定量或单位问题，相关分母见 quality.json 与 analysis.json。')
    facts = dict(case_id=case_id, flow=flow, quality=qc, analysis=stats, findings=lead(stats,plan),
                 analysis_units=len(cleaned),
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
    for k,node in plan.get('bind',{}).items():
        try:
            result[k]=resolve(node,facts)
        except (IndexError,KeyError,TypeError,ValueError) as err:
            result[k]=None
            concerns.append('无法回填 '+k+'，核对字段或分母 '+str(err))
    if 'analysis' not in keys_used(contract) and 'analysis' not in plan.get('bind',{}) and len(js(stats))>12000:
        result['analysis']={'file':'analysis.json','overall':stats['overall'][:4],
                            'groups':len(stats['by_group']),'contrasts':stats['contrasts'][:4]}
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
    def short(rows):
        return [{k:r[k] for k in ('field','group','unit','n','mean','sd','median','row_mean','measurements') if k in r}
                for r in rows]
    return dict(case_id=case_id,status=result['status'],flow=flow, checks=checks, gaps=gaps,
                findings=facts['findings'],
                concerns=concerns,overall=short(stats['overall'][:3]),contrasts=stats['contrasts'][:3],
                by_group=short(stats['by_group'][:4]) if 'group' in plan else [])


def run(root, planfile, out, resume=False):
    out.mkdir(parents=True,exist_ok=True)
    check(out.resolve()!=root.resolve() and root.resolve() not in out.resolve().parents, 'Keep output outside input')
    state = dict(stage='plan')
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp)
        try:
            plan=planfile if isinstance(planfile,dict) else load(planfile)
            summary = build(root,plan,stage,state,out if resume else None)
            if resume:
                summary['resumed']='input snapshot'
        except Exception as e:
            err = dict(state,status='failed',error=type(e).__name__,detail=str(e),
                       category='missing_material' if isinstance(e,FileNotFoundError) else
                       'access_denied' if isinstance(e,PermissionError) else
                       'unresolved' if isinstance(e,(KeyError,ValueError)) else 'execution_error')
            previous = (out/'manifest.json').exists()
            if not previous:
                files=('plan.json','source.json','snapshot.jsonl')
                complete=all((stage/k).is_file() for k in files)
                if complete:
                    err['checkpoint']={k:digest(stage/k) for k in files}
                elif resume and (out/'failure.json').is_file():
                    err['checkpoint']=load(out/'failure.json').get('checkpoint',{})
                for f in stage.iterdir():
                    if resume and f.name in files and not complete:
                        continue
                    os.replace(f,out/f.name)
                save(out/'result.json',err)
            save(out/'failure.json',dict(err,prior_outputs_preserved=previous))
            print(js(err),file=sys.stderr)
            return 2
        for f in sorted(stage.iterdir(),key=lambda f:f.name=='manifest.json'):
            os.replace(f,out/f.name)
        for k in ('failure.json','query.sql','registry.csv'):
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


def shortcut(args):
    p={'source':args.source,'measures':{n:{'unit':args.unit} for n in args.measure}}
    for k in ('group','id','table','registry','key'):
        if getattr(args,k):
            p[k]=getattr(args,k)
    if args.event:
        p['dedup']=[args.event]
    if args.equal:
        p['equal']=True
    if args.where:
        p['filters']=[]
        for rule in args.where:
            k,v=rule.split('=',1)
            p['filters'].append({'field':k,'in':[v]})
    if args.contrast:
        p['contrast']=[args.contrast]
    if args.welch:
        p['welch']=True
    if args.units:
        col,*terms=args.units
        check(terms and len(args.measure)==1,'Provide unit field and conversion factors for one measure')
        factors={}
        for term in terms:
            name,v=term.split('=',1)
            check(name not in factors,'Duplicate unit factor')
            factors[name]=float(v)
        p['measures'][args.measure[0]].update(unit_col=col,factors=factors)
    bind={}
    if args.summary:
        columns={args.group or 'group':'group','n':'n','mean':'mean','sd':'sd','median':'median'}
        if len(args.measure)>1:
            columns['field']='field'
        contract=load(args.input/'case.json').get('output_contract',{}) if (args.input/'case.json').exists() else {}
        template=contract.get(args.summary) if isinstance(contract,dict) else None
        if isinstance(template,list) and template and isinstance(template[0],dict) and set(template[0])<=set(columns):
            columns={k:columns[k] for k in template[0]}
        bind[args.summary]={'$map':'$.analysis.by_group','columns':columns}
    if args.delta:
        check(args.contrast and len(args.measure)==1,'--delta requires one measure and a contrast')
        bind[args.delta]='$.analysis.contrasts.0.delta'
    if bind:
        p['bind']=bind
    return p


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command',required=True)
    for cmd in ('inspect','run','resume','verify'):
        a = commands.add_parser(cmd)
        a.add_argument('input',type=Path)
        if cmd in ('run','resume'):
            a.add_argument('plan',type=Path)
        if cmd!='inspect':
            a.add_argument('output',type=Path)
    quick=commands.add_parser('study',help='one command for grouping, cleaning, plotting and replay')
    quick.add_argument('input',type=Path)
    quick.add_argument('output',type=Path)
    quick.add_argument('source')
    quick.add_argument('--measure',nargs='+',required=True)
    quick.add_argument('--unit',default='')
    quick.add_argument('--units',nargs='+',metavar='COLUMN FACTOR=VALUE')
    quick.add_argument('--contrast',nargs=2)
    quick.add_argument('--where',action='append',metavar='COLUMN=VALUE')
    for opt in ('group','id','registry','event','summary','delta','table','key'):
        quick.add_argument('--'+opt)
    for opt in ('equal','welch'):
        quick.add_argument('--'+opt,action='store_true')
    args = parser.parse_args()
    try:
        if args.command=='study':
            status=run(args.input,shortcut(args),args.output)
            if status==2:
                return status
            return verify(args.input,args.output)
        if args.command=='inspect':
            return inspect(args.input)
        if args.command in ('run','resume'):
            return run(args.input,args.plan,args.output,args.command=='resume')
        return verify(args.input,args.output)
    except Exception as e:
        print(js(dict(status='failed',stage=args.command,detail=str(e))),file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())
