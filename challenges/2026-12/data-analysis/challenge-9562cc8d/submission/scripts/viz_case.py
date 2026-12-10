#!/usr/bin/env python3
"""Build publication figures, source evidence and typed result.json from one case."""
from __future__ import annotations

import argparse
import csv
import importlib.metadata
import json
import math
import re
import shutil
import sys
import tempfile
import warnings
from pathlib import Path

from case_io import CaseError, data_dictionary, input_path, inventory, json_value, load_table, prepare_table, read_object, sha256_file
from contract import closed_properties, fields_of, load_contract, resolve_result, result_document


VERSION = "1.3.0"
JOURNALS = {
    "nature": (89, 183, 7, 450),
    "science": (89, 183, 7, 450),
    "ieee": (89, 182, 8, 600),
    "elsevier": (90, 190, 8, 450),
    "general": (90, 180, 8, 450),
}


def _dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as handle:
        temp = Path(handle.name)
        json.dump(json_value(data), handle, ensure_ascii=False, indent=2, allow_nan=False, default=str)
        handle.write("\n")
    temp.replace(path)


def _text(path):
    return path.read_text(encoding="utf-8-sig") if path.is_file() else ""


def _case_text(case, task_path):
    keys = ("task", "task_md", "question", "request", "instruction", "instructions", "prompt", "objective", "description")
    parts = [case[key] for key in keys if isinstance(case.get(key), str)]
    return "\n".join([*parts, _text(task_path)])


def _supplied_plan(case, override):
    fields = ("cleaning", "layout", "journal", "title", "field_map", "panels")
    plan = {key: case[key] for key in fields if key in case}
    registered = case.get("analysis_plan", {})
    if not isinstance(registered, dict):
        raise CaseError("case.analysis_plan must be an object")
    for layer in (registered, override):
        for key, value in layer.items():
            current = plan.get(key)
            if key in {"cleaning", "layout", "field_map"} and isinstance(current, dict) and isinstance(value, dict):
                value = {**current, **value}
            plan[key] = value
    return plan


def _required_exports(plan, contract):
    tiff_names = {"figure_tiff", "figure_tif", "tiff", "tif", "tiff_path", "tiff_file"}
    tiff_formats = {"tiff", "tif"}
    if any(spec.get("required") and (str(spec.get("format", "")).lower().lstrip(".") in tiff_formats
                                     or name.casefold() in tiff_names)
           for name, spec in fields_of(contract).items()):
        layout = plan.get("layout", {})
        if not isinstance(layout, dict) or not isinstance(layout.get("formats", []), list):
            raise CaseError("layout.formats must be a list of requested export formats")
        plan["layout"] = {**layout, "formats": list(dict.fromkeys([*layout.get("formats", []), "tiff"]))}


def _snapshot_file(path, root, target):
    relative = path.relative_to(root)
    copy = target / relative
    copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, copy)
    return copy


def _relative(path, root):
    return path.relative_to(root).as_posix()


