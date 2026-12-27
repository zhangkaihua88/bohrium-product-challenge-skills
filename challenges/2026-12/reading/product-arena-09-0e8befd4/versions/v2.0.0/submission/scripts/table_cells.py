"""Resolve a declared table cell from the original physical rows."""

import csv
import re

from source_index import normalize


def split_row(text, separator):
    if separator == "markdown":
        if not text.strip().startswith("|") or not text.strip().endswith("|"):
            raise ValueError("The cited Markdown table row needs leading and trailing pipes")
        return [normalize(part.replace(r"\|", "|")) for part in re.split(r"(?<!\\)\|", text.strip()[1:-1])]
    try:
        return [normalize(part) for part in next(csv.reader([text], delimiter=separator, strict=True))]
    except csv.Error as error:
        raise ValueError("The selected table needs intact single-line records") from error


def box(coordinates):
    return [round(value, 2) for value in coordinates] if coordinates is not None else None


def locate_pdf_tables(path, page_number):
    import fitz

    with fitz.open(path) as document:
        if not 1 <= page_number <= document.page_count:
            raise ValueError("Physical PDF page is outside the source")
        page = document[page_number - 1]
        tables = []
        for entity in page.find_tables().tables:
            matrix = entity.extract()
            headers = [normalize(value or "") for value in entity.header.names]
            if not headers or len(matrix) > 250 or len(headers) > 60:
                continue
            rows, last = [], {}
            start = 0 if entity.header.external else 1
            for position in range(start, len(matrix)):
                values = matrix[position]
                dimensions = entity.rows[position].cells
                if len(values) != len(headers) or len(dimensions) != len(headers):
                    continue
                top = max((cell[1] for cell in dimensions if cell is not None), default=0)
                cells = []
                for i, value in enumerate(values):
                    coords = dimensions[i]
                    cell = {"value": normalize(value or ""), "bbox": box(coords)}
                    if coords is not None:
                        last[i] = cell
                    elif i in last and last[i]["bbox"][3] > top + 0.1:
                        cell = {**last[i], "spanning": True}
                    cells.append(cell)
                rows.append({"number": len(rows) + 1, "cells": cells})
            if rows:
                tables.append({"page": page_number, "number": len(tables) + 1, "columns": headers,
                               "bbox": box(entity.bbox), "header_bbox": box(entity.header.bbox), "rows": rows})
    return tables


def pdf_cell(source, selection):
    page, table, row, column = (selection.get(key) for key in ("page", "table", "row_index", "column_index"))
    if any(type(value) is not int or value < 1 for value in (page, table, row, column)):
        raise ValueError("PDF cell page, table, row_index and column_index must be positive integers")
    tables = source.get("pdf_tables", {}).get(str(page), [])
    if table > len(tables) or row > len(tables[table - 1]["rows"]):
        raise ValueError("Selected PDF table or data row is missing. Run the table command on the physical page.")
    selected = tables[table - 1]
    cells = selected["rows"][row - 1]["cells"]
    if column > len(cells) or not cells[column - 1]["value"] or not cells[column - 1]["bbox"]:
        raise ValueError("Selected PDF cell is empty, out of bounds or lacks physical coordinates")
    labels = selection.get("row", {})
    if not isinstance(labels, dict) or any(
        not isinstance(key, str) or not isinstance(value, str) or selected["columns"].count(normalize(key)) != 1
        or normalize(value) != cells[selected["columns"].index(normalize(key))]["value"]
        for key, value in labels.items()
    ):
        raise ValueError("Claimed row labels differ from the selected physical data row")
    value = cells[column - 1]["value"]
    return {"page": page, "table": table, "row_index": row, "column_index": column, "row": labels,
            "column": selected["columns"][column - 1], "value": value, "bbox": cells[column - 1]["bbox"],
            "header_bbox": selected["header_bbox"], "table_bbox": selected["bbox"],
            "header_quote": " | ".join(selected["columns"]), "row_values": [c["value"] for c in cells],
            "row_quote": value}


def markdown_blocks(lines):
    for index in range(1, len(lines) - 1):
        delimiter = lines[index].strip()
        if delimiter.startswith("|") and delimiter.endswith("|"):
            parts = split_row(delimiter, "markdown")
            if parts and all(re.fullmatch(r":?-{3,}:?", part) for part in parts):
                yield index, index + 2


def read_cell(source, selection):
    if not isinstance(selection, dict):
        raise ValueError("cell must be an object")
    if source["format"] == "pdf":
        return pdf_cell(source, selection)
    selected = selection.get("row")
    column = selection.get("column")
    header_line = selection.get("header_line", 1)
    row_line = selection.get("row_line")
    if not isinstance(column, str) or not column.strip():
        raise ValueError("cell.column requires the column title as printed")
    if not isinstance(selected, dict) or not selected or any(
        not isinstance(key, str) or not isinstance(value, str) for key, value in selected.items()
    ):
        raise ValueError("cell.row requires at least one exact header-to-row-label string")
    if type(header_line) is not int or header_line < 1:
        raise ValueError("cell.header_line must be a positive original line number")
    if row_line is not None and (type(row_line) is not int or row_line <= header_line):
        raise ValueError("cell.row_line must be after the header")
    formats = {"csv": ",", "tsv": "\t", "md": "markdown"}
    if source["format"] not in formats or len(source["units"]) != 1:
        raise ValueError("Structured cell selection requires a CSV, TSV or pipe-delimited Markdown table")
    unit = source["units"][0]
    separator = formats[source["format"]]
    lines = unit["lines"]
    if header_line > len(lines):
        raise ValueError("Table header line is outside the material")
    first_row = header_line + 1
    if separator == "markdown":
        block = next((block for block in markdown_blocks(lines) if block[0] == header_line), None)
        if block is None:
            raise ValueError("The cited header does not precede a Markdown alignment row")
        first_row = block[1]
    headings = split_row(lines[header_line - 1], separator)
    if len(set(headings)) != len(headings) or any(not field for field in headings):
        raise ValueError("Cell binding requires distinct nonempty headers")
    key = {normalize(name): normalize(value) for name, value in selected.items()}
    column = normalize(column)
    if column not in headings or any(name not in headings or not value for name, value in key.items()):
        raise ValueError("The selected column or row key does not exist in this table")
    indexes = {headings.index(name): value for name, value in key.items()}
    column_index = headings.index(column)
    matches = []
    for number, line in enumerate(lines[first_row - 1:], first_row):
        if separator == "markdown" and not (line.strip().startswith("|") and line.strip().endswith("|")):
            break
        row = split_row(line, separator)
        if len(row) != len(headings) or (row_line is not None and row_line != number):
            continue
        if all(row[index] == value for index, value in indexes.items()):
            matches.append((number, row[column_index]))
    if len(matches) != 1:
        raise ValueError(f"Table selection expected one row, found {len(matches)}. Check row keys or row_line.")
    number, value = matches[0]
    if not value:
        raise ValueError("The selected table cell is empty")
    return {"header_line": header_line, "row_line": number, "row": key, "column": column, "value": value,
            "row_values":split_row(lines[number-1], separator),
            "header_quote": normalize(lines[header_line - 1]), "row_quote": normalize(lines[number - 1])}
