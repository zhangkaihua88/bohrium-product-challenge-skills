"""Reconcile independent measurements in a wide export by their dictionary keys."""
import argparse
import csv
import io
import json
from collections import Counter
from pathlib import Path
import tempfile
import sys
import clean

VERSION = '2.3.0'
INDEX = {'table': 'cleaning/table.csv', 'audit': 'cleaning/audit.csv', 'report': 'cleaning/report.json'}
OUTPUT = ['metric', 'value', 'unit', 'source_line', 'source_column']
TRACE = ['source_row', 'priority', 'raw', 'source_unit', 'factor', 'offset', 'rule_row',
         'state', 'source_zero', 'op', 'bound', 'reason', 'selected_line', 'selected_column', 'output_row']


def encoded(obj):
    return (json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + '\n').encode('utf-8')


def csv_bytes(headers, rows):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=headers, lineterminator='\r\n')
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode('utf-8')


def location(position):
    if 'line_start' in position:
        start, end = position['line_start'], position['line_end']
        return str(start) if start == end else f'{start}-{end}'
    return str(position.get('pointer', position.get('line')))


def records(blob, filename, options):
    layout, data = clean.load_table(blob, filename, options)
    mapped = []
    for pos, raw in data:
        clean.require(isinstance(raw, dict), 'Resolve unaligned source rows before expanding measurements')
        mapped.append((location(pos), {c: clean.text(raw[k]) for c,k in zip(layout['fields'],layout['source_fields'])}))
    return layout, mapped


def schema_records(blob, filename, options):
    # Key and grade rows of a JSON dictionary need not spell out empty numeric fields.
    fmt = options.get('format', 'json' if filename.lower().endswith('.json') else 'delimited')
    if fmt == 'json':
        data = clean.read_json(blob.decode(options.get('encoding','utf-8-sig')), lexical=True)
        key = options.get('records_key')
        array = data if key is None else data[key]
        clean.require(isinstance(array,list) and all(isinstance(row,dict) for row in array),
                      'Provide a dictionary record array')
        columns = dict.fromkeys(k for row in array for k in row)
        for row in array:
            for k in columns:
                row.setdefault(k, None)
        blob, options = encoded(data), {**options, 'encoding':'utf-8'}
    layout, rows = records(blob, filename, options)
    clean.require(not layout['decoded_with_replacements'] and all('\ufffd' not in x for _,r in rows for x in r.values()),
                  'Resolve damaged dictionary text before using it')
    return layout, rows


def compile_rules(columns, schema, setup):
    keys, priority, measures, by, seen = [], None, [], {}, set()
    names, roles = setup['names'], setup['roles']
    for line, row in schema:
        def read(name):
            return row.get(names.get(name, name), '').strip()
        basis = setup['dictionary'] + ':' + line
        field = read('field')
        role = roles.get(read('role'), read('role'))
        clean.require(field in columns and field not in seen, f'{basis}: unknown or repeated field {field!r}')
        seen.add(field)
        if role == 'key':
            keys.append(field)
        elif role == 'priority':
            clean.require(priority is None, 'Use one source priority column')
            priority = field
        elif role == 'measure':
            metric, source, target = read('metric'), read('source'), read('target')
            clean.require(metric and source and target, f'{basis}: specify metric and both units')
            clean.require(source == target or read('factor') or read('offset'), f'{basis}: missing conversion')
            factor, offset = read('factor') or '1', read('offset') or '0'
            qc = {k: read(k) for k in ('min','max') if read(k)}
            qc_key = {k: clean.finite(v) for k,v in qc.items()}
            if metric not in by:
                by[metric] = {'unit': {'column': 'unit', 'target': target, 'from': {},
                                       'normalize_censored_label': True, 'embedded': setup['embedded']}}
                if qc:
                    by[metric]['qc'] = {**qc, 'basis': basis}
            entry = by[metric]
            current = {k: clean.finite(v) for k,v in entry.get('qc', {}).items() if k in ('min','max')}
            clean.require(target == entry['unit']['target'] and current == qc_key,
                          f'{basis}: conflicting target or QC for {metric}')
            conv = {'factor':factor, 'offset':offset, 'basis':basis}
            prior = entry['unit']['from'].setdefault(source, conv)
            clean.require(all(clean.finite(prior[k]) == clean.finite(conv[k]) for k in ('factor','offset')),
                          f'{basis}: conflicting conversions')
            measures.append((field, metric, source, target, factor, offset, line))
        else:
            clean.require(role == 'ignore', f'{basis}: unknown role {role!r}')
    clean.require(keys and measures, 'Dictionary must identify keys and independent measurements')
    clean.require(not set(keys) & set(OUTPUT+TRACE), 'Rename a key which collides with a result column')
    clean.require(bool(priority) == bool(setup['prefer']), 'Give prefer in priority order only for a priority field')
    clean.require(set(setup['key_rules']) <= set(keys), 'Key normalization must reference declared keys')
    fields = {k: {'type':'text', 'basis':'dictionary key', **setup['key_rules'].get(k,{})} for k in keys}
    clean.require(set(setup['by_metric']) <= set(by), 'Unknown metric override')
    for metric, rule in by.items():
        number = {**setup['numbers'], **setup['by_metric'].get(metric,{})}
        clean.require(not set(number) & {'type','select_by','by','unit','qc','basis','unit_of','on_invalid'},
                      'Use dictionary roles, units and QC, and numeric options for parsing and markers only')
        rule.update(number)
    fields['value'] = {'type':'number', 'basis':setup['dictionary'], 'select_by':'metric', 'by':by}
    dedupe = {'key':keys+['metric'], 'keep':setup['keep'], 'compare':['value','unit'],
              'on_conflict':'best_valid','required':['value'], 'basis':'dictionary keys + independent metric',
              'conflict_basis':'select an eligible measurement, hold unresolved ties'}
    if priority:
        dedupe['rank'] = {'field':'priority','order':setup['prefer']}
    return keys, priority, measures, {'version':1,'fields':fields,'dedupe':dedupe}


