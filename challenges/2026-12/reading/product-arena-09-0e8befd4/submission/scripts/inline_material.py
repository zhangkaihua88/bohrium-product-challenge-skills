"""Retain field coordinates for evidence embedded in a case."""

from hashlib import sha256
import json


PARAGRAPH_FIELDS = ("paragraphs", "source_paragraphs", "passages", "excerpts")
ID_FIELDS = ("paragraph_id", "passage_id", "id")
TEXT_FIELDS = ("text", "content", "excerpt")
WRAPPERS = ("paper", "document", "material", "source")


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
            for key in ("title", "authors", "year", "version", "doi", "paper_id", "data_origin",
                        "abstract", "excerpt", "text"):
                value = container.get(key)
                if type(value) in (str, int, list):
                    rendered = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
                    if rendered.strip():
                        units.append({"page": None, "method": "json_field", "json_pointer": f"{path}/{key}",
                                      "lines": rendered.splitlines()})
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
