"""Render the checked graph and map it to the actual case contract."""
import xml.etree.ElementTree as ET
from corpus import packed,pointer
from engine import demand

def keys(contract):
    out={}
    def add(k,d=None):
        if isinstance(k,str) and k.strip():
            out[k]=d if d is not None else out.get(k,{})
    def parse(o):
        if isinstance(o,list):
            for row in o:
                if isinstance(row,str): add(row)
                if isinstance(row,dict):
                    k=row.get('name',row.get('field',row.get('key')))
                    if k:add(k,row)
                    else:parse(row)
        elif isinstance(o,dict):
            structured=False
            for k in ('required','required_fields','fields','output_fields','required_keys','properties','result_fields','result.json','result_schema','schema'):
                if k in o and isinstance(o[k],(dict,list)):
                    structured=True
                    if k=='properties':
                        for n,d in o[k].items():add(n,d)
                    else:parse(o[k])
            if not structured:
                for k,v in o.items():
                    if k not in ('type','additionalProperties','description','$schema','required','title','example','format','filename','path','constraints','instructions','files','deliverables','artifacts_required'):
                        add(k,v)
    parse(contract)
    return out

def schema_issues(obj,d,path):
    err=[]
    if isinstance(d,str):
        d={'type':d.lower()}
    if not isinstance(d,dict):return err
    types={'array':list,'list':list,'object':dict,'dict':dict,'string':str,'str':str,'boolean':bool,'integer':int,'number':(int,float)}
    t=d.get('type')
    if isinstance(t,str) and t in types and not isinstance(obj,types[t]):
        err.append(path+' expected '+t)
    if isinstance(d.get('enum'),list) and obj not in d['enum']:
        err.append(path+' invalid enum')
    if isinstance(obj,list):
        if len(obj)<d.get('minItems',0):err.append(path+' too few items')
        if 'items' in d:
            for i,row in enumerate(obj):err.extend(schema_issues(row,d['items'],path+'/'+str(i)))
    if isinstance(obj,dict):
        for k in d.get('required',[]) if isinstance(d.get('required'),list) else []:
            if isinstance(k,str) and k not in obj:err.append(path+'/'+k+' missing')
        props=d.get('properties',{})
        if isinstance(props,dict):
            for k,v in obj.items():
                if k in props:err.extend(schema_issues(v,props[k],path+'/'+k))
                elif d.get('additionalProperties') is False:err.append(path+'/'+k+' not allowed')
    return err

def bind(o,base):
    if isinstance(o,str) and o.startswith('@/'):
        return pointer(base,o[1:])
    if isinstance(o,list):
        return [bind(v,base) for v in o]
    if isinstance(o,dict):
        return {k:bind(v,base) for k,v in o.items()}
    return o

