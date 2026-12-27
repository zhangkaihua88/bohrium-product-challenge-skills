"""Sparse color readout, always tied to tick locations and original image pixels."""
import math
import re

from vision import number, fit_axis, check_box, open_image

COLORS = ("red","orange","blue","green","purple","magenta","cyan","yellow")
NUM = r"[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?"

def groups(mask):
    import numpy as np
    idx = np.flatnonzero(mask)
    return [g for g in np.split(idx, np.where(np.diff(idx)>1)[0]+1) if len(g)]

def ticks(rgb):
    """Find a dark orthogonal frame and protruding major marks; no assumed tick values."""
    import numpy as np
    dark = rgb.max(axis=2) < 110
    rows, cols = dark.sum(axis=1), dark.sum(axis=0)
    left, base = int(cols.argmax()), int(rows.argmax())
    if rows[base] < dark.shape[1]*.38 or cols[left] < dark.shape[0]*.30:
        return {}
    out={}
    for name,mask,n in (("x",dark,base), ("y",dark.T[::-1,:],dark.shape[1]-1-left)):
        runs = groups(mask[n])
        # Markers over the axis may split an otherwise continuous spine.
        major = [g for g in runs if len(g)>=10]
        longest = np.concatenate(major) if major else max(runs, key=len)
        if len(longest)<mask.shape[1]*.28:
            continue
        # Look only just outside the axis, not through the tick labels.
        strip = mask[n+3:n+7,:]
        if len(strip)<2:
            continue
        sets = groups(strip.mean(axis=0)>=.75)
        positions = [int(g[0])+int((len(g)-1)/2) for g in sets if len(g)<9
                     and longest[0]-3<=g[0]<=longest[-1]+3]
        if len(positions)>=2:
            out[name]=positions if name=="x" else positions[::-1]
    return out

def axis(spec, marks):
    # quantity (unit)|scale|values, or raw pixel:value anchors
    label,scale,part=(s.strip() for s in spec.split("|"))
    if not label:
        raise ValueError("Missing quantity")
    names=re.fullmatch(r"(.+?)\s*[(（]([^()（）]+)[)）]",label)
    unit=names[2] if names else "原图未标单位"
    items=[a.strip() for a in part.split(",")]
    if ":" in part:
        pairs=[list(map(number,a.split(":"))) for a in items]
        if any(len(a)!=2 for a in pairs):
            raise ValueError("Expected pixel:value pairs")
        method="逐刻度指定像素位置"
    else:
        if len(items)!=len(marks) or len(marks)<3:
            raise ValueError(f"刻度与像素无法逐个匹配（检测到 {marks}），请用 pixel:value 指定。")
        pairs=[[p,number(a)] for p,a in zip(marks,items)]
        method="逐个匹配框外刻线"
    return dict(label=names[1] if names else label,unit=unit,scale=scale,ticks=pairs,method=method)

def parse_caption(text):
    """Only accept explicit descriptions; avoid treating arbitrary ranges as axes."""
    colors={}
    for m in re.finditer(r"\b([a-zA-Z][\w-]*)\s*\(("+ "|".join(COLORS)+r")\)",text,re.I):
        c=m[2].lower()
        if c in colors and colors[c]!=m[1]:
            colors={}
            break
        colors[c]=m[1]
    specs={}
    pattern=(r"\blinear\s+([A-Za-z]+)\s+axis\s+("+NUM+r")\s*(?:[–—-]|to)\s*("+NUM+r")\s*([^\s,;]+)"
             r"\s+(?:by|step)\s+("+NUM+r")\s*([^\s,;.]+)")
    for m in re.finditer(pattern,text,re.I):
        label=m[1]
        a,b,step=map(number,(m[2],m[3],m[5]))
        if m[4]!=m[6] or not step or not 2<=(b-a)/step<=40 or abs(round((b-a)/step)-(b-a)/step)>1e-6:
            continue
        key="x" if label.lower() in {"x","time","distance","horizontal"} else "y" if label.lower() in {"y","vertical","signal","response","intensity","amplitude"} else None
        if key and key not in specs:
            specs[key]=label+" ("+m[4]+")|linear|"+",".join(f"{a+i*step:g}" for i in range(round((b-a)/step)+1))
        else:
            specs={}
            break
    return specs,colors

def color_mask(a, name):
    import numpy as np
    f=a.astype("float32")
    if re.fullmatch("#[a-fA-F0-9]{6}",name):
        return np.square(f-list(bytes.fromhex(name[1:]))).sum(axis=1) < 48**2
    hue={"red":0,"orange":30,"yellow":60,"green":125,"cyan":180,"blue":222,"purple":275,"magenta":315}
    if name not in hue:
        raise ValueError("Unknown color "+name)
    r,g,b=f.T
    mx=f.max(axis=1)
    delta=mx-f.min(axis=1)
    d=np.maximum(delta,1)
    h=np.where(mx==r,(g-b)/d,np.where(mx==g,2+(b-r)/d,4+(r-g)/d))*60
    radius=14 if name in ("red","orange","yellow") else 29 if name in ("green","blue") else 19
    return (delta>38)&(mx>70)&(np.abs((h-hue[name]+180)%360-180)<=radius)