def _runtime():
    versions = {"python": sys.version.split()[0], "skill": VERSION}
    for package in ("numpy", "pandas", "matplotlib", "Pillow", "scipy", "xlrd", "openpyxl"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = None
    return versions


def _status_code(status):
    return {"complete": 0, "partial": 1, "failed": 2}[status]


def _profile(frame, dictionary, raw_rows):
    import numpy as np
    import pandas as pd

    numeric, categories = {}, {}
    for column in frame:
        valid = frame[column].dropna()
        is_category = (dictionary[column]["type"] in {"label", "category", "categorical", "string"}
                       or dictionary[column]["role"] in {"group", "class", "label", "category"})
        if len(valid) and pd.api.types.is_numeric_dtype(valid) and not is_category:
            values = valid.to_numpy(dtype=float)
            low, q1, median, q3, high = np.quantile(values, [0, 0.25, 0.5, 0.75, 1])
            spread = q3 - q1
            outliers = (values < q1 - 1.5 * spread) | (values > q3 + 1.5 * spread)
            numeric[column] = {
                "n": len(values), "mean": float(values.mean()),
                "sd": float(values.std(ddof=1)) if len(values) > 1 else None,
                "min": float(low), "q1": float(q1), "median": float(median), "q3": float(q3), "max": float(high),
                "outliers_iqr_count": int(outliers.sum()),
                "outlier_source_rows": valid.index[outliers].tolist(),
            }
        elif len(valid) and valid.nunique() <= 24:
            categories[column] = {str(key): int(value) for key, value in valid.value_counts(sort=False).items()}
    return {"n_rows_raw": raw_rows, "n_rows_analysed": len(frame), "n_cols": len(frame.columns),
            "numeric_summary": numeric, "categorical_summary": categories}


def _layout(plan, journal, n):
    layout = plan.get("layout", {})
    if not isinstance(layout, dict):
        raise CaseError("layout must be an object")
    single, double, font, default_dpi = JOURNALS[journal]
    span = layout.get("span", "single" if n == 1 else "double")
    if span not in {"single", "double"}:
        raise CaseError("layout.span is single or double")
    width = float(layout.get("width_mm", single if span == "single" else double))
    columns = 1 if layout.get("separate") else int(layout.get("columns", 2 if n > 1 and width >= 160 else 1))
    rows = math.ceil(n / columns) if columns > 0 else 0
    height = float(layout.get("height_mm", max(67, min(175, 64 * rows + 12))))
    dpi = int(layout.get("dpi", default_dpi))
    minimum_text = float(layout.get("min_text_pt", 6.5))
    formats = layout.get("formats", [])
    if not isinstance(formats, list) or any(value not in ("png", "pdf", "svg", "tiff", "tif") for value in formats):
        raise CaseError("layout.formats supports PNG, PDF, SVG and optional TIFF, in lowercase")
    if not 55 <= width <= 250 or not 42 <= height <= 270 or not 1 <= columns <= min(3, n) or not 300 <= dpi <= 1200:
        raise CaseError("Invalid layout width, height, columns or DPI")
    if not 5 <= minimum_text <= 16:
        raise CaseError("layout.min_text_pt must be between 5 and 16")
    return {"span": span, "width_mm": width, "height_mm": height, "columns": columns,
            "rows": rows, "dpi": dpi, "font_size_pt": max(font, minimum_text), "min_text_pt": minimum_text,
            "tiff": bool({"tiff", "tif"}.intersection(formats))}


def _configure_matplotlib(font_size, minimum_text, text_space, lang):
    import matplotlib

    from matplotlib import font_manager

    fonts = {item.name: item.fname for item in font_manager.fontManager.ttflist}
    latin = next(name for name in ("Arial", "Liberation Sans", "DejaVu Sans") if name in fonts)
    needs_cjk = any("\u3400" <= char <= "\u9fff" for char in text_space)
    cjk = next((name for name in ("Microsoft YaHei", "Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC",
                                  "SimHei", "WenQuanYi Zen Hei", "PingFang SC") if name in fonts), None)
    font_names = [cjk, latin] if needs_cjk and cjk else [latin]
    matplotlib.rcParams.update({
        "font.family": font_names, "font.size": font_size,
        "axes.titlesize": font_size + 1, "axes.labelsize": font_size, "axes.linewidth": 0.65,
        "axes.spines.top": False, "axes.spines.right": False,
        "xtick.major.width": 0.65, "ytick.major.width": 0.65, "legend.fontsize": max(minimum_text, font_size - 0.5),
        "pdf.fonttype": 42, "svg.fonttype": "none", "svg.hashsalt": "research-data-visualization",
        "axes.unicode_minus": not needs_cjk, "savefig.facecolor": "white",
    })
    return {"families": font_names, "cjk_needed": needs_cjk, "cjk_font_available": bool(cjk),
            "language": ("zh" if needs_cjk else "en") if lang == "auto" else lang}


def _export(fig, base, settings):
    from PIL import Image

    artifacts, issues = {}, []
    for fmt, metadata in (
        ("png", {"Software": "Matplotlib"}),
        ("pdf", {"CreationDate": None, "ModDate": None, "Creator": "research-data-visualization"}),
        ("svg", {"Date": None, "Creator": "research-data-visualization"}),
    ):
        path = base.with_suffix("." + fmt)
        try:
            fig.savefig(path, dpi=settings["dpi"], metadata=metadata)
            artifacts[fmt] = path
        except (ValueError, OSError, RuntimeError) as error:
            issues.append({"kind": "export_failed", "format": fmt, "detail": str(error)})
    evidence = {}
    if "png" in artifacts:
        with Image.open(artifacts["png"]) as image:
            evidence["pixels"] = list(image.size)
            dpi = image.info.get("dpi", (0, 0))
            evidence["dpi"] = list(dpi)
            evidence["png_width_mm"] = image.width / dpi[0] * 25.4 if dpi[0] else None
            gray = base.with_name(base.name + "_grayscale").with_suffix(".png")
            image.convert("L").save(gray, dpi=dpi)
            artifacts["grayscale_preview"] = gray
            if settings["tiff"]:
                raster = base.with_suffix(".tiff")
                image.convert("RGB").save(raster, compression="tiff_lzw", dpi=(settings["dpi"], settings["dpi"]))
                artifacts["tiff"] = raster
    if "pdf" in artifacts:
        content = artifacts["pdf"].read_bytes()
        evidence["pdf_embedded_fonts"] = b"/FontFile2" in content or b"/FontFile3" in content
        evidence["pdf_type3"] = b"/Subtype /Type3" in content
        match = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)", content)
        evidence["pdf_size_mm"] = [float(item) * 25.4 / 72 for item in match.groups()] if match else None
        if not evidence["pdf_embedded_fonts"] or evidence["pdf_type3"]:
            issues.append({"kind": "pdf_font_check_failed", "detail": "Expected embedded fonts without Type 3 glyphs"})
    if "svg" in artifacts:
        from xml.etree import ElementTree as ET

        parsed = ET.parse(artifacts["svg"])
        evidence["svg_editable_text_count"] = len(parsed.findall(".//{http://www.w3.org/2000/svg}text"))
        if not evidence["svg_editable_text_count"]:
            issues.append({"kind": "svg_text_check_failed", "detail": "Expected editable SVG text"})
    png_width = evidence.get("png_width_mm")
    if not evidence.get("dpi") or min(evidence["dpi"]) < 299.9 or png_width is None or abs(png_width - settings["width_mm"]) > 0.15:
        issues.append({"kind": "png_geometry_check_failed", "detail": "DPI or physical width did not match the export"})
    if evidence.get("pdf_size_mm") and abs(evidence["pdf_size_mm"][0] - settings["width_mm"]) > 0.03:
        issues.append({"kind": "pdf_width_check_failed", "detail": "PDF width differed from the requested width"})
    return artifacts, evidence, issues


