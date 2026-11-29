# 手机端 UI 收尾与交互修复 · 实施报告 v13.0

> 日期：2026-11-29　分支：feat/v13　状态：已实施并通过门禁；按用户 m11452 指令完成第二轮补充后提交、合并、推送
> 对应设计：`docs/superpowers/specs/手机端UI收尾设计_v13.0.md`（已批准实施）

## 1. 交付概览

本轮按 v13 线框与用户实拍反馈，完成 9 项手机端问题、2 项数据/指标补充与 F1–F6 六项走查修复，覆盖首页、练习、答题、错题、收藏、通知、学习计划、联考小智八个入口；电脑端与平板端只做回归与自适应修正，不改变桌面信息架构。

| 编号 | 问题 | 结果 |
|---|---|---|
| M1 | 首页番茄钟与版本号压住正文/底栏 | 手机与平板（≤1024px）隐藏番茄钟；手机隐藏版本角标 |
| M2 | 通知中心 281 条复习项只显示「其他（未细分）」 | 后端补三级路径，显示「科目 + 知识点 + 考点」；没有 L3 时只显示 L2 名称，未归类统一显示「未分类」 |
| M3 | 收件箱不能单条已读/删除 | 新增单条已读、单条删除、清空已读；管理端通知接口同步补 DELETE |
| M4 | 新闻详情返回出现空白页 | 返回时清空选中态并回列表，不再依赖浏览器历史 |
| M5 | 答题卡只有绿点、交卷后无对错 | 未交卷=已答/未答；已交卷=正确/错误/未答；答题卡只显示作答痕迹，不显示答案字母 |
| M6 | 交卷后不能继续/下一套 | 结果条三按钮：继续练习、下一套（优先未做）、返回题库；下一套排除本轮非错题 |
| M7 | 练习页仍有「选择练习模式」弹层，链路绕 | 删除模式弹层，随机练习直达；知识点直接开始；新增混合练习页 |
| M8 | 收藏页新闻不可点、无时间、无入口 | 新闻卡可点进详情；显示收藏时间；补「我的笔记」入口与右侧箭头 |
| M9 | 学习计划/联考小智照搬 PC，手机不可用 | 两页补手机断点：hero 紧凑、统计 2×2、阶段卡横滑、输入区固定且避开底栏 |
| M10 | 复习提醒仍有 19 条完全未分类、2 条挂孤儿 L3 | 逐题补到真实 L3 考点（19 条）；孤儿节点归一到知识点，不再显示「其他/未分类」 |
| M11 | 收藏卡没有阅读时长、笔记数 | 新增 5 个 DB 字段、收藏接口批量返回、新闻阅读上报接口与前端计时上报，收藏卡显示指标 |

## 2. 需求对照（v13 九项 + F1–F6）

1. **首页**：保留今日目标卡；本周做题与联考倒计时双卡 1:1；签到格改 20px、已完成改红；手机隐藏返回箭头（首页为 tab 根页，无回退目标）。
2. **通知中心**：复习提醒与收件箱双 tab；复习项显示科目徽章 + 知识点 + 考点；底部「开始复习（N 题）」「收件箱」「稍后」。
3. **收件箱**：全部/未读；单条 ✓ 已读、× 删除；头部「全部已读」「清空已读」。
4. **新闻详情**：返回固定回 `#/mobile/news`，不出现空白页。
5. **答题卡**：五态（正确/错误/已答/未答/当前）；图例随交卷状态切换；只显示 ✓/× 与圆点，不显示 `["A","B"]`。
6. **交卷后**：就地展开解析与材料；三按钮固定；「下一套」优先未做，错题允许重现。
7. **收藏与笔记**：新闻与典题同页；新闻可点、显示来源/时间；笔记入口置顶。
8. **学习计划**：手机 hero 紧凑、环形 76px、统计三列、阶段横滑、按钮全宽、底部留 76px。
9. **联考小智**：手机头部紧凑、场景 tab 横滑、日报 2×2、输入区 sticky 并避开底栏。

F1–F6 走查项：

