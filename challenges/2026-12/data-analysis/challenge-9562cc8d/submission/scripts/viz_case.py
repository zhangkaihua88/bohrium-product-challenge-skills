#!/usr/bin/env python3
"""Build publication figures, source evidence and typed result.json from one case."""
from __future__ import annotations

import argparse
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
from contract import resolve_result


VERSION = "1.1.0"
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
    if not 55 <= width <= 250 or not 42 <= height <= 270 or not 1 <= columns <= min(3, n) or not 300 <= dpi <= 1200:
        raise CaseError("Invalid layout width, height, columns or DPI")
    return {"span": span, "width_mm": width, "height_mm": height, "columns": columns,
            "rows": rows, "dpi": dpi, "font_size_pt": font}


def _configure_matplotlib(font_size, text_space, lang):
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
        "xtick.major.width": 0.65, "ytick.major.width": 0.65, "legend.fontsize": font_size - 0.5,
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


def _figures(frame, dictionary, panels, plan, source, out, journal, lang):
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
    next_letter = 0
    for index, group in enumerate(sets, 1):
        settings = _layout(plan, journal, len(group))
        font_info = _configure_matplotlib(settings["font_size_pt"], text, lang)
        fig, axes = plt.subplots(settings["rows"], settings["columns"], squeeze=False, layout="constrained",
                                 figsize=(settings["width_mm"] / 25.4, settings["height_mm"] / 25.4))
        elements, captions = [], []
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            for axis, panel in zip(axes.flat, group):
                letter = chr(ord("a") + next_letter)
                next_letter += 1
                try:
                    element = render_panel(axis, panel, frame, dictionary, letter)
                    variables = [item for item in (element["y_label"], element["x_label"]) if item and item != "Count"]
                    caption = f"({letter}) " + (" / ".join(variables) + ". " if variables else "") + element["note"] + "."
                    captions.append(caption)
                    elements.append(element)
                    if not element["artist_ok"]:
                        issues.append({"kind": "artist_check_failed", "panel": letter})
                except (CaseError, KeyError, TypeError, ValueError, OverflowError) as error:
                    axis.clear()
                    axis.set_axis_off()
                    axis.text(0.05, 0.6, f"{letter}  Panel unavailable", transform=axis.transAxes)
                    captions.append(f"({letter}) Panel unavailable. {error}")
                    issues.append({"kind": "panel_failed", "panel": letter, "request": panel, "detail": str(error)})
            for axis in list(axes.flat)[len(group):]:
                axis.set_axis_off()
            if plan.get("title"):
                fig.suptitle(str(plan["title"]), fontsize=settings["font_size_pt"] + 1, fontweight="bold")
            if not elements:
                plt.close(fig)
                continue
            fig.canvas.draw()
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
        plt.close(fig)
        if not files:
            continue
        source_label = source["path"] if "table" not in source else f"{source['path']} ({source.get('table') or 'recorded query'})"
        caption = "\n".join(captions + [f"Source is {source_label}."])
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
    for name in ("viz_case.py", "case_io.py", "charts.py", "contract.py", "check_result.py"):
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
            "plan": "code/plan.json", "runtime": runtime, "bundle_files": sorted(_relative(path, out) for path in bundled)}


def _emit(out, case, canonical, plan, contract):
    mapping = plan.get("field_map", {})
    if not isinstance(mapping, dict):
        mapping = {}
    result = resolve_result(case, canonical, mapping, contract)
    missing = result["output_contract_echo"]["missing_required"]
    if missing:
        canonical["anomalies"].append({"kind": "contract_required_unresolved", "fields": missing})
        if canonical["status"] == "complete":
            canonical["status"] = "partial"
        result = resolve_result(case, canonical, mapping, contract)
    _dump(out / "result.json", result)
    return result


def _conclusion(elements):
    findings = []
    for element in elements:
        prefix = f"Panel {element['panel']}"
        kind = element["type"]
        groups = element.get("groups", [])
        if kind in {"box_strip", "bar_mean_err"} and groups:
            statistic = "med" if kind == "box_strip" else "mean"
            best = max(groups, key=lambda item: item[statistic])
            desc = "median" if statistic == "med" else "mean"
            findings.append(f"{prefix} shows the largest observed {desc} of {element['y']} in {best['label']} "
                            f"({best[statistic]:.4g}, n={best['n']}).")
        elif kind == "scatter":
            for item in groups:
                if item["r"] is not None:
                    label = f" in {item['label']}" if item["label"] else ""
                    findings.append(f"{prefix} shows {element['correlation'].capitalize()} r={item['r']:.3f}{label} (n={item['n']}).")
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


