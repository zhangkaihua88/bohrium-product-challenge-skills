"""Loss-aware Presentation MathML transcription. Tree paths are one-based."""
import hashlib
import json
import re
import unicodedata

MATH_NS = "http://www.w3.org/1998/Math/MathML"
GROUPS = {"math", "mrow", "mstyle"}
ANNOTATIONS = {"annotation", "annotation-xml"}
TOKEN_TAGS = {"mi", "mn", "mo", "mtext", "ms"}
SIGNIFICANT_ATTRS = {
    "accent", "accentunder", "bevelled", "close", "columnlines", "columnspan", "fence",
    "form", "linethickness", "mathvariant", "notation", "open", "rowlines", "rowspan",
    "selection", "separator", "separators", "stretchy",
}
GREEK_NAMES = (
    "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron "
    "pi rho sigma tau upsilon phi chi psi omega"
).split()
GREEK = dict(zip("αβγδεζηθικλμνξοπρστυφχψω", GREEK_NAMES))
GREEK.update(dict(zip("ΓΔΘΛΞΠΣΥΦΨΩ", "Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega".split())))
GREEK.update({char: char for char in "ΑΒΕΖΗΙΚΜΝΟΡΤΧ"})
GREEK.update({"ϵ": "varepsilon", "ϑ": "vartheta", "ϕ": "varphi", "ϱ": "varrho", "ς": "varsigma", "ϖ": "varpi"})
OPERATORS = {
    "−": "-", "×": r"\times", "·": r"\cdot", "⋅": r"\cdot", "÷": r"\div",
    "±": r"\pm", "∓": r"\mp", "≤": r"\le", "≥": r"\ge", "≠": r"\ne", "≈": r"\approx",
    "≃": r"\simeq", "∼": r"\sim", "≡": r"\equiv", "∝": r"\propto", "∞": r"\infty",
    "∑": r"\sum", "∏": r"\prod", "∫": r"\int", "∬": r"\iint", "∂": r"\partial",
    "∇": r"\nabla", "∈": r"\in", "∉": r"\notin", "∩": r"\cap", "∪": r"\cup",
    "⊂": r"\subset", "⊆": r"\subseteq", "⊗": r"\otimes", "⊙": r"\odot",
    "∅": r"\varnothing", "∨": r"\lor", "∧": r"\land", "¬": r"\neg", "∀": r"\forall",
    "∃": r"\exists", "→": r"\to", "←": r"\leftarrow", "↔": r"\leftrightarrow",
    "⇒": r"\Rightarrow", "↦": r"\mapsto", "∘": r"\circ", "…": r"\ldots", "⋯": r"\cdots",
    "⋮": r"\vdots", "⋱": r"\ddots", "′": r"\prime", "″": r"\prime\prime", "°": r"{}^\circ",
    "⟨": r"\langle", "⟩": r"\rangle", "⌊": r"\lfloor", "⌋": r"\rfloor", "⌈": r"\lceil",
    "⌉": r"\rceil", "‖": r"\Vert", "∥": r"\Vert", "⁡": r"\,", "⁢": r"\cdot",
    "⁣": r"\mathpunct{}", "⁤": r"\mathbin{}", "": "",
}
SPECIALS = {
    "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "%": r"\%", "_": r"\_",
    "#": r"\#", "&": r"\&", "$": r"\$", "^": r"\hat{}", "~": r"\sim",
}
VARIANTS = {
    "normal": r"\mathrm", "italic": r"\mathit", "bold": r"\mathbf",
    "bold-italic": r"\boldsymbol", "double-struck": r"\mathbb", "script": r"\mathcal",
    "bold-script": r"\boldsymbol", "fraktur": r"\mathfrak", "bold-fraktur": r"\boldsymbol",
    "sans-serif": r"\mathsf", "bold-sans-serif": r"\mathbf", "sans-serif-italic": r"\mathit",
    "sans-serif-bold-italic": r"\boldsymbol", "monospace": r"\mathtt",
}
TEX_ENCODING = {"application/x-tex", "application/tex", "text/latex", "latex", "tex"}


class ConversionError(ValueError):
    pass


def local(tag):
    return tag.rsplit("}", 1)[-1]


def compact(text):
    return " ".join(text.split())


def group(text):
    return "{" + text + "}"


def make_tree(element):
    tag = local(element.tag)
    # Annotations are alternate payloads, never additional displayed operands.
    kids = [make_tree(child) for child in element if local(child.tag) not in ANNOTATIONS]
    node = {"tag": tag}
    if element.text and compact(element.text):
        node["text"] = compact(element.text)
    if kids:
        node["children"] = kids
    attrs = {local(key): value for key, value in element.attrib.items() if local(key) in SIGNIFICANT_ATTRS}
    if attrs:
        node["attrs"] = attrs
    if any(compact(child.tail or "") for child in element):
        node["mixed_tail"] = [compact(child.tail or "") for child in element]
    return node


