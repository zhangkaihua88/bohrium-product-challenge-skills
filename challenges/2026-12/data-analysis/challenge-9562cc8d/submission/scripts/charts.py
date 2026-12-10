"""Plan and draw only the requested panels. Record their values and source rows."""
from __future__ import annotations

import re
from textwrap import fill as wrap

import numpy as np
import pandas as pd
from matplotlib import cbook

from case_io import CaseError, _date_values


COLORS = ("#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#333333", "#F0E442")
MARKERS = ("o", "s", "^", "D", "v", "P", "X", "*")
LINESTYLES = ("-", "--", "-.", ":", "--", "-.", ":", "-")
TYPES = {"hist", "scatter", "box_strip", "bar_mean_err", "point_interval", "bar_count", "line", "corr_heatmap"}
ID_NAMES = {"id", "index", "row", "row_id", "sample_id", "replicate", "编号", "序号"}
GROUP_NAMES = {"class", "species", "cultivar", "label", "group", "treatment", "condition", "类别", "品种", "组别"}


def measurement_columns(frame, dictionary):
    return [
        column for column in frame
        if pd.api.types.is_numeric_dtype(frame[column])
        and not pd.api.types.is_bool_dtype(frame[column])
        and column.lower() not in ID_NAMES
        and not column.lower().endswith(("_id", "_index"))
        and not (column.lower() in GROUP_NAMES and frame[column].nunique() <= 12)
        and dictionary[column]["role"] not in {"id", "identifier", "group", "class", "category", "label"}
        and dictionary[column]["type"] not in {"category", "categorical", "string", "label"}
        and frame[column].nunique() > 1
    ]


