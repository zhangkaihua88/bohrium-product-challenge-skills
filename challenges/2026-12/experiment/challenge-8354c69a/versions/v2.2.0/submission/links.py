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
    for field in ('run','channel','host','machine','device','request_id'):
        if field not in ('run','channel') and (field not in e or field not in w): continue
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
        if e.get('duration_ms') not in ('',None):
            duration=Decimal(str(e['duration_ms']))*1000
            if not duration.is_finite() or duration<0 or duration!=duration.to_integral_value() or duration>10**18:
                raise ValueError('expected duration in whole microseconds')
            if duration>0:
                stop=left+int(duration);limit=left+right
                if stop+err<=0 or left-err>=limit:state='outside'
                elif stop-err<=0 or left+err>=limit:state='boundary'
                elif left-err<0 or stop+err>limit:state='overlap'
                else:state='inside'
                if not err and state in ('inside','overlap'):
                    record['clip_us']=[max(0,left),min(stop,limit)]
                return dict(record,state=state,jitter_ms=str(e['jitter_ms']))
            if not err and left>=0 and right>0:record['clip_us']=[left,left]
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
        possible=[a for a in matches if a['state'] not in ('outside','other')]
        if not all(k(e)):state='unknown'
        elif not matches or all(m['state']=='other' for m in matches): state='other'
        elif not possible: state='outside'
        elif len(possible)>1:state='ambiguous'
        else:state=possible[0]['state']
        for f in ('host','machine','device','request_id','event_id','duration_ms'):
            if f in e:row[f]=e[f]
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

def merged_time(segments):
    """Union of observed half-open spans, in integer microseconds relative to the window."""
    kept=[]
    for a,b in sorted(segments):
        if b<=a:continue
        if not kept or a>kept[-1][1]:kept.append([a,b])
        else:kept[-1][1]=max(kept[-1][1],b)
    return kept,sum(b-a for a,b in kept)

def coverage(windows,events,links,trend):
    """Coverage of known intervals, not critical-path attribution. A point adds no information on length."""
    if not any(r.get('duration_ms') not in (None,'') for r in events):return {}
    identity=('run','channel','host','machine','device','request_id','event_id')
    groups=defaultdict(list)
    for r,link in zip(events,links):
        if r.get('event_id'):
            groups[tuple(r.get(k) for k in identity)].append((r,link))
    for group in groups.values():
        if len(group)==1:continue
        def signature(r):
            try:
                return (utc(r['timestamp']),num(r.get('jitter_ms')),num(r.get('duration_ms')),r.get('event'))
            except (ValueError,OverflowError):return ('unverified time',r['ref'])
        signatures={signature(r) for r,_ in group}
        if len(signatures)>1:
            for r,link in group:link['conflict']=True
        else:
            for r,link in group[1:]:link['repeat_of']=group[0][0]['ref']
    work=defaultdict(list);unchecked=[]
    for row in links:
        if row.get('repeat_of'):continue
        if row.get('conflict') or row['state'] in ('boundary','nominal','ambiguous','unknown'):
            unchecked.append(row['source']);continue
        candidates=[m for m in row['links'] if m['state'] in ('inside','overlap')]
        if len(candidates)!=1:continue
        m=candidates[0]
        if 'clip_us' not in m:
            unchecked.append(row['source']);continue
        work[m['window']].append((row['event'],row['source'],m['clip_us']))
    by={}
    for w in windows:
        key=w['ref']; parts=work[key]
        spans,total=merged_time([s for _,_,s in parts])
        per_kind=defaultdict(list)
        for kind,_,s in parts:per_kind[kind].append(s)
        by[key]=dict(rows=[p[1] for p in parts],union_ms=total/1000,spans_us=spans,
                     overlap_ms=(sum(b-a for _,_,(a,b) in parts)-total)/1000,
                     by_kind_ms={k:merged_time(s)[1]/1000 for k,s in per_kind.items()})
    comparisons=[];rows={w['ref']:w for w in windows}
    for z in trend.get('paired',[]):
        if z['metric'] not in ('time_ms','latency_ms','duration_ms','elapsed_ms','wall_ms'):continue
        a,b=(by[f] for f in z['source'])
        if not a['rows'] and not b['rows']:continue
        x,y=a['union_ms'],b['union_ms']
        diff=Decimal(str(y))-Decimal(str(x)); delta=Decimal(str(z['after']))-Decimal(str(z['before']))
        durations=[(utc(rows[f]['end'])-utc(rows[f]['start'])).total_seconds() for f in z['source']]
        same=all(Decimal(str(t))*1000==Decimal(str(v)) for t,v in zip(durations,[z['before'],z['after']]))
        comparisons.append(dict(channel=z['channel'],metric=z['metric'],rows=z['source'],covered_ms=[x,y],
                    change_ms=float(diff),conditional_remainder_ms=float(delta-diff) if same else None))
    return dict(windows=by,pairs=comparisons,unquantified=unchecked)

