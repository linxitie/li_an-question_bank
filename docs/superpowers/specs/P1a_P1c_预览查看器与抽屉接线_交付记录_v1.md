# P1-a + P1-c 交付记录：原件查看器 + 预览抽屉接线 v1

- 日期：2026-11-24
- 对应需求：你 4 条需求中的第 1 条「资料上传预览」——管理员端能导入但不能预览（正文为空的讲义/试卷 14 条）
- 本轮范围：**P1-a（查看器）+ P1-c（抽屉接线）**，按你批复「做 P1-a+P1-c；标签用页数·LibreOffice 排版」执行
- 不含：P1-d（上传弹窗逐条预览）、P1-e（上传文章列表）、学生端查看器（等你定 D8）

---

## 一、改了什么

| 文件 | 改动 |
|---|---|
| `src/components/materials/MaterialDocViewer.vue`（**新增**） | 原件系统内查看器 |
| `src/components/admin/MaterialPreviewDrawer.vue`（修改） | 正文档空 → 自动看原件；内容/原件双 Tab；原件行加「预览」按钮 |
| `src/modules/library/api.ts`（修改） | 5 个新函数 + 4 处类型补字段 |
| `src/components/materials/__tests__/MaterialDocViewer.spec.ts`（**新增**） | 9 条用例 |
| `src/components/admin/__tests__/MaterialPreviewDrawer.spec.ts`（修改） | 末尾加「P1-c 内容/原件双 Tab」4 条用例 |
| 方案文档 §10.4/§10.6、`docs/README.md` | 进度同步 |

### 1.1 查看器（P1-a）

三条底线，逐条对应你之前的裁定：

| 裁定 | 实现 |
|---|---|
| Q8：不接受浏览器原生 PDF 查看器 | pdf 走 `GET /files/{id}/pdf/page/{n}` 取 PNG，`<img>` 渲染；**全组件无 iframe/embed/object**（测试里有断言） |
| Q9：Word 要在系统里看、不要浏览器 | docx 走 `GET /files/{id}/docx` 拿服务端转好的 HTML，纸面样式渲染 |
| Q7：不接受估算页数 | 只显示 `doc.pages`；`pages_source` 映射成来源标注：`15 页（LibreOffice 排版）` / `29 页（PDF 真实页数）`；空则「未记录」 |
| D9：标签用「页数 · LibreOffice 排版」 | 信息条里就写成这个口径 |

信息条内容（置顶两列网格，因为抽屉只有 560px 宽）：

- 试卷：`题量 100 题` / `总分 100 分` / `题型 单选题 70 题 · 多选题 30 题` / `页数 29 页（PDF 真实页数）`
- 讲义/文章：`字数 1.4 万字` / `页数 15 页（LibreOffice 排版）` / `章节 1 章`

其他实现要点：

- 多原件时出现切换条（`DOCX · 文件名` / `PDF · 文件名`），点哪条看哪条；
- pdf 有翻页器（`‹ 上一页 / 第 n / 共 N 页 / 下一页 ›`），第 1 页与末页按钮自动禁用；附件 pdf 因后端没单独存页数，只显示当前页号不显示总数；
- **ObjectURL 生命周期**：换页、换原件、组件卸载都会 `revokeObjectURL`（不撤会每翻一页泄一个 blob；jsdom 没实现时 try/catch 兜住）；
- 解析失败给红框提示（`该 docx 无法预览，请下载后查看`），不白屏。

### 1.2 抽屉（P1-c）

- 判定 `hasBody = 有正文 || 有原件`；两者都没有才显示「该类型暂无预览内容」——**这一条就是 14 条资料"不能预览"的根因修复**；
- 有正文：默认「内容」Tab；点「原件（n）」切到查看器；
- 没正文：直接落到查看器，**不出现空白态**；
- 原件行拆成两个并列按钮：整行点击=下载（保持 B1 原行为，老测试不受影响），右侧「预览」=切到该原件的原件页。

---

## 二、验证到什么程度

| 检查 | 结果 |
|---|---|
| `node node_modules/vue-tsc/bin/vue-tsc.js --noEmit` | **0 error**（9.4s） |
| `@vue/compiler-sfc` 两个 SFC | **0 模板错误 / 0 解析错误 / 脚本 ok** |
| 新增单测 | `MaterialDocViewer.spec.ts` 9 条（docx 渲染/页数未记录/解析失败/pdf 翻页/禁用按钮/不支持格式/空原件/切换条） |
| 抽屉单测 | 追加 4 条（正文空自动落原件、双 Tab 切换、行内预览按钮定位文件、两者都空仍空态） |
| 接口契约 | `_run/diag_p1a_contract.py` 核对 150（lecture 15 页 libreoffice）/127（paper 100 题·100 分·单选70·多选30·29 页 pdf）/121（1 页 3 章），`doc`/`file`/`paper` 字段全齐 |
| **未验证** | `vitest` 在沙箱里起不来（esbuild `spawn EPERM`），单测**没跑过**；`vite build` 同理。最终视觉要你在 9527 上确认 |

