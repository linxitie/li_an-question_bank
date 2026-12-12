#!/usr/bin/env bash
# P5 T5 浏览器 E2E 包装器：在 backend-full 容器里跑 Playwright。
#
# 用法：
#   E2E_USERNAME=202516001 E2E_PASSWORD=... bash deploy/tests/e2e/run.sh
#   bash deploy/tests/e2e/run.sh              # 只验证登录页渲染，不登录
#
# 说明：
# - 必须在部署目录执行；脚本会自动读 deploy/.env.production 的 project name；
# - 不把密码写进命令历史之外的地方，也不写入证据文件。

set -u -o pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
DEPLOY="$ROOT/deploy"
ENV_FILE="${E2E_ENV_FILE:-$DEPLOY/.env.production}"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "[e2e] 找不到 env 文件：$ENV_FILE" >&2
  exit 2
fi

PROJECT="$(grep -E '^COMPOSE_PROJECT_NAME=' "$ENV_FILE" | tail -1 | cut -d= -f2-)"
PROJECT="${PROJECT:-liankao}"

if ! docker compose -p "$PROJECT" -f "$DEPLOY/docker-compose.yml" --env-file "$ENV_FILE" ps backend >/dev/null 2>&1; then
  echo "[e2e] backend 服务不可用" >&2
  exit 2
fi

# Chromium 会把单标签主机名 web 当作 HSTS 域，直接访问 http://web:8080
# 会报 ERR_SSL_PROTOCOL_ERROR；这里解析成容器 IP，避免浏览器做 HTTPS 升级。
if [[ -z "${E2E_BASE_URL:-}" ]]; then
  WEB_IP="$(docker compose -p "$PROJECT" -f "$DEPLOY/docker-compose.yml" --env-file "$ENV_FILE" \
    exec -T backend getent hosts web 2>/dev/null | awk '{print $1}' | tr -d '\r' | head -1)"
  E2E_BASE_URL="http://${WEB_IP:-web}:8080"
fi

docker compose -p "$PROJECT" -f "$DEPLOY/docker-compose.yml" --env-file "$ENV_FILE" \
  exec -T backend env \
    E2E_BASE_URL="$E2E_BASE_URL" \
    E2E_USERNAME="${E2E_USERNAME:-}" \
    E2E_PASSWORD="${E2E_PASSWORD:-}" \
    E2E_TIMEOUT_MS="${E2E_TIMEOUT_MS:-20000}" \
    python - < "$HERE/test_login.py"
