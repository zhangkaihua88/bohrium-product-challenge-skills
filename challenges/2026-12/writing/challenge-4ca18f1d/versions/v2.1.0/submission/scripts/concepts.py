"""PoreLex 2.1. Domain review criteria, no record IDs, document keys or precomputed results."""
import re, unicodedata
from dataclasses import dataclass

@dataclass(frozen=True)
class Concept:
    key: str
    zh: tuple
    en: str
    theme: str
    part: str
    tests: tuple   # each tuple requires all features in one original fragment
    meaning: str
    limit: str
    mapping: str
    controls: tuple = ()

SIZE='孔尺度与孔径分布'
CAP='孔容与表面积'
CURVE='吸附表征曲线'
RULES=[
    Concept('micro',('微孔',),r'micropores?',r'微孔|窄于|micropore',SIZE,
        ((r'(?:widths?.{0,35}(?:not exceeding|no more than|up to|below|≤|<)\s*(?:about |approximately |~\s*)?2(?:\.0+)?\s*nm|孔宽.{0,7}(?:小于|不超过|≤|<)约?\s*2(?:\.0+)?\s*nm)',r'micropores?|微孔'),),
        '在气体物理吸附分类中，孔宽不超过约 2 nm 的孔。',
        '比较孔宽，不把半径代入。2 nm 附近按作者的分箱约定报告，严格 <2 nm 的口径要另标，不能将同一孔在两档重复计数。',
        '按孔宽分级。样品跨档范围不能当成单个孔类的阈值。',
        ((r'微孔.{0,3}<\s*2\s*nm',),)),
    Concept('meso',('介孔','中孔'),r'mesopores?',r'介孔|中孔|介于|mesopore',SIZE,
        ((r'(?:widths?|孔宽).{0,35}?(?<![\d.])2(?:\.0+)?\s*(?:nm)?\s*(?:and|to|[至~-])\s*50(?:\.0+)?\s*nm',r'mesopores?|介孔|中孔'),),
        '在物理吸附分类中，孔宽约在 2 至 50 nm 之间的孔。',
        '2 nm 和 50 nm 是约定分界。确认几何和端点口径，孔宽不能一概替换成半径。仅在相同分级下使用“中孔”。',
        '用孔宽和两个分界值复核。中孔仅作同尺度别名。',
        ((r'中孔.{0,3}2\s*[～~-]\s*50\s*nm',),)),
    Concept('volume',('孔容','孔体积'),r'pore volumes?',r'孔[隙 ]*(?:空间)?(?:容|体积)|pore volume',CAP,
        ((r'internal void volume',r'per unit mass'),(r'pore volume',r'cm\s*\^?3\s*(?:[·.⋅ ]*g\s*\^?-1|/\s*g\b)')),
        '所考察孔隙占有的体积。仅在指每单位质量吸附剂的总内部空隙体积时，才对应此处的 specific pore volume（比孔容，整理性译名），可用 cm³/g 表示。',
        '写明孔径段与归一基准。孔隙率 porosity 是体积分数，无量纲。平均孔容、分段孔容和总孔容分别报告，仅凭单位不能判定是哪一种。',
        '区分平均孔容与分段孔容，质量基准只适用于比量。'),
    Concept('porosity',('孔隙率','孔隙度'),r'porosity',r'孔隙率|孔隙度|体积分数|porosity',CAP,
        ((r'porosity|孔隙[率度]',r'(?:ratio of (?:the )?(?:total )?(?:volume of (?:pores|voids)|pore volume).{0,30}?to (?:the )?(?:total |bulk )?volume|(?:pore|void) volume.{0,18}(?:divided by|/).{0,15}(?:bulk|total) volume|fraction of (?:the )?(?:total|bulk) volume.{0,35}(?:pores|voids|pore space)|(?:孔隙|孔洞)(?:的)?(?:总)?体积.{0,24}(?:总|整体|表观)体积.{0,5}(?:比|分数))'),),
        '孔隙体积占研究对象总体积的比例，无量纲，可用百分数表示。',
        '写明分母对应的对象，以及是否包括闭孔。与体积量孔容、按质量归一的比孔容区分。有限定的有效孔隙率需单独给出测量定义。',
        '核对孔隙体积与试样总体积之比，不能把质量当作分母。',
        ((r'porosity\s*/\s*%',),)),
    Concept('area',('比表面积',),r'specific surface areas?',r'比表面|单位质量表面|specific surface',CAP,
        ((r'surface area.{0,50}?(?:divided by (?:the )?mass|per (?:unit )?mass)|(?:单位质量.{0,18}表面积|表面积.{0,14}与.{0,8}质量之比)',),),
        '固体表面积与其质量之比，常用 m²/g 表示。',
        '需交代测量或模型口径。BET 比表面积是指定方法的结果，不能把 BET 当作该物理量的通用同义词，也不能用总面积替代。',
        '以质量作分母，区别于总面积。',
        ((r'specific surface area',r'(?<!c)m\s*2\s*(?:/\s*g|[· ]*g\s*-1)'),)),
    Concept('distribution',('孔径分布',),r'pore size distributions?',r'孔径分布|孔大小的分布|pore size distribution',SIZE,
        ((r'distribution of pore volume',r'with respect to pore size'),(r'distribution of pore area',r'with respect to pore size')),
        '按孔径描述孔体积或孔面积在不同尺寸区间的分布。',
        '标注体积或面积权重、所用模型和区间尺度。dV/dD 与 dV/dlog D 的纵坐标不同，不能用平均孔径替代分布。',
        '核对分布所指的对象及加权量，区别于单一平均值。'),
    Concept('isotherm',('吸附等温线',),r'adsorption isotherms?',r'吸附等温线|恒温|adsorption isotherm',CURVE,
        ((r'adsorption isotherm',r'single adsorptive'),(r'substance adsorbed',r'equilibrium pressure'),(r'constant temperature',)),
        '固定温度下，对给定量的固体，单一气体的吸附量或相应超额量随平衡压力的关系。',
        '注明气体、温度、压力与吸附量基准。与恒压改变温度的吸附等压线区分，个别体系的峰形不能推广。',
        '局部曲线形状不作一般定义，另核恒温和平衡压力。',
        ((r'试验温度',r'\d+\.\d+\s*K'),(r'压力下平衡吸附量',))),
    Concept('loop',('吸附回滞环','回滞环'),r'(?:adsorption )?hysteresis loops?',r'回滞环|滞后环|hysteresis loop',CURVE,
        ((r'分离.{0,6}回滞环',),(r'adsorption and desorption',r'deviate from one another')),
        '同温吸附和脱附过程中，两支曲线在部分压力范围内不重合所形成的环状图形。',
        '吸附滞后是现象，回滞环是图形。应交代分支、吸附质与温度，单凭环形不能唯一反推孔形或连通性。',
        '名称不界定图形。另核两支曲线分离的图形描述和吸脱附差异的现象定义。')
]
BY_KEY={r.key:r for r in RULES}