def inspect_case(args, root, case_path, case, plan):
    items = inventory(root)
    report = {"case_id": case.get("case_id") or case.get("id"), "data_files": items,
              "output_contract": case.get("output_contract", case.get("outputContract"))}
    try:
        raw, source, _ = load_table(case, plan, root, case_path)
        dictionary, _ = data_dictionary(case, plan, root, raw)
        report.update({"selected_source": source, "dictionary": dictionary,
                       "head": raw.head(3).replace(float("nan"), None).to_dict(orient="records")})
    except (OSError, ValueError, ImportError, KeyError) as error:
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
        if args.plan:
            plan = read_object(args.plan)
        if args.inspect:
            return inspect_case(args, root, case_path, case, plan)
        if not case_path.is_relative_to(root):
            raise CaseError("case.json must be under the input directory")
        through = case.get("output_contract", case.get("outputContract"))
        if isinstance(through, str) and through.lower().endswith(".json"):
            contract_path = input_path(root, through)
            contract = json.loads(contract_path.read_text(encoding="utf-8-sig"))
        else:
            contract_path = None
        work.mkdir(parents=True, exist_ok=True)
        raw, source, source_spec = load_table(case, plan, root, case_path)
        dictionary, dictionary_path = data_dictionary(case, plan, root, raw)
        from charts import infer_panels

        panels = plan.get("panels", case.get("panels"))
        if panels is not None and (
            not isinstance(panels, list) or not 1 <= len(panels) <= 8
            or not all(isinstance(panel, dict) for panel in panels)
        ):
            raise CaseError("panels must be a list of 1–8 panel objects")
        cleaning_config = plan.get("cleaning", {})
        if not isinstance(cleaning_config, dict):
            raise CaseError("cleaning must be an object")
        frame, cleaning = prepare_table(raw, dictionary, cleaning_config, panels or [])
        if not panels:
            panels = infer_panels(case, _case_text(case, task_path), frame, dictionary)
            plan_source = "inferred from observed fields and task text; review against task requirements"
        else:
            plan_source = "explicit panel plan"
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
        code = _write_replay(out, root, case_path, task_path, source, dictionary_path, plan, args.journal, args.lang)
        if contract_path:
            copy = _snapshot_file(contract_path, root, out / "code/input")
            code["bundle_files"].append(_relative(copy, out))
        stats = _profile(frame, dictionary, len(raw))
        canonical.update({
            "status": "partial", "sources": [source], "data_dictionary": dictionary, "statistics": stats,
            "cleaning": cleaning, "cleaning_rules": cleaning["rules"],
            "cleaned_data": {"path": _relative(table_path, out), "sha256": sha256_file(table_path),
                             "rows": len(frame), "row_key": frame.index.name},
            "code": code, "chart_choice": {"source": plan_source, "panels": panels},
            "change_records": [{"step": "select", "rows": len(raw), "path": source["path"]},
                               {"step": "clean", "rows": len(frame), "duplicate_policy": cleaning["duplicate_policy"]}],
            "uncertainty": ["Summaries describe the supplied observations. Sampling and causal conclusions need a study design.",
                            "Group summaries alone do not establish a difference beyond the observed sample."],
        })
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
        figures, elements, render_issues = _figures(frame, dictionary, panels, plan, source, out, args.journal, args.lang)
        canonical["anomalies"].extend(render_issues)
        _dump(data_dir / "panel-values.json", elements)
        run_manifest = {"version": VERSION, "source": source, "plan": code["plan"], "code": code,
                        "figures": figures, "cleaned_data": canonical["cleaned_data"],
                        "runtime": code["runtime"], "figure_data": "data/panel-values.json"}
        paths = set(code["bundle_files"]) | {"data/cleaned.csv", "data/panel-values.json"}
        for figure in figures:
            paths.update(figure[kind] for kind in ("png", "pdf", "svg", "grayscale_preview", "caption_path") if kind in figure)
        run_manifest["sha256"] = {path: sha256_file(out / path) for path in sorted(paths)}
        _dump(out / "run-manifest.json", run_manifest)
        canonical.update({
            "status": "complete" if figures and len(elements) == len(panels) and not render_issues else "partial",
            "figure": figures[0] if figures else None, "figures": figures,
            "captions": [item["caption"] for item in figures],
            "caption": "\n\n".join(item["caption"] for item in figures),
            "panel_values": {"path": "data/panel-values.json", "panels": len(elements),
                             "sha256": sha256_file(data_dir / "panel-values.json")},
            "quality_checks": {
                "artist_checks": {item["panel"]: item["artist_ok"] for item in elements},
                "render_issues": render_issues, "export_checks": [item["quality"] for item in figures],
                "independent_check": "python code/check_result.py --result result.json --out .",
            },
            "run_manifest": {"path": "run-manifest.json", "runtime": code["runtime"]},
            "conclusion": _conclusion(elements),
            "artifacts": sorted(run_manifest["sha256"]),
        })
    except Exception as error:
        if args.inspect:
            print(json.dumps({"selection_issue": str(error)}, ensure_ascii=False))
            return 2
        canonical["anomalies"].append({"kind": "execution_failure", "detail": f"{type(error).__name__}: {error}"})
        if not canonical["uncertainty"]:
            canonical["uncertainty"].append("A required input or execution step could not be completed.")
    result = _emit(out, case, canonical, plan, contract)
    print(f"result={out / 'result.json'} status={result['status']} figures={len(canonical['figures'])}")
    return _status_code(result["status"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--task", default="", help="Override the case task.md")
    parser.add_argument("--input", default="", help="Override the case input directory")
    parser.add_argument("--plan", help="JSON panel, source, layout and contract mapping")
    parser.add_argument("--inspect", action="store_true", help="Print source inventory and selected table metadata")
    parser.add_argument("--out", default="/app/output")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--journal", choices=JOURNALS, default="nature")
    parser.add_argument("--lang", choices=("auto", "en", "zh"), default="auto")
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