- F1 练习中心 6 模块从横向滚动改为 2×3 网格，模块文案与真实入口一致（智能组卷→混合练习，模拟考试→全真模考）。
- F2 混合练习支持三科切换、多选知识点、显示可用题量与预计时长，未选=整科。
- F3 练习记录按「科目 · 知识点 · 考点 + 日期时间 + 完成情况 + 正确率/用时」展示。
- F4 复习入口保留三级路径；无法归类的题不编造分类，明确显示「未分类」。
- F5 平板错题集筛选改 2 列网格；标题按钮不换行；练习中心单列可读。
- F6 平板/手机浮层复核：番茄钟隐藏，版本号只在桌面显示，不再遮挡按钮。

## 3. 主要改动文件

### 后端

| 文件 | 改动 |
|---|---|
| `backend/app/services/review_scheduler.py` | 预取科目与知识点；`_point_path` 上溯三级；孤儿节点归一为「未分类」；返回 `subject_name`/`knowledge_point_name`/`point_name` |
| `backend/app/api/v1/platform/notifications.py` | 新增 `DELETE /api/notifications/read-all` 与 `DELETE /api/notifications/{id}` |
| `backend/app/api/v1/exam/quick_practice.py` | 新增 `excludeIds`，支持下一套排除已做题 |
| `backend/app/api/v1/content/news.py` | 新增 `POST /api/news/{news_id}/reading` 阅读时长上报；收藏列表补 `reading_seconds`/`note_count` |
| `backend/app/api/v1/personal/collection.py` | 新闻/典题收藏列表批量返回 `reading_seconds`/`note_count`，避免 N+1 |
| `backend/app/models/models.py` | `NewsRead`、`FavoriteQuestion`、`NewsFavorite` 各增指标列 |
| `backend/migrations/20261129_001_favorite_card_metrics.sql` | 5 列迁移 SQL（`INTEGER NOT NULL DEFAULT 0`） |
| `backend/scripts/migrate/migrate_favorite_card_metrics.py` | 迁移执行器：`--dry-run`/`--apply`，先备份再 ALTER，幂等回填 |
| `backend/scripts/taxonomy/fix_review_gaps.py` | 复习缺口逐题补齐脚本：默认 dry-run，`--apply` 前自动备份，校验 level/父级/科目 |

### 前端

| 文件 | 改动 |
|---|---|
| `src/components/domain/ReviewBell.vue` | 三级路径、复习项点击直达、收件箱单条已读/删除 |
| `src/views/student/shared/Inbox.vue` | 全部已读、清空已读、单条删除 |
| `src/views/student/shared/exercise.vue` | 三按钮成绩条、下一套排除、答题卡五态、focusQid 定位、scope 名称补科目前缀 |
| `src/views/student/mobile/mobile_answer.vue` | 手机答题卡方格 + ✓/× + 圆点；交卷前后两套图例 |
| `src/views/student/mobile/mobile_news.vue` | 详情返回兜底 |
| `src/views/student/mobile/mobile_favorites.vue` | 新闻可点、收藏时间、笔记入口、箭头 |
| `src/views/student/mobile/mobile_mixed.vue` | 新增混合练习页（300 行，含三态与无障碍） |
| `src/views/student/mobile/mobile_student_papers.vue` | `type=SIMULATION` 只显示模拟卷 |
| `.vtj/vue/mobile_practice.vue` | 6 模块 2×3、真实入口、去掉模式弹层与 mock 提示 |
| `.vtj/vue/study_plan.vue` | 手机断点、环形配色、阶段横滑 |
| `.vtj/vue/ai_chat.vue` | 手机断点、日报 2×2、输入区固定 |
| `src/components/focus/PomodoroWidget.vue` | ≤1024px 隐藏番茄钟 |
| `src/components/common/BuildStamp.vue` | 手机隐藏版本角标（mismatch 仍显示） |
| `src/router/index.ts` | 新增 `/mobile/mixed`；页面路由 145 |
| `src/views/student/pc/wrong_questions_pro.vue` | 平板筛选 2 列、标题按钮 nowrap |
| `.vtj/vue/mobile_home.vue` | 仅样式：手机隐藏无意义的返回箭头 |