def _layout_readback(fig, axes, elements):
    def x_overlap(axis, renderer, rotated=False):
        low, high = sorted(axis.get_xlim())
        labels = [tick.label1 for tick in axis.xaxis.get_major_ticks()
                  if low <= tick.get_loc() <= high and tick.label1.get_visible() and tick.label1.get_text()]
        boxes = sorted((label.get_window_extent(renderer) for label in labels if rotated or not label.get_rotation()),
                       key=lambda box: box.x0)
        return any(left.overlaps(right) for left, right in zip(boxes, boxes[1:]))

    from textwrap import fill

    from matplotlib.lines import Line2D

    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    rotated, keyed = [], []
    groups = {record["panel"]: record for record in elements
              if record["type"] in {"bar_mean_err", "point_interval", "box_strip"}}
    for label, axis in axes.items():
        if label in groups and x_overlap(axis, renderer, rotated=True):
            panel = groups[label]
            entries = panel["groups"]
            keys = [str(index) for index in range(1, len(entries) + 1)]
            labels = [" ".join(item.get_text().splitlines()) for item in axis.get_xticklabels()]
            axis.set_xticks(range(len(entries)), keys, rotation=0, ha="center")
            axis.legend([Line2D([], [], alpha=0) for _ in entries],
                        [fill(f"{key}  {text}", 23) for key, text in zip(keys, labels)], title="Group key", frameon=False,
                        loc="center left", bbox_to_anchor=(1.02, 0.5), handlelength=0, handletextpad=0)
            panel["tick_key"] = [{"code": key, "label": entry["label"], "n": entry["n"]}
                                 for key, entry in zip(keys, entries)]
            keyed.append(label)
        elif x_overlap(axis, renderer):
            for text in axis.get_xticklabels():
                text.set_rotation(38)
                text.set_ha("right")
                text.set_rotation_mode("anchor")
            rotated.append(label)
    if rotated or keyed:
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
    collisions, legend_coverage, cramped_cells = [], [], []
    for label, axis in axes.items():
        if x_overlap(axis, renderer, rotated=label in groups):
            collisions.append(label)
        legend = axis.get_legend()
        if legend is not None and legend.get_window_extent(renderer).overlaps(axis.bbox):
            legend_coverage.append(label)
        annotations = [artist for artist in axis.texts if (artist.get_gid() or "").startswith(f"viz-{label}-cell-")]
        if annotations:
            width, height = abs(axis.transData.transform((1, 1)) - axis.transData.transform((0, 0)))
            for artist in annotations:
                box = artist.get_window_extent(renderer)
                if box.width > width or box.height > height:
                    cramped_cells.append(artist.get_gid())
    return {"rotated_tick_panels": rotated, "group_key_panels": keyed, "unresolved_tick_overlaps": collisions,
            "legends_over_data": legend_coverage, "cramped_cell_labels": cramped_cells}


