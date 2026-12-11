#!/usr/bin/env python3
"""Convert a real OpenCode session export into a conversation-record JSONL trace.

The session is the genuine record of authoring and validating this Skill.
Only role + content are emitted; the access token never appears in the export
(verified), and the email / home path are scrubbed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "session-export-full.json"
OUT = HERE / "genuine-trace.jsonl"

SCRUB = [
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "<email>"),
    (re.compile(r"C:\\\\Users\\\\[^\\\\]+", re.I), "<home>"),
    (re.compile(r"C:\\Users\\[^\\]+", re.I), "<home>"),
    (re.compile(r"(?:sk|gho|ghp)-[A-Za-z0-9]{10,}"), "<key>"),
]


def scrub(text):
    for pattern, repl in SCRUB:
        text = pattern.sub(repl, text)
    return text


def part_text(part):
    if not isinstance(part, dict):
        return ""
    kind = part.get("type")
    if kind in ("text", "reasoning"):
        return part.get("text") or ""
    if kind == "tool":
        name = part.get("name")
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        snippet = json.dumps(state.get("input"), ensure_ascii=False)
        return f"[tool:{name}] {snippet[:600]}"
    return ""


def message_content(msg):
    if msg.get("type") == "user":
        return msg.get("text") or ""
    content = msg.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(t for t in (part_text(p) for p in content) if t)
    return ""


def main():
    data = json.loads(SRC.read_text(encoding="utf-8-sig"))
    lines = []
    for msg in data.get("messages", []):
        role = msg.get("type")
        if role not in ("user", "assistant", "tool", "system"):
            continue
        content = scrub(message_content(msg)).strip()
        if not content:
            continue
        lines.append(json.dumps({"role": role, "content": content}, ensure_ascii=False))
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {len(lines)} conversation records to {OUT}")


if __name__ == "__main__":
    main()