def fold(word):
    # Typography changes are used only for matching, never written back into quotes.
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC',str(word or '')).translate(
        str.maketrans({k:'-' for k in '−‐‑‒–—'}))).strip()

def norm(word):
    return re.sub(r'\s+',' ',fold(word).lower().replace('-',' '))

def identify(zh,en):
    z=next((r.key for r in RULES if norm(zh) in r.zh),None)
    e=next((r.key for r in RULES if re.fullmatch(r.en,norm(en))),None)
    return z,e

def mentions(r,s):
    return [m.group(0) for m in re.finditer(r'(?<![a-z])(?:'+r.en+r')(?![a-z])',norm(s),re.I)]

def negated(q):
    q=re.sub(r'not exceeding|no more than|not to be confused with|不应混同|不要混淆','',q,flags=re.I)
    return bool(re.search(r'错误|并非|不是|不属于|有误|误称|不成立|未出现|未形成|不形成|没有形成|\b(?:wrong|incorrect|never|no|not)\b',q,re.I))

QUALIFIERS = {
    'porosity':r'(?:有效|开孔|闭孔|连通|accessible|apparent|effective|open|closed|connected)\s*$',
    'volume':r'(?:工作|有效|比|working|effective|specific|accessible)\s*$',
    'distribution':r'(?:粒子|particle)\s*$'
}