## 二·补 真实浏览器验收（2026-11-24，Playwright + 真实前后端）

后端已重启（`/health` → `revision 1aaec068`、570 条路径、T1 端点在线），前端是用户自己在跑的 dev server（9527）。用 Playwright 以管理员身份（API 登录取 token → 写 `__VTJ_AUTH_STATE__`）点开抽屉实测三处：

| 场景 | 结果 | 截图 |
|---|---|---|
| 讲义 148（正文 0 字） | 不再出「该类型暂无预览内容」，直接渲染 docx 纸面；信息条 `字数 1.3 万字 / 页数 11 页（LibreOffice 排版）/ 章节 15 章` | `assets/materials-p1a/验收_讲义抽屉_正文空落原件.png` |
| 试卷 127（PDF） | 逐页页图渲染 + 翻页器「第 1 页 / 共 29 页」；信息条 `题量 100 题 / 总分 100 分 / 题型 单选题 70 题 · 多选题 30 题 / 页数 29 页（PDF 真实页数）` | `assets/materials-p1a/验收_试卷抽屉_PDF页图.png` |
| 讲义 121（正文 + 原件都有） | 出现「内容 / 原件（1）」双 Tab，切到原件出 docx 正文（含表格），页脚 `原件正文 · 服务端解析并消毒 · 共 1 页（LibreOffice 排版）` | `assets/materials-p1a/验收_双Tab_原件视图.png` |
| PDF 整页（元素截图） | 490×693 显示、无裁切，stage 需要纵向滚动才能看完一页（符合「可上下滑动」） | `assets/materials-p1a/验收_PDF整页渲染.png` |

### 验收中发现并修掉的真 bug：CSP 拦住 `blob:`

- **现象**：试卷抽屉里 PDF 页图位置是一枚裂图（`<img>` 的 `naturalWidth=0`），控制台报
  `Loading the image 'blob:…' violates the following Content Security Policy directive: "img-src 'self' da…"`。
- **根因**：`index.html:12` 的 CSP 是 `img-src 'self' data:`，**不含 `blob:`**；而第一版查看器把页图取成 `URL.createObjectURL(blob)`。
  这个坑只会在真实浏览器里暴露——`vue-tsc`/单测都发现不了。
- **修法**：`api.ts` 拆成 `fetchAuthedBlob()` → 两个出口：`fetchAuthedObjectUrl()`（下载用，保留）与
  `fetchAuthedDataUrl()`（**渲染用**，转 base64 data URL，过 CSP 且不用撤销）。查看器改用后者；
  单测 mock 与断言同步改成 `fetchAuthedDataUrl`。
- **代价**：data URL 比 blob 大约 1/3（一页 300KB → 400KB 字符串），单页渲染可接受。

## 三、怎么看效果（你这边三步）
```powershell
# 1) 后端要重启才带上 T1 端点与最新预览字段（页数已写库，不重启也不会错）
powershell -ExecutionPolicy Bypass -File "C:\Users\35709\OneDrive\Desktop\题库\li_an-question_bank\scripts\dev-restart.ps1"
```

2) 管员登录 `cbrycc/cbrycc` → 备考资料 → 任选 148/150/151（讲义）或 127（试卷）点「预览」；
3) 预期：不再出现「该类型暂无预览内容」，直接出纸面正文或 PDF 首页图，顶部信息条显示真实页数与来源。

## 四、已知限制

1. **抽屉只有 560px 宽**，信息条做成置顶两列网格而不是预期图里的右侧卡；若要右侧卡需把抽屉加宽（会改动管理端布局，未做）。
2. **附件 pdf 无总数**：后端只在资料级存主文件页数；要看附件总页数需再补一个字段（未做）。
3. docx 首屏解析 1–10 秒（服务端 parse + 缓存），二次命中 sha256 缓存约 6ms。

## 五、2026-11-24 追加：去掉页数的括号后缀

你指出信息条里的「11 页（LibreOffice 排版）」太吵，要求**只留数字**。已按此执行：

- 信息条与正文页脚统一改成 `11 页` / `共 11 页`，不再挂括号；
- 来源**没有丢**，改挂到页数那一格的 `title` 悬浮提示（`LibreOffice 排版页数` / `PDF 真实页数`）——
  既满足"去后缀"，也不违反 Q7 的"页数要说清来源"；
- 单测断言同步改：文本里**不允许**出现括号后缀，但 `title` **必须**包含来源；
- 真机复验（Playwright）：讲义 148 → `字数 1.3 万字 · 页数 11 页 · 章节 15 章`；试卷 127 → `题量 100 题 · 总分 100 分 · 题型 单选题 70 题 · 多选题 30 题 · 页数 29 页`；截图已按新版覆盖。
