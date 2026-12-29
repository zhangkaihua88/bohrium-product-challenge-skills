"""Local contour evidence for one filled marker. Never alter connectivity or count."""
from collections import Counter
from math import dist
import re
from PIL import Image, ImageFilter

NODE=r"(?:端点|端口|端子|节点|标记点|接点|接线柱|(?<![A-Za-z])(?:terminal|endpoint|marker|node|port)(?![A-Za-z]))"
FORM=r"(?:正方形|长方形|矩形|椭圆形?|圆形|圆点状|方形|方块|圆状|方状|square|rectangular|circular|round|elliptical)"
SHAPE={"circle":"近圆形","square":"近正方形","rectangle":"矩形","ellipse":"椭圆形"}
def _unknown(reason):
    return {"shape":"undetermined","reason":reason}

def _components(mask):
    """Sever thin same-color leads to locate marker cores, but score the original ink."""
    opened=mask.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.MaxFilter(5))
    w,h=opened.size
    todo={(i%w,i//w) for i,b in enumerate(opened.tobytes()) if b}
    while todo:
        component=[todo.pop()]
        for x,y in component:
            for nxt in ((x+1,y),(x,y+1),(x-1,y),(x,y-1)):
                if nxt in todo:
                    todo.remove(nxt)
                    component.append(nxt)
        if len(component)>=40:
            xs,ys=zip(*component)
            yield min(xs),min(ys),max(xs)+1,max(ys)+1

def measure_outline(im,box):
    """Measure a local RGB region in ORIGINAL pixels, not its drawn annotation."""
    x0,y0,x1,y1=box
    if min(x1-x0,y1-y0)<8 or max(x1-x0,y1-y0)>240:
        return _unknown("请给单个实心标记的近景，过小或整幅大图不作判形。")
    ox,oy=max(0,x0-6),max(0,y0-6)
    patch=im.crop((ox,oy,min(im.width,x1+6),min(im.height,y1+6))).convert("RGB")
    w,h=patch.size
    data=list(zip(*[band.tobytes() for band in patch.split()]))
    edge=data[:w]+data[-w:]+data[::w]+data[w-1::w]
    background=Counter(edge).most_common(1)[0][0]
    colors=[]
    found=[]
    for color,n in Counter(data).most_common(10):
        if n<32 or dist(color,background)<55 or any(dist(color,c)<38 for c in colors):
            continue
        colors.append(color)
        binary=bytes(255 if dist(rgb,color)<=32 else 0 for rgb in data)
        mask=Image.frombytes("L",(w,h),binary)
        for l,t,r,b in _components(mask):
            a,d=r-l,b-t
            if min(a,d)<8 or max(a,d)/min(a,d)>4 or l<1 or t<1 or r>=w or b>=h:
                continue
            box2=[l+ox,t+oy,r+ox,b+oy]
            if not (x0<=l+ox and y0<=t+oy and x1>=r+ox and y1>=b+oy):
                continue
            # Insist on a filled core. Text strokes, rings and partial cut-outs are not dots.
            core=mask.crop((l+a//3,t+d//3,r-a//3,b-d//3))
            if core.tobytes().count(255)<.94*core.width*core.height:
                continue
            area=union=overlap=0
            for y in range(t,b):
                for x in range(l,r):
                    ink=bool(binary[y*w+x])
                    oval=((2*(x-l)+1-a)/a)**2+((2*(y-t)+1-d)/d)**2 <= 1
                    area+=int(ink)
                    overlap+=int(ink and oval)
                    union+=int(ink or oval)
            fill=area/(a*d)
            agreement=overlap/union
            ratio=max(a,d)/min(a,d)
            shape="undetermined"
            if fill>=.982 and fill-agreement>.115:
                if ratio<=1.08:shape="square"
                elif ratio>=1.19:shape="rectangle"
            elif .68<=fill<=.86 and agreement>=.90 and agreement-fill>.09:
                if ratio<=1.08:shape="circle"
                elif ratio>=1.19:shape="ellipse"
            item={"shape":shape,"box_px":box2,"rgb":list(color),"fill":round(fill,4),
                  "ellipse_iou":round(agreement,4),"ink_px":area,
                  "method":"5 px 开运算定位主体，原像素比较矩形填充率和椭圆交并比。"}
            if shape=="undetermined":
                item["reason"]="轮廓不明显、比例接近分界或有其他线条干扰。"
            found.append(item)
    if len(found)!=1:
        return _unknown("区域中未找到唯一完整的实心标记。")
    return found[0]

def inspect_region(im,region):
    name=region["label"]
    text=region["visible"]
    if not re.search(NODE,name,re.I) and not re.search(FORM+r"(?:的|外|实心|\s)*"+NODE,text,re.I):
        return
    result=measure_outline(im,region["box"])
    region["contour"]=result
    # Strip only an adjective immediately tied to the node, never a route, count or component.
    prefix=FORM+r"(?:的)?\s*(?=(?:外|实心|\s)*"+NODE+r")"
    suffix=r"("+NODE+r")(?:的轮廓)?(?:呈|为|是|\s+is\s+)\s*"+FORM
    def neutral(s):
        return re.sub(suffix,r"\1",re.sub(prefix,"",s,flags=re.I),flags=re.I)
    region["label"]=neutral(name)
    note=("原像素轮廓为"+SHAPE[result["shape"]] if result["shape"] in SHAPE else
          "局部轮廓无法可靠判定，不从包围框推断形状")
    region["visible"]=neutral(text).rstrip("。 ")+ "。"+note+"。"

