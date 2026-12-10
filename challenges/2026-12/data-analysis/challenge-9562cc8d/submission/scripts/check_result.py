#!/usr/bin/env python3
"""Read a delivered bundle back and rederive figure statistics without the plotting code."""
from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import json
import math
import re
import statistics as stats
import sys
from pathlib import Path
from xml.etree import ElementTree


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _path(out, value):
    path = (out / value).resolve()
    if not path.is_relative_to(out) or not path.is_file():
        raise ValueError(f"Missing or out-of-bundle path {value}")
    return path


def _equal(actual, expected):
    if expected is None or actual is None:
        return expected is actual
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) == len(expected) and all(
            _equal(left, right) for left, right in zip(actual, expected)
        )
    return math.isclose(actual, expected, rel_tol=1e-8, abs_tol=1e-10)


def _ranks(values):
    ordered = sorted(values)
    return [(bisect.bisect_left(ordered, item) + bisect.bisect_right(ordered, item) + 1) / 2 for item in values]


def _correlation(xs, ys, method):
    if method == "none" or len(xs) < 3 or len(set(xs)) < 2 or len(set(ys)) < 2:
        return None
    if method == "spearman":
        xs, ys = _ranks(xs), _ranks(ys)
    return stats.correlation(xs, ys)


def _fit_matches(xs, ys, fit):
    if not fit:
        return True
    slope, intercept = stats.linear_regression(xs, ys)
    bounds = [min(xs), max(xs)]
    return (_equal(fit["slope"], slope) and _equal(fit["intercept"], intercept)
            and _equal(fit["x_endpoints"], bounds)
            and _equal(fit["y_endpoints"], [slope * value + intercept for value in bounds]))


def _quartile(values, fraction):
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    i = int(position)
    return ordered[i] + (position - i) * (ordered[min(i + 1, len(ordered) - 1)] - ordered[i])


def _panel_errors(panel, rows):
    kind, x, y = (panel.get(key) for key in ("type", "x", "y"))
    ids = panel["source_rows"]
    if len(ids) != len(set(ids)) or any(key not in rows for key in ids):
        return ["Invalid source row positions"]
    errors = []
    if not panel.get("artist_ok"):
        errors.append("Producer detected an artist/data mismatch")
    groups = panel.get("groups", [])
    group_name = x if kind in {"box_strip", "bar_count", "bar_mean_err"} else panel.get("group")
    if groups:
        group_ids = [key for group in groups for key in group["source_rows"]]
        if len(group_ids) != len(ids) or set(group_ids) != set(ids):
            errors.append("Group source rows do not partition the plotted rows")
        for group in groups:
            members = [rows[key] for key in group["source_rows"]]
            count = len(members)
            if count != group["n"] or (group_name and any(row[group_name] != group["label"] for row in members)):
                errors.append(f"Wrong group membership or count for {group['label']}")
            if kind == "bar_count":
                size = count / len(ids) if panel["normalized"] else count
                if not _equal(group["value"], size) or panel["denominator"] != len(ids):
                    errors.append(f"Wrong bar size or denominator for {group['label']}")
                continue
            values = [float(row[y]) for row in members]
            if kind in {"box_strip", "bar_mean_err"}:
                q1, median, q3 = (_quartile(values, fraction) for fraction in (0.25, 0.5, 0.75))
                within = [value for value in values if q1 - 1.5 * (q3 - q1) <= value <= q3 + 1.5 * (q3 - q1)]
                mean = stats.mean(values)
                sd = stats.stdev(values) if count > 1 else None
                expected = [mean, sd, q1, median, q3, min([q1, *within]), max([q3, *within])]
                actual = [group[key] for key in ("mean", "sd", "q1", "med", "q3", "whislo", "whishi")]
                if not _equal(actual, expected):
                    errors.append(f"Wrong mean, SD, quartile or whisker for {group['label']}")
                if kind == "bar_mean_err":
                    error = panel["error_definition"]
                    half = None
                    if sd is not None and error != "none":
                        half = sd if error == "sd" else sd / math.sqrt(count)
                        if error == "ci95":
                            from scipy.stats import t

                            half *= float(t.ppf(0.975, count - 1))
                    bounds = [mean - half, mean + half] if half is not None else None
                    if not _equal(group["error_bounds"], bounds):
                        errors.append(f"Wrong error bar for {group['label']}")
            elif kind == "scatter":
                xs = [float(row[x]) for row in members]
                if not _equal(group["r"], _correlation(xs, values, panel["correlation"])) or not _fit_matches(xs, values, group["fit"]):
                    errors.append(f"Wrong correlation or fit for {group['label']}")
            elif kind == "line":
                if not _equal(group["y_values"], values):
                    errors.append(f"Wrong time-series values for {group['label']}")
                if panel["axis_scales"]["x"] == "log" or all(_is_float(row[x]) for row in members):
                    xs = [float(row[x]) for row in members]
                    if xs != sorted(set(xs)) or not _equal(list(map(float, group["x_values"])), xs):
                        errors.append(f"Wrong time-series order for {group['label']}")
                elif group["x_values"] != sorted(set(group["x_values"])):
                    errors.append(f"Date values were not strictly increasing for {group['label']}")
    if kind == "scatter" and panel["pooled_fit"]:
        if not _fit_matches([float(rows[key][x]) for key in ids], [float(rows[key][y]) for key in ids], panel["pooled_fit"]):
            errors.append("Wrong pooled fit")
    if kind == "hist":
        edges = panel["edges"]
        counted = [0] * (len(edges) - 1)
        for key in ids:
            value = float(rows[key][y])
            if edges[0] <= value <= edges[-1]:
                counted[min(len(counted) - 1, bisect.bisect_right(edges, value) - 1)] += 1
        if counted != panel["counts"] or panel["range_excluded"] != len(ids) - sum(counted):
            errors.append("Wrong histogram counts or range exclusions")
    if kind == "corr_heatmap":
        columns = panel["columns"]
        scope = list(rows.values())
        if panel["missing_policy"] == "listwise":
            scope = [row for row in scope if all(row[column] != "" for column in columns)]
        for i, a in enumerate(columns):
            for j, b in enumerate(columns):
                paired = [(float(row[a]), float(row[b])) for row in scope if row[a] != "" and row[b] != ""]
                xs, ys = zip(*paired) if paired else ([], [])
                if panel["pairwise_n"][i][j] != len(paired) or not _equal(
                    panel["matrix"][i][j], _correlation(xs, ys, panel["method"])
                ):
                    errors.append(f"Wrong heatmap cell for {a} / {b}")
        if panel["color_limits"] != [-1.0, 1.0]:
            errors.append("Correlation color limits are incorrect")
    if kind not in {"corr_heatmap", "line"}:
        required = [column for column in (x, y, group_name) if column]
        expected = {
            key for key, row in rows.items()
            if all(row[column] != "" for column in required)
            and all(panel["axis_scales"][axis] != "log" or float(row[panel[axis]]) > 0 for axis in ("x", "y"))
        }
        if set(ids) != expected:
            errors.append("The plotted sample does not match the recorded per-panel inclusion rules")
    return errors


