# -*- coding: utf-8 -*-
"""需求①「资料上传预览」全量验收：A1-A8 / B1-B5 / C组 / D组，逐项截图。

特点：
  · 分节执行 + 每节 try/except，单个失败不中断整轮；
  · 截图统一落 `docs/superpowers/specs/assets/materials-acceptance-v1/`，文件名 `编号_说明.png`；
  · 只点预览/阅读，不点「开始导入」，并用库行数前后对比自证"预览不落库"。
"""
import json
import sqlite3
import sys
import time
import traceback
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

BASE = "http://localhost:9527"
API = "http://127.0.0.1:8001"
ROOT = Path(__file__).resolve().parents[3]
DB = ROOT / "backend" / "data" / "question_bank.db"
STORE = ROOT / "backend" / "storage" / "material_files"
OUT = ROOT / "docs" / "superpowers" / "specs" / "assets" / "materials-acceptance-v1"
OUT.mkdir(parents=True, exist_ok=True)
TMP = Path(__file__).resolve().parent / "_tmp_accept"
TMP.mkdir(exist_ok=True)

DOCX = STORE / "44/44cb23665718f2a2f91e0639f14b59b3f6ad4b49ed1ae662835f414fb35aaea8.docx"
PDF = STORE / "65/653672ce08207c51d9a03724ecffab9799937fbefd7d0ef23789a49244f13e26.pdf"

RES = []
AUTH = {}


def check(code, name, cond, detail=""):
    RES.append((code, name, bool(cond), detail))
    print(f"  [{'PASS' if cond else 'FAIL'}] {code} {name}" + (f"  ({detail})" if detail else ""))


def shot(page, code, title, el=None):
    (el or page).screenshot(path=str(OUT / f"{code}_{title}.png"))


def counts():
    con = sqlite3.connect(str(DB))
    try:
        return (con.execute("select count(*) from study_material").fetchone()[0],
                con.execute("select count(*) from material_file").fetchone()[0])
    finally:
        con.close()


def login(user, pwd):
    r = requests.post(f"{API}/api/auth/login", data={"username": user, "password": pwd}, timeout=20)
    r.raise_for_status()
    return r.json()


def page_for(browser, w, h, mobile=False, dsf=1.0, st=None):
    """`st` 指定注入哪种登录态（管理员 / 学生）；不传则用全局 AUTH（管理员）。"""
    kw = dict(viewport={"width": w, "height": h}, device_scale_factor=dsf)
    if mobile:
        kw.update(is_mobile=True, has_touch=True,
                  user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148")
    ctx = browser.new_context(**kw)
    page = ctx.new_page()
    state = st or AUTH
    page.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);" % json.dumps(json.dumps(state)))
    return page


def close_all(page):
    """把当前打开的抽屉/弹层都收掉（避免遮罩挡住下一步点击）。"""
    for sel in (".mpd-x", ".mbu-x", ".abu-x", ".mup-x", ".mp-modal-x", ".mfh-x"):
        loc = page.locator(sel)
        if loc.count() and loc.first.is_visible():
            loc.first.click()
            page.wait_for_timeout(250)


def admin_list(page, type_key):
    page.goto(f"{BASE}/#/admin/materials?type={type_key}", wait_until="networkidle")
    page.wait_for_selector("tr", timeout=15000)
    page.wait_for_timeout(1200)


def open_preview(page, type_key, kw, exclude=None):
    admin_list(page, type_key)
    rows = page.locator("tr", has_text=kw)
    if exclude:
        rows = rows.filter(has_not_text=exclude)
    if rows.count() == 0:
        page.wait_for_timeout(1500)
        rows = page.locator("tr", has_text=kw)
        if exclude:
            rows = rows.filter(has_not_text=exclude)
    if rows.count() == 0:
        return False
    rows.first.locator(".mm-op", has_text="预览").first.click()
    page.wait_for_selector(".mpd-panel", timeout=20000)
    page.wait_for_timeout(500)
    return True


