# 容器化 P3B：联邦 Vault 与徽章包验收报告

- 状态：**本地实现完成，未部署生产**
- 日期：2026-12-11
- 分支：`feat/containerization-v3-p2`
- 基线提交：`5cdb6118 feat(deploy): P3A 四库挂载与只读对账`
- 对应计划：`docs/superpowers/plans/容器化P3B_联邦Vault与衍生软件_实施计划_v1.md`
- 成员手册：`docs/ops/联邦Vault成员规则说明书_v1.md`

## 1. 本期做了什么

P3B 把“七个知识库”做成**可同步、可校验、可回滚、可在管理端查看**的联邦内容层，
并给徽章生成器留出独立的徽章包契约。核心题库接口不依赖这两条链路，同步失败只影响
管理端知识库中心，不影响登录、题库、考试。

七个模块（唯一命名源 `deploy/vault/modules.yaml`）：

| id | 中文名 | GitHub 仓库 | 内容结构 |
|---|---|---|---|
| `daily` | 每日资讯 | `linxitie/liankao-vault-daily` | `vault/quote|news|job`，frontmatter `kind` 区分 |
| `xiaozhi` | 联考小智知识库 | `linxitie/liankao-vault-xiaozhi` | `vault/` |
| `weekly` | 周任务知识库 | `linxitie/liankao-vault-weekly` | `vault/` |
| `lecturer` | AI讲师知识库 | `linxitie/liankao-vault-lecturer` | `vault/` |
| `security` | AI自动化网络安全保障 | `linxitie/liankao-vault-security` | `vault/` |
| `moderation` | 舆情审核 | `linxitie/liankao-vault-moderation` | `vault/` |
| `knowledge` | 考点知识 | `linxitie/liankao-vault-knowledge` | `vault/` |

`daily` 是一个仓库、三棵子树，**不再拆三个仓库**；发布/回滚按整仓，v1 不做单类回滚。

## 2. 交付物

### 2.1 同步器（标准库 + PyYAML）

| 文件 | 作用 |
|---|---|
| `deploy/vault/registry.py` | 读 `modules.yaml`，校验模块 id/目录/必填字段 |
| `deploy/vault/manifest.py` | `vault.source.yaml` 解析、主机白名单、路径越界校验 |
| `deploy/vault/validate.py` | 文件数/体积/扩展名/删除比例/frontmatter/重复 id 校验 |
| `deploy/vault/sync.py` | 六步同步：fetch → 校验 → staging → 原子切 current → 审计 → 回滚 |
| `deploy/vault/server.py` | 内网 8090 控制面：`/health`、`/status`、`/sync`、`/approve`、`/rollback` |
| `deploy/vault/Dockerfile` | `python:3.13-alpine` + git + PyYAML，非 root uid 1000 |
| `deploy/vault-sources.yaml` | 七个仓库的拉取清单（占位仓库需成员建好后填真实地址） |
| `deploy/vault-sources.example.yaml` | 给成员/新环境看的清单样例 |

同步目录固定为：

```
/srv/liankao/vaults/<module>/
  current/        # 当前发布，容器只读挂载
  last-good/      # 上一次成功版本
  releases/<sha>/ # 历史版本
  staging/<sha>/  # 待审批（manual_approve）
  state.json      # 当前 commit / 结果 / 时间
  audit.jsonl     # 每次同步/审批/回滚一行
```

