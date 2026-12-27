"""Audit new or supplied computational experiments. Splits are paired blocks, not independent specimens."""
from __future__ import annotations
from collections import Counter,defaultdict
from itertools import combinations
from math import isfinite
from statistics import mean,stdev
from fractions import Fraction
from pathlib import Path
import json,hashlib
from records import dump,summary,write_rows

def paired(rows,names=None):
    """Rows have split, method, value. One estimand, two named methods. Positive = second minus first."""
    rows=list(rows)
    if names is None: names=list(dict.fromkeys(r['method'] for r in rows))
    if len(names)!=2 or names[0]==names[1]: raise ValueError('exactly two different estimators required')
    groups=defaultdict(dict)
    a,b=names
    for r in rows:
        k,m=r['split'],r['method']
        if m not in names or m in groups[k]: raise ValueError('unknown method or duplicate estimator/split')
        v=r['value']; groups[k][m]=float(v) if v is not None and isfinite(float(v)) else None
    pairs=[]; missing=[]
    for k,d in groups.items():
        if any(d.get(m) is None for m in names): missing.append(k); continue
        pairs.append(dict(split=k,A=d[a],B=d[b],B_minus_A=d[b]-d[a]))
    if not pairs: raise ValueError('no complete splits')
    v=[r['B_minus_A'] for r in pairs]; m=mean(v)
    for i,r in enumerate(pairs):
        rest=v[:i]+v[i+1:]
        r['mean_without_split']=mean(rest) if rest else None
        r['flips_sign']=bool(rest and mean(rest)*m<0)
        r['interaction']=v[i]-m
    def spread(k):
        x=[r[k] for r in pairs]
        return {**summary(x),'sample_sd':stdev(x) if len(x)>1 else None}
    split_means=[(r['A']+r['B'])/2 for r in pairs]; grand=mean(split_means)
    # Orthogonal identity, balanced two-column table only. No sampling interpretation.
    ss={'between_splits':2*sum((s-grand)**2 for s in split_means),
        'between_estimators':len(v)*m*m/2, 'interaction':sum((d-m)**2 for d in v)/2}
    return dict(A=a,B=b,paired=pairs,incomplete=missing,summary={k:spread(k) for k in ['A','B','B_minus_A']},
                signs=dict(positive=sum(d>0 for d in v),zero=v.count(0),negative=sum(d<0 for d in v)),descriptive_SS=ss)

