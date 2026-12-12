"""Index formula representations and recoverable evidence from the actual case files."""
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from itertools import zip_longest
from pathlib import Path

from mathml import GREEK, MATH_NS, compact, local, transcribe

FORMULA_TAGS = {"disp-formula", "inline-formula", "equation", "formula", "display-formula",
                "formula-node", "display-equation", "inline-equation", "math-display"}
PROSE_TAGS = {"p", "para", "paragraph", "caption", "tr", "td", "th", "statement", "abstract",
              "def-item", "def", "fn", "table-wrap-foot", "list-item"}
SECTION_TAGS = {"sec", "section", "app", "boxed-text"}
ORIGIN_KEYS = ("source-id", "source_id", "source-ref", "source_ref", "original-id", "original_id", "rid")
VISUAL_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".svg", ".gif"}
TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".tsv"}
XML_LIMIT = 32 * 1024 * 1024


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    def reject(value):
        raise ValueError(f"non-finite JSON number: {value}")
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), parse_constant=reject)


def write_json(path, datum):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as stream:
            temp_path = Path(stream.name)
            json.dump(datum, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def parse_xml(data):
    if len(data) > XML_LIMIT:
        raise ValueError("XML exceeds 32 MiB; isolate the relevant article or equation first")
    if re.search(br"<!\s*ENTITY\b", data.replace(b"\x00", b""), re.I):
        raise ValueError("entity declarations need an offline, reviewed XML copy")
    return ET.fromstring(data)


def attr(element, name):
    return next((v for k, v in element.attrib.items() if local(k) == name), None)


def child_text(element, tag):
    return next((compact("".join(c.itertext())) for c in element if local(c.tag) == tag), None)


def is_math(node):
    return node.tag in {f"{{{MATH_NS}}}math", "math", "{http://www.w3.org/1999/xhtml}math"}


def prose(node):
    """Retain literal prose. Separate inline math by a locator instead of flattening it."""
    if is_math(node) or local(node.tag) in FORMULA_TAGS | {"tex-math"}:
        node_id = attr(node, "id")
        return f" ⟦formula:{node_id or 'unlabeled'}⟧ "
    return (node.text or "") + "".join(prose(child) + (child.tail or "") for child in node)


def xml_walk(root):
    def walk(node, path, section, ancestors):
        tag = local(node.tag)
        if tag in SECTION_TAGS:
            section = [*section, {"id": attr(node, "id"), "title": child_text(node, "title")}]
        yield node, path, section, ancestors
        counts = Counter()
        for child in node:
            child_tag = local(child.tag)
            counts[child_tag] += 1
            yield from walk(child, f"{path}/{child_tag}[{counts[child_tag]}]", section, (*ancestors, node))

    return list(walk(root, f"/{local(root.tag)}[1]", [], ()))


def evidence_row(file, locator, text, **fields):
    return {"id": file + "#" + locator, "file": file, "locator": locator,
            "text": compact(text), **fields}


def designator(node, path, section, file):
    return {"file": file, "xpath": path, "node_id": attr(node, "id"),
            "label": child_text(node, "label"), "section": section}


def scan_xml(data, file):
    rows = xml_walk(parse_xml(data))
    by_node = {node: (path, section, order, ancestors)
               for order, (node, path, section, ancestors) in enumerate(rows)}
    owners = {}
    formulas = []
    evidence = []
    for order, (node, path, section, ancestors) in enumerate(rows):
        tag = local(node.tag)
        if tag in FORMULA_TAGS:
            owners.setdefault(node, [])
        if is_math(node) or tag in {"tex-math", "graphic", "inline-graphic"}:
            if any(is_math(a) or local(a.tag) in {"annotation", "annotation-xml"} for a in ancestors):
                continue
            owner = next((a for a in reversed(ancestors) if local(a.tag) in FORMULA_TAGS), None)
            if owner is not None or is_math(node) or tag == "tex-math":
                owners.setdefault(owner if owner is not None else node, []).append(node)
        if tag in PROSE_TAGS and not any(
            local(a.tag) in FORMULA_TAGS | {"annotation", "annotation-xml"} or is_math(a) for a in ancestors
        ):
            text = prose(node)
            if compact(text):
                xrefs = [rid for xref in node.iter() if local(xref.tag) == "xref"
                         for rid in (attr(xref, "rid") or "").split()]
                evidence.append(evidence_row(file, path, text, xpath=path, node_id=attr(node, "id"),
                                             section=section, document_order=order,
                                             xrefs=list(dict.fromkeys(xrefs))))

    for owner, representations in owners.items():
        owner_path, section, order, ancestors = by_node[owner]
        if not representations and any(local(n.tag) in FORMULA_TAGS for n in owner.iter() if n is not owner):
            continue
        source = designator(owner, owner_path, section, file)
        source["document_order"] = order
        nodes = [n for n in representations if is_math(n)]
        tex = [{"tex": "".join(n.itertext()).strip(), "xpath": by_node[n][0]} for n in representations
               if local(n.tag) == "tex-math" and compact("".join(n.itertext()))]
        graphics = [{"href": attr(n, "href"), "xpath": by_node[n][0]} for n in representations
                    if local(n.tag) in {"graphic", "inline-graphic"}]
        ids = [value.lstrip("#") for a in (*ancestors, owner) for name in ORIGIN_KEYS if (value := attr(a, name))]
        if tex and not nodes:
            result = {"latex": tex[0]["tex"] if len(tex) == 1 else None,
                      "transcription": "publisher_tex" if len(tex) == 1 else "needs_review",
                      "fingerprint": sha(tex[0]["tex"].encode()) if len(tex) == 1 else None, "symbols": []}
        elif not nodes:
            result = {"latex": None, "transcription": "visual_reference" if graphics else "no_representation",
                      "fingerprint": None, "symbols": []}
        for index, representation in enumerate(nodes or [None], 1):
            locator = dict(source)
            node_ids = list(ids)
            if representation is not None:
                try:
                    result = transcribe(representation)
                except RecursionError:
                    result = {"latex": None, "transcription": "needs_review", "fingerprint": None,
                              "symbols": [], "issue": "overly deep MathML tree"}
                node_ids.extend(value.lstrip("#") for name in ORIGIN_KEYS if (value := attr(representation, name)))
                locator.update(math_xpath=by_node[representation][0], math_id=attr(representation, "id"))
                locator["nested_ids"] = [attr(n,"id") for n in representation.iter()
                                         if n is not representation and attr(n,"id")]
            key = file + "#" + owner_path
            if len(nodes) > 1:
                key += f":math[{index}]"
            formulas.append({
                "key": key, "source": locator, "placement": ("inline" if local(owner.tag) == "inline-formula"
                    or (owner is representation and attr(owner, "display") != "block") else "display"),
                "declared_origin_ids": list(dict.fromkeys(node_ids)), "publisher_tex_siblings": tex,
                "graphic_references": graphics, **result,
            })
    # Attach the actual inline objects to their containing prose, including unnamed nodes.
    # Keep technical placeholders out of the original short quote.
    by_path = {e["xpath"]: e for e in evidence}
    for f in formulas:
        if f["placement"] != "inline":
            continue
        path = f["source"]["xpath"]
        while "/" in path:
            path = path.rsplit("/", 1)[0]
            if path in by_path:
                by_path[path].setdefault("inline_math", []).append({
                    "key": f["key"], "id": f["source"]["node_id"] or f["source"].get("math_id"),
                    "latex": f["latex"], "status": f["transcription"]})
    return formulas, evidence


def first_difference(a, b, path="math"):
    """Name the first different subtree. The full trees remain available."""
    if not a or not b:
        return None
    def strip(node):
        node = {k:v for k,v in node.items() if k!="node_id"}
        while (node["tag"] in {"math","mrow","mstyle","semantics"} and
               set(node) == {"tag","children"} and len(node["children"]) == 1):
            node = {k:v for k,v in node["children"][0].items() if k!="node_id"}
        return node
    a,b = strip(a),strip(b)
    for field in ("tag","text","attrs","mixed_tail"):
        if a.get(field) != b.get(field):
            return {"at":path+"/"+field,"publisher":a.get(field),"derived":b.get(field)}
    left, right = a.get("children",[]), b.get("children",[])
    if len(left)!=len(right):
        return {"at":path+"/child_count","publisher":len(left),"derived":len(right)}
    names = {"mfrac":["numerator","denominator"],"msub":["base","subscript"],
             "msup":["base","exponent"],"msubsup":["base","subscript","exponent"],
             "munderover":["operator","lower","upper"],"mroot":["radicand","degree"]}.get(a["tag"],[])
    for i,(x,y) in enumerate(zip(left,right)):
        child = names[i] if i<len(names) else f"{a['tag']}[{i+1}]"
        diff = first_difference(x,y,path+"/"+child)
        if diff:
            return diff
    return None


def crosswalk(formulas):
    """Use declared source IDs; coincident labels or structures alone never assert identity."""
    by_id = defaultdict(list)
    for formula in formulas:
        source = formula["source"]
        if Path(source["file"]).name.lower() == "source-formulas.xml":
            continue
        for node_id in dict.fromkeys((source.get("node_id"), source.get("math_id"))):
            if node_id:
                by_id[node_id].append(formula)

    links = []
    for formula in formulas:
        file = formula["source"]["file"]
        is_catalog = Path(file).name.lower() == "source-formulas.xml"
        if not is_catalog and not formula["declared_origin_ids"]:
            continue
        explicit = formula["declared_origin_ids"]
        ids = explicit or [formula["source"].get("node_id"), formula["source"].get("math_id")]
        peers = {f["key"]: f for node_id in ids for f in by_id.get(node_id, [])
                 if f["source"]["file"] != file}
        if is_catalog:
            originals = {k: f for k, f in peers.items()
                         if Path(f["source"]["file"]).name.lower() == "publisher-source.xml"}
            if originals:
                peers = originals
        digest = formula["fingerprint"]
        matches = [k for k, peer in peers.items() if digest and peer["fingerprint"] == digest]
        # Contradictory explicit references cannot be resolved by coincidence.
        destinations = {f["source"]["file"] for f in peers.values()}
        unresolved = [q for q in explicit if not any(q in {p["source"]["node_id"],p["source"].get("math_id")}
                                                   for p in peers.values())]
        if not peers:
            status = "unlinked"
        elif unresolved or len(destinations) != 1 or len(matches) > 1:
            status = "ambiguous_origin"
        elif len(matches) == 1 and (len(peers) == 1 or len({p["source"]["xpath"] for p in peers.values()}) == 1):
            status = "same_structure"
        elif len(peers) > 1:
            status = "ambiguous_origin"
        elif digest and all(f["fingerprint"] for f in peers.values()):
            status = "different_structure"
        else:
            status = "unverified_representation"
        links.append({"derived_key": formula["key"], "candidate_keys": list(peers),
                      "verified_origin_key": matches[0] if status == "same_structure" else None, "status": status})
        if unresolved:
            links[-1]["unresolved_origin_ids"] = unresolved
        if status == "different_structure":
            diff = first_difference(next(iter(peers.values())).get("tree"),formula.get("tree"))
            if diff:
                links[-1]["first_difference"] = diff
    return links


def attach_context(formulas, sections):
    by_file = defaultdict(list)
    for row in sections:
        if "xpath" in row:
            by_file[row["file"]].append(row)
    for formula in formulas:
        source = formula["source"]
        ids = {source.get("node_id"), source.get("math_id")} - {None}
        rows = by_file[source["file"]]
        ids.update(source.get("nested_ids",[]))
        refs = [r["id"] for r in rows if ids.intersection(r.get("xrefs", []))]
        # Restrict symbol retrieval to this paper. Matches identify candidates, never definitions.
        targets = {symbol_key(s["symbol"]) for s in formula["symbols"]}
        matches = [r for r in rows if any(x["latex"] and symbol_key(x["latex"]) in targets
                   for x in r.get("inline_math", []))]
        matches.sort(key=lambda r: (r["section"] != source["section"],
                                   abs(r["document_order"] - source["document_order"])))
        formula["inline_match_ids"] = [r["id"] for r in matches[:6]]
        if source["section"]:
            rows = [r for r in rows if r["section"] == source["section"]]
        ancestor_rows = [r["id"] for r in rows if source["xpath"].startswith(r["xpath"] + "/")]
        target = source["document_order"]
        ranked = sorted(rows, key=lambda r: abs(r["document_order"] - target))
        nearby = [r["id"] for r in ranked[:10]]
        formula["candidate_evidence_ids"] = list(dict.fromkeys([
            *refs[:2], *ancestor_rows, *nearby[:2], *formula["inline_match_ids"], *nearby[2:], *refs[2:]]))
        for symbol in formula["symbols"]:
            key = symbol_key(symbol["symbol"])
            token_ids = {o.get("node_id") for o in symbol["occurrences"]} - {None}
            pattern = symbol_pattern(key)
            hints = []
            for row in [*matches,*ranked[:10]]:
                inline = any(m["latex"] and symbol_key(m["latex"]) == key and m["key"] != formula["key"]
                             for m in row.get("inline_math",[]))
                if inline or pattern.search(re.sub(r"⟦formula:[^⟧]*⟧","",row["text"]).translate(SUBS)):
                    hints.append(row["id"])
            if token_ids:
                hints = [r["id"] for r in by_file[source["file"]] if token_ids.intersection(r["xrefs"])] + hints
            symbol["candidate_definition_evidence_ids"] = list(dict.fromkeys(hints))[:4]


SUBS = str.maketrans("₀₁₂₃₄₅₆₇₈₉ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ", "0123456789aehijklmnoprstuvx")
GREEK_LOOKUP = {v:k for k,v in GREEK.items() if len(v)>1}


def symbol_pattern(key):
    plain = re.sub(r"\\([a-zA-Z]+)",lambda m:GREEK_LOOKUP.get(m[1],m[0]),key).replace("{","").replace("}","")
    return re.compile(r"(?<![\w])"+re.escape(plain).replace("_","_?")+r"(?![\w])")


def symbol_key(latex):
    # Typography-only similarity for lookup. Do not normalize identities or binding keys.
    key = re.sub(r"\\(?:mathrm|text)\{([A-Za-z]+)\}", r"\1", latex)
    return re.sub(r"\\([a-zA-Z]+)",lambda m:GREEK_LOOKUP.get(m[1],m[0]),key).replace(" ","")


def lines_evidence(file, text, page=None):
    rows = []
    for line, value in enumerate(text.splitlines(), 1):
        if compact(value):
            suffix = f"page={page};line={line}" if page is not None else f"line={line}"
            rows.append(evidence_row(file, suffix, value, page=page, line=line))
    return rows


def pdf_evidence(path, file):
    command = shutil.which("pdftotext")
    if command:
        process = subprocess.run([command, "-layout", "-enc", "UTF-8", str(path), "-"],
                                 capture_output=True, check=False, timeout=45)
        if process.returncode == 0:
            pages = process.stdout.decode("utf-8").split("\f")
            if pages and not pages[-1].strip():
                pages.pop()
            rows = [r for i, page in enumerate(pages, 1) for r in lines_evidence(file, page, i)]
            return rows, [i for i, page in enumerate(pages, 1) if not page.strip()]
    try:
        import fitz  # Optional PyMuPDF fallback
    except ImportError:
        raise ValueError("PDF text tool unavailable or failed; use the material viewer or render the target page") from None
    with fitz.open(path) as document:
        pages = [page.get_text(sort=True) for page in document]
    return [r for i, page in enumerate(pages, 1) for r in lines_evidence(file, page, i)], [
        i for i, page in enumerate(pages, 1) if not page.strip()]


def json_evidence(file, value):
    def walk(node, pointer=""):
        if isinstance(node, dict):
            for key, child in node.items():
                yield from walk(child, pointer + "/" + key.replace("~", "~0").replace("/", "~1"))
        elif isinstance(node, list):
            for i, child in enumerate(node):
                yield from walk(child, pointer + "/" + str(i))
        elif node is not None and compact(str(node)):
            yield evidence_row(file, pointer, str(node), json_pointer=pointer)
    return list(walk(value))


def build_index(case_path, work):
    case = read_json(case_path)
    if not isinstance(case, dict):
        raise ValueError("case.json must be an object")
    root = case_path.resolve().parent
    paths = sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink() and work.resolve() not in p.parents)
    files, formulas, sections = [], [], []
    for path in paths:
        rel = path.relative_to(root).as_posix()
        ext = path.suffix.lower()
        entry = {"file": rel, "bytes": path.stat().st_size, "kind": ext.lstrip("."), "status": "discovered"}
        files.append(entry)
        try:
            if ext in {".xml", ".mml", ".xhtml", ".nxml", ".mathml", ".jats"}:
                if entry["bytes"] > XML_LIMIT:
                    raise ValueError("XML exceeds 32 MiB; isolate the relevant article or equation first")
                data = path.read_bytes()
                item_formulas, item_rows = scan_xml(data, rel)
                formulas.extend(item_formulas)
                sections.extend(item_rows)
                entry.update(status="indexed", sha256=sha(data), formulas=len(item_formulas), evidence_rows=len(item_rows))
            elif ext in TEXT_EXTENSIONS:
                data = path.read_bytes()
                rows = lines_evidence(rel, data.decode("utf-8-sig"))
                sections.extend(rows)
                entry.update(status="indexed", sha256=sha(data), evidence_rows=len(rows))
            elif ext == ".json":
                rows = json_evidence(rel, read_json(path))
                sections.extend(rows)
                entry.update(status="indexed", evidence_rows=len(rows))
            elif ext == ".pdf":
                rows, blank = pdf_evidence(path, rel)
                sections.extend(rows)
                entry.update(status="indexed" if rows else "visual_review", evidence_rows=len(rows),
                             pages_without_text=blank, note="Text layer is for locating pages; check equation geometry visually.")
            elif ext in VISUAL_EXTENSIONS:
                entry.update(status="visual_review", note="Open the image and record the panel or crop location.")
        except (OSError, ValueError, ET.ParseError, RecursionError, subprocess.SubprocessError, RuntimeError) as error:
            entry.update(status="read_error", reason=str(error))
    attach_context(formulas, sections)
    links = crosswalk(formulas)
    coincident = defaultdict(list)
    for f in formulas:
        template = f["source"]
        if template["label"] and f["fingerprint"] and Path(template["file"]).name.lower() != "source-formulas.xml":
            coincident[(template["label"], f["fingerprint"])].append(f)
    for group in coincident.values():
        for f in group:
            peers = [g["key"] for g in group if g["source"]["file"] != f["source"]["file"]]
            if peers:
                f["same_label_and_structure_other_files"] = peers
    contract = case.get("output_contract")
    formula_statuses = dict(Counter(f["transcription"] for f in formulas))
    if any(f["latex"] for f in formulas):
        availability = "structured_candidates"
    elif formulas or any(f["status"] in {"read_error", "visual_review"} or f["kind"] == "pdf" for f in files):
        availability = "review_materials"
    else:
        availability = "no_structured_candidates"
    index = {"case_id": case.get("case_id"), "files": files, "formulas": formulas, "crosswalk": links}
    catalog = [{"key": f["key"], "node_id": f["source"]["node_id"], "math_id": f["source"].get("math_id"),
                "label": f["source"]["label"], "placement": f["placement"], "latex": f["latex"],
                "transcription": f["transcription"]} for f in formulas]
    summary = {"case_id": case.get("case_id"), "output_contract": contract, "representation": availability,
               "formula_statuses": formula_statuses, "files": files, "crosswalk_counts": dict(Counter(l["status"] for l in links))}
    write_json(work / "summary.json", summary)
    write_json(work / "index.json", index)
    write_json(work / "catalog.json", catalog)
    # One record per line supports targeted search and avoids loading full publisher prose into context.
    with (work / "evidence.jsonl").open("w", encoding="utf-8", newline="\n") as stream:
        for row in sections:
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
    return summary


