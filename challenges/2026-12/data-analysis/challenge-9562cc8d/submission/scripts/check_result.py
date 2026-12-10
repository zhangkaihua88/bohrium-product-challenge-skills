#!/usr/bin/env python3
"""Read a delivered bundle back and rederive figure statistics without the plotting code."""
from __future__ import annotations

import argparse
import bisect
from collections import defaultdict
import csv
import hashlib
import json
import math
import re
import statistics as stats
import subprocess
import sys
import tempfile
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


def _check_comparison(panel, rows, eligible):
    from contrasts import compare_means, comparison_spec, pair_positions

    comparison = panel["comparison"]
    method, labels, pair = comparison_spec(comparison)
    x, y = panel["x"], panel["y"]
    errors = []
    if pair:
        pairing = [(key, rows[key][x], rows[key][pair]) for key in sorted(eligible)]
        identities, matched, unmatched = pair_positions(pairing, labels)
        if (comparison.get("pair_source_rows") != matched or comparison.get("pair_ids") != identities
                or comparison.get("unmatched_source_rows") != unmatched):
            errors.append("Pair identities, source positions or unmatched records differ")
        values = [[float(rows[key][y]) for key in group] for group in matched]
        if "pair_values" in comparison:
            expected_pairs = [
                {"id": label, "reference_source_row": ia, "target_source_row": ib,
                 "reference_value": a, "target_value": b, "difference": b - a}
                for label, ia, ib, a, b in zip(identities, *matched, *values)
            ]
            expected_unmatched = [
                {"id": rows[key][pair], "group": rows[key][x], "value": float(rows[key][y]), "source_row": key}
                for key in unmatched
            ]
            if comparison["pair_values"] != expected_pairs or comparison["unmatched_observations"] != expected_unmatched:
                errors.append("Pair and unmatched tables differ from the source observations")
        eligible = set(matched[0] + matched[1])
    else:
        values = []
        unit = panel.get("unit")
        for label in labels:
            members = [rows[key] for key in sorted(eligible) if rows[key][x] == label]
            if unit:
                units = defaultdict(list)
                for row in members:
                    units[row[unit]].append(float(row[y]))
                values.append([stats.mean(values) for values in units.values()])
            else:
                values.append([float(row[y]) for row in members])
    expected = compare_means(method, *values)
    numerical = ("n_by_group", "n_pairs", "difference", "standard_error", "df", "t", "p_value", "ci95")
    if comparison["status"] != expected["status"] or any(
        not _equal(comparison.get(key), expected.get(key)) for key in numerical
    ):
        errors.append("Contrast sample, signed change, confidence interval or p-value differs from source")
    return errors, eligible


