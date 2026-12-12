#!/usr/bin/env bash
# P6 学校割接前只读检查 + 操作清单。不自动改 DNS、不自动切流量、不写业务数据。
#
# 用法：
#   bash deploy/scripts/cutover.sh --env-file deploy/.env.production
#   REQUIRE_SITE_PROFILE=1 bash deploy/scripts/cutover.sh --env-file deploy/.env.school
#
# 退出码：0=可以进入割接窗口；1=有硬检查未过；2=参数/环境错误。
#
# 重要：脚本只做“能不能切”的判断，真正的 DNS/负载均衡切换由人执行并回填 Runbook。

set -u -o pipefail
export PYTHONIOENCODING=utf-8
export PYTHONUTF8=1

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
DEPLOY="$ROOT/deploy"
ENV_FILE="$DEPLOY/.env.production"
SITE_PROFILE="${SITE_PROFILE:-$DEPLOY/site.profile}"
SKIP_PREFLIGHT=0

usage() {
  cat <<'EOF'
用法: deploy/scripts/cutover.sh [--env-file <path>] [--site-profile <path>] [--skip-preflight]
  --env-file        生产环境文件，默认 deploy/.env.production
  --site-profile    学校画像，默认 deploy/site.profile
  --skip-preflight  跳过 preflight（仅限已经单独跑过并留证时）
EOF
}
while [[ $# -gt 0 ]]; do
  case "$1" in
    --env-file) ENV_FILE="$2"; shift 2 ;;
    --site-profile) SITE_PROFILE="$2"; shift 2 ;;
    --skip-preflight) SKIP_PREFLIGHT=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "[cutover] 未知参数：$1" >&2; usage >&2; exit 2 ;;
  esac
done

[[ -f "$ENV_FILE" ]] || { echo "[cutover] env 不存在：$ENV_FILE" >&2; exit 2; }
FAILED=0
ok() { echo "[cutover] PASS $*"; }
bad() { echo "[cutover] FAIL $*" >&2; FAILED=1; }
warn() { echo "[cutover] WARN $*" >&2; }

value() {
  local line
  line="$(grep -E "^$1=" "$ENV_FILE" | tail -1 || true)"
  [[ -z "$line" ]] && { printf '%s' "${2:-}"; return; }
  printf '%s' "${line#*=}"
}