def _figures(frame, dictionary, panels, plan, source, cleaning, out, journal, lang):
    layout = plan.get("layout", {})
    text = " ".join(
        [str(plan.get("title", "")), str(panels), *(item["label"] + item["unit"] for item in dictionary.values()),
         *(str(value) for name in frame for value in frame[name].dropna().unique()[:30] if isinstance(value, str))]
    )
    sets = [[panel] for panel in panels] if layout.get("separate") else [panels]
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from charts import render_panel

    figures, ledger, issues = [], [], []
    out_dir = out / "figures"
    out_dir.mkdir(parents=True, exist_ok=True)
    for index, group in enumerate(sets, 1):
        settings = _layout(plan, journal, len(group))
        font_info = _configure_matplotlib(settings["font_size_pt"], settings["min_text_pt"], text, lang)
        size = (settings["width_mm"] / 25.4, settings["height_mm"] / 25.4)
        if len(group) > 1:
            fig = plt.figure(layout="constrained", figsize=size)
            cells = fig.subfigures(settings["rows"], settings["columns"], squeeze=False, wspace=0.025, hspace=0.035)
            axes = [cell.subplots() for cell in cells.flat]
        else:
            fig, axis = plt.subplots(layout="constrained", figsize=size)
            axes = [axis]
        elements, captions, rendered_axes = [], [], {}
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            for axis, panel in zip(axes, group):
                letter = panel["id"]
                try:
                    element = render_panel(axis, panel, frame, dictionary, letter)
                    variables = [item for item in (element["y_label"], element["x_label"]) if item and item != "Count"]
                    caption = f"({letter}) " + (" / ".join(variables) + ". " if variables else "") + element["note"] + "."
                    captions.append(caption)
                    elements.append(element)
                    rendered_axes[letter] = axis
                    if not element["artist_ok"]:
                        issues.append({"kind": "artist_check_failed", "panel": letter})
                    if element.get("comparison", {}).get("status") == "not_estimable":
                        issues.append({"kind": "comparison_unavailable", "panel": letter,
                                       "detail": element["comparison"]["reason"]})
                except (CaseError, KeyError, TypeError, ValueError, OverflowError) as error:
                    axis.clear()
                    axis.set_axis_off()
                    axis.text(0.05, 0.6, f"{letter}  Panel unavailable", transform=axis.transAxes)
                    captions.append(f"({letter}) Panel unavailable. {error}")
                    issues.append({"kind": "panel_failed", "panel": letter, "request": panel, "detail": str(error)})
            for axis in axes[len(group):]:
                axis.set_axis_off()
            if plan.get("title"):
                fig.suptitle(str(plan["title"]), fontsize=settings["font_size_pt"] + 1, fontweight="bold")
            if not elements:
                plt.close(fig)
                continue
            geometry = _layout_readback(fig, rendered_axes, elements)
            if any(geometry[key] for key in ("unresolved_tick_overlaps", "legends_over_data", "cramped_cell_labels")):
                issues.append({"kind": "figure_readability", "figure": index, "detail": geometry})
            tight = fig.get_tightbbox(fig.canvas.get_renderer())
            width, height = fig.get_size_inches()
            if tight.x0 < -0.015 or tight.y0 < -0.015 or tight.x1 > width + 0.015 or tight.y1 > height + 0.015:
                issues.append({"kind": "clipping_detected", "figure": index, "detail": "Increase width or height or split panels"})
            files, checks, export_issues = _export(fig, out_dir / f"fig{index}", settings)
            issues.extend({"figure": index, **item} for item in export_issues)
            warning_messages = sorted(set(str(warning.message) for warning in seen))
            font_warnings = [message for message in warning_messages if "Glyph" in message and "missing" in message]
            canvas_warnings = [message for message in warning_messages if "constrained_layout not applied" in message]
            if font_warnings or canvas_warnings:
                issues.append({"kind": "render_warning", "figure": index, "detail": (font_warnings + canvas_warnings)[:10]})
            checks["font_coverage_warnings"] = len(font_warnings)
            checks["rendered_layout"] = geometry
        plt.close(fig)
        if not files:
            continue
        source_label = source["path"] if "table" not in source else f"{source['path']} ({source.get('table') or 'recorded query'})"
        population = f"Source is {source_label}. The cleaned table retains {len(frame)} of {source['rows']} selected-source rows."
        if cleaning.get("where"):
            predicates = ", ".join(f"{rule['column']} {rule['op']} {rule['value']}" for rule in cleaning["where"])
            population += f" Applied filters ({predicates})."
        caption = "\n".join(captions + [population])
        cap_path = out_dir / f"fig{index}_caption.txt"
        cap_path.write_text(caption + "\n", encoding="utf-8")
        files["caption_path"] = cap_path
        files = {kind: _relative(path, out) for kind, path in files.items()}
        figures.append({"id": f"fig{index}", **files, "caption": caption, "panels": group,
                        "element_ids": [item["panel"] for item in elements], "export": settings, "font": font_info,
                        "quality": checks})
        ledger.extend({"figure": f"fig{index}", **item} for item in elements)
    return figures, ledger, issues


def _write_replay(out, root, case_path, task_path, source, dictionary_path, plan, journal, lang):
    code = out / "code"
    code.mkdir(parents=True, exist_ok=True)
    snapshot = code / "input"
    case_copy = _snapshot_file(case_path, root, snapshot)
    source_path = input_path(root, source["path"])
    source_copy = _snapshot_file(source_path, root, snapshot)
    snapshots = {case_copy, source_copy}
    if task_path.is_file():
        snapshots.add(Path(shutil.copy2(task_path, snapshot / "task.md")))
    if dictionary_path:
        snapshots.add(_snapshot_file(dictionary_path, root, snapshot))
    bundled = set(snapshots)
    for name in ("viz_case.py", "case_io.py", "charts.py", "contract.py", "check_result.py", "intervals.py", "contrasts.py"):
        bundled.add(Path(shutil.copy2(Path(__file__).with_name(name), code / name)))
    _dump(code / "plan.json", plan)
    runtime = _runtime()
    dependency_names = ("numpy", "pandas", "matplotlib", "Pillow")
    optional_runtime = [name for name in ("scipy", "xlrd", "openpyxl") if runtime[name]]
    (code / "requirements.txt").write_text(
        "".join(f"{name}=={runtime[name]}\n" for name in (*dependency_names, *optional_runtime) if runtime[name]), encoding="utf-8"
    )
    entry = code / "analysis.py"
    entry.write_text(
        "import argparse\nfrom pathlib import Path\nfrom viz_case import main\n\n"
        "here = Path(__file__).resolve().parent\nparser = argparse.ArgumentParser()\n"
        "parser.add_argument('--out', default=str(here.parent.with_name(here.parent.name + '-replayed')))\n"
        "args = parser.parse_args()\nout = Path(args.out).resolve()\n"
        f"raise SystemExit(main(['--case', str(here / {_relative(case_copy, code)!r}),\n"
        "    '--input', str(here / 'input'), '--plan', str(here / 'plan.json'),\n"
        "    '--task', str(here / 'input' / 'task.md'), '--out', str(out),\n"
        f"    '--work', str(out.parent / (out.name + '-work')), '--journal', {journal!r}, '--lang', {lang!r}]))\n",
        encoding="utf-8",
    )
    source["snapshot"] = _relative(source_copy, out)
    source["snapshot_sha256"] = sha256_file(source_copy)
    bundled.update({entry, code / "plan.json", code / "requirements.txt"})
    return {"path": _relative(entry, out), "sha256": sha256_file(entry), "language": "python",
            "case_snapshot": _relative(case_copy, out), "dependencies": "code/requirements.txt",
            "plan": "code/plan.json", "journal": journal, "lang": lang,
            "runtime": runtime, "bundle_files": sorted(_relative(path, out) for path in bundled)}