def restricted(key,wording):
    if key not in QUALIFIERS:return False
    r=BY_KEY[key]
    q=norm(wording)
    mentions_here=list(re.finditer('|'.join((*r.zh,r.en)),q))
    return any(re.search(QUALIFIERS[key],q[:m.start()]) for m in mentions_here)

def topics(text,add=False):
    # "新增甲，说明与乙的区别" asks for only the first concept.
    if add:
        text=re.split(r'[,，。；;]|(?:并|同时|且)?(?:说明|辨析|对比|区分|区别|比较)|\b(?:compare|distinguish)\b',text,1,flags=re.I)[0]
    return [r.key for r in RULES if re.search(r.theme,text,re.I) and not restricted(r.key,text)]

def inline(units):
    for x in units:
        for m in re.finditer(r'([\u4e00-\u9fff]{2,20})\s*\(\s*([a-zA-Z][a-zA-Z -]{2,60}?)(?:,\s*[A-Z]{2,8})?\s*\)',fold(x['quote'])):
            yield m.group(1),m.group(2).strip(),x

def abbreviations(units):
    # Record what each author actually wrote, including expansions outside this field.
    by_code={}
    pat=r'([A-Za-z][a-zA-Z -]{2,75}?)\s*(?:\(|,)\s*([A-Z]{2,8})(?=[,)])'
    for x in units:
        q=fold(x['quote'])
        for m in re.finditer(pat,q):
            code=m[2]
            words=norm(m[1]).split()
            if len(words)<len(code):continue
            words=words[-len(code):]
            if ''.join(w[0] for w in words).upper()!=code:continue
            name=' '.join(words)
            by_code.setdefault(code,{}).setdefault(name,[]).append(x)
    return by_code

def conflicts(r,fragments):
    """Check explicit, competing statements, including secondary evidence excluded by a positive test."""
    bad=[]
    for x in fragments:
        q=fold(x['quote'])
        name=any(w in q for w in r.zh) or mentions(r,q)
        flag=bool(name and negated(q))
        if r.key=='micro':
            limits=re.findall(r'微孔\s*[（(：:]?\s*(?:孔宽|半径|孔径)?\s*(?:[<≤]|小于|不超过)\s*约?\s*(\d+(?:\.\d+)?)\s*nm',q)
            limits+=re.findall(r'widths? not exceeding (?:about )?(\d+(?:\.\d+)?)\s*nm.{0,30}\bmicropores?\b',q,re.I)
            flag|=any(float(v)!=2 for v in limits)
            flag|=bool(name and re.search(r'半径|\bradi(?:us|i)\b',q,re.I))
        elif r.key=='meso':
            limits=re.findall(r'(?:介孔|中孔)\s*[（(：:]?\s*(\d+(?:\.\d+)?)\s*(?:nm)?\s*[～~至—–-]\s*(\d+(?:\.\d+)?)\s*nm',q)
            limits+=re.findall(r'widths? between (\d+(?:\.\d+)?)\s*nm and (\d+(?:\.\d+)?)\s*nm.{0,30}\bmesopores?\b',q,re.I)
            flag|=any((float(a),float(b))!=(2,50) for a,b in limits)
            flag|=bool(name and re.search(r'半径|\bradi(?:us|i)\b',q,re.I))
        elif r.key=='volume':
            flag|=bool(re.search(r'孔容\s*[（(=]\s*porosity|孔容(?:是|为|定义为)无量纲|pore volume is (?:a )?(?:fraction|dimensionless)',q,re.I))
        elif r.key=='porosity':
            flag|=bool(re.search(r'\bporosity\s*(?:is|=).{0,50}(?:per unit mass|cm3/g)|孔隙[率度]\s*(?:是|为|=).{0,25}(?:单位质量|cm3/g)',q,re.I))
        elif r.key=='area':
            flag|=bool(re.search(r'specific surface area.*(?:per unit volume|divided by (?:the )?volume)|比表面积.{0,4}单位体积',q,re.I))
        elif r.key=='loop':
            flag|=bool(negated(q) and re.search(r'分离|adsorption and desorption',q,re.I))
        elif r.key=='isotherm':
            flag|=bool(name and re.search(r'恒压|constant pressure',q,re.I))
        if flag:bad.append(x)
    return bad