def expand(source, dictionary, setup):
    layout, rows = records(source, setup['source'], setup['input'])
    dlayout, schema = schema_records(dictionary, setup['dictionary'], setup['dictionary_input'])
    clean.require(set(setup['names'].values()) <= set(dlayout['fields']), 'Unknown dictionary header in names')
    keys, priority, measures, plan = compile_rules(layout['fields'], schema, setup)
    labels = dict(zip(layout['fields'],layout['source_fields']))
    cells = []
    for i,(line,row) in enumerate(rows,1):
        fixed = {k:row[k] for k in keys}
        for field, metric, unit, target, factor, offset, rule in measures:
            origin = {'source_row':i,'source_line':line,'source_column':labels[field],
                      'factor':factor,'offset':offset,'rule_row':rule,'target':target}
            cells.append((origin, {**fixed, 'metric':metric, 'priority':row.get(priority,''),
                                   'value':row[field], 'unit':unit}))
    headers = keys+['metric','priority','value','unit']
    audit, groups, _ = clean.process(plan, {'fields':headers, 'source_fields':headers,
                                          'decoded_with_replacements':layout['decoded_with_replacements']}, cells)
    # Order keys by first occurrence, even when the winner is on a later row.
    key_order, metric_order = {}, {}
    for r in audit:
        key = tuple(r['clean'][k] for k in keys)
        metric = r['clean']['metric']
        r['sort'] = (key_order.setdefault(key,len(key_order)),metric_order.setdefault(metric,len(metric_order)))
    kept = sorted((r for r in audit if r['disposition']=='kept'),key=lambda r:r['sort'])
    positions = {r['row']:str(i) for i,r in enumerate(kept,1)}
    trace = []
    for r in audit:
        hit = positions.get(r['row'],'')
        winner = r['row'] if hit else r.get('representative')
        link = audit[winner-1]['source'] if winner else {}
        events = [e for e in r['events'] if e['field']=='value']
        limit = next((e for e in events if e['code']=='censored'),{})
        state = r['states']['value']
        if state=='missing':
            state = 'blank' if not r['raw']['value'].strip() else 'missing_code'
        if any(e['code']=='out_of_range' for e in events):
            state = 'out_of_range'
        reason = 'selected' if hit else r['exclusion'].removeprefix('value:')
        if reason == 'missing':
            reason = state
        if reason == 'lower_priority' and not winner:
            reason = 'lower_priority_conflict'
        trace.append({**{k:r['clean'][k] for k in keys},'metric':r['clean']['metric'],'value':r['clean']['value'],
                      'unit':r['source']['target'],'source_line':r['source']['source_line'],
                      'source_column':r['source']['source_column'],'source_row':str(r['source']['source_row']),
                      'priority':r['raw']['priority'],'raw':r['raw']['value'],'source_unit':r['raw']['unit'],
                      'factor':r['source']['factor'],'offset':r['source']['offset'],'rule_row':r['source']['rule_row'],
                      'state':state,'source_zero':int('value' in r['source_numeric_zero']),
                      'op':limit.get('comparator',''),'bound':limit.get('canonical_bound',''),
                      'reason':reason,'selected_line':link.get('source_line',''),
                      'selected_column':link.get('source_column',''),'output_row':hit})
    selected = [{k:trace[r['row']-1][k] for k in keys+OUTPUT} for r in kept]
    tables = {'table.csv':csv_bytes(keys+OUTPUT, selected), 'audit.csv':csv_bytes(keys+OUTPUT+TRACE,trace)}
    catalogued = {row[setup['names'].get('field','field')].strip() for _,row in schema}
    context = {'source_rows':len(rows), 'empty_lines':layout['ignored_empty_lines'], 'keys':keys, 'measure_fields':[x[0] for x in measures],
               'uncatalogued': [x for x in layout['fields'] if x not in catalogued],
               'conflicts':[g['key'] for g in groups if g['conflict']]}
    return tables, context


