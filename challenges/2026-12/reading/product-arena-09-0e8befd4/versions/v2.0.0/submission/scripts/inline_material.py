"""Retain field coordinates for evidence embedded in a case."""

from hashlib import sha256
import json


PARAGRAPH_FIELDS = ("paragraphs", "source_paragraphs", "passages", "excerpts", "sections")
ID_FIELDS = ("paragraph_id", "passage_id", "id")
TEXT_FIELDS = ("text", "content", "excerpt", "body", "passage")
WRAPPERS = ("paper", "document", "material", "source", "article")


def embedded_units(case):
    containers = [("", case)] + [(f"/{key}", case[key]) for key in WRAPPERS
                                  if isinstance(case.get(key), dict)]
    units = []
    for path, container in containers:
        for key in PARAGRAPH_FIELDS:
            material = container.get(key)
            if not isinstance(material, list):
                continue
            for index, value in enumerate(material):
                pointer = f"{path}/{key}/{index}"
                if isinstance(value, str) and value.strip():
                    units.append({"page": None, "method": "json_field", "json_pointer": pointer,
                                  "lines": value.splitlines()})
                elif isinstance(value, dict):
                    text_key = next((name for name in TEXT_FIELDS if isinstance(value.get(name), str)
                                     and value[name].strip()), None)
                    if text_key:
                        row = {"page": None, "method": "json_field", "json_pointer": f"{pointer}/{text_key}",
                               "lines": value[text_key].splitlines()}
                        label = next((value[name] for name in ID_FIELDS if isinstance(value.get(name), str)
                                      and value[name].strip()), None)
                        if label:
                            row["paragraph_id"] = label
                        if isinstance(value.get("section"), str):
                            row["section"] = value["section"]
                        units.append(row)
        if path:
            for key in ("abstract", "excerpt", "text", "full_text"):
                value = container.get(key)
                if isinstance(value, str) and value.strip():
                    units.append({"page": None, "method": "json_field", "json_pointer": f"{path}/{key}",
                                  "lines": value.splitlines()})
        if path or any(name in container for name in PARAGRAPH_FIELDS):
            # Index explicitly identified bibliographic fields, never the question or expected answer.
            fields = ("title", "authors", "year", "version", "doi", "paper_id", "data_origin")
            sub = next((name for name in ("metadata", "source_metadata", "paper_metadata")
                        if isinstance(container.get(name), dict)), None)
            for key in fields:
                parent = sub if sub and key in container[sub] else None
                if not path and not parent and key in ("title", "version"):
                    continue
                prefix = f"{path}/{parent}" if parent else path
                value = (container[parent] if parent else container).get(key)
                if type(value) in (str, int, list):
                    rendered = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
                    if rendered.strip():
                        units.append({"page": None, "method": "json_field", "json_pointer": f"{prefix}/{key}",
                                      "bibliography": key, "lines": rendered.splitlines()})
    return units


def add_inline_material(index, case_path, case):
    units = embedded_units(case)
    if not units:
        return
    digest = sha256(case_path.read_bytes()).hexdigest()
    record = {"ref": "case.json", "source_id": "src-" + digest[:20],
              "sha256": digest, "format": "json", "state": "readable",
              "extractor": "case-fields", "units": units, "issues": []}
    index["sources"] = sorted([source for source in index["sources"] if source["ref"] != "case.json"] + [record],
                              key=lambda row: row["ref"])


def inline_metadata(case, index, provided):
    """Copy only a single work's explicitly supplied fields and produce replayable field citations."""
    materials = next((s for s in index["sources"] if s["ref"] == "case.json"
                      and s.get("extractor") == "case-fields"), None)
    if not materials or not isinstance(provided, dict):
        return provided
    entries = [u for u in materials["units"] if u.get("bibliography")]
    parents = {u["json_pointer"].rsplit("/", 1)[0] for u in entries}
    roots = {u["json_pointer"].split("/")[1] for u in materials["units"]
             if u["json_pointer"].split("/")[1] in WRAPPERS}
    if len(parents) != 1 or len(roots) > 1 or not isinstance(provided.get("case.json", {}), dict):
        return provided
    data = dict(provided.get("case.json", {}))
    evidence = list(data.get("metadata_evidence") or [])
    for unit in entries:
        key = unit["bibliography"]
        value = case
        for part in unit["json_pointer"].split("/")[1:]:
            value = value[part]
        if key == "authors" and (not isinstance(value, list) or not all(isinstance(x, str) for x in value)):
            continue
        if key == "year" and isinstance(value, str) and value.isdecimal() and len(value) == 4:
            value = int(value)
        if key == "paper_id":
            key, value = "identifiers", {"paper_id": str(value)}
        if key == "version" and type(value) is int:
            value = str(value)
        if not value or (key in data and data[key] != value):
            continue
        data[key] = value
        if not any(isinstance(e, dict) and key in e.get("fields", []) for e in evidence):
            evidence.append({"fields":[key], "json_pointer":unit["json_pointer"],
                             "quote":" ".join(unit["lines"])})
    data["metadata_evidence"] = evidence
    return {**provided, "case.json":data}
