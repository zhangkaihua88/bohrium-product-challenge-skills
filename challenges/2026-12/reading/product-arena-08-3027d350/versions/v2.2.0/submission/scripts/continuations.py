"""Reversible reconstruction of continued tables. Page tables remain authoritative."""
import csv
import re


def matrix(table):
    lookup={c['anchor']:c for c in table['cells']}
    return [[lookup[key].get('display',lookup[key]['text']) if key else None
             for key in row] for row in table['grid_anchors']]


def norm(row):
    # SI prefixes are case-sensitive. Don't normalize signs, units, or capitalization.
    return tuple(re.sub(r'\s+',' ',(word or '')).strip() for word in row)


def header_depth(table):
    first=[c for c in table['cells'] if c['row']==1]
    return 2 if any(c['colspan']>1 or c['rowspan']>1 for c in first) else 1


def assemble(doc):
    """Join only explicit continuations with matching label, headers and adjacency."""
    links={}
    out=[]
    findings=[]
    for table in doc.get('tables',[]):
        header_count=header_depth(table)
        rows=matrix(table)
        if len(rows)<=header_count:
            continue
        headers=rows[:header_count]
        key=table.get('continuation_candidate')
        prev=links.get(key)
        caption=table.get('caption','')
        explicit=bool(re.search(r'(?:\bcontinued\b|\bcont[’\x27]?d\b|\bcont\.|续表|[（(]续[）)]|接上页)',caption,re.I))
        label=table['id']
        compatible=(explicit and prev is not None and prev['pages'][-1]+1==table['page']
            and all(all(norm(row)) for row in headers)
            and all(not c.get('needs_review') for c in table['cells'] if c['row']<=header_count)
            and not prev['header_uncertain']
            and list(map(norm,prev['headers']))==list(map(norm,headers)))
        if compatible:
            group=prev
            table['continued_from']=key
        else:
            if explicit:
                findings.append(dict(kind='review',document=doc['id'],page=table['page'],table=label,
                    reason='Continuation kept separate. Compare the page sequence, table number, header text and units.',
                    previous_table=key,previous_headers=prev['headers'] if prev else None,current_headers=headers))
            group=dict(id=label,caption=caption,source_tables=[],pages=[],headers=headers,rows=[],row_sources=[],
                       header_uncertain=any(c.get('needs_review') for c in table['cells'] if c['row']<=header_count))
            out.append(group)
        group['source_tables'].append(label)
        group['pages'].append(table['page'])
        for number,row in enumerate(rows[header_count:],header_count+1):
            group['rows'].append(row)
            group['row_sources'].append(dict(page=table['page'],table=label,row=number))
        links[label]=group
    return out,findings


def export(groups,output):
    # Fixed names are built solely from internal document, physical page and table numbers.
    for group in groups:
        label=group['id']
        if not re.fullmatch(r'd\d+-p\d+-t\d+',label):
            raise ValueError('Invalid table ID.')
        relative='tables/'+label+'.csv'
        target=output/relative
        if output not in target.resolve().parents:
            raise ValueError('Table destination outside output.')
        target.parent.mkdir(parents=True,exist_ok=True)
        with target.open('w',newline='',encoding='utf-8') as stream:
            writer=csv.writer(stream,lineterminator='\n')
            writer.writerows(group['headers'])
            writer.writerows(group['rows'])
        group['csv']=relative


def audit(groups,output,physical):
    issues=[]
    for group in groups:
        label=group['id']
        if 'csv' in group:
            path=(output/group['csv']).resolve()
            if output not in path.parents or not path.is_file():
                issues.append('Missing table CSV '+label)
            else:
                with path.open(encoding='utf-8-sig',newline='') as stream:
                    actual=list(csv.reader(stream))
                expected=[[s if s is not None else '' for s in r] for r in group['headers']+group['rows']]
                if actual!=expected:
                    issues.append('Logical table CSV differs from verified rows '+label)
        if len(group['row_sources'])!=len(group['rows']):
            issues.append('Incomplete row references '+label)
        for locator,row in zip(group['row_sources'],group['rows']):
            t=physical.get(locator['table'])
            i=locator['row']-1
            if t is None or t['page']!=locator['page'] or not 0<=i<len(t['grid']) or t['grid'][i]!=row:
                issues.append('Logical row not found in physical table '+label)
                break
    return issues
