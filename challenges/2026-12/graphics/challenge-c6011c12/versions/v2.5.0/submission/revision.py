"""Assemble an updated vector series in a separate destination and retain original bytes."""
import xml.etree.ElementTree as ET
from extract import digest, load, parse_svg, require, under, texts, tag
from placements import placed


def readback(source,output,manifest,item):
    """Confirm protected subtrees and actual per-slot links in the serialized artwork."""
    protected=set(item.get('protect',[]))
    def locked(root):
        return [ET.tostring(e,encoding='utf-8') for e in root.iter()
                if e.get('id') in protected or e.get('data-protect') in ('1','true')]
    keep=locked(source)
    require(keep==locked(output),'protected content changed in '+item['name'])
    entries=[p for row in manifest for p in placed(row)]
    by_id={e.get('id'):e for e in output.iter() if e.get('id')}
    require(len({p['asset_id'] for p in entries})==len(entries),'duplicate placement records')
    for p in entries:
        n=by_id.get(p['asset_id'])
        require(n is not None and tag(n)=='g' and len(n)>0 and
                n.get('data-asset')==p['asset'] and n.get('data-sha256')==p['sha256'],
                'serialized asset does not match mapping for '+str(p['asset_id']))
    return f"{item['name']}: source text {len(texts(source))}, protected XML {len(keep)}, mapped icons {len(entries)} checked"


def start(folder,previous,plan,out,reuse):
    base=previous.resolve()
    require(not (base==out.resolve() or base in out.resolve().parents or out.resolve() in base.parents),
            'write the revision separately from the approved set')
    require(base!=folder.resolve() and folder.resolve() not in base.parents,
            'supply only new or replacement source files in INPUT')
    mp=under(previous,plan['map_file'])
    sp=under(previous,plan['style_file'])
    manifest=load(mp)
    require('native' in load(sp),'use --reuse or an explicit plan for a flow-only profile')
    old=manifest['figures']
    names=[r['name'] for r in old]
    require(len(names)==len(set(names)) and names,'missing or ambiguous approved figure names')
    for role,asset in plan.get('assets',{}).items():
        require(manifest['assets'].get(role)==asset,
                'confirm changed mapping before updating: '+role)
    reuse(folder,plan,sp,mp,partial=True)
    plan['_update']=(base,old)
    current={r['name']:r for r in old}
    for f in plan['figures']:
        if f['name'] in current:
            old_row=current[f['name']]
            for kind in ('svg','png'):
                if f.get(kind)==f['name']+'.'+kind:
                    f[kind]=old_row.get(kind)


def carry(plan,changed,summary,put,inspect_png):
    base,old=plan['_update']
    new={r['name']:r for r in changed}
    by_name={r['name']:r for r in summary}
    ordered=[]
    for rec in old:
        name=rec['name']
        if name in new:
            ordered.append(new.pop(name))
            continue
        data=under(base,rec['svg']).read_bytes()
        source=parse_svg(data)
        elements={n.get('id'):n for n in source.iter() if n.get('id')}
        for row in rec['uses']:
            if row.get('kind')=='stage':
                require(row.get('node_id') in elements,'retained stage missing: '+name)
            for obj in placed(row):
                icon=elements.get(obj['asset_id'])
                require(icon is not None and icon.get('data-asset')==obj['asset'] and
                        icon.get('data-sha256')==obj['sha256'] and
                        (row['stage'] not in plan.get('_retained_assets',{}) or
                         plan['_retained_assets'][row['stage']]==obj['sha256']) and
                        obj['asset']==plan['assets'].get(row['stage']),
                        'retained icon binding does not match the approved mapping: '+name)
        for key in ('svg','png'):
            file=rec.get(key)
            if not file:
                continue
            value=data if key=='svg' else under(base,file).read_bytes()
            if key=='png':
                import struct
                require(len(value)>24,'truncated preview')
                inspect_png(value,*struct.unpack('>II',value[16:24]))
            checksum=rec.get(key+'_sha256')
            require(not checksum or digest(value)==checksum,'retained file differs from approval: '+file)
            rec[key+'_sha256']=digest(value)
            put(file,value)
        ordered.append(rec)
        by_name[name]={k:rec[k] for k in ('name','svg','png','count') if k in rec}
        print(name,'retained from approved set')
    ordered.extend(new.values())
    return ordered,[by_name[r['name']] for r in ordered]