def _panel_errors(panel, rows):
    kind, x, y = (panel.get(key) for key in ("type", "x", "y"))
    ids = panel["source_rows"]
    if len(ids) != len(set(ids)) or any(key not in rows for key in ids):
        return ["Invalid source row positions"]
    errors = []
    if not panel.get("artist_ok"):
        errors.append("Producer detected an artist/data mismatch")
    groups = panel.get("groups", [])
    group_name = x if kind in {"box_strip", "bar_count", "bar_mean_err", "point_interval"} else panel.get("group")
    if groups:
        group_ids = [key for group in groups for key in group["source_rows"]]
        if len(group_ids) != len(ids) or set(group_ids) != set(ids):
            errors.append("Group source rows do not partition the plotted rows")
        for group in groups:
            members = [rows[key] for key in group["source_rows"]]
            count = len(members)
            if count != group.get("n_observations", group["n"]) or (
                group_name and any(row[group_name] != group["label"] for row in members)
            ):
                errors.append(f"Wrong group membership or count for {group['label']}")
            if kind == "bar_count":
                size = count / len(ids) if panel["normalized"] else count
                if not _equal(group["value"], size) or panel["denominator"] != len(ids):
                    errors.append(f"Wrong bar size or denominator for {group['label']}")
                continue
            values = [float(row[y]) for row in members]
            if kind in {"box_strip", "bar_mean_err", "point_interval"}:
                if panel.get("unit"):
                    units = group["units"]
                    unit_ids = [key for unit in units for key in unit["source_rows"]]
                    if sorted(unit_ids) != sorted(group["source_rows"]):
                        errors.append("Unit source rows do not partition the group")
                    values = []
                    labels = set()
                    for unit in units:
                        unit_members = [rows[key] for key in unit["source_rows"]]
                        mean_value = stats.mean(float(row[y]) for row in unit_members)
                        if unit["label"] in labels or any(row[panel["unit"]] != unit["label"] for row in unit_members) or (
                            not _equal(unit["mean"], mean_value)
                        ):
                            errors.append(f"Wrong unit membership or mean for {unit['label']}")
                        labels.add(unit["label"])
                        values.append(mean_value)
                    count = len(values)
                    if count != group["n"]:
                        errors.append("Incorrect statistical unit count")
                q1, median, q3 = (_quartile(values, fraction) for fraction in (0.25, 0.5, 0.75))
                within = [value for value in values if q1 - 1.5 * (q3 - q1) <= value <= q3 + 1.5 * (q3 - q1)]
                mean = stats.mean(values)
                sd = stats.stdev(values) if count > 1 else None
                expected = [mean, sd, q1, median, q3, min([q1, *within]), max([q3, *within])]
                actual = [group[key] for key in ("mean", "sd", "q1", "med", "q3", "whislo", "whishi")]
                if not _equal(actual, expected):
                    errors.append(f"Wrong mean, SD, quartile or whisker for {group['label']}")
                if kind != "box_strip":
                    error = panel["error_definition"]
                    half = None
                    if sd is not None and error != "none":
                        half = sd if error == "sd" else sd / math.sqrt(count)
                        if error == "ci95":
                            from intervals import critical_t95

                            half *= critical_t95(count - 1)
                    bounds = [mean - half, mean + half] if half is not None else None
                    if not _equal(group["error_bounds"], bounds):
                        errors.append(f"Wrong error bar for {group['label']}")
            elif kind == "scatter":
                xs = [float(row[x]) for row in members]
                method = "none" if group_name and panel.get("correlation_scope") == "pooled" else panel["correlation"]
                if not _equal(group["r"], _correlation(xs, values, method)) or not _fit_matches(xs, values, group["fit"]):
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
                gaps = group.get("gap_source_rows", [])
                if set(gaps).intersection(ids) or any(
                    key not in rows or (group_name and rows[key][group_name] != group["label"])
                    or (rows[key][y] != "" and not (
                        panel["axis_scales"]["y"] == "log" and float(rows[key][y]) <= 0
                    )) for key in gaps
                ):
                    errors.append(f"Invalid absent-value gaps for {group['label']}")
    if kind == "scatter" and panel["pooled_fit"]:
        if not _fit_matches([float(rows[key][x]) for key in ids], [float(rows[key][y]) for key in ids], panel["pooled_fit"]):
            errors.append("Wrong pooled fit")
    if kind == "scatter" and panel.get("correlation_scope") in {"pooled", "both"} and group_name:
        pooled = _correlation([float(rows[key][x]) for key in ids], [float(rows[key][y]) for key in ids], panel["correlation"])
        if not _equal(panel.get("pooled_r"), pooled):
            errors.append("Wrong pooled correlation")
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
        scope = rows
        if panel["missing_policy"] == "listwise":
            scope = {key: row for key, row in rows.items() if all(row[column] != "" for column in columns)}
        for i, a in enumerate(columns):
            for j, b in enumerate(columns):
                paired = [(float(row[a]), float(row[b])) for row in scope.values() if row[a] != "" and row[b] != ""]
                xs, ys = zip(*paired) if paired else ([], [])
                if panel["pairwise_n"][i][j] != len(paired) or not _equal(
                    panel["matrix"][i][j], _correlation(xs, ys, panel["method"])
                ):
                    errors.append(f"Wrong heatmap cell for {a} / {b}")
        if panel["color_limits"] != [-1.0, 1.0]:
            errors.append("Correlation color limits are incorrect")
        if "column_source_rows" in panel:
            members = {column: [key for key, row in scope.items() if row[column] != ""] for column in columns}
            union = sorted({key for group in members.values() for key in group})
            if panel["column_source_rows"] != members or ids != union or panel["n"] != len(union):
                errors.append("Heatmap source-row membership or population does not match the input")
    if kind not in {"corr_heatmap", "line"}:
        comparison = panel.get("comparison")
        pair = comparison.get("pair") if comparison else None
        required = [column for column in (x, y, group_name, panel.get("unit"), pair) if column]
        expected = {
            key for key, row in rows.items()
            if all(row[column] != "" for column in required)
            and all(panel["axis_scales"][axis] != "log" or float(row[panel[axis]]) > 0 for axis in ("x", "y"))
        }
        if comparison:
            problems, expected = _check_comparison(panel, rows, expected)
            errors.extend(problems)
        if set(ids) != expected:
            errors.append("The plotted sample does not match the recorded per-panel inclusion rules")
    return errors