def _emit(out, case, canonical, plan, contract):
    mapping = plan.get("field_map", {})
    if not isinstance(mapping, dict):
        mapping = {}
    canonical["anomalies"] = [item for item in canonical["anomalies"]
                              if item["kind"] not in {"contract_required_unresolved", "contract_schema_unrecognized",
                                                       "contract_case_id_not_declared"}]
    result = resolve_result(case, canonical, mapping, contract)
    missing = result["output_contract_echo"]["missing_required"]
    recognized = result["output_contract_echo"]["schema_recognized"]
    if not recognized:
        canonical["anomalies"].append({"kind": "contract_schema_unrecognized",
                                       "detail": "Provide a structured schema or an explicit mapping to declared fields."})
    if missing:
        canonical["anomalies"].append({"kind": "contract_required_unresolved", "fields": missing})
    closed = closed_properties(contract)
    missing_id = closed is not None and "case_id" not in closed
    if missing_id:
        canonical["anomalies"].append({"kind": "contract_case_id_not_declared",
                                       "detail": "The closed result schema must declare the platform's case_id."})
    if missing or not recognized or missing_id:
        if canonical["status"] == "complete":
            canonical["status"] = "partial"
        result = resolve_result(case, canonical, mapping, contract)
    if closed is not None:
        _dump(out / "run-evidence.json", result)
    _dump(out / "result.json", result_document(result, contract))
    return result


def _conclusion(elements):
    findings = []
    for element in elements:
        prefix = f"Panel {element['panel']}"
        kind = element["type"]
        groups = element.get("groups", [])
        if kind in {"box_strip", "bar_mean_err", "point_interval"} and groups:
            statistic = "med" if kind == "box_strip" else "mean"
            best = max(groups, key=lambda item: item[statistic])
            desc = "median" if statistic == "med" else "mean"
            findings.append(f"{prefix} shows the largest observed {desc} of {element['y']} in {best['label']} "
                            f"({best[statistic]:.4g}, n={best['n']} {'units' if element.get('unit') else 'records'}).")
        elif kind == "scatter":
            for item in groups:
                if item["r"] is not None:
                    label = f" in {item['label']}" if item["label"] else ""
                    findings.append(f"{prefix} shows {element['correlation'].capitalize()} r={item['r']:.3f}{label} (n={item['n']}).")
            if element.get("pooled_r") is not None:
                findings.append(f"{prefix} pooled {element['correlation'].capitalize()} r={element['pooled_r']:.3f} "
                                f"for n={element['n']} records across groups.")
        elif kind == "hist":
            findings.append(f"{prefix} shows the distribution for {sum(element['counts'])} observations across "
                            f"{len(element['counts'])} bins.")
        elif kind == "bar_count":
            counts = ", ".join(f"{item['label']} (n={item['n']})" for item in groups)
            findings.append(f"{prefix} shows {counts} among {element['denominator']} classified records.")
        elif kind == "line":
            findings.append(f"{prefix} shows {element['n']} observed points in x order.")
        elif kind == "corr_heatmap":
            findings.append(f"{prefix} gives the {element['method'].capitalize()} correlation matrix and sample counts.")
    return " ".join(findings)


def _task_unit(case, text, dictionary):
    name = case.get("experimental_unit", case.get("analysis_unit"))
    if isinstance(name, dict):
        name = name.get("column")
    if not isinstance(name, str):
        declared = [column for column, info in dictionary.items() if info["role"] in {"experimental_unit", "analysis_unit"}]
        if len(declared) == 1:
            return declared[0], True
        match = re.search(
            r"\b([\w-]+)\s+as\s+(?:the\s+)?(?:independent\s+)?(?:experimental|analysis)\s+units?\b",
            text, re.I,
        )
        if match:
            name = match.group(1)
        else:
            for column, info in dictionary.items():
                tokens = {column, info["label"]}
                if any(re.search(r"(?:以|用|将)?\s*" + re.escape(token) + r"\s*(?:为|作为|是)\s*(?:独立)?(?:实验|统计|分析)单位",
                                 text, re.I) for token in tokens if token):
                    return column, True
            match = re.search(r"(?:以|用|将)\s*([\w.-]{1,24}?)\s*(?:为|作为)\s*(?:独立)?(?:实验|统计|分析)单位", text)
            name = match.group(1) if match else None
    if not name:
        return None, False
    key = name.casefold()
    exact = [column for column, info in dictionary.items()
             if key in {column.casefold(), info["label"].casefold()}]
    if len(exact) == 1:
        return exact[0], True
    singular = [column for column, info in dictionary.items()
                if key in {column.casefold() + "s", info["label"].casefold() + "s"}]
    return (singular[0] if len(singular) == 1 else None), True


