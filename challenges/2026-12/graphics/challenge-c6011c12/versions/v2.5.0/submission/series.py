"""CLI for a source-indexed series. All resources and outputs remain local."""
import argparse
import base64
import importlib
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from extract import parse_svg, under, digest, num, tag, load, require, view, draft, texts, label, mapped_art
from draw import linear, normalize, content, preserve
from native import prepare, native
from placements import check_counts, placement_counts, source_labels, placed
import revision


def encode(obj):
    return (json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode()


def dimensions(svg,item):
    if 'pixels' in item:
        w,h=item['pixels']
    else:
        _,_,w,h=view(svg)
        try:
            w,h=round(num(svg.get('width',w))),round(num(svg.get('height',h)))
        except ValueError:
            raise ValueError('supply pixels:[width,height] for physical or percent units')
    require(all(isinstance(q,int) and 0<q<=15000 for q in (w,h)) and w*h<=48_000_000,'invalid or excessive raster size')
    return w,h


def inspect_png(png,w,h):
    require(png.startswith(b'\x89PNG\r\n\x1a\n') and png[12:16]==b'IHDR' and
            struct.unpack('>II',png[16:24])==(w,h), 'bad PNG or dimensions')
    try:
        from PIL import Image
        with Image.open(io.BytesIO(png)) as im:
            im.load()
            require(any(b>a for a,b in im.convert('RGB').getextrema()),'uniform preview')
    except ImportError:
        pass


def chrome_image(browser,data,w,h):
    """Use the SVG as a static, offline image. Never execute the input as HTML."""
    page=browser.new_page(viewport={'width':w,'height':h},device_scale_factor=1,
                          java_script_enabled=False,offline=True)
    page.set_default_timeout(15000)
    src='data:image/svg+xml;base64,'+base64.b64encode(data).decode('ascii')
    page.set_content(f'<style>body{{margin:0}}</style><img width="{w}" height="{h}" src="{src}">',wait_until='load')
    png=page.screenshot(type='png',omit_background=True)
    inspect_png(png,w,h)
    return png


def chrome(data,w,h):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,timeout=18000)
        try:
            return chrome_image(browser,data,w,h)
        finally:
            browser.close()


def render(data,w,h,backend='auto'):
    failures=[]
    names=['chromium','rsvg-convert','inkscape','cairosvg','fitz'] if backend=='auto' else [backend]
    for name in names:
        try:
            if name=='chromium':
                png=chrome(data,w,h)
            elif name=='cairosvg':
                m=importlib.import_module('cairosvg')
                png=m.svg2png(bytestring=data,output_width=w,output_height=h)
            elif name=='fitz':
                if any(t in data for t in (b'Gradient',b'<mask',b'<pattern',b'<filter',b'<marker',b'<style')):
                    raise ValueError('complex paints/markers need a full renderer')
                m=importlib.import_module('fitz')
                with m.open(stream=data,filetype='svg') as doc:
                    page=doc[0]
                    mat=m.Matrix(w/page.rect.width,h/page.rect.height)
                    png=page.get_pixmap(matrix=mat,alpha=False).tobytes('png')
            elif name in ('rsvg-convert','inkscape'):
                exe=shutil.which(name)
                if not exe:
                    raise FileNotFoundError(name)
                args=['-w',str(w),'-h',str(h)] if name=='rsvg-convert' else [
                    '--pipe','--export-type=png','--export-filename=-',f'--export-width={w}',f'--export-height={h}']
                png=subprocess.run([exe,*args],input=data,capture_output=True,timeout=35,check=True).stdout
            else:
                raise ValueError('unknown renderer')
            inspect_png(png,w,h)
            return name,png
        except Exception as exc:
            failures.append(f'{name}: {str(exc)[:140]}')
    raise ValueError('No valid preview. '+' | '.join(failures))


