#!/usr/bin/env bash
# ============================================================
# 知识库同步服务 · 服务器一键部署脚本（宿主进程，不容器化）
# 用途：在已部署的服务器上准备宿主 venv、clone 私有内容仓、安装 systemd 单元
# 幂等：可重复执行；不会动 docker compose / 容器 / 题库数据
# 前置：服务器已按 Runbook 建好 /srv/liankao 目录（属主 1000:1000）
# 凭据：内容仓为私有仓，需用户本人提供 GitHub 凭据（PAT 或 SSH key），本脚本不内嵌任何密钥
# ============================================================
set -euo pipefail
export MSYS_NO_PATHCONV=1

APP_DIR=/srv/liankao/app
VAULT_DIR=/srv/liankao/li-an-content-vault
VENV_DIR=/srv/liankao/.venv-vault
UNIT_SRC="$APP_DIR/deploy/systemd"
VAULT_REPO="https://github.com/A0805/li-an-content-vault.git"

log() { echo "[vault-setup] $*"; }
fail() { echo "[vault-setup] ERROR: $*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || fail "请以 root 运行（sudo bash $0）"
command -v git >/dev/null || fail "未安装 git"
command -v python3 >/dev/null || fail "未安装 python3"

# ---------- 1) 宿主 venv + 依赖 ----------
log "1/5 准备宿主 venv: $VENV_DIR"
if [ ! -x "$VENV_DIR/bin/python" ]; then
  python3 -m venv "$VENV_DIR" || fail "venv 创建失败（可能缺 python3-venv）"
fi
"$VENV_DIR/bin/pip" install -q --upgrade pip
"$VENV_DIR/bin/pip" install -q -r "$APP_DIR/backend/requirements.txt" || fail "依赖安装失败"
log "   venv 就绪"

# ---------- 2) clone 私有内容仓 ----------
log "2/5 准备内容仓: $VAULT_DIR"
if [ -d "$VAULT_DIR/.git" ]; then
  log "   内容仓已存在，跳过 clone（如需重置请手动处理）"
else
  [ -d "$VAULT_DIR" ] && [ -n "$(ls -A "$VAULT_DIR" 2>/dev/null)" ] \
    && fail "$VAULT_DIR 非空但非 git 仓库，拒绝覆盖"
  log "   私有仓需要 GitHub 凭据，请先确保本机已配置（PAT/SSH/credential helper）"
  git clone "$VAULT_REPO" "$VAULT_DIR" || fail "clone 失败：请检查凭据与仓库权限"
fi
chown -R 1000:1000 "$VAULT_DIR"
log "   内容仓就绪"

# ---------- 3) 属主与权限 ----------
log "3/5 修正属主（1000:1000）"
chown -R 1000:1000 "$VENV_DIR" 2>/dev/null || true

# ---------- 4) 安装 systemd 单元 ----------
log "4/5 安装 systemd 单元"
cp "$UNIT_SRC/li-an-vault-sync.service" /etc/systemd/system/
cp "$UNIT_SRC/li-an-vault-sync.timer" /etc/systemd/system/
systemctl daemon-reload
log "   单元已安装"

# ---------- 5) 冒烟测试 + 启用 ----------
log "5/5 冒烟测试（doctor）"
# python -m scripts.vault_sync 依赖 backend 目录作为工作目录（systemd 单元已设 WorkingDirectory，脚本里需显式 cd）
cd "$APP_DIR/backend" || fail "代码仓 backend 目录不存在: $APP_DIR/backend"
sudo -u '#1000' "$VENV_DIR/bin/python" -m scripts.vault_sync doctor \
  || fail "doctor 失败：检查路径/凭据/内容仓，暂不启用定时器"
log "   doctor 通过，启用定时器"
systemctl enable --now li-an-vault-sync.timer

log "完成。查看状态: systemctl status li-an-vault-sync.timer"
log "查看日志: journalctl -u li-an-vault-sync.service -f"
log "同步日志: $VAULT_DIR/99-系统/sync.log"