def infer_panels(case, text, frame, dictionary, *, strict=False):
    """Descriptive fallback; a task-specific plan controls axes and requested figures."""
    numeric = measurement_columns(frame, dictionary)
    group = next(
        (case[key] for key in ("group_column", "group", "hue", "by")
         if isinstance(case.get(key), str) and case[key] in frame),
        None,
    )
    if group is None:
        group = next((column for column in frame
                      if (column.lower() in GROUP_NAMES or dictionary[column]["role"] in {"group", "class", "category"})
                      and 2 <= frame[column].nunique() <= 8), None)
    low = text.lower().replace("_", " ")

    def mentions(columns, fragment):
        locations = []
        for column in columns:
            for key in (column, dictionary[column]["label"]):
                token = key.lower().replace("_", " ")
                if not token:
                    continue
                found = re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", fragment)
                if found:
                    locations.append((found.start(), -len(token), column))
        return list(dict.fromkeys(column for _, _, column in sorted(locations)))

    by = re.search(r"\b(?:by|across|per)\s+([^.;:\n]{1,70})", low)
    if by:
        named_groups = mentions([name for name in frame if 2 <= frame[name].nunique() <= 16], by.group(1))
        if named_groups:
            group = named_groups[0]
    explicit_y = next(
        (case[key] for key in ("key_measure", "value_column", "y", "measure")
         if isinstance(case.get(key), str) and case[key] in numeric and case[key] != group),
        None,
    )
    chosen = mentions(numeric, low)
    response = explicit_y or next((column for column in chosen if column != group), None)
    if response is None and not strict:
        response = next((column for column in numeric if "strength" in column.lower()), None)
    if response is None and not strict:
        response = next((column for column in numeric if column != group), None)

    intents = []
    panels = []

    def add(match, panel):
        if match:
            intents.append(match)
            if panel:
                panels.append((match.start(), panel))

    pairs = re.search(r"(?:relationship|correlation|association) (?:between|of) ([^;\n]{1,90}?) and ([^.;\n]{1,90})", low)
    versus = re.search(r"([^.;\n]{1,90}?) (?:vs\.?|versus|against) ([^.;\n]{1,90})", low)
    scatter = re.search(r"\bscatter\b|散点", low)
    axes = {}
    for match in re.finditer(r"([^.;!?\n]{1,90}?)\s+(?:on\s+(?:the\s+)?|as\s+)([xy])(?:[- ]axis)?\b", low):
        columns = mentions(numeric, match.group(1))
        if columns:
            axes[match.group(2)] = columns[-1]
    if len(axes) < 2 and (pairs or versus):
        match = pairs or versus
        a, b = (mentions(numeric, part) for part in match.groups())
        if a and b:
            x, y = (a[0], b[0]) if pairs else (b[0], a[0])
            axes = {"x": x, "y": y}
    method = "spearman" if re.search(r"\bspearman\b", low) else "pearson"
    scatter_panel = None
    if len(axes) == 2 and axes["x"] != axes["y"]:
        scatter_panel = {"type": "scatter", **axes, "group": group if group not in axes.values() else None}
        if scatter_panel["group"] and re.search(r"\bpooled\b|合并", low):
            scatter_panel["correlation_scope"] = "both" if re.search(r"within|组内", low) else "pooled"
        if method == "spearman":
            scatter_panel["correlation"] = method
    add(scatter or pairs or versus, scatter_panel)

    matrix = re.search(r"correlation matrix|heat\s*map|相关矩阵|热图", low)
    if matrix and len(numeric) >= 2:
        variables = mentions(numeric, re.split(r"[.;\n]", low[matrix.end():], maxsplit=1)[0])
        panel = {"type": "corr_heatmap", "columns": variables if len(variables) >= 2 else numeric, "method": method}
        if re.search(r"cell\s+n\b|(?:n|counts?)\s+(?:in|per)\s+(?:each\s+)?cell|每格样本", low):
            panel["annotate_n"] = True
        add(matrix, panel)
    count = re.search(r"proportion|count by|composition|占比|构成|计数", low)
    add(count, {"type": "bar_count", "x": group,
                "normalize": bool(re.search(r"proportion|share|比例|占比", low))} if group else None)

    mean = re.search(r"\b(?:means?|averages?)\b|均值|平均值", low)
    if mean and response and group:
        err = "none"
        if re.search(r"\b(sd|standard deviation)\b|标准差", low):
            err = "sd"
        if re.search(r"\b(sem|standard error)\b|标准误", low):
            err = "sem"
        if re.search(r"95\s*%\s*(ci|confidence)|95\s*%\s*置信", low):
            err = "ci95"
        mean_columns = mentions(numeric, low[mean.end():].split(".", 1)[0])
        mean_y = explicit_y or next((name for name in mean_columns if name != group), response)
        add(mean, {"type": "bar_mean_err", "x": group, "y": mean_y, "error": err})
    box = re.search(r"\bbox(?:[ -]?plot|[ -]and[ -]whisker)|箱[线形]图", low)
    add(box, {"type": "box_strip", "x": group, "y": response} if response and group else None)
    histogram = re.search(r"\bhistogram\b|直方图", low)
    add(histogram, {"type": "hist", "y": response} if response and not (by and group) else None)
    if panels:
        return [panel for _, panel in sorted(panels, key=lambda item: item[0])]
    if intents or strict and not response:
        return []
    if response and group:
        return [{"type": "box_strip", "x": group, "y": response}]
    if response:
        return [{"type": "hist", "y": response}]
    return [{"type": "bar_count", "x": group}] if group else []


def _axis_label(column, dictionary):
    metadata = dictionary[column]
    label, unit = metadata["label"], metadata["unit"]
    return f"{label} ({unit})" if unit else label


def _subset(frame, columns, log_columns=()):
    view = frame[list(dict.fromkeys(columns))].dropna().copy()
    for column in log_columns:
        view = view[view[column] > 0]
    if view.empty:
        raise CaseError("This panel has no usable observations after exclusions")
    if set(view.index) - set(frame.index):
        raise CaseError("Source row positions were lost")
    return view


