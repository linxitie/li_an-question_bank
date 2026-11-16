"""Obsidian Markdown frontmatter 解析工具。

方案 A 后 Obsidian 是只读知识库，本模块不再包含任何审核回写逻辑。
"""

from __future__ import annotations

import re

_FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n?(.*)$", re.S)


def parse_note(text: str) -> tuple[dict[str, str], str]:
    """解析 Markdown frontmatter，返回 (fields, body)。"""
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    fields: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1]
        fields[key.strip()] = value
    return fields, match.group(2)