def describe_times(parts,work):
    if not parts.get('windows') or not parts.get('events'):return ''
    if any(len(parts[k])!=1 for k in ('windows','events')):return 'Multiple window/event tables. Verify cross-file identity before pairing.'
    wins=parts['windows'][0];events=parts['events'][0]
    if len(wins)*len(events)>500000:return 'Large event tables. Divide by run and channel before matching.'
    trend=changes(wins);links=index_events(wins,events)
    spans=coverage(wins,events,links,trend)
    dump(work/'timing.json',dict(trend=trend,events=links,coverage=spans))
    content=['timing.json 试算：核对双方共有身份键与 UTC [start,end)。inside 全在窗内，boundary 可能，overlap 确认相交，nominal 无误差资料。']
    if spans:
        content.append('时长仅计可定位且已同步的已知区间，事件时点不是时长。先核实是否均为同步阻塞，账面差不能证明因果。')
        for rec in spans['pairs'][:5]:
            x,y=rec['covered_ms']
            val=rec['conditional_remainder_ms']
            tail='测量范围与墙钟窗不同，不相减' if val is None else f'若为同口径串行阻塞，耗时增量减覆盖净变={val} ms'
            content.append(f"{rec['channel']} 已记录区间并集 {x}→{y} ms，净变 {rec['change_ms']} ms。{tail}")
        for k,r in [(k,v) for k,v in spans['windows'].items() if v['rows']][:5]:
            content.append(f"{k} {str(r['rows'][:8])} 各类覆盖{str(r['by_kind_ms'])[:120]} ms，去重后另扣重叠 {r['overlap_ms']} ms，合并 {r['union_ms']} ms")
        if spans['unquantified']:content.append('未计时长（未知/待核） '+str(spans['unquantified'][:8]))
    if trend:
        content.append(f"顺序 {trend['order']}，两轮取值不重合的条件 {trend['disjoint_conditions']}，缺对照或不唯一 {trend['unpaired'][:6]}")
        for r in trend['paired'][:6]:
            content.append(f"{r['channel']} {r['metric']} {r['before']} → {r['after']} Δ={r['delta']} percent={r['percent']} {r['source']}")
    for e in links[:10]:
        note=' '.join(f"{m['window']} "+(f"裁入{m['clip_us']}μs" if 'clip_us' in m else m.get('why',f"距终点{m.get('before_end_ms','?')}ms")) for m in e['links'][:2])
        more=' 冲突暂缓' if e.get('conflict') else ' 重复 '+e['repeat_of'] if e.get('repeat_of') else ''
        content.append(f"{e['source']} {e['run']}/{e.get('host','')}/{e['channel']} {e['event'][:45]} → {e['state']} {note}{more}")
    content.append('判因要核对同一事件是否也出现在正常对照，优先查能改变排序的那条原始记录。')
    return '\n'.join(content)