def assemble(case,graph,queries,plan):
    contract=case.get('output_contract',{})
    spec=keys(contract)
    risks=graph['input_warnings']+graph['review']+list(plan.get('limits',[]))
    if len(queries)<3:risks.append('少于三个实际查询')
    if not graph['edges']:risks.append('没有可核验关系')
    if not graph['change_log']:risks.append('尚未说明本轮变动')
    status=('undetermined' if not graph['nodes'] else 'partial' if risks else 'success')
    paths={'graph':'graph.json','data_exchange':'graph.graphml','queries':'queries.json','report':'report.md','checks':'audit.json'}
    base=dict(graph,query_results=queries,artifacts=paths,status=status,
              status_reason='；'.join(risks) if risks else '已按选定主题建图并执行查询；文献本身的未决项详见 uncertainty、conflicts 及查询结果。')
    base['uncertainty']=graph['uncertainty']+risks
    # All prose describing hits is projected from the actual query rows.
    lookup={f'q{i}':q['answer'] for i,q in enumerate(queries,1)}
    envelope=dict(base,graph=graph,answer_index=lookup)
    aliases={'entities':'nodes','relations':'edges','relationships':'edges','links':'edges','knowledge_graph':'graph',
             'queries':'query_results','answers':'query_results','query_answers':'query_results','query_examples':'query_results',
             'evidence_index':'evidence','evidence_map':'evidence','provenance':'evidence','citations':'evidence','source_registry':'sources',
             'entity_alignment':'alignment','merge_log':'alignment','alignment_log':'alignment','merge_decisions':'alignment',
             'conflict_log':'conflicts','changes':'change_log','change_records':'change_log','run_status':'status',
             'uncertainties':'uncertainty','limitations':'uncertainty','unknowns':'uncertainty','unresolved':'uncertainty',
             'output_files':'artifacts'}
    fields=plan.get('fields',{})
    demand(isinstance(fields,dict) and 'case_id' not in fields,'fields must be a map; case_id comes only from input')
    for k in spec:
        if k=='graph':base[k]=graph
        if k not in base and k in aliases:base[k]=envelope[aliases[k]]
    fields=dict(fields)
    regenerated=[]
    if 'answers' in fields and 'answers' not in spec:
        fields['answers']='@/answer_index'
        regenerated.append('answers')
    if 'query_results' in fields and fields['query_results']!='@/query_results':
        demand('query_results' in spec,'non-contract query_results must use @/query_results')
    base.update(bind(fields,envelope))
    # The full proof table and GraphML live alongside result.json. Avoid copying each
    # paragraph into every occurrence and then repeating the entire graph in the answer.
    if plan.get('compact',True):
        if 'graph' in base and 'graph' in spec:
            for k in ('nodes','edges','alignment','conflicts','evidence'):
                if k not in spec and k not in fields:base.pop(k,None)
        for kind in ('nodes','edges','alignment','conflicts'):
            if kind not in fields and kind in base and 'evidence' in base:
                if 'evidence' not in spec and (plan.get('strict_fields') or isinstance(contract,dict) and contract.get('additionalProperties') is False):
                    continue
                if isinstance(spec.get(kind),dict) and 'items' in spec[kind]:continue
                base[kind]=[{a:b for a,b in row.items() if a!='evidence'} for row in base[kind]]
    if plan.get('strict_fields') or isinstance(contract,dict) and contract.get('additionalProperties') is False:
        base={k:v for k,v in base.items() if k in spec or k in fields or k=='case_id'}
    errors=[]
    for k,d in spec.items():
        if k not in base:errors.append(k+' missing; set fields.'+k)
        else:errors.extend(schema_issues(base[k],d,k))
    if errors:
        if base.get('status')=='success':base['status']='partial'
        if base.get('run_status')=='success':base['run_status']='partial'
        if 'status_reason' in base:base['status_reason']='；'.join(errors[:10])
    summary=dict(case_id=case['case_id'],status='partial' if errors else status,fields=list(spec),contract_errors=errors,
                 review=risks,coverage=graph['coverage'],nodes=len(graph['nodes']),edges=len(graph['edges']),
                 evidence=len(graph['evidence']),queries=[(q['status'],q['count']) for q in queries],isolated_nodes=graph['isolated_nodes'])
    if regenerated:summary['generated_from_queries']=regenerated
    summary['query_edges']=[q['edge_count'] for q in queries]
    return base,summary

def md(value):
    return str(value).replace('|','\\|').replace('\n',' ').replace('\r',' ').replace('<','&lt;').replace('>','&gt;')

