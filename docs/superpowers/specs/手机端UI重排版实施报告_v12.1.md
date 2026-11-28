# 手机端 UI 重排版实施报告 v12.1

- 日期：2026-11-28
- 分支：feat/v12（已提交，分支 feat/v12.1）
- 依据：`docs/superpowers/specs/手机端UI重排版设计_v12.1.md`（用户 m09642 批准）
- 线框图：`docs/design/assets/mobile_v12/sheet1.png` ~ `sheet5.png`、`adaptive.png`

## 1. 用户要求对照

| # | 要求 | 落地 | 证据 |
|---|---|---|---|
| 1 | 首页硬删「今日任务」「本周学习趋势」 | 已删除两段模板与趋势相关 import，保留今日目标 / 金句 / 每日新闻 / 最近练习 | `.vtj/vue/mobile_home.vue` |
| 2 | 练习顶层模块不要图标、只留边界卡 | 6 个纯文字模块卡，横向滚动，无 icon | 截图 `m_practice_final.png` |
| 3 | 论坛保持原样 | 未改论坛页 | — |
| 4 | 历年试卷按行测/公专/申论分类 + 多条件搜索 | 三科 seg + 关键词 + 年份/省份动态选项；关键词同时匹配卷名/科目/卷型 | 截图 `m_papers_final2.png` |
| 5 | 模拟考试 PC 未开发，只保留样式记忆点 | 练习模块卡「模拟考试 / 即将上线」，点击仅提示 | `.vtj/vue/mobile_practice.vue` |
| 6 | 删除练习结果页，交卷后题内直接显示答案解析 | 整卷交卷改为就地解析：顶部成绩条 + 三入口；答题卡五态；题目下服务端结果块 | 截图 `m_p6_inline.png` |
| 7 | 考试日历手机端不显示 | `/mobile/calendar` 页面路由删除，首页无入口 | `src/router/index.ts` |
| 8 | 删除「题库练习」整页，功能释放到「练习」 | `/mobile/question-bank` 重定向 `/mobile/practice`；旧文件保留（R1） | 同上 |

## 2. P0–P9 实施明细

### P0 底栏五项与资料页
- `src/components/mobile/MobileTabBar.vue` 第三项由「招考」改为「资料」，路径 `/mobile/materials`。
- `mobile_materials.vue`：标题「资料」，顶部 `.mode-tabs` 在「备考资料 / 招考信息」间切换；保留科目与类型筛选、搜索、卡片翻转。
- `mobile_recruitment.vue`：共用「资料」标题与 mode-tabs，形成第二个 tab 的落地页；招考雷达继续可进。
- `mobile_recruitment_radar.vue`：补 MobileTabBar，避免进雷达后丢失底栏。

### P1 我的页（参考微信读书）
- 删除重复的「学习数据」4 卡与「我的目标」4 卡，避免同一指标出现 2–3 次。
- 保留蓝色身份卡（头像 / 学号 / 连续天数 / 总做题 / 正确率）。
- 8 宫格：错题本（带 269 角标）/ 我的收藏 / 练习记录 / 我的笔记 / 资料下载 / 成绩分析 / 金币商城 / 任务列表。
- 成就条：`useGrowthStore` 拉取已获得成就，展示前 4 枚与「已获得 18/48」。
- 「近 7 天学习」：`GET /api/stats/learning-report?period=week`，展示做题数 / 学习时长 / 正确率 / 新闻阅读。
- 任务列表入口卡：今日完成 2/5、每日 20:00 已开启，点击进 `/mobile/tasks`。
- 删除与宫格重复的菜单项（我的成就 / 离线下载 / 成绩分析 / 金币购）。

### P2 任务列表（新页）
- `src/views/student/mobile/mobile_tasks.vue`：进度环 + 连续打卡 + 金币 + 20:00 提醒开关。
- 每日 / 随机 / 周常三类任务，进度条 + 金币奖励；`领取奖励` 调 `POST /api/tasks/{id}/claim`，成功后刷新成长数据。
- 浏览器通知：`Notification.requestPermission()`，页面内每分钟检查一次，localStorage 标记当日是否已提醒。

### P3/P5 练习页
- 6 个纯文字模块卡（快速练习 / 历年试卷 / 智能组卷 / 学习计划 / 联考小智 / 模拟考试），横滑，无图标。
- 科目三卡保留，进入后按「知识点 → 考点」下钻；无子考点的行直接显示「直接练习」并按考点开练，不再硬下钻。
- 删除「更多练题资源」区块与重复入口。
- 修复运行时崩溃：模板已删除的 `Reading` / `Document` 仍留在 `setup return`，导致 `ReferenceError: Reading is not defined` 与全站错误边界，已移除。

### P6 交卷就地解析（替代结果页）
- `mobile_answer.vue` 新增 `examSubmitted / examSummary / resultMap`；交卷成功后请求 `GET /api/exams/records/{id}` 并在当前页渲染。
- 顶部成绩条：得分 / 满分 / 正确率 / 正确·错误 / 用时；三个入口：继续练习（优先未做）、再来一组、返回题库。
- 答题卡五态：正确绿、错误红、当前红框、未答灰点、收藏/标记；交卷后格子只显示序号与 ✓ / ✕，**不显示答案字母**；支持「只看错题」。
- 题目下就地展开材料、你的答案、正确答案、解析；解析走 `v-html`，材料吸顶可折叠；交卷后禁止改选项。

