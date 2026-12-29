"""Read one local drafting packet in source order. UTF-8 in, UTF-8 to stdout."""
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
    s = b.decode("utf-8-sig").replace("\r\n", "\n")
    if not s.strip() or "\x00" in s:
        raise ValueError("空文件或非文本")
    return s, hashlib.sha256(b).hexdigest()


def run(entry):
    raw, digest = load(entry)
    obj = json.loads(raw)
    print(f"【{entry.name} SHA256 {digest}】\n{raw}")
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
    for name in ordered:
        try:
            p = below(folder, name)
            content, digest = load(p)
            print(f"\n【{name} SHA256 {digest}】\n{content}")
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
