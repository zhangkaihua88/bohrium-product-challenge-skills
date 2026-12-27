"""Link archived records by identity and bounded time. Never infer a specimen from row order."""
from collections import Counter,defaultdict
from pathlib import Path
import json
from records import column,dump,table,num
from datetime import datetime,timezone
from decimal import Decimal,InvalidOperation
import re

def propose(inventory,work):
    files=[x['file'] for x in inventory if Path(x['file']).suffix.lower() in ('.csv','.tsv','.txt','.asc','.dat','.tab','.mat','.xls','.xlsx')]
    if len(files)<2: return []
    keys={}
    for p in files:
        for k in {Path(p).name,Path(p).stem}:
            keys.setdefault(k,[]).append(p)
    candidates=[]
    for f in inventory:
        for tab in f.get('sheets',[]):
            sh=json.loads((work/(tab['ref']+'.json')).read_text('utf8'))
            columns=defaultdict(dict)
            for i,j,v,formula,fmt in sh['cells']:
                if v is None or isinstance(v,bool): continue
                columns[column(j)][i]=str(v).strip()
            for col,items in columns.items():
                matches={i:keys[x] for i,x in items.items() if x in keys}
                if len(matches)<2 or len(set(items[i] for i in matches))<2: continue
                flat=[p for paths in matches.values() for p in paths]
                represented=set(flat)
                folders={str(Path(p).parent) for p in represented}
                suffixes={Path(p).suffix for p in represented}
                neighbors={p for p in files if str(Path(p).parent) in folders and Path(p).suffix in suffixes}
                other=[dict(row=i,value=x) for i,x in items.items() if i>=min(matches) and i not in matches]
                candidates.append(dict(book=f['file'],sheet=sh['name'],ref=tab['ref'],column=col,rows=len(matches),matches=matches,
                    collision_rows=[i for i,group in matches.items() if len(group)>1],repeated=[p for p,n in Counter(flat).items() if n>1],
                    unmatched_cells_after_first_hit=other,unlinked_neighbors=sorted(neighbors-represented)))
    candidates.sort(key=lambda c:-c['rows'])
    dump(work/'links.json',candidates)
    return candidates


# Evidence links are temporal compatibility checks. They do not infer causation.
def utc(x):
    value=str(x).strip()
    if not re.fullmatch(r'\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)',value):
        raise ValueError('explicit timezone and date required')
    dt=datetime.fromisoformat(value.replace('Z','+00:00'))
    return dt.astimezone(timezone.utc)

def classify_event(w,e):
    """Compare a closed event uncertainty interval to a half-open window. Exact integer microseconds."""
    def key(x):return str(x).strip() if x is not None else ''
    for field in ('run','channel'):
        a,b=key(w.get(field)),key(e.get(field))
        if not a or not b:return dict(state='unknown',why='missing '+field)
        if a!=b:return dict(state='other',why=field+' differs')
    try:
        t=utc(e['timestamp']);start=utc(w['start']);end=utc(w['end'])
        if start>=end:raise ValueError('nonpositive window')
        def us(d):return (d.days*86400+d.seconds)*1000000+d.microseconds
        left,right=us(t-start),us(end-t)
        record=dict(utc=t.isoformat(),after_start_ms=left/1000,before_end_ms=right/1000)
        if 'jitter_ms' not in e:
            return dict(record,state='nominal',why='no time error supplied',nominal_inside=left>=0 and right>0)
        err=Decimal(str(e['jitter_ms']))*1000
        if not err.is_finite() or err<0: raise ValueError('invalid uncertainty')
        if left+err<0 or right<=-err: state='outside'
        elif left>=err and right>err: state='inside'
        else: state='boundary'
        return dict(record,state=state,jitter_ms=str(e['jitter_ms']))
    except (InvalidOperation,KeyError,ValueError,OverflowError):
        return dict(state='unknown',why='check date, zone, time order or uncertainty')

def index_events(windows,events):
    index=defaultdict(list)
    k=lambda r:(r.get('run'),r.get('channel'))
    for w in windows:index[k(w)].append(w)
    result=[]
    for e in events:
        row={'source':e['ref'],'run':e['run'],'channel':e['channel'],'event':e.get('event','')}
        matches=[]
        for w in index.get(k(e),[]):
            verdict=classify_event(w,e)
            matches.append(dict(window=w['ref'],**verdict))
        possible=[a for a in matches if a['state']!='outside']
        if not all(k(e)):state='unknown'
        elif not matches: state='other'
        elif not possible: state='outside'
        elif len(possible)>1:state='ambiguous'
        else:state=possible[0]['state']
        result.append(dict(row,state=state,links=matches))
    return result

