"""四库对账脚本的离线测试：不连生产库，不依赖容器。"""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import library_reconcile as lr  # noqa: E402


class LibraryReconcileTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "data" / "foundation" / "objects" / "ab").mkdir(parents=True)
        (self.root / "data" / "foundation" / "docs").mkdir(parents=True)
        (self.root / "static" / "questions" / "1").mkdir(parents=True)
        (self.root / "uploads").mkdir()
        (self.root / ".env").write_text(
            "DATA_ROOT=./data\n"
            "STATIC_ROOT=./static\n"
            "UPLOAD_ROOT=./uploads\n"
            "SQLITE_PATH=/app/data/question_bank.db\n",
            encoding="utf-8",
        )
        (self.root / "data" / "foundation" / "objects" / "ab" / "key").write_bytes(b"abc")
        (self.root / "static" / "questions" / "1" / "a.png").write_bytes(b"png")
        (self.root / "data" / "foundation" / "docs" / "doc.json").write_text("{}", encoding="utf-8")
        self._init_db()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _init_db(self) -> None:
        db = self.root / "data" / "question_bank.db"
        conn = sqlite3.connect(db)
        conn.executescript(
            """
            CREATE TABLE sys_user (id INTEGER PRIMARY KEY);
            INSERT INTO sys_user (id) VALUES (1);
            CREATE TABLE question_bank (id INTEGER PRIMARY KEY);
            INSERT INTO question_bank (id) VALUES (1);
            CREATE TABLE media_assets (object_key TEXT, size_bytes INTEGER, status TEXT);
            INSERT INTO media_assets VALUES ('ab/key', 3, 'active');
            CREATE TABLE question_image (image_path TEXT);
            INSERT INTO question_image VALUES ('/static/questions/1/a.png');
            CREATE TABLE foundation_backfill_state (source TEXT);
            INSERT INTO foundation_backfill_state VALUES ('document:exam_resources');
            CREATE TABLE foundation_graph_node (label TEXT, key TEXT);
            INSERT INTO foundation_graph_node VALUES ('question', '1');
            CREATE TABLE foundation_graph_edge (src_label TEXT, src_key TEXT, dst_label TEXT, dst_key TEXT);
            INSERT INTO foundation_graph_edge VALUES ('question', '1', 'question', '1');
            CREATE TABLE foundation_outbox (status TEXT, occurred_at TEXT);
            INSERT INTO foundation_outbox VALUES ('dispatched', '2026-01-01T00:00:00+00:00');
            CREATE TABLE foundation_projection_cursor (lag_seconds INTEGER);
            INSERT INTO foundation_projection_cursor VALUES (0);
            """
        )
        conn.commit()
        conn.close()

    def _run(self) -> dict:
        return lr.run_reconcile(self.root / ".env")

    def test_clean_library_passes(self) -> None:
        report = self._run()
        self.assertEqual(report["status"], "PASS", json.dumps(report, ensure_ascii=False))
        names = {item["name"]: item for item in report["checks"]}
        self.assertEqual(names["media"]["metrics"]["missing"], 0)
        self.assertEqual(names["static_images"]["metrics"]["missing"], 0)
        self.assertEqual(names["graph"]["metrics"]["dangling_edges"], 0)

    def test_missing_media_is_failure(self) -> None:
        (self.root / "data" / "foundation" / "objects" / "ab" / "key").unlink()
        report = self._run()
        self.assertEqual(report["status"], "FAIL")
        media = next(item for item in report["checks"] if item["name"] == "media")
        self.assertEqual(media["status"], "FAIL")
        self.assertEqual(media["metrics"]["missing"], 1)

    def test_missing_static_image_is_failure(self) -> None:
        (self.root / "static" / "questions" / "1" / "a.png").unlink()
        report = self._run()
        self.assertEqual(report["status"], "FAIL")
        images = next(item for item in report["checks"] if item["name"] == "static_images")
        self.assertEqual(images["metrics"]["missing"], 1)

    def test_orphan_object_warns(self) -> None:
        (self.root / "data" / "foundation" / "objects" / "ab" / "orphan").write_bytes(b"x")
        report = self._run()
        self.assertEqual(report["status"], "WARN")
        media = next(item for item in report["checks"] if item["name"] == "media")
        self.assertEqual(media["metrics"]["orphans"], 1)

    def test_dead_outbox_warns(self) -> None:
        conn = sqlite3.connect(self.root / "data" / "question_bank.db")
        conn.execute("INSERT INTO foundation_outbox VALUES ('dead', '2026-01-01T00:00:00+00:00')")
        conn.commit()
        conn.close()
        report = self._run()
        self.assertEqual(report["status"], "WARN")
        events = next(item for item in report["checks"] if item["name"] == "events")
        self.assertEqual(events["metrics"]["outbox"]["dead"], 1)

    def test_dangling_edge_warns(self) -> None:
        conn = sqlite3.connect(self.root / "data" / "question_bank.db")
        conn.execute(
            "INSERT INTO foundation_graph_edge VALUES ('question', '999', 'question', '1')"
        )
        conn.commit()
        conn.close()
        report = self._run()
        self.assertEqual(report["status"], "WARN")
        graph = next(item for item in report["checks"] if item["name"] == "graph")
        self.assertEqual(graph["metrics"]["dangling_edges"], 1)


if __name__ == "__main__":
    unittest.main()