def fingerprint(node):
    def normalized(current):
        children = [normalized(c) for c in current.get("children", [])]
        tag = current["tag"]
        if tag in GROUPS | {"semantics"} and len(children) == 1 and set(current) <= {"tag", "children"}:
            return children[0]
        return {**current, "children": children}

    data = json.dumps(normalized(node), sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def glyphs(text):
    rendered = []
    for char in text:
        if char in GREEK:
            greek = GREEK[char]
            rendered.append("\\" + greek + " " if len(greek) > 1 and greek != "omicron" else char)
        elif char in OPERATORS:
            tex = OPERATORS[char]
            rendered.append(tex + " " if re.search(r"\\[A-Za-z]+$", tex) else tex)
        elif char in SPECIALS:
            rendered.append(SPECIALS[char])
        elif 0x1D400 <= ord(char) <= 0x1D7FF:
            folded = glyphs(unicodedata.normalize("NFKC", char))
            name = unicodedata.name(char, "")
            style = next((cmd for words, cmd in (("DOUBLE-STRUCK", r"\mathbb"), ("SCRIPT", r"\mathcal"),
                         ("FRAKTUR", r"\mathfrak"), ("BOLD", r"\boldsymbol"),
                         ("MONOSPACE", r"\mathtt"), ("SANS-SERIF", r"\mathsf")) if words in name), "")
            rendered.append(style + group(folded.strip()) if style else folded)
        else:
            rendered.append(char)
    return "".join(rendered)


def roman_text(text):
    return "".join(SPECIALS.get(c, c) for c in text)


def arity(node, count):
    children = node.get("children", [])
    if len(children) != count:
        raise ConversionError(f"<{node['tag']}> needs {count} operands; found {len(children)}")
    return children


def upright_run(node):
    children = node.get("children", [])
    if node["tag"] == "mrow" and len(children) > 1 and all(
        child["tag"] == "mi" and child.get("attrs", {}).get("mathvariant") == "normal"
        and re.fullmatch(r"[A-Za-z]", child.get("text", ""))
        for child in children
    ):
        return "".join(child["text"] for child in children)
    return None


def fence(text):
    if not text:
        return "."
    tex = glyphs(text).strip()
    if tex not in {"(", ")", "[", "]", "|", r"\Vert", r"\{", r"\}", r"\langle", r"\rangle",
                   r"\lfloor", r"\rfloor", r"\lceil", r"\rceil", "/", "."}:
        raise ConversionError(f"unsupported delimiter {text!r}")
    return tex


def accent(node, over, attrs):
    base, mark = arity(node, 2)
    accents = {
        "¯": r"\overline", "‾": r"\overline", "̅": r"\overline", "_": r"\underline",
        "→": r"\vec", "⃗": r"\vec", "^": r"\hat", "ˆ": r"\hat", "~": r"\tilde",
        "˜": r"\tilde", "˙": r"\dot", "¨": r"\ddot",
    }
    symbol = mark.get("text", "")
    if over and symbol in accents and attrs.get("accent") != "false":
        return accents[symbol] + group(render(base))
    if not over and symbol == "_" and attrs.get("accentunder") != "false":
        return r"\underline" + group(render(base))
    latex = render(base)
    if latex.strip() in {r"\sum", r"\prod", r"\int", r"\lim", r"\max", r"\min"}:
        return latex.rstrip() + r"\limits" + ("^" if over else "_") + group(render(mark))
    return (r"\overset" if over else r"\underset") + group(render(mark)) + group(latex)


def script_base(node):
    latex = render(node)
    text = node.get("text", "")
    atomic = node["tag"] in TOKEN_TAGS and (len(text) == 1 or latex.startswith(tuple(VARIANTS.values())))
    if atomic:
        return latex.rstrip()
    return group(latex)


def render(node):
    tag = node["tag"]
    children = node.get("children", [])
    text = node.get("text", "")
    attrs = node.get("attrs", {})
    if node.get("mixed_tail") or (children and text):
        raise ConversionError(f"mixed XML content in <{tag}>")
    if tag in GROUPS | {"mtd"}:
        if text:
            raise ConversionError(f"unmarked math text in <{tag}>")
        if label := upright_run(node):
            return r"\mathrm" + group(label)
        return "".join(render(child) for child in children)
    if tag == "semantics":
        return render(arity(node, 1)[0])
    if tag in TOKEN_TAGS:
        latex = glyphs(text)
        if tag in {"mtext", "ms"}:
            return r"\text" + group(roman_text(text) if tag == "mtext" else '"' + roman_text(text) + '"')
        if tag == "mi" and text in {"sin", "cos", "tan", "log", "ln", "exp", "lim", "max", "min", "det"}:
            return "\\" + text + " "
        variant = attrs.get("mathvariant")
        if variant in {"bold-script", "bold-fraktur", "bold-sans-serif", "sans-serif-italic", "sans-serif-bold-italic"}:
            raise ConversionError(f"combined mathvariant {variant!r} requires visual review")
        if variant and variant not in VARIANTS:
            raise ConversionError(f"unknown mathvariant {variant!r}")
        if variant:
            if variant == "normal" and any(c in GREEK for c in text):
                raise ConversionError("upright Greek requires the paper's TeX convention or visual review")
            command = r"\boldsymbol" if variant == "bold" and any(c in GREEK for c in text) else VARIANTS[variant]
            return command + group(latex)
        if tag == "mi" and re.fullmatch(r"[A-Za-z]{2,}", text):
            return r"\mathrm" + group(latex)
        if tag == "mn" and not text:
            raise ConversionError("empty numeric token")
        return latex
    if tag == "mfrac":
        numer, denom = arity(node, 2)
        if attrs.get("bevelled") == "true":
            return "{" + group(render(numer)) + "/" + group(render(denom)) + "}"
        thickness = attrs.get("linethickness", "1")
        command = r"\genfrac{}{}{0pt}{}" if re.fullmatch(r"0+(?:\.0+)?(?:[a-z%]+)?", thickness) else r"\frac"
        return command + group(render(numer)) + group(render(denom))
    if tag in {"msub", "msup", "msubsup"}:
        args = arity(node, 3 if tag == "msubsup" else 2)
        base = script_base(args[0])
        sub = "_" + group(render(args[1])) if tag != "msup" else ""
        sup = "^" + group(render(args[-1])) if tag != "msub" else ""
        return base + sub + sup
    if tag == "mroot":
        radicand, degree = arity(node, 2)
        return r"\sqrt[" + render(degree) + "]" + group(render(radicand))
    if tag == "msqrt":
        if not children:
            raise ConversionError("empty radicand")
        return r"\sqrt" + group("".join(render(c) for c in children))
    if tag == "mfenced":
        separators = "".join(attrs.get("separators", ",").split())
        parts = []
        for i, child in enumerate(children):
            if i and separators:
                parts.append(glyphs(separators[min(i - 1, len(separators) - 1)]))
            parts.append(render(child))
        return r"\left" + fence(attrs.get("open", "(")) + " " + "".join(parts) + r"\right" + fence(attrs.get("close", ")"))
    if tag in {"mover", "munder"}:
        return accent(node, tag == "mover", attrs)
    if tag == "munderover":
        base, lower, upper = arity(node, 3)
        latex = render(base).rstrip()
        if latex in {r"\sum", r"\prod", r"\int", r"\lim", r"\max", r"\min"}:
            return latex + r"\limits_" + group(render(lower)) + "^" + group(render(upper))
        return r"\overset" + group(render(upper)) + group(r"\underset" + group(render(lower)) + group(latex))
    if tag == "mtable":
        if attrs.get("rowlines", "none") != "none" or attrs.get("columnlines", "none") != "none":
            raise ConversionError("ruled math table needs manual review")
        rows = []
        for row in children:
            cells = row.get("children", [])
            if row["tag"] != "mtr" or any(c["tag"] != "mtd" or c.get("attrs") for c in cells):
                raise ConversionError("labeled or spanning math table needs manual review")
            rows.append(" & ".join(render(c) for c in cells))
        if len(children) == 1 and len(children[0].get("children", [])) == 1:
            return rows[0]
        return r"\begin{matrix}" + r" \\ ".join(rows) + r"\end{matrix}"
    if tag == "menclose":
        styles = {"box": r"\boxed", "top": r"\overline", "bottom": r"\underline", "radical": r"\sqrt"}
        style = attrs.get("notation", "longdiv")
        if style not in styles:
            raise ConversionError(f"unsupported enclosure {style!r}")
        return styles[style] + group("".join(render(c) for c in children))
    if tag == "mspace":
        return r"\,"
    raise ConversionError(f"unsupported MathML node <{tag}>")


def symbol_occurrences(node):
    occurrences = {}

    def record(current, path, role):
        try:
            latex = render(current).strip()
        except ConversionError:
            latex = None
        text = current.get("text", "")
        if not latex and not text:
            return
        name = latex or text
        occurrences.setdefault(name, []).append({"path": path, "role": role, "source_text": text or None})

    def walk(current, path="1", role="identifier"):
        kids = current.get("children", [])
        tag = current["tag"]
        if (tag == "mi" and current.get("text")) or upright_run(current):
            record(current, path, role)
            return
        if tag in {"msub", "msubsup"} and len(kids) in {2, 3} and (kids[0]["tag"] == "mi" or upright_run(kids[0])):
            record({"tag": "msub", "children": kids[:2]}, path, "indexed_symbol")
            walk(kids[1], path + ".2", "index")
            if len(kids) == 3:
                walk(kids[2], path + ".3", "exponent")
            return
        if tag in {"mover", "munder"} and len(kids) == 2 and kids[0]["tag"] == "mi" and kids[1]["tag"] == "mo":
            record(current, path, "adorned_symbol")
            return
        for index, child in enumerate(kids, 1):
            child_role = "exponent" if tag == "msup" and index == 2 else role
            walk(child, f"{path}.{index}", child_role)

    walk(node)
    return [{"symbol": key, "occurrences": items} for key, items in occurrences.items()]


def apply_inherited_variants(node, variant=None):
    """Resolve inherited display style for LaTeX, without rewriting the source tree."""
    attrs = node.get("attrs", {})
    variant = attrs.get("mathvariant", variant)
    styled = dict(node)
    if variant and node["tag"] in TOKEN_TAGS:
        styled["attrs"] = {**attrs, "mathvariant": variant}
    if "children" in node:
        styled["children"] = [apply_inherited_variants(child, variant) for child in node["children"]]
    return styled


def transcription_notes(node):
    notes = []
    text = node.get("text", "")
    tag = node["tag"]
    attrs = node.get("attrs", {})
    if tag == "mi" and not attrs.get("mathvariant") and re.fullmatch(r"[A-Za-z]{2,}", text) and text not in {
        "sin", "cos", "tan", "log", "ln", "exp", "lim", "max", "min", "det",
    }:
        notes.append(f"Read {text!r} as one printed identifier; verify any author-defined product or abbreviation.")
    if tag == "mfrac" and re.fullmatch(r"0+(?:\.0+)?(?:[a-z%]+)?", attrs.get("linethickness", "1")):
        notes.append("Barless fraction is a presentation form; check for a binomial or another interpretation.")
    if any(char in "οΑΒΕΖΗΙΚΜΝΟΡΤΧ" for char in text):
        notes.append("A Greek letter with no distinct standard TeX macro is kept as its Unicode glyph.")
    if "\u2062" in text:
        notes.append("The source's invisible times is rendered as an explicit multiplication dot.")
    for child in node.get("children", []):
        notes.extend(transcription_notes(child))
    return list(dict.fromkeys(notes))


def review_points(tree):
    """Compare printed fences within each independent argument. Do not repair them."""
    pairs = {"(": ")", "[": "]", "{": "}", "⟨": "⟩"}
    isolated = {"mfrac", "mroot", "mtable", "mtr", "mfenced", "munderover"}
    scripts = {"msub", "msup", "msubsup", "mover", "munder"}
    notes = []

    def inspect(nodes):
        stack = []

        def visit(current, path):
            tag = current["tag"]
            children = [(c, path+"."+str(i)) for i,c in enumerate(current.get("children", []), 1)]
            text = current.get("text", "")
            if tag == "mo" and text in pairs:
                stack.append((text, path))
            elif tag == "mo" and text in pairs.values():
                if stack and pairs[stack[-1][0]] == text:
                    stack.pop()
                else:
                    notes.append({"path":path, "check":"unpaired_close", "printed":text})
            if tag in isolated or tag in scripts:
                for i,(child, location) in enumerate(children):
                    if not child.get("children") and not child.get("text"):
                        notes.append({"path":location, "check":"empty_operand", "parent":tag})
                    if tag in scripts and i == 0:
                        visit(child, location)
                    else:
                        inspect([(child, location)])
            elif tag == "msqrt":
                inspect(children)
            else:
                for child, location in children:
                    visit(child, location)

        for node, path in nodes:
            visit(node, path)
        notes.extend({"path":path, "check":"unpaired_open", "printed":text} for text,path in stack)

    inspect([(tree, "1")])
    return notes


def transcribe(element):
    tree = make_tree(element)
    styled = apply_inherited_variants(tree)
    result = {"tree": tree, "fingerprint": fingerprint(tree), "symbols": symbol_occurrences(styled)}
    if points := review_points(tree):
        result["source_checks"] = points
    notes = transcription_notes(styled)
    if notes:
        result["transcription_notes"] = notes
    annotations = [
        "".join(a.itertext()).strip() for a in element.iter()
        if local(a.tag) == "annotation" and a.attrib.get("encoding", "").lower() in TEX_ENCODING
    ]
    if annotations:
        result["publisher_tex_annotations"] = list(dict.fromkeys(v for v in annotations if v))
    try:
        result["latex"] = render(styled).strip()
        if not result["latex"]:
            raise ConversionError("empty presentation")
        result["transcription"] = "structured"
    except ConversionError as error:
        result.update(latex=None, transcription="needs_review", issue=str(error))
    return result
