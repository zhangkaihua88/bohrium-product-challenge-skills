"""Edit existing scientific SVG elements in place; keep the plot and its legend keyed together."""
from copy import deepcopy
import re

from extract import draft, tag, label, texts, under, load, require, num
from draw import fmt, symbol
from placements import basis, check_counts, placement_counts
import framed

SKIP={'metadata','clipPath','mask','pattern','style','defs','marker','symbol','title','desc'}
SHAPES={'rect','ellipse','circle','line','path','polyline','polygon','use'}
ROLES=('series','stages')
KEYS={'font':'font-family','size':'font-size','ink':'fill','weight':'font-weight',
      'fill':'fill','stroke':'stroke','width':'stroke-width','radius':'rx',
      'dash':'stroke-dasharray','stroke_width':'stroke-width','stroke_dasharray':'stroke-dasharray'}
PAINT={'stroke','stroke-width','fill','stroke-linecap','stroke-linejoin','stroke-dasharray','rx','ry'}


def palette(raw):
    result={}
    for k,v in raw.items():
        base=KEYS.get(k,k.replace('_','-'))
        if base in PAINT:
            result[base]=' '.join(map(str,v)) if isinstance(v,list) else v
    return result


def prepare(folder,config,flow):
    """Accept a small optional override, independent of the number of drawn primitives."""
    plan=draft(folder)
    style=load(under(folder,plan['style_source'])) if plan.get('style_source') else {}
    for k in ['theme','terms','assets','stage_aliases','expected_uses']:
        if k in config:
            plan.setdefault(k,{}).update(config[k])
    for k in ['style_file','map_file','result','engine','require_assets','style_extra','expected_legends','expected_icons']:
        if k in config:
            plan[k]=config[k]
    if flow:
        flow_styles=style.get('stages',{})
        for key,value in flow_styles.items() if isinstance(flow_styles,dict) else ():
            if isinstance(value,dict):
                inverse={'fill':'fill','stroke':'stroke','stroke-width':'width','rx':'radius'}
                plan.setdefault('stages',{})[key]={inverse[k]:v for k,v in palette(value).items() if k in inverse}
        for key,value in style.get('stage_colors',{}).items():
            if isinstance(value,str):
                plan.setdefault('stages',{}).setdefault(key,{})['fill']=value
    else:
        native={'specified':list(plan['theme'])}
        if style.get('wrap_labels') is True:
            native['wrap_labels']=True
        for group in ROLES:
            table=style.get(group,{})
            native[group]={k:palette(v) for k,v in table.items() if isinstance(v,dict)} if isinstance(table,dict) else {}
            for k,v in config.get(group,{}).items():
                native[group][k]=palette(v)
        for table in ('node_colors','stage_colors','stage_palette','palette'):
            colors=style.get(table,{})
            if isinstance(colors,dict):
                for k,v in colors.items():
                    if isinstance(v,str) and (table!='palette' or k in plan['assets'] or k in plan['terms'].values()):
                        native['stages'].setdefault(k,{})['fill']=v
        plan['native']=native
    for f in plan['figures']:
        if not flow:
            f.update(mode='native',direction='source')
        selected=config.get('files',{}).get(f['source'],{})
        for k in ['name','svg','png','count','direction','pixels','layout','replace','bind','protect','expected_icons']:
            if k in selected:
                f[k]=selected[k]
    if config.get('only'):
        picks=config['only']
        plan['figures']=[f for f in plan['figures'] if f['source'] in picks]
        require(set(picks)=={f['source'] for f in plan['figures']},'requested figure absent')
    return plan


def set_style(node,attrs,css):
    """Keep presentation attrs editable. Match cascade priority when author CSS is present."""
    if not attrs:
        return
    src=node.get('style','')
    rest=[part.strip() for part in src.split(';') if part.strip() and
          part.partition(':')[0].strip().lower() not in attrs]
    for name,value in attrs.items():
        value=fmt(value)
        require(not re.search(r'[;{}]|!important|url\s*\(',value,re.I),'use a single literal style value')
        node.set(name,value)
        if css or (src and name.startswith('font-')):
            unit='px' if name in ('font-size','rx','ry') and re.fullmatch(r'\d+(\.\d+)?',value) else ''
            rest.append(name+':'+value+unit+' !important')
    if rest:
        node.set('style',';'.join(rest))
    else:
        node.attrib.pop('style',None)


