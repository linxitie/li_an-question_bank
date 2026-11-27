# -*- coding: utf-8 -*-
"""为广西卷 10 道错位判断题生成「人工核对工作台」HTML。

为什么不能直接用 fix_judge_questions.py --list-manual 的 CSV：
  那个清单里「解析尾部120字」取的是**库里的** answer_analysis，
  而广西卷的解析本身就是错位的 —— 拿错位材料让人核对，等于用错答案去校验错答案。

本脚本的做法（内容匹配，不看题号）：
  1. 从官方解析 PDF 抽取所有「N、…」解析块
  2. 对每道待核对的判断题，用题干与全部解析块做相似度匹配，
     取最像的 3 块供人对照（把库里那份错位的也标出来，让人看清"原来配错了"）
  3. 生成一个自包含 HTML：每题一块，左边题干、右边候选解析，
     每题下方一个 A/B 单选 + 自动保存到 localStorage
  4. 导出按钮生成可直接喂给 fix_judge_questions.py --answers 的 CSV

用法：
  python _run/build_gx_review_workbench.py
  # 然后用浏览器打开输出的 HTML，逐题判断，最后点「导出 CSV」
  # 把导出的 CSV 放到 backend/data/audit/gx_manual_answers.csv
  # 再跑 backend/scripts/fix_judge_questions.py --answers <csv>
"""
import difflib
import html
import io
import json
import os
import re
import sqlite3
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

# 本脚本位于 backend/scripts/，所以 BACKEND = 上两级，ROOT = 再上两级
BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(BACKEND)
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)          # settings.DATABASE_URL 是相对 cwd 的

DB = os.path.join(BACKEND, "data", "question_bank.db")
PDF = os.path.join(ROOT, "题库", "答案解析（不用打印）",
                   "2018年广西南宁市公安机关辅警招聘考试答案及解析.pdf")
OUT = os.path.join(BACKEND, "data", "audit", "gx_review_workbench.html")

PAPER_ID = 12
ORDERS = range(87, 97)


def plain(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()


def main():
    from app.services.paper_docx_parser import extract_lines_any

    # ---- 1. 抽 PDF 解析块 ----
    lines = extract_lines_any(PDF)
    head = re.compile(r"^\s*(\d{1,3})\s*[、.．]")
    blocks, cur, cur_no = [], [], None
    for ln in lines:
        m = head.match(ln)
        if m:
            if cur and cur_no is not None:
                blocks.append({"no": cur_no, "text": plain(" ".join(cur))})
            cur_no = int(m.group(1))
            cur = [ln]
        else:
            cur.append(ln)
    if cur and cur_no is not None:
        blocks.append({"no": cur_no, "text": plain(" ".join(cur))})
    print(f"PDF 解析块 {len(blocks)} 个（编号 {blocks[0]['no']}–{blocks[-1]['no']}）")

    # ---- 2. 取待核对的题 ----
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "select r.question_order, q.question_id, q.question_content, q.answer_analysis "
        "from paper_question_relation r join question_bank q on q.question_id=r.question_id "
        "where r.paper_id=? and r.question_order between ? and ? order by r.question_order",
        (PAPER_ID, ORDERS.start, ORDERS.stop - 1)).fetchall()
    con.close()

    items = []
    for r in rows:
        stem = plain(r["question_content"])
        # 候选箱：**把题号邻域内的块全部列出**，不只挑"最像的几个"。
        # 为什么不用相似度筛：实测 Q88「对拒绝作证的证人可以传唤」，
        # 按相似度排前三分别是第 81/19/97 块（全不相关），
        # 真正对得上的第 89 块（传唤只适用当事人、不适用证人）根本排不进去。
        # 人的判断力比相似度可靠，这里只负责把材料摊开，并标出相似度供参考。
        cands = []
        for b in blocks:
            if abs(b["no"] - r["question_order"]) > 4:
                continue
            keys = [w for w in re.findall(r"[\u4e00-\u9fa5]{3,}", stem)][:12]
            hit = sum(1 for k in keys if k in b["text"]) / max(1, len(keys))
            ratio = difflib.SequenceMatcher(None, stem, b["text"]).ratio()
            cands.append({"no": b["no"], "text": b["text"],
                          "hit": round(hit, 3), "ratio": round(ratio, 3)})
        cands.sort(key=lambda x: x["no"])
        items.append({
            "order": r["question_order"],
            "qid": r["question_id"],
            "stem": stem,
            "db_analysis": plain(r["answer_analysis"]),
            "candidates": cands,
        })

    # ---- 3. 出 HTML ----
    data_json = json.dumps(items, ensure_ascii=False)
    page = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>广西卷判断题人工核对（Q87–Q96）</title>