def _groups(view, column, order=None, limit=8):
    if not column:
        return [(None, view)]
    text = view[column].map(str)
    labels = list(dict.fromkeys(text))
    if len(labels) > limit:
        raise CaseError(f"{column}: {len(labels)} levels exceed this panel's {limit}-level layout; split or explicitly filter")
    if order is not None:
        requested = list(map(str, order))
        if len(requested) != len(labels) or set(requested) != set(labels):
            raise CaseError("Panel order must name each present group once")
        labels = requested
    return [(label, view.loc[text == label]) for label in labels]


def _row_ids(view):
    return view.index.tolist()


def _r(x, y, method):
    if method == "none" or len(x) < 3 or len(set(x)) < 2 or len(set(y)) < 2:
        return None
    if method == "spearman":
        x = pd.Series(x).rank(method="average").to_numpy()
        y = pd.Series(y).rank(method="average").to_numpy()
    return float(np.clip(np.corrcoef(x, y)[0, 1], -1, 1))


def _fit(ax, x, y, color):
    if len(x) < 3 or len(set(x)) < 2:
        return None
    slope, intercept = map(float, np.polyfit(x, y, 1))
    bounds = np.array([min(x), max(x)])
    line, = ax.plot(bounds, slope * bounds + intercept, color=color, linestyle="--", linewidth=1.0, zorder=2)
    return {"slope": slope, "intercept": intercept, "x_endpoints": line.get_xdata().tolist(),
            "y_endpoints": line.get_ydata().tolist()}


def _series_legend(ax, title):
    handles, labels = ax.get_legend_handles_labels()
    labels = [wrap(label, 34, break_long_words=False, break_on_hyphens=False) for label in labels]
    width = ax.get_window_extent().width
    for columns in range(min(3, len(labels)), 0, -1):
        legend = ax.legend(handles, labels, title=title, loc="lower center", bbox_to_anchor=(0.5, 1.02),
                           ncols=columns, frameon=False, borderaxespad=0, handlelength=1.4,
                           columnspacing=1.1, handletextpad=0.5)
        if legend.get_window_extent().width <= width:
            break
    return legend


def _scatter(ax, panel, view, x, y, group):
    correlation = panel.get("correlation", "pearson")
    fit_mode = panel.get("fit", "none")
    scope = panel.get("correlation_scope", "groups")
    if correlation not in {"pearson", "spearman", "none"} or fit_mode not in {"none", "pooled", "by_group"}:
        raise CaseError("Unsupported correlation or fit mode")
    if scope not in {"groups", "pooled", "both"}:
        raise CaseError("correlation_scope is groups, pooled or both")
    if fit_mode != "none" and (panel.get("xscale") == "log" or panel.get("yscale") == "log"):
        raise CaseError("Specify the transformed column before fitting a line on a logarithmic axis")
    groups = []
    for index, (label, sub) in enumerate(_groups(view, group, panel.get("order"))):
        points = ax.scatter(sub[x], sub[y], s=19, alpha=0.78, linewidths=0.4, edgecolors="#242424",
                            color=COLORS[index], marker=MARKERS[index], label=f"{label} (n={len(sub)})" if group else None)
        offsets = np.asarray(points.get_offsets())
        x_drawn, y_drawn = offsets[:, 0], offsets[:, 1]
        fit = _fit(ax, x_drawn, y_drawn, COLORS[index]) if fit_mode == "by_group" else None
        groups.append({"label": label, "source_rows": _row_ids(sub), "n": len(sub),
                       "r": _r(x_drawn, y_drawn, "none" if group and scope == "pooled" else correlation), "fit": fit,
                       "artist_ok": bool(np.array_equal(offsets, sub[[x, y]].to_numpy())),
                       "marker": MARKERS[index]})
    pooled_fit = _fit(ax, view[x].to_numpy(), view[y].to_numpy(), "#303030") if fit_mode == "pooled" else None
    pooled_r = _r(view[x].to_numpy(), view[y].to_numpy(), correlation) if group and scope in {"pooled", "both"} else None
    summary = ", ".join(f"{entry['label'] + ': ' if entry['label'] else ''}n={entry['n']}"
                        + (f", r={entry['r']:.3f}" if entry["r"] is not None else "")
                        for entry in groups)
    note = f"Individual observations ({summary})"
    if correlation != "none" and (not group or scope != "pooled"):
        note += f". Coefficients are {correlation.capitalize()} r" + (" within groups" if group else "")
    if pooled_r is not None:
        note += f". Pooled {correlation.capitalize()} r={pooled_r:.3f} (n={len(view)} across groups)"
    if pooled_fit or any(entry["fit"] for entry in groups):
        note += ". Dashed line shows " + ("pooled" if pooled_fit else "within-group") + " ordinary least squares"
    if fit_mode != "none" and not (pooled_fit or all(entry["fit"] is not None for entry in groups)):
        note += ". A fit requires at least three pairs and a varying x"
    return {"groups": groups, "correlation": correlation, "correlation_scope": scope,
            "pooled_r": pooled_r, "pooled_fit": pooled_fit, "note": note,
            "artist_ok": all(entry["artist_ok"] for entry in groups)}


