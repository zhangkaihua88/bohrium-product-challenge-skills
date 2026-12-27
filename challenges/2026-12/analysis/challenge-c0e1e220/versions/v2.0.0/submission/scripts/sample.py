"""Construct the statistical sample once. Every later output uses the same table."""
from collections import Counter, defaultdict
from decimal import Decimal
import csv
import math

import stat_analysis as sa
import stat_io as sio


def save(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(fields)
        writer.writerows(rows)


def compare_sources(primary, tables, fields, numeric, tokens):
    """Count the same projection with multiplicities, independent of row order."""
    def counts(t):
        idx = [t.index_of(c) for c in fields]
        def cell(c, v):
            s = str(v).strip()
            if v is None or s.lower() in tokens:
                return None
            if c in numeric:
                x = sio.to_number(v, tokens)
                return Decimal(str(x)) if x is not None else s
            return s
        return Counter(tuple(cell(c, row[j]) for c, j in zip(fields, idx)) for row in t.rows)
    records = []
    for tab in tables:
        if tab is primary:
            continue
        ref = {"source": tab.source.name if tab.source else "inline", "rows": len(tab),
               "fields": fields, "role": tab.role}
        if any(tab.index_of(c) is None for c in fields):
            ref["status"] = "different_projection"
        else:
            a, b = counts(primary), counts(tab)
            ref.update(status="match" if a == b else "different", primary_only=sum((a-b).values()),
                       other_only=sum((b-a).values()))
        records.append(ref)
    return records


def experiment_id(case, dictionary, table):
    for key in ("experimental_unit", "pair_id", "subject", "unit_column", "id_column"):
        if isinstance(case.get(key), str):
            return case[key]
    for c, meta in dictionary.items():
        if meta.get("role") in ("experimental_unit", "subject", "unit", "sample") and table.index_of(c) is not None:
            return c


def selected(row, table, clauses):
    for rule in clauses:
        idx = table.index_of(rule["column"])
        if idx is None:
            raise ValueError("Unknown filter column " + rule["column"])
        x, target = str(row[idx]).strip(), rule["value"]
        op = rule.get("op", "in" if isinstance(target, list) else "=")
        if op in ("=", "==", "!=", "in", "not in"):
            values = target if isinstance(target, list) else [target]
            # Preserve textual codes such as 01. Numeric targets request numeric comparison.
            match = any((sio.to_number(x, set()) == t if isinstance(t, (int, float))
                         else x == str(t).strip()) for t in values)
            keep = match != (op in ("!=", "not in"))
        elif op == "contains":
            keep = str(target) in x
        elif op in (">=", ">", "<=", "<"):
            v, t = sio.to_number(x, set()), sio.to_number(target, set())
            keep = v is not None and t is not None and {
                ">=": v >= t, ">": v > t, "<=": v <= t, "<": v < t}[op]
        else:
            raise ValueError("Unknown filter operator " + op)
        if not keep:
            return False
    return True


def prepare(case, plan, table, tables, dictionary, tokens, out, canon):
    group, value, second = plan.get("group"), plan["value"], plan.get("value2")
    kind = plan["kind"]
    unit = experiment_id(case, dictionary, table)
    keys = case.get("key_columns") or case.get("unique_key") or case.get("id_columns") or []
    if isinstance(keys, str):
        keys = [keys]
    required = list(dict.fromkeys(c for c in [group, value, second, unit] if c))
    numeric = [] if kind == "categorical" else [c for c in [value, second] if c]
    fields = list(dict.fromkeys(keys + required))
    idx = {c: table.index_of(c) for c in fields}
    if any(i is None for i in idx.values()):
        raise ValueError("Unknown field(s) " + str([c for c, i in idx.items() if i is None]))
    if unit and unit in (group, value, second):
        raise ValueError("Unit and analysis fields must be distinct")
    plan.update(experimental_unit=unit, keys=keys)
    if table.role=="inferred":
        plan["review"]="仅发现一个候选文件，请确认数据来源。"
    paired = plan.get("paired")
    if paired and (not unit or kind != "compare"):
        plan["withhold"] = "配对比较需要明确的配对标识、条件列与数值列。"
    canon["source_snapshot"] = "source_snapshot.csv"
    save(out / canon["source_snapshot"], table.columns, table.rows)
    canon["source_check"] = compare_sources(table, tables, fields, numeric, tokens)
    for mirror in canon["source_check"]:
        if mirror["status"] != "match":
            canon["uncertainty"].append(f"{mirror['source']} 的字段或行与主表不同，未合并。请核实查询范围。")
            if mirror["role"] in ("mirror", "replica", "snapshot"):
                plan["review"] = "镜像与主表不一致。"
    cfg = case.get("cleaning") or {}
    clauses = cfg.get("where") or []
    order = [str(v) for v in case.get("group_order", [])]
    if len(set(order)) != len(order):
        raise ValueError("group_order contains repeated levels")
    def text(r, c):
        return str(r[idx[c]]).strip() if r[idx[c]] is not None else ""
    def missing(r, c):
        return text(r, c).lower() in tokens
    decisions = [["", "", ""] for _ in table.rows]
    keysets, repeated, exact = defaultdict(list), [], {}
    eligible = []
    for i, raw in enumerate(table.rows):
        if not selected(raw, table, clauses):
            decisions[i][0] = "filtered"
            continue
        eligible.append(i)
        sig = tuple(str(x).strip() for x in raw)
        if sig in exact:
            repeated.append(i)
            decisions[i][1] = exact[sig]+1
        else:
            exact[sig] = i
        if keys:
            if any(missing(raw, k) for k in keys):
                decisions[i][0] = "missing_key"
            else:
                keysets[tuple(text(raw, k) for k in keys)].append(i)
    for members in keysets.values():
        initial = table.rows[members[0]]
        if any(table.rows[i] != initial for i in members[1:]):
            for i in members:
                decisions[i][0] = "conflicting_key"
            plan["review"] = "同一主键内容冲突，整组隔离待核实。"
        else:
            for i in members[1:]:
                decisions[i][0] = "duplicate_key"
    retained = [i for i in eligible if not decisions[i][0]]
    missing_counts = {c: sum(missing(table.rows[i], c) for i in retained) for c in required}
    invalid = {c: 0 for c in numeric}
    cells = defaultdict(list)
    levels = []
    for i in retained:
        r = table.rows[i]
        if group and not missing(r, group) and text(r, group) not in levels:
            levels.append(text(r, group))
        if any(missing(r, c) for c in required):
            decisions[i][0] = "missing:" + ",".join(c for c in required if missing(r, c))
            continue
        vals = [sio.to_number(r[idx[c]], tokens) for c in numeric]
        for c, v in zip(numeric, vals):
            if v is None:
                invalid[c] += 1
        if None in vals:
            decisions[i][0] = "invalid_number"
            plan["review"] = "存在不能按数值解释的记录，核实单位、小数点和缺失码。"
            continue
        g = text(r, group) if group else ""
        u = text(r, unit) if unit else i
        cells[u, g].append((i, vals))
    if kind=="compare" and not paired and len(levels)==2 and not order:
        canon["notes"].append("组别按来源首次出现顺序。请核实差值方向或明确 group_order。")
    if order and set(order) != set(levels):
        plan["withhold"] = "指定组别与过滤后来源组别不符，请用 cleaning.where 明确分析范围。"
        order = []
    order = order or levels
    if group:
        plan["group_order"] = order
    occurrences = defaultdict(set)
    for u, g in cells:
        occurrences[u].add(g)
    overlap = [u for u in occurrences if len(occurrences[u]) > 1]
    if paired and not order:
        plan["withhold"]="没有两个有效条件，无法配对。"
    if paired and len(order) != 2:
        plan["withhold"] = "本流程仅支持两个条件的成对比较。"
    if overlap and not paired and case.get("design") != "independent" and case.get("paired") is not False:
        plan["withhold"] = "同一标识跨组出现。需核实是否为同一单元，或各组独立编号。"
    if unit and kind == "categorical" and any(len(vals) > 1 for vals in cells.values()):
        plan["withhold"] = "分类重复观测需要明确每个单元的取值规则。"
    repeats = sum(len(m)-1 for m in cells.values())
    paired_ok = paired and unit and len(order) == 2
    cols = ([unit] + ([group] if group else []) + numeric) if unit and numeric else table.columns
    clean, sources = [], []
    for (u, g), members in cells.items():
        if paired_ok and len(occurrences[u]) != 2:
            for i, _ in members:
                decisions[i][0] = "incomplete_pair"
            continue
        if unit and numeric:
            avgs = [math.fsum(v[j] for _, v in members)/len(members) for j in range(len(numeric))]
            clean.append([u] + ([g] if group else []) + avgs)
        else:
            row = list(table.rows[members[0][0]])
            for c in required:
                row[idx[c]] = text(row, c)
            for c, x in zip(numeric, members[0][1]):
                row[idx[c]] = x
            clean.append(row)
        sources.append([i+1 for i, _ in members])
        for i, _ in members:
            decisions[i][0], decisions[i][2] = "used", len(clean)
    if group and set(order) != {str(row[cols.index(group)]) for row in clean}:
        plan["withhold"] = "至少一组无可用观测，不能更换比较对象。"
    counts = dict(Counter(d[0] for d in decisions))
    if counts.get("missing_key"):
        plan["review"] = "主键缺失的行已隔离，需确认身份。"
    cleaning = {
        "rows_in": len(table), "rows_after_filter": len(eligible), "rows_kept": len(retained),
        "rows_after_unit_aggregation": len(cells) if unit else None,
        "analysis_rows": len(clean), "technical_repeats": repeats if unit and numeric else 0,
        "action_counts": counts, "row_audit": "row_audit.csv", "missing_by_column": missing_counts,
        "missing_ratio_by_column": {c: n / len(retained) if retained else None for c, n in missing_counts.items()},
        "invalid_numeric": invalid, "duplicate_rows_exact": len(repeated),
        "duplicate_rule": "唯一键相同且整行一致保留首条，冲突或缺键隔离" if keys else "无唯一键，保留同值记录并标记",
        "duplicate_row_indexes": repeated[:50], "where": clauses,
        "missing_tokens": sorted(tokens), "required": required,
    }
    sample = sio.Table(cols, clean, source=table.source, query=table.query, table=table.table, role=table.role)
    sample.lineage = sources
    sample.duplicates = set(i+1 for i in repeated)
    canon.update(cleaning=cleaning, retained_n=len(retained), missing_values=missing_counts,
                 cleaned_table="cleaned.csv", duplicates={"exact_duplicate_rows": len(repeated),
                 "rule": cleaning["duplicate_rule"], "removed": counts.get("duplicate_key", 0),
                 "conflicting_rows": counts.get("conflicting_key", 0)})
    canon["change_records"].append({"field": "sample", "value": counts,
        "note": f"来源 {len(table)} 行，筛选后 {len(eligible)} 行，键核查后 {len(retained)} 行，分析表 {len(clean)} 行。"})
    if unit:
        canon["change_records"].append({"field": "experimental_unit", "value": unit,
            "units": len(cells), "units_in_multiple_groups": len(overlap),
            "note": f"按 {unit} 与条件取算术平均，每个单元等权。合并 {repeats} 条额外读数。" if numeric else "分类单元核对。"})
    if repeated and not keys:
        canon["uncertainty"].append("同值行未证明重复录入。保留原权重，请核实记录身份。")
    if any(missing_counts.values()) or counts.get("incomplete_pair"):
        canon["uncertainty"].append("只用所需字段完整的记录，未插补。缺测若与响应相关，完整样本结果可能偏倚。")
    if any((v or 0) > .5 for v in cleaning["missing_ratio_by_column"].values()):
        plan["review"] = "分析字段缺失超过一半。"
    if not unit and kind in ("compare", "correlation"):
        canon["uncertainty"].append("按每行一个独立观测分析。若存在未标注的批次聚类或重复测量，应按真实单元重算。")
    save(out / "row_audit.csv", ["source_row", "action", "same_as", "analysis_row"],
         [[n+1, *d] for n, d in enumerate(decisions)])
    save(out / "cleaned.csv", cols, clean)
    return sample

