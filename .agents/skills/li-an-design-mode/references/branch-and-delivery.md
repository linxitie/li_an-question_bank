# 分支与交付协议

## 1. 拓扑

```
main（稳定基线）
 └── feat/<模块名>                 ← 模块工作域（在远端；只接受子分支合并）
      └── feat/<模块名>/<子任务>    ← 本次工作分支（本地）
```

- 当前工作分支只能是 `feat/<模块>/<子任务>` 或 `fix/<模块>/<问题>`。
- 禁止从子分支向 `main` 发 PR；PR 目标只能是 `feat/<模块>`。
- 合并顺序：子 → 模块域 → main，不跳层。

## 2. Git 硬限制（实测 2026-10-27，git 2.45.1）

Git 的文件引用后端**不允许** `refs/heads/feat/x` 与 `refs/heads/feat/x/y` 同时存在（即使 `git pack-refs --all` 也不行），报错：

```
fatal: cannot lock ref 'refs/heads/feat/x/y': 'refs/heads/feat/x' exists
```

因此本仓库采用：

- **模块父分支放远端**（`origin/feat/<模块>`），本地只保留子分支。
- 本地需要两者并存时，子分支改用双横线：`feat/<模块>--<子任务>`（语义稍弱，仅作兜底）。
- 不把仓库切到 reftable 引用格式（实验性，影响其他工具）。

## 3. 开工

```powershell
# 父分支已在远端（推荐路径）
git fetch origin
git switch -c feat/<模块>/<子任务> origin/feat/<模块>

# 父分支尚未建立：从最新 main 拉出，父分支建立后再 rebase
git switch main
git pull --ff-only
git switch -c feat/<模块>/<子任务>
```

开工前确认：

```powershell
git rev-parse --abbrev-ref HEAD   # 必须是 feat/<模块>/<子任务>
git status --porcelain=v1         # 记录脏文件，后面只暂存自己的路径
```

## 4. 同步父分支

```powershell
git fetch origin
git rebase origin/feat/<模块>
```

- 解冲突后 `git add -- <显式路径>`，再 `git rebase --continue`。
- rebase 后必须重跑门禁；不重跑视为未同步。
- 不 force-push 共享分支；自己的子分支也优先用 `--force-with-lease`，且仅限本人分支。

## 5. 提交

暂存只写显式路径：

```powershell
git add -- path/to/file1 path/to/file2
git status --porcelain=v1
git commit -m "feat: <简述>" -m "<为什么 + 证据/归档说明>"
```

- 禁止 `git add -A` / `git add .`：工作区可能有他人或上一任务的未提交改动。
- 一个逻辑变更一个提交；不混合无关改动。
- 提交信息：`feat|fix|test|refactor: <简述>`；纯文档用 `docs: <简述>`（仓库既有约定）。
- 提交正文写：变更点、验证命令与结果、归档主题（若涉及文档）。
- 不提交密钥、`.env`、数据库、`题库/`、`backend/app/static/`、大二进制。

提交前门禁：

```powershell
cd backend
python -m pytest tests/<相关>.py -q
python scripts/gates/gate_all.py --quick
cd ..
npm run typecheck        # 涉及前端时
```

## 6. 合并回模块域

```powershell
git switch feat/<模块>            # 父分支在本地时
git merge --no-ff feat/<模块>/<子任务>
```

- 父分支只在远端时：推送子分支后发 PR，base 选 `feat/<模块>`。
- PR 描述包含：任务卡、四张契约、证据三件套、回滚方式。
- 模块域验收通过后，才允许由模块负责人向 main 合并。

## 7. 冲突处置

1. 先读冲突文件的**双方意图**（`git log --merge -p <file>`），不要直接选一边。
2. 以契约为准：API/数据契约优先于实现细节。
3. 解完跑门禁；门禁红不提交。
4. 无法判定时升级 LEAD，附冲突片段与两种后果。

## 8. 脏工作区保护

- 开始前 `git status` 记录既有改动；这些改动**不属于本次提交**。
- 不 `git stash` 他人改动；不 `git checkout -- .`；不 `git clean -fd`。
- 如果本次任务必须改同一文件，先与改动方确认，再决定顺序。

## 9. 回滚

- 代码：`git revert <sha>`（保留历史），禁止对已推送分支 `reset --hard`。
- 数据：用 `sqlite3.backup()` 的备份恢复；回滚时同时处理 `-wal`/`-shm`。
- 前端：回退构建产物或重新构建上一版本；不手改 `dist/`。
- 回滚后重跑门禁并记录证据。

## 10. 交付证据（缺一不可）

- 分支名 + HEAD sha。
- 变更文件清单（显式路径）。
- 门禁/测试命令 + 输出摘要 + 退出码。
- 设计包/文档归档路径 + 索引已更新。
- 未决项与回滚方式。