def stu_open(page, title_kw):
    """学生页：点某张卡上的「在线阅读」（讲义/试卷）。"""
    cards = page.locator(".mp-card, .type-card").filter(has_text=title_kw)
    for i in range(cards.count()):
        c = cards.nth(i)
        if c.locator("button", has_text="在线阅读").count():
            c.locator("button", has_text="在线阅读").first.click()
            return True
    return False


# ============================ A 组：管理端列表预览 ============================
def sec_a(pg):
    try:
        ok = open_preview(pg, "lecture", "《公安基础知识》试卷", exclude="答案及解析")
        if not ok:
            check("A1", "管理端预览讲义148出正文", False, "列表没找到 148")
            return
        pg.wait_for_selector(".mdv-html", timeout=90000)
        pg.wait_for_timeout(600)
        body = pg.inner_text(".mpd-panel")
        tlen = len(pg.inner_text(".mdv-html"))
        check("A1", "管理端预览讲义148出正文", "该类型暂无预览内容" not in body and tlen > 50, f"正文 {tlen} 字")
        shot(pg, "A1", "管理端预览讲义148_直接出正文")

        info = pg.inner_text(".mdv-info").replace("\n", " · ")
        hint = pg.locator(".mdv-info__item[title]").first.get_attribute("title") or ""
        check("A2", "信息条页数无括号且有来源提示", "11 页" in info and "（" not in info and "LibreOffice" in hint, info)
        shot(pg, "A2", "信息条_字数页数章节_页数无括号", pg.locator(".mpd-panel"))
        close_all(pg)
    except Exception as exc:  # noqa: BLE001
        check("A1/A2", "执行异常", False, f"{type(exc).__name__}: {str(exc)[:70]}")
        close_all(pg)

    try:
        ok = open_preview(pg, "paper", "2024年国家公务员考试")
        pg.wait_for_selector(".mdv-pageimg", timeout=90000)
        pg.wait_for_timeout(1200)
        src = pg.locator(".mdv-pageimg").get_attribute("src") or ""
        check("A3", "管理端预览试卷127出PDF页图", ok and src.startswith("data:image"), src[:22])
        shot(pg, "A3", "管理端预览试卷127_PDF页图")

        info = pg.inner_text(".mdv-info").replace("\n", " · ")
        want = ["100 题", "100 分", "单选题 70 题", "多选题 30 题", "29 页"]
        check("A4", "试卷信息条=题量/总分/题型/页数", all(w in info for w in want), info)
        shot(pg, "A4", "试卷信息条_题量总分题型分布", pg.locator(".mdv-info"))

        pg.locator(".mdv-pg").nth(1).click()
        pg.wait_for_timeout(500)
        pg.locator(".mdv-pg").nth(1).click()
        pg.wait_for_timeout(1600)
        pager = pg.inner_text(".mdv-pg__now")
        check("A5", "翻到第3页", "第 3 页" in pager, pager)
        shot(pg, "A5", "试卷翻页到第3页")
        close_all(pg)
    except Exception as exc:  # noqa: BLE001
        check("A3/A4/A5", "执行异常", False, f"{type(exc).__name__}: {str(exc)[:70]}")
        close_all(pg)

    try:
        # 2026-11-28：讲义有 22 条、超过一页（20/页），121 在第二页 → 直接搜索定位
        admin_list(pg, "lecture")
        _kw = pg.locator('input[placeholder="搜索标题 / 正文 / 分类…"]')
        _kw.fill("04_讲义_正常")
        _kw.press("Enter")
        pg.wait_for_timeout(2200)
        ok = False
        _rows = pg.locator("tr", has_text="04_讲义_正常")
        if _rows.count():
            _rows.first.locator(".mm-op", has_text="预览").first.click()
            pg.wait_for_selector(".mpd-panel", timeout=20000)
            ok = True
        # 预览是异步拉的：等 Tab 条或原件行任意一个出现，再统计（原来只等 500ms 会读到空壳）
        try:
            pg.wait_for_selector(".mpd-tab, .mpd-file__view", timeout=25000)
        except Exception:
            pass
        pg.wait_for_timeout(600)
        tabs = [pg.locator(".mpd-tab").nth(i).inner_text().strip() for i in range(pg.locator(".mpd-tab").count())]
        file_rows = pg.locator(".mpd-file__view").count()
        check("A6", "未上架121 出现内容/原件双Tab + 原件行",
              ok and len(tabs) == 2 and "原件" in tabs[1] and file_rows >= 1,
              f"tabs={tabs} 原件行={file_rows}")
        shot(pg, "A6", "未上架121_内容与原件双Tab")
        if len(tabs) == 2:
            pg.locator(".mpd-tab").nth(1).click()
            pg.wait_for_timeout(700)
            pg.locator(".mpd-tab").nth(0).click()      # 切回「内容」：A7 要在"没有内嵌查看器"时点独立窗
            pg.wait_for_timeout(700)

        before = pg.locator(".mdv").count()
        pg.locator(".mpd-file__view").first.click()
        # 2026-11-25 D8-A：原件行「预览」改为**独立窗口**预览这一份原件（原先只切上方 Tab，
        # 单原件资料点上去毫无反应）。故此处断言窗内出正文，而非抽屉 Tab 变化。
        pg.wait_for_selector(".mfp", timeout=20000)
        pg.wait_for_selector(".mfp .mdv-html", timeout=90000)
        pg.wait_for_timeout(600)
        dlg_title = pg.inner_text(".mfp-name").strip()
        dlg_len = pg.evaluate("() => (document.querySelector('.mfp .mdv-html')?.innerText || '').length")
        check(
            "A7",
            "原件行「预览」在独立窗口出该文件正文",
            before == 0 and dlg_len > 80 and dlg_title.endswith((".docx", ".pdf")),
            f"窗口标题={dlg_title[:26]} 正文={dlg_len} 字",
        )
        shot(pg, "A7", "原件行预览按钮_独立窗口出正文")
        pg.locator(".mfp-x").first.click()
        pg.wait_for_timeout(500)
        check("A7b", "关窗后抽屉仍在", pg.locator(".mpd-panel").first.is_visible(), "")
        close_all(pg)
    except Exception as exc:  # noqa: BLE001
        check("A6/A7", "执行异常", False, f"{type(exc).__name__}: {str(exc)[:70]}")
        close_all(pg)

    try:
        admin_list(pg, "card")
        pg.locator("tr").nth(1).locator(".mm-op", has_text="预览").first.click()
        pg.wait_for_selector(".mpd-panel", timeout=20000)
        pg.wait_for_timeout(700)
        faces = pg.locator(".mpd-face").count()
        check("A8", "卡片预览=正/背面", faces >= 2, f"face={faces}")
        shot(pg, "A8", "卡片预览_正背面")
        close_all(pg)
    except Exception as exc:  # noqa: BLE001
        check("A8", "执行异常", False, f"{type(exc).__name__}: {str(exc)[:70]}")
        close_all(pg)


