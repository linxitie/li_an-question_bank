# 容器化 P3A：四库挂载与只读对账（验收报告）

> 版本：v1.0（2026-12-10）
> 阶段：P3A（P3B 联邦 Vault 同步不在本阶段）
> 服务器：阿里云 ECS `121.41.202.52`，`/opt/liankao`，HEAD `7726f01`
> 结论：**WARN（可上线，2 项既有数据漂移待处理）**

---

## 1. 范围与边界

P3 在设计文档中同时包含“四库治理”和“联邦知识库”两件事。本阶段拆分为：

| 子阶段 | 内容 | 状态 |
|---|---|---|
| **P3A（本报告）** | 四库（SQLite / 静态图 / 文档 / 图与向量）挂载确认、只读对账、运维入口 | ✅ 完成 |
| P3B（后续） | Vault 联邦同步、成员仓库、暂存/原子发布/审计/回滚 | ⏳ 未开始 |

P3A 不修改任何业务数据，不做 schema 迁移，不删除“孤儿”对象；只读检查并在超阈值时返回非零退出码。

---

## 2. 改动清单

| 文件 | 性质 | 说明 |
|---|---|---|
| `deploy/scripts/library_reconcile.py` | 新增 | 只读对账器，stdlib，无第三方依赖 |
| `deploy/tests/test_library_reconcile.py` | 新增 | 6 个离线用例，覆盖 PASS/WARN/FAIL 分支 |
| `deploy/ops.sh` | 修改 | 新增 `check libraries [env] [--strict]` 子命令与 usage |

未改 `backend/`、`src/`、`.vtj/`、`backend/app/static/`、数据库。

---

## 3. 四库挂载矩阵

`deploy/docker-compose.yml` 已把四库全部落到宿主 `/srv/liankao`：

| 逻辑库 | 容器路径 | 宿主路径 | 挂载方式 |
|---|---|---|---|
| SQLite 主库 | `/app/data/question_bank.db` | `/srv/liankao/data/question_bank.db` | `DATA_ROOT → /app/data` |
| 静态题图 | `/app/app/static/questions/...` | `/srv/liankao/static/questions/...` | `STATIC_ROOT → /app/app/static` |
| 上传/媒体 | `/app/uploads/media/...` | `/srv/liankao/uploads/media/...` | `UPLOAD_ROOT → /app/uploads` |
| 文档 | `/app/data/foundation/docs/` | `/srv/liankao/data/foundation/docs/` | 随 `DATA_ROOT` |
| 图投影 | `/app/data/foundation/graph/` | `/srv/liankao/data/foundation/graph/` | 随 `DATA_ROOT` |
| 向量投影 | `/app/data/foundation/vectors/` | `/srv/liankao/data/foundation/vectors/` | 随 `DATA_ROOT` |

结论：四库没有“容器内 ephemeral 路径”，容器重建不丢数据；`question_bank.db` 与 WAL/SHM 同目录，满足 SQLite 一致性前提。

---

## 4. 对账项与判定

| 检查 | 数据源 | PASS/WARN/FAIL 口径 |
|---|---|---|
| `database` | `question_bank.db` | `PRAGMA integrity_check=ok`；关键表可查；WAL 仅报告 |
| `media` | `media_assets` ↔ `uploads/media` | 缺失率 >0.5% WARN、>5% FAIL；大小不一致、孤儿对象计数 |
| `static_images` | `question_image` ↔ `static/questions` | 同上；兼容无 `status` 列的旧库 |
| `documents` | `foundation/docs` | 文件数/字节数/回填源文件存在性 |
| `graph` | `foundation/graph/*.json` | 悬空边 >0 WARN |
| `vectors` | `foundation/vectors/*` | `.ids` 与 `.npy` 配对；集合可读 |
| `events` | `event_outbox` / 投影游标 | dead/failed >0 WARN；投影滞后 >300s WARN |

阈值（脚本顶部常量）：

```python
MISSING_RATIO_WARN = 0.005
MISSING_RATIO_FAIL = 0.05
ORPHAN_RATIO_WARN = 0.05
OUTBOX_LAG_WARN_SECONDS = 900
PROJECTION_LAG_WARN_SECONDS = 300
```

---

## 5. 实测证据

### 5.1 本地全量数据（`F:\砺安题库\backend\data`）

