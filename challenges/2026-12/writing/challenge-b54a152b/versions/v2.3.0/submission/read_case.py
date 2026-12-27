"""Read one local drafting packet in source order. UTF-8 in, UTF-8 to stdout."""
from decimal import Decimal, InvalidOperation
import re
import hashlib
import json
from pathlib import Path, PureWindowsPath
import sys


def below(root, relative):
    if not isinstance(relative, str) or not relative.strip():
        raise ValueError("路径应为非空文本")
    rel = PureWindowsPath(relative)
    if rel.anchor or ".." in rel.parts or ":" in relative:
        raise ValueError("仅接受本案目录下的相对路径")
    p = root.joinpath(*rel.parts).resolve()
    if root != p and root not in p.parents:
        raise ValueError("路径超出本案目录")
    return p


def load(p):
    b = p.read_bytes()
    s = b.decode("utf-8-sig")
    if not s.strip() or "\x00" in s:
        raise ValueError("空文件或非文本")
    return s, hashlib.sha256(b).hexdigest()


def unique(pairs):
    d = {}
    for key, value in pairs:
        if key in d:
            raise ValueError("重复字段 " + key[:50])
        d[key] = value
    return d


def invalid_value(token):
    raise ValueError("无效 JSON 数字 " + token)


def decode(text):
    try:
        return json.loads(text, object_pairs_hook=unique, parse_float=Decimal, parse_constant=invalid_value)
    except InvalidOperation as exc:
        raise ValueError("数字格式超出可处理范围") from exc


def display(text):
    # Decode string literals only. Preserve original numeric spelling and precision.
    def unescape(m):
        s = json.dumps(json.loads(m[0]), ensure_ascii=False)
        return s.encode("utf8", "backslashreplace").decode("utf8")
    return re.sub(r'"(?:[^"\\]|\\.)*"', unescape, text) if "\\u" in text else text


AMBIGUOUS = object()


def get(d, keys):
    if isinstance(d, dict):
        found = [d[k] for k in keys.split() if k in d]
        if len(found) == 1:
            return found[0]
        if found:
            return AMBIGUOUS


def number(x):
    if type(x) in (Decimal, int, str):
        s = str(x).replace("−", "-")
        if len(s) <= 50 and re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", s):
            try:
                return Decimal(s)
            except InvalidOperation:
                pass


def label(x):
    return x if isinstance(x, str) and len(x) <= 50 else ""


def vector(value, names):
    if isinstance(value, dict) and value.keys() == set(names):
        value = [value[n] for n in names]
    if isinstance(value, list) and len(value) == len(names) and all(
            type(n) is int and 0 <= n < 10**12 for n in value):
        return value


def counts(design, names):
    sizes = get(design, "group_sizes group_totals 各组总数 组别总数")
    total = vector(sizes, names)
    if sizes is not None and total is None:
        return {"待核": "各组总数与分组不匹配"}, None
    row = {"组序": names}
    batches = get(design, "batches n_batches 批次 批次数")
    each = get(design, "units_per_batch samples_per_batch 每批数量 每批样本数")
    allocation = get(design, "allocation 分配方式")
    # Only an explicit balanced allocation WITHIN every batch licenses division.
    if (not any(design.get(k) for k in ("paired", "crossover", "配对", "交叉"))
            and allocation in ("每批内等数随机分配", "每批等量分配", "每批均分",
                      "equal within each batch", "balanced within batches") and all(
            type(n) is int and 0 < n < 10**9 for n in (batches, each))):
        k, remainder = divmod(each, len(names))
        if remainder or (total is not None and total != [batches * k] * len(names)):
            return {"待核": "逐批等分与组数或各组总数不符"}, None
        row.update(批数=batches, 每批全部=each, 每批每组=k)
        total = [batches * k] * len(names)
    overall = get(design, "total_n total_units 总数 样本总数")
    if total and overall is not None and sum(total) != overall:
        return {"待核": "各组之和与总数不符"}, None
    if total:
        row["各组总数"] = total
    return row, total


def denominator(item, names, total):
    missing = get(item, "missing n_missing 缺测数 缺失数")
    valid = get(item, "valid_n n_valid n_analyzed sample_sizes 有效例数 实测数")
    if not names or (missing is None and valid is None):
        return {}
    if any(k in item for k in ("source", "stage", "phase", "subgroup", "来源", "阶段", "亚组")):
        return {"分母待核": "另列来源或分层，按原件确认所属组"}
    if get(item, "groups group_order 分组 组序") not in (None, names):
        return {"分母待核": "组序另列"}
    m, n = vector(missing, names), vector(valid, names)
    if (missing is not None and m is None) or (valid is not None and n is None):
        return {"分母待核": "按组数量不完整"}
    if total:
        if m:
            derived = [t - lost for t, lost in zip(total, m)]
            if min(derived) < 0 or (n and n != derived):
                return {"分母待核": "总数、缺测与实测不符"}
            return {"总数扣除缺测": derived}
        if n and any(x > t for x, t in zip(n, total)):
            return {"分母待核": "实测超过组总数"}
    return {"所列实测": n} if n else {}