def evidence_by_id(work):
    path = work / "evidence.jsonl"
    if not path.is_file():
        return {}
    return {row["id"]: row for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
            for row in [json.loads(line)]}


def find_formulas(work, selectors, include_tree=False):
    index = read_json(work / "index.json")
    evidence = evidence_by_id(work)
    found = [f for f in index["formulas"] if not selectors or any(
        selector in {f["key"], f["source"]["node_id"], f["source"].get("math_id"), f["source"]["label"]}
        for selector in selectors
    )]
    found_keys = {f["key"] for f in found}
    links = [link for link in index["crosswalk"]
             if link["derived_key"] in found_keys or found_keys.intersection(link["candidate_keys"])]
    related = ({key for link in links for key in [link["derived_key"], *link["candidate_keys"]]} |
               {key for f in found for key in f.get("same_label_and_structure_other_files", [])}) - found_keys
    details = []
    for item in found:
        if include_tree:
            details.append(item)
            continue
        details.append({k: v for k, v in item.items() if k not in {"tree", "symbols", "candidate_evidence_ids"}}
                       | {"symbols": [s["symbol"] for s in item["symbols"]]})
    evidence_ids = dict.fromkeys(eid for group in zip_longest(*(f["candidate_evidence_ids"] for f in found))
                                 for eid in group if eid in evidence)
    linked = [{key: f.get(key) for key in ("key", "source", "fingerprint", "latex", "transcription")}
              for f in index["formulas"] if f["key"] in related]
    return {"formulas": details, "crosswalk": links, "linked_representations": linked,
            "candidate_evidence": [evidence[eid] for eid in evidence_ids]}


def quote_spans(reference, records):
    if not isinstance(reference, dict):
        return
    text = reference.get("quote")
    locator = reference.get("id")
    if not isinstance(text, str) or not compact(text) or not isinstance(locator, str) or locator not in records:
        return
    quote = compact(text)
    source = records[locator]["text"]
    for match in re.finditer(re.escape(quote), source):
        left = source[:match.start()]
        right = source[match.end():]
        # An exact short quote cannot start or finish inside a numeric literal,
        # even when its characters are a substring of the indexed line.
        left_cut = bool(re.match(r"[.\d]", quote) and
                        re.search(r"(?:\d|\d\.|[+\-−]|\d[eE][+\-−]?)$", left))
        right_cut = bool(re.search(r"[.\d]$", quote) and
                         re.match(r"(?:\d|\.\d|[eE][+\-−]?\d)", right))
        if not (left_cut or right_cut):
            yield left, quote, right


def quote_matches(reference, records):
    return next(quote_spans(reference, records), None) is not None