def anchor(x):
    """A locator shared by a Chinese/English caption pair, or a conservative abstract block."""
    loc=fold(x['locator']).lower()
    m=re.search(r'(?:图|表|\bfig(?:ure)?\.?|\btable)\s*(s?\d+)(?:\s*\(([a-z])\)|([a-z])\b)?',loc)
    if m:
        family='table' if re.match(r'表|table',m[0]) else 'figure'
        if re.search(r'column|row|列|表头|单位',loc):return None
        return family,m[1],m[2] or m[3] or ''
    m=re.search(r'(?:关键词|关键字|key\s*words?)\D{0,9}(\d+)',loc)
    if m:return 'keyword',m[1]
    if re.search(r'摘要|\babstract\b',loc):
        # Paragraph/sentence numbers are used when explicitly given on either side.
        n=re.search(r'(?:sentence|句号|段落|paragraph|段|结果|point|item|type)\s*[#:(]?\s*(\d+|[ivx]+)(?![a-z0-9])|第\s*(\d+)\s*[句段项]|(\d+|[ivx]+)\s*类|\((\d+)\)',loc)
        return 'abstract',next((g for g in n.groups() if g),'') if n else ''
    if re.search(r'^(?:中文|英文)?(?:题名|标题|title)\s*$',loc):return ('title',)
    return None

def signature(x,lang):
    q=norm(x['quote'])
    words=[]
    for r in RULES:
        if restricted(r.key,q):continue
        if lang=='zh':
            hits=[(q.index(w),-len(w),w) for w in r.zh if w in q]
            if not hits:continue
            i,_,w=min(hits)
        else:
            hits=mentions(r,q)
            if not hits:continue
            w=hits[0];i=q.index(w)
        words.append((i,r.key,w))
    return [(key,w) for _,key,w in sorted(words)]

def conditions(x):
    # Keep sample/adsorbate and interval qualifiers tied to the matched usage.
    q=fold(x['quote']).lower()
    q=q.replace('μm','um').replace('µm','um')
    ranges=tuple(re.findall(r'(\d+(?:\.\d+)?)\s*(?:~|-|至|to)\s*(\d+(?:\.\d+)?)\s*(nm|um|mm|k|%)',q))
    gases=tuple(tag for tag,pat in [('N2',r'氮气|氮吸附|\bnitrogen\b|\bn2\b'),('CO2',r'二氧化碳|\bcarbon dioxide\b|\bco2\b'),('Ar',r'氩气|\bargon\b')] if re.search(pat,q))
    numbers=tuple(re.findall(r'(?<![a-z0-9])(\d+(?:\.\d+)?)\s*(nm|um|mm|k|%)',q))
    return ranges,gases,numbers

def compatible(z,e):
    if z is e:return True
    if conditions(z)!=conditions(e):return False
    a,b=anchor(z),anchor(e)
    if a and b and a!=b:return False
    return True