def _histogram(ax, panel, view, y):
    values = view[y].to_numpy(dtype=float)
    bins = panel.get("bins", "auto")
    if isinstance(bins, int) and not 1 <= bins <= 100:
        raise CaseError("Histogram bin count must be 1–100")
    if isinstance(bins, list) and not 2 <= len(bins) <= 101:
        raise CaseError("Histogram needs 2–101 explicit edges")
    counts, edges = np.histogram(values, bins=bins)
    bars = ax.bar(edges[:-1], counts, width=np.diff(edges), align="edge", color=COLORS[0],
                  alpha=0.82, edgecolor="white", linewidth=0.55)
    drawn = [int(bar.get_height()) for bar in bars]
    ax.set_ylim(bottom=0)
    return {"counts": drawn, "edges": edges.tolist(), "artist_ok": drawn == counts.tolist(),
            "range_excluded": int(len(view) - counts.sum()),
            "note": f"Counts per bin, n={int(counts.sum())}. Left-inclusive bins, with the rightmost edge included"
                    + (f". {len(view) - int(counts.sum())} observations outside the requested bin range"
                       if int(counts.sum()) != len(view) else "")}


def _error_bounds(values, method):
    center = float(np.mean(values))
    n = len(values)
    if method == "none" or n < 2:
        return None
    sd = float(np.std(values, ddof=1))
    if method == "sd":
        return [center - sd, center + sd]
    if method == "sem":
        return [center - sd / np.sqrt(n), center + sd / np.sqrt(n)]
    if method == "ci95":
        from intervals import critical_t95

        half = critical_t95(n - 1) * sd / np.sqrt(n)
        return [center - half, center + half]
    raise CaseError("Error bars must be none, sd, sem or ci95")