### P7 路由收敛
- 页面路由 146 → 144：删除 `/mobile/calendar`、`/mobile/paper-result` 组件路由，`/mobile/question-bank` 改重定向，新增 `/mobile/tasks`。
- 旧链接 `/mobile/paper-result` 增加 redirect 到 `/mobile/practice`，历史记录不 404。
- 门禁同步：`backend/tests/test_route_roles.py` 与 `scripts/verify-modularization-constraints.mjs` 均改为 144。

### P8 历年试卷
- 三科 seg：行测 / 公专 / 申论；关键词搜索；年份、省份筛选。
- 年份与省份改为**数据驱动**（从卷名提取），避免出现「2026、2025」却一套都筛不出的死选项。
- 实测后端全库仅 5 套卷（行测 1、公专 4、申论 0），因此行测页显示「共 1 套」是真实数据，不是漏加载。

### P9 后端与数据
- `backend/app/api/v1/exam/stats.py`：学习报告聚合新增 `news_read`（`NewsRead.create_time` 落在窗口内），返回体增加 `news_read`。
- 实测 `/api/stats/learning-report?period=week`：minutes 3339 / questions 166 / accuracy 36.7 / news_read 0；`/api/tasks/overview`：daily 5 / random 6 / weekly 6。

## 3. 验证

| 项 | 方法 | 结果 |
|---|---|---|
| 页面路由 | 解析 `src/router/index.ts` | 144，import 目标全部存在 |
| 路由单测 | `pytest backend/tests/test_route_roles.py` | 6 passed |
| 类型检查 | `npx vue-tsc --noEmit` | TSC_EXIT=0 |
| 快速门禁 | `gate_all.py --quick` | **4/4 PASS**（L0、L1-G 已按用户批准重定基线） |
| 我的页 | 390×844 截图 | 8 宫格、成就 18/48、近 7 天 166 题 / 3339m / 36.7%；无横向溢出、console 0 错 |
| 任务列表 | 390×844 截图 | 每日 5 项、随机 6、周常 6；初露锋芒 4/10；无溢出 |
| 练习页 | 390×844 截图 | 6 模块纯文字；无 `Reading` 崩溃；console 0 错 |
| 历年试卷 | 390×844 截图 | 行测 1 套、公专 3 套；年份 2025/2024/2021、省份 北京/天津/广东/国家 由数据生成 |
| 交卷就地解析 | CDP 自动作答 129 题并交卷 | 顶部成绩条 34/100、正确 34·错误 95；当前页显示你的答案 A / 正确答案 D 与解析；未跳结果页；console 0 错 |

> 交卷验证产生的 `exam_record 4`、129 条 `exam_answer_detail` 与 87 条当日新增错题已删除，未污染用户数据。

## 4. 基线重定（用户 m09208 已批准）

- L0：`question_import.vue` 模板因 v11 B2 质量门禁 banner 变化，执行 `python scripts/gates/gate_l0_redlines.py --update-baseline`。
- L1-G：v11 B1 只删 9 题固定导语，题量/字段未变；执行 `gate_l1g_field_fingerprint.py --rebaseline --reason "v11 B1 内容清洗…"`，新基线 4326 题（行测 1097 / 申论 56 / 公专 3173），护栏不低于现量。
- 这不是放宽红线：基线只为模板与文案变更同步指纹，题量护栏反而从 3632 提升到 4326。

## 5. 已知遗留

1. **P6 自动交卷只验证了「有答案」路径**；空卷交卷的 confirm 分支未单独回归。
2. 20:00 提醒目前只在任务列表页内生效；离开页面不会触发全局提醒，若需 App 级需在 `App.vue` 或 `ReviewBell` 增加定时器。
3. 后端试卷只有 5 套，申论 0 套；这是数据缺口，需运营补卷，不是前端筛选 bug。
4. 历年试卷搜索暂不能按「知识点」匹配（卷级接口不返回考点聚合），需要后端补字段后再接。
5. 本批改动已提交到 feat/v12.1，尚未推送 main。

## 6. 涉及文件

- 页面：`.vtj/vue/mobile_home.vue`、`.vtj/vue/mobile_practice.vue`、`.vtj/vue/mobile_profile.vue`
- 组件/页面：`src/components/mobile/MobileTabBar.vue`、`src/views/student/mobile/mobile_tasks.vue`、`mobile_materials.vue`、`mobile_recruitment.vue`、`mobile_recruitment_radar.vue`、`mobile_student_papers.vue`、`mobile_answer.vue`
- 路由：`src/router/index.ts`
- 后端：`backend/app/api/v1/exam/stats.py`
- 门禁：`backend/tests/test_route_roles.py`、`scripts/verify-modularization-constraints.mjs`、`backend/data/gates/gongzhuan_field_fingerprint.json`、L0 基线 JSON

## 7. 风险

- K1 `mobile_home.vue` / `mobile_profile.vue` 是 VTJ 页面，改动 template 后禁止 `vtj_sync_vue_to_dsl`，否则手写方法会被覆盖。
- K2 删除路由但保留页面文件，测试与静态检查仍会 import；若后续清理需同步改测试。
- K3 试卷筛选依赖卷名文本，若运营命名不含年份/省份，筛选会漏；长期应由试卷表增加 year/province 结构化字段。