def endpoint(obj, item, names, total):
    row = {}
    for title, keys in [("来源", "source 来源"), ("阶段", "phase stage 阶段"), ("终点", "endpoint outcome name 终点 指标"),
                        ("方向", "contrast 比较方向"), ("单位", "unit 单位")]:
        value = get(item, keys)
        if value is None and title == "方向":
            value = get(obj, keys)
        if label(value):
            row[title] = value
    row.update(denominator(item, names, total))
    estimates = "estimate difference adjusted adjusted_difference 点估计 差值 调整差值"
    for field in estimates.split():
        if field in item and number(item[field]) is not None:
            row[field] = str(item[field])
    ci = get(item, "ci ci95 confidence_interval 置信区间")
    if isinstance(ci, dict):
        ci = [get(ci, "low lower 下限"), get(ci, "high upper 上限")]
    if isinstance(ci, list) and len(ci) == 2 and all(number(x) is not None for x in ci):
        if number(ci[0]) > number(ci[1]):
            row["区间待核"] = "下限大于上限"
        else:
            row["区间"] = [str(x) for x in ci]
    return row


def checks(obj):
    d = get(obj, "design 设计")
    names = get(d, "groups group_order 分组 组序")
    total = None
    if isinstance(names, list) and 2 <= len(names) <= 12 and all(map(label, names)) and len(set(names)) == len(names):
        summary, total = counts(d, names)
        yield "/design" if "design" in obj else "/设计", summary
        if "待核" in summary:
            names = None
    else:
        names = None
    for key in "results endpoints outcomes 结果 终点".split():
        rows = obj.get(key) if isinstance(obj, dict) else None
        if not isinstance(rows, (list, dict)):
            continue
        for i, rec in (rows.items() if isinstance(rows, dict) else enumerate(rows)):
            if isinstance(rec, dict):
                row = endpoint(obj, rec, names, total)
                if row:
                    ptr = str(i).replace("~", "~0").replace("/", "~1")
                    yield f"/{key}/{ptr}", row


def notes(content, name):
    if name.lower().endswith(".json"):
        try:
            obj = decode(content)
        except ValueError as exc:
            print(content)
            print("【JSON 待核】", exc)
            return False
        print(display(content))
        for n, (path, row) in enumerate(checks(obj)):
            if n == 8:
                print("【其余请按原文核实】")
                break
            print("↳", json.dumps(path, ensure_ascii=False), json.dumps(row, ensure_ascii=False, separators=(",", ":")))
    else:
        print(content)
        tags = []
        for n, line in enumerate(content.splitlines(), 1):
            m = re.match(r"^\s*(?:[-*]\s*)?(已确认|已定计划|末句锁定|待核实|待查|已撤回|未采纳|已否决)[：:]", line)
            if m:
                tags.append(f"L{n} {m[1]}")
        if tags:
            print("↳ 行首原标注", " · ".join(tags[:12]))
    return True


def run(entry):
    raw, digest = load(entry)
    obj = decode(raw)
    print(f"【{entry.name} SHA256 {digest}】\n{display(raw)}")
    if not isinstance(obj, dict) or not isinstance(obj.get("materials"), list):
        raise ValueError("未提供路径列表。请直接读取本案材料")
    base = obj.get("material_base", ".")
    if isinstance(base, str) and "".join(base.lower().split()) in {
        "相对此input.json", "相对于此input.json", "相对input.json", "相对于input.json",
        "relativetoinput.json",
    }:
        base = "."
    folder = below(entry.parent, base)
    paths = obj["materials"]
    if not paths:
        raise ValueError("清单为空。请确认是否有内嵌材料")
    if not all(isinstance(s, str) for s in paths):
        raise ValueError("清单含非路径项。请直接读取本案材料")
    # A name controls presentation order only. The content determines authority.
    ordered = sorted(paths, key=lambda s: ("outline" in s.lower() or "提纲" in s))
    ok = True
    seen = {}
    for name in ordered:
        try:
            p = below(folder, name)
            if p not in seen:
                content, digest = load(p)
                seen[p] = (name, digest)
                print(f"\n【{name} SHA256 {digest}】")
                if not notes(content, name):
                    ok = False
            else:
                source, digest = seen[p]
                print(f"\n【{name} SHA256 {digest}】同一附件，见 {source}")
        except (OSError, ValueError, RuntimeError) as exc:
            ok = False
            print(f"\n【读取异常 {name!r} · {type(exc).__name__}】")
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("用法 python -B -X utf8 read_case.py 输入文件路径")
    try:
        sys.exit(run(Path(sys.argv[1]).resolve()))
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(f"请直接核对本案入口和附件。{type(exc).__name__} {exc}")