### 门禁与索引

- `backend/tests/test_route_roles.py`、`scripts/verify-modularization-constraints.mjs`：页面路由 144 → 145。
- `docs/superpowers/specs/手机端UI收尾设计_v13.0.md` 与 `docs/design/` 副本；本报告与副本；`docs/README.md` 索引。

## 4. 验证记录

| 项目 | 命令 | 结果 |
|---|---|---|
| 类型检查 | `npx vue-tsc --noEmit` | TSC_EXIT=0 |
| 动态 import 门禁 | `node scripts/verify-modularization-constraints.mjs` | 通过（145 处） |
| 快速门禁 | `cd backend && PYTHONIOENCODING=utf-8 python scripts/gates/gate_all.py --quick` | 4/4 PASS（L0 / L1-G / L1 / L1-H） |
| 三端截图 | 1440×900、834×1112、390×844 DPR2 | 全部 overflow=0、console errors=[] |

截图产物：

- 手机：`C:/Users/21499/AppData/Local/Temp/shots_v13/`（首页、练习、混合、收藏、学习计划、联考小智、答题卡、通知中心、收件箱）。
- 电脑：`C:/Users/21499/AppData/Local/Temp/shots_v13pc/`（练习中心、答题页、错题集）。
- 平板：`C:/Users/21499/AppData/Local/Temp/shots_v13tab/`（练习中心、错题集）。

## 5. 实测结论

- 手机首页：无双卡溢出、无番茄钟/版本号遮挡、无返回箭头；签到红格与本周统计可读。
- 练习：6 模块 2×3 一屏可点；混合练习显示 474 题、20 题约 15 分钟；未选=整科。
- 答题卡：9 格示例，未交卷 `已答/未答/红框当前题`；交卷后正确/错误/未答；多选不再显示字符串数组。
- 通知中心：281 条复习提醒分页展示；正常题显示「行测 · 政治理论」与考点；没有 L3 的题只显示 L2 名称；完全未归类显示「未分类」。
- 收件箱：6 条示例，单条 ✓/× 与底部「全部已读」可用；空态文案明确。
- 平板错题集：筛选器 2 列（科目/子科目、考点/年份、关键词、筛选/重置），标题「开始复习」不换行。
- 电脑/平板均未出现横向滚动条与按钮裁切。

## 6. 复习缺口补齐（第二轮）

### 6.1 实测缺口

首轮看到的「6 条」只是通知面板首屏，按用户维度全量核对后为 **19 条完全未分类**：

- 行测：4036、4067、4386、4387、4390、4395、4396。
- 公专：1114、1542、1625、1735、1813、2191、2542、2552、3011、3110、3421、3604。
- 另有 2 条挂在孤儿 L3（point 1050/1051，parent_id=0），合计 21 题。

### 6.2 处置

- 新增 `backend/scripts/taxonomy/fix_review_gaps.py`：幂等，默认 dry-run；`--apply` 先 `sqlite3.backup()`，再校验目标考点 `level=3`、父级与科目一致，最后落库。
- 逐题映射到真实 L3 考点，不新建、不改名知识点；并把 `knowledge_point.point_id=180 自然常识` 从错误父级「经济常识」改挂「生态常识」。
- 同步 `question_bank` 的 `subject_id/sub_category_id/point_id`、`review_schedule` 的 `subject_id/point_id`，以及 `question_knowledge`（先删后插，无重复）。
- 备份：`backend/data/backups/question_bank_pre_review_gap_20261129_153514.db`；审计：`docs/design/review_gap_fix_v1.json`。

### 6.3 验证

- `/api/review/due` 返回 total 256，19 条完全未分类全部消失；抽查 4386→法律常识/民法、4390→生态常识/自然常识、4067→片段阅读/细节判断、1114→人民警察职业纪律/纪律条令。
- 213 条只有 L2 的题只显示 L2 知识点名，不再显示「未细分考点」占位（第三轮修正）：源数据没有 L3 时不伪造层级，也不补空标签。

## 7. 收藏卡指标（第二轮）

### 7.1 数据库

