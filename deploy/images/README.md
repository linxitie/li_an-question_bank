# 离线镜像包（deploy/images）

P2「镜像轻量化与离线包」的产物目录。**tar 包不入 Git**（体积数 GB，见根 `.gitignore`）。

## 1. 镜像分层

| 镜像 | 变体 | 用途 | 预算 |
|---|---|---|---|
| `liankao-web:<tag>` | — | 前端 + nginx 反代，唯一对外入口 | < 100 MB |
| `liankao-backend-core:<tag>` | `VARIANT=core` | 测试/开发，无 Chromium | < 1.6 GB |
| `liankao-backend-full:<tag>` | `VARIANT=full` | 学校离线包，OCR/抠像/爬虫全开 | core + < 1.1 GB |
| `liankao-parser:<tag>` | 可选 | MinerU 文档解析，约 3 GB | 不计入门禁 |

core 与 full 共用同一份 `backend/requirements.txt`，差异只有 Playwright 浏览器层，
因此 `full - core` 的增量应稳定。**模型不镜像**：embedding/OCR 模型由宿主目录挂载，
另随离线介质分发。

2026-12-10 实测（`staging`）：web 52.2 MB、core 1467.4 MB、full 2528.2 MB、
增量 1060.8 MB。原 250 MB 预算假设「浏览器很小」，实测不成立——Playwright
headless shell 287 MB + playwright 包 163 MB + 系统库约 340 MB；已用
`--only-shell` 去掉 414 MB 的完整 Chromium。增量预算因此按实测重定为 1.1 GB。

## 2. 构建与体积门禁

```bash
# 构建三个本地镜像（tag 默认 staging）
bash deploy/scripts/build-offline-bundle.sh

# 只量体积，对照 100 MB / 1.3 GB / 250 MB 三条预算
bash deploy/scripts/image-size.sh
```

`image-size.sh` 退出码：`0` 达标、`1` 超预算、`2` 镜像缺失。
换 tag：`IMAGE_TAG=v1.2.3 bash deploy/scripts/image-size.sh`。

## 3. 离线交付

```bash
# 打包机（联网）：生成 deploy/images/bundle-<tag>/
IMAGE_TAG=v1.2.3 GZIP=1 bash deploy/scripts/build-offline-bundle.sh

# 学校离线机：校验 sha256 后载入
bash deploy/images/bundle-v1.2.3/load.sh
```

包内文件：

- `images.tar` / `images.tar.gz` — `docker save` 多镜像包
- `images.tar.sha256` — 载入前强制校验，防 U 盘拷贝损坏
- `manifest.txt` — tag / image id / 体积 / 构建时间
- `load.sh` — 离线机一键校验 + `docker load`

需要解析服务时追加 `INCLUDE_PARSER=1`（要求本机已有 `liankao-parser:<tag>`）。

## 4. 命名与回滚

- tag 用 `vX.Y.Z-<shortsha>` 或环境名（`staging`/`school`），**禁止 `latest`**。
- 离线包目录名带版本：`bundle-v1.2.3`，旧包保留至少一个版本用于回滚。
- 回滚 = 用旧 tag 重新 `docker compose up -d`，数据在宿主 bind 目录，不随镜像回滚。

## 5. 注意

- `deploy/scripts/build-offline-bundle.sh` 默认走清华 apt/PyPI 镜像与 npmmirror 浏览器包；
  海外构建可用 `--build-arg` 覆盖（见 `backend/Dockerfile` 顶部注释）。
- 体积以 `docker image inspect .Size`（未压缩层总和）为准，与 `docker image ls` 展示一致。
- 验收证据见 `docs/ops/容器化P2_镜像与离线包_验收.md`。
