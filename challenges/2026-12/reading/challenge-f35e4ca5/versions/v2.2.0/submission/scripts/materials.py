"""Lossless, keyed evidence inventory for offline scientific reading."""
import csv
import io
import json
import re
from html.parser import HTMLParser
from html import unescape


def read_json(path):
    # Numeric material cells can be literal JSON numbers with significant trailing zeros.
    opts = {"parse_float": str, "parse_int": str} if path.name == "material.json" else {}
    return json.loads(path.read_text(encoding="utf-8-sig"), **opts)


def text_of(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def paragraph_index(material):
    """Retain raw records as well as strings, including structured table rows."""
    indexed = {}

    def visit(obj, location, implicit=None):
        if isinstance(obj, list):
            for i, item in enumerate(obj):
                visit(item, f"{location}/{i}")
            return
        if isinstance(obj, str) and implicit:
            obj = {"text": obj}
        if not isinstance(obj, dict):
            return
        key = obj.get("paragraph_id") or obj.get("para_id") or obj.get("id") or implicit
        if key is not None:
            key = str(key)
            raw = next((obj[k] for k in ("text", "content", "raw_text", "body", "paragraph", "html",
                                         "markdown", "table_text", "table_html", "caption") if obj.get(k)), "")
            table = next((obj[k] for k in ("rows", "cells", "table", "data") if isinstance(obj.get(k), list)), None)
            if raw or table is not None:
                if key in indexed and indexed[key]["record"] != obj:
                    raise ValueError(f"Conflicting duplicate paragraph ID {key} at {location}")
                indexed[key] = {"text": text_of(raw), "record": obj, "table": table, "location": location}
        for field, child in obj.items():
            child_id = field if re.search(r"(?:^|[-_.])(?:P|T|F)\d+$", field, re.I) else None
            if isinstance(child, (dict, list)) or child_id:
                visit(child, f"{location}/{field}", child_id)

    visit(material, "material.json#")
    return indexed


class SourceHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.active = None
        self.carry = {}
        self.pos = 0
        self.anchor = {}

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
            self.pos = 0
        elif tag in {"th", "td"} and self.rows:
            attrs = dict(attrs)
            self.active = []
            self.width = int(attrs.get("colspan") or 1)
            self.height = int(attrs.get("rowspan") or 1)
            if not (1 <= self.width <= 512 and 1 <= self.height <= 2000):
                raise ValueError("Invalid HTML cell span")
        elif tag == "br" and self.active is not None:
            self.active.append("\n")
        elif tag in ("sup", "sub") and self.active is not None:
            self.active.append("^(" if tag == "sup" else "_(")

    def handle_data(self, data):
        if self.active is not None:
            self.active.append(data)

    def inherited(self):
        row = len(self.rows)
        while (row, self.pos) in self.carry:
            value, origin = self.carry.pop((row, self.pos))
            self.rows[-1].append(value)
            self.anchor[f"R{row}C{self.pos + 1}"] = origin
            self.pos += 1

    def handle_endtag(self, tag):
        if tag in ("sup", "sub") and self.active is not None:
            self.active.append(")")
            return
        if tag == "tr" and self.rows:
            self.inherited()
        if tag not in {"th", "td"} or self.active is None:
            return
        self.inherited()
        row = len(self.rows)
        value = "".join(self.active).strip()
        origin = f"R{row}C{self.pos + 1}"
        for col in range(self.pos, self.pos + self.width):
            self.rows[-1].append(value)
            if col != self.pos:
                self.anchor[f"R{row}C{col + 1}"] = origin
            for offset in range(1, self.height):
                self.carry[(row + offset, col)] = (value, origin)
        self.pos += self.width
        self.active = None


def parse_grid(source):
    record, raw, structured = source["record"], source["text"], source["table"]
    if structured is not None:
        labels = record.get("headers") or record.get("columns")
        if all(isinstance(item, dict) for item in structured) and structured:
            keys = list(dict.fromkeys(k for item in structured for k in item))
            return "record_rows", [keys] + [[text_of(item.get(k)) for k in keys] for item in structured], {}
        if all(isinstance(item, list) for item in structured):
            rows = [[text_of(c) for c in row] for row in structured]
            if isinstance(labels, list):
                headers = labels if labels and all(isinstance(h,list) for h in labels) else [labels]
                rows = [[text_of(c) for c in row] for row in headers] + rows
            return "array", rows, {}
    if re.search(r"<tr[\s>]", raw, re.I):
        dom = SourceHTML()
        dom.feed(raw)
        dom.close()
        if dom.rows:
            return "html", dom.rows, dom.anchor
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if len(lines) == 1 and "|" in raw and re.search(r"[;；]",raw):
        split = [line.strip() for line in re.split("[;；]",raw) if line.strip()]
        if len(split)>1 and len({line.count("|") for line in split})==1:
            lines=split
    if sum("|" in line for line in lines) >= 2:
        out = []
        for line in lines:
            if "|" not in line:
                continue
            if line.startswith("|"):
                line = line[1:]
            if line.endswith("|") and not line.endswith("\\|"):
                line = line[:-1]
            cells = [v.strip().replace(r"\|", "|") for v in re.split(r"(?<!\\)\|", line)]
            if not all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells):
                out.append(cells)
        return "markdown", out, {}
    for sep in ("\t", ",", ";"):
        sliced = [row for row in csv.reader(io.StringIO(raw), delimiter=sep) if row]
        if any(len(row)<2 for row in sliced):
            continue
        if len(sliced) > 1 and len({len(row) for row in sliced}) == 1:
            return "delimited", sliced, {}
    if len(lines) > 1:
        spaced = [re.split(r"\s{2,}", line) for line in lines]
        if min(map(len, spaced)) > 1 and len({len(row) for row in spaced}) == 1:
            return "aligned_whitespace_candidate", spaced, {}
    return "literal", [], {}