def _candidate_plan(case, text, frame, dictionary, plan):
    from charts import infer_panels

    panel_marker = r"(?<![A-Za-z])(?:panel\s+|面板\s*)(?:[（(]\s*)?([a-h])\s*(?:[）)]\s*|[:：、.]\s*|[-–—]\s+)"
    matches = list(re.finditer(panel_marker, text, re.I))
    clauses = {}
    for index, match in enumerate(matches):
        stop = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        clauses.setdefault(match.group(1).lower(), text[match.end():stop])
    declared = case.get("required_panels", [])
    required_ids = set(clauses)
    if isinstance(declared, list):
        for item in declared:
            label = item.get("id") if isinstance(item, dict) else item
            if isinstance(label, str) and re.fullmatch("[A-Ha-h]", label):
                required_ids.add(label.lower())
    known = plan.get("panels", case.get("panels"))
    if known is None and isinstance(declared, list) and declared and all(
        isinstance(item, dict) and "id" in item and "type" in item for item in declared
    ):
        known = declared
    if known is not None:
        if not isinstance(known, list) or not 1 <= len(known) <= 8 or not all(
            isinstance(item, dict) and isinstance(item.get("type"), str) for item in known
        ):
            raise CaseError("panels must be a list of 1–8 panel objects with an explicit type")
        panels = [dict(item) for item in known]
    elif clauses:
        panels = []
        for label, fragment in clauses.items():
            suggestions = infer_panels(case, fragment, frame, dictionary)
            if suggestions:
                panels.append({"id": label, **suggestions[0]})
    else:
        panels = infer_panels(case, text, frame, dictionary)
    ids = [str(item.get("id", chr(ord("a") + index))).lower() for index, item in enumerate(panels)]
    if len(set(ids)) != len(ids) or any(not re.fullmatch("[a-h]", label) for label in ids):
        raise CaseError("Panel IDs must be unique letters a–h")
    unit, unit_required = _task_unit(case, text, dictionary)
    issues = []
    for panel, label in zip(panels, ids):
        panel["id"] = label
        if panel["type"] not in {"box_strip", "bar_mean_err", "point_interval"} or not unit_required:
            continue
        if unit and not panel.get("unit"):
            panel["unit"] = unit
        elif not panel.get("unit") or (unit and panel["unit"] != unit):
            issues.append({"kind": "analysis_unit_unresolved", "panel": label, "expected_column": unit})
    if required_ids - set(ids):
        issues.append({"kind": "missing_requested_panels", "ids": sorted(required_ids - set(ids))})
    count = case.get("expected_panel_count")
    if isinstance(count, int) and count >= 1 and len(ids) < count:
        issues.append({"kind": "incomplete_panel_count", "requested": count, "planned": len(ids)})
    if isinstance(declared, list):
        by_id = {panel["id"]: panel for panel in panels}
        scientific_fields = ("type", "x", "y", "group", "unit", "columns", "bins", "error", "method",
                             "missing", "correlation", "correlation_scope", "fit", "xscale", "yscale", "comparison")
        for required in declared:
            if not isinstance(required, dict) or str(required.get("id", "")).lower() not in by_id:
                continue
            actual = by_id[str(required["id"]).lower()]
            defaults = {"method": "pearson", "missing": "pairwise", "correlation": "pearson", "correlation_scope": "groups",
                        "xscale": "linear", "yscale": "linear", "fit": "none",
                        "error": "sd" if actual["type"] in {"bar_mean_err", "point_interval"} else "none"}
            different = [key for key in scientific_fields
                         if key in required and actual.get(key, defaults.get(key)) != required[key]]
            if different:
                issues.append({"kind": "panel_spec_mismatch", "panel": actual["id"], "fields": different})
    return {**plan, "panels": panels}, sorted(required_ids), issues


def _panel_summaries(elements):
    result = {}
    keys = ("type", "x", "y", "group", "unit", "n", "excluded_rows", "edges", "counts", "range_excluded", "denominator",
            "normalized", "error_definition", "correlation", "correlation_scope", "pooled_r", "method",
            "missing_policy", "columns", "matrix", "pairwise_n", "color_limits")
    for element in elements:
        item = {key: element[key] for key in keys if key in element}
        if "groups" in element:
            item["groups"] = [{key: value for key, value in group.items()
                               if key not in {"source_rows", "gap_source_rows", "units", "x_values", "y_values", "artist_ok"}}
                              for group in element["groups"]]
        if "comparison" in element:
            item["comparison"] = {key: value for key, value in element["comparison"].items()
                                  if key not in {"pair_source_rows", "pair_values", "unmatched_source_rows", "unmatched_observations"}}
            if element["comparison"].get("pair"):
                item["comparison"]["unmatched_count"] = len(element["comparison"]["unmatched_source_rows"])
        result[element["panel"]] = item
    return result


def _pair_tables(elements, data_dir, out):
    from contrasts import PAIR_EVIDENCE

    files = set()
    for element in elements:
        comparison = element.get("comparison") or {}
        if not comparison.get("pair"):
            continue
        for field, (filename, columns) in PAIR_EVIDENCE.items():
            path = data_dir / filename.format(panel=element["panel"])
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
                writer.writeheader()
                writer.writerows(comparison[field])
            relative = _relative(path, out)
            comparison[field + "_path"] = relative
            files.add(relative)
    return files


