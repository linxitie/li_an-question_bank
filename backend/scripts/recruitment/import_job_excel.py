#!/usr/bin/env python3
"""Excel 岗位明细导入（先支持 test_jobs.xlsx，默认 dry-run）。

用法（在 backend 目录）：
    python -m scripts.recruitment.import_job_excel --xlsx data/test_jobs.xlsx
    python -m scripts.recruitment.import_job_excel --xlsx data/test_jobs.xlsx --apply

每一行 Excel 生成一条 PolicePost，不使用 LLM。
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import pandas as pd
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.models import PolicePost

SOURCE_PREFIX = "excel:"
DEFAULT_CATEGORY = "公安招警"
# 公告附件既可能是直接的职位表，也可能是打包了职位表的 zip/rar。
# 广东等省份把「附件1-5」整体打包为 zip，只匹配 xls/xlsx 会漏掉岗位表。
_ATTACHMENT_SUFFIX_RE = re.compile(r"\.(?:xlsx|xls|zip|rar)(?:\?|$)", re.IGNORECASE)
# 下载网关链接（如 /api-gateway/.../download?fileUrl=xxx）的 URL 不含扩展名，
# 但 <a download="职位表.xlsx"> 或锚文本里有文件名；用宽松正则识别这类线索。
_ATTACHMENT_NAME_RE = re.compile(r"\.(?:xlsx|xls|zip|rar)(?!\w)", re.IGNORECASE)
_ATTACHMENT_HREF_RE = re.compile(
    r"""href\s*=\s*["']([^"']+?\.(?:xlsx|xls|zip|rar)(?:\?[^"']*)?)["']""",
    re.IGNORECASE,
)
_MAX_UNPACK_BYTES = 100 * 1024 * 1024

HEADER_ALIASES = {
    # 各省表头用词差异很大：广东用「招考单位/招考职位/录用人数」，
    # 山东用「招聘单位/岗位名称」，必须都覆盖，否则整张职位表会被跳过。
    "employer": (
        "招考单位", "招录单位", "招聘单位", "单位名称", "用人单位",
        "招录机关", "招考部门", "招录部门", "招聘部门", "主管单位",
        # 山东事业单位岗位汇总表用「事业单位」；浙江 2027 职位表用「招录机关名称」。
        "事业单位", "事业单位名称", "招聘事业单位", "招聘单位名称",
        "招录机关名称", "招录单位名称", "机关名称", "招考单位名称",
    ),
    "job_name": ("招考职位", "招录职位", "岗位名称", "职位名称", "岗位", "职位", "招聘岗位"),
    "job_code": ("职位代码", "岗位代码", "岗位编号", "职位编号"),
    "education_req": ("学历要求", "学历", "最低学历"),
    "major_req": (
        "专业要求", "本科专业名称及代码", "研究生专业名称及代码",
        "专业", "专业条件", "所学专业",
        "专业/学科方向", "专业学科方向", "学科方向", "专业方向",
    ),
    "political_req": ("政治面貌", "政治条件"),
    "plan_count": (
        "录用人数", "招考人数", "招录人数", "招聘人数", "计划人数", "人数",
        "考录人数", "招录计划数", "招聘计划数", "录用计划数",
    ),
    "region": ("考区", "地区", "工作地点", "招录地区", "地点"),
    "province": ("省份", "省", "省区市"),
    "city": ("城市", "市", "地市"),
    "age_req": ("年龄要求", "年龄"),
    "sex_require": ("性别要求", "性别"),
    "grassroots_years": ("基层工作经历", "基层工作年限", "基层年限"),
    "other_req": ("其他要求", "备注", "其他条件"),
    "category": ("考试类型", "岗位类别", "招考类型", "类别"),
    "official_url": ("来源链接", "公告链接", "原文链接", "网址", "URL"),
    "registration_start": ("报名开始", "报名开始时间", "报名起始"),
    "registration_end": ("报名截止", "报名截止时间", "截止日期"),
    "fresh_grad_req": ("应届要求", "应届生要求", "是否限应届毕业生报考"),
    "physical_req": ("体能要求", "体检要求", "体能/体检"),
}


