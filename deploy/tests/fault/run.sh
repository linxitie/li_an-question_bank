#!/usr/bin/env bash
# P4 编排联调与故障降级脚本。
#
# 用法：
#   FAULT_USERNAME=... FAULT_PASSWORD=... \
#   FAULT_ADMIN_USERNAME=... FAULT_ADMIN_PASSWORD=... \
#   bash deploy/tests/fault/run.sh smoke
#
#   ... bash deploy/tests/fault/run.sh full
#
# 安全约束：
# - 只操作 compose 管理的容器；不 down、不删卷、不碰宿主业务数据；
# - parser / vault-sync 被停后，无论脚本成功失败都由 trap 恢复；
# - F6 断 egress 后由 trap 重新接入，避免 backend 永久断网；
# - 证据写到 deploy/runtime/fault/<时间戳>/，不进 Git。

set -u -o pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
DEPLOY="$ROOT/deploy"
ENV_FILE="${FAULT_ENV_FILE:-$DEPLOY/.env.production}"
MODE="${1:-smoke}"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "[fault] 找不到 env 文件：$ENV_FILE（可用 FAULT_ENV_FILE 指定）" >&2
  exit 2
fi

if [[ "$MODE" != "smoke" && "$MODE" != "full" ]]; then
  echo "[fault] 用法：run.sh smoke|full" >&2
  exit 2
fi

PY="${PYTHON:-python3}"
if ! command -v "$PY" >/dev/null 2>&1; then
  PY=python
fi
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "[fault] 需要 python3 或 python" >&2
  exit 2
fi

env_value() {
  # 只读需要的键，不 source 整个 env 文件，避免把密钥带进子进程环境或日志。
  local key="$1" fallback="${2:-}"
  local line
  line="$(grep -E "^${key}=" "$ENV_FILE" 2>/dev/null | tail -n 1 || true)"
  if [[ -z "$line" ]]; then
    printf '%s' "$fallback"
    return
  fi
  printf '%s' "${line#*=}"
}

PROJECT="$(env_value COMPOSE_PROJECT_NAME liankao)"
HTTP_PORT="$(env_value HTTP_PORT 8080)"
BASE_URL="${FAULT_BASE_URL:-http://127.0.0.1:${HTTP_PORT}}"

compose() {
  # 不要加 --project-directory：compose 以 compose 文件所在目录为基准，
  # env_file 里的 APP_ENV_FILE=./.env.production 才会解析到 deploy/ 下。
  docker compose -f "$DEPLOY/docker-compose.yml" \
    --env-file "$ENV_FILE" "$@"
}

TS="$(date +%Y%m%d_%H%M%S)"
OUT="$DEPLOY/runtime/fault/$TS"
mkdir -p "$OUT"
SUMMARY="$OUT/summary.txt"
: >"$SUMMARY"

FAILED=0
STOPPED_PARSER=0
STOPPED_VAULT=0
NET_DISCONNECTED=0
BACKEND_CID=""

record() {
  printf '%s\n' "$*" | tee -a "$SUMMARY"
}

fail() {
  FAILED=$((FAILED + 1))
  record "[FAIL] $*"
}

pass() {
  record "[PASS] $*"
}

container_id() {
  compose ps -q "$1" 2>/dev/null | head -n 1
}

has_service() {
  compose config --services 2>/dev/null | grep -qx "$1"
}

is_running() {
  local cid
  cid="$(container_id "$1")"
  [[ -n "$cid" ]] && [[ "$(docker inspect -f '{{.State.Running}}' "$cid" 2>/dev/null)" == "true" ]]
}

health_of() {
  local cid
  cid="$(container_id "$1")"
  [[ -z "$cid" ]] && { printf 'missing'; return; }
  docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid" 2>/dev/null || printf 'unknown'
}