def timed_table(path,label):
    """Conservative auto-detection only for explicit column meanings."""
    rows,_,_=table(path)
    if not rows:return
    head=[s.strip().lower() for s in rows[0][1]]
    if not {'run','channel'}<=set(head):return
    role='windows' if {'start','end'}<=set(head) else 'events' if 'timestamp' in head else None
    if not role:return
    if len(set(head))!=len(head):raise ValueError('duplicate time-table columns')
    entries=[]
    for n,r in rows[1:]:
        if not r:continue
        if len(r)!=len(head):raise ValueError(f'invalid width at {n}')
        entries.append(dict(dict(zip(head,[v.strip() for v in r])),ref=f'{label}:L{n}'))
    return role,entries

def changes(windows):
    """Two non-overlapping runs. Pair only unique channels. Never fill missing channels."""
    groups=defaultdict(list)
    for w in windows:groups[w['run']].append(w)
    if len(groups)!=2:return {}
    try:
        if any(not w['run'] or utc(w['start'])>=utc(w['end']) for w in windows):return {}
        a,b=sorted(groups,key=lambda name:min(utc(w['start']) for w in groups[name]))
        if max(utc(w['end']) for w in groups[a])>min(utc(w['start']) for w in groups[b]):return {}
    except (ValueError,KeyError,OverflowError):return {}
    metrics=[f for f in windows[0] if re.search(r'_(?:ms|us|s|mm|um|n|mv|hz|mb|gb|pct)$',f)
             and f not in ('jitter_ms','clock_offset_ms','offset_ms')]
    common=[];defer=[];bad=[]
    for ch in sorted({r['channel'] for r in windows}):
        pair=[[w for w in groups[name] if w['channel']==ch] for name in [a,b]]
        if not ch or any(len(rows)!=1 for rows in pair):defer.append(ch);continue
        u,v=pair[0][0],pair[1][0]
        for metric in metrics:
            x,y=num(u[metric]),num(v[metric])
            if x is None or y is None:bad.append([ch,metric]);continue
            x,y=Decimal(str(x)),Decimal(str(y))
            common.append(dict(channel=ch,source=[u['ref'],v['ref']],metric=metric,before=float(x),after=float(y),
                               delta=float(y-x),percent=float(100*(y-x)/x) if x>0 else None))
    separated=[]
    for k in ('host','machine','batch','device','lot','load','setting','operator'):
        if all(r.get(k) for r in windows) and not {r[k] for r in groups[a]} & {r[k] for r in groups[b]}:separated.append(k)
    return dict(order=[a,b],paired=common,unpaired=defer,missing=bad,disjoint_conditions=separated)

def describe_times(parts,work):
    if not parts.get('windows') or not parts.get('events'):return ''
    if any(len(parts[k])!=1 for k in ('windows','events')):return 'Multiple window/event tables. Verify cross-file identity before pairing.'
    wins=parts['windows'][0];events=parts['events'][0]
    if len(wins)*len(events)>500000:return 'Large event tables. Divide by run and channel before matching.'
    trend=changes(wins);links=index_events(wins,events)
    dump(work/'timing.json',dict(trend=trend,events=links))
    content=['timing.json 试算：同 run 与 channel，UTC [start,end)，误差区间全在窗内才算 inside，boundary 只可能，nominal 无误差资料。仅为时间关联。']
    if trend:
        content.append(f"顺序 {trend['order']}，两轮取值不重合的条件 {trend['disjoint_conditions']}，缺对照或不唯一 {trend['unpaired'][:6]}")
        for r in trend['paired'][:6]:
            content.append(f"{r['channel']} {r['metric']} {r['before']} → {r['after']} Δ={r['delta']} percent={r['percent']} {r['source']}")
    for e in links[:10]:
        note=' '.join(f"{m['window']} {m['state']} 距终点{m.get('before_end_ms','?')}ms" for m in e['links'][:2])
        content.append(f"{e['source']} {e['run']}/{e['channel']} {e['event'][:65]} → {e['state']} {note}")
    content.append('判因要核对同一事件是否也出现在正常对照，优先查能改变排序的那条原始记录。')
    return '\n'.join(content)