def check_contract(case,result):
    require(result.get('case_id')==case.get('case_id') and result.get('case_id') is not None,'case_id mismatch')
    contract=case.get('output_contract',{})
    if not isinstance(contract,dict):
        return 'manual: inspect non-schema contract'
    if isinstance(contract.get('schema'),dict):
        contract=contract['schema']
    required=contract.get('required',contract.get('required_fields',[]))
    if isinstance(required,list) and all(isinstance(k,str) for k in required):
        require(not set(required)-set(result), 'missing result keys: '+str(sorted(set(required)-set(result))))
    if 'properties' in contract and isinstance(contract['properties'],dict):
        def remote(x):
            if isinstance(x,list):
                return any(remote(v) for v in x)
            if isinstance(x,dict):
                return any(k in ('$ref','$dynamicRef','$recursiveRef') and not str(v).startswith('#') or remote(v)
                           for k,v in x.items())
            return False
        require(not remote(contract),'external schema references are disabled')
        try:
            import jsonschema
        except ImportError:
            return 'required keys only: inspect types and nested fields manually'
        try:
            jsonschema.validate(result,contract)
            return 'schema validated'
        except jsonschema.exceptions.SchemaError:
            return 'custom contract: inspect nested fields manually'
        except jsonschema.exceptions.ValidationError as exc:
            raise ValueError('result '+str(list(exc.absolute_path))+': '+exc.message) from exc
    if required and set(contract)<= {'required','required_fields'} and isinstance(required,list) and all(
            isinstance(k,str) for k in required):
        return 'case_id and required fields verified: '+', '.join(required)
    return 'custom contract: check fields, types and files against case manually'


def reuse(folder,plan,style_path,map_path,partial=False):
    """Load the approved profile, verify that the input still supplies the same artwork."""
    theme=load(style_path)
    mapping=load(map_path)
    for key in ('theme','stages','terms'):
        plan[key]=theme[key]
    if 'native' in theme:
        plan['native']=theme['native']
    plan['assets']=mapping['assets']
    # An approved SVG may have an editable label. Never count that raw asset as a new sheet.
    plan['figures']=[f for f in plan['figures'] if f['source'] not in plan['assets'].values()]
    for key,sha in mapping['asset_sha256'].items():
        if partial and not under(folder,plan['assets'][key]).exists():
            plan.setdefault('_retained_assets',{})[key]=sha
            continue
        require(digest(under(folder,plan['assets'][key]).read_bytes())==sha,
                f'asset changed since approval: {key}')
    if 'reference' in theme:
        plan.pop('style_source',None)
        plan.setdefault('style_extra',{})['reference']=theme['reference']
    for f in plan['figures']:
        if f['name'] in theme['layout']:
            f['layout']=theme['layout'][f['name']]


def check_links(result,generated,records):
    """Check recognized output path fields. Custom prose still needs contract review."""
    known=set(generated)
    def canonical(v):
        return v.removeprefix('/app/output/').removeprefix('./')
    file_keys={'svg','png','editable','preview','svg_file','png_file','svg_path','png_path',
               'theme','style_config','mapping','asset_map','map_file','style_file'}
    def walk(v,k=''):
        if isinstance(v,dict):
            for key,item in v.items():
                walk(item,key)
        elif isinstance(v,list):
            for item in v:
                walk(item,k)
        elif k in file_keys and isinstance(v,str) and v.lower().endswith(('.svg','.png','.json')):
            require(canonical(v) in known, f'dangling output path {k}: {v}')
    walk(result)
    rows=result.get('figures')
    if isinstance(rows,list) and not rows:
        raise ValueError('empty result figure list')
    if isinstance(rows,list) and rows and all(isinstance(r,dict) and 'name' in r for r in rows):
        by_name={r['name']:r for r in records}
        if all(isinstance(r.get('svg',r.get('editable')),str) for r in rows):
            require(len(rows)==len(records),'check figure row count')
            require(len({r.get('svg',r.get('editable')) for r in rows})==len(rows),'duplicated figure path')
        if all(row['name'] in by_name for row in rows):
            require(sorted(row['name'] for row in rows)==sorted(by_name),'missing or duplicate figure rows')
            for row in rows:
                rec=by_name[row['name']]
                for k,actual in [('svg','svg'),('editable','svg'),('png','png'),('preview','png')]:
                    if isinstance(row.get(k),str) and row[k].lower().endswith(('.svg','.png')):
                        require(canonical(row[k])==rec.get(actual),'wrong figure file for '+row['name'])
                if isinstance(row.get('count'),int):
                    require(row['count']==rec['count'],'wrong count for '+row['name'])