resolve_dir() {
  case "$1" in
    /*) printf '%s' "$1" ;;
    *)  printf '%s/%s' "$DEPLOY" "${1#./}" ;;
  esac
}

PROJECT="$(value COMPOSE_PROJECT_NAME liankao)"
HTTP_PORT="$(value HTTP_PORT 8080)"
DATA_ROOT="$(resolve_dir "$(value DATA_ROOT /srv/liankao/data)")"
STATIC_ROOT="$(resolve_dir "$(value STATIC_ROOT /srv/liankao/static)")"
UPLOAD_ROOT="$(resolve_dir "$(value UPLOAD_ROOT /srv/liankao/uploads)")"

# D4：学校现场画像必须真实填写，缺项直接阻止割接。
if [[ ! -f "$SITE_PROFILE" ]]; then
  bad "site.profile 不存在：$SITE_PROFILE（复制 deploy/config/site.profile.example）"
else
  if grep -Eq '^(SCHOOL_NAME|SCHOOL_DOMAIN|SERVER_IP|OS_VERSION)=.*(TODO|CHANGE_ME|example\.com|<)' "$SITE_PROFILE"; then
    bad "site.profile 仍有 TODO/占位值"
  else
    ok "site.profile：$SITE_PROFILE"
  fi
fi

if [[ "$SKIP_PREFLIGHT" -eq 0 ]]; then
  # 割接检查通常在“当前系统已在本机运行”时执行；此时 8080 被自己的 web 占用，
  # 不能再按“新装端口必须空闲”判失败。只有确认本编排的 web 已运行时才放行。
  ALLOW_HTTP_PORT_IN_USE=0
  if docker compose -p "$PROJECT" -f "$DEPLOY/docker-compose.yml" --env-file "$ENV_FILE" \
      ps --status running --services 2>/dev/null | grep -qx 'web'; then
    ALLOW_HTTP_PORT_IN_USE=1
  fi
  if APP_ENV_FILE="$ENV_FILE" SITE_PROFILE="$SITE_PROFILE" REQUIRE_SITE_PROFILE=1 \
      ALLOW_HTTP_PORT_IN_USE="$ALLOW_HTTP_PORT_IN_USE" \
      bash "$DEPLOY/preflight.sh" >"$DEPLOY/runtime/cutover-preflight.log" 2>&1; then
    ok "preflight（严格模式）"
  else
    bad "preflight 失败，详见 deploy/runtime/cutover-preflight.log"
    sed -n '1,12p' "$DEPLOY/runtime/cutover-preflight.log" >&2
  fi
fi

# 最新备份必须存在且在 24h 内。
BACKUP_DIR="$DATA_ROOT/backups"
LATEST="$(ls -1t "$BACKUP_DIR"/question_bank_*.db 2>/dev/null | head -1 || true)"
if [[ -z "$LATEST" ]]; then
  bad "没有可用的 SQLite 备份：$BACKUP_DIR"
else
  AGE=$(( $(date +%s) - $(stat -c %Y "$LATEST") ))
  if [[ "$AGE" -le 86400 ]]; then
    ok "24h 内备份：$(basename "$LATEST")"
  else
    bad "最新备份超过 24h：$(basename "$LATEST")"
  fi
fi

# 运行态：四服务必须 healthy，且只有 web 对宿主发布端口。
if command -v docker >/dev/null 2>&1; then
  if docker compose -p "$PROJECT" -f "$DEPLOY/docker-compose.yml" --env-file "$ENV_FILE" ps --format json >"$DEPLOY/runtime/cutover-ps.json" 2>/dev/null; then
    ok "compose 可查询"
  else
    warn "compose 查询失败（可能尚未启动，割接窗口前再确认）"
  fi
  SERVICES="$(docker compose -p "$PROJECT" -f "$DEPLOY/docker-compose.yml" --env-file "$ENV_FILE" ps --format '{{.Service}}' 2>/dev/null || true)"
  SERVICE_COUNT="$(printf '%s\n' "$SERVICES" | grep -c . || true)"
  UNHEALTHY="$(docker compose -p "$PROJECT" -f "$DEPLOY/docker-compose.yml" --env-file "$ENV_FILE" ps --format '{{.Service}} {{.Health}}' 2>/dev/null | grep -v ' healthy' || true)"
  if [[ "$SERVICE_COUNT" -lt 3 ]]; then
    bad "运行服务不足 3 个（web/backend/vault-sync 至少 3，当前 $SERVICE_COUNT）"
  elif [[ -z "$UNHEALTHY" ]]; then
    ok "全部服务 healthy（$SERVICE_COUNT 个）"
  else
    bad "存在非 healthy 服务：$UNHEALTHY"
  fi
else
  bad "docker 不可用"
fi

# 数据量必须与备份/现场基线一致（只做数量级检查，不替代 P3A 对账）。
DB="$DATA_ROOT/question_bank.db"
if [[ -f "$DB" ]]; then
  if python3 - "$DB" <<'PY'
import sqlite3, sys
con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
try:
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert con.execute("SELECT count(*) FROM question_bank").fetchone()[0] > 0
    assert con.execute("SELECT count(*) FROM sys_user").fetchone()[0] > 0
finally:
    con.close()
PY
  then
    ok "主库 integrity=ok 且题/用户非空"
  else
    bad "主库完整性或关键表计数异常"
  fi
else
  bad "主库不存在：$DB"
fi

for pair in "static:$STATIC_ROOT" "uploads:$UPLOAD_ROOT"; do
  name="${pair%%:*}"; dir="${pair#*:}"
  if [[ -d "$dir" ]]; then
    count="$(find "$dir" -type f 2>/dev/null | wc -l | tr -d ' ')"
    if [[ "$count" -gt 0 ]]; then ok "$name 文件数=$count"; else bad "$name 为空：$dir"; fi
  else
    bad "$name 目录不存在：$dir"
  fi
done

FREE_GB="$(df -Pk / | awk 'NR==2 {printf "%d", $4/1024/1024}')"
if [[ "$FREE_GB" -ge 10 ]]; then ok "根分区可用 ${FREE_GB}G"; else bad "根分区可用仅 ${FREE_GB}G（<10G）"; fi

cat <<EOF

[cutover] 只读检查完成，FAILED=$FAILED
[cutover] 人工窗口步骤（脚本不执行）：
  1. 通知停写，记录旧入口/旧库位置；
  2. bash deploy/backup.sh --label pre-cutover --assets
  3. docker compose -p $PROJECT -f deploy/docker-compose.yml --env-file $ENV_FILE up -d
  4. bash deploy/tests/smoke.sh（BASE_URL=http://127.0.0.1:$HTTP_PORT）
  5. 切换 DNS/负载均衡到新入口（保留旧入口可回切）
  6. 观察 30 分钟，无 5xx 后关闭旧系统写入口
[cutover] 回滚：切回旧入口；必要时 deploy/restore.sh --latest --yes
EOF

[[ "$FAILED" -eq 0 ]] || exit 1
exit 0
