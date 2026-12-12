#!/usr/bin/env bash
# P5 浸泡测试：按固定间隔做只读健康检查，默认 60 秒，可设 SOAK_SECONDS=86400 跑 24h。
#
# 用法：
#   bash deploy/tests/soak.sh
#   SOAK_SECONDS=86400 SOAK_INTERVAL=60 bash deploy/tests/soak.sh
#
# 只检查 /health、/、公开题库；不登录、不写数据，避免长时间跑出脏数据。

set -u -o pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
DEPLOY="$ROOT/deploy"
BASE_URL="${SOAK_BASE_URL:-http://127.0.0.1:8080}"
SECONDS_TO_RUN="${SOAK_SECONDS:-60}"
INTERVAL="${SOAK_INTERVAL:-10}"
TS="$(date +%Y%m%d_%H%M%S)"
OUT="${SOAK_OUT:-$DEPLOY/runtime/soak/$TS}"
mkdir -p "$OUT"
SUMMARY="$OUT/summary.txt"
: >"$SUMMARY"

if ! [[ "$SECONDS_TO_RUN" =~ ^[0-9]+$ ]] || ! [[ "$INTERVAL" =~ ^[0-9]+$ ]]; then
  echo "[soak] SOAK_SECONDS/SOAK_INTERVAL 必须是整数" >&2
  exit 2
fi
if [[ "$INTERVAL" -lt 1 ]]; then INTERVAL=1; fi

code() { curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "$1" 2>/dev/null || printf '000'; }
FAILED=0
RUNS=0
START=$(date +%s)
END=$((START + SECONDS_TO_RUN))

echo "[soak] base=$BASE_URL duration=${SECONDS_TO_RUN}s interval=${INTERVAL}s" | tee -a "$SUMMARY"
while [[ "$(date +%s)" -lt "$END" ]]; do
  RUNS=$((RUNS + 1))
  H=$(code "$BASE_URL/health")
  W=$(code "$BASE_URL/")
  Q=$(code "$BASE_URL/api/questions/?page=1&page_size=1")
  if [[ "$H" == "200" && "$W" == "200" && "$Q" == "200" ]]; then
    printf '%s PASS health=%s web=%s questions=%s\n' "$(date -Iseconds)" "$H" "$W" "$Q" >>"$SUMMARY"
  else
    printf '%s FAIL health=%s web=%s questions=%s\n' "$(date -Iseconds)" "$H" "$W" "$Q" >>"$SUMMARY"
    FAILED=$((FAILED + 1))
  fi
  sleep "$INTERVAL"
done

echo "runs=$RUNS failed=$FAILED evidence=$OUT" | tee -a "$SUMMARY"
if [[ "$FAILED" -eq 0 ]]; then
  echo "[soak] PASS" | tee -a "$SUMMARY"
  exit 0
fi
echo "[soak] FAIL" | tee -a "$SUMMARY"
exit 1
