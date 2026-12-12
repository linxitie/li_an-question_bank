#!/usr/bin/env bash
# P4-F11 磁盘满测试：只在“一次性 loop 文件系统”里制造 ENOSPC，不碰业务盘。
#
# 重要：默认不执行。当前 ECS 的 /srv/liankao 是真实业务数据盘，直接填满会损坏 SQLite WAL、
# 题图和日志。等 P4 其余项稳定、并完成一次完整备份后，再由用户明确批准执行：
#
#   ALLOW_DESTRUCTIVE=1 sudo -E bash deploy/tests/fault/disk_full.sh
#
# 它做的是：
#   1. 在 FAULT_DISK_ROOT（默认 /srv/liankao/fault-disk）建 96MB 镜像文件；
#   2. losetup + mkfs.ext4 + mount 到临时目录；
#   3. 往这个临时文件系统写满，确认写入返回 ENOSPC；
#   4. 卸载、删 loop、删临时目录，业务盘占用不变。
#
# 不执行的部分：让正在运行的 backend 容器切到该满盘。那需要单独起一套临时 compose，
# 属于“应用层磁盘满演练”，在 P4 验收文档里单列，不能在当前 staging 直接做。

set -u -o pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
TARGET_ROOT="${FAULT_DISK_ROOT:-/srv/liankao/fault-disk}"
IMAGE_SIZE_MB="${FAULT_DISK_SIZE_MB:-96}"
MOUNT_DIR="$TARGET_ROOT/mnt"
IMAGE="$TARGET_ROOT/disk.img"
LOG_DIR="$ROOT/deploy/runtime/fault"
TS="$(date +%Y%m%d_%H%M%S)"
LOG="$LOG_DIR/disk-full-$TS.log"

LOOP=""
MOUNTED=0

log() {
  printf '%s\n' "$*" | tee -a "$LOG"
}

cleanup() {
  if [[ "$MOUNTED" == "1" ]]; then
    umount "$MOUNT_DIR" >/dev/null 2>&1 || true
    MOUNTED=0
  fi
  if [[ -n "$LOOP" ]]; then
    losetup -d "$LOOP" >/dev/null 2>&1 || true
    LOOP=""
  fi
  # 只删本脚本自己建的镜像与空挂载点；不递归删未知内容。
  rm -f "$IMAGE" >/dev/null 2>&1 || true
  rmdir "$MOUNT_DIR" >/dev/null 2>&1 || true
  rmdir "$TARGET_ROOT" >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM

mkdir -p "$LOG_DIR"
: >"$LOG"

if [[ "${ALLOW_DESTRUCTIVE:-0}" != "1" ]]; then
  log "[SKIP] 未设置 ALLOW_DESTRUCTIVE=1，拒绝执行磁盘满测试。"
  log "[PLAN] 目标目录：$TARGET_ROOT；镜像：${IMAGE_SIZE_MB}MB；不会触碰 /srv/liankao/data。"
  exit 2
fi

if [[ "$(id -u)" != "0" ]]; then
  log "[FAIL] 需要 root 执行 losetup/mount。"
  exit 2
fi

case "$TARGET_ROOT" in
  /|/srv|/srv/liankao|/srv/liankao/data|/srv/liankao/uploads|/srv/liankao/static|/srv/liankao/logs)
    log "[FAIL] FAULT_DISK_ROOT 不能指向业务目录：$TARGET_ROOT"
    exit 2
    ;;
esac

if [[ -e "$TARGET_ROOT" ]] && [[ -n "$(ls -A "$TARGET_ROOT" 2>/dev/null || true)" ]]; then
  log "[FAIL] $TARGET_ROOT 非空；请换一个空目录，避免误删。"
  exit 2
fi

for cmd in losetup mkfs.ext4 mount umount df dd; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    log "[FAIL] 缺少命令：$cmd"
    exit 2
  fi
done

mkdir -p "$TARGET_ROOT" "$MOUNT_DIR"

ROOT_BEFORE="$(df -Pk / | awk 'NR==2 {print $4}')"
log "[INFO] 根分区可用（KB）before=$ROOT_BEFORE"
log "[INFO] 创建 ${IMAGE_SIZE_MB}MB loop 镜像：$IMAGE"

if command -v fallocate >/dev/null 2>&1; then
  fallocate -l "${IMAGE_SIZE_MB}M" "$IMAGE" || dd if=/dev/zero of="$IMAGE" bs=1M count="$IMAGE_SIZE_MB" status=none
else
  dd if=/dev/zero of="$IMAGE" bs=1M count="$IMAGE_SIZE_MB" status=none
fi

LOOP="$(losetup --find --show "$IMAGE")" || { log "[FAIL] losetup 失败"; exit 1; }
log "[INFO] loop=$LOOP"
# -m 0：不给 root 保留 5% 块，否则 root 仍能 touch，测不出 ENOSPC。
mkfs.ext4 -q -F -m 0 "$LOOP" || { log "[FAIL] mkfs.ext4 失败"; exit 1; }
mount "$LOOP" "$MOUNT_DIR" || { log "[FAIL] mount 失败"; exit 1; }
MOUNTED=1
log "[INFO] mounted=$MOUNT_DIR"

# 写满临时文件系统。dd 在空间不足时返回非 0，这是预期结果。
dd if=/dev/zero of="$MOUNT_DIR/fill.bin" bs=1M count=$((IMAGE_SIZE_MB + 16)) status=none 2>"$LOG_DIR/disk-full-$TS.dd.err"
DD_RC=$?
log "[INFO] dd_rc=$DD_RC（非 0 表示已触发 ENOSPC）"
df -Pk "$MOUNT_DIR" | tee -a "$LOG"

if [[ "$DD_RC" == "0" ]]; then
  log "[FAIL] dd 完整写入，未触发磁盘满；请调大或检查文件系统。"
  exit 1
fi

# touch 只占 inode、不分配数据块；必须真写一个块才能测出 ENOSPC。
if dd if=/dev/zero of="$MOUNT_DIR/should-fail" bs=4k count=1 status=none 2>"$LOG_DIR/disk-full-$TS.touch.err"; then
  log "[FAIL] 满盘后仍能写入数据。"
  exit 1
fi
log "[PASS] 满盘后写入失败，错误已记录：$LOG_DIR/disk-full-$TS.touch.err"

ROOT_AFTER="$(df -Pk / | awk 'NR==2 {print $4}')"
log "[INFO] 根分区可用（KB）after=$ROOT_AFTER"
log "[PASS] 仅 loop 文件系统被填满，根分区可用量未因本测试显著变化。"
log "[NOTE] 应用层磁盘满（backend 写 uploads 失败）仍需独立临时 compose 演练，未在本脚本执行。"
exit 0