def _is_float(value):
    try:
        float(value)
    except ValueError:
        return False
    return True


def check(result_path, out, min_dpi=300):
    from PIL import Image

    report = {"checks": [], "failures": []}

    def add(name, passed, detail=""):
        report["checks"].append({"check": name, "passed": bool(passed), "detail": detail})
        if not passed:
            report["failures"].append(name)

    try:
        data = _read(result_path)
        canonical = data["canonical"]
        fields = data["output_contract_echo"]
        add("case identifier", data.get("case_id") not in (None, "") and canonical["case_id"] == data["case_id"])
        add("complete run", data.get("status") == "complete", data.get("status"))
        add("contract fields", all(key in data for key in fields["fields"]) and not fields["missing_required"],
            fields["missing_required"])
        manifest = _read(_path(out, canonical["run_manifest"]["path"]))
        for name, expected in manifest["sha256"].items():
            add(f"sha256 {name}", _sha(_path(out, name)) == expected)
        source = canonical["sources"][0]
        add("raw snapshot", _sha(_path(out, source["snapshot"])) == source["sha256"])
        table = canonical["cleaned_data"]
        with _path(out, table["path"]).open(encoding="utf-8", newline="") as stream:
            records = list(csv.DictReader(stream))
        rows = {int(record[table["row_key"]]): record for record in records}
        add("analysed row count", len(rows) == len(records) == table["rows"] == canonical["statistics"]["n_rows_analysed"])
        for name, summary in canonical["statistics"]["numeric_summary"].items():
            values = [float(record[name]) for record in records if record[name] != ""]
            add(f"numeric summary {name}", summary["n"] == len(values) and _equal(summary["mean"], stats.mean(values)))
        ledger = _read(_path(out, canonical["panel_values"]["path"]))
        expected_panels = [letter for figure in canonical["figures"] for letter in figure["element_ids"]]
        add("panel coverage", bool(ledger) and [panel["panel"] for panel in ledger] == expected_panels)
        for panel in ledger:
            errors = _panel_errors(panel, rows)
            add(f"panel {panel['panel']} {panel['type']}", not errors, errors)
        for figure in canonical["figures"]:
            name, width = figure["id"], figure["export"]["width_mm"]
            with Image.open(_path(out, figure["png"])) as image:
                dpi = image.info.get("dpi", [0, 0])
                observed_mm = image.width * 25.4 / dpi[0] if dpi[0] else 0
                image.verify()
            add(f"{name} raster dimensions", min(dpi) >= min_dpi - 0.05 and abs(observed_mm - width) <= 0.15,
                {"width_mm": observed_mm, "dpi": dpi})
            with Image.open(_path(out, figure["grayscale_preview"])) as gray:
                add(f"{name} grayscale preview", gray.mode == "L")
            pdf = _path(out, figure["pdf"]).read_bytes()
            box = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)", pdf)
            add(f"{name} vector page and embedded font",
                pdf.startswith(b"%PDF-") and bool(box)
                and abs(float(box.group(1)) * 25.4 / 72 - width) < 0.03
                and b"/Subtype /Type3" not in pdf and (b"/FontFile2" in pdf or b"/FontFile3" in pdf))
            svg = ElementTree.parse(_path(out, figure["svg"]))
            add(f"{name} editable SVG labels", bool(svg.findall(".//{http://www.w3.org/2000/svg}text")))
            caption = _path(out, figure["caption_path"]).read_text(encoding="utf-8")
            add(f"{name} caption", caption.strip() == figure["caption"].strip()
                and all(f"({panel})" in caption for panel in figure["element_ids"])
                and source["path"] in caption)
    except (OSError, ValueError, KeyError, TypeError, ImportError, ZeroDivisionError) as error:
        add("bundle readback", False, f"{type(error).__name__}: {error}")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", default="/app/output/result.json")
    parser.add_argument("--out", default="/app/output")
    parser.add_argument("--min-dpi", type=int, default=300)
    args = parser.parse_args()
    report = check(Path(args.result).resolve(), Path(args.out).resolve(), args.min_dpi)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
