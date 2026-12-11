# -*- coding: utf-8 -*-
"""徽章包 v1 契约测试：只测校验器，不依赖后端/数据库。"""
from __future__ import annotations

import hashlib
import json
import shutil
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from deploy.vault.badge_cli import load_pack, render_report


def _chunk(kind: bytes, body: bytes) -> bytes:
    return (
        struct.pack(">I", len(body))
        + kind
        + body
        + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    )


def make_png(width: int = 32, height: int = 32) -> bytes:
    raw = b"".join(b"\x00" + b"\xff\x00\x00\xff" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(raw))
        + _chunk(b"IEND", b"")
    )


class BadgePackTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="badge-pack-"))
        (self.root / "assets").mkdir()
        self.image = make_png()
        (self.root / "assets" / "first.png").write_bytes(self.image)
        self.pack = {
            "schema_version": 1,
            "pack_id": "test-pack",
            "name": "测试包",
            "version": "1.0.0",
            "owner": "tester",
            "published_at": "2026-01-01T00:00:00+08:00",
            "badges": [
                {
                    "badge_key": "first-step",
                    "name": "第一步",
                    "category": "practice",
                    "tier": "bronze",
                    "image": "assets/first.png",
                    "image_sha256": hashlib.sha256(self.image).hexdigest(),
                    "width": 32,
                    "height": 32,
                }
            ],
        }
        self.write()

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self) -> None:
        (self.root / "pack.json").write_text(
            json.dumps(self.pack, ensure_ascii=False), encoding="utf-8"
        )

    def test_valid_pack(self) -> None:
        report = render_report(self.root)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["badges"], 1)

    def test_duplicate_badge_key(self) -> None:
        self.pack["badges"].append(dict(self.pack["badges"][0]))
        self.write()
        report = render_report(self.root)
        self.assertFalse(report["ok"])
        self.assertTrue(any("重复" in e for e in report["errors"]))

    def test_bad_tier(self) -> None:
        self.pack["badges"][0]["tier"] = "legend"
        self.write()
        report = render_report(self.root)
        self.assertFalse(report["ok"])

    def test_image_hash_mismatch(self) -> None:
        self.pack["badges"][0]["image_sha256"] = "0" * 64
        self.write()
        report = render_report(self.root)
        self.assertFalse(report["ok"])
        self.assertTrue(any("不一致" in e for e in report["errors"]))

    def test_path_traversal(self) -> None:
        self.pack["badges"][0]["image"] = "assets/../../etc/passwd.png"
        self.write()
        report = render_report(self.root)
        self.assertFalse(report["ok"])

    def test_missing_image(self) -> None:
        self.pack["badges"][0]["image"] = "assets/missing.png"
        self.write()
        report = render_report(self.root)
        self.assertFalse(report["ok"])

    def test_load_pack_sha(self) -> None:
        pack, errors = load_pack(self.root)
        self.assertEqual(errors, [])
        self.assertEqual(pack["pack_id"], "test-pack")


if __name__ == "__main__":
    unittest.main()
