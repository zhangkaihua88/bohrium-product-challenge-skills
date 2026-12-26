"""Locate candidate filename columns without inferring a specimen identity."""
from collections import Counter,defaultdict
from pathlib import Path
import json
from records import column,dump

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

