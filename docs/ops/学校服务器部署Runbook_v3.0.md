# 学校服务器部署 Runbook v3.0

> 适用：砺安题库容器化交付到学校内网/云主机。
> 目标：一台干净的 Ubuntu 22.04 服务器，从离线包或镜像仓库完成部署、数据迁移、割接和回滚。
> 本文只写“人怎么做”，自动化检查见 `deploy/scripts/cutover.sh`、`deploy/preflight.sh`。

## 0. 交付前必须补齐

| 项 | 位置 | 说明 |
|---|---|---|
| 学校画像 | `deploy/site.profile` | 从 `deploy/config/site.profile.example` 复制，十项现场信息不能留 TODO |
| 生产环境 | `deploy/.env.production` | 从 `.env.production.example` 复制；JWT 由用户本人生成 |
| 域名/证书 | `deploy/nginx.tls.conf` + `deploy/certs/` | 没有域名时先只用 HTTP，内网验收后再上 TLS |
| 离线镜像 | `deploy/images/bundle-<tag>/images.tar` | `load.sh` 会先校验 sha256 再 `docker load` |
| 数据备份 | `/srv/liankao/backup/<tag>/` | `db.sqlite`、`data.tar.zst`、`source.tar.gz`、`deploy-config.tar.gz` |

**硬约束**：`IMAGE_TAG` 不能是 `latest`；`DB_TYPE=sqlite`；`WEB_CONCURRENCY=1`；`JWT_SECRET_KEY` 至少 32 字符且不能是示例占位符。

## 1. 服务器基线

最低建议：4 核 / 8 GB / 40 GB 根盘；学校规模更大时按 8 核 / 16 GB 准备。

```bash
cat /etc/os-release          # 应为 Ubuntu 22.04
nproc && free -h && df -h /
docker version
docker compose version
```

安装 Docker（国内服务器用阿里云源；已有 Docker 可跳过）：

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://mirrors.aliyun.com/docker-ce/linux/ubuntu/gpg \
  | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
https://mirrors.aliyun.com/docker-ce/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
sudo systemctl enable --now docker
```

Docker 拉不动镜像时，在 `/etc/docker/daemon.json` 配镜像站；日志建议限制大小：

```json
{
  "registry-mirrors": ["https://docker.m.daocloud.io", "https://docker.1panel.live"],
  "log-driver": "json-file",
  "log-opts": {"max-size": "50m", "max-file": "3"}
}
```

```bash
sudo systemctl restart docker
docker run --rm hello-world
```

## 2. 目录与代码

```bash
sudo mkdir -p /opt/liankao /srv/liankao/{data,static,uploads,logs/backend,backup}
sudo chown -R 1000:1000 /srv/liankao

# 有网：git clone；无网：解压 source.tar.gz
cd /opt
sudo git clone --depth 1 --branch <release-branch> <repo-url> liankao
# 或：sudo tar -xzf /srv/liankao/backup/<tag>/source.tar.gz -C /opt
cd /opt/liankao
git rev-parse --short HEAD
```

把 `deploy/.env.production`、`deploy/site.profile` 放到 `deploy/` 下；这两个文件**不进 Git**。

## 3. 载入镜像

有离线包时：

```bash
cd /opt/liankao/deploy/images/bundle-<tag>
sha256sum -c images.tar.sha256
sudo bash load.sh
docker image ls | grep liankao
```

应看到：

| 镜像 | 典型大小 |
|---|---:|
| `liankao-web:<tag>` | 55 MB |
| `liankao-backend-core:<tag>` | 1.5 GB |
| `liankao-backend-full:<tag>` | 2.6 GB |
| `liankao-parser:<tag>` | 3.9 GB |
| `liankao-vault-sync:<tag>` | 108 MB |

没有离线包时用 `deploy/scripts/build-offline-bundle.sh` 现场构建；parser 可选，不装 parser 时 OCR 导入不可用，但题库/考试/新闻不受影响。

## 4. 数据落盘

### 4.1 数据库

优先用备份包里的 `db.sqlite`（由 `sqlite3.backup()` 生成，R10）：

```bash
sudo install -o 1000 -g 1000 -m 644 \
  /srv/liankao/backup/<tag>/db.sqlite /srv/liankao/data/question_bank.db
sudo rm -f /srv/liankao/data/question_bank.db-wal /srv/liankao/data/question_bank.db-shm
```

**必须删旧 `-wal/-shm`**：换库时残留旧 WAL 会把新库回放坏（2026-12-10 已发生过一次）。

### 4.2 题图与上传

```bash
# data.tar.zst 是 zstd 压缩的 tar，不能用 tar -xzf（-z 是 gzip）
sudo zstd -dc /srv/liankao/backup/<tag>/data.tar.zst | sudo tar --owner=1000 --group=1000 -xf - \
  -C /srv/liankao
# 如果没有合并包，分别解压：
# sudo tar --owner=1000 --group=1000 -xzf static.tar.gz -C /srv/liankao/static
# sudo tar --owner=1000 --group=1000 -xzf uploads.tar.gz -C /srv/liankao/uploads
```

题图是硬要求：`/srv/liankao/static/questions/` 不能为空（R7）。

### 4.3 parser 模型（可选）

```bash
docker volume create liankao_parser_cache
docker run --rm -v liankao_parser_cache:/cache -v /srv/liankao/models.tar:/m.tar:ro \
  alpine sh -c 'tar -xf /m.tar -C /cache/models && chown -R 10001:10001 /cache'
