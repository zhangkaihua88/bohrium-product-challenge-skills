"""Plan and draw only the requested panels. Record their values and source rows."""
from __future__ import annotations

import re
from textwrap import fill as wrap

import numpy as np
import pandas as pd
from matplotlib import cbook, rcParams
from matplotlib.colors import to_rgb

from case_io import CaseError, _date_values
from contrasts import compare_means, comparison_spec, pair_positions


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


def infer_panels(case, text, frame, dictionary):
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
            for key in {column, dictionary[column]["label"]}:
                token = key.lower().replace("_", " ")
                if len(token) < 2:
                    continue
                found = re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", fragment)
                if found:
                    locations.append((found.start(), -len(token), column))
        return list(dict.fromkeys(column for _, _, column in sorted(locations)))

    grouped_by = re.search(r"\b(?:by|across|per)\s+([^.;\n]{1,72})", low)
    named_groups = mentions(frame.columns, grouped_by.group(1)) if grouped_by else []
    if named_groups and 2 <= frame[named_groups[0]].nunique() <= 16:
        group = named_groups[0]
    explicit_y = next(
        (case[key] for key in ("key_measure", "value_column", "y", "measure")
         if isinstance(case.get(key), str) and case[key] in numeric and case[key] != group),
        None,
    )
    chosen = mentions(numeric, low)
    response = explicit_y or next((column for column in chosen if column != group), None)
    if response is None:
        response = next((column for column in numeric if "strength" in column.lower()), None)
    if response is None:
        response = next((column for column in numeric if column != group), None)

    pairs = re.search(r"(?:relationship|correlation|association) (?:between|of) ([^;\n]{1,90}?) and ([^.;\n]{1,90})", low)
    versus = re.search(r"([^.;\n]{1,90}?) (?:vs\.?|versus|against) ([^.;\n]{1,90})", low)
    axes = {}
    for match in re.finditer(r"([^.;,\n]{1,100}?)\s+on\s+(?:the\s+)?([xy])(?:[ -]+axis)?\b", low):
        fields = mentions(numeric, match.group(1))
        if fields:
            axes[match.group(2)] = fields[-1]
    panels = []
    xy = None
    if set(axes) == {"x", "y"} and axes["x"] != axes["y"]:
        xy = (axes["x"], axes["y"])
    elif pairs or versus:
        match = pairs or versus
        a, b = (mentions(numeric, part) for part in match.groups())
        if a and b and a[0] != b[0]:
            xy = (a[0], b[0]) if pairs else (b[0], a[0])
    if xy:
        panel = {"type": "scatter", "x": xy[0], "y": xy[1], "group": group}
        if re.search(r"\bspearman\b|斯皮尔曼", low):
            panel["correlation"] = "spearman"
        if group and re.search(r"\bpooled\b|合并|整体", low):
            panel["correlation_scope"] = "both" if re.search(r"\bwithin[- ]|分组|组内", low) else "pooled"
        panels.append(panel)
    if re.search(r"correlation matrix|heat\s*map|相关矩阵|热图", low) and len(numeric) >= 2:
        panels.append({"type": "corr_heatmap", "columns": numeric})
    if group and re.search(r"proportion|count by|composition|占比|构成|计数", low):
        panels.append({"type": "bar_count", "x": group,
                       "normalize": bool(re.search(r"proportion|share|比例|占比", low))})
    explicit_mean = re.search(r"\b(means?|averages?)\b[^.;\n]{1,85}\b(by|across|per)\b|均值|平均值", low)
    explicit_box = re.search(r"\bbox[ -]?(?:plots?|and[- ]whisker)\b|箱线图|箱形图", low)
    explicit_hist = re.search(r"\bhistogram\b|直方图", low)
    if explicit_box and response and group:
        panels.append({"type": "box_strip", "x": group, "y": response})
    if explicit_hist and response:
        bins = re.search(r"\b(\d{1,3})[- ](?:bins?|bin histogram)\b", low)
        panels.append({"type": "hist", "y": response, **({"bins": int(bins.group(1))} if bins else {})})
    if response and group and explicit_mean and not explicit_box:
        err = "none"
        if re.search(r"\b(sd|standard deviation)\b|标准差", low):
            err = "sd"
        if re.search(r"\b(sem|standard error)\b|标准误", low):
            err = "sem"
        if re.search(r"95\s*%\s*(ci|confidence)|95\s*%\s*置信", low):
            err = "ci95"
        panels.append({"type": "bar_mean_err", "x": group, "y": response, "error": err})
    elif not explicit_box and not explicit_hist and response and group and (
        not panels or re.search(r"distribution|compare|by group|分布|比较|对比", low)
    ):
        panels.append({"type": "box_strip", "x": group, "y": response})
    elif not explicit_box and not explicit_hist and response and (
        not panels or re.search(r"distribution|分布", low)
    ):
        panels.append({"type": "hist", "y": response})
    elif not panels and group:
        panels.append({"type": "bar_count", "x": group})
    return panels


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
    ax.legend(handles, [wrap(label, 20) for label in labels], title=wrap(title, 20), frameon=False,
              loc="center left", bbox_to_anchor=(1.02, 0.5), borderaxespad=0.25)


