"""Review overlays and optional readings sampled from a specified legend, in native pixels."""
import math
from vision import check_box, measure, fit_axis
from PIL import Image, ImageDraw, ImageFont

def overlay(im, regions, plots, path):
    w,h=im.size
    pad=43
    page=Image.new("RGB",(w+pad+8,h+pad+9),"#eff4f9")
    page.paste(im,(pad,pad))
    d=ImageDraw.Draw(page)
    try:
        font=ImageFont.truetype("DejaVuSans.ttf",13)
    except OSError:
        font=ImageFont.load_default()
    step=next((v for v in (25,50,100,200,500,1000) if v*12>=max(w,h)),2000)
    for i in range(0,w,step):
        d.line((pad+i,34,pad+i,42),fill="#5b738e")
        d.text((pad+i,22),str(i),fill="#1e3959",font=font,anchor="mm")
    for j in range(0,h,step):
        d.line((35,pad+j,42,pad+j),fill="#5b738e")
        d.text((29,pad+j),str(j),fill="#1e3959",font=font,anchor="rm")
    d.text((7,13),"px",fill="#1e3959",font=font)
    for number,region in enumerate(regions,1):
        x,y,r,b=(v+pad for v in region["box"])
        color=("#00665e","#813ac8","#b34806","#184c9a")[(number-1)%4]
        d.rectangle((x,y,r-1,b-1),outline=color,width=2)
        bx,by=x+2,y-21
        d.rounded_rectangle((bx,by,bx+25,by+20),4,fill=color)
        d.text((bx+12,by+10),str(number),font=font,fill="white",anchor="mm")
    seq=0
    occupied=[]
    for plot in plots:
        for point in plot["points"]:
            x,y=(round(p)+pad for p in point["pixel"])
            occupied.append((x-5,y-5,x+5,y+5))
    for plot in plots:
        for point in plot["points"]:
            seq+=1
            x,y=(round(p)+pad for p in point["pixel"])
            point["mark"]=f"P{seq}"
            d.ellipse((x-4,y-4,x+4,y+4),outline="white",width=2)
            d.ellipse((x-5,y-5,x+5,y+5),outline="#15294e")
            for dx,dy in [(9,-18),(9,6),(-37,-18),(-37,6),(7,-33),(-36,19)]:
                xx,yy=x+dx,y+dy
                r,b=xx+30,yy+16
                if xx<pad or yy<pad or r>pad+w or b>pad+h or any(not (r<l or xx>a or b<t or yy>u) for l,t,a,u in occupied):
                    continue
                occupied.append((xx,yy,r,b))
                d.text((xx,yy),point["mark"],font=font,fill="#15294e",stroke_width=2,stroke_fill="white")
                break
            else:
                point["label_omitted"]="密集标记仅绘位置圈，坐标见本条 pixel。"
    page.save(path)

def sample(im,spec):
    """Read at a few x columns. No crossing interpolation, unresolved stripes stay explicit."""
    box=spec["box"]
    check_box(box, im.size)
    left,top,right,bottom=box
    calibrated=dict(spec)
    mapping=calibrated.pop("series")
    xcols=calibrated.pop("columns",[])
    if not mapping or not xcols:
        raise ValueError("Provide legend entries and x pixel columns")
    misses=[]
    points=[]
    legend=[]
    for series in mapping:
        name=series["name"]
        xref,yref=series["swatch"]
        if not (0<=xref<im.width and 0<=yref<im.height):
            raise ValueError("Legend coordinate outside image")
        color=im.getpixel((xref,yref))
        if max(color)-min(color)<30:
            raise ValueError("Swatch lacks a distinct hue. Use manual marks for grey or same-color traces.")
        if "y2" in spec["axes"] and "axis" not in series:
            raise ValueError("Specify y/y2 per series on dual axes")
        axis=series.get("axis","y")
        if axis not in ("y","y2"):
            raise ValueError("Unknown ordinate")
        rgb=dict(name=name,swatch=[xref,yref],rgb=list(color),axis=axis)
        if any(math.dist(color,item["rgb"])<35 for item in legend):
            raise ValueError("Legend colors too close. Inspect labels and mark by hand.")
        legend.append(rgb)
    for entry in legend:
        label=entry["name"]
        rgb=entry["rgb"]
        axis=entry["axis"]
        yrange=sorted(pair[0] for pair in spec["axes"][axis]["ticks"])
        for x in xcols:
            if type(x)!=int or not left<=x<right:
                raise ValueError("Invalid sampling column")
            bands=[]
            for y in range(top,bottom):
                value=im.getpixel((x,y))
                dist=math.dist(value,rgb)
                if dist>spec.get("rgb_radius",55) or any(math.dist(value,e["rgb"])<=dist+8 for e in legend if e is not entry):
                    continue
                if not bands or y>bands[-1][1]+1:
                    bands.append([y,y])
                else:
                    bands[-1][1]=y
            ok=len(bands)==1 and bands[0][1]-bands[0][0]+1<=max(10, (bottom-top)*.10)
            if not ok or not (yrange[0]<=bands[0][0]<=bands[0][1]<=yrange[-1]):
                misses.append({"series":label,"x_px":x,"bands_px":bands[:6],"reason":"无唯一且在标定内的窄色带，可能重合、截断或有标注。"})
                continue
            a,b=bands[0]
            points.append(dict(series=label,axis=axis,pixel=[x,(a+b)/2],radius_px=(b-a+1)/2,
                               ink_y_px=[a,b],pixel_rgb=list(im.getpixel((x,(a+b)//2)))))
    if not points:
        raise ValueError("No reliable color samples. Inspect panel, swatch and tick bounds.")
    result=measure({**calibrated,"points":points},im.size)
    result.update(legend=legend,unread=misses,method="原图列内按图例色样匹配单一色带，取中心。y 区间传播半宽、刻度误差和拟合残差，x 仅取半像素与刻度误差；均为估读。")
    rx,_=fit_axis(spec["axes"]["x"],left,right)
    for p in result["points"]:
        p["x"]=rx(p["pixel"][0],.5)
    return result