def extract_excel_links(html: str, base_url: str) -> list[str]:
    """从公告 HTML 提取岗位表附件绝对链接，供公告爬虫接入。

    返回 xls/xlsx 以及可能内含职位表的 zip/rar 附件。用 BeautifulSoup 解析
    <a href>，并叠加正则兜底（应对服务端拼接、属性顺序异常等脏 HTML）；
    同时过滤 javascript:/mailto:/锚点，并去重且保持页面顺序。

    不少政务站点（如浙江 zjks.com）把职位表放在下载网关后面，
    href 形如 /api-gateway/.../download?fileUrl=xxx，URL 里没有 .xlsx，
    文件名只出现在 download 属性或锚文本中。这类链接同样要收进来，
    真实后缀由下载器根据响应 Content-Type / 文件魔数判定。
    """
    candidates: list[tuple[str, str]] = []
    soup = BeautifulSoup(html or "", "html.parser")
    for anchor in soup.find_all("a", href=True):
        hint = " ".join(
            part
            for part in (str(anchor.get("download") or ""), anchor.get_text(" ", strip=True))
            if part
        )
        candidates.append((str(anchor["href"]), hint))
    # 正则兜底只有 href，没有文件名线索。
    candidates.extend(
        (match.group(1), "") for match in _ATTACHMENT_HREF_RE.finditer(html or "")
    )

    links: list[str] = []
    seen: set[str] = set()
    for raw, hint in candidates:
        href = html_lib.unescape(raw.strip())
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        url = urljoin(base_url, href)
        has_suffix = _ATTACHMENT_SUFFIX_RE.search(urlparse(url).path)
        has_name_hint = _ATTACHMENT_NAME_RE.search(hint)
        if not has_suffix and not has_name_hint:
            continue
        if url in seen:
            continue
        seen.add(url)
        links.append(url)
    return links


def _is_excel_name(name: str) -> bool:
    normalized = name.replace("\\", "/")
    if normalized.startswith("__MACOSX/") or "/." in normalized or normalized.startswith("."):
        return False
    return normalized.lower().endswith((".xls", ".xlsx"))