def _compare(ax, kind, panel, view, x, y):
    groups = _groups(view, x, panel.get("order"), limit=16)
    entries, verified = [], True
    unit = panel.get("unit")
    show_log = panel.get("yscale") == "log"
    error = panel.get("error", "sd" if kind in {"bar_mean_err", "point_interval"} else "none")
    if kind == "bar_mean_err" and show_log:
        raise CaseError("Mean bars use a zero baseline. Use a point or box panel for a log scale.")
    for index, (label, sub) in enumerate(groups):
        vals = sub[y].to_numpy(dtype=float)
        units = []
        if unit:
            for label_unit, rows in sub.groupby(unit, sort=False):
                units.append({"label": str(label_unit), "source_rows": _row_ids(rows), "mean": float(rows[y].mean())})
            vals = np.asarray([item["mean"] for item in units], dtype=float)
        stats = cbook.boxplot_stats(vals, whis=1.5)[0]
        entry = {"label": label, "source_rows": _row_ids(sub), "n": len(vals),
                 "mean": float(np.mean(vals)), "sd": float(np.std(vals, ddof=1)) if len(vals) > 1 else None,
                 **{key: float(stats[key]) for key in ("q1", "med", "q3", "whislo", "whishi")}}
        if unit:
            entry.update({"units": units, "n_observations": len(sub)})
        color = COLORS[index % len(COLORS)]
        if kind == "box_strip":
            box = ax.bxp([stats], positions=[index], widths=0.47, manage_ticks=False, showfliers=False,
                         patch_artist=True, boxprops={"facecolor": "white", "edgecolor": "#414141"},
                         medianprops={"color": "#171717", "linewidth": 1.15})
            shift = np.random.default_rng(index).uniform(-0.19, 0.19, len(vals))
            points = ax.scatter(index + shift, vals, alpha=0.65, s=14, color=color, linewidths=0, zorder=3,
                                marker=MARKERS[index % len(MARKERS)])
            verified &= bool(np.array_equal(np.asarray(points.get_offsets())[:, 1], vals)
                             and np.allclose(box["medians"][0].get_ydata(), stats["med"]))
        else:
            bounds = _error_bounds(vals, error)
            entry["error_bounds"] = bounds
            mean = entry["mean"]
            asymmetric = [[mean - bounds[0]], [bounds[1] - mean]] if bounds else None
            if kind == "point_interval":
                bars = ax.errorbar([index], [mean], yerr=asymmetric, fmt=MARKERS[index % len(MARKERS)],
                                   capsize=3, color=color, markeredgecolor="#303030", markersize=5)
                verified &= bool(np.allclose(bars.lines[0].get_ydata(), [mean]))
            else:
                bars = ax.bar(index, mean, color=color, alpha=0.82, width=0.66, edgecolor="#303030",
                              linewidth=0.5, hatch=("/", "", "\\", ".", "o")[index % 5],
                              yerr=asymmetric, capsize=2.5)
                verified &= bool(np.isclose(bars[0].get_height(), mean))
                bars = bars.errorbar
            if bounds:
                endpoints = bars.lines[2][0].get_segments()[0][:, 1]
                verified &= bool(np.allclose(endpoints, bounds))
        entries.append(entry)
    if unit:
        count_labels = panel.get("count_labels", {})
        if not isinstance(count_labels, dict) or any(
            not isinstance(label, str) or not label.strip() for label in count_labels.values()
        ):
            raise CaseError("count_labels must map units and observations to display text")
        unit_label = count_labels.get("units", "Units")
        observation_label = count_labels.get("observations", "Observations")
        tick_labels = [
            "\n".join((
                wrap(entry["label"], 16),
                wrap(f"{unit_label}: {entry['n']}", 24),
                wrap(f"{observation_label}: {entry['n_observations']}", 24),
            ))
            for entry in entries
        ]
    else:
        tick_labels = [wrap(entry["label"], 16) + f"\n(n={entry['n']})" for entry in entries]
    ax.set_xticks(range(len(entries)), tick_labels,
                  rotation=30 if len(entries) > 5 else 0,
                  ha="right" if len(entries) > 5 else "center")
    if kind == "box_strip":
        note = ("Dots are within-unit means" if unit else "Dots are individual observations")
        note += ". The box is Q1–Q3 with the median. Whiskers reach values within 1.5×IQR"
    else:
        if kind == "bar_mean_err":
            low, high = ax.get_ylim()
            ax.set_ylim(min(0, low if low < 0 and any(
                item["mean"] < 0 or (item["error_bounds"] and item["error_bounds"][0] < 0) for item in entries
            ) else 0), max(0, high))
        descriptors = {"none": "no error bars", "sd": "±1 sample SD", "sem": "±1 standard error of the mean",
                       "ci95": "two-sided 95% Student t confidence interval for the mean"}
        note = "Points show means" if kind == "point_interval" else "Bars show means"
        if error != "none":
            note += ". Error bars are " + descriptors[error]
        if error != "none" and any(item["error_bounds"] is None for item in entries):
            note += ". Error bar width is unavailable for n < 2"
    if unit:
        note += f". {unit} is the analysis unit. Each included unit contributes one mean with equal weight"
        counts = [f"{entry['label']} ({unit_label}: {entry['n']}, {observation_label}: {entry['n_observations']})"
                  for entry in entries]
    else:
        counts = [f"{entry['label']} n={entry['n']} records" for entry in entries]
        if kind != "box_strip" and error in {"sem", "ci95"}:
            note += ". The calculation assumes independent records"
    note += ". " + ", ".join(counts)
    return {"groups": entries, "unit": unit, "error_definition": error if kind != "box_strip" else None,
            "artist_ok": bool(verified), "note": note}


