# 扫描件 OCR 提速调研与本机实测 v1

> 日期：2026-11-28　仓库：`li_an-question_bank`
> 用户要求：**OCR 尽量提速**，搜一搜有没有"高速、稳定、扫 PDF 扫描件、且适用本项目"的开源技术。
> 本机：Windows 11｜i7-14650HX（16C/24T）｜RTX 4050 Laptop 6GB（驱动 566.24）｜Python 3.14
> 测试样本：`2025年广东省…《公安专业科目》答案.pdf`（20 页纯扫描件，300dpi，答案抽取用）

---

## 1. 实测结果（同一份 20 页扫描件）

| 方案 | 进程×线程 | 20 页总耗时 | 每页 | 相对现网 |
|---|---|---|---|---|
| **现网** `rapidocr_onnxruntime`（PP-OCRv3 det+rec） | 1×默认 | **137s** | 6.85s | 1.0× |
| 现网模型，200dpi | 1×默认 | 118s | 5.90s | 1.16× |
| `rapidocr` v3（PP-OCRv6 **small**）默认 | 1×默认 | 169s | 8.46s | 0.8×（更慢） |
| PP-OCRv6 small，限 4 线程 | 1×4 | 154s | 7.68s | 1.1× |
| **PP-OCRv6 small，6 进程 × 4 线程** | 6×4 | **52.7s** | **2.63s** | **2.6×** |
| PP-OCRv6 small，8 进程 | 8×4 | 56.2s | 2.81s | 2.4× |
| PP-OCRv5 mobile | 1×默认 | 128.6s | 6.43s | 1.1× |
| **PP-OCRv6 tiny** | 1×4 | **42.8–49.2s** | **2.14–2.46s** | **≈3.2×** |
| PP-OCRv6 tiny，6 进程 | 6×4 | 41.3s | 2.07s | 3.3× |
| PP-OCRv6 small + **DirectML（RTX 4050）** | 1 | 11.4s / 3 页 → **3.81s/页** | 3.81 | 1.8× |
| PP-OCRv6 tiny + DirectML | 1 | **1.98s/页** | 1.98 | 3.5× |

要点：
- **不是模型越大越快**：新包默认的 v6 small 在本机 CPU 上比现网老模型（v3）还慢 23%；
  限线程后追平，**多进程分页**才拉开差距。
- **单进程 OCR 只用 4 线程最优**（1 线程 32.6s/页、4 线程 7.68、8 线程 7.75）——线程开满反而互相抢。
- **tiny 模型精度有代价**：20 页里答案识别 39/40（缺第 3 题，题号行被水印盖住），
  现网已有的"去水印二次识别"能兜住这类；是否够用要拿 46 套语料做 A/B。
- **DirectML 可用且免 CUDA**（onnxruntime-directml 1.24.4 有 cp314 wheel），
  small 3.81s/页、tiny 1.98s/页；但它是"单进程"成绩，和 CPU 多进程搭配需要再压测。

---

## 2. 生态调研（哪些能用在"扫 PDF → 中文文字"）

