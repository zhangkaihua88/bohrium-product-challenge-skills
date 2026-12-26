"""Local selections on original pixel grids. All boxes are half-open XYXY."""
from collections import deque
import hashlib
from pathlib import Path

import numpy as np
from PIL import Image, ImageColor, ImageDraw

LANCZOS = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with Path(path).open('rb') as f:
        h = hashlib.sha256()
        for part in iter(lambda: f.read(1024 * 1024), b''):
            h.update(part)
        return h.hexdigest()


def load(path):
    with Image.open(path) as im:
        check(im.mode in ('L', 'LA', 'P', 'RGB', 'RGBA', '1') and getattr(im, 'n_frames', 1) == 1,
              f'{Path(path).name}: require a single 8-bit image, found {im.mode}')
        check(im.getexif().get(274, 1) == 1, 'rotated EXIF: establish one coordinate system before editing')
        if im.format == 'PNG':
            with open(path, 'rb') as f:
                check(f.read(25)[24] <= 8, '16-bit PNG: avoid silent loss')
        return np.array(im.convert('RGBA'))


def dims(a):
    return a.shape[1], a.shape[0]


def box(values, size):
    check(isinstance(values, (tuple, list)) and len(values) == 4 and all(type(v) == int for v in values),
          'box = [x0,y0,x1,y1] integer pixels')
    x, y, r, b = values
    check(0 <= x < r <= size[0] and 0 <= y < b <= size[1], f'bad box {values} in {size}')
    return x, y, r, b


def area(rect):
    x, y, r, b = rect
    return np.s_[y:b, x:r]


def extent(binary):
    rows = np.flatnonzero(binary.any(1))
    cols = np.flatnonzero(binary.any(0))
    check(len(rows) > 0, 'empty mask or no actual change')
    return [int(cols[0]), int(rows[0]), int(cols[-1] + 1), int(rows[-1] + 1)]


def rgb(code):
    if isinstance(code, str):
        return np.array(ImageColor.getrgb(code)[:3], dtype='int16')
    check(isinstance(code, (list, tuple)) and len(code) == 3 and
          all(type(x) == int and 0 <= x <= 255 for x in code), 'use #RRGGBB or three integers')
    return np.array(code, dtype='int16')


def distance(img, color):
    return np.abs(img[..., :3].astype('int16') - rgb(color)).max(-1)


def island(valid, at, rect):
    x, y = at
    x, y = x - rect[0], y - rect[1]
    h, w = valid.shape
    check(0 <= x < w and 0 <= y < h and valid[y, x], 'seed outside selected pixels')
    out = np.zeros_like(valid)
    todo = deque([(x, y)])
    while todo:
        i, j = todo.pop()
        if out[j, i]:
            continue
        l = i
        while l and valid[j, l - 1]:
            l -= 1
        r = i + 1
        while r < w and valid[j, r]:
            r += 1
        out[j, l:r] = True
        for k in (j - 1, j + 1):
            if 0 <= k < h:
                run = valid[k, l:r] & ~out[k, l:r]
                todo.extend((l + int(u), k) for u in np.flatnonzero(run & ~np.r_[False, run[:-1]]))
    return out


def read_mask(file, size, rect=None):
    with Image.open(file) as im:
        check(im.mode in ('1', 'L', 'P', 'RGB', 'RGBA', 'LA'), 'use a black/white or gray mask')
        if rect and im.size == size:
            im = im.crop(rect)
        target = (rect[2] - rect[0], rect[3] - rect[1]) if rect else size
        check(im.size == target, f'mask size {im.size} differs from {target}')
        rgba = np.asarray(im.convert('RGBA'))
        if np.all(rgba[..., :3] == rgba[0, 0, :3]) and rgba[..., 3].min() < rgba[..., 3].max():
            return rgba[..., 3].copy()
        check(np.all(rgba[..., :3] == rgba[..., :1]), 'use a grayscale mask or uniform RGB with variable alpha')
        return np.rint(rgba[..., 0].astype('float32') * rgba[..., 3] / 255).astype('uint8')


def locks(items, size, resolve):
    stops = np.zeros(size[::-1], dtype=bool)
    check(isinstance(items, list), 'protect must be a list of boxes or white lock masks')
    for part in items:
        if isinstance(part, str):
            stops |= read_mask(resolve(part), size) > 0
        else:
            stops[area(box(part, size))] = True
    return stops


