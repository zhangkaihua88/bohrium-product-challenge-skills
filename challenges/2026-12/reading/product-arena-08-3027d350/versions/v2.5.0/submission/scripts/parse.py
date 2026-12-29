"""Case-driven parser and replay checks. Python 3.9+, local files only."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import time

# Python's -I and -P omit the script directory. Resolve only our own local modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from article import article as doc_text, compose
from continuations import assemble, export, audit, matrix
from evidence import enrich, crops
from references import bibliography, bind
from reading import repair, fragments
from byline import contributors
from contract import case_files, result_files, result_schema, check_result
from extract import digest, extract, fitz, render_one
from layout import structure


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def save(path, value):
    payload = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(',',':'), allow_nan=False)
    temp = path.with_name(path.name+'.writing')
    temp.write_text(payload+'\n', encoding='utf-8')
    temp.replace(path)


def ranges(text):
    result = set()
    for part in filter(None, text.split(',')):
        match = re.fullmatch(r'(\d+)(?:-(\d+))?', part.strip())
        if not match:
            raise ValueError('Use physical page numbers, e.g. 2,4-7.')
        a, b = int(match[1]), int(match[2] or match[1])
        if not 1 <= a <= b or b-a > 50000:
            raise ValueError('Invalid page range.')
        result.update(range(a,b+1))
    return result


def inventory(root):
    for file in sorted(root.rglob('*')):
        if not file.is_file() or file.is_symlink() or root not in file.resolve().parents:
            continue
        with file.open('rb') as stream:
            is_pdf = b'%PDF-' in stream.read(1024)
        if is_pdf or file.suffix.lower() == '.pdf':
            yield file


def declared_pdf(value):
    if isinstance(value, str) and '\n' not in value and value.lower().endswith('.pdf'):
        yield value.replace('\\','/').removeprefix('/input/').removeprefix('./')
    elif isinstance(value, list):
        for item in value:
            yield from declared_pdf(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from declared_pdf(item)


def result_for(case, state):
    docs = state['documents']
    def collect(key):
        return [value for doc in docs for value in doc.get(key, [])]
    pages = collect('pages')
    lines = [line for page in pages for line in page['lines']]
    indexed = {line['id']:line for line in lines}
    flow = collect('reading_order')
    blocks = [indexed[key] for key in flow]
    tables = collect('tables')
    logical = collect('logical_tables')
    csv_files = [g['csv'] for g in logical if g.get('csv')]
    sources = [dict(document=d['id'], path=d['file'], sha256=d['sha256'], page_count=d['page_count'],
                    extracted_pages=[p['page'] for p in d['pages']]) for d in docs]
    paragraphs = collect('paragraphs')
    text = '\n'.join(line['text'] for line in blocks)
    article = '\n\n'.join(doc_text(doc) for doc in docs)
    title = ' '.join(p['text'] for p in paragraphs if p['role']=='title')
    refs = collect('references')
    notes = collect('footnotes')
    front = [p for p in paragraphs if p['role']=='front_matter_candidate']
    authors=collect('authors')
    affiliations=list(dict.fromkeys(a['affiliation'] for a in authors if a.get('affiliation')))
    abstract=[doc['abstract'] for doc in docs if doc.get('abstract')]
    card = dict(reading='reading.md', structure='structure.json', line_count=len(lines),
                pages=len(pages), sections=collect('sections'),title=title, abstract='\n'.join(abstract),
                authors=authors, affiliations=affiliations,
                tables=[{k:t[k] for k in ('id','caption','page','nrows','ncols','method','needs_review') if k in t}
                        for t in tables])
    base = dict(case_id=case.get('case_id'), status=state['status'], sources=sources,
                main_result=card, uncertainty=state['uncertainty'], changes=state['changes'])
    body_text='\n'.join(p['text'] for p in paragraphs if p['role']=='body')
    fields = dict(base, documents=docs, blocks=blocks, text=text, content=text, full_text=text, lines=lines,
                  paragraphs=paragraphs, title=title, abstract=card['abstract'], front_matter=front,
                  authors=authors, affiliations=affiliations, author_affiliations=authors,
                  continuations=collect('continuations'),
                  references=refs, footnotes=notes, markdown=article, document_markdown=article,
                  reading_text=text, body_text=body_text, section_tree=collect('sections'),
                  bibliography=refs, citations=collect('citations'), citation_links=collect('citations'),
                  unresolved_citations=collect('unresolved_citations'),
                  logical_tables=logical, merged_tables=logical, csv_files=csv_files,
                  continued_tables=[g for g in logical if len(g['pages'])>1],
                  page_count=len(pages), table_count=len(tables), page_order=[pg['page'] for pg in pages],
                  table_data=tables, document_structure=card, metadata={'title':title,'front_matter':front,
                        'authors':authors,'affiliations':affiliations,'abstract':card['abstract']},
                  reading_order=flow, sections=collect('sections'), tables=tables, pages=pages,
                  captions=collect('captions'), formulas=collect('formulas'), equations=collect('formulas'),
                  figures=collect('figures'),
                  evidence=lines, artifacts=['structure.json','reading.md']+csv_files, warnings=state['uncertainty'],
                  limitations=state['uncertainty'], change_log=state['changes'], result=card)
    schema = result_schema(case.get('output_contract'))
    names = set(schema.get('properties',{})) | set(schema.get('required',[]))
    if schema.get('additionalProperties') is False:
        base = {'case_id':case.get('case_id')}
    elif logical and not {'merged_tables','continued_tables'} & names:
        names.add('logical_tables')
    base.update({key:fields[key] for key in sorted(names) if key in fields})
    if 'authors' in base:
        rule=schema.get('properties',{}).get('authors')
        if isinstance(rule,dict) and rule.get('type')=='string':
            base['authors']=', '.join(a['name'] for a in authors)
        elif isinstance(rule,dict) and isinstance(rule.get('items'),dict) and rule['items'].get('type')=='string':
            base['authors']=[a['name'] for a in authors]
    for name in ('main_result','result'):
        spec=schema.get('properties',{}).get(name)
        if name in names and isinstance(spec,dict):
            if spec.get('type')=='string':
                base[name]=article
            elif spec.get('properties'):
                base[name]={key:fields[key] for key in spec['properties'] if key in fields}
    return base


def parse(args, case):
    inputs = list(inventory(args.input))
    issues, docs = [], []
    selected, forced = ranges(args.pages), ranges(args.force_ocr)
    until = time.monotonic()+args.time_limit
    paths = [s.relative_to(args.input).as_posix() for s in inputs]
    listed = {v for k in ('materials','files','input_files','documents','inputs','resources') for v in declared_pdf(case.get(k))}
    for name in sorted(listed):
        if name not in paths and ('/' in name or sum(s.name == name for s in inputs) != 1):
            issues.append({'kind':'missing_material','file':name,'reason':'Declared path not found unambiguously.'})
    if not inputs:
        issues.append({'kind':'missing_material','reason':'No local PDF. Recheck input and request the original.'})
    if selected:
        issues.append({'kind':'scope','reason':'Page selection only. Confirm this is the requested scope.', 'pages':sorted(selected)})
    changes = ['Original PDFs unchanged. Preserved raw lines, physical page numbers and source hashes.',
               'Inferred roles and flow. Kept column_order including notes. In reading_order appended notes separately after body. Separated margins and table cells.',
               'No silent hyphen joins, unit changes, numeric repairs, or guessed missing cells.']
    state = {'case_id':case.get('case_id'), 'documents':docs, 'changes':changes, 'uncertainty':issues,
             'coordinates':'1-based physical page. Points [left,top,right,bottom], top-left origin. See page.rotation and warnings.',
             'review':'Inferred roles, reading order, figure labels, table continuations and formulas require source comparison.'}
    def publish():
        usable = any(p['lines'] for d in docs for p in d['pages'])
        state['status'] = ('partial' if issues else 'success') if usable else 'unable_to_determine'
        save(args.output/'structure.json', state)
        save(args.output/'reading.md', '\n\n'.join(doc_text(d) for d in docs) or 'No readable PDF was recovered. See result.json.')
        save(args.output/'result.json', result_for(case,state))
    for pos, path in enumerate(inputs, 1):
        key = f'd{pos}'
        doc = {'id':key,'file':paths[pos-1], 'sha256':digest(path), 'page_count':None, 'pages':[]}
        docs.append(doc)
        try:
            previews = args.output/key if args.previews else None
            pages, count, errors = extract(path, selected, args.backend, not args.no_tables, args.ocr_lang,
                                           previews, forced, until)
            if not pages:
                errors.append('No pages extracted. Check source integrity, selected page range and installed backends.')
            doc.update(page_count=count, pages=pages)
            doc.update(structure(pages,key))
            enrich(doc)
            fragments(doc)
            doc['authors']=contributors(doc)
            doc['references']=bibliography(doc)
            if args.previews and args.backend!='poppler':
                try:
                    crops(doc,path,args.output,fitz)
                except (RuntimeError,ValueError,OSError,AttributeError,TypeError) as exc:
                    issues.append(dict(kind='review',document=key,reason='Region previews failed: '+type(exc).__name__))
            doc['paragraphs']=compose(doc)
            repair(doc)
            bind(doc)
            if doc['continuations']:
                changes.append(f"{key}: rejoined {len(doc['continuations'])} interrupted prose segments. "
                               "See continuations for paired source-line IDs. Original page text is unchanged.")
            if doc['joined_hyphens']:
                changes.append(f"{key}: joined {len(doc['joined_hyphens'])} line-break hyphens corroborated "
                               "by intact words in the PDF. See joined_hyphens and raw lines.")
            if doc['citations']:
                changes.append(f"{key}: joined reference lines, retained physical page locators and linked unique numbers. "
                               "Compressed citation ranges are expanded in reading.md.")
            if any(re.search('[ﬁﬂﬀﬃﬄ]',p.get('text','')) for p in doc['paragraphs']):
                changes.append(f"{key}: searchable text in reading.md expands Latin ligatures. Original glyphs in structure.json.")
            if doc['unresolved_citations']:
                issues.append(dict(kind='review',document=key,reason='Unlinked or ambiguous numeric markers. '
                     'Check unresolved_citations against the PDF.',examples=doc['unresolved_citations'][:6]))
            wants_tables=bool(re.search(r'\b(?:logical_tables|merged_tables|continued_tables|csv_files)\b',
                              json.dumps(case.get('output_contract',{}))))
            if wants_tables or any(t.get('continuation_candidate') for t in doc['tables']):
                logical,findings=assemble(doc)
                if not wants_tables:
                    related={k for t in doc['tables'] if t.get('continuation_candidate')
                             for k in (t['id'],t['continuation_candidate'])}
                    logical=[g for g in logical if related.intersection(g['source_tables'])]
                doc['logical_tables']=logical
                issues.extend(findings)
                export(logical,args.output)
                for group in logical:
                    if len(group['pages'])>1:
                        changes.append(f"{group['id']}: matched continued headers and units; retained all rows "
                                       f"from physical pages {group['pages']} in {group['csv']}.")
            issues.extend({'kind':'execution','document':key,'reason':e} for e in errors)
            for page in pages:
                if previews and page['warnings'] and 'preview' not in page:
                    try:
                        previews.mkdir(parents=True,exist_ok=True)
                        if fitz and args.backend!='poppler':
                            with fitz.open(str(path)) as original:
                                image=render_one(path,page['page'],previews,125,original[page['page']-1])
                        else:
                            image=render_one(path,page['page'],previews,125)
                        page['preview']=image.name
                    except Exception as exc:
                        page['warnings'].append('Preview not produced: '+type(exc).__name__)
                if 'preview' in page:
                    page['preview'] = key+'/'+page['preview']
                if page['source']=='tesseract':
                    changes.append(f"{key} p.{page['page']}: OCR ({args.ocr_lang}), see uncertain_words and native_before_ocr if present.")
                for item in page['warnings']:
                    issues.append({'kind':'review','document':key, 'page':page['page'], 'reason':item})
            if args.no_tables or any(p['source']=='pdftotext' for p in pages):
                issues.append({'kind':'scope','document':key,'reason':'No ruled-grid inspection. Review page images and aligned candidates.'})
        except Exception as exc:
            issues.append({'kind':'execution','document':key,'reason':f'{type(exc).__name__}: {str(exc)[:240]}'})
            # A late parse failure must not publish stale IDs pointing to dropped pages.
            doc = {k:doc[k] for k in ('id','file','sha256','page_count')}
            doc['pages']=[]
            docs[-1]=doc
        publish()
    if not inputs:
        publish()


def verify(args,case):
    result, state = read(args.output/'result.json'), read(args.output/'structure.json')
    problems = check_result(case,result)
    schema = result_schema(case.get('output_contract'))
    files = set(case_files(case.get('output_contract'))) | set(result_files(result,schema)) | {'reading.md'}
    def expect(name):
        path = (args.output / name.removeprefix('/app/output/')).resolve()
        if args.output not in path.parents or not path.is_file() or not path.stat().st_size:
            problems.append('Missing, empty or out-of-scope artifact: '+name)
    for name in sorted(files):
        expect(name)
    if state['case_id'] != case.get('case_id'):
        problems.append('Case ID mismatch in structure.json')
    available = {p.relative_to(args.input).as_posix():p for p in inventory(args.input)}
    if set(available) != {d['file'] for d in state['documents']}:
        problems.append('Input inventory changed')
    all_ids = set()
    for doc in state['documents']:
        src = available.get(doc['file'])
        if not src or digest(src) != doc['sha256']:
            problems.append('PDF changed or missing: '+doc['file'])
        margin = set(doc.get('margin_ids',[]))
        for pg in doc['pages']:
            if pg.get('preview'):
                expect(pg['preview'])
            keys = [line['id'] for line in pg['lines']]
            flow = pg['reading_order']
            if Counter(flow) != Counter(pg['column_order']):
                problems.append(f"{doc['id']} p.{pg['page']}: column vs reading flow mismatch")
            table_ids = [x for t in doc['tables'] if t['page']==pg['page'] for x in t['source_lines']]
            if Counter(keys) != Counter(flow + table_ids + list(margin.intersection(keys))):
                problems.append(f"{doc['id']} p.{pg['page']}: duplicated or dropped source lines")
            if len(set(keys)) != len(keys) or all_ids.intersection(keys):
                problems.append('Duplicate line ID')
            all_ids.update(keys)
            for line in pg['lines']:
                x,y,u,v = line['bbox']
                if x>u or y>v or line['page']!=pg['page'] or not line['text'].strip():
                    problems.append('Invalid source line '+line['id'])
        if doc.get('reading_order',[]) != [key for pg in doc['pages'] for key in pg['reading_order']]:
            problems.append('Document vs page flow mismatch '+doc['id'])
        if doc.get('logical_tables'):
            source={t['id']:dict(page=t['page'],grid=matrix(t)) for t in doc['tables']}
            problems.extend(audit(doc['logical_tables'],args.output,source))
        for table in doc.get('tables',[]):
            mapped = Counter(key for row in table['grid_anchors'] for key in row if key is not None)
            for cell in table['cells']:
                if mapped[cell['anchor']] != cell['rowspan']*cell['colspan']:
                    problems.append('Inconsistent span '+table['id']+' '+cell['anchor'])
    defaults = result_for(case,state)
    for key in ('blocks','lines','tables','sources','reading_order','logical_tables','merged_tables','continued_tables'):
        if key in result and key in defaults and result[key] != defaults[key]:
            if not (args.work/'mapping.md').is_file() or not (args.work/'mapping.md').read_text('utf8').strip():
                problems.append('Reconcile modified '+key+' with structure.json or document its verified mapping in work/mapping.md.')
    report = dict(case_id=case.get('case_id'), status=result.get('status',state['status']), files=sorted(files),
                  references=sum(len(d.get('references',[])) for d in state['documents']),
                  linked_markers=sum(len(d.get('citations',[])) for d in state['documents']),
                  checked_lines=len(all_ids), errors=[e[:450] for e in problems], review_count=len(state['uncertainty']),
                  pages=sum(len(d['pages']) for d in state['documents']),
                  table_index=[(t['id'],t['nrows'],t['ncols']) for d in state['documents'] for t in d.get('tables',[])][:24],
                  review_first=state['uncertainty'][:3],
                  note='Structural checks only. Read task.md and inspect actual results against rendered source pages.')
    save(args.work/'contract-review.json',report)
    print(json.dumps({**report,'errors':report['errors'][:5]},ensure_ascii=False))
    return bool(problems)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key, default in [('input','/input'),('work','/app/work'),('output','/app/output')]:
        parser.add_argument('--'+key,type=Path,default=Path(default))
    parser.add_argument('--pages',default='',help='physical page subset, e.g. 1,4-6')
    parser.add_argument('--backend',choices=['auto','poppler'],default='auto')
    parser.add_argument('--ocr-lang',default='eng',help='installed tesseract language, e.g. chi_sim+eng, or off')
    parser.add_argument('--force-ocr',default='',help='page range even if text exists')
    parser.add_argument('--time-limit',type=float,default=350)
    parser.add_argument('--no-tables',action='store_true')
    parser.add_argument('--previews',action='store_true')
    parser.add_argument('--verify',action='store_true',help='check existing outputs without changing them')
    args = parser.parse_args()
    args.input, args.work, args.output = [d.resolve() for d in (args.input,args.work,args.output)]
    for directory in (args.work,args.output):
        if directory==args.input or args.input in directory.parents:
            parser.error('Do not write under the input directory.')
        directory.mkdir(exist_ok=True,parents=True)
    case={}
    try:
        case = read(args.input/'case.json')
        if not isinstance(case,dict):
            raise ValueError('case.json must be a JSON object.')
        if not args.verify:
            parse(args,case)
        sys.exit(2 if verify(args,case) else 0)
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError) as exc:
        issue=f'{type(exc).__name__}: {str(exc)[:240]}'
        report=dict(status='unable_to_determine',errors=[issue],note='Check case.json, source files and the output contract.')
        save(args.work/'contract-review.json',report)
        if not args.verify and not (args.output/'result.json').exists():
            save(args.output/'result.json',dict(case_id=case.get('case_id') if isinstance(case,dict) else None,
                    status=report['status'],sources=[],uncertainty=[issue],changes=[]))
        print(json.dumps(report,ensure_ascii=False))
        sys.exit(2)