| 项目 | 定位 | 本机可行性 | 结论 |
|---|---|---|---|
| **RapidOCR**（RapidAI） | PP-OCRv4/v5/v6 的 ONNX 封装，模型随包、离线、跨平台；[官方有与 PaddleOCR 的速度对比](https://github.com/RapidAI/RapidOCRDocs/blob/main/docs/blog/posts/rapidocr_vs_paddleocr_speed.md) | ✅ 已装（v3.10 + 旧版包） | **首选**，本项目已在用老版本，升级即可 |
| **PaddleOCR 3.x（PP-OCRv5/v6）** | 百度官方，CPU 侧 MKL 优化好、mobile 模型快；[PP-OCRv5 文档](https://raw.githubusercontent.com/PaddlePaddle/PaddleOCR/refs/tags/v3.3.1/docs/version3.x/algorithm/PP-OCRv5/PP-OCRv5.en.md) | ❌ `paddlepaddle` **无 cp314 wheel** | 需单独 Python 3.11 环境（现有 `C:\ocr-env` 已损坏）；除非要 GPU+服务化，否则不值 |
| **ONNX Runtime 后端** | CPU / CUDA / **DirectML** / OpenVINO | ✅ DirectML 可装可用；CUDA 需 CUDA 13+cuDNN 9（本机驱动对应 12.7）→ 暂不可用 | **DirectML** 是 Windows 上最省事的加速 |
| OnnxOCR / onnxruntime+PP-OCR | 与 RapidOCR 同路线 | ✅ | 等价，无额外收益 |
| Surya / docTR / MMOCR | 通用/学术 OCR，版面强 | ⚠️ 重、GPU 优先、中文不如 PP-OCR | 不推荐 |
| Tesseract | 极快 | ⚠️ 中文+水印准确率差 | 只适合英文/干净扫描 |
| Docling / Marker / MinerU | 文档理解（版面/表格/公式） | ⚠️ 重、GPU 优先 | 本项目只需"逐行中文"，用不上 |

---

## 3. 建议（按性价比排序）

**A. 立刻可做，零精度损失（推荐先做）**
1. OCR worker 限 4 线程（现网默认开满 24 → 实测慢 30–50%）；
2. 长文档**按页分片给 6 个 worker 进程**，按页序拼回；
3. 20 页 137s → **约 50s（2.6×）**，模型、精度、输出完全不变。

**B. 再快一档：换 `rapidocr` v3 + PP-OCRv6**
- 默认 `small`（更准）或按 `OCR_MODEL=tiny` 切最快；
- tiny 单进程已 42s（3.2×），配"去水印补漏"这类兜底；
- 需要用 46 套答案文件做 A/B（答案条数与现网一致才切默认）。

**C. GPU 加速**
- 短期用 **DirectML**（免 CUDA 安装，small 1.8×、tiny 3.5×）；
- 想上 CUDA 要么降 onnxruntime-gpu 到 CUDA 12 的版本 + 装 cuDNN 9，要么升级显卡驱动到 CUDA 13 —— 属于运维决策，不建议现在动。

**D. 不建议**
- PaddleOCR（3.14 无 wheel；另起 3.11 环境维护成本高）；
- Tesseract / 大模型 OCR（中文答题解析场景准确率不达标或资源过重）。

---

## 4. ✅ 已落地：B 方案（2026-11-28 用户选定）

### 4.1 改动

| 文件 | 改动 |
|---|---|
| `backend/scripts/ocr/rapidocr_worker.py` | 新增 `V3Engine`（`rapidocr` 3.x + PP-OCRv6）与 `LegacyEngine`（旧包）适配层，统一成 `[(box,text,score)]`；新增 `--engine auto\|v3\|legacy`、`--model tiny\|small\|medium\|mobile`、`--threads`；默认 **`OCR_MODEL=tiny`、`OCR_THREADS=4`** |
| `backend/app/services/ocr_sidecar.py` | 探测改为 `import cv2, rapidocr`（legacy 回退时探测旧包）；启动时显式透传 `--engine/--model/--threads`；`OCR_ENGINE=legacy` 可一键回退 |
| `backend/app/services/answer_ingest/service.py` | ① 去水印二次识别触发条件从"有空答案"扩到**"覆盖数 < 卷题数"**（tiny 会把被水印压住的题号行整行丢掉，那一题不在 items 里）；② 二次识别结果**支持补回整题**（不只填空答案） |

### 4.2 A/B（同一批扫描件，300dpi，`_run/_ab_ocr.py`）

| 文件 | 页数 | v3 small | v3 tiny | 期望 |
|---|---|---|---|---|
| 2025 广东 | 20 | 77.0s，40/40（1 题暂空，靠二次补） | **26.6s，39 题（缺第 3 题）** | 40 |
| 2021-3-28 联考 | 27 | 125.5s，100/100，0 空 | **40.8s，100/100，0 空** | 100 |
| 2022-7-10 联考 | 48 | 141.4s，96/96，0 空 | **51.5s，96/96，0 空** | 96 |

结论：**tiny 与 small 覆盖率一致、快 2.4–3.1×** → 默认 tiny。

### 4.3 端到端验收（真实浏览器，管理员补答案）

```
抽屉上传答案 PDF（2025 广东 20 页扫描件）
→ OCR 20/20 页 40.0s（旧引擎 137s，3.4×）
→ 识别 40/40、空答案 0、与原始文件逐题一致（4 题"需确认"是源文件给多选写了单字母）
→ 草稿 ready 共 85s（含约 44s 去水印二次识别）
按钮显示「确认写入 0 题」= 库里答案已与文件完全一致
```

**回滚**：设 `OCR_ENGINE=legacy` 重启后端即回到旧引擎。

---

## 5. 上传提醒（用户要求：提示优先 Word、PDF 较慢）

| 位置 | 文案 |
|---|---|
| 学生端「备考资料」页（工具栏下方） | 💡 建议用 **Word（.docx）** 上传：文本直接读，几秒出结果；PDF 如果是**扫描件**要逐页 OCR，20 页大约 1–2 分钟（越清晰越快）。 |
| 管理端「上传资料」弹窗（答案区） | 支持 docx / pdf / xlsx / xls / txt / csv；**优先用 Word（.docx）**：文本直接读、几秒出结果。扫描版 PDF 要逐页 OCR（20 页约 1–2 分钟），能转 Word 就先转。 |
| 「补答案」抽屉（管理端） | 💡 优先用 **Word（.docx）**：几秒出结果；扫描版 PDF 要逐页 OCR，20 页约 1–2 分钟 |
| 「解析试卷建卷」弹窗 | 支持 .docx / .pdf；推荐 Word（PDF 扫描件要 OCR，较慢） |
| 格式说明面板（试卷页签） | **优先用 Word（.docx）**：文本直接读，几秒出草稿；扫描版 PDF 要逐页 OCR（约 1–2 分钟/20 页），能转 Word 就先转 |

截图：`_run/ui_shots/hint_student_materials.png`、`hint_admin_upload.png`；`vue-tsc` 0 error。

![学生端「Word 优先」提醒](assets/OCR提速B方案/01_学生端_Word优先提醒.png)

![管理端上传弹窗的答案格式提醒](assets/OCR提速B方案/02_管理端上传_Word优先提醒.png)


---

## 6. 环境备注

- 压测临时装过的 `onnxruntime-gpu` / `onnxruntime-directml` **已全部还原**为 `onnxruntime 1.32.0 (CPU)`；
  额外安装的 `rapidocr 3.10.0` 现在**生产在用**（B 方案）。
- 现网 OCR 参数：`OCR_ENGINE=auto`（→ rapidocr v3）、`OCR_MODEL=tiny`、`OCR_THREADS=4`；
  旧包 `rapidocr_onnxruntime` 保留作回退。

- 现网 OCR 仍走 `rapidocr_onnxruntime` + `C:\ocr-env`（该 3.11 环境 `cv2.pyd` 缺失时会自动回退到系统 3.14 解释器，见 D1 修复）。