def _counts(ax, panel, view, x):
    groups = _groups(view, x, panel.get("order"), limit=24)
    entries = [{"label": label, "source_rows": _row_ids(sub), "n": len(sub)} for label, sub in groups]
    normalized = panel.get("normalize", False)
    amounts = [entry["n"] / len(view) if normalized else entry["n"] for entry in entries]
    bars = ax.barh(range(len(entries)), amounts, color=COLORS[0], alpha=0.82)
    for entry, bar in zip(entries, bars):
        entry["value"] = float(bar.get_width())
    ax.set_yticks(range(len(entries)), [entry["label"] for entry in entries])
    ax.set_xlim(left=0, right=1 if normalized else None)
    ax.invert_yaxis()
    ax.set_xlabel("Proportion" if normalized else "Count")
    return {"groups": entries, "denominator": len(view), "normalized": normalized,
            "artist_ok": bool(np.allclose([bar.get_width() for bar in bars], amounts)),
            "note": f"{'Group proportions' if normalized else 'Group counts'} among {len(view)} rows with a group label"}


def _trend(ax, panel, view, x, y, group):
    if not pd.api.types.is_numeric_dtype(view[x]):
        view = view.assign(**{x: _date_values(view[x])}).dropna(subset=[x])
    if view.empty:
        raise CaseError(f"No readable time values in {x!r}")
    groups, checked = [], True
    included = view[view[y].notna()]
    if included.empty:
        raise CaseError(f"No measured values in {y!r}")
    for index, (label, sub) in enumerate(_groups(view, group, panel.get("order"))):
        ordered = sub.sort_values(x, kind="stable")
        if ordered[x].duplicated().any():
            raise CaseError(f"Repeated x values in {x!r}. Use scatter or an explicitly aggregated query.")
        valid = ordered[ordered[y].notna()]
        line, = ax.plot(ordered[x], ordered[y], marker=MARKERS[index], linestyle=LINESTYLES[index],
                       linewidth=1.0, markersize=3.5, color=COLORS[index], label=f"{label} (n={len(valid)})" if group else None)
        checked &= bool(np.array_equal(line.get_ydata(), ordered[y].to_numpy(dtype=float), equal_nan=True))
        groups.append({"label": label, "source_rows": _row_ids(valid), "n": len(valid),
                       "gap_source_rows": _row_ids(ordered[ordered[y].isna()]),
                       "x_values": [str(value) for value in valid[x]], "y_values": valid[y].tolist()})
    if pd.api.types.is_datetime64_any_dtype(view[x]):
        from matplotlib.dates import AutoDateLocator, ConciseDateFormatter

        locator = AutoDateLocator(minticks=3, maxticks=6)
        ax.xaxis.set_major_locator(locator)
        ax.xaxis.set_major_formatter(ConciseDateFormatter(locator))
    gaps = len(view) - len(included)
    note = f"Observed points joined in x order within each series, n={len(included)}"
    if gaps:
        note += f". Breaks mark {gaps} positions with an unavailable y value"
    return {"groups": groups, "artist_ok": checked, "source_rows": _row_ids(included), "n": len(included),
            "ordered_positions": len(view), "date_axis": pd.api.types.is_datetime64_any_dtype(view[x]), "note": note}