def _is_float(value):
    try:
        float(value)
    except ValueError:
        return False
    return True


def _read_source_decisions(out, canonical):
    from case_io import data_dictionary, load_table, prepare_table, read_object
    from contract import load_contract

    code = canonical["code"]
    root = (out / "code/input").resolve()
    case_path = _path(out, code["case_snapshot"])
    case = read_object(case_path)
    plan = read_object(_path(out, code["plan"]))
    raw, location, _ = load_table(case, plan, root, case_path)
    dictionary, _ = data_dictionary(case, plan, root, raw)
    clean, decisions = prepare_table(raw, dictionary, plan.get("cleaning", {}), plan.get("panels", []))
    contract, _ = load_contract(case, root)
    return case, plan, contract, location, clean, decisions


def _replay(out, canonical, add):
    entry = Path(__file__).resolve().with_name("viz_case.py")
    provenance = canonical["code"]
    args = [
        sys.executable, str(entry), "--case", str(_path(out, provenance["case_snapshot"])),
        "--input", str(out / "code/input"), "--plan", str(_path(out, provenance["plan"])),
    ]
    with tempfile.TemporaryDirectory(prefix="viz-readback-") as temp:
        work = Path(temp)
        process = subprocess.run([*args, "--work", str(work / "work"), "--out", str(work / "output"),
                                  "--journal", provenance.get("journal", "nature"), "--lang", provenance.get("lang", "auto")],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        add("replayed from captured input and plan", process.returncode == 0, process.stdout.strip()[-400:])
        if process.returncode != 0:
            return
        rels = [canonical["cleaned_data"]["path"], canonical["panel_values"]["path"]]
        for panel in canonical.get("elements", []):
            comparison = panel.get("comparison") or {}
            rels.extend(comparison[key] for key in ("pair_values_path", "unmatched_observations_path") if key in comparison)
        for figure in canonical["figures"]:
            rels.extend(figure[key] for key in ("png", "pdf", "svg", "tiff", "caption_path") if key in figure)
        for relative in rels:
            regenerated = work / "output" / relative
            add(f"replay {relative}", regenerated.is_file() and _sha(regenerated) == _sha(_path(out, relative)))


def _svg_fill(element, default):
    style = dict(part.strip().split(":", 1) for part in element.get("style", "").split(";") if ":" in part)
    return style.get("fill", element.get("fill", default)).strip().lower()


def _svg_heatmap_errors(svg, panel, minimum_pt):
    from matplotlib import colormaps
    from matplotlib.colors import to_hex

    from charts import correlation_label, text_contrast

    namespace = "{http://www.w3.org/2000/svg}"
    prefix = f"viz-{panel['panel']}"
    nodes = {node.get("id"): node for node in svg.iter() if node.get("id")}
    mesh = nodes.get(prefix + "-heatmap-cells")
    cells = [] if mesh is None else mesh.findall(namespace + "path")
    matrix = panel["matrix"]
    if len(cells) != len(matrix)**2:
        return ["The SVG needs one editable path per heatmap cell"]
    palette = colormaps[panel["cmap"]]
    errors = []
    for i, row in enumerate(matrix):
        for j, value in enumerate(row):
            fill = _svg_fill(cells[i * len(matrix) + j], "")
            expected = "#e2e2e2" if value is None else to_hex(palette((value + 1) / 2))
            if fill != expected:
                errors.append(f"Cell {i},{j} has a different fill from the mapped coefficient")
            if panel["annotate"] or value is None:
                anchor = nodes.get(f"{prefix}-cell-{i}-{j}")
                text = None if anchor is None else anchor.find(namespace + "text")
                if text is None or "".join(text.itertext()) != correlation_label(value):
                    errors.append(f"Cell {i},{j} lacks the correct signed editable label")
                else:
                    size = re.search(r"\bfont(?:-size)?:[^;]*?(\d+(?:\.\d+)?)px\b", text.get("style", ""))
                    if not size or float(size.group(1)) < minimum_pt - 0.01:
                        errors.append(f"Cell {i},{j} label is smaller than the requested publication size")
                    if fill.startswith("#") and text_contrast(_svg_fill(text, "#000000"), fill) < 4.5:
                        errors.append(f"Cell {i},{j} label contrast is below 4.5:1")
    return errors


def check(result_path, out, min_dpi=300, *, replay=False):
    from PIL import Image

    report = {"checks": [], "failures": []}

    def add(name, passed, detail=""):
        report["checks"].append({"check": name, "passed": bool(passed), "detail": detail})
        if not passed:
            report["failures"].append(name)

    try:
        data = _read(result_path)
        envelope = data if "canonical" in data and "output_contract_echo" in data else _read(_path(out, "run-evidence.json"))
        canonical = envelope["canonical"]
        fields = envelope["output_contract_echo"]
        add("case identifier", data.get("case_id") not in (None, "") and canonical["case_id"] == data["case_id"])
        add("complete run", canonical.get("status") == "complete", data.get("status"))
        add("contract fields", all(key in data for key in fields["resolved"]) and not fields["missing_required"],
            fields["missing_required"])
        manifest = _read(_path(out, canonical["run_manifest"]["path"]))
        for name, expected in manifest["sha256"].items():
            add(f"sha256 {name}", _sha(_path(out, name)) == expected)
        source = canonical["sources"][0]
        add("raw snapshot", _sha(_path(out, source["snapshot"])) == source["sha256"])
        table = canonical["cleaned_data"]
        table_file = _path(out, table["path"])
        if "case_snapshot" in canonical.get("code", {}):
            from contract import closed_properties, resolve_result, result_document

            case, plan, spec, location, clean, decisions = _read_source_decisions(out, canonical)
            reconstructed = resolve_result(case, canonical, plan.get("field_map", {}), spec)
            declarations = reconstructed["output_contract_echo"]
            document = result_document(reconstructed, spec)
            mismatched = [key for key in declarations["fields"] if (key in data) != (key in document)
                          or data.get(key) != document.get(key)]
            if closed_properties(spec) is not None:
                mismatched.extend(sorted(set(data) - set(document)))
            add("case contract from the captured input",
                declarations.get("schema_recognized") and not declarations["missing_required"] and not mismatched,
                {"schema_recognized": declarations.get("schema_recognized"),
                 "missing_required": declarations["missing_required"], "mismatched_fields": mismatched})
            add("cleaned values and source row decisions",
                location["rows"] == source["rows"] and location["sha256"] == source["sha256"]
                and table_file.read_bytes() == clean.to_csv(lineterminator="\n").encode("utf-8")
                and decisions["removed_source_rows"] == canonical["cleaning"]["removed_source_rows"]
                and decisions["filtered_source_rows"] == canonical["cleaning"].get("filtered_source_rows", []))
        with table_file.open(encoding="utf-8", newline="") as stream:
            records = list(csv.DictReader(stream))
        rows = {int(record[table["row_key"]]): record for record in records}
        add("analysed row count", len(rows) == len(records) == table["rows"] == canonical["statistics"]["n_rows_analysed"])
        for name, summary in canonical["statistics"]["numeric_summary"].items():
            values = [float(record[name]) for record in records if record[name] != ""]
            add(f"numeric summary {name}", summary["n"] == len(values) and _equal(summary["mean"], stats.mean(values)))
        ledger = _read(_path(out, canonical["panel_values"]["path"]))
        expected_panels = [letter for figure in canonical["figures"] for letter in figure["element_ids"]]
        add("panel coverage", bool(ledger) and [panel["panel"] for panel in ledger] == expected_panels)
        if "case_snapshot" in canonical.get("code", {}):
            requests = {panel["id"]: panel for panel in plan["panels"]}
            mismatched = []
            for panel in ledger:
                request = requests.get(panel["panel"], {})
                compared = panel.get("comparison") or {}
                expected_comparison = request.get("comparison") or {}
                if expected_comparison:
                    from contrasts import comparison_spec

                    method, groups, pair = comparison_spec(expected_comparison)
                    expected_comparison = {"method": method, "groups": groups, "pair": pair}
                if any(panel.get(key) != request.get(key) for key in ("type", "x", "y", "group", "unit")) or any(
                    compared.get(key) != value for key, value in expected_comparison.items()
                ):
                    mismatched.append(panel["panel"])
            add("executed panel plan", set(requests) == {panel["panel"] for panel in ledger} and not mismatched,
                {"mismatched_panels": mismatched})
        for panel in ledger:
            errors = _panel_errors(panel, rows)
            add(f"panel {panel['panel']} {panel['type']}", not errors, errors)
            comparison = panel.get("comparison") or {}
            if "pair_values" in comparison:
                from contrasts import PAIR_EVIDENCE

                for field, (_, columns) in PAIR_EVIDENCE.items():
                    file = _path(out, comparison[field + "_path"])
                    with file.open(encoding="utf-8", newline="") as stream:
                        reader = csv.DictReader(stream)
                        expected = [{key: str(item[key]) for key in columns} for item in comparison[field]]
                        add(f"panel {panel['panel']} {field} CSV",
                            reader.fieldnames == list(columns) and list(reader) == expected)
        for figure in canonical["figures"]:
            name, width = figure["id"], figure["export"]["width_mm"]
            requested_dpi = figure["export"]["dpi"]
            height = figure["export"]["height_mm"]
            with Image.open(_path(out, figure["png"])) as image:
                dpi = image.info.get("dpi", [0, 0])
                observed_mm = image.width * 25.4 / dpi[0] if dpi[0] else 0
                observed_height = image.height * 25.4 / dpi[1] if dpi[1] else 0
                image.verify()
            add(f"{name} raster dimensions",
                min(dpi) >= min_dpi - 0.05 and all(abs(item - requested_dpi) <= 0.05 for item in dpi)
                and abs(observed_mm - width) <= 0.15 and abs(observed_height - height) <= 0.15,
                {"width_mm": observed_mm, "height_mm": observed_height, "dpi": dpi})
            with Image.open(_path(out, figure["grayscale_preview"])) as gray:
                add(f"{name} grayscale preview", gray.mode == "L")
            if "tiff" in figure:
                with Image.open(_path(out, figure["tiff"])) as raster:
                    dims = raster.info.get("dpi", ())
                    add(f"{name} TIFF dimensions", raster.format == "TIFF" and len(dims) == 2
                        and all(abs(item - requested_dpi) <= 0.05 for item in dims)
                        and abs(raster.width * 25.4 / requested_dpi - width) <= 0.15
                        and abs(raster.height * 25.4 / requested_dpi - height) <= 0.15)
            pdf = _path(out, figure["pdf"]).read_bytes()
            box = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)", pdf)
            add(f"{name} vector page and embedded font",
                pdf.startswith(b"%PDF-") and bool(box)
                and abs(float(box.group(1)) * 25.4 / 72 - width) < 0.03
                and abs(float(box.group(2)) * 25.4 / 72 - height) < 0.03
                and b"/Subtype /Type3" not in pdf and (b"/FontFile2" in pdf or b"/FontFile3" in pdf))
            svg = ElementTree.parse(_path(out, figure["svg"]))
            add(f"{name} editable SVG labels", bool(svg.findall(".//{http://www.w3.org/2000/svg}text")))
            heatmaps = [panel for panel in ledger if panel["figure"] == name and "cmap" in panel]
            for panel in heatmaps:
                errors = _svg_heatmap_errors(svg, panel, figure["export"].get("min_text_pt", 6.5))
                add(f"{name} panel {panel['panel']} SVG heatmap geometry, encoding and text", not errors, errors[:12])
            caption = _path(out, figure["caption_path"]).read_text(encoding="utf-8")
            add(f"{name} caption", caption.strip() == figure["caption"].strip()
                and all(f"({panel})" in caption for panel in figure["element_ids"])
                and source["path"] in caption)
        if replay and not report["failures"]:
            _replay(out, canonical, add)
    except (OSError, ValueError, KeyError, TypeError, ImportError, ZeroDivisionError,
            ElementTree.ParseError, subprocess.TimeoutExpired) as error:
        add("bundle readback", False, f"{type(error).__name__}: {error}")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", default="/app/output/result.json")
    parser.add_argument("--out", default="/app/output")
    parser.add_argument("--min-dpi", type=int, default=300)
    parser.add_argument("--replay", action="store_true", help="Also regenerate figures using the captured input and plan")
    parser.add_argument("--summary", action="store_true", help="Print counts and failed checks only")
    args = parser.parse_args()
    report = check(Path(args.result).resolve(), Path(args.out).resolve(), args.min_dpi, replay=args.replay)
    if args.summary:
        failed = [item for item in report["checks"] if not item["passed"]]
        output = {"checks": len(report["checks"]), "passed": len(report["checks"]) - len(failed),
                  "failures": report["failures"], "failure_details": failed[:10]}
    else:
        output = report
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 1 if report["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