- 迁移：`backend/migrations/20261129_001_favorite_card_metrics.sql`，执行器 `backend/scripts/migrate/migrate_favorite_card_metrics.py`（`--dry-run` / `--apply`，先备份再 ALTER，回填不覆盖非 0）。
- 新增 5 列，均 `INTEGER NOT NULL DEFAULT 0`：`news_read.reading_seconds`、`favorite_question.reading_seconds`、`favorite_question.note_count`、`news_favorite.reading_seconds`、`news_favorite.note_count`。
- 模型 `backend/app/models/models.py` 已同步；备份 `backend/data/backups/question_bank_pre_fav_metrics_20261129_153857.db`。

### 7.2 接口与前端

- `GET /api/collection/news-favorites`、`GET /api/collection/question-favorites`、`GET /api/news/favorites` 均批量返回 `reading_seconds` / `note_count`，收藏表快照与源表取较大值，避免 N+1。
- 新增 `POST /api/news/{news_id}/reading`（body `{seconds: 0..3600}`）：阅读记录不存在时补建，累加后同步 `news_favorite.reading_seconds`，返回 `added_seconds` / `reading_seconds`。
- `src/views/student/mobile/mobile_news.vue` 按「进入记开始、离开上报差值」计时，失败静默；`src/views/student/mobile/mobile_favorites.vue` 展示「阅读/作答 X 分钟 · N 条笔记」。
- 实测：news 1709 阅读 7 秒后离开，列表 reading_seconds=7；POST 120 秒后返回 120 且列表同步；临时收藏题 4745 返回 373 秒。测试数据已清理（收藏删除、user 2 的阅读时长归零）。

## 8. 遗留与风险

| 编号 | 事项 | 影响 | 说明 |
|---|---|---|---|
| L1 | 无 L3 的题标签占位 | 已解决 | 只显示 L2 知识点名，不补「未细分考点」；`ReviewBell.vue` 仅在 `point_name` 存在时渲染第二行 |
| L2 | 手机端仍为浏览器 Web，不是独立 APP | 中 | v11 评估已给出 PWA→Capacitor 路线；本轮不改打包形态 |
| L3 | 平板练习中心仍是单列长列表 | 低 | 834px 下可读、无溢出；双列会压缩考点名，暂不强行改 |
| L4 | 部分历史题图片/解析缺失 | 中 | 已有「内容修复中心」与缺口清单；本轮不批量造数据 |

## 9. 审批与提交状态

- 设计批准：User said (m10420)：「批准；保证UI界面设计合理、功能交互绝对的实用」。
- 最终提交/合并/推送：User said (m11452) 第 3 条，要求前两项完成后提交、合并并推送 main。
- 第三轮修正：User said (m11994)「没有三级考点那就显示二级知识点的，切记不要显示"未细分考点"」，并要求完成后自动推送合并至 main。
- 5 道题从公专改判行测后，L1-G 容量护栏按真实数据同步基线（总题量 4326 不变，仅 5 条指纹与科目计数变化），不是放宽阈值；见 `backend/data/gates/gongzhuan_field_fingerprint.json`。

## 10. 复现命令

```bash
# 类型检查
npx vue-tsc --noEmit

# 门禁
cd backend && PYTHONIOENCODING=utf-8 python scripts/gates/gate_all.py --quick

# 复习缺口（默认 dry-run，确认后加 --apply）
cd backend && python scripts/taxonomy/fix_review_gaps.py

# 收藏卡迁移（默认 dry-run，确认后加 --apply）
cd backend && python scripts/migrate/migrate_favorite_card_metrics.py

# 截图（需本机 chrome-headless-shell 与后端 8000、vite 9527 已启动）
node C:/Users/21499/AppData/Local/Temp/shot_v13c.mjs
node C:/Users/21499/AppData/Local/Temp/shot_v13pc.mjs
node C:/Users/21499/AppData/Local/Temp/shot_v13tab.mjs
node C:/Users/21499/AppData/Local/Temp/shot_v13fav.mjs
```

---

**结论**：v13 九项、F1–F6、19 条复习缺口与收藏卡指标均已落地；门禁 4/4、vue-tsc 0、三端截图 0 溢出。