def report(graph,queries,audit):
    g=graph
    lines=['# '+md(g['topic']),'',f"**{md(g['case_id'])}** · {audit['status']} · {audit['nodes']} 个节点 · {audit['edges']} 条关系 · {len(queries)} 个查询",
           '', '## 文献与覆盖范围','']
    for s,c in zip(g['sources'],g['coverage']):
        lines.append(f"- {md(s['source_id'])} · {md(s.get('title','题名未核定'))} · DOI {md(s.get('doi','未核定'))} · 引用 {c['cited_paragraphs']}/{c['paragraphs']} 段，{c['nodes']} 个节点、{c['edges']} 条关系")
    lines+=['','## 有向关系','', '|ID|起点|关系|终点|口径|限定条件|定位与原文|','|---|---|---|---|---|---|---|']
    nodes={n['id']:n['label'] for n in g['nodes']}
    for e in g['edges']:
        lines.append('| '+' | '.join(map(md,[e['id'],nodes[e['source']]+' ('+e['source']+')',e['relation'],nodes[e['target']]+' ('+e['target']+')',
                     e['mode'],packed(e['qualifiers']),e['source_id']+'#'+e['paragraph_id']+' “'+e['quote']+'”']))+' |')
    lines+=['','## 对齐与差异','']
    for d in g['alignment']+g['conflicts']:
        lines.append('- '+' · '.join(map(md,[d['decision'],d['left'],d['right'],d['reason']]))+' （'+md(', '.join(e['source_id']+'#'+e['paragraph_id'] for e in d['evidence']))+'）')
    if g['alignment_note']:lines.append(md(g['alignment_note']))
    lines+=['','## 可回放查询']
    for i,q in enumerate(queries,1):
        lines+=['',f"### {i}. {md(q['question'])}",'',md(q['hit_summary']),f"{q['status']} · 节点 {md(', '.join(q['subgraph']['node_ids']) or '∅')}",'']
        for r in q['results']:
            if 'edge_id' in r:
                lines.append('- '+md(f"{r['edge_id']} {r['from']} → {r['relation']} → {r['to']} · {r['mode']} {packed(r['qualifiers'])}"))
            elif 'node_id' in r:
                used=sorted({a['relation']+' ['+a['mode']+']' for a in r.get('usage',[])})
                lines.append('- '+md(r['node_id']+' '+r['label']+' ('+r['type']+') '+', '.join(r['source_ids'])+' '+', '.join(used)))
            elif 'reason' in r:lines.append('- '+md(r['left']+' / '+r['right']+' '+r['reason']))
            else:lines.append('- '+md(' / '.join(h['from']+' → '+h['relation']+' → '+h['to']+' '+packed(h['qualifiers']) for h in r['hops'])))
        for e in q['excluded']:lines.append('- 排除 '+md(e['edge_id']+' '+e['mode']))
        for n in q['uncertainty']:lines.append('- '+md(n))
        for line in dict.fromkeys(e['source_id']+'#'+e['paragraph_id']+' “'+e['quote']+'”' for e in q['evidence']):
            lines.append('- '+md(line))
    lines+=['','## 边界与复核','', '定位为原始段落，字符区间左闭右开。节点与全部补充引文、上下文、字段路径详见 graph.json。']
    for r in g['uncertainty']+audit['review']+audit['contract_errors']:lines.append('- '+md(r))
    return '\n'.join(lines)+'\n'

def graphml(g):
    # Exchange data, not a pre-laid-out illustration.
    root=ET.Element('graphml',xmlns='http://graphml.graphdrawing.org/xmlns')
    for k in ('label','type','record'):
        ET.SubElement(root,'key',{'id':k,'for':'all','attr.name':k,'attr.type':'string'})
    graph=ET.SubElement(root,'graph',edgedefault='directed',id='literature')
    for n in g['nodes']+g['edges']:
        if 'relation' in n:
            a=ET.SubElement(graph,'edge',id=n['id'],source=n['source'],target=n['target'])
            label,kind=n['relation'],n['mode']
        else:
            a=ET.SubElement(graph,'node',id=n['id'])
            label,kind=n['label'],n['type']
        for k,v in [('label',label),('type',kind),('record',packed(n))]:
            ET.SubElement(a,'data',key=k).text=v
    return ET.tostring(root,encoding='unicode',xml_declaration=True)+'\n'