| 检查 | 结果 |
|---|---|
| database | PASS：4427 题 / 26 用户 / 52 卷 / 4 记录 / 1159 考点 / 331 题图行 / 937 媒体行 |
| media | PASS：active=896，missing=0，orphans=2/898（0.22%） |
| static_images | **WARN**：331 行缺 13（3.93%） |
| documents | PASS：5419 文件 / 77,278,334 B |
| graph | PASS：4756 节点 / 6115 边 / 悬空 0 |
| vectors | PASS：1 集合（`text_questions.ids` 3528） |
| events | **WARN**：dead=6 / dispatched=1216，投影滞后 0s |

### 5.2 服务器（`/srv/liankao`）

| 检查 | 结果 |
|---|---|
| database | PASS：integrity=ok，4427 题 / 26 用户，WAL 11,461,872 B |
| media | PASS：active=900，missing=0，orphans=2/902 |
| static_images | **WARN**：331 行缺 13（3.93%） |
| documents | PASS：5422 文件 / 79,825,860 B |
| graph | PASS：4756 节点 / 6115 边 / 悬空 0 |
| vectors | PASS：1 集合 |
| events | **WARN**：dead=6 / dispatched=1269，投影滞后 0s |

服务器与本地差异（media +4、docs +3、dispatched +53）来自 staging 期间的正常写入，不是对账误差。

### 5.3 测试

```text
python -m unittest deploy.tests.test_library_reconcile -v
Ran 6 tests ... OK        # 本地 Windows
Ran 6 tests ... OK        # 服务器 Ubuntu 22.04
```

### 5.4 运维入口

```bash
bash deploy/ops.sh check libraries deploy/.env.production
bash deploy/ops.sh check libraries deploy/.env.production --strict   # WARN 也返回 2
```

退出码：`0=PASS`、`1=WARN`、`2=FAIL`；适合直接接 CI 或 cron。

---

## 6. 遗留问题（不在 P3A 内自动修）

| # | 问题 | 证据 | 建议 |
|---|---|---|---|
| 1 | 13 张题图缺失（3.93%） | `questions/431`、`433`、`472`、`669`、`1132`、`1155` 等目录，文件名含 `5661de6d` / `d206d766` | 从原始语料或备份找回；找不到时在内容修复中心标“缺图” |
| 2 | 6 条 dead outbox | 2026-11-05 `user.action.v1`，`attempts=8`；历史错误 `no such column: achievement.badge_tier`，但**当前 `achievement` 表已有该列（15 列，实测）** | 不需 ALTER；备份后人工评估重放（先把 dead 重置为 pending 或走重试接口），确认幂等再执行 |
| 3 | 2 个媒体孤儿对象 | DB 无记录、磁盘存在 | 保留（不删），待内容治理确认 |

第 2 项的报错是**历史错误**：模型 `backend/app/models/models.py:2575` 与服务器 `achievement` 表当前都已有 `badge_tier`（PRAGMA 实测 15 列），启动时 `ensure_model_columns` 已补齐。6 条 dead 是此前失败留下的死信，不是当前缺列；P3A 按“只读”原则只报告，重放需另行备份并确认幂等。

---

## 7. 回滚

```bash
# 撤销 P3A 改动（仅 3 个文件）
git checkout -- deploy/ops.sh
rm -f deploy/scripts/library_reconcile.py deploy/tests/test_library_reconcile.py
```

对账器不写业务数据；回滚不需要动数据库、卷或容器。

---

## 8. 复现命令

```bash
# 本地全量：env 的 DATA_ROOT/STATIC_ROOT/UPLOAD_ROOT 指向 backend/data 等全量目录
python deploy/scripts/library_reconcile.py --env <full-data.env>

# 服务器（容器内路径自动映射宿主）
bash deploy/ops.sh check libraries deploy/.env.production

# 机器可读
python deploy/scripts/library_reconcile.py --env deploy/.env.production --json --report /tmp/p3a.json
```

---

## 9. 结论

- 四库已全部挂载到 `/srv/liankao`，容器重建不丢数据。
- 对账器可重复执行、只读、阈值明确，本地与服务器结果一致。
- 当前为 **WARN**：13 张题图缺失 + 6 条 dead outbox；均属既有数据/ schema 漂移，已登记，不阻塞 P3A 验收。
- P3B 联邦 Vault 同步尚未开始，不在本报告范围。
