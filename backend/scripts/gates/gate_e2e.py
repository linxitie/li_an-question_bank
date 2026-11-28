#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""E2E 门禁：把"自本周一（2026-11-23）以来所有新增功能"的验收脚本串起来跑。

为什么单独一层而不是塞进 L0–L7：
    L0–L7 是**静态/契约**门禁（红线、解析、匹配、API 契约、模块化、底座一致性），
    全部秒级；而 e2e 是 Playwright 真跑界面 + 写库，合计 8–12 分钟，还会动数据库。
    混进去会让 `gate_all.py --quick` 变慢十几倍，也会让"门禁挂了"分不清是契约问题还是界面问题。

用法（由 gate_all.py 透传）：
    python scripts/gates/gate_e2e.py            # 跑全部 e2e（默认）
    python scripts/gates/gate_e2e.py --list     # 只列出清单
    python scripts/gates/gate_e2e.py --only accept_materials_1 accept_req1_4

设计约束：
    · 每个脚本都必须自带"测试数据清理"（本仓库的约定），否则会污染体检基线；
    · 脚本入库在 `backend/tests/e2e/`（2026-11-27 迁入），找不到时回退仓库根的 `_run/`；
    · 任一脚本非 0 退出 → 本门禁 FAIL，并把该脚本输出的最后几行打出来。
"""
import os
import subprocess
import sys
import time

BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
WORKSPACE_ROOT = os.path.abspath(os.path.join(BACKEND_ROOT, '..'))
# 用例脚本位置（2026-11-27 起入库到 backend/tests/e2e/）。
# 为什么迁移：原先放在仓库根的 _run/，而 _run/ 被 .gitignore 忽略，
# 换机或清理后这 22 个验收脚本就会丢；它们其实是门禁的固定组成部分。
E2E_DIR = os.path.join(BACKEND_ROOT, 'tests', 'e2e')
# 兼容旧位置：入库目录里没有时回退到 _run/（过渡期用，日后可删）
RUN_DIR = os.path.join(WORKSPACE_ROOT, '_run')


def _case_path(name: str) -> str:
    """返回用例脚本路径，优先入库目录。"""
    p = os.path.join(E2E_DIR, name + '.py')
    return p if os.path.isfile(p) else os.path.join(RUN_DIR, name + '.py')

# 覆盖 2026-11-23（本周一）以来新增功能的最小闭环集合。
# 命名即脚本名（不含 .py）；顺序按"数据准备 → 主链路 → 边界"排，失败时先看到最贵的。
CASES = [
    # 四条需求 + 资料库主回归
    'accept_materials_1',
    'accept_req1_4',
    # 需求 2/3/4 后端、需求 1–4 界面
    'verify_req234_backend',
    'verify_req1234_ui',
    # 回收站：删除时间 / 7 天定时清理
    'verify_delete_deleted_at',
    'verify_purge_job',
    # 答案：管理端补答案 + 缺口回报
    'verify_admin_answer_flow',
    # D84：上传缺答案拦截 / 改答案补建 / 解析删题 / 解析留原件
    'verify_d84_ab',
    'verify_d84_ui',
    'verify_upload_drop_ui',
    'verify_parse_drop_ui',
    'verify_parse_stores_file',
    'verify_parse_file_preview_ui',
    # 真实文件建卷 + 就地升级
    'verify_real_paper_fix',
    # 答题页选项不再重复字母
    'verify_option_label_dup',
    # D79 入口收敛 + D93 判断题渲染
    'verify_d79_d93_ui',
    # D82 手机端私有资料库（「我的」入口 + 私有卷进入考试 + 回收站）
    'verify_d82_mobile_mine',
    # D86 一键改传资料试卷
    'verify_d86_retry_material',
    # 交卷判分闭环（2026-11-27 修 P0 后新增）
    'verify_submit_scoring',
    # 2026-11-27 两个 P0 回归：答案覆盖（第 27 题类）+ 开始考试不再 500
    'verify_answer_coverage_q27',
    'verify_start_routes',
    'verify_start_exam_ui',
    # 2026-11-27 选中选项后圆圈变实心蓝圆
    'verify_option_marker_filled',
    # 2026-11-27 E5 契约（建卡必须回 material_id）+ 广西卷补答案后可考
    'verify_my_create_contract',
    'verify_gx_paper_ready',
    # 2026-11-27 试卷详情三种 mode（exam 模式曾 500，且必须不泄露答案）
    'verify_paper_detail_modes',
    # 2026-11-27 解析建卷 docx/pdf 双格式（原来 PDF 答案必失败）
    'verify_parse_dual_format',
    # 2026-11-27 46 套真卷体检：6 种答案格式 + 2 种题本排版必须抽得出内容
    'verify_answer_formats_real',
    # 2026-11-27 试卷科目收敛：三端考试试卷不再出现「申论」
    'verify_no_shenlun_for_papers',
    # 2026-11-27 判断题自动挂 A/B 双选项 + 缺答案不允许建卷
    'verify_judge_options_and_coverage',
    # 2026-11-27 T107 扫描件（图片型 PDF）OCR：学生/教师与管理员两条链路
    'verify_ocr_scan_pdf',
    # 上传功能实测（2019 广东卷）
    'verify_upload_feature_guangdong',
    # 三步解析建卷（学生/教师）
    'verify_t72s',
    'verify_t70',
]


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except (AttributeError, ValueError):
        pass

    only = None
    if '--only' in sys.argv:
        idx = sys.argv.index('--only')
        only = set(sys.argv[idx + 1:])

    cases = [c for c in CASES if (only is None or c in only)]
    if '--list' in sys.argv:
        for c in cases:
            exists = os.path.isfile(_case_path(c))
            print(f'  {"OK " if exists else "MISS"} {c}')
        return 0

    child_env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1')
    results = []
    for name in cases:
        path = _case_path(name)
        if not os.path.isfile(path):
            results.append((name, 'MISS', 0.0))
            print(f'  MISS  {name}  (tests/e2e 与 _run 都没有 {name}.py)')
            continue
        t0 = time.time()
        r = subprocess.run([sys.executable, path], capture_output=True, text=True,
                           encoding='utf-8', errors='replace', cwd=WORKSPACE_ROOT, env=child_env)
        elapsed = time.time() - t0
        status = 'PASS' if r.returncode == 0 else 'FAIL'
        results.append((name, status, round(elapsed, 1)))
        tail = [ln for ln in (r.stdout or '').strip().split('\n') if ln.strip()]
        total = next((ln for ln in reversed(tail)
                      if '合计' in ln or '验收结果' in ln), '')
        print(f'  {status}  {name}  ({elapsed:.1f}s)  {total.strip()}')
        if r.returncode != 0:
            # 先给"哪一条断言失败"——比尾部几行更能定位问题
            bad_lines = [ln for ln in tail if ('❌' in ln or '[FAIL]' in ln)]
            for line in bad_lines[:8]:
                print(f'       {line.strip()}')
            # 没有断言失败却没通过 = 脚本中途异常退出，把异常栈打出来
            if not bad_lines:
                err = [ln for ln in (r.stderr or '').strip().split('\n') if ln.strip()]
                for line in err[-12:]:
                    print(f'       [stderr] {line}')
                for line in tail[-4:]:
                    print(f'       [stdout] {line.strip()}')

    bad = [n for n, s, _ in results if s != 'PASS']
    print(f'\nE2E: {len(results) - len(bad)}/{len(results)} 通过' + (f'；失败: {bad}' if bad else ''))
    return 0 if not bad else 1


if __name__ == '__main__':
    sys.exit(main())
