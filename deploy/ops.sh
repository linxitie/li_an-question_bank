#!/usr/bin/env bash
# 统一运维入口（P1 / G6）。
#
# 目的：把“配置检查、预检、起停、日志、健康、备份、巡检、发布”收成一条命令，
# 避免新人记 8 个脚本名和各自的 ENV_FILE 变量名。
#
# 用法：
#   bash deploy/ops.sh config check [env] [--strict] [--profile site.profile]
#   bash deploy/ops.sh config keys
#   bash deploy/ops.sh preflight [env]
#   bash deploy/ops.sh up [env] [--build]
#   bash deploy/ops.sh down | ps | logs [service] | health
#   bash deploy/ops.sh check libraries [env] [--strict]
#   bash deploy/ops.sh backup|inspect|release [原脚本参数...]
#
# 约定：
# - 环境文件默认取 APP_ENV_FILE；否则 .env.school；否则 .env.development。
# - down 永远不加 -v（业务数据在宿主目录，删卷等于删库）。
# - 本脚本不自动 commit/push，不写数据库。
set -euo pipefail
# Windows 控制台编码与 .pyc 写入：统一 UTF-8 输出，避免 GBK 崩溃与沙箱拒绝。
export PYTHONIOENCODING=utf-8
export PYTHONUTF8=1
export PYTHONDONTWRITEBYTECODE=1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEPLOY_DIR="$ROOT/deploy"
# shellcheck source=lib/compose.sh
. "$DEPLOY_DIR/lib/compose.sh"

PYTHON_BIN="python"
command -v python >/dev/null 2>&1 || PYTHON_BIN="python3"

usage() {
  cat <<'EOF'
用法: bash deploy/ops.sh <命令> [参数]

命令:
  config check [env] [--strict] [--profile <file>]   静态校验配置，不回显值
  config keys                                        打印配置键目录
  preflight [env]                                    目录/题图/端口/compose 预检
  up [env] [--build]                                 预检通过后启动（可选重建）
  down                                               停止（绝不删卷）
  ps | logs [service] | health                       查看状态/日志/健康
  build [env]                                        仅构建镜像
  check libraries [env] [--strict]                   四库只读对账（不改数据）
  fault smoke|full                                    P4 故障注入（自动恢复；见 tests/fault/README.md）
  vault sync|status|rollback|export|import [参数...] 联邦 Vault 手动同步/回滚/离线包
  backup|inspect|release [参数...]                   透传到同名运维脚本

环境文件解析顺序: 显式参数 > APP_ENV_FILE > .env.school > .env.development
EOF
}

fail() { echo "[ops] ❌ $*" >&2; exit 1; }

