"""Run from a case workspace, e.g. python -B edit.py scan, then edit.py run."""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

import survey
from pixels import area, box, change, check, delta, dims, extent, load, locks, prepare, selection, sha


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write(path, obj):
    path.parent.mkdir(exist_ok=True,parents=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+'\n',encoding='utf-8')


def normfile(root, name):
    name = str(name)
    if root.name != '' and name.startswith('/input/'):
        name = name[7:]
    check(name and ':' not in name and not name.startswith(('/', '\\')) and '..' not in Path(name).parts, 'use relative paths')
    value = (root/name).resolve()
    check(root.resolve() in value.parents, 'path outside allowed folder')
    return value


def original(root, name):
    """Permit both a case-relative filename and a working-directory input/ prefix."""
    name = str(name).replace('\\','/')
    if name.startswith('./'):
        name = name[2:]
    exact = normfile(root, name)
    if name.startswith('input/') and not exact.exists():
        return normfile(root, name[6:])
    return exact


def digest(a):
    return hashlib.sha256(np.ascontiguousarray(a)).hexdigest()


def clean_note(value):
    return ' '.join(str(value).split())


def check_fields(data, allowed, name):
    invalid = set(data)-set(allowed.split())
    check(not invalid, f'{name}: unsupported keys {sorted(invalid)}. Do not silently ignore edit constraints')


