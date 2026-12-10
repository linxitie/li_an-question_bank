#!/usr/bin/env bash
# Compose 兼容层：统一 `docker compose`（v2 插件）与 `docker-compose`（独立版）的调用差异。
#
# 背景（P1 / G5）：本机 Docker 29.10.1 没有 `docker compose` 子命令，只有独立版
# `docker-compose` v5.8.1；学校服务器则可能相反。若每个脚本各写一份探测逻辑，
# 迟早出现“preflight 能过、release 不能跑”的分裂。
#
# 用法（必须由 `set -u` 脚本 source）：
#   source "$DEPLOY_DIR/lib/compose.sh"
#   compose_init "$ENV_PATH" || exit 2
#   "${COMPOSE[@]}" config --quiet
#
# 可用环境变量：
#   DOCKER_COMPOSE_BIN  显式指定命令，如 "docker compose" 或 "/usr/local/bin/docker-compose"
#   COMPOSE_FILE_OVERRIDE  覆盖 compose 文件（TLS 叠加场景用）
#
# 注意：本文件只定义函数与数组，不执行任何命令、不读写项目文件。

# Git Bash 下 docker 需要 Windows 路径；Linux 下原样返回。
deploy_to_win() {
  if command -v cygpath >/dev/null 2>&1; then
    cygpath -w "$1"
  else
    printf '%s' "$1"
  fi
}

# 由 compose_init 填充；先初始化为空，保证 `set -u` 下可安全展开。
COMPOSE_CMD=()
COMPOSE=()

# 探测可用的 compose 命令；成功返回 0 并把命令写进 COMPOSE_CMD 数组。
compose_detect() {
  if [ -n "${DOCKER_COMPOSE_BIN:-}" ]; then
    # shellcheck disable=SC2206  # 允许 "docker compose" 这类带空格的命令
    COMPOSE_CMD=(${DOCKER_COMPOSE_BIN})
    if "${COMPOSE_CMD[@]}" version >/dev/null 2>&1; then
      return 0
    fi
    echo "[compose] DOCKER_COMPOSE_BIN 不可用：$DOCKER_COMPOSE_BIN" >&2
    return 1
  fi
  if docker compose version >/dev/null 2>&1; then
    COMPOSE_CMD=(docker compose)
    return 0
  fi
  if command -v docker-compose >/dev/null 2>&1 && docker-compose version >/dev/null 2>&1; then
    COMPOSE_CMD=(docker-compose)
    return 0
  fi
  echo "[compose] 未找到可用的 compose（docker compose 或 docker-compose）" >&2
  return 1
}

# 组装 COMPOSE 数组。
# 参数：$1 环境文件绝对路径；$2 可选 deploy 目录（默认由本文件位置推导）。
compose_init() {
  local env_path="${1:?compose_init 需要环境文件路径}"
  local deploy_dir="${2:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
  local compose_file="${COMPOSE_FILE_OVERRIDE:-$deploy_dir/docker-compose.yml}"

  [ -f "$env_path" ] || { echo "[compose] 环境文件不存在：$env_path" >&2; return 1; }
  [ -f "$compose_file" ] || { echo "[compose] compose 文件不存在：$compose_file" >&2; return 1; }

  compose_detect || return 1
  # 固定导出绝对路径：compose 的服务级 env_file 会读取 ${APP_ENV_FILE}，
  # 若沿用 .env 里的相对值（deploy/.env.development），会被再次拼成 deploy/deploy。
  export APP_ENV_FILE="$env_path"
  COMPOSE=("${COMPOSE_CMD[@]}" -f "$(deploy_to_win "$compose_file")" --env-file "$(deploy_to_win "$env_path")")
  return 0
}

# 打印可复制的命令（密钥不在命令行里，只有文件路径）。
compose_print() {
  local out="" part
  for part in "${COMPOSE[@]}"; do
    out+="$(printf '%q' "$part") "
  done
  printf '%s\n' "$out"
}
