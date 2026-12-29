"""Read publisher-derived JSON, isolating sources before indexing any paragraphs. Stdlib."""
import hashlib
import json
import re
from pathlib import Path

def load(path):
    return Path(path).read_text(encoding='utf-8-sig')

def read(path):
    return json.loads(load(path))

def packed(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)

def digest(blob):
    return hashlib.sha256(blob).hexdigest()

def write(path, data):
    path = Path(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = path.with_suffix(path.suffix + '.new')
    temp.write_bytes(data.encode('utf-8'))
    temp.replace(path)

def dump(path, obj):
    write(path, json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n')

def first(d, *keys):
    if not isinstance(d, dict):
        return ''
    for key in keys:
        if isinstance(d.get(key), (str, int, float)) and str(d[key]).strip():
            return str(d[key]).strip()
    return ''

def flat(x):
    return ' '.join(x.split())

def doi(x):
    return re.sub(r'^(?:(?:https?://)?(?:dx\.)?doi\.org/|doi:\s*)', '', str(x).strip(), flags=re.I).casefold()

def sid(obj):
    return first(obj, 'source_id','sourceId','article_id','paper_id','document_id','doc_id')

def meta(obj):
    if not isinstance(obj, dict):
        return {}
    res = {}
    for key in ['metadata','article_meta','bibliography','meta','paper','article','source']:
        if isinstance(obj.get(key), dict):
            res.update(meta(obj[key]))
    for key, choices in {'source_id':['source_id','sourceId','paper_id','doc_id','document_id'],
                         'doi':['doi','DOI','article_doi','source_doi'],
                         'title':['title','article_title','paper_title'],
                         'authors':['authors','author','author_names'],
                         'license':['license','license_url','licence'],
                         'declared_hash':['sha256','source_sha256','content_sha256','original_sha256']}.items():
        for k in choices:
            if obj.get(k):
                res[key] = obj[k]
                break
    return res

def escape(k):
    return str(k).replace('~','~0').replace('/','~1')

def pointer(obj, path):
    for k in path.lstrip('/').split('/') if path else []:
        k = k.replace('~1','/').replace('~0','~')
        obj = obj[int(k)] if isinstance(obj, list) else obj[k]
    return obj

def discover_entries(manifest):
    result = {}
    groups={'papers','documents','sources','items','articles','corpus','records','works'}
    def visit(obj, key='', group=False):
        if isinstance(obj, list):
            for item in obj:
                visit(item, group=group)
        elif isinstance(obj, dict):
            if any(isinstance(obj.get(k),(dict,list)) for k in groups) and not key:
                for k in obj:
                    if k in groups:visit(obj[k],group=True)
                return
            code = sid(obj) or (first(obj,'id') or key if group else '')
            if code and (group or meta(obj).get('doi')):
                result[code] = obj
                return
            for k,v in obj.items():
                if isinstance(v, (dict,list)):
                    visit(v,'' if k in groups else k, k in groups or
                          (group and isinstance(v,dict)) or (isinstance(v,dict) and bool(meta(v).get('doi'))))
    visit(manifest,group=isinstance(manifest,list))
    return result

def rows(obj, default='', path='', section='', group='', mapkey='', config=None):
    """Yield original strings and JSON pointers. Never invent a paragraph id."""
    config = config or {}
    if isinstance(obj,list):
        for i,item in enumerate(obj):
            yield from rows(item, default, path+'/'+str(i), section, group, config=config)
    elif isinstance(obj,dict):
        known=config.get('_known',())
        named=first(obj,'id') if any(k in obj for k in ('paragraphs','sections','body','paras')) else ''
        name = (first(obj,config.get('source_key','')) or sid(obj) or sid(obj.get('source')) or
                (named if named in known else '') or (first(obj,'source') if first(obj,'source') in known else '') or default)
        section = first(obj,'section_title','section','heading','sec_title','section_name') or section
        body = next((obj[k] for k in (config.get('text_key',''),'text','paragraph_text','content','plain_text','body_text','paragraph','full_text','raw_text','value') if isinstance(obj.get(k),str) and obj[k].strip()),'')
        pid = first(obj,config.get('id_key',''),'paragraph_id','paragraphId','pid','para_id','jats_id','p_id')
        if not pid and (group or body):
            pid = first(obj,'id','key','label') or mapkey
        if pid and body:
            yield name, pid, section, body, path, first(obj,'source_doi','article_doi','doi')
            return
        for k,v in obj.items():
            if k in ('references','bibliography','authors','metadata','citations','license','output_contract'):
                continue
            is_para = k in ('paragraphs','body_paragraphs','paras','passages','paragraph_map','p','content_blocks')
            token = path+'/'+escape(k)
            if isinstance(v,(list,dict)):
                owner=k if k in known and not group else name
                yield from rows(v,owner,token,section, 'p' if is_para else '',k if group and isinstance(v,dict) else '',config)
            elif group and isinstance(v,str) and v.strip() and k not in ('section','title','type','heading','id','source_id'):
                yield name, k, section, v, token, ''
    # Flat text without an assigned paragraph id is not an evidence record.

def inspect(root, layout=None):
    root = Path(root)
    case = read(root/'case.json')
    if 'case_id' not in case:
        raise ValueError('case.json missing case_id')
    hashes, files, warnings = {}, {}, []
    for f in sorted(root.rglob('*')):
        if f.is_symlink() or not f.is_file():
            continue
        rel = f.relative_to(root).as_posix()
        if f.suffix.lower() in ('.json','.xml','.md'):
            hashes[rel] = digest(f.read_bytes())
        if f.suffix.lower()=='.json' and rel != 'case.json':
            try:
                files[rel] = read(f)
            except (UnicodeError, ValueError) as e:
                warnings.append('unreadable JSON '+rel+': '+str(e))
    def find(name):
        return next((f for f in files if Path(f).name==name),None)
    manifest = discover_entries(files.get(find('corpus-manifest.json'),{}))
    chosen, combo = {}, find('material.json')
    if layout is not None:
        for spec in layout['files']:
            if spec['file'] not in files:
                raise ValueError('unknown relative file in layout: '+str(spec['file']))
            chosen[spec['file']] = spec
    else:
        for f in files:
            if Path(f).name in ('primary-material.json','secondary-material.json','material.json'):
                chosen[f] = {}
    records, catalog, blocked, orphan = {}, {}, set(), []
    def register(k, values, origin):
        c = catalog.setdefault(k, {'source_id':k, 'metadata_files':[]})
        if origin not in c['metadata_files']:
            c['metadata_files'].append(origin)
        for attr,v in values.items():
            if not v or attr=='source_id':
                continue
            if attr=='doi' and c.get('doi') and doi(v)!=doi(c['doi']):
                warnings.append('DOI mismatch for '+k+' at '+str(origin)+'; verify against manifest')
                blocked.add(k)
            c.setdefault(attr, v)
    for k,v in manifest.items():
        register(k,meta(v),find('corpus-manifest.json'))
    # Prefer explicitly identified paragraphs of the organiser's combined index.
    for f in sorted(chosen, key=lambda x:x!=combo):
        cfg = dict(chosen[f],_known=set(manifest))
        raw = files[f]
        obj = pointer(raw,cfg.get('pointer',''))
        multiple = cfg.get('combined',f==combo)
        info = meta(raw)
        # A combined document's top-level metadata belongs to one paper only;
        # never allow a root source ID to flow to unlabelled rows.
        if multiple and isinstance(obj,dict):
            obj={k:v for k,v in obj.items() if k not in ('source_id','sourceId','source','paper_id','article_id','document_id','doc_id','id')}
        hints = []
        if not multiple:
            if cfg.get('source_id'):
                hints.append(str(cfg['source_id']))
            elif info.get('source_id'):
                hints.append(str(info['source_id']))
            for k,entry in manifest.items():
                if ((info.get('doi') and doi(info['doi'])==doi(meta(entry).get('doi',''))) or
                    (info.get('title') and flat(str(info['title']))==flat(str(meta(entry).get('title','')))) or
                    Path(f).name in packed(entry) or
                    (Path(f).name.split('-')[0] in ('primary','secondary') and
                     Path(f).name.split('-')[0] in (k+' '+first(entry,'role','kind')).lower())):
                    hints.append(k)
            if cfg.get('source_id'):
                hints = hints[:1]
        parsed = list(rows(obj,path=cfg.get('pointer',''),config=cfg))
        if not parsed:
            warnings.append('no identifiable paragraphs: '+f)
            continue
        tags = {t[0] for t in parsed if t[0]}
        default = hints[0] if len(set(hints))==1 else ''
        if not default and len(tags)==1 and not multiple:
            default = next(iter(tags))
        if not multiple and len(set(hints))>1:
            warnings.append('conflicting source metadata '+f+'; check IDs manually')
            orphan.extend([[f,ptr,tag,p] for tag,p,_,_,ptr,_ in parsed])
            continue
        if multiple and len(manifest)==1 and not tags:
            default = next(iter(manifest))
        for tag,p,sec,t,ptr,d in parsed:
            k = tag or default
            if not k and d:
                choices = [s for s,entry in manifest.items() if doi(d)==doi(meta(entry).get('doi',''))]
                if len(choices)==1:
                    k = choices[0]
            if not k or (not multiple and default and tag and tag!=default) or (manifest and k not in manifest):
                orphan.append([f,ptr,k,p])
                continue
            register(k, {} if multiple else info, f)
            if d:
                register(k,{'doi':d},f)
            key = (k,p)
            loc = {'file':f,'pointer':ptr}
            if key not in records:
                records[key] = {'source_id':k,'paragraph_id':p,'section':sec,'text':t,'locations':[loc]}
            elif flat(records[key]['text'])==flat(t):
                records[key]['locations'].append(loc)
                if sec and not records[key]['section']:
                    records[key]['section']=sec
            else:
                warnings.append('ambiguous paragraph '+k+'#'+p+' at '+f+ptr+'; quarantined')
                records[key]['blocked']=True
    if orphan:
        warnings.append(f'{len(orphan)} unmatched source rows; check layout and unassigned. First: '+packed(orphan[:2]))
    lookup, bydoi = {}, {}
    for (k,p),r in records.items():
        if not r.get('blocked') and k not in blocked:
            lookup[(k,p)] = r
    for k,c in catalog.items():
        if c.get('doi'):
            d = doi(c['doi'])
            if d in bydoi:
                warnings.append('duplicate DOI for '+k+' and '+bydoi[d]+'; resolve source labels before merging')
                lookup = {key:v for key,v in lookup.items() if key[0]!=k}
            else:
                bydoi[d]=k
        c['paragraph_count']=sum(a==k for a,b in lookup)
        if not c['paragraph_count']:
            warnings.append('no usable text: '+k)
    if len({k for k,p in lookup})<2:
        warnings.append('fewer than two distinct usable papers; no two-paper inference')
    return case, list(catalog.values()), lookup, list(dict.fromkeys(warnings)), hashes, orphan

def index(root,work,layout=None):
    work = Path(work)
    case,sources,lookup,warnings,hashes,orphans = inspect(root,layout)
    dump(work/'inventory.json',{'case_id':case['case_id'],'sources':sources,'warnings':warnings,
            'files_sha256':hashes,'output_contract':case.get('output_contract'),'unassigned':orphans})
    write(work/'paragraphs.jsonl',''.join(packed(x)+'\n' for x in lookup.values()))
    # Keep the original paragraph ID.
    write(work/'lines.txt',''.join(f'{s}#{p}\t{r["section"]}\t{flat(r["text"])}\n' for (s,p),r in lookup.items()))
    print(packed({'case_id':case['case_id'],'sources':[[s['source_id'],s.get('doi'),s.get('title'),s['paragraph_count']] for s in sources],
                  'warnings':warnings[:6],'fields':case.get('output_contract'),'read':'inventory.json, lines.txt, paragraphs.jsonl'}))
