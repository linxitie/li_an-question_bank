#!/usr/bin/env python3
"""徽章包校验/打包小工具：成员在本地先跑，避免把坏包推上来。

只做三件事：
  init      生成一个空包骨架
  validate  按 badge-pack-v1 校验 pack.json 与图片
  sha       输出 pack.json 的 sha256（给发布清单用）

不依赖系统后端，不需要数据库；校验规则与后端 `badge_pack.py` 保持一致。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

PACK_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")
BADGE_KEY = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
CATEGORY = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
IMAGE = re.compile(r"^assets/[A-Za-z0-9._/-]+\.(png|webp)$")
HEX64 = re.compile(r"^[a-f0-9]{64}$")
TIERS = {"bronze", "silver", "gold", "platinum", "diamond"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 200 * 1024 * 1024


class PackError(ValueError):
    pass


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _image_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:32]
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        if data[12:16] == b"VP8 " and len(data) >= 30:
            w, h = struct.unpack("<HH", data[26:30])
            return w & 0x3FFF, h & 0x3FFF
        if data[12:16] == b"VP8L" and len(data) >= 25:
            bits = int.from_bytes(data[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if data[12:16] == b"VP8X" and len(data) >= 30:
            w = int.from_bytes(data[24:27], "little") + 1
            h = int.from_bytes(data[27:30], "little") + 1
            return w, h
    raise PackError(f"不是可识别的 PNG/WebP：{path.name}")


def _safe_rel(base: Path, rel: str) -> Path:
    if rel.startswith("/") or ".." in Path(rel).parts:
        raise PackError(f"图片路径非法：{rel}")
    target = (base / rel).resolve()
    if base.resolve() not in target.parents and target != base.resolve():
        raise PackError(f"图片路径逃逸：{rel}")
    return target


def load_pack(pack_dir: Path) -> tuple[dict, list[str]]:
    errors: list[str] = []
    pack_file = pack_dir / "pack.json"
    if not pack_file.is_file():
        raise PackError("缺少 pack.json")
    try:
        pack = json.loads(pack_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PackError(f"pack.json 读不了：{exc}") from exc
    if not isinstance(pack, dict):
        raise PackError("pack.json 顶层必须是对象")
    for key in ("schema_version", "pack_id", "name", "version", "owner", "published_at", "badges"):
        if key not in pack:
            errors.append(f"缺少字段 {key}")
    if pack.get("schema_version") != 1:
        errors.append("schema_version 必须是 1")
    if not PACK_ID.match(str(pack.get("pack_id", ""))):
        errors.append("pack_id 只能小写字母/数字/._-，3–64 位")
    if not VERSION.match(str(pack.get("version", ""))):
        errors.append("version 必须形如 1.0.0")
    if not isinstance(pack.get("name"), str) or not pack.get("name", "").strip():
        errors.append("name 不能为空")
    if not isinstance(pack.get("owner"), str) or not pack.get("owner", "").strip():
        errors.append("owner 不能为空")
    badges = pack.get("badges")
    if not isinstance(badges, list) or not badges:
        errors.append("badges 必须是非空数组")
        badges = []

    seen: set[str] = set()
    total = 0
    for index, badge in enumerate(badges):
        where = f"badges[{index}]"
        if not isinstance(badge, dict):
            errors.append(f"{where} 不是对象")
            continue
        key = str(badge.get("badge_key", ""))
        if not BADGE_KEY.match(key):
            errors.append(f"{where}.badge_key 非法")
        elif key in seen:
            errors.append(f"{where}.badge_key 重复：{key}")
        seen.add(key)
        if not CATEGORY.match(str(badge.get("category", ""))):
            errors.append(f"{where}.category 非法")
        if badge.get("tier") not in TIERS:
            errors.append(f"{where}.tier 必须是 {'/'.join(sorted(TIERS))}")
        image = str(badge.get("image", ""))
        if not IMAGE.match(image):
            errors.append(f"{where}.image 必须是 assets/ 下的 .png/.webp")
            continue
        try:
            path = _safe_rel(pack_dir, image)
        except PackError as exc:
            errors.append(f"{where}: {exc}")
            continue
        if not path.is_file():
            errors.append(f"{where}.image 文件不存在：{image}")
            continue
        size = path.stat().st_size
        total += size
        if size > MAX_IMAGE_BYTES:
            errors.append(f"{where}.image 超过 10 MB")
        expected = str(badge.get("image_sha256", ""))
        actual = _sha256(path)
        if expected and not HEX64.match(expected):
            errors.append(f"{where}.image_sha256 不是 64 位小写十六进制")
        elif expected and expected != actual:
            errors.append(f"{where}.image_sha256 与文件不一致：{image}")
        try:
            width, height = _image_size(path)
        except PackError as exc:
            errors.append(f"{where}: {exc}")
            continue
        if badge.get("width") and int(badge["width"]) != width:
            errors.append(f"{where}.width 与图片实际 {width} 不一致")
        if badge.get("height") and int(badge["height"]) != height:
            errors.append(f"{where}.height 与图片实际 {height} 不一致")
    if total > MAX_TOTAL_BYTES:
        errors.append("图片总大小超过 200 MB")
    return pack, errors


def render_report(pack_dir: Path) -> dict:
    pack, errors = load_pack(pack_dir)
    return {
        "ok": not errors,
        "pack_id": pack.get("pack_id"),
        "version": pack.get("version"),
        "badges": len(pack.get("badges") or []),
        "errors": errors,
    }


def init_pack(target: Path, pack_id: str, owner: str) -> None:
    if target.exists() and any(target.iterdir()):
        raise PackError(f"目录非空，拒绝覆盖：{target}")
    (target / "assets").mkdir(parents=True, exist_ok=True)
    pack = {
        "schema_version": 1,
        "pack_id": pack_id,
        "name": "我的徽章包",
        "version": "1.0.0",
        "owner": owner,
        "description": "",
        "published_at": "2026-01-01T00:00:00+08:00",
        "source_commit": "",
        "badges": [
            {
                "badge_key": "first-step",
                "name": "第一步",
                "description": "完成首次练习",
                "category": "practice",
                "tier": "bronze",
                "image": "assets/first-step.png",
                "image_sha256": "",
                "width": 512,
                "height": 512,
                "style_params": {},
            }
        ],
    }
    (target / "pack.json").write_text(
        json.dumps(pack, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="砺安徽章包工具")
    sub = parser.add_subparsers(dest="cmd", required=True)
    validate = sub.add_parser("validate")
    validate.add_argument("pack_dir", type=Path)
    validate.add_argument("--json", action="store_true")
    manifest = sub.add_parser("sha")
    manifest.add_argument("pack_dir", type=Path)
    init = sub.add_parser("init")
    init.add_argument("pack_dir", type=Path)
    init.add_argument("--pack-id", required=True)
    init.add_argument("--owner", required=True)
    args = parser.parse_args(argv)

    try:
        if args.cmd == "init":
            init_pack(args.pack_dir, args.pack_id, args.owner)
            print(f"已生成 {args.pack_dir}/pack.json，把图片放进 assets/ 再填 image_sha256")
            return 0
        if args.cmd == "sha":
            print(_sha256(args.pack_dir / "pack.json"))
            return 0
        report = render_report(args.pack_dir)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        elif report["ok"]:
            print(f"OK {report['pack_id']} v{report['version']}，{report['badges']} 个徽章")
        else:
            print(f"FAIL {report['pack_id']}：", file=sys.stderr)
            for error in report["errors"]:
                print(f"  - {error}", file=sys.stderr)
        return 0 if report["ok"] else 1
    except PackError as exc:
        print(f"FAIL：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
