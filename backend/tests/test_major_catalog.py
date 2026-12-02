from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from app.services.major_catalog import _EMPTY_CATALOG, _load_catalog

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_load_catalog_missing_file_returns_empty(tmp_path: Path) -> None:
    result = _load_catalog(tmp_path / "missing.json")

    assert set(result) == set(_EMPTY_CATALOG)
    assert all(value == {} for value in result.values())


def test_load_catalog_invalid_json_returns_empty(tmp_path: Path) -> None:
    path = tmp_path / "broken.json"
    path.write_text("{not valid json", encoding="utf-8")

    result = _load_catalog(path)

    assert set(result) == set(_EMPTY_CATALOG)
    assert all(value == {} for value in result.values())


def test_load_catalog_valid_file_preserves_maps(tmp_path: Path) -> None:
    path = tmp_path / "catalog.json"
    path.write_text(
        json.dumps(
            {
                "category_to_code": {"法学类": "0301"},
                "code_to_categories": {"0301": ["法学类"]},
                "major_to_code": {"法学": "030101"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    result = _load_catalog(path)

    assert result["category_to_code"] == {"法学类": "0301"}
    assert result["code_to_categories"] == {"0301": ["法学类"]}
    assert result["major_to_code"] == {"法学": "030101"}


def test_import_major_catalog_without_data_file(tmp_path: Path) -> None:
    env = os.environ.copy()
    env["MAJOR_CATALOG_PATH"] = str(tmp_path / "missing.json")
    # 子进程日志含中文；固定 UTF-8 输出，避免 Windows 默认代码页导致解码告警。
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    completed = subprocess.run(
        [sys.executable, "-c", "import app.services.major_catalog; print('ok')"],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )

    assert completed.returncode == 0, completed.stderr
    assert "ok" in completed.stdout