def slot_box(el):
    require(not texts(el),'provide a simple placeholder without text')
    if tag(el)=='rect':
        return [num(el.get('x',0)),num(el.get('y',0)),num(el.get('width')),num(el.get('height'))]
    require(tag(el) in ('circle','ellipse'),'expected a marked circle/ellipse/rect placeholder')
    rx,ry=(num(el.get(a,el.get('r'))) for a in ['rx','ry'])
    return [num(el.get('cx',0))-rx,num(el.get('cy',0))-ry,rx*2,ry*2]


def native(folder,plan,item,root,theme):
    result=deepcopy(root)
    spec=plan['native']
    series=spec['series']
    stages=spec['stages']
    chosen=set(spec['specified'])
    css=any(tag(el)=='style' for el in root.iter())
    protected=set(item.get('protect',[]))
    bindings=item.get('bind',{})
    found=set()
    ids={e.get('id') for e in root.iter() if e.get('id')}
    require(not protected-ids, 'unresolved protected IDs')
    group_ids={}
    uses=[]
    text_no={e:i for i,e in enumerate(texts(result))}
    approved=plan.get('assets',{})
    elements=list(result.iter())
    inferred={}
    if not series and not bindings and not any(e.get('data-stage') or e.get('data-series') or
            e.get('data-legend-for') or e.get('id') in stages for e in elements):
        for n in item['nodes']:
            el=elements[n['element']]
            if tag(el)!='rect' and n['stage'] not in stages:
                continue
            if n['stage'] in ('node','stage','box'):
                n['stage']=label(texts(result)[n['text'][0]])
            inferred[el]=n
    words={}
    warnings=[]
    legend_items=set()
    for container in elements:
        if framed.legend_group(container):
            items=[g for g in container if tag(g)=='g' and texts(g) and
                   any(tag(c) in SHAPES for c in g.iter())]
            legend_items.update(items or [container])

    def identity(e):
        if not e.get('id'):
            i=len(ids)+1
            while 'art-'+str(i) in ids:
                i+=1
            e.set('id','art-'+str(i))
            ids.add(e.get('id'))
        return e.get('id')

    def semantic(e):
        eid=e.get('id')
        if e in inferred:
            return 'stage',inferred[e]['stage']
        if eid in bindings:
            found.add(eid)
            kind,sep,key=bindings[eid].partition(':')
            require(sep and kind in ('stage','series','legend') and key,'bind as stage:key, series:key or legend:key')
            return kind,key
        # A stage key explains an existing swatch, not another measured object.
        if e in legend_items and not e.get('data-series') and e.get('data-legend-for') not in series:
            names={framed.canonical(label(t),plan) for t in texts(e)} & set(stages)
            declared=e.get('data-legend-for')
            if declared and framed.canonical(declared,plan) in stages:
                names.add(framed.canonical(declared,plan))
            if names:
                require(len(names)==1,'give each stage legend a separate swatch and label group')
                return 'legend',next(iter(names))
        for kind,attr in [('legend','data-legend-for'),('series','data-series'),('stage','data-stage')]:
            if e.get(attr):
                if kind=='series' and e.get('data-role')=='legend':
                    kind='legend'
                return kind,e.get(attr)
        if eid and eid in series:
            return 'series',eid
        if eid and (eid in stages or eid in approved):
            return 'stage',eid
        return None,None

    # Frames do not have to be pre-grouped or carry a special slot.
    # Occurrences with an author-supplied group keep that group's own identity.
    frames=framed.locate(result,item,plan)
    grouped=set()
    for g in elements:
        if tag(g)=='g' and (g.get('data-stage') or g.get('id') in bindings or
                g.get('id') in stages or g.get('id') in approved):
            grouped.update(g.iter())
    flat={}
    for el,q in frames.items():
        if el in grouped:
            continue
        role=q['stage']
        if el.get('id') in bindings:
            declared=bindings[el.get('id')]
            require(declared=='stage:'+role,'declared role conflicts with stage label')
            found.add(el.get('id'))
        row=dict(stage=role,kind='stage',node_id=identity(el),index=len(uses)+1,
                 object_ids=[],text_ids=[],labels=[],original=[],asset=None,box=q['frame']['box'])
        uses.append(row)
        group_ids.setdefault(role,set()).add('stage')
        for j in q['text']:
            old=label(texts(root)[j])
            row['text_ids'].append(identity(texts(result)[j]))
            row['original'].append(old)
            row['labels'].append(item.get('replace',{}).get(str(j),plan.get('terms',{}).get(old,old)))
        flat[el]=row
        for slot in q['slots']:
            flat[slot]=row
        inferred.pop(el,None)

    def visit(e,parent=None,record=None,ancestors=()):
        k=tag(e)
        eid=e.get('id')
        if k in SKIP or eid in protected or e.get('data-protect') in ('1','true'):
            return
        if e in flat:
            record=flat[e]
            kind=key=None
        else:
            kind,key=semantic(e)
        if key:
            key=framed.canonical(key,plan) if kind=='stage' else plan.get('stage_aliases',{}).get(key,key)
            if kind!='stage' and series and not (kind=='legend' and key in stages):
                require(key in series,'unknown series or legend: '+key)
            record=dict(stage=key,kind=kind,node_id=identity(e),index=len(uses)+1,
                        object_ids=[],text_ids=[],labels=[],original=[],asset=None)
            if kind=='legend' and key in stages and key not in series:
                record['explains']='stage'
            uses.append(record)
            if e in inferred:
                for j in inferred[e]['text']:
                    old=label(texts(root)[j])
                    record['text_ids'].append(identity(texts(result)[j]))
                    record['original'].append(old)
                    record['labels'].append(item.get('replace',{}).get(str(j),plan.get('terms',{}).get(old,old)))
            group_ids.setdefault(key,set()).add(kind)
        role=e.get('data-role','')
        classes=set(e.get('class','').split())
        if k in ('text','tspan'):
            attrs={}
            if 'font' in chosen:attrs['font-family']=theme['font']
            if 'ink' in chosen:attrs['fill']=theme['ink']
            # Honor a scientific run's local superscript/subscript even if a page-wide
            # tspan selector resets its baseline or size. Keep other spans and positions.
            if k=='tspan' and css and (e.get('baseline-shift') or e.get('dy')):
                explicit={q.partition(':')[0].strip() for q in e.get('style','').split(';')}
                for attr in ('baseline-shift','font-size'):
                    if e.get(attr) is not None and attr not in explicit:
                        attrs[attr]=e.get(attr)
            if k=='text':
                idx=text_no[e]
                old=label(e)
                new=item.get('replace',{}).get(str(idx),plan.get('terms',{}).get(old,old))
                if new!=old:
                    require(not list(e), 'review structured term with tspan: '+old)
                    require(str(new).strip(),'empty term replacement')
                    e.text=new
                    words[idx]=new
                if record is not None:
                    record['text_ids'].append(identity(e))
                    record['labels'].append(new)
                    record['original'].append(old)
                title=role=='title' or 'title' in classes or eid=='title'
                for prop,name in [('font-size','size'),('font-weight','weight'),('fill','ink')]:
                    alt='title' if name=='ink' else 'title_'+name
                    if title and alt in chosen:
                        attrs[prop]=theme[alt]
                    elif name in chosen:
                        attrs[prop]=theme[name]
            set_style(e,attrs,css)
        elif k in SHAPES:
            attrs={}
            is_node=record and record['kind']=='stage'
            is_curve=record and record['kind'] in ('series','legend')
            if is_node and (e.get('data-slot')=='icon' or 'placeholder' in classes) and approved:
                require(record['stage'] in approved,'unmapped icon stage: '+record['stage'])
                require(not any(tag(a)=='svg' for a in ancestors[1:]),'nested SVG viewport needs an explicit slot')
                box=slot_box(e)
                require(min(box[2:])>0,'invalid slot size')
                slot=identity(e)
                i=list(parent).index(e)
                parent.remove(e)
                source=approved[record['stage']]
                axes=basis((*ancestors,e))
                sha=symbol(parent,folder,source,slot,box,axes=axes,isolate=css)
                icon=parent[-1]
                if e.get('transform'):
                    icon.set('transform',e.get('transform')+' '+icon.get('transform'))
                parent.remove(icon)
                parent.insert(i,icon)
                placement=dict(asset_id=slot,asset=source,asset_box=box,sha256=sha)
                record.setdefault('placements',[]).append(placement)
                if not record['asset']:
                    record.update(placement)
                record['object_ids'].append(slot)
                return
            if record and record.get('explains')=='stage':
                paint=stages[record['stage']]
                attrs.update({k:v for k,v in paint.items() if k in ('stroke','stroke-width','fill')})
            elif is_curve:
                attrs.update(series.get(record['stage'],{}))
                if k in ('path','line','polyline') and e.get('fill')=='none':
                    attrs.pop('fill',None)
            elif is_node or role in ('node','stage') or 'node' in classes:
                if k in ('rect','circle','ellipse','polygon'):
                    attrs.update({KEYS[a]:theme[a] for a in ('fill','stroke','width','radius') if a in chosen})
                    if is_node:
                        key=record['stage']
                        attrs.update(stages.get(key,stages.get(plan.get('terms',{}).get(key),{})))
            elif role in ('arrow','connector','edge') or {'edge','connector','arrow'}&classes or e.get('marker-end'):
                if chosen&{'arrow','stroke'}:attrs['stroke']=theme['arrow']
                if chosen&{'arrow_width','width'}:attrs['stroke-width']=theme['arrow_width']
            elif role=='background' or eid in ('paper','canvas','background'):
                if 'paper' in chosen:attrs['fill']=theme['paper']
            if k!='rect':
                attrs.pop('rx',None)
                attrs.pop('ry',None)
            elif 'rx' in attrs:
                attrs.setdefault('ry',attrs['rx'])
            if record:
                record['object_ids'].append(identity(e))
            set_style(e,attrs,css)
        for child in list(e):
            visit(child,e,record,(*ancestors,e))
    visit(result)
    indexed={key:row for row in uses for key in row['object_ids']}
    for el,spec_ in frames.items():
        info=indexed.get(el.get('id'))
        if info is not None and info['kind']=='stage':
            framed.insert(folder,result,el,spec_,info,theme,plan,css)
            if spec_.get('protected_overlap'):
                info['protected_overlap']=spec_['protected_overlap']
                for entry in info['protected_overlap']:
                    warnings.append(f"Review original overlap: {info['node_id']} / {entry['id']}, "
                                    f"bounds {entry['width']:g} x {entry['height']:g} viewBox units. Locked layer retained.")
            if spec.get('wrap_labels'):
                captions=[tid for tid,t in zip(info['text_ids'],info['original'])
                          if framed.canonical(t,plan)==info['stage']]
                if len(captions)==1:
                    info.update(frame_id=el.get('id'),caption_ids=captions)
    if 'arrow' in chosen:
        for marker in (e for e in result.iter() if tag(e)=='marker' and e.get('id') not in protected):
            ref='url(#'+marker.get('id','')+')'
            owners=[e for e in result.iter() if any(e.get(k)==ref for k in ('marker-start','marker-end','marker-mid'))]
            if owners and all(e.get('stroke')==theme['arrow'] and e.get('id') not in protected for e in owners):
                for shape in marker.iter():
                    if tag(shape) in SHAPES:
                        attrs={}
                        if shape.get('fill')!='none':attrs['fill']=theme['arrow']
                        if shape.get('stroke') not in (None,'none'):attrs['stroke']=theme['arrow']
                        set_style(shape,attrs,css)
    require(not set(bindings)-found,'missing or protected bind targets: '+str(set(bindings)-found))
    for row in uses:
        key=row['stage']
        if row['kind']=='stage' and key in approved:
            require(row['asset'],'mark an authorized icon slot or use --flow for a simple chain: '+key)
        if row['kind']=='legend':
            require(row.get('explains','series') in group_ids[key],'legend has no matching series: '+key)
    if series and not any('series' in v for v in group_ids.values()):
        raise ValueError('series styles need data-series or explicit bind IDs')
    if not uses:
        require(not approved,'assets declared, no matching stage; bind IDs or use --flow for a confirmed chain')
        warnings.append('No semantic bindings: check whether this drawing needs bind IDs.')
    item['_native_changes']=words
    count=sum(r['kind']!='legend' for r in uses)
    check_counts(item.get('expected_icons',{}),placement_counts(uses))
    require(item.get('count',count)==count,'native stage/series count disagrees')
    return result,uses,warnings