def summarize(folder, context, setup):
    def load_table(name):
        with (folder/name).open(encoding='utf8',newline='') as f:
            return list(csv.DictReader(f,strict=True))
    data, audit = load_table('table.csv'), load_table('audit.csv')
    locations = {(r['source_row'],r['source_column']) for r in audit}
    clean.require(len(audit)==len(locations)==context['source_rows']*len(context['measure_fields']),
                  'Not every source measurement has exactly one disposition')
    outputs = sorted([r for r in audit if r['output_row']],key=lambda r:int(r['output_row']))
    clean.require(len(outputs)==len(data) and all(int(row['output_row'])==i and
                  all(row[k]==v for k,v in item.items()) for i,(row,item) in enumerate(zip(outputs,data),1)),
                  'Main table does not reconcile with measurement audit')
    # A computable bound is not a point observation. Validate the on-disk inputs to statistics.
    clean.require(all(bool(r['output_row'])==(r['reason']=='selected') for r in audit),
                  'Selected flag and actual destination disagree')
    clean.require(all(r['state']=='valid' and not r['op'] and not r['bound'] for r in outputs),
                  'A non-measurement was assigned a numeric output row')
    zero = sum(clean.finite(r['value'])==0 for r in data)
    info = {}
    for name in dict.fromkeys(r['metric'] for r in audit):
        group = [r for r in audit if r['metric']==name]
        active = [r for r in group if r['output_row']]
        info[name] = {'unit':group[0]['unit'], 'source_cells':len(group), 'selected':len(active),
                      'selected_zeros':sum(clean.finite(r['value'])==0 for r in active),
                      'source_states':dict(Counter(r['state'] for r in group))}
    independent = {tuple(r[k] for k in context['keys']+['metric']) for r in audit
                   if not r['reason'].startswith('incomplete_key:')}
    unresolved = len(independent)-len(data)-len(context['conflicts'])
    clean.require(unresolved>=0, 'More decisions than independent measurements')
    censored = sum(r['state']=='censored' for r in audit)
    issues = any(r['state'] in {'invalid','unresolved'} or r['reason'].startswith(('incomplete_key','unranked'))
                 or (r['state']=='censored' and not r['bound']) for r in audit)
    status = 'partial' if issues or context['conflicts'] or context['uncatalogued'] or not data else 'ok'
    return {'case_id':setup['case_id'],'status':status, **context, 'total_cells':len(audit),
            'selected_cells':len(data), 'excluded_cells':len(audit)-len(data),'selected_zeros':zero,
            'selected_source_zeros':sum(int(r['source_zero']) for r in outputs),
            'zero_scope':'selected_zeros after conversion, selected_source_zeros before conversion',
            'complete_key_items':len(independent), 'no_valid_version':unresolved,
            'censored_cells':censored, 'selected_censored':sum(r['state']=='censored' for r in outputs),
            'conflict_count':len(context['conflicts']),
            'by_metric':info,'decisions':dict(Counter(r['reason'] for r in audit)),
            'engine':VERSION,'python':setup['python'],'source':setup['source'],'dictionary':setup['dictionary']}


def rebuild(root):
    folder = root/'cleaning'
    config = clean.read_json((folder/'rules.json').read_text(encoding='utf8'))
    tables,context = expand((folder/'source.bin').read_bytes(),(folder/'dictionary.bin').read_bytes(),config)
    for name,data in tables.items():
        clean.require((folder/name).read_bytes()==data,f'Delivery differs on replay: {name}')
    report = summarize(folder,context,config)
    result = {'case_id':config['case_id'],'status':report['status'], **INDEX}
    clean.require(json.loads((folder/'report.json').read_text(encoding='utf8'))==report,'Report mismatch')
    clean.require(json.loads((root/'result.json').read_text(encoding='utf8'))==result,'Incorrect result mapping')
    return report


def check(root):
    root = Path(root)
    folder = root/'cleaning'
    hashes = json.loads((folder/'manifest.json').read_text(encoding='utf8'))
    names = {'table.csv','audit.csv','report.json','source.bin','dictionary.bin','rules.json','wide.py','clean.py'}
    clean.require(set(hashes)==names, 'Incomplete bundle')
    for name in hashes:
        clean.require(clean.digest((folder/name).read_bytes())==hashes[name],f'Changed file: {name}')
    return rebuild(root)


