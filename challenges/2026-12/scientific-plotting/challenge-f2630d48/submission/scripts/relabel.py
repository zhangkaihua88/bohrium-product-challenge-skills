"""Compose measured Unicode labels on an unchanged source canvas.

The plan is a local intermediate. Case-specific mappings and result.json stay
with the calling agent. Rectangles use half-open source pixel coordinates.
"""

import argparse
from dataclasses import dataclass
from functools import lru_cache, reduce
import hashlib
import io
import json
from pathlib import Path
import sys
import unicodedata

from fontTools.ttLib import TTFont
from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFont


OPEN_PUNCT = "（〔［｛《〈「『【〖‘“([{"
CLOSE_PUNCT = "，。、；：！？）〕］｝》〉」』】〗’”％,.!?;:%)]}"


def rect(values, bounds, title):
    if (not isinstance(values, list) or len(values) != 4
            or any(type(value) is not int for value in values)):
        raise ValueError(f"{title}: expected four integer coordinates")
    box = tuple(values)
    if box[0] >= box[2] or box[1] >= box[3] or not contains(bounds, box):
        raise ValueError(f"{title}: empty or outside source canvas {box}")
    return box


def contains(outer, inner):
    return (outer[0] <= inner[0] < inner[2] <= outer[2]
            and outer[1] <= inner[1] < inner[3] <= outer[3])


def intersects(a, b):
    return (a[0] < b[2] and b[0] < a[2] and
            a[1] < b[3] and b[1] < a[3])


def size_of(box):
    return box[2] - box[0], box[3] - box[1]


def paint(draw, box, value):
    draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=value)


def difference(a, b):
    return reduce(ImageChops.lighter, ImageChops.difference(a, b).split())


def count_nonzero(image):
    return image.width * image.height - image.histogram()[0]


def read_image(path):
    with Image.open(path) as image:
        if getattr(image, "n_frames", 1) != 1:
            raise ValueError(f"{path.name}: expected a single image")
        return image.convert("RGBA"), image.info.copy()