def _scatter(ax, panel, view, x, y, group, dictionary):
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
    if group:
        _series_legend(ax, dictionary[group]["label"])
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


def _compare(ax, kind, panel, view, x, y, measurement_unit=""):
    comparison = None
    if "comparison" in panel:
        method, ordered_groups, pair = comparison_spec(panel["comparison"])
        comparison = {"method": method, "groups": ordered_groups, "pair": pair, "difference_unit": measurement_unit}
        if pair:
            rows = [(int(index), str(group), str(identity)) for index, group, identity
                    in view[[x, pair]].itertuples()]
            pair_ids, matched, unmatched = pair_positions(rows, ordered_groups)
            if not pair_ids:
                raise CaseError("No complete pairs were found for the requested two levels")
            matched_values = [view.loc[positions, y].astype(float).tolist() for positions in matched]
            pair_values = [
                {"id": identity, "reference_source_row": source_a, "target_source_row": source_b,
                 "reference_value": value_a, "target_value": value_b, "difference": value_b - value_a}
                for identity, source_a, source_b, value_a, value_b in zip(pair_ids, *matched, *matched_values)
            ]
            unmatched_values = [
                {"id": str(view.at[index, pair]), "group": str(view.at[index, x]),
                 "value": float(view.at[index, y]), "source_row": index}
                for index in unmatched
            ]
            comparison.update(pair_ids=pair_ids, pair_source_rows=matched, unmatched_source_rows=unmatched,
                              pair_values=pair_values, unmatched_observations=unmatched_values,
                              **compare_means(method, *matched_values))
            view = view.loc[sorted(matched[0] + matched[1])]
    groups = _groups(view, x, panel.get("order"), limit=16)
    entries, verified = [], True
    values_by_group = {}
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
        values_by_group[label] = vals.tolist()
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
                drawn = np.asarray(bars.lines[0].get_ydata(orig=False), dtype=float)
                verified &= bool(np.allclose(drawn, [mean]))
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
    ax.set_xlim(-0.55, len(entries) - 0.45)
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
            note += ". Group intervals use only complete matched pairs" if comparison and comparison["pair"] else (
                ". The calculation assumes independent records"
            )
    note += ". " + ", ".join(counts)
    result = {"groups": entries, "unit": unit, "error_definition": error if kind != "box_strip" else None,
              "artist_ok": bool(verified), "note": note, "source_rows": _row_ids(view), "n": len(view)}
    if comparison:
        a, b = comparison["groups"]
        if not comparison["pair"]:
            if a not in values_by_group or b not in values_by_group:
                raise CaseError("Both comparison groups need usable observations")
            comparison.update(compare_means(comparison["method"], values_by_group[a], values_by_group[b]))
        method_name = "Paired t" if comparison["pair"] else "Welch t"
        if comparison["pair"]:
            unmatched = comparison["unmatched_observations"]
            result["note"] += f". {comparison['n_pairs']} matched pairs"
            if 0 < len(unmatched) <= 5:
                labels = ", ".join(f"{item['id']} ({item['group']}, source row {item['source_row']})" for item in unmatched)
                result["note"] += f". Unmatched records excluded from the comparison: {labels}"
            elif unmatched:
                result["note"] += f". {len(unmatched)} unmatched records are identified in the paired evidence"
        if comparison["status"] == "complete":
            low, high = comparison["ci95"]
            suffix = f" {measurement_unit}" if measurement_unit else ""
            result["note"] += (
                f". {method_name} for {b} minus {a}, difference {comparison['difference']:.5g}{suffix}, "
                f"95% CI [{low:.5g}, {high:.5g}]{suffix}, two-sided p={comparison['p_value']:.5g}. "
                + comparison["assumptions"].rstrip(".")
            )
            result["comparison_label"] = f"{method_name}, p={comparison['p_value']:.3g}"
        else:
            result["note"] += f". {method_name} comparison unavailable. {comparison['reason']}"
        result["comparison"] = comparison
    return result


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