wait_healthy() {
  local svc="$1" timeout="${2:-120}" deadline status
  deadline=$((SECONDS + timeout))
  while (( SECONDS < deadline )); do
    status="$(health_of "$svc")"
    if [[ "$status" == "healthy" ]]; then
      pass "$svc healthy（${SECONDS}s 内）"
      return 0
    fi
    sleep 5
  done
  fail "$svc 在 ${timeout}s 内未 healthy，最后状态=$status"
  return 1
}

wait_http() {
  local url="$1" timeout="${2:-60}" deadline code
  deadline=$((SECONDS + timeout))
  while (( SECONDS < deadline )); do
    code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 3 "$url" 2>/dev/null || true)"
    if [[ "$code" == "200" ]]; then
      return 0
    fi
    sleep 3
  done
  return 1
}

cleanup() {
  # 任何异常退出都先恢复故障注入，避免把 staging 留在断网/停服务状态。
  if [[ "$NET_DISCONNECTED" == "1" && -n "$BACKEND_CID" ]]; then
    compose start backend >/dev/null 2>&1 || true
    docker network connect "${PROJECT}_egress" "$BACKEND_CID" >/dev/null 2>&1 || true
    NET_DISCONNECTED=0
  fi
  if [[ "$STOPPED_PARSER" == "1" ]]; then
    compose --profile ocr start parser >/dev/null 2>&1 || compose --profile ocr up -d parser >/dev/null 2>&1 || true
    wait_healthy parser 300 || true
    STOPPED_PARSER=0
  fi
  if [[ "$STOPPED_VAULT" == "1" ]]; then
    if has_service vault-sync; then
      compose start vault-sync >/dev/null 2>&1 || compose up -d vault-sync >/dev/null 2>&1 || true
      wait_healthy vault-sync 120 || true
    fi
    STOPPED_VAULT=0
  fi
}
trap cleanup EXIT INT TERM

probe() {
  local tag="$1" expect_mineru="$2"
  shift 2
  local out="$OUT/probe-$tag.json"
  local args=(--base-url "$BASE_URL" --expect-mineru "$expect_mineru" --out "$out")
  [[ "${REQUIRE_ADMIN_VAULT:-0}" == "1" ]] && args+=(--require-admin-vault)
  [[ -n "${FAULT_USERNAME:-}" ]] && args+=(--username "$FAULT_USERNAME")
  [[ -n "${FAULT_PASSWORD:-}" ]] && args+=(--password "$FAULT_PASSWORD")
  [[ -n "${FAULT_ADMIN_USERNAME:-}" ]] && args+=(--admin-username "$FAULT_ADMIN_USERNAME")
  [[ -n "${FAULT_ADMIN_PASSWORD:-}" ]] && args+=(--admin-password "$FAULT_ADMIN_PASSWORD")
  [[ -n "${FAULT_IMAGE_URL:-}" ]] && args+=(--image-url "$FAULT_IMAGE_URL")
  # "$@" 是给 probe 的额外参数（如 --check-llm）。
  "$PY" "$HERE/probe.py" "${args[@]}" "$@" >/dev/null 2>"$out.err"
  local rc=$?
  if (( rc == 0 )); then
    pass "probe $tag"
  else
    local failed
    failed="$("$PY" -c 'import json,sys; d=json.load(open(sys.argv[1],encoding="utf-8")); print(",".join(d.get("required_failures",[])) or "unknown")' "$out" 2>/dev/null || true)"
    fail "probe $tag rc=$rc required_failures=${failed:-unknown}（详见 $out）"
  fi
  return "$rc"
}

start_core() {
  local services=(web backend)
  has_service vault-sync && services+=(vault-sync)
  record "[INFO] 启动 / 确认核心服务：${services[*]}"
  compose up -d "${services[@]}" >>"$OUT/compose-up.log" 2>&1 || fail "compose up 核心服务失败"
  wait_healthy backend 120
  has_service vault-sync && wait_healthy vault-sync 120
  wait_healthy web 90
}