def deliver(data,dictionary,out,case_id,*,prefer=(),numbers=None,key_rules=None,input=None,dictionary_input=None,
            names=None,roles=None,keep='first',embedded=False,by_metric=None):
    """Select independent, eligible wide measurements into an auditable long table."""
    data, out = Path(data), Path(out)
    raw = data.read_bytes()
    if isinstance(dictionary,list):
        schema, name = encoded(dictionary), 'inline.json'
    else:
        schema, name = Path(dictionary).read_bytes(), Path(dictionary).name
    config = {'source':data.name,'dictionary':name,'case_id':case_id,'prefer':list(prefer),
              'numbers':numbers or {},'by_metric':by_metric or {},'key_rules':key_rules or {},'input':input or {},
              'dictionary_input':dictionary_input or {},'names':names or {},'roles':roles or {},
              'keep':keep,'embedded':embedded,'python':sys.version.split()[0]}
    config = clean.read_json(encoded(config).decode('utf8'))
    return write_bundle(out, raw, schema, config)


def write_bundle(out, raw, schema, config):
    tables, context = expand(raw,schema,config)
    out.mkdir(parents=True,exist_ok=True)
    target, index = out/'cleaning', out/'result.json'
    with tempfile.TemporaryDirectory(prefix='.measure-',dir=out) as temp:
        stage = Path(temp)/'cleaning'
        stage.mkdir()
        payload = {**tables, 'source.bin':raw, 'dictionary.bin':schema,'rules.json':encoded(config),
                   'wide.py':Path(__file__).read_bytes(), 'clean.py':Path(clean.__file__).read_bytes()}
        for n,b in payload.items():
            (stage/n).write_bytes(b)
        report = summarize(stage,context,config)
        clean.write_json(stage/'report.json',report)
        clean.write_json(stage/'manifest.json',{p.name:clean.digest(p.read_bytes()) for p in sorted(stage.iterdir())})
        result = {'case_id':config['case_id'],'status':report['status'], **INDEX}
        clean.write_json(stage.parent/'result.json',result)
        check(stage.parent)
        if target.exists() or index.exists():
            clean.require(index.is_file() and target.is_dir() and
                          (target/'manifest.json').read_bytes()==(stage/'manifest.json').read_bytes(),
                          'Changed task or occupied output. Choose a new output directory.')
            check(out)
            return result
        stage.rename(target)
        (Path(temp)/'result.json').rename(index)
    return result


def select_files(args):
    parser=argparse.ArgumentParser(description='Select measured values in a wide table and reconcile the output.')
    parser.add_argument('source')
    parser.add_argument('dictionary')
    parser.add_argument('output')
    parser.add_argument('case_id')
    parser.add_argument('--prefer',nargs='+',default=[])
    parser.add_argument('--unmeasured',nargs='+',default=[])
    parser.add_argument('--missing',nargs='+',default=[])
    parser.add_argument('--numeric-missing',nargs='+',default=[])
    parser.add_argument('--censor',nargs='+',default=[])
    parser.add_argument('--unicode-minus',action='store_true')
    parser.add_argument('--encoding',default='utf-8-sig')
    parser.add_argument('--delimiter')
    a=parser.parse_args(args)
    clean.require(not set(a.unmeasured)&set(a.missing),'A literal marker cannot have two states')
    literals={**dict.fromkeys(a.unmeasured,'not_measured'),**dict.fromkeys(a.missing,'missing')}
    options={'missing':literals,'numeric_missing':dict.fromkeys(a.numeric_missing,'missing'),
             'unicode_minus':a.unicode_minus,'censor':a.censor}
    reading={'encoding':a.encoding}
    if a.delimiter is not None:
        reading['delimiter']=a.delimiter
    index=deliver(a.source,a.dictionary,a.output,a.case_id,prefer=a.prefer,numbers=options,input=reading)
    return json.loads((Path(a.output)/index['report']).read_text(encoding='utf8'))


def main(args):
    if args and args[0]=='select':
        q=select_files(args[1:])
    else:
        if len(args) not in (1,2):
            raise SystemExit('Usage: python wide.py PATH_TO_OUTPUT [NEW_OUTPUT] or python wide.py select --help')
        q=check(args[0])
        if len(args)==2:
            folder=Path(args[0])/'cleaning'
            setup=clean.read_json((folder/'rules.json').read_text(encoding='utf8'))
            write_bundle(Path(args[1]),(folder/'source.bin').read_bytes(),(folder/'dictionary.bin').read_bytes(),setup)
            q=check(args[1])
    summary={k:q[k] for k in ('status','source_rows','total_cells','selected_cells','selected_zeros',
                             'selected_source_zeros','censored_cells','selected_censored','conflict_count')}
    summary['conflicts']=q['conflicts'][:5]
    summary['by_metric']=dict(list(q['by_metric'].items())[:12])
    print(json.dumps(summary,ensure_ascii=True))


if __name__=='__main__':
    main(sys.argv[1:])
