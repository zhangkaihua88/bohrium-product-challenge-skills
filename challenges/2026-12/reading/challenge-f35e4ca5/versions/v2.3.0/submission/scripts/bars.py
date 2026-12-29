"""Read filled vertical bars from their shared baseline, not from an isolated colored pixel."""
from statistics import median
import math
from vision import check_box,fit_axis

def spans(indices):
    intervals=[]
    for i in indices:
        if not intervals or intervals[-1][1]+1!=i:
            intervals.append([i,i])
        else:
            intervals[-1][1]=i
    return intervals

def external_marks(px,base,left,top):
    marks=[]
    for y in range(top,base+2):
        if min(px[x,y] for x in range(max(0,left-6),left-2))<150:
            marks.append(y)
    return [int((a+b)/2) for a,b in reversed(spans(marks)) if b-a<6]

def cap_pixels(im,mid,peak,width,top,base):
    """Return two visible dark, narrow centered caps, or report no trusted extent."""
    if width<19:
        return None
    half=max(3,round(.11*width))
    reach=min(int(.52*width),max(5,(base-top)//6))
    contrast=[]
    for y in range(max(top,peak-reach),min(base,peak+reach+1)):
        sides=[im.getpixel((x,y)) for x in (mid-2*half,mid+2*half)]
        level=max(sum(c) for c in sides)/3
        cols=[x for x in range(mid-half,mid+half+1) if sum(im.getpixel((x,y)))/3 < level-24]
        if len(cols)>=max(4,half) and cols[0]<mid-1 and cols[-1]>mid+1:
            contrast.append(y)
    parts=[(a+b)/2 for a,b in spans(contrast) if b-a<4 and abs((a+b)/2-peak)>1.5]
    if len(parts)==2 and parts[0]<peak<parts[1] and abs(sum(parts)/2-peak)<=2.5:
        return parts

def read_bars(im,spec):
    """Titles, category order and tick VALUES come only from confirmed labels."""
    box=spec.get("box") or [0,0,*im.size]
    check_box(box,im.size)
    l,t,r,b=box
    gray=im.convert("L").load()
    labels=spec["groups"]
    if not labels or len(labels)>100:
        raise ValueError("请指定原图从左到右的类别或系列。")
    def horizontal(row):
        return max(spans(x for x in range(l,r) if gray[x,row]<150),key=lambda a:a[1]-a[0],default=(0,0))
    lines=[(x1-x0,y,x0) for y in range((b+t)//2,b) for x0,x1 in [horizontal(y)]]
    length,base,left=max(lines)
    if length<(r-l)*.36:
        raise ValueError("未能找到共同横轴，请缩小图框或手动读点。")
    axis=dict(spec["y"])
    ticks=axis["ticks"]
    if not isinstance(ticks[0],(list,tuple)):
        left=max(range(left,min(left+21,r)),key=lambda col:sum(gray[col,y]<130 for y in range(t,base)))
        positions=external_marks(gray,base,left,t) if left>=6 and base+1<im.height else []
        if len(positions)!=len(ticks) or len(positions)<3:
            raise ValueError("可见刻线与标签不匹配，请提供 [像素行,刻度值]。")
        axis["ticks"]=list(zip(positions,ticks))
    axis.setdefault("scale","linear")
    read,fit=fit_axis(axis,t,b)
    anchors=sorted(axis["ticks"])
    if abs(anchors[-1][0]-base)>4:
        raise ValueError("底部刻度不在横轴上，需人工检查零点和截距。")
    candidates=[]
    for x in range(l,r):
        y=base-4
        if y<=t or gray[x,y]>214:
            continue
        while y>t and gray[x,y-1]<=214:
            y-=1
        if base-y>=7:
            candidates.append((x,y))
    rows=dict(candidates)
    runs=[[a,c] for a,c in spans(x for x,y in candidates) if c-a+1>=max(6,(r-l)/len(labels)*.065)]
    if len(runs)!=len(labels):
        raise ValueError(f"按底线找到 {len(runs)} 个实心区域，图中提供 {len(labels)} 个标签。检查缺柱、叠加、分面和图框。")
    points=[]
    for (a,c),label in zip(runs,labels):
        width=c-a+1
        x=(a+c)//2
        heights=[rows[z] for z in range(a+1,c)]
        y=int(median(heights))
        if y<=t+1 or sum(abs(h-y)<=2 for h in heights)<.65*len(heights):
            raise ValueError(f"{label} 顶部被裁切或不平直，不能稳定估读。")
        q=dict(series=spec.get("series") or axis["label"],category=label,pixel=[x,y],width_px=width,
               box_px=[a,y,c+1,base],fill_rgb=list(im.getpixel((a+width//4,(y+base)//2))))
        caps=cap_pixels(im,x,y,width,t,base)
        if y<anchors[0][0] or y>anchors[-1][0]:
            q["y"]={"approx":None,"unit":axis["unit"],"reason":"超出最外标注刻度，保留位置而不外推。"}
        else:
            q["y"]=read(y,1.5)
        if caps:
            q["cap_y_px"]=caps
            q["cap_estimates"]=[read(p,1.5) if anchors[0][0]<=p<=anchors[-1][0] else None for p in caps]
            q["cap_semantics"]=spec.get("error_definition","端帽候选，未核实统计定义。")
        points.append(q)
    return dict(box=box,axes={"x":{"scale":"categorical","labels":labels},"y":axis},
                calibration=fit,points=points,baseline_px=base,series=spec.get("series",axis["label"]),
                method="原图沿横轴向上取连续填充区的顶部中位数。区间根据 1.5 px 定位、刻度误差及拟合残差传播，不能代替实验误差。")

def summary(plot):
    readable=[p for p in plot["points"] if p["y"]["approx"] is not None]
    if not readable:
        return "留存柱顶位置，未做刻度以外的外推。"
    def rounded(q):
        v=q["y"]
        gap=max(abs(v["reading_interval"][1]-v["reading_interval"][0])/2,1e-14)
        places=-math.floor(math.log10(gap))
        return f"{round(v['approx'],places):g}"
    items="、".join(f"{p['category']} 约 {rounded(p)}" for p in readable)
    text=plot["axes"]["y"]["label"]+"（"+plot["axes"]["y"]["unit"]+"）"+items+"。"
    best=max(readable,key=lambda a:a["y"]["approx"])
    if len(readable)==len(plot["points"]) and len(readable)>1:
        if all(best["y"]["reading_interval"][0]>p["y"]["reading_interval"][1] for p in readable if p is not best):
            text+=f"{best['category']} 柱顶读数最高，未据此判断统计显著性。"
        else:
            text+="靠前柱的估读区间重叠，不作严格排序。"
    elif len(readable)<len(plot["points"]):
        text+="部分柱超出标注刻度，未据此作全图排序。"
    return text

