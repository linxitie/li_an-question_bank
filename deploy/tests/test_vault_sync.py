# -*- coding: utf-8 -*-
"""P3B 同步器契约测试：不联网，全部用临时目录 + 本地 git 仓库。"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from deploy.vault.manifest import SourceError, load_sources
from deploy.vault.registry import load_registry
from deploy.vault.sync import (
    approve_staging,
    export_bundle,
    import_bundle,
    publish_dir,
    rollback,
    status,
)
from deploy.vault.validate import (
    deletion_needs_approval,
    parse_frontmatter,
    validate_repo,
)

SOURCE = """schema_version: 1
connector: liankao-vault
module: daily
owner: tester
branch: main
content_root: vault
publish_mode: auto
"""

DOC = """---
id: daily-quote-0001
module: daily
kind: quote
title: 今日一句
status: published
owner: tester
created: 2026-01-01
updated: 2026-01-01
---

正文。
"""


def make_repo(root: Path, *, kind: str = "quote", title: str = "今日一句", doc_id: str = "daily-quote-0001") -> None:
    (root / "vault" / kind / "02-已发布").mkdir(parents=True, exist_ok=True)
    (root / "vault.source.yaml").write_text(SOURCE, encoding="utf-8")
    text = DOC.replace("kind: quote", f"kind: {kind}").replace("今日一句", title).replace(doc_id, doc_id)
    (root / "vault" / kind / "02-已发布" / "20260101-test-0001.md").write_text(text, encoding="utf-8")


class VaultValidateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="vault-test-"))
        self.registry = load_registry()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_clean_daily_quote_passes(self) -> None:
        make_repo(self.tmp)
        result = validate_repo(self.tmp, "daily", self.registry)
        self.assertTrue(result.ok, [e.__dict__ for e in result.errors])
        self.assertEqual(result.files, ["vault/quote/02-已发布/20260101-test-0001.md"])

    def test_daily_kind_subtree_mismatch_fails(self) -> None:
        make_repo(self.tmp, kind="news")
        text = (self.tmp / "vault/news/02-已发布/20260101-test-0001.md").read_text(encoding="utf-8")
        (self.tmp / "vault/news/02-已发布/20260101-test-0001.md").write_text(
            text.replace("kind: news", "kind: quote"), encoding="utf-8"
        )
        result = validate_repo(self.tmp, "daily", self.registry)
        self.assertFalse(result.ok)
        self.assertIn("kind_subtree_mismatch", {e.code for e in result.errors})

    def test_missing_required_field_fails(self) -> None:
        make_repo(self.tmp)
        path = self.tmp / "vault/quote/02-已发布/20260101-test-0001.md"
        path.write_text(path.read_text(encoding="utf-8").replace("owner: tester\n", ""), encoding="utf-8")
        result = validate_repo(self.tmp, "daily", self.registry)
        self.assertIn("missing_field", {e.code for e in result.errors})

    def test_secret_is_rejected(self) -> None:
        make_repo(self.tmp)
        path = self.tmp / "vault/quote/02-已发布/20260101-test-0001.md"
        path.write_text(
            path.read_text(encoding="utf-8") + "\n-----BEGIN RSA PRIVATE KEY-----\n",
            encoding="utf-8",
        )
        result = validate_repo(self.tmp, "daily", self.registry)
        self.assertIn("secret", {e.code for e in result.errors})

    def test_deletion_threshold(self) -> None:
        old = {f"vault/quote/{i:03d}.md" for i in range(10)}
        new = set(list(old)[:6])
        need, removed, total = deletion_needs_approval(old, new)
        self.assertTrue(need)
        self.assertEqual((removed, total), (4, 10))

    def test_frontmatter_parser(self) -> None:
        meta, err = parse_frontmatter("---\nid: x\n---\nbody\n")
        self.assertIsNone(err)
        self.assertEqual(meta, {"id": "x"})

    def test_source_host_allowlist(self) -> None:
        """VAULT_SYNC_ALLOWED_HOSTS 必须能放行 Gitee，而不是写死 GitHub。"""
        sources = self.tmp / "sources.yaml"
        sources.write_text(
            "sources:\n"
            "  - module: daily\n"
            "    repo: https://gitee.com/example/liankao-vault-daily.git\n"
            "    mode: auto\n"
            "    token_file: /run/secrets/vault-daily.token\n",
            encoding="utf-8",
        )
        rows = load_sources(sources, self.registry, allowed_hosts=("github.com", "gitee.com"))
        self.assertEqual(rows[0]["module"], "daily")
        with self.assertRaises(SourceError):
            load_sources(sources, self.registry, allowed_hosts=("github.com",))


class PublishTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="vault-publish-"))
        self.repo = self.tmp / "repo"
        self.vault = self.tmp / "vaults"
        self.registry = load_registry()
        make_repo(self.repo)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_publish_switch_and_rollback(self) -> None:
        first = publish_dir(
            module="daily",
            repo_root=self.repo,
            vault_root=self.vault,
            registry=self.registry,
            commit="a" * 40,
        )
        self.assertEqual(first["result"], "success")
        current = status("daily", self.vault)
        self.assertEqual(current["state"]["commit"], "a" * 40)
        self.assertEqual(current["current"], "a" * 40)

        make_repo(self.repo, title="第二版")
        second = publish_dir(
            module="daily",
            repo_root=self.repo,
            vault_root=self.vault,
            registry=self.registry,
            commit="b" * 40,
        )
        self.assertEqual(second["result"], "success")
        self.assertEqual(status("daily", self.vault)["current"], "b" * 40)

        out = rollback("daily", self.vault, "a" * 40)
        self.assertEqual(out["commit"], "a" * 40)
        self.assertEqual(status("daily", self.vault)["current"], "a" * 40)

    def test_manual_approve_keeps_current(self) -> None:
        out = publish_dir(
            module="daily",
            repo_root=self.repo,
            vault_root=self.vault,
            registry=self.registry,
            commit="c" * 40,
            manual=True,
        )
        self.assertEqual(out["result"], "pending_approval")
        self.assertIsNone(status("daily", self.vault)["current"])
        approved = approve_staging(
            module="daily",
            sha="c" * 40,
            vault_root=self.vault,
            registry=self.registry,
        )
        self.assertEqual(approved["result"], "success")
        self.assertEqual(status("daily", self.vault)["current"], "c" * 40)

    def test_export_import_roundtrip(self) -> None:
        publish_dir(
            module="daily",
            repo_root=self.repo,
            vault_root=self.vault,
            registry=self.registry,
            commit="d" * 40,
        )
        bundle = export_bundle("daily", self.vault)
        self.assertTrue(bundle.is_file())
        target = self.tmp / "target"
        out = import_bundle(bundle, target, self.registry)
        self.assertEqual(out["result"], "success")
        self.assertTrue((target / "daily" / "current" / "vault" / "quote").is_dir())


class SourceConfigTest(unittest.TestCase):
    def test_sources_parse_and_cover_seven_modules(self) -> None:
        registry = load_registry()
        content = ["sources:"]
        for module_id, spec in registry.modules.items():
            content += [
                f"  - module: {module_id}",
                f"    repo: https://github.com/linxitie/{spec.repo}.git",
                "    branch: main",
                "    mode: auto",
            ]
        path = Path(tempfile.mkdtemp(prefix="sources-")) / "sources.yaml"
        path.write_text("\n".join(content) + "\n", encoding="utf-8")
        sources = load_sources(path, registry)
        self.assertEqual({s["module"] for s in sources}, set(registry.module_ids))
        self.assertEqual(len(sources), 7)


if __name__ == "__main__":
    unittest.main()
