# -*- coding: utf-8 -*-
"""七模块命名注册表（P3B 唯一命名源）。

为什么单独成文件：
    仓库名、Obsidian 显示名、frontmatter 必填字段、迁移别名都从 `modules.yaml`
    派生，避免脚本、文档、CI 三处各写一份后漂移。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

REGISTRY_PATH = Path(__file__).with_name("modules.yaml")


@dataclass(frozen=True)
class ModuleSpec:
    id: str
    name: str
    repo: str
    obsidian_name: str
    content_root: str
    kinds: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    required_fields: tuple[str, ...] = ()
    dirs: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class Registry:
    schema_version: int
    modules: dict[str, ModuleSpec]
    allowed_extensions: tuple[str, ...]
    max_file_mb: int
    max_total_mb: int

    @property
    def module_ids(self) -> tuple[str, ...]:
        return tuple(self.modules)


def load_registry(path: Path | str = REGISTRY_PATH) -> Registry:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    modules: dict[str, ModuleSpec] = {}
    for item in raw.get("modules") or []:
        spec = ModuleSpec(
            id=str(item["id"]),
            name=str(item["name"]),
            repo=str(item["repo"]),
            obsidian_name=str(item["obsidian_name"]),
            content_root=str(item.get("content_root") or "vault"),
            kinds=tuple(item.get("kinds") or ()),
            aliases=tuple(item.get("aliases") or ()),
            required_fields=tuple(item.get("required_fields") or ()),
            dirs={str(k): [str(x) for x in (v or [])] for k, v in (item.get("dirs") or {}).items()},
        )
        if spec.id in modules:
            raise ValueError(f"modules.yaml 中模块 id 重复：{spec.id}")
        modules[spec.id] = spec
    if not modules:
        raise ValueError("modules.yaml 未定义任何模块")
    return Registry(
        schema_version=int(raw.get("schema_version") or 1),
        modules=modules,
        allowed_extensions=tuple(raw.get("allowed_extensions") or [".md", ".png", ".jpg", ".jpeg", ".webp", ".svg"]),
        max_file_mb=int(raw.get("max_file_mb") or 20),
        max_total_mb=int(raw.get("max_total_mb") or 200),
    )