def validate_bindings(folder,plan):
    # Re-read explicit stage -> SVG declarations even if a plan editor dropped all bindings.
    keys={n['stage'] for f in plan['figures'] for n in f['nodes']} | set(plan.get('assets',{}))
    aliases=plan.get('stage_aliases',{})
    for p in folder.rglob('*.json'):
        if p.stem.lower() not in ('assets_map','links','assets','asset_map','mapping'):
            continue
        raw=load(under(folder,p.relative_to(folder).as_posix()))
        if not isinstance(raw,(dict,list)):
            continue
        for role,value in mapped_art(raw):
            canonical=aliases.get(role,role)
            if canonical in keys:
                expected=under(folder,(p.parent.relative_to(folder)/value).as_posix())
                if not expected.exists():
                    expected=under(folder,value)
                actual=plan.get('assets',{}).get(canonical)
                require(actual and under(folder,actual).resolve()==expected.resolve(),
                        'plan omits or changes required asset for '+canonical+' in '+p.name)


def run(folder,plan,out,verify):
    case=load(under(folder,'case.json')) if (folder/'case.json').exists() else {'case_id':plan.get('case_id')}
    require(case.get('case_id')==plan['case_id'] and case.get('case_id') is not None, 'missing or incorrect case_id')
    theme=normalize(plan['theme'])
    records=[]
    generated={}
    summary=[]
    notes_checked=[]
    seen=set()
    retained=plan.get('_retained_assets',{})
    asset_hashes={k:retained[k] if k in retained else digest(under(folder,p).read_bytes())
                  for k,p in plan.get('assets',{}).items()}
    require(set(plan.get('expected_uses',{}))<=set(plan.get('assets',{})), 'required asset not mapped')
    validate_bindings(folder,plan)
    def put(name,data):
        p=under(out,name)
        require(p.suffix and p.resolve().as_posix().casefold() not in seen,'duplicate output '+name)
        seen.add(p.resolve().as_posix().casefold())
        if verify:
            require(p.is_file() and p.read_bytes()==data, 'does not match rebuilt output: '+name)
        generated[name]=data
    require(plan['figures'],'no figures selected')
    for f in plan['figures']:
        name=f['name']
        require(name and name not in [r['name'] for r in records],'unique figure names required')
        raw=under(folder,f['source']).read_bytes()
        original=parse_svg(raw)
        mode=f.get('mode','linear')
        source_groups=[e for e in original.iter() if tag(e)=='g' and e.get('data-stage') and texts(e)]
        if source_groups and mode=='linear':
            require(len(source_groups)==len(f['nodes']), 'declared source stages and plan differ in count')
            indices={e:i for i,e in enumerate(texts(original))}
            for group in source_groups:
                refs={indices[e] for e in texts(group)}
                candidates=[n for n in f['nodes'] if refs.issubset(n['text'])]
                key=group.get('data-stage')
                wanted=plan.get('stage_aliases',{}).get(key,key)
                require(len(candidates)==1 and candidates[0]['stage']==wanted,
                        'stage assignment differs from source: '+key+' (confirm explicit stage_aliases if authorized)')
        draw={'linear':linear,'preserve':preserve,'native':native}[mode]
        target,uses,notes=draw(folder,plan,f,original,theme)
        proof=preview=None
        wrapping=mode=='native' and plan['native'].get('wrap_labels',False)
        if mode=='native' and any(u.get('kind')=='legend' or (wrapping and u.get('caption_ids')) for u in uses):
            from layout import assess
            fit=plan.get('fit_legends',False)
            try:
                callback=chrome_image if f.get('png') and plan.get('engine','auto') in ('auto','chromium') else None
                proof,preview=assess(target,uses,*dimensions(target,f),fit,set(f.get('protect',[])),callback)
            except Exception as e:
                if fit or wrapping:
                    raise ValueError(f'cannot certify label or legend layout in {name}: {str(e)[:200]}') from e
                notes.append('viewport check unavailable: '+str(e)[:150])
            if proof:
                issues={k:v for k,v in proof.items() if v and k in
                        ('outside_text','overlap_candidates','script_conflicts')}
                notes.append(f"legend shift px {proof['legend_shift_px']}; viewport warnings {issues}")
                if proof.get('wrapped'):
                    notes.append('wrapped '+', '.join(proof['wrapped']))
        data=ET.tostring(target,encoding='utf-8',xml_declaration=True)
        svg=parse_svg(data)
        expected=content(original,plan,f)[1]
        if mode=='linear':
            actual={int(e.get('data-source-index')):label(e) for e in texts(svg) if 'data-source-index' in e.attrib}
            require(actual==dict(enumerate(expected)), 'lost or altered text')
        elif mode=='native':
            wanted=[f['_native_changes'].get(i,label(e)) for i,e in enumerate(texts(original))]
            require(list(source_labels(svg))==wanted,'lost or altered source labels')
            notes_checked.append(revision.readback(original,svg,uses,f))
        else:
            require([label(e) for e in texts(svg)]==expected,'check inserted text or deleted source text')
        require(view(svg)==view(original),'viewBox changed')
        put(f['svg'],data)
        count=sum(row.get('kind')!='legend' for row in uses)
        info=dict(name=name,source=f['source'],source_sha256=digest(raw),direction=f['direction'],
                  svg=f['svg'],count=count,uses=uses)
        boxes=[u['box'] for u in uses if u.get('kind')=='stage' and 'box' in u]
        if len(boxes)==count and count>1:
            cx=[x+w/2 for x,y,w,h in boxes]
            cy=[y+h/2 for x,y,w,h in boxes]
            dx,dy=max(cx)-min(cx),max(cy)-min(cy)
            info['orientation']='horizontal' if dx>dy*2 else ('vertical' if dy>dx*2 else 'mixed')
        if proof:
            info['viewport_check']=proof
        rec=dict(name=name,svg=f['svg'],count=count)
        engine='no preview requested'
        if f.get('png'):
            w,h=dimensions(svg,f)
            engine,png=('chromium',preview) if preview else render(data,w,h,plan.get('engine','auto'))
            put(f['png'],png)
            rec['png']=info['png']=f['png']
        if mode=='native':
            info['svg_sha256']=digest(data)
            if f.get('png'):
                info['png_sha256']=digest(png)
            if any(placed(u) for u in uses):
                info['icon_counts']=placement_counts(uses)
                print(name,'icons',info['icon_counts'])
        print(name,mode,count,'objects,',len(uses)-count,'legends,',len(expected),'texts;',engine,*notes)
        records.append(info)
        summary.append(rec)
    if '_update' in plan:
        records,summary=revision.carry(plan,records,summary,put,inspect_png)
    profile={'theme':theme,'stages':plan.get('stages',{}),'terms':plan.get('terms',{}),
             'units':'viewBox units','asset_fit':'center, uniform scale, full viewBox',
             'layout':{i['name']:i.get('layout','above') for i in plan['figures']}}
    if 'style_source' in plan:
        profile['reference']=load(under(folder,plan['style_source']))
    if 'native' in plan:
        profile['native']=plan['native']
        profile['theme']={key:theme[key] for key in plan['native']['specified']}
        profile['layout']={r['name']:'source' for r in records}
    require(not set(plan.get('style_extra',{}))&set(profile),'style_extra would override actual configuration')
    profile.update(plan.get('style_extra',{}))
    counts={}
    for rec in records:
        for u in rec['uses']:
            if u.get('kind')=='legend':
                continue
            k=u['stage']
            counts[k]=counts.get(k,0)+1
    for k,n in plan.get('expected_uses',{}).items():
        require(counts.get(k,0)==n,f'expected {n} placements of {k}, got {counts.get(k,0)}')
    mapping=dict(assets=plan.get('assets',{}),asset_sha256=asset_hashes,usage_counts=counts,figures=records)
    if 'native' in plan:
        mapping['icon_counts']=placement_counts(u for r in records for u in r['uses'])
        check_counts(plan.get('expected_icons',{}),mapping['icon_counts'])
        for r in records:
            for u in r['uses']:
                if placed(u):
                    u['placements']=placed(u)
            if any(placed(u) for u in r['uses']):
                r['icon_counts']=placement_counts(r['uses'])
        # A legend is a key for a series, not an extra physical observation or stage.
        mapping['legend_counts']={}
        for record in records:
            for u in record['uses']:
                if u['kind']=='legend':
                    key=u['stage']
                    mapping['legend_counts'][key]=mapping['legend_counts'].get(key,0)+1
        for key,n in plan.get('expected_legends',{}).items():
            require(mapping['legend_counts'].get(key,0)==n, 'legend count differs for '+key)
        mapping['series']={key:[dict(figure=r['name'],kind=u['kind'],ids=u['object_ids'],group=u['node_id'])
            for r in records for u in r['uses'] if u['stage']==key and u['kind'] in ('series','legend')]
            for key in counts if key in plan['native']['series']}
    put(plan['style_file'],encode(profile))
    put(plan['map_file'],encode(mapping))
    result=plan.get('result',dict(case_id=plan['case_id'],figures=summary,
                               style_config=plan['style_file'],asset_map=plan['map_file']))
    status=check_contract(case,result)
    check_links(result,generated,records)
    put('result.json',encode(result))
    if not verify:
        # Stage all bytes before replacing any destination. Write result last.
        out.mkdir(exist_ok=True,parents=True)
        with tempfile.TemporaryDirectory(dir=out) as d:
            for name,data in generated.items():
                p=under(Path(d),name)
                p.parent.mkdir(exist_ok=True,parents=True)
                p.write_bytes(data)
            for name,data in generated.items():
                p=under(out,name)
                p.parent.mkdir(exist_ok=True,parents=True)
                os.replace(under(Path(d),name),p)
                require(p.read_bytes()==data,'write error: '+name)
    print('Verified' if verify else 'Written and reread',len(generated),'files;',status)
    print(', '.join(generated))
    if '_update' in plan:
        replaced={f['name'] for f in plan['figures']}
        kept=[r['name'] for r in records if r['name'] not in replaced]
        print('Update verified | byte-preserved:',kept,'| icon totals:',mapping['icon_counts'])
    if notes_checked:
        print(' | '.join(notes_checked))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['apply','scan','build','verify'])
    p.add_argument('input',type=Path)
    p.add_argument('plan',type=Path)
    p.add_argument('out',nargs='?',type=Path)
    p.add_argument('--reuse',type=Path,nargs=2,metavar=('STYLE','MAP'))
    p.add_argument('--update',type=Path,metavar='APPROVED',help='replace by stem and keep the other approved files')
    p.add_argument('--config',type=Path)
    p.add_argument('--flow',action='store_true',help='recompose confirmed linear stages')
    p.add_argument('--check',action='store_true',help='rebuild and compare existing files')
    p.add_argument('--fit-legends',action='store_true',help='allow a rigid translation of overflowing legend groups')
    p.add_argument('--fit-labels',action='store_true',help='allow wrapping centered stage names at the specified font size')
    args=p.parse_args()
    require(args.input.is_dir(),'input must be a directory')
    if args.action=='scan':
        draft(args.input,args.plan)
    else:
        if args.action=='apply':
            require(args.out is None,'apply INPUT OUTPUT [--config overrides.json]')
            args.out=args.plan
        require(args.out is not None,'provide output directory')
        require(args.input.resolve()!=args.out.resolve() and args.input.resolve() not in args.out.resolve().parents,
                'output must be separate from input')
        plan=(prepare(args.input,load(args.config) if args.config else {},args.flow)
              if args.action=='apply' else load(args.plan))
        if args.fit_legends:
            require(not args.flow and 'native' in plan,'use --fit-legends with apply in native mode')
            plan['fit_legends']=True
        if args.update:
            require(args.action=='apply' and not args.flow and not args.reuse,
                    'use --update with native apply only')
            revision.start(args.input,args.update,plan,args.out,reuse)
        if args.reuse:
            reuse(args.input,plan,*args.reuse)
        if args.fit_labels:
            require('native' in plan,'use --fit-labels with native apply')
            plan['native']['wrap_labels']=True
        run(args.input,plan,args.out,args.action=='verify' or args.check)


if __name__=='__main__':
    try:
        main()
    except (ValueError,TypeError,KeyError,IndexError,OSError,ET.ParseError) as exc:
        sys.exit(f'{type(exc).__name__}: {exc}')