def candidates(fragments):
    """Match known names in order, without using source IDs, fixture order or paper-specific keys."""
    from collections import defaultdict
    tagged=defaultdict(list); free=defaultdict(list);out={r.key:[] for r in RULES}
    def link(z,e,method):
        zs,es=signature(z,'zh'),signature(e,'en')
        if not zs or [i for i,w in zs]!=[i for i,w in es] or not compatible(z,e):return
        for (key,zh),(_,en) in zip(zs,es):
            if key=='volume' and ('平均' in z['quote'])!=bool(re.search(r'average|mean',e['quote'],re.I)):continue
            for item in [z,e]:item['_alignment']=method
            out[key].append((zh,norm(en).removesuffix('s'),z,e))
    for x in fragments:
        q=fold(x['quote'])
        if negated(q):continue
        if x.get('parallel_group'):
            tagged[(x['source_id'],x['parallel_group'])].append(x)
        elif re.search(r'[\u4e00-\u9fff]\s*\(\s*[A-Za-z]',q):
            link(x,x,'inline')
        elif anchor(x):
            free[(x['source_id'],anchor(x))].append(x)
    for groups,manual in [(tagged,True),(free,False)]:
        for (_,key),xs in groups.items():
            zs=[x for x in xs if signature(x,'zh')]
            es=[x for x in xs if signature(x,'en')]
            proposals=[]
            for z in zs:
                for e in es:
                    if z is e and not manual:continue
                    if [k for k,_ in signature(z,'zh')]!=[k for k,_ in signature(e,'en')]:continue
                    if not compatible(z,e):continue
                    if not manual and key[0]=='abstract' and not (key[1] or any(conditions(z))):
                        # A bare abstract location can repeat the same word in unrelated sentences.
                        continue
                    proposals.append((z,e))
            for z,e in proposals:
                if sum(1 for a,b in proposals if a is z or b is e)!=1:continue
                link(z,e,'marked' if manual else key[0])
    for items in out.values():
        items.sort(key=lambda t:(t[2]['work_id'],t[2]['source_id'],t[2]['excerpt_id']))
    return out

def phrase(key,zh,en,ev):
    """Editorial collocations, never quotations. Prefer an explicitly supported modifier."""
    q=' '.join(fold(x['quote']).lower() for x in ev)
    if key in ('micro','meso'):return zh+'的孔宽', en+' width'
    if key=='volume':
        if '平均孔容' in q and 'average pore volume' in q:return '平均孔容','average pore volume'
        return zh+'的计量单位','units of '+en
    if key=='porosity':return '报告'+zh, 'report the '+en
    if key=='area' and 'bet' in q:return '用 BET 法计算的比表面积','specific surface area calculated by the BET method'
    if key=='area':return '单位质量的表面积','surface area per unit mass'
    if key=='distribution':return zh+'曲线',en+' curve'
    if key=='isotherm':
        if '氮气' in q and 'nitrogen' in q:return '氮气'+zh,'nitrogen '+en
        return '测量'+zh,'measure the '+en
    return zh+'的形状','shape of the '+en

def supports(r,fragments):
    defs=[]; extras=[]; missing=[]
    for part,tests,dest in [('core',r.tests,defs),('usage',r.controls,extras)]:
        for i,patterns in enumerate(tests):
            hits=[x for x in fragments if all(re.search(p,fold(x['quote']),re.I) for p in patterns)]
            hits=[x for x in hits if not negated(x['quote'])]
            if part=='core' and not (r.key=='volume' and i==1):
                hits=[x for x in hits if not re.search(r'keyword|关键词|key words|摘要|abstract',x['locator'],re.I)]
                if r.key=='porosity':hits=[x for x in hits if not restricted(r.key,x['quote'])]
            if hits:dest.append(hits[0])
            elif part=='core':missing.append(i+1)
    if r.key=='isotherm' and len({x['source_id'] for x in defs})>1:
        missing.append('需同一来源贯通三个定义片段')
    return defs,extras,missing