def _find_rar_tar() -> str | None:
    """寻找能解 RAR 的 bsdtar；Windows 10+ 自带 tar.exe 即 bsdtar。"""
    candidates: list[str] = []
    if os.name == "nt":
        candidates.append(
            str(Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32" / "tar.exe")
        )
    candidates.extend(("bsdtar", "tar"))
    for candidate in candidates:
        binary = candidate if Path(candidate).is_absolute() else shutil.which(candidate)
        if not binary or not Path(binary).exists():
            continue
        try:
            probe = subprocess.run(
                [binary, "--version"], capture_output=True, timeout=10
            )
        except Exception:
            continue
        text = (probe.stdout + probe.stderr).decode("utf-8", "replace").lower()
        # GNU tar 不支持 RAR，必须确认是 libarchive 的 bsdtar
        if "bsdtar" in text or "libarchive" in text:
            return binary
    return None


def _read_rar_members(path: Path, warnings: list[str] | None) -> list[tuple[str, bytes]]:
    """优先用 rarfile + unrar，失败时回退到系统 bsdtar 解 RAR5。"""
    errors: list[str] = []
    result: list[tuple[str, bytes]] = []
    try:
        import rarfile  # type: ignore[import-not-found]

        with rarfile.RarFile(path) as archive:
            for info in archive.infolist():
                if info.isdir() or not _is_excel_name(info.filename):
                    continue
                result.append((info.filename, archive.read(info)))
        if result:
            return result
        errors.append("rarfile: 未列出 Excel 成员，尝试 bsdtar")
    except Exception as exc:
        errors.append(f"rarfile: {type(exc).__name__}: {exc}")

    tar_binary = _find_rar_tar()
    if not tar_binary:
        if warnings is not None:
            warnings.append(
                "无法解压 rar：未找到 unrar 或 bsdtar；Windows 请使用系统 tar.exe，"
                "或安装 7-Zip 并配置 unrar 工具"
            )
        return []

    # 不依赖压缩包内文件名编码：整包解到临时目录，再按扩展名收集 Excel
    temp_dir = Path(tempfile.mkdtemp(prefix="recruitment_rar_"))
    try:
        proc = subprocess.run(
            [tar_binary, "-xf", str(path), "-C", str(temp_dir)],
            capture_output=True,
            timeout=120,
        )
        if proc.returncode != 0:
            message = proc.stderr.decode("utf-8", "replace").strip()[:200]
            errors.append(f"bsdtar: {message or 'extract failed'}")
        result = []
        for item in temp_dir.rglob("*"):
            if not item.is_file() or not _is_excel_name(item.name):
                continue
            try:
                item.resolve().relative_to(temp_dir.resolve())
            except ValueError:
                continue
            result.append((item.name, item.read_bytes()))
        return result
    except Exception as exc:
        errors.append(f"bsdtar: {type(exc).__name__}: {exc}")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    if warnings is not None:
        warnings.append("rar 解压失败：" + "; ".join(errors)[:300])
    return []


def extract_excel_files(
    path: Path, warnings: list[str] | None = None
) -> list[Path]:
    """把已下载的附件展开为可直接读取的 Excel 文件列表。

    - xls/xlsx：原样返回；
    - zip：解包其中的 xls/xlsx（自动跳过 macOS 元数据与隐藏文件）；
    - rar：rarfile 不可用时回退到系统 bsdtar（Windows 自带 tar.exe 支持 RAR5）。
    """
    suffix = path.suffix.lower()
    if suffix in (".xls", ".xlsx"):
        return [path]
    if suffix not in (".zip", ".rar"):
        return []

    members: list[tuple[str, bytes]] = []
    if suffix == ".zip":
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                if not _is_excel_name(info.filename):
                    continue
                members.append((info.filename, archive.read(info)))
    else:
        members = _read_rar_members(path, warnings)
        if not members and warnings is not None:
            warnings.append(f"rar 包内没有可导入的 xls/xlsx: {path.name}")

    target_dir = path.with_name(path.stem + "_unpacked")
    target_dir.mkdir(parents=True, exist_ok=True)
    result: list[Path] = []
    total = 0
    for name, payload in members:
        total += len(payload)
        if total > _MAX_UNPACK_BYTES:
            break
        safe_name = Path(name.replace("\\", "/")).name
        if not safe_name or safe_name in {".", ".."}:
            continue
        target = target_dir / safe_name
        target.write_bytes(payload)
        result.append(target)
    return result


def import_attachment(
    db: Session,
    path: Path,
    *,
    apply: bool = False,
    recruitment_id: int | None = None,
    official_url: str | None = None,
    source_name: str | None = None,
) -> dict[str, Any]:
    """导入单个公告附件（Excel 或内含 Excel 的压缩包），汇总多个工作表结果。"""
    warnings: list[str] = []
    excel_files = extract_excel_files(path, warnings)
    report: dict[str, Any] = {
        "file": str(path),
        "excel_files": len(excel_files),
        "rows": 0,
        "inserted": 0,
        "duplicates": 0,
        "skipped": 0,
        # 解包失败也要在采集报告里可见，避免 rar 被静默跳过
        "errors": list(warnings),
    }
    if not excel_files:
        report["errors"].append(f"未发现可导入的 Excel: {path.name}")
        return report
    for excel_file in excel_files:
        one = import_workbook(
            db,
            excel_file,
            apply=apply,
            recruitment_id=recruitment_id,
            official_url=official_url,
            source_name=source_name,
        )
        for key in ("rows", "inserted", "duplicates", "skipped"):
            report[key] += one.get(key, 0)
        report["errors"].extend(one.get("errors", []))
    return report


def _normal_header(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).replace("\n", "")


def _field_for_header(normalized: str) -> str | None:
    """把单个表头文本映射到字段名。

    先精确匹配；再允许列名带括号/前缀，例如「招聘人数（人）」含「招聘人数」、
    「大学本科专业要求」含「专业要求」。短别名（如「人数」「专业」）不参与
    包含匹配，避免把无关列误认成岗位条件。
    """
    if not normalized:
        return None
    for field, aliases in HEADER_ALIASES.items():
        if any(_normal_header(alias) == normalized for alias in aliases):
            return field
    for field, aliases in HEADER_ALIASES.items():
        for alias in aliases:
            key = _normal_header(alias)
            if len(key) >= 3 and key in normalized:
                return field
    return None


def _header_map(columns: list[Any]) -> dict[str, str]:
    result: dict[str, str] = {}
    for column in columns:
        field = _field_for_header(_normal_header(column))
        if field and field not in result:
            result[field] = str(column)
    return result


# 广东 21 地市：职位表常把地市填进「省份」列，入库前归一化为省份，地市移入 city。
_CITY_TO_PROVINCE = {
    **{city: "广东" for city in (
        "广州", "深圳", "珠海", "汕头", "佛山", "韶关", "河源", "梅州", "惠州",
        "汕尾", "东莞", "中山", "江门", "阳江", "湛江", "茂名", "肇庆", "清远",
        "潮州", "揭阳", "云浮",
    )},
}


def _normalize_province(province: str, city: str) -> tuple[str, str]:
    """把误填进省份列的地市名归一化为省份，原地市补入 city。"""
    value = (province or "").strip()
    target = _CITY_TO_PROVINCE.get(value)
    if target:
        return target, (city or "").strip() or value
    return value, city


def _province_from_source(source_name: str | None) -> str:
    """职位表没有地区列时，从来源名（如「浙江人事考试网:附件」）推断省份。

    否则浙江等职位表入库后 province 为空，雷达里仍看不出是哪个省。
    """
    if not source_name:
        return ""
    head = re.split(r"人事考试|人力资源|公务员局", source_name, maxsplit=1)[0]
    head = head.strip(":：/ ")
    return head[:20] if 2 <= len(head) <= 12 else ""


def _text(value: Any) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return str(value).strip()


def _int(value: Any) -> int | None:
    text = _text(value)
    if not text or text in {"无", "不限", "不要求"}:
        return 0 if text == "无" else None
    match = re.search(r"\d+", text)
    return int(match.group()) if match else None


def _row_value(row: pd.Series, mapping: dict[str, str], field: str) -> str:
    column = mapping.get(field)
    return _text(row[column]) if column else ""


def _read_job_frames(xlsx: Path) -> list[tuple[pd.DataFrame, dict[str, str], int]]:
    """在工作簿各 sheet 的前若干行中定位「招录单位 + 岗位名称」表头。

    官方职位表常在首行放标题、表头位于第 2~3 行；只读第一行会漏掉整张表。
    """
    book = pd.ExcelFile(xlsx)
    required = {"employer", "job_name"}
    found: list[tuple[pd.DataFrame, dict[str, str], int]] = []
    for sheet in book.sheet_names:
        raw = pd.read_excel(book, sheet_name=sheet, header=None, dtype=str).fillna("")
        if raw.empty:
            continue
        for header_index in range(min(10, len(raw))):
            mapping = _header_map(list(raw.iloc[header_index].tolist()))
            if not required.issubset(mapping):
                continue
            frame = pd.read_excel(
                book, sheet_name=sheet, header=header_index, dtype=str
            ).fillna("")
            # 双层表头：天津等地的「计划表」第一行是「招聘单位/招聘岗位/
            # 招聘条件」大类，第二行才写「岗位名称/学历/专业/年龄/政治面貌」。
            # 按列位置把第二行的字段补进 mapping，列名用 frame 的真实列名，
            # 否则整张表的岗位条件（学历、专业、年龄）都会读成空。
            if header_index + 1 < len(raw):
                second_row = list(raw.iloc[header_index + 1].tolist())
                for position, value in enumerate(second_row):
                    if position >= len(frame.columns):
                        break
                    field = _field_for_header(_normal_header(value))
                    if field and field not in mapping:
                        mapping[field] = frame.columns[position]
            found.append((frame, mapping, header_index))
            break
    return found


def import_workbook(
    db: Session,
    xlsx: Path,
    *,
    apply: bool = False,
    recruitment_id: int | None = None,
    official_url: str | None = None,
    source_name: str | None = None,
) -> dict[str, Any]:
    source = (
        f"{SOURCE_PREFIX}{recruitment_id}"
        if recruitment_id is not None
        else f"{SOURCE_PREFIX}{xlsx.name}"
    )
    # 实际写库用的是 source_name（如「广东人事考试网:附件」）。
    # 去重查询必须用它，否则每次导入都查不到已存在行，整张职位表被重复写入。
    stored_source = source_name or source
    report: dict[str, Any] = {
        "file": str(xlsx),
        "apply": apply,
        "rows": 0,
        "inserted": 0,
        "duplicates": 0,
        "skipped": 0,
        "errors": [],
        "samples": [],
    }
    frames = _read_job_frames(xlsx)
    if not frames:
        report["errors"].append(
            f"跳过非岗位表附件（未找到招录单位/招聘单位与岗位名称/职位名称表头）: {xlsx.name}"
        )
        return report

    for frame, mapping, header_index in frames:
        for index, row in frame.iterrows():
            report["rows"] += 1
            employer = _row_value(row, mapping, "employer")
            job_name = _row_value(row, mapping, "job_name")
            if not employer or not job_name:
                report["skipped"] += 1
                continue
            job_code = _row_value(row, mapping, "job_code") or None
            exists = (
                db.query(PolicePost)
                .filter(
                    PolicePost.source == stored_source,
                    PolicePost.employer == employer,
                    PolicePost.job_name == job_name,
                    PolicePost.job_code == job_code,
                )
                .first()
            )
            if exists:
                report["duplicates"] += 1
                continue
            region = _row_value(row, mapping, "region")
            province = (
                _row_value(row, mapping, "province")
                or region
                or _province_from_source(source_name)
            )
            city = _row_value(row, mapping, "city")
            # 归一化：地市名误填进省份列时改为省份，原地市补入 city
            province, city = _normalize_province(province, city)
            excel_row = int(index) + header_index + 2
            values = {
                "job_name": job_name[:200],
                "employer": employer[:200],
                "job_code": job_code[:100] if job_code else None,
                "province": province[:50] or None,
                "city": city[:50] or None,
                "category": (_row_value(row, mapping, "category") or DEFAULT_CATEGORY)[:50],
                "plan_count": _int(_row_value(row, mapping, "plan_count")),
                "education_req": _row_value(row, mapping, "education_req")[:200] or None,
                "major_req": _row_value(row, mapping, "major_req") or None,
                "political_req": _row_value(row, mapping, "political_req")[:50] or None,
                "fresh_grad_req": _row_value(row, mapping, "fresh_grad_req")[:50] or None,
                "grassroots_years": _int(_row_value(row, mapping, "grassroots_years")),
                "age_req": _row_value(row, mapping, "age_req")[:100] or None,
                "sex_require": _row_value(row, mapping, "sex_require")[:20] or None,
                "physical_req": _row_value(row, mapping, "physical_req") or None,
                "other_req": _row_value(row, mapping, "other_req") or None,
                "registration_start": _row_value(row, mapping, "registration_start")[:20] or None,
                "registration_end": _row_value(row, mapping, "registration_end")[:20] or None,
                "official_url": _row_value(row, mapping, "official_url") or official_url,
                "source": stored_source,
                "recruitment_id": recruitment_id,
                "parse_status": "parsed",
                "parse_confidence": 1.0,
                "status": 1,
                "evidence_json": {
                    "excel_row": excel_row,
                    "headers": {field: column for field, column in mapping.items()},
                },
            }
            if len(report["samples"]) < 5:
                report["samples"].append(
                    {"row": excel_row, "job_name": job_name, "employer": employer}
                )
            if apply:
                db.add(PolicePost(**values))
                report["inserted"] += 1
    if apply and report["inserted"]:
        db.commit()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Excel 岗位明细导入")
    parser.add_argument("--xlsx", default="data/test_jobs.xlsx")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    path = Path(args.xlsx)
    if not path.is_file():
        print(json.dumps({"error": "file_not_found", "file": str(path)}, ensure_ascii=False))
        return 2
    db = SessionLocal()
    try:
        report = import_workbook(db, path, apply=args.apply)
    finally:
        db.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not report["errors"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