class Job:
    def __init__(self, args):
        local = Path('input/case.json').is_file()
        self.input = Path(args.input or ('input' if local else '/input')).resolve()
        self.work = Path(args.work or ('work' if local else '/app/work')).resolve()
        self.output = Path(args.output or ('output' if local else '/app/output')).resolve()
        for first, second in [(self.input,self.output), (self.input,self.work), (self.work,self.output)]:
            check(first != second and first not in second.parents and second not in first.parents, 'use disjoint input, work and output folders')
        self.work.mkdir(exist_ok=True,parents=True)
        self.case = read_json(self.input/'case.json')
        check(self.case.get('case_id') and self.case.get('output_contract'), 'missing case_id or output_contract')
        self.hashes = {}
        self.listed = []
        for item in self.case.get('input_files',[]):
            if isinstance(item,str):
                item = {'path':item}
            name = item['path']
            f = original(self.input,name)
            check(f.is_file(), f'missing listed input {name}. Need actual runtime assets')
            h = sha(f)
            if item.get('sha256'):
                check(h == item['sha256'].lower(),f'hash mismatch {name}')
            if 'bytes' in item:
                check(f.stat().st_size == item['bytes'],f'byte length mismatch {name}')
            self.hashes[f] = h
            self.listed.append(f)
        if not self.listed:
            self.listed = sorted(f for f in self.input.rglob('*') if f.is_file() and f.name != 'case.json')
        self.versions = {}
        for f in self.listed + [self.input/'versions.json']:
            if f.name == 'versions.json' and f.is_file():
                self.versions = read_json(f)
                break

    def path(self, name):
        # A case file and an agent-created mask/model proposal live in separate roots.
        check(isinstance(name,str), 'use file name or work/name')
        if name.startswith('work/'):
            p = normfile(self.work,name[5:])
        else:
            p = original(self.input,name)
        check(p.is_file(),f'missing {name}')
        if p not in self.hashes:
            self.hashes[p] = sha(p)
        return p

    def scan(self):
        print('CASE',self.case['case_id'],self.case.get('title',''))
        print('output_contract',json.dumps(self.case['output_contract'],ensure_ascii=False))
        images = []
        docs = self.listed[:]
        for rel in (self.case.get('task_file','task.md'), self.case.get('capability_scope','capability_scope.json'),'versions.json'):
            if not isinstance(rel,str):
                continue
            p = original(self.input,rel)
            if p.is_file() and p not in docs:
                docs.append(p)
        for p in docs:
            name = p.relative_to(self.input)
            if p.suffix.lower() in ('.txt','.md','.json'):
                txt = p.read_text(encoding='utf-8-sig')
                print('---',name,'---\n',txt[:5000],('... read the full file' if len(txt)>5000 else ''))
            else:
                print(name,sha(p)[:12])
                if p.suffix.lower() in ('.png','.jpg','.jpeg','.tif','.tiff','.webp'):
                    images.append(p)
        print('Work:', self.work)
        for i,file in enumerate(images[:5]):
            survey.report(file,self.work,other=images[0] if i==1 else None)
        print('Inspect grids, resolve versions and write work/plan.json. Run with: edit.py run')

    def base(self, plan):
        check_fields(plan,'base base_sha256 why protect keep steps limits fields exports','plan')
        name = plan['base']
        check(not name.startswith('work/'), 'start from an original input file')
        p = self.path(name)
        check(clean_note(plan['why']), 'explain version choice in why')
        if plan.get('base_sha256'):
            check(self.hashes[p] == plan['base_sha256'], 'wrong base hash')
        info = self.versions
        if isinstance(info,dict) and isinstance(info.get('approved_base'),str):
            key = info['approved_base']
            expected = info.get(key,key)
            if isinstance(expected,dict):
                expected = expected.get('file',expected.get('path'))
            if isinstance(expected,str) and Path(expected).suffix.lower() in ('.png','.jpg','.jpeg','.webp'):
                check(original(self.input,expected)==p, 'plan conflicts with versions.json approved_base')
        return p

    def build(self, plan, staging_model=False):
        p = self.base(plan)
        first = load(p)
        parent = first
        parent_id = plan['base']
        root_lock = locks(plan.get('protect',[]),dims(first),self.path)
        owner = np.zeros(first.shape[:2],dtype='int32')
        chain, rows, ids, lines = [], [], [], []
        steps = plan['steps']
        check(steps, 'need at least one edit')
        for i,s in enumerate(steps,1):
            check_fields(s,'id parent op box from to seed tol hue sat mask poly protect feather src crop resize over paper source_paper noise shape radius contrast pad replace_alpha solid note revisit','step')
            key = s['id']
            check(isinstance(key,str) and re.fullmatch(r'[\w-]{1,48}',key) and key not in ids, 'need unique short step ids')
            check(s.get('parent',parent_id)==parent_id, f'{key} expected parent {parent_id}. Start a separate plan for a different branch')
            check(clean_note(s['note']), 'record object and requested change in note')
            rect = box(s['box'],dims(parent))
            region = area(rect)
            protected = root_lock.copy()
            if s.get('protect'):
                protected |= locks(s['protect'],dims(parent),self.path)
            revisit = s.get('revisit',[])
            check(isinstance(revisit,list) and set(revisit).issubset(ids), 'revisit must list specific earlier ids')
            history_lock = (owner > 0) & ~np.isin(owner,[ids.index(n)+1 for n in revisit])
            if s['op'] == 'model':
                check(not set(s).intersection(('crop','over','resize')), 'model: provide a registered image or crop, no implicit transformations')
                protected |= history_lock
            weights = selection(parent,s,rect,protected,self.path)
            if staging_model and i == len(steps):
                check(s['op']=='model','last step must be op=model for prepare')
                prepare(parent,s,rect,weights,self.work)
                return
            child = change(parent,s,rect,weights,self.path)
            changed = delta(parent,child)
            inside = int(np.count_nonzero(changed[region] & (weights > 0)))
            outside = int(changed.sum()) - inside
            touching = {ids[int(n)-1] for n in np.unique(owner[changed]) if n}
            check(not touching.difference(revisit), f'{key}: would overwrite {sorted(touching.difference(revisit))}. Tighten mask or explicitly revisit if requested')
            check(not outside and not (changed & protected).any(), f'outside authorised area: {outside}')
            check(not (changed & history_lock).any(),
                  'a confirmed edit was lost')
            owner[changed] = i
            ids.append(key)
            child_file = self.work / f'step-{i:02d}.png'
            mask_file = self.work / f'allowed-{i:02d}.png'
            mask = Image.new('L',dims(child))
            mask.paste(Image.fromarray(weights),rect)
            mask.save(mask_file)
            Image.fromarray(child).save(child_file)
            check(np.array_equal(load(child_file),child), 'stage readback differs')
            if i>1:
                check(digest(parent)==chain[-1]['rgba_sha256'],'parent mismatch')
            record = dict(id=key,parent=parent_id,op=s['op'],box=rect,actual=extent(changed),
                          changed=inside,eligible=int(np.count_nonzero(weights)),outside=outside,
                          protected_hits=int((changed & protected).sum()),revisited=sorted(touching),
                          rgba_sha256=digest(child), parent_rgba_sha256=digest(parent),
                          mask_sha256=sha(mask_file),file=child_file.name)
            details = []
            for name in ('src','crop','from','to','shape','mask','seed','tol','hue','poly','feather','resize','paper'):
                if name in s:
                    val = s[name]
                    if name=='src':
                        val = f'{val} ({self.hashes[self.path(val)][:12]})'
                    if name=='poly' and len(val)>10:
                        val = f'{len(val)} 点'
                    details.append(f'{name}={val}')
            if touching:
                details.append('定向再改 '+','.join(sorted(touching)))
            if s.get('protect'):
                details.append(f"本轮额外保护 {s['protect']}")
            extra = '，'.join(details)
            lines.append(f"{i}. **{parent_id} → {key}**　{clean_note(s['note'])}  \n"
                         f"   {s['op']} {list(rect)}　{extra}  \n"
                         f"   相对父版变化 {inside} 像素，实变框 {record['actual']}，授权外 {outside}，保护区命中 0。")
            rows.append(survey.detail(parent,child,record['actual'],i,rect))
            print(f'{key} <- {parent_id}: changed={inside} outside={outside} protected=0 bbox={record["actual"]}')
            chain.append(record)
            parent = child
            parent_id = key
        cumulative = delta(first,parent)
        check(not (cumulative & ((owner==0)|root_lock)).any(), 'final non-target drift')
        before_after = survey.comparison(first,parent,rows)
        protections = clean_note(plan.get('keep','')) or '各轮选区外所有内容与此前修改（显式再改部分除外）'
        header = f"# {self.case['case_id']} · 图稿修订\n\n底图 {plan['base']}（SHA-256 前 12 位 {self.hashes[p][:12]}，{dims(first)[0]} × {dims(first)[1]}）。{clean_note(plan['why'])}\n\n全程保留{protections.rstrip('。')}。"
        if plan.get('protect'):
            header += ' 全程锁定 '+str(plan['protect'])+'。'
        tail = (f"终版 {parent_id} 相对底图共 {int(cumulative.sum())} 像素变化。解码后按 RGBA 四通道逐像素回读，范围外 0，"
                "未授权的历史改动覆盖 0。坐标为左上原点、右下不含。对照上行为底图与终版，其余按轮次显示父版与子版同框局部。\n\n"
                "像素检查依赖所选区域，不能单独证明语义和科学真实性。"+clean_note(plan.get('limits','')))
        note = '\n\n'.join([header,*lines,tail])+'\n'
        write(self.work/'proof.json', dict(case_id=self.case['case_id'],base=plan['base'],base_sha256=self.hashes[p],rounds=chain,
                                           final_changed=int(cumulative.sum()),final_outside=0))
        return parent,before_after,note,ids

    def layout(self,plan,ids):
        contract = self.case['output_contract']
        roles = {'figure':'figure','comparison':'comparison','changes':'changes'}
        roles.update(plan.get('exports',{}))
        meta = {'case_id':self.case['case_id']}
        jobs = {}
        for key,rule in contract.items():
            if key=='case_id':
                continue
            if isinstance(rule,str):
                rule = {'type':'path','value':rule}
            if not rule.get('required',True) and key not in roles and key not in plan.get('fields',{}):
                continue
            if rule.get('type','path') == 'path':
                name = rule['value']
                check(key in roles and roles[key] in ['figure','comparison','changes',*ids],f'add plan.exports.{key} = figure/comparison/changes/step id')
                check(name not in jobs and name != 'result.json' and not name.startswith(('/','\\')) and '\\' not in name and
                      Path(name).as_posix()==name, 'need distinct relative contract paths')
                normfile(self.output,name)
                check(Path(name).suffix.lower() in (('.md','.txt') if roles[key]=='changes' else ('.png',)),f'unsupported export format: {name}')
                jobs[name] = roles[key]
                meta[key] = name
            else:
                value = plan.get('fields',{}).get(key,rule.get('value'))
                check(value is not None,f'need plan.fields.{key}')
                check('value' not in rule or value==rule['value'],f'{key}: contract value mismatch')
                meta[key] = value
        check('figure' in jobs.values(),'map the final image using exports')
        return meta,jobs

    def deliver(self,plan,built,verify_only=False):
        pixels,comparison,changes,ids = built
        meta,jobs = self.layout(plan,ids)
        def check_files(folder):
            actual = read_json(folder/'result.json')
            check(actual == meta,'result.json does not match contract')
            for name,role in jobs.items():
                path = normfile(folder,name)
                if role == 'changes':
                    check(path.read_text(encoding='utf-8')==changes, 'modification record differs')
                    continue
                if role == 'figure':
                    expected = pixels
                elif role == 'comparison':
                    expected = np.asarray(comparison.convert('RGBA'))
                else:
                    expected = load(self.work / f'step-{ids.index(role)+1:02d}.png')
                check(np.array_equal(load(path),expected),f'{name}: pixel replay failed')
            for path,h in self.hashes.items():
                check(sha(path)==h, f'input changed while working: {path.name}')
        if not verify_only:
            with tempfile.TemporaryDirectory(dir=self.work) as folder:
                staged = Path(folder)
                with Image.open(self.path(plan['base'])) as base:
                    attrs = {k:base.info[k] for k in ('icc_profile','dpi') if k in base.info}
                    keep_rgb = base.mode=='RGB' and np.all(pixels[...,3]==255)
                for name,role in jobs.items():
                    path = normfile(staged,name)
                    path.parent.mkdir(exist_ok=True,parents=True)
                    if role == 'figure':
                        Image.fromarray(pixels[...,:3] if keep_rgb else pixels).save(path,**attrs)
                    elif role == 'comparison':
                        comparison.save(path)
                    elif role == 'changes':
                        path.write_text(changes,encoding='utf-8')
                    else:
                        shutil.copyfile(self.work / f'step-{ids.index(role)+1:02d}.png',path)
                write(staged/'result.json',meta)
                check_files(staged)
                for name in [*jobs,'result.json']:
                    dest = normfile(self.output,name)
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    temp = tempfile.NamedTemporaryFile(dir=dest.parent,delete=False)
                    temp.close()
                    try:
                        shutil.copyfile(staged/name,temp.name)
                        os.replace(temp.name,dest)
                    finally:
                        Path(temp.name).unlink(missing_ok=True)
        check_files(self.output)
        print('READBACK OK',json.dumps(meta,ensure_ascii=False), 'figure_sha256', sha(self.output/next(n for n,r in jobs.items() if r=='figure')))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['scan','probe','prepare','run','verify'],nargs='?',default='scan')
    parser.add_argument('file',nargs='?',help='plan JSON or probe file (relative to input)')
    parser.add_argument('--box',type=int,nargs=4)
    parser.add_argument('--other')
    for k in ['input','work','output']:
        parser.add_argument('--'+k)
    args = parser.parse_args()
    job = Job(args)
    if args.command=='scan':
        job.scan()
    elif args.command=='probe':
        survey.report(job.path(args.file),job.work,args.box,job.path(args.other) if args.other else None,True)
    else:
        if args.file=='-':
            plan = json.load(sys.stdin)
            write(job.work/'plan.json',plan)
        else:
            plan = read_json(Path(args.file) if args.file else job.work/'plan.json')
        result = job.build(plan,args.command=='prepare')
        if result:
            job.deliver(plan,result,args.command=='verify')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, IndexError, OSError) as e:
        sys.exit(f'STOP {type(e).__name__}: {e}. No success unless READBACK OK.')