# 输出环境文件的绝对路径；不检查是否存在（由调用方给出明确报错）。
resolve_env() {
  local candidate="${1:-}"
  if [ -z "$candidate" ]; then
    candidate="${APP_ENV_FILE:-}"
  fi
  if [ -z "$candidate" ]; then
    if [ -f "$DEPLOY_DIR/.env.school" ]; then
      candidate=".env.school"
    else
      candidate=".env.development"
    fi
  fi
  case "$candidate" in
    /*|[A-Za-z]:[\\/]*) printf '%s' "$candidate" ;;
    *)
      # 允许 deploy/.env.school 这类相对仓库根的写法，也允许 .env.school。
      if [ -f "$ROOT/${candidate#./}" ]; then
        printf '%s' "$ROOT/${candidate#./}"
      else
        printf '%s' "$DEPLOY_DIR/${candidate#./}"
      fi
      ;;
  esac
}

cmd_config() {
  local sub="${1:-check}"
  shift || true
  case "$sub" in
    keys)
      "$PYTHON_BIN" "$DEPLOY_DIR/lib/config_check.py" --keys
      ;;
    check)
      local env_path="" profile="" strict=0
      while [ $# -gt 0 ]; do
        case "$1" in
          --strict) strict=1; shift ;;
          --profile) profile="${2:-}"; shift 2 ;;
          -h|--help) usage; exit 0 ;;
          *) env_path="$(resolve_env "$1")"; shift ;;
        esac
      done
      [ -n "$env_path" ] || env_path="$(resolve_env)"
      local args=(--env "$env_path")
      [ "$strict" = 1 ] && args+=(--strict)
      if [ -n "$profile" ]; then
        case "$profile" in
          /*|[A-Za-z]:[\\/]*) ;;
          *) profile="$ROOT/$profile" ;;
        esac
        args+=(--profile "$profile")
      fi
      "$PYTHON_BIN" "$DEPLOY_DIR/lib/config_check.py" "${args[@]}"
      ;;
    *) fail "未知 config 子命令：$sub（可用 check/keys）" ;;
  esac
}

cmd_preflight() {
  local env_path
  env_path="$(resolve_env "${1:-}")"
  APP_ENV_FILE="$env_path" bash "$DEPLOY_DIR/preflight.sh"
}

cmd_up() {
  local env_path="" do_build=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --build) do_build=1; shift ;;
      -h|--help) usage; exit 0 ;;
      *) env_path="$(resolve_env "$1")"; shift ;;
    esac
  done
  [ -n "$env_path" ] || env_path="$(resolve_env)"
  APP_ENV_FILE="$env_path" bash "$DEPLOY_DIR/preflight.sh"
  compose_init "$env_path" || fail "compose 初始化失败"
  if [ "$do_build" = 1 ]; then
    "${COMPOSE[@]}" build
  fi
  "${COMPOSE[@]}" up -d --remove-orphans
  echo "[ops] ✅ 已启动；查看：bash deploy/ops.sh ps"
}

cmd_compose() {
  local sub="$1"
  shift || true
  local env_path
  env_path="$(resolve_env)"
  compose_init "$env_path" || fail "compose 初始化失败"
  case "$sub" in
    down) "${COMPOSE[@]}" down --remove-orphans ;;
    *) "${COMPOSE[@]}" "$sub" "$@" ;;
  esac
}

cmd_health() {
  local env_path port
  env_path="$(resolve_env)"
  set -a; . "$env_path"; set +a
  port="${HTTP_PORT:-8080}"
  for path in /healthz /health; do
    echo "── GET $path"
    if curl -fsS "http://127.0.0.1:$port$path" 2>/dev/null | "$PYTHON_BIN" -m json.tool 2>/dev/null; then
      :
    else
      echo "[ops] ⚠️  $path 不可用（容器可能未启动）"
    fi
  done
}

cmd_check() {
  local sub="${1:-}"
  shift || true
  case "$sub" in
    libraries)
      local env_path="" strict=0
      while [ $# -gt 0 ]; do
        case "$1" in
          --strict) strict=1; shift ;;
          -h|--help) usage; exit 0 ;;
          *) env_path="$(resolve_env "$1")"; shift ;;
        esac
      done
      [ -n "$env_path" ] || env_path="$(resolve_env)"
      local args=(--env "$env_path")
      [ "$strict" = 1 ] && args+=(--strict)
      "$PYTHON_BIN" "$DEPLOY_DIR/scripts/library_reconcile.py" "${args[@]}"
      ;;
    *) fail "未知 check 子命令：${sub:-}（可用 libraries）" ;;
  esac
}

cmd_vault() {
  local env_path root sources
  env_path="$(resolve_env)"
  [ -f "$env_path" ] || fail "环境文件不存在：$env_path"
  set -a; . "$env_path"; set +a
  root="${VAULT_ROOT:-/srv/liankao/vaults}"
  sources="${VAULT_SOURCES:-$DEPLOY_DIR/vault-sources.yaml}"
  case "$sources" in
    /app/*) sources="$ROOT/${sources#/app/}" ;;
  esac
  ( cd "$ROOT" && "$PYTHON_BIN" -m deploy.vault.sync \
      --vault-root "$root" --sources "$sources" "$@" )
}

cmd_passthrough() {
  local script="$1"; shift
  local env_path
  env_path="$(resolve_env)"
  ENV_FILE="$env_path" bash "$DEPLOY_DIR/${script}.sh" "$@"
}

main() {
  local cmd="${1:-help}"
  shift || true
  case "$cmd" in
    config) cmd_config "$@" ;;
    check) cmd_check "$@" ;;
    fault) exec bash "$DEPLOY_DIR/tests/fault/run.sh" "$@" ;;
    vault) cmd_vault "$@" ;;
    preflight) cmd_preflight "$@" ;;
    up) cmd_up "$@" ;;
    build)
      local env_path
      env_path="$(resolve_env "${1:-}")"
      compose_init "$env_path" || fail "compose 初始化失败"
      "${COMPOSE[@]}" build
      ;;
    down|ps) cmd_compose "$cmd" "$@" ;;
    logs) cmd_compose logs "$@" ;;
    health) cmd_health ;;
    backup|inspect|release) cmd_passthrough "$cmd" "$@" ;;
    -h|--help|help) usage ;;
    *) usage >&2; fail "未知命令：$cmd" ;;
  esac
}

main "$@"