def inspect_case(args, root, case_path, task_path, case, plan):
    items = inventory(root)
    report = {"case_id": case.get("case_id") or case.get("id"), "data_files": items}
    try:
        contract, _ = load_contract(case, root)
        report["expected_fields"] = fields_of(contract)
        _required_exports(plan, contract)
        raw, source, selected = load_table(case, plan, root, case_path)
        dictionary, _ = data_dictionary(case, plan, root, raw)
        typed, _ = prepare_table(raw, dictionary, {}, [])
        suggestion, required, issues = _candidate_plan(case, _case_text(case, task_path), typed, dictionary, plan)
        if selected:
            suggestion["source"] = selected
        if suggestion["panels"]:
            journal = args.journal or suggestion.get("journal") or "nature"
            count = 1 if suggestion.get("layout", {}).get("separate") else len(suggestion["panels"])
            report["export_specification"] = _layout(suggestion, journal, count)
        cleaned, _ = prepare_table(raw, dictionary, suggestion.get("cleaning", {}), suggestion["panels"])
        report.update({"selected_source": source, "dictionary": dictionary,
                       "head": cleaned.head(3).to_dict(orient="records"), "rows_after_cleaning": len(cleaned),
                       "required_panels": required, "planning_issues": issues, "suggested_plan": suggestion})
    except (OSError, ValueError, ImportError, KeyError, TypeError) as error:
        report["selection_issue"] = str(error)
    print(json.dumps(json_value(report), indent=2, ensure_ascii=False, default=str, allow_nan=False))
    return 0