def selection(a, s, rect, locked, resolve):
    patch = a[area(rect)]
    alpha = np.full(patch.shape[:2], 255, dtype='uint8')
    if 'mask' in s:
        alpha = read_mask(resolve(s['mask']), dims(a), rect)
    if 'poly' in s:
        check(len(s['poly']) >= 3, 'polygon requires >=3 vertices')
        path = [(x - rect[0], y - rect[1]) for x, y in s['poly']]
        m = Image.new('1', dims(patch))
        ImageDraw.Draw(m).polygon(path, fill=1)
        alpha[~np.array(m)] = 0
    if 'from' in s:
        tol = s.get('tol', 0)
        check(0 <= tol <= 255, 'tol out of range')
        alpha[(distance(patch, s['from']) > tol) | (patch[..., 3] == 0)] = 0
    if 'hue' in s:
        lo, hi = s['hue']
        hsv = np.array(Image.fromarray(patch).convert('RGB').convert('HSV'))
        h = hsv[..., 0].astype('float32') * 360 / 255
        ok = (h >= lo) & (h <= hi) if lo <= hi else (h >= lo) | (h <= hi)
        alpha[~ok | (hsv[..., 1] < s.get('sat', 48)) | (patch[..., 3] == 0)] = 0
    alpha[locked[area(rect)]] = 0
    if 'seed' in s:
        check(any(k in s for k in ('from', 'hue', 'mask')), 'use seed with from/hue/mask')
        alpha[~island(alpha > 0, s['seed'], rect)] = 0
    check(alpha.any(), f"{s['id']}: no eligible pixels after protection")
    if s.get('feather', 0):
        radius = s['feather']
        check(type(radius) == int and 1 <= radius <= 32, 'feather = integer 1..32')
        # Ramp entirely inside, never expand a protected boundary.
        depth = np.zeros_like(alpha, dtype='float32')
        core = alpha > 0
        for _ in range(radius + 1):
            depth += core
            m = np.pad(core, 1)
            core &= m[:-2, 1:-1] & m[2:, 1:-1] & m[1:-1, :-2] & m[1:-1, 2:]
        alpha = np.rint(alpha * (depth / (radius + 1))).astype('uint8')
    return alpha


def context(rect, size, pad):
    check(type(pad) == int and pad >= 0, 'pad must be a nonnegative integer')
    x, y, r, b = rect
    return max(0, x-pad), max(0, y-pad), min(size[0], r+pad), min(size[1], b+pad)


def prepare(a, s, rect, alpha, work):
    frame = context(rect, dims(a), s.get('pad', 64))
    local = a[area(frame)]
    m = np.zeros(local.shape[:2], dtype='uint8')
    x, y = frame[:2]
    m[rect[1]-y:rect[3]-y, rect[0]-x:rect[2]-x] = alpha
    Image.fromarray(local).save(work / 'context.png')
    Image.fromarray(m).save(work / 'editable.png')
    print('Prepared context.png + editable.png (white = edit). size', dims(local), 'source box', frame,
          'return same grid, exact anchors. Parent', s.get('parent', 'previous'), 'step', s['id'])