def classification(obs,names=None):
    """Each observation has split,id,truth and two model prediction fields named by names."""
    names=names or ['A','B']
    if len(set(names))!=2: raise ValueError('two named prediction columns required')
    groups=defaultdict(dict); actual={}; classes=set(); seen=Counter()
    for r in obs:
        k=r['split']; i=r['id']; y=r['truth']
        if i in groups[k] or (i in actual and actual[i]!=y): raise ValueError('duplicate test id or changing label')
        if any(r.get(f) in ('',None) for f in [*names,'id','split','truth']): raise ValueError('missing prediction, label or identifier')
        groups[k][i]=r;actual[i]=y;classes.add(y);classes.update(r[m] for m in names);seen[i]+=1
    classes=sorted(classes,key=str); scores=[]; detail=[]; errors=Counter()
    for k,examples in groups.items():
        for method in names:
            conf=[[0]*len(classes) for _ in classes]; wrong=[]
            for i,r in examples.items():
                u,v=r['truth'],r[method]
                conf[classes.index(u)][classes.index(v)]+=1
                if u!=v: wrong.append(i); errors[i,method]+=1
            n=len(examples);hits=n-len(wrong)
            scores.append(dict(split=k,method=method,value=hits/n))
            counts=[sum(r) for r in conf]
            detail.append(dict(split=k,method=method,n=n,correct=hits,support=counts,confusion=conf,errors=wrong,
                               recall=[conf[j][j]/c if c else None for j,c in enumerate(counts)]))
    overlap=[dict(splits=[i,j],shared=len(set(groups[i])&set(groups[j]))) for i,j in combinations(groups,2)]
    paired_scores=paired(scores,names)
    # Three distinct questions. Repeated exposure must not silently give one item extra weight.
    first,second=names; margins=defaultdict(list); per_split=[]
    for k,examples in groups.items():
        positives=[]; negatives=[]
        for i,r in examples.items():
            delta=int(r[second]==r['truth'])-int(r[first]==r['truth'])
            margins[i].append(delta)
            if delta: (positives if delta>0 else negatives).append(i)
        per_split.append(dict(split=k,B_only_correct=positives,A_only_correct=negatives))
    by_split=mean(Fraction(len(z['B_only_correct'])-len(z['A_only_correct']),len(groups[z['split']])) for z in per_split)
    by_test=Fraction(sum(sum(v) for v in margins.values()),sum(seen.values()))
    by_id=mean(Fraction(sum(v),len(v)) for v in margins.values())
    estimates=dict(split_equal=float(by_split),exposure_equal=float(by_test),id_equal=float(by_id),
                   direction_changes=min(by_split,by_test,by_id)<0<max(by_split,by_test,by_id),
                   unit='accuracy B minus A, fractions')
    recurrent=[dict(id=i,method=m,errors=k,exposures=seen[i]) for (i,m),k in errors.items() if k>1]
    return dict(labels=classes,truth_rows_pred_cols=detail,accuracy=paired_scores,accuracy_estimands=estimates,
                discordant=per_split,unique_test_ids=len(seen),appearances=sum(seen.values()),test_overlaps=overlap,
                recurrent=recurrent)

def experiment(X,y,folds,models,out,ids=None):
    """folds = iterable (label, train_positions, test_positions). models = {name: zero-argument fresh pipeline factory}."""
    names=list(models)
    if len(names)!=2: raise ValueError('two model factories required')
    if set(names)&{'id','split','truth'}: raise ValueError('reserved column name')
    if len(X)!=len(y): raise ValueError('features and labels differ in size')
    ids=[str(i) for i in (range(len(y)) if ids is None else ids)]
    if len(ids)!=len(y) or len(set(ids))!=len(ids): raise ValueError('invalid sample keys')
    out=Path(out); manifest=[]; records=[]; keys=set()
    for label,train,test in folds:
        if str(label) in keys: raise ValueError('duplicate split label')
        keys.add(str(label))
        train=list(train);test=list(test)
        if not train or not test or set(train)&set(test) or len(set(train+test))!=len(train+test): raise ValueError('overlap, empty or repeated index within split')
        if any(i<0 or i>=len(y) or int(i)!=i or isinstance(i,bool) for i in train+test): raise ValueError('invalid position')
        item=dict(split=str(label),train=[ids[i] for i in train],test=[ids[i] for i in test],unused=len(y)-len(train)-len(test),
                  train_counts=dict(Counter(str(y[i]) for i in train)),test_counts=dict(Counter(str(y[i]) for i in test)),models={})
        item['indices_sha256']=hashlib.sha256(json.dumps([item['train'],item['test']],ensure_ascii=False).encode()).hexdigest()
        pred={}
        for name,factory in models.items():
            model=factory()
            item['models'][name]=repr(model)
            model.fit([X[i] for i in train],[y[i] for i in train])
            pred[name]=[str(v) for v in model.predict([X[i] for i in test])]
            if len(pred[name])!=len(test): raise ValueError('prediction length mismatch')
        manifest.append(item)
        for j,i in enumerate(test):
            records.append(dict(split=str(label),id=ids[i],truth=str(y[i]),**{m:pred[m][j] for m in names}))
    result=classification(records,names)
    dump(out/'indices.json',manifest);write_rows(out/'predictions.csv',records)
    dump(out/'comparison.json',result)
    return result

