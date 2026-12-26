"""Summarize the two canvases even when the harness cannot view image bytes."""
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from pixels import LANCZOS, area, box, context, dims, distance, extent, load


def font(size):
    for name in ('DejaVuSans.ttf', 'arial.ttf'):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def visible(a):
    img = Image.fromarray(a)
    canvas = Image.new('RGB', img.size, 'white')
    canvas.paste(img, mask=img.getchannel('A'))
    return canvas


def paper(a):
    w, h = dims(a)
    corners = np.concatenate([a[0],a[-1],a[:,0],a[:,-1]])[:, :3]
    return [int(v) for v in np.median(corners, axis=0)]


def ticks(width):
    for scale in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000):
        if width <= 9 * scale:
            return scale
    return 10000


def grid(img, region, path):
    x0, y0, r, b = region
    k = min(4, 1240 / max(img.size))
    w, h = [max(1,round(z*k)) for z in img.size]
    x, y = 60, 32
    panel = Image.new('RGB',(w + x + 25,h + y + 24),'#152839')
    panel.paste(img.resize((w,h), LANCZOS),(x,y))
    d = ImageDraw.Draw(panel,'RGBA')
    for h_axis, start, end, scale in [(True,x0,r,w/(r-x0)),(False,y0,b,h/(b-y0))]:
        step = ticks(end-start)
        for n in range(start,end,step):
            offset = round((n-start)*scale)
            if h_axis:
                ax, ay = x+offset,y
                d.line((ax,ay,ax,ay+h), '#00838059')
                d.text((ax-5,7),str(n),'white',font=font(15))
            else:
                ax, ay = x,y+offset
                d.line((ax,ay,ax+w,ay),'#00838059')
                d.text((6,ay-5),str(n),'white',font=font(15))
    panel.save(path)


def bands(binary, gap=2):
    values = np.flatnonzero(binary)
    if not len(values):
        return []
    return [(int(group[0]), int(group[-1])+1)
            for group in np.split(values, np.flatnonzero(np.diff(values) > gap+1)+1)]


