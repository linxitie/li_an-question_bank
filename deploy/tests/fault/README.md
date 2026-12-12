# P4 编排联调与故障降级

本目录是 P4 的“可重复故障演练”工具，不是业务代码。目标：证明容器编排在单点故障下仍能保持核心链路可用，并且任何故障都能自动恢复。

## 1. 前置条件

- Docker Engine + Compose 插件已安装；`docker compose version` 可用。
- 已在仓库根准备 `deploy/.env.production`（或 `deploy/.env.development`），且通过 `bash deploy/preflight.sh`。
- 已至少成功执行过一次：

  ```bash
  docker compose --project-directory . -f deploy/docker-compose.yml \
    --env-file deploy/.env.production up -d
  ```

- 需要一个学生账号和一个管理员账号。账号密码只通过环境变量传入，不写进本目录任何文件：

  ```bash
  export FAULT_USERNAME='...'
  export FAULT_PASSWORD='...'
  export FAULT_ADMIN_USERNAME='...'
  export FAULT_ADMIN_PASSWORD='...'
  ```

## 2. 两种模式

```bash
# 快速模式：F1/F2/F3/F7/F8/F9/F10，约 3-5 分钟
bash deploy/tests/fault/run.sh smoke

# 全量模式：再跑 F4 停 parser、F5 停 vault-sync、F6 断 backend egress
bash deploy/tests/fault/run.sh full
```

证据目录：`deploy/runtime/fault/<YYYYmmdd_HHMMSS>/`

| 文件 | 内容 |
|---|---|
| `summary.txt` | 逐项 PASS/FAIL 与最终计数 |
| `probe-F*.json` | 每个故障点的结构化探针结果 |
| `probe-F*.err` | 探针 stderr |
| `*.log` | compose 启停/重启/断网日志 |

## 3. 故障矩阵

| 编号 | 注入 | 期望 | 脚本 |
|---|---|---|---|
| F1 | 检查宿主端口 | 只有 8080；8000 不监听、不发布 | `run.sh` |
| F2 | 直连 `127.0.0.1:8000` | 连接失败/非 200 | `run.sh` |
| F3 | 四服务健康 | web/backend/vault-sync/parser healthy；核心 API 200 | `run.sh` |
| F4 | 停 parser | 核心 API 仍 200；`/api/questions/import/mineru-health` 返回 `available=false` | `run.sh full` |
| F5 | 停 vault-sync | 核心 API、`/api/admin/vault/modules` 仍 200；手动同步明确失败 | `run.sh full` |
| F6 | 断 backend egress | 核心 API 仍 200；外采/LLM 失败不拖垮服务 | `run.sh full` |
| F7 | LLM 不可用 | `/api/llm/chat` 返回 502/503/504 或结构化降级，不 500 | `run.sh` |
| F8 | 重启 backend | 启动后 healthy；重启前后核心表计数一致 | `run.sh` |
| F9 | 重启 web | 首页 200；反代恢复 | `run.sh` |
| F10 | 日志轮转 | `json-file` + `max-size/max-file` | `run.sh` |
| F11 | 磁盘满 | 仅 loop 文件系统演练；默认不执行 | `disk_full.sh` |

## 4. 自动恢复承诺

`run.sh` 的 `trap` 会在正常结束、失败、Ctrl-C、`TERM` 时执行：

- 若 parser 被停：`compose --profile ocr start parser` 并等 healthy；
- 若 vault-sync 被停：`compose start vault-sync` 并等 healthy；
- 若 backend 被断 egress：`docker network connect <project>_egress <backend>`；
- 不执行 `down -v`，不删卷，不写业务表。

如果脚本被 `kill -9`，trap 不会执行；此时按 `summary.txt` 最后一行手工恢复：

```bash
docker compose --project-directory . -f deploy/docker-compose.yml \
  --env-file deploy/.env.production up -d web backend vault-sync
docker compose --project-directory . -f deploy/docker-compose.yml \
  --env-file deploy/.env.production --profile ocr up -d parser
```

## 5. F11 磁盘满：先方案，后执行

当前 ECS 只有一块 40GB 系统盘，`/srv/liankao` 上同时放着 SQLite、题图、上传和日志。**禁止直接 `dd` 填满 `/srv/liankao`**：SQLite WAL 写失败可能导致主库不可用，题图/日志也会被破坏。

安全方案分两层：

1. **本脚本的 loop 层**（可执行，但仍默认拒绝）：
   - 在 `/srv/liankao/fault-disk` 建 96MB 镜像文件；
   - `losetup` + `mkfs.ext4` + `mount` 到临时目录；
   - 只填满这个临时文件系统，验证 `ENOSPC`；
   - 卸载、删 loop、删镜像，业务盘不变。
2. **应用层**（本次不在 staging 执行）：
   - 单独起一套临时 compose，`UPLOAD_ROOT` 指向 loop 挂载点；
   - 用测试库/测试题图，跑上传与 OCR；
   - 验证 backend 返回可读错误、不崩溃、恢复空间后自愈；
   - 需要先做完整 `backup.sh --assets`，并选择维护窗口。

执行第 1 层前必须同时满足：

- P4 的 F1–F10 已全部通过；
- 当天已有完整备份并校验 sha256；
- 用户明确说“可以执行 F11”；
- 命令显式带 `ALLOW_DESTRUCTIVE=1`。

```bash
sudo ALLOW_DESTRUCTIVE=1 FAULT_DISK_ROOT=/srv/liankao/fault-disk \
  bash deploy/tests/fault/disk_full.sh
```

## 6. 当前边界

- 本环境没有 Redis，P4 不测“停 Redis”；等 Redis 真正进入 compose 后再补。
- parser 停止只影响 OCR/文档解析；题库浏览、开考、交卷不依赖 parser。
- vault-sync 停止只影响定时拉取；管理端读的是本地 `state.json` 与已发布目录。
- LLM 未配置时 F7 会看到 503，这是预期降级，不是失败。
- 本脚本不替代业务 E2E；它只证明编排层的健康、隔离、恢复与数据不丢。