def table_object(key, source):
    if source is None:
        return {"paragraph_id": key, "error": "清单中的段落未定位，需检查 material.json 结构或缺失文件。"}
    raw = source["text"]
    def texts(tag):
        blocks = re.findall(rf"<{tag}\b[^>]*>(.*?)</{tag}\s*>",raw,re.I|re.S)
        return [" ".join(unescape(re.sub(r"<[^>]*>", " ",b)).split()) for b in blocks]
    heading = texts("caption")
    footnotes = texts("tfoot")
    if footnotes:
        source = dict(source,text=re.sub(r"<tfoot\b[^>]*>.*?</tfoot\s*>","",raw,flags=re.I|re.S))
    try:
        mode, rows, anchor = parse_grid(source)
    except (ValueError, csv.Error) as exc:
        mode, rows, anchor = "literal", [], {}
        issue = str(exc)
    else:
        issue = None
    result = {"paragraph_id": key, "source_location": source["location"], "raw": raw,
              "layout": mode, "rows": rows, "span_origin": anchor, "review": []}
    if heading:
        result["embedded_caption"]=" ".join(heading)
    if footnotes:
        result["footnotes"]=footnotes
    if mode=="html":
        head=re.search(r"<thead\b[^>]*>(.*?)</thead\s*>",raw,re.I|re.S)
        if head:
            result["header_depth"]=len(re.findall(r"<tr\b",head[1],re.I))
        else:
            html_rows=re.findall(r"<tr\b[^>]*>(.*?)</tr\s*>",raw,re.I|re.S)
            n=0
            for row in html_rows:
                if not re.search(r"<th\b",row,re.I) or re.search(r"<td\b",row,re.I):
                    break
                n+=1
            if n and n<len(rows):
                result["header_depth"]=n
    if source["table"] is not None:
        result["raw_table"] = source["table"]
    if len({len(row) for row in rows}) > 1:
        result["review"].append("行宽不齐，逐行核对跨列、表注或空白单元格。")
    if not rows or mode == "aligned_whitespace_candidate":
        result["review"].append("表结构待核对。保留逐字原文，只按可验证的切分恢复。")
    if issue:
        result["review"].append(issue)
    return result


def scope_of(case, folder):
    inline = case.get("organizer_supplied_scope") or {}
    separate = folder / "organizer-supplied-scope.json"
    file_scope = read_json(separate) if separate.is_file() else {}
    if file_scope.get("organizer_supplied_scope"):
        file_scope = file_scope["organizer_supplied_scope"]
    keys = ("required_actual_image_files", "required_literal_source_table_ids")
    for key in keys:
        if key in file_scope and key in inline and file_scope[key] != inline[key]:
            raise ValueError(f"Conflicting declared scope in case.json and {separate.name}: {key}")
    return {**inline, **file_scope}


def capture_context(index, ids):
    relevant = {}
    ordered = list(index)
    for offset, key in enumerate(ordered):
        item = index[key]
        role = " ".join(str(item["record"].get(k, "")) for k in ("kind", "type", "section", "label"))
        if re.search(r"\b(fig(?:ure)?s?\.?|table|caption|tab\.)[\s_:]*\w*|图[表\d]|表\s*\d", role + " " + item["text"], re.I):
            relevant[key] = item["text"]
        if key in ids:
            for near in ordered[max(0, offset - 1):offset + 2]:
                relevant[near] = index[near]["text"]
    return relevant