def pieces(layer, origin, limit=8):
    """Find whitespace-separated lines/items. Bounds are suggestions, not masks."""
    ox, oy = origin
    out = []
    gap = max(1, min(dims(layer)) // 350)
    # Do not let a thin figure frame collapse all internal whitespace bands.
    layer = layer.copy()
    rows = layer.mean(1) > .85
    cols = layer.mean(0) > .85
    if rows.mean() < .08:
        layer[rows] = False
    if cols.mean() < .08:
        layer[:,cols] = False
    for y, b in bands(layer.any(1),gap):
        for x,r in bands(layer[y:b].any(0), gap*2):
            patch = layer[y:b, x:r]
            if patch.sum() < 5:
                continue
            x0,y0,x1,y1 = extent(patch)
            out.append((int(patch.sum()), [x+x0+ox,y+y0+oy,x+x1+ox,y+y1+oy]))
    return [rect for _,rect in sorted(out, reverse=True)[:limit]]


def report(path, work, region=None, other=None, deep=False):
    a = load(path)
    size = dims(a)
    region = box(region or [0,0,*size],size)
    img = visible(a[area(region)])
    arr = np.asarray(img)
    bg = paper(arr)
    ink = distance(arr,bg) > 32
    orig = region[:2]
    file = work / ('grid-' + Path(path).stem + '.png')
    grid(img,region,file)
    print(f'{Path(path).name} {size[0]}x{size[1]} box={region} grid={file.name}; edge RGB~{bg}')
    print('Ink clusters (xyxy)',pieces(ink,orig,10))
    hsv = np.asarray(img.convert('HSV'))
    vivid = (hsv[...,1]>82)&(hsv[...,2]>60)&ink
    print('Color clusters',pieces(vivid,orig,8))
    if other:
        comp = load(other)
        if dims(comp) == size:
            diff = np.abs(comp[area(region)].astype('int16')-a[area(region)]).max(-1) > 22
            print('Differences >22 vs',Path(other).name,round(diff.mean()*100,2),'%',pieces(diff,orig))
        else:
            print('Different canvases: locate donor and base independently')
    if deep:
        print('Color groups approx. n, median RGB, xyxy (hues in degrees)')
        for low, label in [(-15,'red'),(15,'orange'),(45,'yellow'),(75,'lime'),(105,'green'),(135,'jade'),
                           (165,'cyan'),(195,'blue'),(225,'indigo'),(255,'violet'),(285,'pink'),(315,'rose')]:
            layer = vivid & ((hsv[...,0].astype('float32') * 360/255 - low) % 360 < 30)
            if layer.sum() >= 5:
                median = np.median(arr[layer],axis=0).astype('uint8')
                print(label, int(layer.sum()), '#'+bytes(median).hex(), pieces(layer,orig,6))
        w,h = img.size
        nx = min(76,w)
        ny = min(32, max(1,round(h*nx/(2*w))))
        print('Structure map: # dark, + faint, * color. Columns %.2f px from x=%d' % (w/nx,orig[0]))
        gray = np.asarray(img.convert('L').resize((nx,ny)))
        c = np.asarray(Image.fromarray(vivid.astype('uint8')*255).resize((nx,ny)))
        density = np.asarray(Image.fromarray(ink.astype('uint8')*255).resize((nx,ny)))
        for j in range(ny):
            line = ''.join('*' if u>35 else '#' if l<140 and d>55 else '+' if d>20 else ' '
                           for u,l,d in zip(c[j],gray[j],density[j]))
            print('%5d |%s|' % (orig[1]+round(j*h/ny),line))


def detail(a,b,bounds,index,target):
    x,y,r,t = bounds
    if max(target[2]-target[0],target[3]-target[1]) <= 2.6*max(r-x,t-y):
        bounds = target
    window = context(bounds,dims(a),max(16, min(100,max(r-x,t-y)//4)))
    return ('STEP %02d' % index,window,visible(a[area(window)]),visible(b[area(window)]))


def comparison(first,last,rows):
    w,h = dims(first)
    scale = min(2,870/w,690/h)
    cell = max(340, round(w*scale))
    margin,gap = 28,24
    width = cell*2 + margin*2 + gap
    panels = [('OVERVIEW',(0,0,w,h),visible(first),visible(last))] + rows
    prepared = []
    height = 24
    for n,(name,rect,left,right) in enumerate(panels):
        ratio = min(cell/left.width,(690 if n == 0 else 290)/left.height, 6 if n else 2)
        size = tuple(max(1,round(v*ratio)) for v in left.size)
        prepared.append((name,rect,left,right,size))
        height += size[1]+76
    canvas = Image.new('RGB',(width,height),'#eff4f7')
    draw = ImageDraw.Draw(canvas)
    y = 18
    for i,(tag,rect,left,right,size) in enumerate(prepared):
        for j,(img,caption) in enumerate([(left,'BASE' if i==0 else 'BEFORE'),(right,'FINAL' if i==0 else 'AFTER')]):
            x = margin + j*(cell + gap)
            color = '#243b53' if j == 0 else '#00685d'
            draw.rounded_rectangle((x,y,x+cell-1,y+36),radius=7,fill=color)
            draw.text((x+12,y+7),caption,font=font(17),fill='white')
            draw.text((x+102,y+9),tag,font=font(14),fill='#d6eeee')
            if i and cell >= 370:
                label = '%d,%d - %d,%d' % tuple(rect)
                draw.text((x+cell-162,y+9),label,font=font(13),fill='#d6eeee')
            draw.rectangle((x,y+41,x+cell-1,y+size[1]+48),'white')
            canvas.paste(img.resize(size,LANCZOS),(x+(cell-size[0])//2,y+45))
        y += size[1]+76
    return canvas