def transplant(src, s, rect, whole, part, alpha):
    size = dims(part)
    if s['op'] == 'model':
        frame = context(rect, dims(whole), s.get('pad', 64))
        if dims(src) == dims(whole):
            patch = src[area(rect)].copy()
        elif dims(src) == (frame[2]-frame[0], frame[3]-frame[1]):
            x, y = frame[:2]
            patch = src[rect[1]-y:rect[3]-y,rect[0]-x:rect[2]-x].copy()
        else:
            check(dims(src) == size, 'model grid mismatch. Register to parent first, no full-image scaling')
            patch = src.copy()
        if not s.get('replace_alpha'):
            patch[..., 3] = part[..., 3]
        return patch
    crop = s.get('crop')
    if crop is None and dims(src) == dims(whole):
        crop = rect
    if crop is not None:
        src = src[area(box(crop, dims(src)))]
    if dims(src) != size:
        check(s.get('resize') == 'fit', f'crop {dims(src)} != destination {size}. Check crop or specify resize=fit')
        check(abs(dims(src)[0] * size[1] / (dims(src)[1] * size[0]) - 1) < .02,
              'different aspect ratios: choose a matching box, avoid distortion')
        src = np.array(Image.fromarray(src).resize(size, LANCZOS))
    if s.get('over'):
        return np.array(Image.alpha_composite(Image.fromarray(part), Image.fromarray(src)))
    if s['op'] == 'legend':
        # Symbols on locally flat paper; copy new strokes and erase only old ones.
        paper = s['paper']
        source_paper = s.get('source_paper', paper)
        limit = s.get('noise', 6)
        check(0 <= limit < 256, 'invalid noise')
        old = distance(part, paper) > limit
        ink = (distance(src, source_paper) > limit) & (src[..., 3] > 0)
        check(ink.any(), 'empty source legend')
        for img, bg in [(part,paper),(src,source_paper)]:
            check((distance(img, bg) <= limit).mean() >= .15,
                  'nonuniform or wrong paper. Use copy with an explicit mask')
        alpha[~(old | ink)] = 0
        fill = src.copy()
        fill[~ink, :3] = rgb(paper)
        fill[..., 3] = part[..., 3]
        if (rgb(source_paper) != rgb(paper)).any():
            # Correct residual antialias fringe against the new paper.
            weight = np.clip(1 - distance(src, source_paper) / 100, 0, 1)
            shift = weight[..., None] * (rgb(paper) - rgb(source_paper))
            fill[ink, :3] = np.clip(np.rint(src[ink, :3] + shift[ink]), 0, 255)
        return fill
    return src


def symbol(part, s):
    # A clean schematic marker on known flat substrate, supersampled edge.
    w, h = dims(part)
    shape = s['shape']
    m = Image.new('L', (w*4, h*4))
    d = ImageDraw.Draw(m)
    bounds = (0, 0, w*4-1, h*4-1)
    if shape == 'ellipse':
        d.ellipse(bounds, 255)
    elif shape == 'roundrect':
        d.rounded_rectangle(bounds, 4*s.get('radius', min(w,h)//5), 255)
    elif shape == 'diamond':
        d.polygon([(0,h*2), (w*2,0), (4*w-1,2*h), (w*2,h*4-1)],255)
    else:
        raise ValueError('shape = ellipse/roundrect/diamond')
    m = np.array(m.resize((w,h),LANCZOS),dtype='float32')[:,:,None] / 255
    new = part.copy()
    new[..., :3] = np.rint(m*rgb(s['to']) + (1-m)*rgb(s['paper']))
    return new


def change(a, s, rect, alpha, resolve):
    op = s['op']
    part = a[area(rect)]
    proposal = part.copy()
    if op in ('copy', 'legend', 'model'):
        check(op != 'legend' or not s.get('over'), 'use copy + over for transparent layers')
        proposal = transplant(load(resolve(s['src'])), s, rect, a, part, alpha)
    elif op == 'symbol':
        proposal = symbol(part, s)
    elif op in ('color', 'tint'):
        check(any(k in s for k in ('mask', 'poly', 'from', 'hue')) or s.get('solid') is True,
              'specify from/hue/mask/poly or explicitly set solid=true for a flat rectangular target')
        target = rgb(s['to'])
        if op == 'color':
            proposal[..., :3] = target
        else:
            # Signed luminance detail about the selected midtone keeps highlights and shadows.
            weight = np.array([.2126,.7152,.0722], dtype='float32')
            Y = part[..., :3].astype('float32') @ weight
            mid = float(np.median(Y[alpha > 0]))
            delta = (Y - mid) * s.get('contrast', 1)
            color = target + delta[..., None]
            proposal[..., :3] = np.rint(color.clip(0,255))
    else:
        raise ValueError('op = color/tint/copy/legend/model/symbol')
    result = a.copy()
    if np.all((alpha == 255) | (alpha == 0)):
        np.copyto(result[area(rect)], proposal, where=(alpha > 0)[..., None])
    else:
        result[area(rect)] = np.array(Image.composite(Image.fromarray(proposal),Image.fromarray(part),Image.fromarray(alpha)))
    return result


def delta(a,b):
    check(a.shape == b.shape, 'dimensions changed')
    m = np.any(a != b, axis=2)
    check(m.any(), 'no changed pixels. Check source, target and mask')
    check(np.any(((a[...,3] > 0) | (b[...,3] > 0)) & m), 'only invisible pixels changed')
    return m