```

## 5. 预检与启动

```bash
cd /opt/liankao
sudo bash deploy/preflight.sh                 # 本地开发用 .env.development
sudo APP_ENV_FILE=/opt/liankao/deploy/.env.production \
  SITE_PROFILE=/opt/liankao/deploy/site.profile REQUIRE_SITE_PROFILE=1 \
  bash deploy/preflight.sh
```

全绿后启动：

```bash
cd /opt/liankao/deploy
sudo docker compose --env-file .env.production up -d
sudo docker compose --env-file .env.production ps
```

冷启动参考：backend 约 40–55 秒，parser 约 35 秒；`healthy` 前不要切流量。

## 6. 冒烟

```bash
cd /opt/liankao
SMOKE_BASE_URL=http://127.0.0.1:8080 \
SMOKE_USERNAME=<学生账号> SMOKE_PASSWORD=<密码> \
bash deploy/tests/smoke.sh
```

必须通过：

| 检查 | 期望 |
|---|---|
| `/` | 200，返回 SPA HTML |
| `/health`、`/healthz` | 200 |
| `/api/questions/?page=1&page_size=1` | 200，total > 0 |
| 学生登录 | 200，token 非空 |
| 登录后只读链路 | 题库/考试列表/练习统计 200（`probe.py`） |

人工抽检（不写库）：打开一张题图应为 200 且 `Content-Type: image/*`；用测试账号点一次“开始考试”，确认能进答题页即可，**不要交卷**，避免污染正式成绩。

## 7. 割接窗口

先跑只读门禁：

```bash
cd /opt/liankao
sudo bash deploy/scripts/cutover.sh --env-file deploy/.env.production
```

只有输出 `FAILED=0` 才进入窗口：

1. 通知停写，记录旧入口、旧库路径、当前 `IMAGE_TAG`；
2. `bash deploy/backup.sh --label pre-cutover --assets`（数据库走 `sqlite3.backup()`）；
3. `docker compose --env-file .env.production up -d`；
4. 等四服务 `healthy`，跑第 6 节冒烟；
5. 切换 DNS/负载均衡到新入口，**保留旧入口 30 天**；
6. 观察 30 分钟：`/health`、5xx、容器重启次数、磁盘；
7. 无异常后关闭旧系统写入口，旧库只读保留。

**脚本不会自动改 DNS**。DNS TTL 建议提前降到 60 秒。

## 8. 回滚

### 8.1 切回旧入口（最快）

DNS/负载均衡切回旧系统；旧库和旧镜像在观察期内不要删。

### 8.2 新系统内回滚数据库

```bash
cd /opt/liankao
sudo bash deploy/restore.sh --latest --dry-run
sudo bash deploy/restore.sh --latest --yes
```

`restore.sh` 会先停 backend、校验备份、覆盖主库、删 `-wal/-shm`、重启并烟测。

### 8.3 回滚镜像

```bash
cd /opt/liankao/deploy
sudo IMAGE_TAG=<old-tag> docker compose --env-file .env.production up -d
```

## 9. RTO / RPO 口径

| 指标 | 实测/口径 | 证据 |
|---|---|---|
| 冷启动到 healthy | 54 秒（同机隔离恢复） | P6 报告 |
| 数据库备份 RPO | 每次 `backup.sh` 为一个恢复点；建议每日 + 割接前 | `deploy/backup.sh` |
| 单库恢复 | 约 1–3 分钟（600 MB 库 + 校验 + 重启） | `restore.sh` |
| 整机重装 | 约 5–15 分钟（不含数据复制） | P6 估算 |
| 数据复制 | 3.5 GB static ≈ 4 分钟（13–15 MB/s scp） | 2026-12-12 实测 |

真正“全新 OS”的 RTO 需要第二台空机复测；同机隔离恢复不能替代该结论。

## 10. 割接后 24 小时检查

- [ ] 四容器 `healthy`，无反复重启
- [ ] `/health` 200，首页/题图/登录正常
- [ ] `docker stats` 内存未持续逼近上限
- [ ] 根分区可用 > 10 GB
- [ ] 备份任务成功，`latest.json` 时间正确
- [ ] 旧入口仍可回切，旧库未删
- [ ] 记录实际 RTO、DNS 生效时间、异常与处理

## 11. 常见故障

| 现象 | 先查 | 处理 |
|---|---|---|
| backend 启动即退出 | `docker compose logs backend` | 多数是 env 缺键、`DATA_ROOT` 权限、旧 WAL |
| 登录 500 / malformed schema | 主库旁是否有旧 `-wal/-shm` | 停 backend，删 WAL/SHM，重新解压备份 |
| 题图全裂 | `/srv/liankao/static/questions` | 重新解压 static；检查 nginx `/static/` |
| OCR 不可用 | parser 是否 healthy、模型卷 | 启 `--profile ocr`；检查 `liankao_parser_cache` |
| 磁盘满 | `docker system df`、`/srv/liankao/backup` | 清构建缓存；保留至少一份完整备份 |
| 拉镜像超时 | `/etc/docker/daemon.json` | 配镜像站或改用离线包 |
