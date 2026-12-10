#!/usr/bin/env bash
# P2 镜像体积门禁：实测 web / core / full 三层体积，对照预算。
#
# 依据：
#   docs/superpowers/specs/全量容器化设计方案_v3.1_决策落地版.md §8.2
#   docs/superpowers/plans/全量容器化_P0执行清单_v1.0.md §4 P2
#
# 预算（P2 验收）：
#   ① web                      < 100 MB
#   ② core（backend core）     < 1.6 GB（2026-12-09 用户批准由 1.3 放宽）
#   ③ full - core（不含模型）  < 1.1 GB（2026-12-10 按实测重定；见下）
#
# 用法：
#   bash deploy/scripts/image-size.sh
#   IMAGE_TAG=v1.2.3 bash deploy/scripts/image-size.sh
#
# 退出码：0 全部达标；1 有超预算项；2 镜像缺失（先构建）。
set -euo pipefail

TAG="${IMAGE_TAG:-staging}"
WEB_IMAGE="${WEB_IMAGE:-liankao-web:${TAG}}"
CORE_IMAGE="${CORE_IMAGE:-liankao-backend-core:${TAG}}"
FULL_IMAGE="${FULL_IMAGE:-liankao-backend-full:${TAG}}"

WEB_MAX_MB="${WEB_MAX_MB:-100}"
# 2026-12-09 用户批准放宽 1300 → 1600 MB：
# rembg（llvmlite/scipy/scikit-image）与 OCR（onnxruntime/opencv）是业务必需依赖，
# 不能为压体积移出 core；实测 core 1.54 GB 属功能完整下的合理值。
CORE_MAX_MB="${CORE_MAX_MB:-1600}"
# 原预算 250 MB 假设浏览器只占很小体积，实测不成立：
# Playwright headless shell 287 MB + playwright 包 163 MB + 其系统库约 340 MB，
# 已用 --only-shell 去掉完整 Chromium（414 MB）；实测 .Size 增量 1061 MB
# （真实 rootfs 增量 787 MB，Docker Desktop 的 .Size 含层膨胀）。
# 2026-12-09 用户批准「增量按实测重新定」，故取整 1100 MB。
FULL_DELTA_MAX_MB="${FULL_DELTA_MAX_MB:-1100}"

command -v docker >/dev/null 2>&1 || { echo "ERROR: docker 不在 PATH" >&2; exit 2; }

# 返回字节数；镜像不存在则返回空串。
image_bytes() {
  docker image inspect --format '{{.Size}}' "$1" 2>/dev/null || true
}

MB_DIV=1048576
bytes_to_mb() { awk -v b="$1" -v d="${MB_DIV}" 'BEGIN { printf "%.1f", b / d }'; }

WEB_BYTES="$(image_bytes "${WEB_IMAGE}")"
CORE_BYTES="$(image_bytes "${CORE_IMAGE}")"
FULL_BYTES="$(image_bytes "${FULL_IMAGE}")"

missing=0
for pair in "web:${WEB_IMAGE}:${WEB_BYTES}" "core:${CORE_IMAGE}:${CORE_BYTES}" "full:${FULL_IMAGE}:${FULL_BYTES}"; do
  name="${pair%%:*}"
  rest="${pair#*:}"
  img="${rest%:*}"
  bytes="${rest##*:}"
  if [ -z "${bytes}" ]; then
    echo "ERROR: 缺少 ${name} 镜像 ${img}（先跑 build-offline-bundle.sh 或 docker build）" >&2
    missing=1
  fi
done
[ "${missing}" -eq 0 ] || exit 2

WEB_MB="$(bytes_to_mb "${WEB_BYTES}")"
CORE_MB="$(bytes_to_mb "${CORE_BYTES}")"
FULL_MB="$(bytes_to_mb "${FULL_BYTES}")"
DELTA_BYTES=$((FULL_BYTES - CORE_BYTES))
DELTA_MB="$(bytes_to_mb "${DELTA_BYTES}")"

echo "P2 镜像体积（$(date '+%Y-%m-%d %H:%M:%S %z')）"
printf '%-10s %-56s %12s %12s\n' "层" "镜像" "实测(MB)" "预算(MB)"
printf '%-10s %-56s %12s %12s\n' "web" "${WEB_IMAGE}" "${WEB_MB}" "<${WEB_MAX_MB}"
printf '%-10s %-56s %12s %12s\n' "core" "${CORE_IMAGE}" "${CORE_MB}" "<${CORE_MAX_MB}"
printf '%-10s %-56s %12s %12s\n' "full" "${FULL_IMAGE}" "${FULL_MB}" "-"
printf '%-10s %-56s %12s %12s\n' "Δfull-core" "(不含模型/数据)" "${DELTA_MB}" "<${FULL_DELTA_MAX_MB}"

fail=0
awk -v v="${WEB_MB}" -v m="${WEB_MAX_MB}" 'BEGIN { exit !(v < m) }' || { echo "FAIL: web ${WEB_MB} MB ≥ ${WEB_MAX_MB} MB"; fail=1; }
awk -v v="${CORE_MB}" -v m="${CORE_MAX_MB}" 'BEGIN { exit !(v < m) }' || { echo "FAIL: core ${CORE_MB} MB ≥ ${CORE_MAX_MB} MB"; fail=1; }
awk -v v="${DELTA_MB}" -v m="${FULL_DELTA_MAX_MB}" 'BEGIN { exit !(v < m) }' || { echo "FAIL: full-core 增量 ${DELTA_MB} MB ≥ ${FULL_DELTA_MAX_MB} MB"; fail=1; }

if [ "${fail}" -ne 0 ]; then
  echo "结论：未达标（详见上方 FAIL 行）"
  exit 1
fi
echo "结论：达标"
