# 配置键说明（keys.md）

> 本文件只列**键名与用途**，不保存任何真实值。
> 真实值只写在 `deploy/.env.school`（不入库），模板见 `deploy/.env.school.example`。
> 完整键目录可用 `bash deploy/ops.sh config keys` 查看。

## 1. 放置位置

| 文件 | 作用 | 是否入库 |
|---|---|---|
| `deploy/.env.school.example` | 学校配置模板（占位符） | 是 |
| `deploy/.env.school` | 学校真实配置（含密钥） | **否**（.gitignore） |
| `deploy/.env.development` | 本机开发配置 | 否 |
| `deploy/site.profile` | 现场画像与资源约束 | 否（由 example 复制） |

## 2. 必填键（缺失即预检失败）

| 键 | 说明 |
|---|---|
| `COMPOSE_PROJECT_NAME` | 容器/网络前缀 |
| `IMAGE_TAG` | 版本号，禁止 `latest` |
| `DATA_ROOT` | SQLite 与 foundation 根目录 |
| `STATIC_ROOT` | 题图等静态资源根 |
| `UPLOAD_ROOT` | 上传文件根 |
| `LOG_ROOT` | 日志根 |
| `JWT_SECRET_KEY` | JWT 签名密钥，≥32 字符 |
| `DB_TYPE` | 固定 `sqlite` |
| `SQLITE_PATH` | 容器内主库路径 |
| `WEB_CONCURRENCY` | 固定 `1` |

## 3. 密钥键（只由用户本人填写，AI 不经手）

| 键 | 用途 | 未配置时的影响 |
|---|---|---|
| `JWT_SECRET_KEY` | 登录令牌 | 无法启动（必填） |
| `LLM_API_KEY` | 大模型问答/学习计划 | AI 功能不可用，其余功能正常 |
| `EMBEDDING_API_KEY` | 向量投影 | 向量检索保持关闭 |
| `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY` | 对象存储 | 仅在使用 MinIO 时必填 |
| `GRAPH_NEO4J_PASSWORD` | 图数据库 | 仅 `GRAPH_BACKEND=neo4j` 时必填 |
| `VECTOR_MILVUS_TOKEN` | 向量库 | 仅 `VECTOR_BACKEND=milvus` 时必填 |
| `REDIS_PASSWORD` | 登录二维码/WS 中继 | 仅启用 Redis 时必填 |
| `NOTIFY_SMS_WEBHOOK_TOKEN` | 短信网关 | 短信提醒关闭时可不填 |
| `DB_PASSWORD` | MySQL 出口（预留） | 当前 SQLite 不用 |

## 4. 路径键

- 宿主侧：`DATA_ROOT` / `STATIC_ROOT` / `UPLOAD_ROOT` / `LOG_ROOT` / `VAULT_ROOT`
- 容器内：`SQLITE_PATH` / `APP_ENV_FILE` / `MATERIAL_FILES_DIR`
- 知识库：`VAULT_PATH_QUOTE` / `VAULT_PATH_NEWS` / `VAULT_PATH_JOB` / `MODERATION_VAULT_DIR`

路径必须是**绝对路径**，且不得位于 NFS/SMB 挂载点（SQLite WAL 会损坏）。

## 5. 功能开关（默认值即安全值）

| 键 | 默认 | 说明 |
|---|---|---|
| `DEBUG` | `false` | 生产必须 false |
| `BACKEND_VARIANT` | `full` | `core`=测试/开发（无 Chromium）；`full`=学校包（OCR/爬虫全开） |
| `FOUNDATION_ENABLED` | `true` | 一致性内核；false 可一键回滚 |
| `MEDIA_STORE_ENABLED` | `true` | 媒体资产；false 回退旧 uploads |
| `OBJECT_STORE_BACKEND` | `local` | local/minio |
| `GRAPH_BACKEND` | `local` | local/neo4j |
| `VECTOR_BACKEND` | `off` | off/local/milvus |
| `WS_RELAY` | 空 | 空=单进程；redis=跨 worker |
| `MODERATION_VAULT_WRITE` | `false` | 知识运营只读 |
| `CONTENT_GUARD_AUTO_IMPORT` | `false` | 审核库自动导入 |
| `MINERU_ENABLED` | `true` | 扫描件 OCR |
| `PARSER_URL` | 空 | 空=本地子进程；`http://parser:8080`=sidecar |

## 6. 校验与查看

```bash
bash deploy/ops.sh config check deploy/.env.school --strict
bash deploy/ops.sh config check deploy/.env.school --strict --profile deploy/site.profile
bash deploy/ops.sh config keys
```

校验器只输出键名与通过/失败，**不回显任何值**。