# ============================ B + D 组：上传前预览 ============================
def sec_bd(pg, big_file):
    before = counts()
    try:
        ok = open_preview(pg, "paper", "2019年北京市公务员考试")
        txt = pg.inner_text(".mpd-panel") if ok else ""
        check("D2", "无原件资料显示暂无预览内容", ok and "该类型暂无预览内容" in txt)
        shot(pg, "D2", "无原件资料_该类型暂无预览内容")
        close_all(pg)
    except Exception as exc:  # noqa: BLE001
        check("D2", "执行异常", False, f"{type(exc).__name__}: {str(exc)[:70]}")
        close_all(pg)

    try:
        pg.goto(f"{BASE}/#/admin/materials", wait_until="networkidle")
        pg.wait_for_timeout(1500)
        # 上一步可能残留格式说明弹层的遮罩（会挡住 hover），先收掉
        if pg.locator(".mfh-mask").count():
            pg.locator(".mfh-mask").click()
            pg.wait_for_timeout(400)
        # 说明：悬停打开后弹层自带一层 mask 盖住按钮（点击遮罩关闭的设计），
        # Playwright 的 hover 会因"元素被覆盖"反复重试，所以用 force=True 只发一次指针事件。
        pg.locator(".mfh-btn").first.hover(force=True)
        pg.wait_for_selector(".mfh-mask", timeout=15000)
        pg.wait_for_timeout(800)
        body = pg.inner_text("body")
        tabs = sum(1 for t in ("卡片 Excel", "讲义", "考试流程", "试卷") if t in body)
        check("D3", "「?」悬停出格式说明（弹层已展开）", tabs >= 2, f"命中关键字 {tabs}")
        shot(pg, "D3", "格式说明问号悬停")
        pg.mouse.move(8, 8)
        pg.wait_for_timeout(600)
    except Exception as exc:  # noqa: BLE001
        check("D3", "执行异常", False, f"{type(exc).__name__}: {str(exc)[:70]}")

    try:
        # 2026-11-25：入口收敛后统一走「导入资料」（原先的「＋ 上传试卷」已删除）
        pg.get_by_role("button", name="导入资料").first.click()
        pg.wait_for_selector(".mbu-panel", timeout=20000)
        pg.set_input_files(".mbu-file", [str(DOCX), str(PDF)])
        pg.wait_for_selector(".mbu-group", timeout=20000)
        pg.wait_for_timeout(500)
        groups = pg.locator(".mbu-group").count()
        prevs = pg.locator(".mbu-preview").count()
        check("B1", "上传弹窗文件列表每条带预览按钮", groups >= 2 and prevs >= 2, f"组={groups} 预览={prevs}")
        shot(pg, "B1", "上传弹窗_文件列表与预览按钮")

        pg.locator(".mbu-preview").first.click()
        pg.wait_for_selector(".mup-html", timeout=90000)
        pg.wait_for_timeout(700)
        info = pg.inner_text(".mup-info").replace("\n", " · ")
        check("B2", "上传前预览docx出正文且无页数", len(pg.inner_text(".mup-html")) > 30 and "字数" in info and "页数" not in info, info)
        shot(pg, "B2", "上传前预览_docx正文")
        pg.locator(".mup-x").click()
        pg.wait_for_timeout(300)

        pg.locator(".mbu-preview").nth(1).click()
        pg.wait_for_selector(".mup-pageimg", timeout=90000)
        pg.wait_for_timeout(1400)
        psrc = pg.locator(".mup-pageimg").get_attribute("src") or ""
        ppager = pg.inner_text(".mup-pg__now")
        check("B3", "上传前预览pdf出页图与页码", psrc.startswith("data:image") and "共" in ppager, f"{ppager} · {psrc[:20]}")
        shot(pg, "B3", "上传前预览_pdf页图")
        pg.locator(".mup-x").click()
        pg.wait_for_timeout(300)
        pg.locator(".mbu-x").click()
        pg.wait_for_timeout(700)
        check("B4", "预览不落库（表行数不变）", counts() == before, f"{before} -> {counts()}")
        shot(pg, "B4", "预览后列表无新增")
    except Exception as exc:  # noqa: BLE001
        check("B1/B2/B3/B4", "执行异常", False, f"{type(exc).__name__}: {str(exc)[:70]}")
        close_all(pg)

    try:
        # 2026-11-25：原「批量上传文章」入口已删（文章改在「导入资料」类型下拉里选）。
        # 这里改为验证"文章/试卷都在同一个通用导入窗内"，以及试卷模式的投放位。
        pg.get_by_role("button", name="导入资料").first.click()
        pg.wait_for_selector(".mbu-panel", timeout=20000)
        pg.wait_for_timeout(400)
        opts = pg.evaluate("() => [...document.querySelectorAll('.mbu-panel select option')].map(o => o.textContent.trim())")
        pg.locator(".mbu-panel select").nth(1).select_option("paper")
        pg.wait_for_timeout(400)
        place = pg.locator(".mbu-place").count()
        answer = pg.locator(".mbu-answer").count()
        check(
            "B5",
            "导入资料含 讲义/试卷/文章，选试卷出投放位+答案块",
            all(t in opts for t in ("讲义", "试卷", "文章")) and place >= 1 and answer >= 1,
            f"类型={'/'.join(opts)} 投放位={place} 答案块={answer}",
        )
        shot(pg, "B5", "导入资料_试卷模式含投放位与答案块")
        pg.locator(".mbu-x").click()
        pg.wait_for_timeout(400)
    except Exception as exc:  # noqa: BLE001
        check("B5", "执行异常", False, f"{type(exc).__name__}: {str(exc)[:70]}")
        close_all(pg)

    try:
        # 2026-11-25（需求②）：卡片导入弹窗的「下载模板」
        pg.get_by_role("button", name="批量导入卡片").first.click()
        pg.wait_for_selector(".cxu-body", timeout=20000)
        pg.wait_for_timeout(500)
        btn = pg.get_by_role("button", name="下载模板")
        tpl_path = Path(__file__).resolve().parent / "shots-up" / "accept_tpl.xlsx"
        tpl_path.parent.mkdir(parents=True, exist_ok=True)
        with pg.expect_download(timeout=30000) as dl:
            btn.first.click()
        dl.value.save_as(str(tpl_path))
        from openpyxl import load_workbook

        wb = load_workbook(tpl_path, read_only=True, data_only=True)
        ws = wb.active
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        wb.close()
        headers = [str(c).strip() for c in (rows[0] if rows else []) if c is not None]
        check(
            "B6",
            "卡片弹窗可下载只有表头的模板",
            btn.count() >= 1 and headers == ["正面", "背面", "分类", "考点", "封面"] and len(rows) == 1,
            f"{'/'.join(headers)} · 表行数={len(rows)}",
        )
        shot(pg, "B6", "卡片弹窗_下载模板按钮")
        pg.locator(".cxu-x").first.click()
        pg.wait_for_timeout(400)
    except Exception as exc:  # noqa: BLE001
        check("B6", "执行异常", False, f"{type(exc).__name__}: {str(exc)[:70]}")
        close_all(pg)

    try:
        pg.get_by_role("button", name="导入资料").first.click()
        pg.wait_for_selector(".mbu-panel", timeout=20000)
        pg.set_input_files(".mbu-file", [str(big_file)])
        pg.wait_for_timeout(600)
        if pg.locator(".mbu-preview").count():
            pg.locator(".mbu-preview").first.click()
            pg.wait_for_selector(".mup-error", timeout=30000)
            err = pg.inner_text(".mup-error")
            check("D4", "超过10MB给出提示", "10MB" in err, err[:50])
            pg.locator(".mup-x").click()
        else:
            check("D4", "超过10MB给出提示", False, "选文件阶段就被拦下（无预览按钮）")
        shot(pg, "D4", "超过10MB提示")
        pg.locator(".mbu-x").click()
        pg.wait_for_timeout(300)
    except Exception as exc:  # noqa: BLE001
        check("D4", "执行异常", False, f"{type(exc).__name__}: {str(exc)[:70]}")
        close_all(pg)