### 2.2 后端接口

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/badge-packs` | 登录 | 已发布徽章包列表 |
| GET | `/api/badge-packs/assets/{pack}/{version}/{path}` | 公开 | 图片，缓存 1 天 |
| GET | `/api/admin/badge-packs` | admin | 全部包（含下架） |
| POST | `/api/admin/badge-packs/import` | admin | 导入 zip（`pack.json` + `assets/`） |
| POST | `/api/admin/badge-packs/{pack}/{version}/revoke` | admin | 下架版本 |
| GET | `/api/admin/vault/modules` | admin | 七模块状态、commit、审计 |
| GET | `/api/admin/vault/{module}/documents` | admin | 已发布笔记列表，支持 `kind/status/q` |
| GET | `/api/admin/vault/{module}/documents/detail` | admin | 单篇正文，路径越界拒绝 |
| POST | `/api/admin/vault/{module}/sync` | admin | 触发单模块同步 |
| POST | `/api/admin/vault/{module}/approve` | admin | 审批 `manual_approve` 暂存版本 |
| POST | `/api/admin/vault/{module}/rollback` | admin | 回滚到 sha 或 last-good |

后端只读挂载 `/app/vaults`，不装 git、不持有 token；真正的拉取在 `vault-sync` sidecar。

### 2.3 徽章包契约（`badge-pack-v1`）

生成器在成员本地，产物是一个 zip：

```
pack.json
assets/*.png|webp
```

`pack.json` 必填：`schema_version=1`、`pack_id`、`version`（`1.0.0`）、`name`、`owner`、
`published_at`、`badges[]`；每个 badge 必填 `badge_key`、`name`、`tier`
（`bronze|silver|gold|platinum|diamond`）、`image`（必须在 `assets/` 下）。

导入后写 `badge_pack` 表，状态 `published`；`GET /api/achievements` 先按
`badge_key == achievement.condition_code` 合并已发布徽章包，写入响应与
`style_params.image_url/badge_pack`；没有命中时前端继续用 CSS/emoji，旧数据不破坏。

### 2.4 管理端页面

- 路由 `/admin/knowledge`，仅 `admin` 可见，导航“知识库中心 🧠”。
- `src/views/admin/knowledge_center.vue`：
  - “联邦知识库”页签：七模块卡片、daily 的 `kind` 筛选、文档列表/详情、同步、回滚；
  - “徽章包”页签：zip 导入、版本列表、下架；
  - 有空态、加载态、错误态；不引入新依赖。

### 2.5 编排与配置

- `deploy/docker-compose.yml`：新增 `vault-sync` 服务；sidecar 与 backend **bind 同一个宿主 `${VAULT_ROOT}`**（sidecar 读写 `/vaults`，backend 只读 `/app/vaults`），不再使用独立命名卷，避免“sidecar 写卷、backend 看宿主”两套存储。
- `vault-sync`：`read_only`、`cap_drop: ALL`、1C/512M、只在 `app` 内网，额外挂 `egress` 出网；uid/gid 与 `${APP_UID:-1000}` 对齐，宿主 token 600 可读。
- `deploy/lib/config_check.py`：新增 `VAULT_ROOT`、`VAULT_SECRETS_ROOT`、`VAULT_SYNC_URL`、
  `VAULT_SYNC_INTERVAL_SECONDS` 四个可校验键。
- `deploy/preflight.sh`：配置了 `VAULT_ROOT` 时硬检查目录存在，未配置时告警；token 缺失只告警（公开仓可不需要）。
- `.github/workflows/container-ci.yml`：新增 `deploy.tests` 单测、`vault-sync` 镜像构建矩阵。
- `vault-sync` 主机白名单支持 `VAULT_SYNC_ALLOWED_HOSTS`（默认 `github.com`，可加 `gitee.com`），不再写死 GitHub；新增 `test_source_host_allowlist` 覆盖。

## 3. 验证证据（本地实测）

| 项 | 命令 | 结果 |
|---|---|---|
| 同步器/徽章服务单测 | `python -m unittest deploy.tests.test_vault_sync deploy.tests.test_badge_packs` | **18 OK** |
| 徽章包 API + Vault 只读 API | `pytest backend/tests/test_badge_pack_api.py` | **5 passed** |
| 徽章包服务单测 | `pytest backend/tests/test_badge_pack_service.py` | **3 passed** |
| 路由角色门禁 | `pytest backend/tests/test_route_roles.py` | **6 passed** |
| 后端导入 | `python -c "import app.main"` | 成功，`725` 条路由 |
| 徽章表建表 | 临时 SQLite `Base.metadata.create_all` | `badge_pack` 12 列齐全 |
| 前端类型 | `npx vue-tsc --noEmit` | exit 0 |
| 前端生产构建 | `npm run build:prod` | exit 0，25.88s |
| 脚本语法 | `py_compile`、`bash -n` | 通过 |
| Compose 展开 | `docker compose --env-file deploy/.env.development config --quiet` | 通过 |
| sidecar 控制面 | 本机 `python -m deploy.vault.server` + `/health`、`/status` | `/health` 200；`/status` 返回 7 个模块 |
| sidecar 挂载 | `docker compose ... config --format json` | backend `VAULT_ROOT -> /app/vaults` 只读；sidecar 同一宿主路径 `-> /vaults` 读写 |
| Vault 手动入口 | `VAULT_ROOT=... bash deploy/ops.sh vault status` | 返回七个模块 JSON（空目录时 state 为空） |
| CI YAML | PyYAML 解析 | jobs=`test/build/build-parser/publish`，矩阵含 `vault-sync` |

说明：本地 Docker daemon 本次未启动，**未实测 sidecar 镜像构建**；镜像构建由 CI 矩阵覆盖。

## 4. 未完成 / 需要人工做的事

P3B 的“代码与契约”已完成，但“真实七仓同步”需要用户侧提供仓库与 token：

1. 在 `linxitie` 账号下建 7 个仓库（可先私有空仓），把地址填进
   `deploy/vault-sources.yaml`；成员按 `docs/ops/联邦Vault成员规则说明书_v1.md` 推内容。
2. 生成只读 fine-grained token（只给这 7 个仓库 `Contents: Read`），放到
   服务器 `/srv/liankao/secrets/vault-<module>.token`，权限 `600`、属主 `1000:1000`。
3. 服务器 `.env.production` 增加（值由用户填写）：
   ```dotenv
   VAULT_ROOT=/srv/liankao/vaults
   VAULT_SECRETS_ROOT=/srv/liankao/secrets
   VAULT_SYNC_URL=http://vault-sync:8090
   VAULT_SYNC_INTERVAL_SECONDS=900
   # 可选：VAULT_SYNC_ALLOWED_HOSTS=github.com,gitee.com
   ```
4. `docker compose ... up -d --build` 后访问 `/admin/knowledge` 触发一次同步。
5. 真实 GitHub 拉取、七仓首次发布、成员 PR 流程、断网机离线包**尚未端到端验证**。
6. 浏览器 UI E2E 未跑（本地无稳定浏览器驱动）；页面已通过类型检查与构建。
7. 业务消费边界：现有金句/新闻/招考 API 仍读写 `/app/uploads/vault/*`；P3B 同步下来的
   daily 内容在 `/admin/knowledge` 只读浏览，不自动改写现有业务库或导出目录，避免 Git
   发布与业务写入互相覆盖；业务侧切换到发布目录属于后续阶段。

## 5. 回滚

- 内容回滚：管理端选版本，或 `POST /api/admin/vault/{module}/rollback?sha=<sha>`；
  留空回 `last-good`。
- 代码回滚：`git revert` 本次提交；`vault-sync` 停止不影响 web/backend/parser。
- 徽章包回滚：`POST /api/admin/badge-packs/{pack}/{version}/revoke`，成就自动回退 CSS 徽章。
- 数据回滚：不涉及主库结构变更；`badge_pack` 为新表，删表不影响既有业务。

## 6. 风险与边界

| 风险 | 处理 |
|---|---|
| 成员仓库不可达/GitHub 被墙 | 同步失败只记 `state.json`/`audit.jsonl`，题库核心不受影响；可走离线 bundle |
| token 泄漏 | token 只读、只挂 `vault-sync`，不注入 backend；`/srv/liankao/secrets` 600 |
| 恶意路径/超大文件 | 路径越界拒绝、200MB/20MB/1000 文件上限、删除比例阈值 |
| 七仓命名不一致 | `modules.yaml` 是唯一命名源，成员手册与后端都从它派生 |
| daily 单类回滚 | v1 明确不支持，按整仓回滚；需要时再拆 |

## 7. G-P3B 结论

- 代码与本地测试：**通过**。
- 真实七仓同步与生产部署：**待用户提供仓库/token 后执行**。
- 因此本期结论为：**P3B 实现完成，生产验收未闭环**。不得把“17+4+6 测试通过”当成
  “七仓已联通”。