start_parser() {
  if ! has_service parser; then
    record "[SKIP] compose 未定义 parser 服务"
    return 0
  fi
  if is_running parser; then
    wait_healthy parser 300
    return
  fi
  record "[INFO] 启动 parser（ocr profile）"
  compose --profile ocr up -d parser >>"$OUT/parser-up.log" 2>&1 || { fail "parser 启动失败"; return 1; }
  wait_healthy parser 360
}

db_counts() {
  local cid
  cid="$(container_id backend)"
  [[ -z "$cid" ]] && return 1
  docker exec -i "$cid" "$PY" - <<'PY' 2>/dev/null
import json, sqlite3
conn = sqlite3.connect("/app/data/question_bank.db")
cur = conn.cursor()
tables = ["sys_user", "question_bank", "exam_paper", "exam_record"]
out = {}
for table in tables:
    try:
        out[table] = cur.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    except Exception as exc:  # 表不存在时保留错误，不终止
        out[table] = f"ERR:{exc}"
print(json.dumps(out, ensure_ascii=False, sort_keys=True))
PY
}

F1() {
  record "[F1] 端口暴露面"
  local listening
  listening="$(ss -ltn 2>/dev/null | grep -E ':(8080|8000)[[:space:]]' || true)"
  if printf '%s\n' "$listening" | grep -q ':8000[[:space:]]'; then
    fail "宿主 8000 被监听：$listening"
  else
    pass "宿主未监听 8000"
  fi
  if printf '%s\n' "$listening" | grep -q ':8080[[:space:]]'; then
    pass "宿主监听 8080"
  else
    fail "宿主未监听 8080"
  fi
  local published
  published="$(compose port backend 8000 2>/dev/null || true)"
  if [[ -n "$published" && "$published" != ":0" ]]; then
    fail "compose 把 backend:8000 发布到宿主：$published"
  else
    pass "backend:8000 未发布"
  fi
}

F2() {
  record "[F2] backend 宿主直连"
  local code
  code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8000/health 2>/dev/null || true)"
  if [[ "$code" == "200" ]]; then
    fail "http://127.0.0.1:8000/health 可直连（不应暴露）"
  else
    pass "127.0.0.1:8000 不可直连（code=${code:-000}）"
  fi
}

F3() {
  record "[F3] 四服务健康"
  start_core
  if [[ "${REQUIRE_PARSER:-1}" == "1" ]]; then
    start_parser
  fi
  probe F3-baseline available --check-llm
}

F4() {
  record "[F4] 停 parser：核心不受影响、OCR 明确降级"
  if ! has_service parser; then
    record "[SKIP] compose 未定义 parser 服务"
    return
  fi
  if ! is_running parser; then
    fail "parser 未运行，无法执行 F4"
    return
  fi
  compose stop parser >>"$OUT/parser-stop.log" 2>&1 || fail "停 parser 失败"
  STOPPED_PARSER=1
  sleep 2
  probe F4-parser-down unavailable
  compose --profile ocr start parser >>"$OUT/parser-start.log" 2>&1 || fail "启 parser 失败"
  wait_healthy parser 300
  STOPPED_PARSER=0
  probe F4-parser-up available
}

F5() {
  record "[F5] 停 vault-sync：管理端仍可读、手动同步明确失败"
  if ! has_service vault-sync; then
    record "[SKIP] 当前 compose 未包含 vault-sync（P3B 尚未部署到本机）"
    return
  fi
  if ! is_running vault-sync; then
    fail "vault-sync 未运行，无法执行 F5"
    return
  fi
  compose stop vault-sync >>"$OUT/vault-stop.log" 2>&1 || fail "停 vault-sync 失败"
  STOPPED_VAULT=1
  sleep 2
  probe F5-vault-down available --expect-vault-sync down
  compose start vault-sync >>"$OUT/vault-start.log" 2>&1 || fail "启 vault-sync 失败"
  wait_healthy vault-sync 120
  STOPPED_VAULT=0
  probe F5-vault-up available
}