# ============================ C 组 + D1：学生端三端 ============================
def sec_cd(b, stu, stu_state):
    # 电脑
    pc = page_for(b, 1440, 900, st=stu_state)
    try:
        pc.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
        pc.wait_for_timeout(2500)
        check("C1-1a", "电脑端能打开讲义148", stu_open(pc, "2016年多省（市、区）公务员联考"))
        pc.wait_for_selector(".mdv-html", timeout=90000)
        pc.wait_for_timeout(700)
        check("C1-1", "电脑端讲义出正文", len(pc.inner_text(".mdv-html")) > 50, f"{len(pc.inner_text('.mdv-html'))} 字")
        shot(pc, "C1-1", "学生电脑_讲义148在线查看")
        close_all(pc)

        check("C1-2a", "电脑端能打开试卷127", stu_open(pc, "2024年国家公务员考试"))
        pc.wait_for_selector(".mdv-pageimg", timeout=90000)
        pc.wait_for_timeout(1400)
        check("C1-2", "电脑端试卷出页图", "共 29 页" in pc.inner_text(".mdv-pg__now"), pc.inner_text(".mdv-pg__now"))
        shot(pc, "C1-2", "学生电脑_试卷127在线查看")
        close_all(pc)

        cards = pc.locator(".mp-card").filter(has_text="2016年多省（市、区）公务员联考")
        target = None
        for i in range(cards.count()):
            if cards.nth(i).locator("button", has_text="阅读全文").count():
                target = cards.nth(i)
                break
        if target is None:
            check("C1-3", "电脑端文章131双Tab且出正文", False, "找不到文章卡片")
        else:
            target.locator("button", has_text="阅读全文").first.click()
            pc.wait_for_selector(".mp-modal", timeout=20000)
            pc.wait_for_timeout(1000)
            tabs = pc.locator(".mp-reader-tab").count()
            body = len(pc.inner_text(".mp-article")) if pc.locator(".mp-article").count() else 0
            check("C1-3", "电脑端文章131双Tab且出正文", tabs == 2 and body > 500, f"tabs={tabs} 正文={body}")
            shot(pc, "C1-3", "学生电脑_文章131双Tab")
            close_all(pc)
    except Exception as exc:  # noqa: BLE001
        check("C1组", "执行异常", False, f"{type(exc).__name__}: {str(exc)[:70]}")
        close_all(pc)

    # D1 未上架不可见
    try:
        h = {"Authorization": "Bearer " + stu["access_token"]}
        r1 = requests.get(f"{API}/api/materials/121", headers=h, timeout=15)
        r2 = requests.get(f"{API}/api/materials/122", headers=h, timeout=15)
        pc.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
        pc.wait_for_timeout(2000)
        txt = pc.inner_text("body")
        check("D1", "未上架资料学生不可见", r1.status_code == 404 and r2.status_code == 404
              and "04_讲义_正常" not in txt and "2026公专样章" not in txt,
              f"121->{r1.status_code} 122->{r2.status_code}")
        shot(pc, "D1", "学生端不出现未上架资料")
    except Exception as exc:  # noqa: BLE001
        check("D1", "执行异常", False, f"{type(exc).__name__}: {str(exc)[:70]}")

    # 平板
    tb = page_for(b, 820, 1180, dsf=1.2, st=stu_state)
    try:
        tb.goto(f"{BASE}/#/tablet/materials", wait_until="networkidle")
        tb.wait_for_timeout(2000)
        landing = tb.url.split("#")[-1]
        tb.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
        tb.wait_for_timeout(2200)
        check("C2-1a", "平板落点=电脑页", landing.startswith("/materials"), landing)
        check("C2-1b", "平板能打开讲义148", stu_open(tb, "2016年多省（市、区）公务员联考"))
        tb.wait_for_selector(".mdv-html", timeout=90000)
        tb.wait_for_timeout(700)
        w = tb.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
        check("C2-1", "平板讲义出正文且不横向溢出", len(tb.inner_text(".mdv-html")) > 50 and w[0] <= w[1] + 2, f"scrollW={w[0]} winW={w[1]}")
        shot(tb, "C2-1", "学生平板_讲义在线查看")
        close_all(tb)

        check("C2-2a", "平板能打开试卷127", stu_open(tb, "2024年国家公务员考试"))
        tb.wait_for_selector(".mdv-pageimg", timeout=90000)
        tb.wait_for_timeout(1400)
        check("C2-2", "平板试卷出页图", "共 29 页" in tb.inner_text(".mdv-pg__now"))
        shot(tb, "C2-2", "学生平板_试卷在线查看")
        close_all(tb)
    except Exception as exc:  # noqa: BLE001
        check("C2组", "执行异常", False, f"{type(exc).__name__}: {str(exc)[:70]}")
        close_all(tb)

    # 手机
    mb = page_for(b, 390, 844, mobile=True, dsf=2.0, st=stu_state)
    try:
        mb.goto(f"{BASE}/#/mobile/materials?subject=gongzhuan&type=paper", wait_until="networkidle")
        mb.wait_for_timeout(2500)
        check("C3-1a", "手机端试卷卡有在线阅读", stu_open(mb, "2024年国家公务员考试"))
        mb.wait_for_selector(".mdv-pageimg", timeout=90000)
        mb.wait_for_timeout(1400)
        check("C3-1", "手机端试卷出页图", "共 29 页" in mb.inner_text(".mdv-pg__now"))
        shot(mb, "C3-1", "学生手机_试卷在线查看")

        def metrics():
            return mb.evaluate("""() => {
              const img = document.querySelector('.mdv-pageimg');
              const val = document.querySelector('.mdv-zoom__val');
              return { label: val ? val.textContent.trim() : null,
                       imgW: img ? Math.round(img.getBoundingClientRect().width) : 0 };
            }""")

        m0 = metrics()
        mb.locator(".mdv-zoom__btn").nth(1).click()
        mb.locator(".mdv-zoom__btn").nth(1).click()
        mb.wait_for_timeout(600)
        m1 = metrics()
        check("C3-3", "手机端放大到150%", m1["label"] == "150%" and m1["imgW"] > m0["imgW"], f"{m0['imgW']}px → {m1['imgW']}px")
        shot(mb, "C3-3", "学生手机_放大150%")

        # toggleZoom 语义：>1x 时双击回 100%，==1x 时双击到 200% → 先复位再双击
        mb.locator(".mdv-zoom__reset").click()
        mb.wait_for_timeout(400)
        mb.locator(".mdv-pagebox").dblclick()
        mb.wait_for_timeout(600)
        m2 = metrics()
        check("C3-4", "双击放大到200%", m2["label"] == "200%", f"{m2['imgW']}px")
        shot(mb, "C3-4", "学生手机_双击放大200%")
        close_all(mb)

        mb.goto(f"{BASE}/#/mobile/materials?subject=gongzhuan&type=lecture", wait_until="networkidle")
        mb.wait_for_timeout(2200)
        check("C3-2a", "手机端讲义卡有在线阅读", stu_open(mb, "2016年多省（市、区）公务员联考"))
        mb.wait_for_selector(".mdv-html", timeout=90000)
        mb.wait_for_timeout(700)
        check("C3-2", "手机端讲义出正文", len(mb.inner_text(".mdv-html")) > 50)
        shot(mb, "C3-2", "学生手机_讲义在线查看")
        close_all(mb)
    except Exception as exc:  # noqa: BLE001
        check("C3组", "执行异常", False, f"{type(exc).__name__}: {str(exc)[:70]}")
        close_all(mb)