def compact(value):
    v=value["approx"]
    lo,hi=value["reading_interval"]
    # Keep only precision justified by the digitization interval in prose.
    order=-math.floor(math.log10(max(abs(hi-lo)*.5,1e-12)))
    return f"{round(v,order):g}"

def describe(points,unit):
    if not points:
        return "没有可分辨的单一色带。"
    extremes=[]
    for pair in zip(points,points[1:]):
        a,b=pair
        if a["y"]["reading_interval"][1]<b["y"]["reading_interval"][0]:
            direction="升"
        elif b["y"]["reading_interval"][1]<a["y"]["reading_interval"][0]:
            direction="降"
        else:
            direction="区间重叠"
        extremes.append((direction,a,b))
    runs=[]
    for direction,a,b in extremes:
        if runs and runs[-1][0]==direction:
            runs[-1][2]=b
        else:
            runs.append([direction,a,b])
    text="；".join(f"{a['x']['tick_label']:g}→{b['x']['tick_label']:g} {a['x']['unit']} {d}（约 {compact(a['y'])}→{compact(b['y'])} {unit}）"
                  for d,a,b in runs)
    return text or f"只读到一个点，约 {compact(points[0]['y'])} {unit}，不判趋势。"

def sample(path, cap, args, marked):
    import numpy as np
    from PIL import ImageDraw
    im=open_image(path)
    frame=args.box or [0,0,*im.size]
    check_box(frame,im.size)
    crop=np.asarray(im.crop(tuple(frame)))
    origin=frame[:2]
    guessed=ticks(crop)
    raw={k:[v+origin["xy".index(k)] for v in vals] for k,vals in guessed.items()}
    specs,legend=parse_caption(cap)
    if args.legend:
        legend={k.strip().lower():v.strip() for k,v in (p.split("=",1) for p in args.legend.split(","))}
    if len(set(legend.values()))!=len(legend) or any(not name for name in legend.values()):
        raise ValueError("图例冲突，需逐系列核实颜色、线型。")
    if not legend or not (args.x or specs.get("x")) or not (args.y or specs.get("y")):
        return dict(tick_candidates_px=raw),[],["缺少已核实的图例或刻度，暂不做数值换算。"]
    axes={k:axis(getattr(args,k) or specs[k],raw.get(k,[])) for k in "xy"}
    fits={}
    for i,k in enumerate("xy"):
        fits[k]=fit_axis(axes[k],frame[i],frame[i+2])
    yrange=[round(min(t[0] for t in axes["y"]["ticks"])),round(max(t[0] for t in axes["y"]["ticks"]))]
    if yrange[0]<frame[1] or yrange[1]>=frame[3]:
        raise ValueError("刻度锚点超出图片。")
    left,top=origin
    curves=[]
    problems=[]
    d=ImageDraw.Draw(im)
    seq=0
    for color,name in legend.items():
        series=[]
        for x,xval in axes["x"]["ticks"]:
            column=round(x)
            if not left<=column<frame[2]:
                raise ValueError("横轴锚点超出图片。")
            strip=crop[yrange[0]-top:yrange[1]-top+1,column-left,:]
            spans=groups(color_mask(strip,color))
            if len(spans)!=1 or len(spans[0])>max(12,len(strip)*.11):
                problems.append(f"{name} x={xval:g} 有 {len(spans)} 个色带或覆盖过宽，保留缺口。")
                continue
            span=spans[0]
            y=yrange[0]+(int(span[0])+int(span[-1]))/2
            if span[0]==0 or span[-1]==len(strip)-1:
                problems.append(f"{name} x={xval:g} 色带与范围边界接触，可能截断。")
                continue
            radius=len(span)/2
            seq+=1
            first=int(span[0])+yrange[0]
            last=int(span[-1])+yrange[0]
            pt=dict(index=seq,pixel=[column,y],ink_y_px=[first,last],x=fits["x"][0](x,.5),y=fits["y"][0](y,radius))
            pt["x"]["tick_label"]=xval
            series.append(pt)
            d.rectangle((column-6,first-2,column+6,last+2),outline="#101010",width=1)
            d.text((column+7,first-8),str(seq),fill="black",stroke_width=2,stroke_fill="white")
        curves.append(dict(series=name,color=color,points=series,trend=describe(series,axes["y"]["unit"])
                           if len(series)==len(axes["x"]["ticks"]) else "仅列可辨点，不跨缺口推定连续趋势。"))
    if seq:
        im.save(marked)
    details=dict(axes=axes,box=frame,legend=legend,calibration={k:pair[1] for k,pair in fits.items()},
                 method="按 x 刻度在原像素列找唯一色带，以中心为近似 y；区间传播半宽、刻度定位 1 px 和最大拟合残差。不是实验误差或置信区间。",
                 series=curves,source_of_mapping="图注与指定参数" if any((args.x,args.y,args.legend)) else "图注明示区间及系列颜色",
                 coordinate_system="原图左上角 (0,0)，右、下为正",marked_image=marked.name if seq else None)
    return details,curves,problems