F6() {
  record "[F6] 断 backend egress：核心仍可用，外采失败不拖垮服务"
  local net
  net="$(docker network ls --filter "label=com.docker.compose.project=${PROJECT}" --format '{{.Name}}' | grep -E '_egress$' | head -n 1 || true)"
  if [[ -z "$net" ]]; then
    fail "找不到 ${PROJECT}_egress 网络"
    return
  fi
  BACKEND_CID="$(container_id backend)"
  if [[ -z "$BACKEND_CID" ]]; then
    fail "找不到 backend 容器"
    return
  fi
  docker network disconnect "$net" "$BACKEND_CID" >>"$OUT/egress-disconnect.log" 2>&1 || { fail "断 egress 失败"; return; }
  NET_DISCONNECTED=1
  sleep 2
  probe F6-egress-down available
  docker network connect "$net" "$BACKEND_CID" >>"$OUT/egress-connect.log" 2>&1 || fail "恢复 egress 失败"
  NET_DISCONNECTED=0
  sleep 2
  probe F6-egress-up available
}

F7() {
  record "[F7] LLM 不可用：返回结构化降级，不 5xx 拖垮核心"
  # probe 的 llm 检查是非 required；这里只看它是否返回 200/502/503/504 且有结构化字段。
  probe F7-llm available --check-llm
}

F8() {
  record "[F8] 重启 backend：数据不丢、核心恢复"
  local before after
  before="$(db_counts || true)"
  if [[ -z "$before" ]]; then
    fail "重启前无法读取数据库计数"
  else
    record "[INFO] before=$before"
  fi
  compose restart backend >>"$OUT/backend-restart.log" 2>&1 || fail "重启 backend 失败"
  wait_healthy backend 120
  probe F8-backend-restart available
  after="$(db_counts || true)"
  record "[INFO] after=$after"
  if [[ -n "$before" && "$before" == "$after" ]]; then
    pass "重启前后数据库计数一致"
  else
    fail "重启前后数据库计数不一致"
  fi
}

F9() {
  record "[F9] 重启 web：静态资源与反代恢复"
  compose restart web >>"$OUT/web-restart.log" 2>&1 || fail "重启 web 失败"
  wait_healthy web 90
  if wait_http "$BASE_URL/" 60; then
    pass "首页 200"
  else
    fail "首页未恢复 200"
  fi
  probe F9-web-restart available
}

F10() {
  record "[F10] 日志轮转配置"
  local cid cfg type maxsize
  for svc in web backend vault-sync; do
    has_service "$svc" || continue
    cid="$(container_id "$svc")"
    [[ -z "$cid" ]] && { fail "$svc 容器不存在"; continue; }
    cfg="$(docker inspect -f '{{.HostConfig.LogConfig.Type}}|{{index .HostConfig.LogConfig.Config "max-size"}}|{{index .HostConfig.LogConfig.Config "max-file"}}' "$cid" 2>/dev/null || true)"
    type="${cfg%%|*}"
    maxsize="$(printf '%s' "$cfg" | cut -d'|' -f2)"
    if [[ "$type" == "json-file" && -n "$maxsize" && "$maxsize" != "<no value>" ]]; then
      pass "$svc 日志 $type max-size=$maxsize"
    else
      fail "$svc 日志轮转未配置：$cfg"
    fi
  done
}

record "=== P4 fault test mode=$MODE project=$PROJECT base=$BASE_URL ==="
record "env=$ENV_FILE"

if [[ -z "${FAULT_USERNAME:-}" || -z "${FAULT_PASSWORD:-}" ]]; then
  echo "[fault] 需要 FAULT_USERNAME / FAULT_PASSWORD；管理员检查还需 FAULT_ADMIN_USERNAME / FAULT_ADMIN_PASSWORD" >&2
  exit 2
fi

F1
F2
F3

if [[ "$MODE" == "full" ]]; then
  F4
  F5
  F6
fi

F7
F8
F9
F10

record "=== RESULT failures=$FAILED evidence=$OUT ==="
if (( FAILED > 0 )); then
  exit 1
fi
exit 0