def _heatmap(ax, panel, frame, dictionary):
    from matplotlib import colormaps

    columns = panel.get("columns") or measurement_columns(frame, dictionary)
    if not 2 <= len(columns) <= 16 or len(set(columns)) != len(columns):
        raise CaseError("A correlation panel requires 2–16 distinct columns; split larger matrices")
    method = panel.get("method", "pearson")
    missing = panel.get("missing", "pairwise")
    if method not in {"pearson", "spearman"} or missing not in {"pairwise", "listwise"}:
        raise CaseError("Use pearson or spearman, with pairwise or listwise missingness")
    data = frame[columns] if missing == "pairwise" else frame[columns].dropna()
    matrix, ns = [], []
    for a in columns:
        values, counts = [], []
        for b in columns:
            pair = data[[a, b]].dropna().to_numpy(dtype=float)
            values.append(_r(pair[:, 0], pair[:, 1], method))
            counts.append(len(pair))
        matrix.append(values)
        ns.append(counts)
    as_array = np.asarray(matrix, dtype=float)
    cmap = colormaps["coolwarm"].with_extremes(bad="#e2e2e2")
    plotted = ax.pcolormesh(as_array, cmap=cmap, vmin=-1, vmax=1, shading="flat",
                            edgecolors="white", linewidth=0.4)
    plotted.set_gid(f"correlation-cells-{panel['id']}")
    ax.set_aspect("equal")
    ax.invert_yaxis()
    labels = [dictionary[column]["label"] for column in columns]
    centers = np.arange(len(columns)) + 0.5
    ax.set_xticks(centers, [wrap(label, 20) for label in labels], rotation=45, ha="right", rotation_mode="anchor")
    ax.set_yticks(centers, [wrap(label, 20) for label in labels])
    bar = ax.figure.colorbar(plotted, ax=ax, fraction=0.045, pad=0.04, ticks=[-1, -0.5, 0, 0.5, 1])
    bar.set_label(f"{method.capitalize()} r")
    annotate_n = panel.get("annotate_n", len(columns) <= 6)
    if not isinstance(annotate_n, bool):
        raise CaseError("annotate_n is a boolean")
    for i, row in enumerate(matrix):
        for j, value in enumerate(row):
            if annotate_n or len(columns) <= 10 or value is None:
                label = f"{value:+.2f}".replace("-", "−") if value is not None else "NA"
                if annotate_n:
                    label += f"\nn={ns[i][j]}"
                rgb = cmap((value + 1) / 2 if value is not None else np.nan)[:3]
                linear = [item / 12.92 if item <= 0.04045 else ((item + 0.055) / 1.055) ** 2.4 for item in rgb]
                luminance = sum(channel * weight for channel, weight in zip(linear, (0.2126, 0.7152, 0.0722)))
                ax.text(j + 0.5, i + 0.5, label, color="white" if luminance <= 0.179 else "#151515",
                        ha="center", va="center", fontsize=6.5,
                        gid=f"correlation-label-{panel['id']}-{i}-{j}")
    all_n = [value for row in ns for value in row]
    return {"columns": columns, "matrix": matrix, "pairwise_n": ns, "method": method,
            "missing_policy": missing, "annotate_n": annotate_n, "color_limits": list(plotted.get_clim()),
            "source_rows_by_column": {column: _row_ids(data[column].dropna()) for column in columns},
            "artist_ok": bool(np.allclose(plotted.get_array().filled(np.nan).reshape(as_array.shape), as_array, equal_nan=True)),
            "note": f"{method.capitalize()} r, {missing} valid observations, n={min(all_n)}–{max(all_n)} per cell. "
                    "NA indicates fewer than three pairs or a constant variable. The color range is −1 to 1"}