def cleanup(original, box, spec, directory):
    kind = spec.get("kind")
    if kind == "solid":
        x0, y0, x1, y1 = box
        strips = (
            (x0, y0 - 1, x1, y0), (x0, y1, x1, y1 + 1),
            (x0 - 1, y0, x0, y1), (x1, y0, x1 + 1, y1),
        )
        canvas = (0, 0, *original.size)
        colors = set()
        for strip in strips:
            if contains(canvas, strip):
                found = original.crop(strip).getcolors(2)
                if not found or len(found) != 1:
                    raise ValueError("the old-text collar contains nonuniform background")
                colors.add(found[0][1])
        if len(colors) != 1:
            raise ValueError("cannot establish one background color from the old-text collar")
        return Image.new("RGBA", size_of(box), colors.pop()), {"kind": kind}
    if kind == "patch":
        context = rect(spec.get("context_box"), (0, 0, *original.size), "patch context_box")
        region = (box[0] - context[0], box[1] - context[1],
                  box[2] - context[0], box[3] - context[1])
        if not contains(context, box) or any(
            margin < 2 for margin in (region[0], region[1],
                                      context[2] - box[2], context[3] - box[3])
        ):
            raise ValueError("the patch must contain the removal box and a 2-pixel context collar")
        path = directory / spec["path"]
        patch, _ = read_image(path)
        if patch.size != size_of(context):
            raise ValueError(f"patch dimensions {patch.size} differ from {size_of(context)}")
        drift = difference(original.crop(context), patch)
        paint(ImageDraw.Draw(drift), region, 0)
        max_error = drift.getextrema()[1]
        limit = spec.get("context_tolerance", 0)
        if type(limit) is not int or not 0 <= limit <= 24:
            raise ValueError("context_tolerance must be an integer from 0 to 24")
        if max_error > limit:
            raise ValueError(f"patch context drift {max_error} exceeds tolerance {limit}")
        return patch.crop(region), {
            "kind": kind, "path": spec["path"], "context_max_channel_error": max_error,
            "patch_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    raise ValueError("old_box requires solid or patch background restoration")


class Fonts:
    def __init__(self, directory, specs):
        self.files = {
            key: (directory / spec["path"], spec.get("index", 0))
            for key, spec in specs.items()
        }

    @lru_cache(maxsize=32)
    def cmap(self, key):
        path, index = self.files[key]
        with TTFont(path, fontNumber=index, lazy=True) as font:
            return frozenset(code for code, glyph in (font.getBestCmap() or {}).items()
                             if glyph != ".notdef")

    @lru_cache(maxsize=256)
    def get(self, key, size):
        path, index = self.files[key]
        try:
            return ImageFont.truetype(str(path), size=size, index=index)
        except OSError:
            return ImageFont.truetype(io.BytesIO(path.read_bytes()), size=size, index=index)

    def match(self, names, text):
        required = {ord(ch) for ch in text if ch != "\n"}
        for name in names:
            if required <= self.cmap(name):
                return name
        closest = min((required - self.cmap(name) for name in names),
                      key=len, default=required)
        missing = ", ".join(f"U+{code:04X}" for code in sorted(closest))
        raise ValueError(f"no selected font covers a complete text row; missing {missing}")


def ideograph(ch):
    return unicodedata.east_asian_width(ch) in "WF" and unicodedata.category(ch) == "Lo"


def break_positions(text, protected):
    forbidden = set()
    for phrase in protected:
        if not phrase:
            continue
        start = text.find(phrase)
        while start >= 0:
            forbidden.update(range(start + 1, start + len(phrase)))
            start = text.find(phrase, start + 1)
    positions = []
    for index in range(1, len(text)):
        a, b = text[index - 1], text[index]
        if (index not in forbidden and a not in OPEN_PUNCT and b not in CLOSE_PUNCT
                and not b.isspace() and not unicodedata.combining(b)
                and (a in " \t" or ideograph(a) or ideograph(b))):
            positions.append(index)
    return [*positions, len(text)]


def wrap(text, positions, font, width, line_limit):
    """Split at approved positions. Concatenating returned spans is lossless."""
    lines = []
    start = 0
    while start < len(text) and len(lines) < line_limit:
        fits = []
        for end in positions:
            if end <= start or not text[start:end].strip():
                continue
            left, _, right, _ = font.getbbox(text[start:end].rstrip(" \t"), anchor="ls")
            if right - left <= width:
                fits.append(end)
        if not fits:
            return None
        end = fits[-1]
        lines.append(text[start:end])
        start = end
    return lines if start == len(text) else None


@dataclass
class Choice:
    slot: tuple
    box: tuple
    font_size: int
    text: list
    stamps: list
    align: str
    angle: int
    gap: int
    width: int
    height: int


def propose(label, slots, fonts, protected):
    text = label["text"]
    if isinstance(text, str):
        text = text.split("\n")
    if not isinstance(text, list) or not text or any(
        not isinstance(line, str) or not line.strip() or "\n" in line or "\r" in line
        for line in text
    ):
        raise ValueError("text must contain nonempty, exact rows")
    names = label["fonts"]
    if not isinstance(names, list) or not names:
        raise ValueError("fonts must give font keys in preference order")
    tokens = label.get("no_break", [])
    if not isinstance(tokens, list) or any(not isinstance(s, str) for s in tokens):
        raise ValueError("no_break must be a list of literal strings")
    source_rows = [(row, fonts.match(names, row), break_positions(row, tokens)) for row in text]
    high = label["size_px"]
    low = label.get("min_size_px", high)
    angle = label.get("rotation_deg", 0)
    padding = label.get("padding_px", 3)
    max_lines = label.get("max_lines", max(len(text), 5))
    align, valign = label.get("align", "center"), label.get("valign", "center")
    if any(type(number) is not int for number in (high, low, padding, max_lines)):
        raise ValueError("size, padding and line limits require integers")
    if not (1 <= low <= high and padding >= 0 and max_lines >= len(text)):
        raise ValueError("invalid size, padding or line limits")
    if angle not in (0, 90, -90) or align not in ("left", "center", "right") or valign not in (
            "top", "center", "bottom"):
        raise ValueError("unsupported rotation or alignment")
    choices = []
    for font_size in range(high, low - 1, -1):
        gap = label.get("line_gap_px", max(2, round(font_size * 0.23)))
        if type(gap) is not int or gap < 0:
            raise ValueError("line_gap_px must be a nonnegative integer")
        active_fonts = {font_name: fonts.get(font_name, font_size)
                        for _, font_name, _ in source_rows}
        for slot in slots:
            slot_w, slot_h = size_of(slot)
            limit_w, limit_h = (slot_h, slot_w) if angle else (slot_w, slot_h)
            stamps = []
            for index, (row, font_name, positions) in enumerate(source_rows):
                font = active_fonts[font_name]
                lines = wrap(row, positions, font, limit_w - 2 * padding, max_lines - len(stamps))
                if lines is None:
                    stamps = []
                    break
                stamps.extend((index, line, font_name, font.getbbox(line.rstrip(" \t"), anchor="ls"))
                              for line in lines)
            if not stamps:
                continue
            width = max(box[2] - box[0] for _, _, _, box in stamps)
            height = sum(box[3] - box[1] for _, _, _, box in stamps) + gap * (len(stamps) - 1)
            if width <= 0 or height <= 0 or height + 2 * padding > limit_h:
                continue
            w, h = (height, width) if angle else (width, height)
            slack_w, slack_h = slot_w - w - 2 * padding, slot_h - h - 2 * padding
            x = slot[0] + padding + {"left": 0, "center": slack_w // 2, "right": slack_w}[align]
            y = slot[1] + padding + {"top": 0, "center": slack_h // 2, "bottom": slack_h}[valign]
            box = (x, y, x + w, y + h)
            if contains(slot, box) and not any(intersects(box, block) for block in protected):
                choices.append(Choice(slot, box, font_size, text, stamps, align, angle, gap,
                                      width, height))
    return choices


def place(choices, groups):
    order = sorted(choices, key=lambda key: len(choices[key]))
    selected = {}
    group_sizes = {}
    attempts = 0

    def search(index):
        nonlocal attempts
        if index == len(order):
            return True
        key = order[index]
        group = groups[key]
        for choice in choices[key]:
            attempts += 1
            if attempts > 50000:
                raise ValueError("layout search limit reached; narrow or extend approved slots")
            if group in group_sizes and choice.font_size != group_sizes[group]:
                continue
            if any(intersects(choice.box, old.box) for old in selected.values()):
                continue
            new_group = group is not None and group not in group_sizes
            if new_group:
                group_sizes[group] = choice.font_size
            selected[key] = choice
            if search(index + 1):
                return True
            selected.pop(key)
            if new_group:
                group_sizes.pop(group)
        return False

    if not search(0):
        raise ValueError("labels do not fit together with the allowed slots and group font sizes")
    return selected


def draw_label(page, color, choice, fonts):
    overlay = Image.new("RGBA", (choice.width, choice.height))
    draw = ImageDraw.Draw(overlay)
    rows = []
    y = 0
    for index, line, font_name, box in choice.stamps:
        font = fonts.get(font_name, choice.font_size)
        extra = choice.width - (box[2] - box[0])
        x = {"left": 0, "center": extra // 2, "right": extra}[choice.align]
        visible_line = line.rstrip(" \t")
        draw.text((x - box[0], y - box[1]), visible_line, anchor="ls", fill=color, font=font)
        rows.append({"source_row": index, "text": line, "display_text": visible_line,
                     "font": list(font.getname())})
        y += box[3] - box[1] + choice.gap
    if choice.angle:
        overlay = overlay.transpose(Image.Transpose.ROTATE_90 if choice.angle == 90
                                    else Image.Transpose.ROTATE_270)
    ink = overlay.getchannel("A").getbbox()
    if ink is None:
        raise ValueError("text produced no visible ink")
    x, y, _, _ = choice.box
    before = page.crop(choice.box)
    page.alpha_composite(overlay, (x, y))
    visible = count_nonzero(difference(before, page.crop(choice.box)))
    if not visible:
        raise ValueError("label is indistinguishable from its restored background")
    return rows, [x + ink[0], y + ink[1], x + ink[2], y + ink[3]], visible


def render(plan, directory):
    source = directory / plan["source"]
    original, info = read_image(source)
    canvas = (0, 0, *original.size)
    protected = [rect(value, canvas, "protect") for value in plan.get("protect", [])]
    fonts = Fonts(directory, plan["fonts"])
    updated = original.copy()
    locations, choices, groups, removals = {}, {}, {}, {}
    allowed = Image.new("L", original.size)
    mask = ImageDraw.Draw(allowed)
    for label in plan["labels"]:
        key = label["id"]
        if not isinstance(key, str) or not key or key in locations:
            raise ValueError(f"expected unique nonempty label id, got {key!r}")
        locations[key] = label
        groups[key] = label.get("group")
        try:
            slots = [rect(value, canvas, "slots") for value in label["slots"]]
            choices[key] = propose(label, slots, fonts, protected)
            if not choices[key]:
                raise ValueError("text cannot fit any approved slot at the required size")
            if "old_box" in label:
                old = rect(label["old_box"], canvas, "old_box")
                if any(intersects(old, block) for block in protected):
                    raise ValueError("old label removal intersects a protected region")
                if any(intersects(old, prior[0]) for prior in removals.values()):
                    raise ValueError("old label removal rectangles overlap")
                patch, record = cleanup(original, old, label["background"], directory)
                updated.paste(patch, old[:2])
                removals[key] = (old, record)
                paint(mask, old, 255)
        except (KeyError, TypeError, ValueError, OSError) as error:
            raise ValueError(f"label {key}: {error}") from error
    if not locations:
        raise ValueError("plan has no labels")
    placements = place(choices, groups)
    audit = []
    for key, label in locations.items():
        choice = placements[key]
        rows, ink, visible = draw_label(
            updated, ImageColor.getcolor(label.get("color", "#171717"), "RGBA"), choice, fonts
        )
        rebuilt = ["".join(row["text"] for row in rows if row["source_row"] == index)
                   for index in range(len(choice.text))]
        if rebuilt != choice.text:
            raise ValueError(f"label {key}: rendered rows differ from the exact source text")
        record = {
            "id": key, "object": label.get("object"), "approved_text": choice.text,
            "rendered_text": rebuilt, "rendered_rows": rows, "ink_box": ink,
            "visible_ink_pixels": visible, "slot": list(choice.slot),
            "font_size_px": choice.font_size, "rotation_deg": choice.angle,
        }
        if key in removals:
            box, background = removals[key]
            record.update(old_box=list(box), background=background)
        audit.append(record)
        paint(mask, ink, 255)
    changes = difference(original, updated)
    outside = count_nonzero(ImageChops.multiply(changes, ImageChops.invert(allowed)))
    if outside:
        raise ValueError(f"{outside} pixels changed outside the authorized removal and ink boxes")
    return updated, info, {
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "image_size": list(original.size),
        "changed_pixels": count_nonzero(changes),
        "outside_edit_changed_pixels": outside,
        "labels": audit,
    }


def publish(output, audit_path, image, info, audit):
    from tempfile import NamedTemporaryFile

    if output.resolve() == audit_path.resolve() or output.suffix.lower() != ".png":
        raise ValueError("choose distinct PNG output and audit paths")
    if any(path.exists() and not path.is_file() for path in (output, audit_path)):
        raise ValueError("output and audit must be file paths")
    staged = []
    try:
        for path in (output, audit_path):
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=path.parent, suffix=path.suffix, delete=False) as temporary:
                staged.append(Path(temporary.name))
        metadata = {key: info[key] for key in ("dpi", "icc_profile") if key in info}
        image.save(staged[0], format="PNG", **metadata)
        saved, _ = read_image(staged[0])
        if saved.size != image.size or count_nonzero(difference(saved, image)):
            raise ValueError("PNG round trip changed source dimensions or rendered pixels")
        audit["image_sha256"] = hashlib.sha256(staged[0].read_bytes()).hexdigest()
        staged[1].write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        staged[0].replace(output)
        staged[1].replace(audit_path)
    finally:
        for path in staged:
            path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    args = parser.parse_args()
    try:
        plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        directory = args.plan.resolve().parent
        targets = {args.out.resolve(), args.audit.resolve()}
        source_paths = [plan["source"], *(spec["path"] for spec in plan["fonts"].values())]
        source_paths.extend(
            label["background"]["path"] for label in plan["labels"]
            if label.get("background", {}).get("kind") == "patch"
        )
        if args.plan.resolve() in targets or any(
            (directory / path).resolve() in targets for path in source_paths
        ):
            raise ValueError("outputs must be separate from the original inputs")
        image, info, audit = render(plan, directory)
        publish(args.out, args.audit, image, info, audit)
    except (KeyError, TypeError, ValueError, OSError) as error:
        print(f"relabel: {error}", file=sys.stderr)
        return 2
    print(f"wrote {len(audit['labels'])} labels; outside edit pixels: {audit['outside_edit_changed_pixels']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
