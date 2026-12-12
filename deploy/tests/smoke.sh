#!/usr/bin/env bash
# P5 T0/T2 冒烟门禁：配置可解析、容器健康、公开端点可访问。
#
# 用法：
#   bash deploy/tests/smoke.sh
#   SMOKE_USERNAME=202516001 SMOKE_PASSWORD=... bash deploy/tests/smoke.sh
#   SMOKE_BASE_URL=http://127.0.0.1:8080 bash deploy/tests/smoke.sh
#
# 约束：
# - 默认只读，不写业务数据；
# - 账号密码只从环境变量读取，不落盘、不打印；
# - 未提供账号时跳过登录链路，但公开端点仍必须通过。

set -u -o pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
DEPLOY="$ROOT/deploy"
ENV_FILE="${SMOKE_ENV_FILE:-$DEPLOY/.env.production}"
BASE_URL="${SMOKE_BASE_URL:-http://127.0.0.1:${SMOKE_HTTP_PORT:-8080}}"
TS="$(date +%Y%m%d_%H%M%S)"
OUT="${SMOKE_OUT:-$DEPLOY/runtime/smoke/$TS}"
mkdir -p "$OUT"
SUMMARY="$OUT/summary.txt"
: >"$SUMMARY"

FAILED=0
record() {
  printf '%s\n' "$*" | tee -a "$SUMMARY"
}
check() {
  local name="$1" expected="$2" actual="$3"
  if [[ "$actual" == "$expected" ]]; then
    record "PASS $name expected=$expected actual=$actual"
  else
    record "FAIL $name expected=$expected actual=$actual"
    FAILED=1
  fi
}
http_code() {
  curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "$1" 2>/dev/null || printf '000'
}

record "smoke_at=$(date -Iseconds)"
record "base_url=$BASE_URL"

# T0：compose 配置必须能解析（有 env 文件时才检查，CI 静态检查可跳过）。
if command -v docker >/dev/null 2>&1 && [[ -f "$ENV_FILE" ]]; then
  if docker compose -f "$DEPLOY/docker-compose.yml" --env-file "$ENV_FILE" config --quiet 2>"$OUT/compose.err"; then
    record "PASS compose_config"
  else
    record "FAIL compose_config"
    sed -n '1,8p' "$OUT/compose.err" | tee -a "$SUMMARY"
    FAILED=1
  fi
else
  record "SKIP compose_config (docker 或 env 文件不可用)"
fi

# T0：前端静态资源与健康端点。
check "home" "200" "$(http_code "$BASE_URL/")"
check "health" "200" "$(http_code "$BASE_URL/health")"
check "healthz" "200" "$(http_code "$BASE_URL/healthz")"

# T2：公开题库列表。使用 page_size=1，避免拉大响应。
CODE="$(http_code "$BASE_URL/api/questions/?page=1&page_size=1")"
check "questions_public" "200" "$CODE"

# T2：登录 + 核心只读链路（可选，生产验证时建议传入账号）。
if [[ -n "${SMOKE_USERNAME:-}" && -n "${SMOKE_PASSWORD:-}" ]]; then
  if python3 "$DEPLOY/tests/fault/probe.py" \
      --base-url "$BASE_URL" \
      --username "$SMOKE_USERNAME" \
      --password "$SMOKE_PASSWORD" \
      --expect-mineru any \
      --expect-vault-sync any \
      --out "$OUT/probe.json" >/dev/null 2>"$OUT/probe.err"; then
    record "PASS probe_auth"
  else
    record "FAIL probe_auth"
    sed -n '1,12p' "$OUT/probe.err" | tee -a "$SUMMARY"
    FAILED=1
  fi
else
  record "SKIP probe_auth (未设置 SMOKE_USERNAME/SMOKE_PASSWORD)"
fi

if [[ "$FAILED" -eq 0 ]]; then
  record "RESULT PASS evidence=$OUT"
  exit 0
fi
record "RESULT FAIL evidence=$OUT"
exit 1