def _trend(ax, panel, view, x, y, group, dictionary):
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
        line, = ax.plot(ordered[x], ordered[y], marker=MARKERS[index], linestyle=LINESTYLES[index],
                       linewidth=1.0, markersize=3.5, color=COLORS[index], label=label)
        checked &= bool(np.array_equal(line.get_ydata(), ordered[y].to_numpy(dtype=float), equal_nan=True))
        valid = ordered[ordered[y].notna()]
        groups.append({"label": label, "source_rows": _row_ids(valid), "n": len(valid),
                       "gap_source_rows": _row_ids(ordered[ordered[y].isna()]),
                       "x_values": [str(value) for value in valid[x]], "y_values": valid[y].tolist()})
    if group:
        _series_legend(ax, dictionary[group]["label"])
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


def _luminance(color):
    linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in to_rgb(color)]
    return sum(channel * weight for channel, weight in zip(linear, (0.2126, 0.7152, 0.0722)))


def text_contrast(foreground, background):
    low, high = sorted((_luminance(foreground), _luminance(background)))
    return (high + 0.05) / (low + 0.05)


def correlation_label(value):
    if value is None:
        return "NA"
    return f"{value:+.2f}" if abs(value) >= 0.005 else "0.00"


def _heatmap(ax, panel, frame, dictionary, letter):
    columns = panel.get("columns") or measurement_columns(frame, dictionary)
    if not 2 <= len(columns) <= 16 or len(set(columns)) != len(columns):
        raise CaseError("A correlation panel requires 2–16 distinct columns; split larger matrices")
    method = panel.get("method", "pearson")
    missing = panel.get("missing", "pairwise")
    if method not in {"pearson", "spearman"} or missing not in {"pairwise", "listwise"}:
        raise CaseError("Use pearson or spearman, with pairwise or listwise missingness")
    data = frame[columns] if missing == "pairwise" else frame[columns].dropna()
    membership = {column: _row_ids(data[column].dropna()) for column in columns}
    plotted_rows = sorted({position for members in membership.values() for position in members})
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
    cmap = panel.get("cmap", "cividis")
    if cmap not in {"cividis", "coolwarm"}:
        raise CaseError("Correlation cmap must be cividis or coolwarm")
    edges = np.arange(len(columns) + 1) - 0.5
    plotted = ax.pcolormesh(edges, edges, np.ma.masked_invalid(as_array), cmap=cmap,
                            vmin=-1, vmax=1, shading="flat", rasterized=False)
    plotted.set_gid(f"viz-{letter}-heatmap-cells")
    plotted.cmap.set_bad("#e2e2e2")
    ax.set_aspect("equal")
    ax.invert_yaxis()
    labels = [dictionary[column]["label"] for column in columns]
    ax.set_xticks(range(len(columns)), [wrap(label, 20) for label in labels], rotation=48, ha="right")
    ax.set_yticks(range(len(columns)), [wrap(label, 20) for label in labels])
    bar = ax.figure.colorbar(plotted, ax=ax, fraction=0.045, pad=0.04, ticks=[-1, -0.5, 0, 0.5, 1])
    bar.set_label(f"{method.capitalize()} r")
    if bar.solids is not None:
        bar.solids.set_rasterized(False)
        bar.solids.set_edgecolor("face")
    annotate = panel.get("annotate", len(columns) <= 10 or cmap == "coolwarm")
    if not isinstance(annotate, bool):
        raise CaseError("Heatmap annotate must be a boolean")
    if cmap == "coolwarm" and not annotate:
        raise CaseError("Use numeric annotations with a diverging heatmap so grayscale retains the sign")
    annotation_pt = float(rcParams["font.size"])
    contrast_values = []
    for i, row in enumerate(matrix):
        for j, value in enumerate(row):
            if annotate or value is None:
                background = plotted.cmap(plotted.norm(value)) if value is not None else "#e2e2e2"
                color = max(("black", "white"), key=lambda text: text_contrast(text, background))
                artist = ax.text(j, i, correlation_label(value), color=color, ha="center", va="center", fontsize=annotation_pt)
                artist.set_gid(f"viz-{letter}-cell-{i}-{j}")
                contrast_values.append(text_contrast(color, background))
    all_n = [value for row in ns for value in row]
    return {"columns": columns, "matrix": matrix, "pairwise_n": ns, "method": method, "cmap": cmap,
            "column_source_rows": membership, "source_rows": plotted_rows, "n": len(plotted_rows),
            "annotation_font_pt": annotation_pt, "annotate": annotate,
            "minimum_annotation_contrast": min(contrast_values) if contrast_values else None,
            "missing_policy": missing, "color_limits": list(plotted.get_clim()),
            "artist_ok": bool(np.allclose(plotted.get_array().filled(np.nan).reshape(as_array.shape),
                                          as_array, equal_nan=True)),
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
    if "comparison" in panel:
        if kind not in {"bar_mean_err", "point_interval", "box_strip"}:
            raise CaseError("Explicit contrasts need a distribution or mean comparison panel")
        _, _, pair = comparison_spec(panel["comparison"])
        if pair in expected or pair and unit and pair != unit:
            raise CaseError("A paired contrast needs a separate identifier that matches any declared statistical unit")
        if pair and pair not in columns:
            columns.append(pair)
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
        result = _scatter(ax, panel, view, x, y, group, dictionary)
    elif kind == "hist":
        result = _histogram(ax, panel, view, y)
        ax.set_xlabel(_axis_label(y, dictionary))
        ax.set_ylabel("Count")
    elif kind in {"bar_mean_err", "box_strip", "point_interval"}:
        result = _compare(ax, kind, panel, view, x, y, dictionary[y]["unit"])
    elif kind == "bar_count":
        result = _counts(ax, panel, view, x)
        ax.set_ylabel(_axis_label(x, dictionary))
    elif kind == "line":
        result = _trend(ax, panel, view, x, y, group, dictionary)
    else:
        result = _heatmap(ax, panel, frame, dictionary, letter)
    if kind in {"line", "scatter", "bar_mean_err", "point_interval", "box_strip"}:
        ax.set_xlabel(_axis_label(x, dictionary))
        ax.set_ylabel(_axis_label(y, dictionary))
    for axis, column in (("x", x), ("y", y)):
        if column in log_columns:
            (ax.set_xscale if axis == "x" else ax.set_yscale)("log")
    title = f"{letter}  {panel.get('title') or default_title}"
    if result.get("comparison_label"):
        title += "\n" + result["comparison_label"]
    ax.set_title(title, loc="left", fontweight="bold", wrap=True)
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