def make_state(tok, username):
    """前端 `__VTJ_AUTH_STATE__` 的形状：token / refreshToken / username / loginTime(ms)。"""
    return {
        "token": tok["access_token"],
        "refreshToken": tok.get("refresh_token"),
        "username": username,
        "loginTime": int(time.time() * 1000),
    }


def main():
    admin = login("cbrycc", "cbrycc")
    stu = login("202516001", "test123456")
    AUTH.update(make_state(admin, "cbrycc"))
    stu_state = make_state(stu, "202516001")
    before = counts()

    big = TMP / "big_11mb.docx"
    if not big.exists() or big.stat().st_size < 11 * 1024 * 1024:
        with open(big, "wb") as fh:
            fh.write(b"PK\x03\x04")
            fh.write(b"\0" * (11 * 1024 * 1024))

    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-gpu"])
        adm = page_for(b, 1440, 900)
        print("== A 组 ==")
        sec_a(adm)
        print("== B / D2-D4 组 ==")
        sec_bd(adm, big)
        print("== C 组 + D1 ==")
        sec_cd(b, stu, stu_state)
        b.close()

    after = counts()
    total = len(RES)
    passed = sum(1 for r in RES if r[2])
    print(f"\n库行数：开始 {before} → 结束 {after}（B4 自证用）")
    print(f"\n{'='*66}\n验收结果：{passed}/{total}\n{'='*66}")
    for code, name, ok, detail in RES:
        print(f"  {'✅' if ok else '❌'} {code:<9} {name}" + (f"  [{detail}]" if detail else ""))
    print(f"\n截图目录：{OUT}（{len(list(OUT.glob('*.png')))} 张）")
    return 0 if passed == total else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(2)