<style>
 body {{ font-family: -apple-system, "Microsoft YaHei", sans-serif; margin:0; background:#f5f6fa; color:#222; }}
 header {{ position:sticky; top:0; background:#1f2937; color:#fff; padding:12px 20px; z-index:10;
          display:flex; align-items:center; gap:16px; flex-wrap:wrap; }}
 header h1 {{ font-size:16px; margin:0; font-weight:600; }}
 header .hint {{ font-size:12px; color:#9ca3af; }}
 header button {{ margin-left:auto; padding:8px 16px; background:#2563eb; color:#fff; border:0;
                  border-radius:6px; cursor:pointer; font-size:14px; }}
 header button:hover {{ background:#1d4ed8; }}
 main {{ padding:16px 20px 60px; max-width:1200px; margin:0 auto; }}
 .card {{ background:#fff; border-radius:10px; padding:16px 18px; margin-bottom:14px;
          box-shadow:0 1px 3px rgba(0,0,0,.08); }}
 .card.done {{ border-left:4px solid #16a34a; }}
 .card.todo {{ border-left:4px solid #f59e0b; }}
 .qhead {{ font-size:13px; color:#6b7280; margin-bottom:6px; }}
 .stem {{ font-size:15px; line-height:1.7; background:#f0f9ff; padding:10px 12px;
          border-radius:6px; border-left:3px solid #2563eb; margin-bottom:12px; }}
 .sec-title {{ font-size:12px; font-weight:600; color:#374151; margin:12px 0 6px; }}
 .db-bad {{ background:#fef2f2; border-left:3px solid #dc2626; padding:8px 12px;
            border-radius:4px; font-size:13px; line-height:1.6; color:#7f1d1d; }}
 .cand {{ background:#f9fafb; border:1px solid #e5e7eb; border-radius:6px; padding:10px 12px;
          margin-bottom:8px; font-size:13px; line-height:1.7; }}
 .cand .meta {{ font-size:11px; color:#6b7280; margin-bottom:4px; }}
 .cand.best {{ border-color:#16a34a; background:#f0fdf4; }}
 .answer {{ margin-top:12px; display:flex; align-items:center; gap:20px; font-size:14px; }}
 .answer label {{ cursor:pointer; display:flex; align-items:center; gap:6px; }}
 .answer input {{ cursor:pointer; }}
</style></head>
<body>
<header>
  <h1>广西卷判断题人工核对（Q87–Q96，共 10 题）</h1>
  <span class="hint">逐题读题干 → 对照候选解析 → 选 A(正确)/B(错误)。选择会自动保存在本机。</span>
  <button onclick="exportCSV()">导出 CSV</button>
</header>
<main id="app"></main>
<script>
const ITEMS = {data_json};
const KEY = 'gx_judge_review_v1';
const saved = JSON.parse(localStorage.getItem(KEY) || '{{}}');

function render() {{
  const app = document.getElementById('app');
  app.innerHTML = '';
  ITEMS.forEach(it => {{
    const pick = saved[it.qid] || '';
    const card = document.createElement('div');
    card.className = 'card ' + (pick ? 'done' : 'todo');
    let cands = it.candidates.map(c => `
      <div class="cand">
        <div class="meta">PDF 第 ${{c.no}} 块</div>
        ${{escapeHtml(c.text.slice(0, 500))}}
      </div>`).join('');
    card.innerHTML = `
      <div class="qhead">卷内第 ${{it.order}} 题 · question_id=${{it.qid}}</div>
      <div class="stem">${{escapeHtml(it.stem)}}</div>
      <div class="sec-title">⚠ 库里当前挂的解析（已确认错位，仅作对照，不要信它）</div>
      <div class="db-bad">${{escapeHtml(it.db_analysis.slice(0, 300))}}</div>
      <div class="sec-title">官方解析 PDF 题号邻域内的全部分析段落（按题号排列，自己找讲同一件事的那段）</div>
      ${{cands}}
      <div class="answer">
        <span>本题判定：</span>
        <label><input type="radio" name="q${{it.qid}}" value="A" ${{pick === 'A' ? 'checked' : ''}}> A = 正确</label>
        <label><input type="radio" name="q${{it.qid}}" value="B" ${{pick === 'B' ? 'checked' : ''}}> B = 错误</label>
        <label><input type="radio" name="q${{it.qid}}" value="" ${{pick === '' ? 'checked' : ''}}> 待定</label>
      </div>`;
    app.appendChild(card);
    card.querySelectorAll('input[type=radio]').forEach(radio => {{
      radio.addEventListener('change', e => {{
        saved[it.qid] = e.target.value;
        localStorage.setItem(KEY, JSON.stringify(saved));
        render();
      }});
    }});
  }});
}}

function escapeHtml(s) {{
  return String(s).replace(/[&<>"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));
}}

function exportCSV() {{
  const rows = [['question_id', 'answer(填A=正确/B=错误)']];
  let n = 0;
  ITEMS.forEach(it => {{
    const v = saved[it.qid] || '';
    if (v) {{ rows.push([it.qid, v]); n++; }}
  }});
  if (!n) {{ alert('还没有任何选择'); return; }}
  const csv = rows.map(r => r.join(',')).join('\\r\\n');
  const blob = new Blob(['\\ufeff' + csv], {{type: 'text/csv;charset=utf-8'}});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'gx_manual_answers.csv';
  a.click();
  alert('已导出 ' + n + ' 题。请把文件放到 backend/data/audit/gx_manual_answers.csv');
}}

render();
</script>
</body></html>"""

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"已生成核对工作台：{OUT}")
    print("\n=== 每题的候选解析（前 1 个）===")
    for it in items:
        top = it["candidates"][0]
        print(f"  Q{it['order']} (qid={it['qid']}) 最像 PDF 第 {top['no']} 块"
              f"（命中 {top['hit'] * 100:.0f}%）")
        print(f"     题干: {it['stem'][:52]}")
        print(f"     解析: {top['text'][:80]}")


if __name__ == "__main__":
    main()
