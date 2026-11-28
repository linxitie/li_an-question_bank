# -*- coding: utf-8 -*-
"""D87 回归：管理端「补答案」流程（既有链路）+ 新增的整段答案表支持。

**结论修正**：管理端早就有补答案流程（`/admin/papers/{id}/answers/parse` → 草稿 →
`/admin/answers/drafts/{id}/apply`），缺的不是入口，而是它的解析器**不认整段答案表
`1-5 ABCDA`**（实测报「没有从这份文件里识别出任何题号」）。已加兜底：解析器抽不到时
复用 `paper_docx_parser.parse_answer_lines()`（答案表 / 逐题 / 解析体三合一）。

用例（隔离测试卷 5 题、无答案）：
  E0 补答案前学生开不了考
  E1 整段答案表 → 草稿 pending、识别 5 题（修复前这里 failed）
  E2 apply → filled=5
  E3 库里答案按题号写入 A/B/C/D/A
  E4 补完后学生 can_enter=true
  E5 只给 2 题答案 → 允许部分写入（filled=2），草稿 message 明示「识别 2 题 / 卷共 5 题」
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import requests
from docx import Document

API = "http://127.0.0.1:8001"
ROOT = Path(__file__).resolve().parents[3]
DB = (ROOT / "backend/data/question_bank.db").as_posix()
TMP = ROOT / "_run/_tmp_admin_flow"
TMP.mkdir(parents=True, exist_ok=True)
STAMP = time.strftime("%H%M%S")
CODE = f"ADMFLOW-{STAMP}"
N = 5
res = []

# 动态基线：用户随时会自己上传真实资料/建卷，写死「必须回到 12 套卷」会假失败
_bcon = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
PAPERS_BEFORE = _bcon.execute("select count(*) from exam_paper").fetchone()[0]
_bcon.close()


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


def login(u, p):
    j = requests.post(f"{API}/api/auth/login", data={"username": u, "password": p}, timeout=20).json()
    return {"Authorization": "Bearer " + j["access_token"]}


def make_answers(path: Path, letters: str):
    d = Document()
    d.add_paragraph(f"1-{len(letters)} {letters}")
    d.save(str(path))
    return path


con = sqlite3.connect(DB)
cur = con.cursor()
subj_id = cur.execute("select subject_id from question_subject where subject_name='公专'").fetchone()[0]
cur.execute("insert into study_material (subject,type,title,status,visibility,owner_id,creator_id,"
            "difficulty,read_time,paper_code,placement,list_time) "
            "values ('gongzhuan','paper',?,1,'public',2,2,1,5,?,'both',datetime('now'))",
            (f"ADMFLOW补答案卷{STAMP}", CODE))
mid = cur.lastrowid
cur.execute("insert into exam_paper (paper_name,paper_code,subject_id,creator_id,duration,total_score,"
            "question_count,exam_type,paper_type,composition_method,exam_open) "
            "values (?,?,?,?,100,5,5,'PRACTICE','PUBLISHED','MANUAL',1)",
            (f"ADMFLOW补答案卷{STAMP}", CODE, subj_id, 2))
pid = cur.lastrowid
# 防御：SQLite 会复用刚删除的 rowid，新卷可能拿到与上一轮相同的 paper_id。
# 若那个 paper_id 上还挂着上次的作答记录，session 会直接走 ongoing/finished 分支，
# E0「补答案前开不了考」就会假失败。建卷后立刻清掉该卷的作答记录。
cur.execute("delete from exam_record where paper_id=?", (pid,))
opts = json.dumps([{"key": "A", "value": "甲"}, {"key": "B", "value": "乙"}], ensure_ascii=False)
for i in range(1, N + 1):
    cur.execute("insert into question_bank (subject_id,type_id,question_content,options,answer,"
                "difficulty,score,status,audit_status,creator_id,question_number) "
                "values (?,1,?,?,'',3,1,1,1,2,?)", (subj_id, f"ADMFLOW第{i}题（　）。", opts, i))
    qid = cur.lastrowid
    cur.execute("insert into paper_question_relation (paper_id,question_id,question_order,question_score) "
                "values (?,?,?,1)", (pid, qid, i))
con.commit()
con.close()
print(f"测试卷: material={mid} paper={pid} code={CODE}")

hstu = login("202516001", "test123456")
hadm = login("cbrycc", "cbrycc")

# 2026-11-27：修 E0 假失败。
# 本脚本是「直接写库」建测试卷，而后端是常驻进程、走 WAL 的另一条连接；
# 提交后立刻请求 /session，偶尔会读到还没看到新卷的快照，
# can_enter 于是返回 True（卷不存在 = 不在"不可进入"分支），E0 就假失败。
# 处理：先轮询确认后端**看得见**这张卷（题干能取到），再做 E0 断言。
loaded = False
for _ in range(20):
    probe = requests.get(f"{API}/api/exams/{pid}/questions", headers=hstu, timeout=20)
    if probe.status_code == 200 and (probe.json().get("questions") or []):
        loaded = True
        break
    time.sleep(0.3)

s0 = requests.get(f"{API}/api/exams/{pid}/session", headers=hstu, timeout=20).json()
check("E0", "补答案前学生开不了考", loaded and not s0.get("can_enter", True),
      f"后端可见={loaded} can_enter={s0.get('can_enter')}")

# ---- E1：整段答案表（修复前 failed） ----
A = make_answers(TMP / f"flow答案{STAMP}.docx", "ABCDA")
with A.open("rb") as fa:
    r = requests.post(f"{API}/api/materials/admin/papers/{pid}/answers/parse", headers=hadm,
                      files={"file": (A.name, fa)}, timeout=120)
b = r.json()
draft_id = b.get("draft_id") or (b.get("draft") or {}).get("draft_id")
check("E1", "整段答案表 `1-5 ABCDA` 能识别 5 题（修复点）",
      r.status_code == 200 and b.get("status") == "pending" and b.get("item_count") == N,
      f"status={b.get('status')} item_count={b.get('item_count')} msg={str(b.get('message'))[:40]}")

if draft_id:
    r2 = requests.post(f"{API}/api/materials/admin/answers/drafts/{draft_id}/apply", headers=hadm,
                       json={"overwrite": True}, timeout=120)
    b2 = r2.json()
    check("E2", "apply 写入 filled=5", r2.status_code == 200 and b2.get("filled") == N,
          f"HTTP {r2.status_code} filled={b2.get('filled')} kept={b2.get('kept')}")

    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    rows = [x[0] for x in con.execute(
        "select q.answer from paper_question_relation r join question_bank q on q.question_id=r.question_id "
        "where r.paper_id=? order by r.question_order", (pid,))]
    con.close()
    check("E3", "库里答案按题号写入（A/B/C/D/A）", rows == list("ABCDA"), str(rows))

    # E4 同样走「写后读」：答案刚由 apply 写入，session 的可进入判定要读到全部答案才放行。
    # 加短轮询避免偶发的快照滞后把 E4 判成失败（判据不变：最终必须 can_enter=true）。
    s1 = {}
    for _ in range(20):
        s1 = requests.get(f"{API}/api/exams/{pid}/session", headers=hstu, timeout=20).json()
        if s1.get("can_enter"):
            break
        time.sleep(0.3)
    check("E4", "补完后学生 can_enter=true", bool(s1.get("can_enter")),
          f"can_enter={s1.get('can_enter')} reason={s1.get('reason')}")

# ---- E5：部分答案的口径（2/5 触发"答案与试卷相符"下限 → 拒绝） ----
A2 = make_answers(TMP / f"flow部分{STAMP}.docx", "AB")
with A2.open("rb") as fa:
    r3 = requests.post(f"{API}/api/materials/admin/papers/{pid}/answers/parse", headers=hadm,
                       files={"file": (A2.name, fa)}, timeout=120)
b3 = r3.json()
check("E5", "只给 2/5 答案 → 草稿置 failed（不足 60% 守卫）",
      b3.get("status") == "failed" and "60%" in str(b3.get("message")),
      f"status={b3.get('status')} msg={str(b3.get('message'))[:56]}")

# ---- E6：4/5 能通过守卫，但卷里还剩 1 题没答案 → 必须回报缺口 ----
con = sqlite3.connect(DB)
cur = con.cursor()
cur.execute("update question_bank set answer='' where question_id in "
            "(select question_id from paper_question_relation where paper_id=?)", (pid,))
con.commit()
con.close()
A3 = make_answers(TMP / f"flow四题{STAMP}.docx", "ABCD")
with A3.open("rb") as fa:
    r5 = requests.post(f"{API}/api/materials/admin/papers/{pid}/answers/parse", headers=hadm,
                       files={"file": (A3.name, fa)}, timeout=120)
b5 = r5.json()
d5 = b5.get("draft_id") or (b5.get("draft") or {}).get("draft_id")
missing5, filled5, note5 = None, None, ""
if d5:
    r6 = requests.post(f"{API}/api/materials/admin/answers/drafts/{d5}/apply", headers=hadm,
                       json={"overwrite": True}, timeout=120)
    j6 = r6.json()
    # 2026-11-28 用户口径：**管理端默认硬门槛** —— 缺 1 题就整批不写（400「未写入」）。
    # 旧期望是"4/5 写入成功 + 回报缺口"，那是软门槛时代的行为。
    detail6 = str(j6.get("detail") or "")
    check("E6", "4/5 → 管理端硬门槛整批不写（400 未写入）",
          r6.status_code == 400 and "未写入" in detail6,
          f"HTTP {r6.status_code} {detail6[:70]}")
    requests.delete(f"{API}/api/materials/admin/answers/drafts/{d5}", headers=hadm, timeout=60)
    con2 = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    left_ans = con2.execute(
        "select count(*) from paper_question_relation r join question_bank q "
        "on q.question_id=r.question_id where r.paper_id=? and trim(coalesce(q.answer,''))<>''",
        (pid,)).fetchone()[0]
    con2.close()
    check("E7", "硬门槛拒写后，卷内答案没有被写入（仍为 0）", left_ans == 0, f"有答案 {left_ans} 题")

# ---- 清理 ----
con = sqlite3.connect(DB)
cur = con.cursor()
# 必须先删作答记录：SQLite 会复用刚删除的 rowid，下一轮新建测试卷很可能拿到同一个
# paper_id。若上一轮残留了 exam_record，session 会命中它（ongoing/finished 分支）
# 而直接 can_enter=True，导致下一轮 E0「补答案前开不了考」假失败。
cur.execute("delete from exam_record where paper_id=?", (pid,))
cur.execute("delete from paper_answer_draft where paper_id=?", (pid,))
qids = [x[0] for x in cur.execute("select question_id from paper_question_relation where paper_id=?", (pid,))]
cur.execute("delete from paper_question_relation where paper_id=?", (pid,))
for q in qids:
    cur.execute("delete from question_knowledge where question_id=?", (q,))
    cur.execute("delete from question_bank where question_id=?", (q,))
cur.execute("delete from exam_paper where paper_id=?", (pid,))
cur.execute("delete from material_file where material_id=?", (mid,))
cur.execute("delete from study_material where material_id=?", (mid,))
con.commit()
left = cur.execute("select count(*) from study_material where title like 'ADMFLOW%'").fetchone()[0]
drafts = cur.execute("select count(*) from paper_answer_draft where paper_id=?", (pid,)).fetchone()[0]
papers = cur.execute("select count(*) from exam_paper").fetchone()[0]
con.close()
check("C1", "测试数据已清理（本次无残留，卷数回到开跑前）",
      left == 0 and drafts == 0 and papers == PAPERS_BEFORE,
      f"残留资料={left} 草稿={drafts} exam_paper={papers}(开跑前 {PAPERS_BEFORE})")

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过")
sys.exit(0 if ok == len(res) else 1)