def render_panel(ax, panel, frame, dictionary, letter):
    kind = panel.get("type")
    if kind not in TYPES:
        raise CaseError(f"Unknown panel type: {kind!r}")
    x, y, group = (panel.get(key) for key in ("x", "y", "group"))
    expected = {
        "scatter": (x, y), "line": (x, y), "hist": (y,), "box_strip": (x, y),
        "bar_mean_err": (x, y), "point_interval": (x, y), "bar_count": (x,), "corr_heatmap": (),
    }[kind]
    unit = panel.get("unit")
    if unit and kind not in {"box_strip", "bar_mean_err", "point_interval"}:
        raise CaseError("Within-unit aggregation applies to distribution and mean comparison panels")
    columns = list(expected) + ([group] if group and kind in {"scatter", "line"} else []) + ([unit] if unit else [])
    if any(column not in frame for column in columns) or len(columns) != len(set(columns)):
        raise CaseError(f"{kind} requires distinct columns from the input: {columns}")
    log_columns = [column for axis, column in (("x", x), ("y", y)) if panel.get(axis + "scale") == "log"]
    if log_columns and (
        kind not in {"scatter", "line", "box_strip"} or any(
            column not in expected or not pd.api.types.is_numeric_dtype(frame[column]) for column in log_columns
        ) or (kind == "box_strip" and x in log_columns)
    ):
        raise CaseError(f"Unsupported log axis for {kind}")
    if kind == "line":
        view = frame[columns].dropna(subset=[x] + ([group] if group else []))
        if x in log_columns:
            view = view[view[x] > 0]
        if y in log_columns:
            view = view.assign(**{y: view[y].where(view[y] > 0)})
    else:
        view = _subset(frame, columns, log_columns) if columns else frame
    default_title = {
        "scatter": "Association", "line": "Ordered observations", "hist": "Distribution",
        "box_strip": "Group distributions", "bar_mean_err": "Group means", "point_interval": "Group means and intervals",
        "bar_count": "Group composition",
        "corr_heatmap": "Correlation matrix",
    }[kind]
    if kind == "scatter":
        result = _scatter(ax, panel, view, x, y, group)
    elif kind == "hist":
        result = _histogram(ax, panel, view, y)
        ax.set_xlabel(_axis_label(y, dictionary))
        ax.set_ylabel("Count")
    elif kind in {"bar_mean_err", "box_strip", "point_interval"}:
        result = _compare(ax, kind, panel, view, x, y)
    elif kind == "bar_count":
        result = _counts(ax, panel, view, x)
        ax.set_ylabel(_axis_label(x, dictionary))
    elif kind == "line":
        result = _trend(ax, panel, view, x, y, group)
    else:
        result = _heatmap(ax, panel, frame, dictionary)
    if kind in {"line", "scatter", "bar_mean_err", "point_interval", "box_strip"}:
        ax.set_xlabel(_axis_label(x, dictionary))
        ax.set_ylabel(_axis_label(y, dictionary))
    for axis, column in (("x", x), ("y", y)):
        if column in log_columns:
            (ax.set_xscale if axis == "x" else ax.set_yscale)("log")
    title_pad = 6
    if group and kind in {"scatter", "line"}:
        legend = _series_legend(ax, _axis_label(group, dictionary))
        legend.set_gid(f"series-legend-{letter}")
        title_pad += legend.get_window_extent().height * 72 / ax.figure.dpi
    ax.set_title(f"{letter}  {panel.get('title') or default_title}", loc="left",
                 fontweight="bold", wrap=True, pad=title_pad)
    result.setdefault("source_rows", _row_ids(view) if columns else [])
    result.setdefault("n", len(view))
    if columns and result["n"] < len(frame):
        result["note"] += f". {len(frame) - result['n']} rows excluded by this panel"
    if log_columns:
        result["note"] += ". Logarithmic display for " + ", ".join(log_columns)
    result.update({"panel": letter, "type": kind, "x": x, "y": y, "group": group,
                   "excluded_rows": len(frame) - result["n"] if columns else 0,
                   "x_label": ax.get_xlabel(), "y_label": ax.get_ylabel(),
                   "axis_scales": {"x": ax.get_xscale(), "y": ax.get_yscale()}})
    return result