def run(args):
    out, work = Path(args.out).resolve(), Path(args.work).resolve()
    case_path = Path(args.case).resolve()
    root = Path(args.input).resolve() if args.input else case_path.parent
    task_path = Path(args.task).resolve() if args.task else root / "task.md"
    case, plan, contract = {}, {}, None
    canonical = {"case_id": case_path.stem, "status": "failed", "anomalies": [], "sources": [],
                 "figures": [], "uncertainty": [], "change_records": []}
    try:
        case = read_object(case_path)
        canonical["case_id"] = next((case[key] for key in ("case_id", "caseId", "id", "task_id")
                                     if isinstance(case.get(key), (str, int))), case_path.stem)
        plan = _supplied_plan(case, read_object(args.plan) if args.plan else {})
        if args.inspect:
            return inspect_case(args, root, case_path, task_path, case, plan)
        if not case_path.is_relative_to(root):
            raise CaseError("case.json must be under the input directory")
        contract, contract_path = load_contract(case, root)
        _required_exports(plan, contract)
        journal = args.journal or plan.get("journal") or "nature"
        if journal not in JOURNALS:
            raise CaseError(f"Unknown export preset {journal!r}")
        work.mkdir(parents=True, exist_ok=True)
        raw, source, source_spec = load_table(case, plan, root, case_path)
        dictionary, dictionary_path = data_dictionary(case, plan, root, raw)
        cleaning_config = plan.get("cleaning", {})
        if not isinstance(cleaning_config, dict):
            raise CaseError("cleaning must be an object")
        plan_source = "explicit panel plan" if "panels" in plan or "panels" in case else "inferred from source fields and case task"
        preview, _ = prepare_table(raw, dictionary, {}, [])
        plan, required_panels, planning_issues = _candidate_plan(case, _case_text(case, task_path), preview, dictionary, plan)
        panels = plan["panels"]
        frame, cleaning = prepare_table(raw, dictionary, cleaning_config, panels)
        if source_spec:
            plan["source"] = source_spec
        plan["panels"] = panels
        if dictionary_path:
            plan["dictionary"] = _relative(dictionary_path, root)
        out.mkdir(parents=True, exist_ok=True)
        data_dir = out / "data"
        data_dir.mkdir(exist_ok=True)
        table_path = data_dir / "cleaned.csv"
        frame.to_csv(table_path, encoding="utf-8", lineterminator="\n")
        code = _write_replay(out, root, case_path, task_path, source, dictionary_path, plan, journal, args.lang)
        if contract_path:
            copy = _snapshot_file(contract_path, root, out / "code/input")
            code["bundle_files"].append(_relative(copy, out))
        stats = _profile(frame, dictionary, len(raw))
        canonical.update({
            "status": "partial", "sources": [source], "data_dictionary": dictionary, "statistics": stats,
            "cleaning": cleaning, "cleaning_rules": cleaning["rules"],
            "cleaned_data": {"path": _relative(table_path, out), "sha256": sha256_file(table_path),
                             "rows": len(frame), "row_key": frame.index.name},
            "code": code, "chart_choice": {"source": plan_source, "panels": panels, "required_panels": required_panels},
            "change_records": [{"step": "select", "rows": len(raw), "path": source["path"]},
                               {"step": "clean", "rows": len(frame), "duplicate_policy": cleaning["duplicate_policy"]}],
            "uncertainty": ["Summaries describe the supplied observations. Sampling and causal conclusions need a study design.",
                            "Group summaries alone do not establish a difference beyond the observed sample."],
        })
        if source.get("query"):
            canonical["query_result"] = {**canonical["cleaned_data"], "query": source["query"], "source_rows": source["rows"]}
        has_dictionary = "dictionary" in plan or any(key in case for key in ("data_dictionary", "dataDictionary"))
        if has_dictionary and all(info["origin"] == "column header" for info in dictionary.values()):
            canonical["anomalies"].append({"kind": "dictionary_fields_unmatched",
                                           "detail": "The supplied dictionary did not describe the selected columns."})
        if source["kind"] == "sqlite" and not source["rows_ordered_by_query"]:
            canonical["uncertainty"].append("SQL has no ORDER BY. Source row positions refer to the returned snapshot order.")
        if cleaning["conversion_issues"]:
            canonical["anomalies"].append({"kind": "numeric_or_date_conversion", "details": cleaning["conversion_issues"]})
        missing = {column: n for column, n in cleaning["missing_cleaned"].items() if n}
        if missing:
            canonical["anomalies"].append({"kind": "missing_values", "counts": missing})
        if cleaning["duplicates_detected_raw"]:
            canonical["anomalies"].append({"kind": "duplicate_value_rows", "detected": cleaning["duplicates_detected_raw"],
                                            "removed": cleaning["duplicates_removed"], "policy": cleaning["duplicate_policy"]})
        _dump(work / "effective-plan.json", plan)
        # Preserve usable evidence before attempting any figure export.
        _emit(out, case, canonical, plan, contract)
        canonical["anomalies"] = [item for item in canonical["anomalies"] if item["kind"] != "contract_required_unresolved"]
        if not panels:
            raise CaseError("No data panel was identified; inspect fields and provide a panel plan")
        figures, elements, render_issues = _figures(frame, dictionary, panels, plan, source, cleaning, out, journal, args.lang)
        render_issues = [*planning_issues, *render_issues]
        canonical["anomalies"].extend(render_issues)
        pair_files = _pair_tables(elements, data_dir, out)
        _dump(data_dir / "panel-values.json", elements)
        run_manifest = {"version": VERSION, "source": source, "plan": code["plan"], "code": code,
                        "figures": figures, "cleaned_data": canonical["cleaned_data"],
                        "runtime": code["runtime"], "figure_data": "data/panel-values.json"}
        paths = set(code["bundle_files"]) | {"data/cleaned.csv", "data/panel-values.json"} | pair_files
        for figure in figures:
            paths.update(figure[kind] for kind in ("png", "pdf", "svg", "tiff", "grayscale_preview", "caption_path") if kind in figure)
        run_manifest["sha256"] = {path: sha256_file(out / path) for path in sorted(paths)}
        _dump(out / "run-manifest.json", run_manifest)
        stats["panels"] = _panel_summaries(elements)
        for element in elements:
            comparison = element.get("comparison")
            if not comparison:
                continue
            context = {"panel": element["panel"], "method": comparison["method"], "groups": comparison["groups"]}
            if comparison.get("pair"):
                canonical["change_records"].append({"step": "pair", **context, "id_column": comparison["pair"],
                                                    "complete_pairs": comparison["n_pairs"],
                                                    "unmatched_records": len(comparison["unmatched_source_rows"])})
            canonical["change_records"].append({"step": "contrast", **context, "status": comparison["status"]})
            canonical["uncertainty"].append(comparison["assumptions"])
        canonical.update({
            "status": "complete" if figures and len(elements) == len(panels) and not render_issues else "partial",
            "figure": figures[0] if figures else None, "figures": figures,
            "captions": [item["caption"] for item in figures],
            "caption": "\n\n".join(item["caption"] for item in figures),
            "panel_values": {"path": "data/panel-values.json", "panels": len(elements),
                             "sha256": sha256_file(data_dir / "panel-values.json")},
            "elements": elements,
            "quality_checks": {
                "artist_checks": {item["panel"]: item["artist_ok"] for item in elements},
                "render_issues": render_issues, "export_checks": [item["quality"] for item in figures],
                "independent_check": "python code/check_result.py --result result.json --out .",
            },
            "run_manifest": {"path": "run-manifest.json", "runtime": code["runtime"]},
            "audit": {"path": "quality-check.json"},
            "conclusion": _conclusion(elements),
            "artifacts": sorted(run_manifest["sha256"]),
        })
        from check_result import check

        _emit(out, case, canonical, plan, contract)
        audit = check(out / "result.json", out)
        _dump(out / "quality-check.json", audit)
        run_manifest["sha256"]["quality-check.json"] = sha256_file(out / "quality-check.json")
        _dump(out / "run-manifest.json", run_manifest)
        canonical["artifacts"] = sorted(run_manifest["sha256"])
        canonical["quality_checks"]["readback"] = {"path": "quality-check.json", "passed": len(audit["checks"]) - len(audit["failures"]),
                                                    "failures": audit["failures"]}
        if audit["failures"] and canonical["status"] == "complete":
            canonical["status"] = "partial"
            canonical["anomalies"].append({"kind": "readback_failed", "checks": audit["failures"]})
    except Exception as error:
        if args.inspect:
            print(json.dumps({"selection_issue": str(error)}, ensure_ascii=False))
            return 2
        canonical["anomalies"].append({"kind": "execution_failure", "detail": f"{type(error).__name__}: {error}"})
        if not canonical["uncertainty"]:
            canonical["uncertainty"].append("A required input or execution step could not be completed.")
    result = _emit(out, case, canonical, plan, contract)
    print(f"result={out / 'result.json'} status={result['status']} figures={len(canonical['figures'])}")
    return _status_code(canonical["status"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--task", default="", help="Override the case task.md")
    parser.add_argument("--input", default="", help="Override the case input directory")
    parser.add_argument("--plan", help="JSON panel, source, layout and contract mapping")
    parser.add_argument("--inspect", action="store_true", help="Print source inventory and selected table metadata")
    parser.add_argument("--out", default="/app/output")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--journal", choices=JOURNALS, help="Override the plan or default Nature preset")
    parser.add_argument("--lang", choices=("auto", "en", "zh"), default="auto")
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
