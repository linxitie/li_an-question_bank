#!/usr/bin/env bash
# P5 T7 备份可恢复性检查：校验最新 SQLite 备份的 sha256、完整性和关键表计数。
#
# 这不是完整的“起一套恢复环境”：完整隔离恢复演练见
# docs/superpowers/specs/容器化P6_空机恢复演练_报告.md（RTO 实测 54s）。
# 本脚本用于日常发布前快速确认“备份文件本身可用”，默认只读。
#
# 用法：
#   bash deploy/tests/restore-drill.sh
#   ENV_FILE=deploy/.env.production bash deploy/tests/restore-drill.sh

set -u -o pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
DEPLOY="$ROOT/deploy"
ENV_FILE="${ENV_FILE:-$DEPLOY/.env.production}"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "[restore-drill] env 不存在：$ENV_FILE" >&2
  exit 2
fi

value() {
  local line
  line="$(grep -E "^$1=" "$ENV_FILE" | tail -1 || true)"
  [[ -z "$line" ]] && { printf '%s' "${2:-}"; return; }
  printf '%s' "${line#*=}"
}

DATA_ROOT="$(value DATA_ROOT /srv/liankao/data)"
if [[ "$DATA_ROOT" != /* ]]; then
  DATA_ROOT="$DEPLOY/${DATA_ROOT#./}"
fi
BACKUP_DIR="${RESTORE_DRILL_BACKUP_DIR:-$DATA_ROOT/backups}"
LATEST="$(ls -1t "$BACKUP_DIR"/question_bank_*.db 2>/dev/null | head -1 || true)"

if [[ -z "$LATEST" ]]; then
  echo "[restore-drill] 没找到备份：$BACKUP_DIR/question_bank_*.db" >&2
  exit 2
fi

echo "[restore-drill] backup=$LATEST"
if [[ -f "$LATEST.sha256" ]]; then
  (cd "$(dirname "$LATEST")" && sha256sum -c "$(basename "$LATEST.sha256")") || exit 1
else
  echo "[restore-drill] WARN 缺少 sha256 文件，跳到完整性检查"
fi

python3 - "$LATEST" <<'PY'
import sqlite3
import sys

path = sys.argv[1]
con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
try:
    integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
    counts = {}
    for table in ("sys_user", "question_bank", "exam_paper", "exam_record", "knowledge_point"):
        try:
            counts[table] = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        except sqlite3.Error as exc:
            counts[table] = f"ERROR: {exc}"
finally:
    con.close()

print(f"integrity={integrity}")
print("counts=" + ",".join(f"{k}:{v}" for k, v in counts.items()))
if integrity != "ok":
    raise SystemExit(1)
if counts.get("question_bank", 0) <= 0:
    raise SystemExit(1)
PY

echo "[restore-drill] PASS（完整隔离恢复见 P6 报告）"
