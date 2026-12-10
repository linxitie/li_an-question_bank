#!/usr/bin/env bash
# P2 离线镜像包：构建 web / backend-core / backend-full，打包为可断网 docker load 的 tar。
#
# 依据：docs/superpowers/specs/全量容器化设计方案_v3.1_决策落地版.md（D5 离线包优先）
#       docs/superpowers/plans/全量容器化_P0执行清单_v1.0.md §4 P2
#
# 产物（默认 deploy/images/bundle-<TAG>/）：
#   images.tar            docker save 的多镜像包（web + core + full，可选 parser）
#   images.tar.sha256     校验和，load.sh 先校验再载入
#   manifest.txt          镜像 tag / ID / 体积
#   load.sh               在离线机执行：校验 + docker load
#
# 用法：
#   bash deploy/scripts/build-offline-bundle.sh
#   IMAGE_TAG=v1.2.3 bash deploy/scripts/build-offline-bundle.sh /mnt/usb/liankao
#   INCLUDE_PARSER=1 bash deploy/scripts/build-offline-bundle.sh   # parser 需已有镜像
#   GZIP=1 ...                                                      # 额外生成 images.tar.gz
#
# 说明：parser 约 3 GB，默认不打进包；学校包需要 OCR 时用 INCLUDE_PARSER=1，
#       且 parser 模型目录按设计方案挂在宿主，不进镜像。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TAG="${IMAGE_TAG:-staging}"
PREFIX="${IMAGE_PREFIX:-liankao}"
OUT="${1:-${ROOT}/deploy/images/bundle-${TAG}}"
INCLUDE_PARSER="${INCLUDE_PARSER:-0}"
GZIP="${GZIP:-0}"
SKIP_BUILD="${SKIP_BUILD:-0}"

WEB_IMAGE="${WEB_IMAGE:-${PREFIX}-web:${TAG}}"
CORE_IMAGE="${CORE_IMAGE:-${PREFIX}-backend-core:${TAG}}"
FULL_IMAGE="${FULL_IMAGE:-${PREFIX}-backend-full:${TAG}}"
PARSER_IMAGE="${PARSER_IMAGE:-${PREFIX}-parser:${TAG}}"

log() { printf '[offline] %s\n' "$*"; }
die() { printf '[offline] ERROR: %s\n' "$*" >&2; exit 1; }

command -v docker >/dev/null 2>&1 || die "docker 不在 PATH"
docker info >/dev/null 2>&1 || die "docker daemon 未运行"

if [ "${SKIP_BUILD}" != "1" ]; then
  log "构建 web -> ${WEB_IMAGE}"
  docker build -f "${ROOT}/deploy/Dockerfile.web" -t "${WEB_IMAGE}" "${ROOT}"

  log "构建 backend core（无 Chromium）-> ${CORE_IMAGE}"
  docker build \
    -f "${ROOT}/backend/Dockerfile" \
    --build-arg VARIANT=core \
    --build-arg INSTALL_PLAYWRIGHT_BROWSERS=0 \
    -t "${CORE_IMAGE}" "${ROOT}/backend"

  log "构建 backend full（含 Chromium，学校包）-> ${FULL_IMAGE}"
  docker build \
    -f "${ROOT}/backend/Dockerfile" \
    --build-arg VARIANT=full \
    --build-arg INSTALL_PLAYWRIGHT_BROWSERS=1 \
    -t "${FULL_IMAGE}" "${ROOT}/backend"
else
  log "SKIP_BUILD=1，仅打包现有镜像"
fi

IMAGES=("${WEB_IMAGE}" "${CORE_IMAGE}" "${FULL_IMAGE}")
if [ "${INCLUDE_PARSER}" = "1" ]; then
  docker image inspect "${PARSER_IMAGE}" >/dev/null 2>&1 \
    || die "INCLUDE_PARSER=1 但缺少 ${PARSER_IMAGE}（先构建 parser）"
  IMAGES+=("${PARSER_IMAGE}")
fi

for img in "${IMAGES[@]}"; do
  docker image inspect "${img}" >/dev/null 2>&1 || die "缺少镜像 ${img}"
done

mkdir -p "${OUT}"
rm -f "${OUT}/images.tar" "${OUT}/images.tar.gz" "${OUT}/images.tar.sha256" "${OUT}/images.tar.gz.sha256"

log "docker save -> ${OUT}/images.tar（${#IMAGES[@]} 个镜像，需数分钟）"
docker save "${IMAGES[@]}" -o "${OUT}/images.tar"

if command -v sha256sum >/dev/null 2>&1; then
  ( cd "${OUT}" && sha256sum images.tar > images.tar.sha256 )
else
  ( cd "${OUT}" && shasum -a 256 images.tar > images.tar.sha256 )
fi

ARCHIVE="images.tar"
if [ "${GZIP}" = "1" ]; then
  log "gzip 压缩 images.tar（更省 U 盘，载入前无需解压）"
  gzip -c "${OUT}/images.tar" > "${OUT}/images.tar.gz"
  rm -f "${OUT}/images.tar"
  ARCHIVE="images.tar.gz"
  if command -v sha256sum >/dev/null 2>&1; then
    ( cd "${OUT}" && sha256sum "${ARCHIVE}" > "${ARCHIVE}.sha256" )
  else
    ( cd "${OUT}" && shasum -a 256 "${ARCHIVE}" > "${ARCHIVE}.sha256" )
  fi
fi

{
  echo "bundle=$(basename "${OUT}")"
  echo "built_at=$(date '+%Y-%m-%d %H:%M:%S %z')"
  echo "image_tag=${TAG}"
  echo "archive=${ARCHIVE}"
  echo "images:"
  for img in "${IMAGES[@]}"; do
    docker image inspect --format "  {{index .RepoTags 0}}  id={{.Id}}  size={{.Size}} bytes" "${img}"
  done
} > "${OUT}/manifest.txt"

cat > "${OUT}/load.sh" <<'EOS'
#!/usr/bin/env bash
# 离线机载入镜像：先校验 sha256，再 docker load。
set -euo pipefail
cd "$(dirname "$0")"

ARCHIVE=""
for f in images.tar images.tar.gz; do
  [ -f "$f" ] && ARCHIVE="$f" && break
done
[ -n "${ARCHIVE}" ] || { echo "ERROR: 当前目录没有 images.tar / images.tar.gz" >&2; exit 1; }

if command -v sha256sum >/dev/null 2>&1; then
  sha256sum -c "${ARCHIVE}.sha256"
else
  shasum -a 256 -c "${ARCHIVE}.sha256"
fi

echo "docker load -i ${ARCHIVE}"
docker load -i "${ARCHIVE}"
echo "完成。镜像列表："
docker image ls --format '{{.Repository}}:{{.Tag}}  {{.Size}}' | head -20
EOS
chmod +x "${OUT}/load.sh"

log "完成：${OUT}"
ls -lh "${OUT}"
log "离线机执行：bash ${OUT}/load.sh"
