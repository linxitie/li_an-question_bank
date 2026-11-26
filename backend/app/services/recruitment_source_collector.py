"""招考官方来源采集器（HTTP + Playwright 降级）。"""

from __future__ import annotations

import hashlib
import html as html_lib
import io
import json
import random
import re
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from app.core.config import settings

from ..models.models import PolicePost, RecruitmentInfo, RecruitmentSourceStatus
from .news_collector import _fetch_html, clean_article_text
from .recruitment_classifier import classify_recruitment
from .recruitment_deadline import extract_registration_window, format_datetime
from .recruitment_sources import SOURCES, RecruitmentSource, source_by_code
from scripts.recruitment.import_job_excel import extract_excel_links, import_attachment

_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; LiAnRecruitmentBot/1.0)"}
_DATE_RE = re.compile(r"20\d{2}[-/年]\d{1,2}[-/月]\d{1,2}")
_CONTENT_SELECTORS = (
    "article",
    ".article-content",
    ".article",
    ".news-content",  # 四川人事考试专栏（scpta.com.cn）SPA 详情页正文容器
    ".content",
    ".TRS_Editor",
    "#content",
    ".main-content",
    ".detail",
)
_RECRUITMENT_TERMS = (
    "公务员",
    "招录",
    "招聘",
    "选调",
    "遴选",
    "事业单位",
    "公安",
    "招警",
    "三支一扶",
    "职位",
    "报名",
    "资格审查",
    "资格复审",
    "笔试",
    "面试",
    "体检",
    "考察",
    "公示",
)
_NOISE_TERMS = (
    "习近平",
    "党委",
    "代表大会",
    "长征",
    "红军",
    "图讯",
    "要闻",
    "时政",
    "理论",
    "学习贯彻",
    "会议",
    "讲话",
    "活动",
    "政务服务",
)


def _clean_title(value: str) -> str:
    text = html_lib.unescape(value or "")
    return BeautifulSoup(text, "html.parser").get_text(" ", strip=True).strip()


def _is_recruitment_text(title: str, content: str = "") -> bool:
    return classify_recruitment(title, content) is not None



def _source_status(db: Session, source: RecruitmentSource) -> RecruitmentSourceStatus:
    row = db.get(RecruitmentSourceStatus, source.code)
    if row is None:
        row = RecruitmentSourceStatus(source_key=source.code, source_name=source.name)
        db.add(row)
        db.flush()
    return row


def _fetch(url: str, source: RecruitmentSource) -> tuple[str, str]:
    """先 HTTP，失败/疑似反爬时切 Playwright；不绕过验证码。"""
    try:
        html = _fetch_html(url, "http", headers=_HEADERS)
        if len(html) >= 500:
            return html, "http"
    except Exception:
        pass
    html = _fetch_html(url, "playwright", headers=_HEADERS, wait_ms=5000)
    return html, "playwright"


def _polite_delay() -> None:
    """每源请求间的随机限速，避免 31 省并发压垮站点 / 触发封禁。"""
    try:
        low = max(0.0, float(getattr(settings, "RECRUITMENT_FETCH_DELAY_MIN", 1.5)))
        high = max(low, float(getattr(settings, "RECRUITMENT_FETCH_DELAY_MAX", 3.0)))
    except (TypeError, ValueError):
        low, high = 1.5, 3.0
    if high > 0:
        time.sleep(random.uniform(low, high))


def _fetch_with_retry(
    url: str, source: RecruitmentSource, *, attempts: int = 2
) -> tuple[str, str]:
    """带指数退避的抓取：失败后 sleep 2^n 秒重试，不绕过验证码。"""
    last_exc: Exception | None = None
    for attempt in range(attempts):
        try:
            return _fetch(url, source)
        except Exception as exc:  # noqa: BLE001 - 采集器需隔离单条失败
            last_exc = exc
            if attempt < attempts - 1:
                time.sleep(min(2 ** (attempt + 1), 8))
    assert last_exc is not None
    raise last_exc


_MAX_ATTACHMENT_BYTES = 50 * 1024 * 1024
_ALLOWED_ATTACHMENT_SUFFIXES = (".xlsx", ".xls", ".zip", ".rar")
# 下载网关返回的职位表常带明确 MIME；用于 URL 无扩展名时推断落盘后缀。
_ATTACHMENT_MIME_SUFFIXES = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.ms-excel": ".xls",
    "application/zip": ".zip",
    "application/x-zip-compressed": ".zip",
    "application/x-rar-compressed": ".rar",
    "application/vnd.rar": ".rar",
}


def _infer_attachment_suffix(response: requests.Response, payload: bytes) -> str | None:
    """URL 无扩展名时按响应 Content-Type 与文件魔数推断真实类型。"""
    content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    mapped = _ATTACHMENT_MIME_SUFFIXES.get(content_type)
    if mapped:
        return mapped
    if payload.startswith(b"PK"):
        # xlsx 本身也是 zip 容器；有 xl/ 目录说明是工作簿，否则是附件包。
        try:
            names = zipfile.ZipFile(io.BytesIO(payload)).namelist()
            if any(name.startswith("xl/") for name in names):
                return ".xlsx"
        except zipfile.BadZipFile:
            pass
        return ".zip"
    if payload.startswith(b"\xd0\xcf\x11\xe0"):
        return ".xls"
    if payload.startswith(b"Rar!"):
        return ".rar"
    return None


def _download_attachment(url: str, source: RecruitmentSource) -> Path:
    """下载公告附件到本地；只允许同源或 .gov.cn 域名，并限制体积。

    附件可能是直接职位表，也可能是打包了职位表的 zip/rar，因此按实际
    后缀落盘，交给 import_attachment 解包。
    """
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if parsed.scheme not in ("http", "https") or not host:
        raise ValueError("invalid attachment url")
    if host != source.host and not host.endswith(".gov.cn"):
        raise ValueError(f"untrusted attachment host: {host}")
    suffix = next(
        (item for item in _ALLOWED_ATTACHMENT_SUFFIXES if parsed.path.lower().endswith(item)),
        None,
    )

    response = requests.get(url, headers=_HEADERS, timeout=30, stream=True)
    response.raise_for_status()
    payload = bytearray()
    for chunk in response.iter_content(chunk_size=64 * 1024):
        payload.extend(chunk)
        if len(payload) > _MAX_ATTACHMENT_BYTES:
            response.close()
            raise ValueError("attachment too large")
    if len(payload) < 100:
        raise ValueError("empty attachment")
    if suffix is None:
        # 下载网关（/document/download?fileUrl=...）URL 无后缀，按响应类型判定。
        suffix = _infer_attachment_suffix(response, bytes(payload))
    if suffix is None:
        response.close()
        raise ValueError(f"unsupported attachment type: {parsed.path}")

    directory = Path(__file__).resolve().parents[2] / "data" / "recruitment_attachments"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / (hashlib.sha256(url.encode("utf-8")).hexdigest()[:24] + suffix)
    target.write_bytes(bytes(payload))
    return target


def _links(source: RecruitmentSource, html: str, limit: int) -> list[tuple[str, str]]:
    """返回 (详情URL, 列表标题)；列表标题用于 SPA 详情页标题兜底（如四川）。"""
    soup = BeautifulSoup(html, "html.parser")
    result: list[tuple[str, str]] = []
    seen = set()
    for anchor in soup.find_all("a", href=True):
        url = urljoin(source.list_url, anchor["href"]).split("#")[0]
        if urlparse(url).netloc.lower() != source.host:
            continue
        text = _clean_title(anchor.get_text(" ", strip=True))
        if len(text) < 8:
            continue
        if not _is_recruitment_text(text):
            continue
        if not re.search(source.link_regex, urlparse(url).path):
            continue
        if url in seen:
            continue
        seen.add(url)
        result.append((url, text))
        if len(result) >= limit:
            break
    return result


def _parse_detail(
    html: str,
    url: str,
    source: RecruitmentSource,
    list_title: str = "",
) -> tuple[str, str, str]:
    soup = BeautifulSoup(html, "html.parser")
    candidates = []
    for selector in ('meta[property="og:title"]', "h1", ".article-title", ".title"):
        for node in soup.select(selector):
            value = node.get("content") if node.name == "meta" else node.get_text(" ", strip=True)
            cleaned = _clean_title(value or "")
            if cleaned:
                candidates.append(cleaned)
    if soup.title:
        candidates.append(_clean_title(soup.title.get_text(" ", strip=True)))
    title = max(candidates, key=len) if candidates else ""
    # 站点通用标题（如「四川省人力资源和社会保障厅人事考试专栏」）视为无效
    if (
        title == source.name
        or title == source.list_url
        or (title and source.name[:6] in title and "人事考试" in title and len(title) < 30)
    ):
        title = ""
    # SPA 详情页（如四川）正文有内容但标题提取失败 → 用列表页锚文本兜底
    if not title and list_title:
        title = list_title
    node = None
    best = 0
    for selector in _CONTENT_SELECTORS:
        for candidate in soup.select(selector):
            text = candidate.get_text("\n", strip=True)
            if len(text) > best:
                best = len(text)
                node = candidate
    if node is None:
        node = soup
    paragraphs = [
        p.get_text(" ", strip=True) for p in node.find_all("p") if len(p.get_text(" ", strip=True)) >= 10
    ]
    raw = "\n".join(paragraphs) or node.get_text("\n", strip=True)
    content = clean_article_text(title, raw)
    date_match = _DATE_RE.search(node.get_text(" ", strip=True) or soup.get_text(" ", strip=True))
    published = ""
    if date_match:
        nums = re.findall(r"\d+", date_match.group(0))
        if len(nums) >= 3:
            published = "-".join(f"{int(x):02d}" for x in nums[:3])
    return title[:200], content[:30000], published


def _ensure_post(db: Session, rec: RecruitmentInfo) -> PolicePost | None:
    existing = db.query(PolicePost).filter(PolicePost.recruitment_id == rec.recruitment_id).first()
    if existing:
        return existing
    post = PolicePost(
        recruitment_id=rec.recruitment_id,
        job_name=rec.title[:200],
        employer=(rec.organization or "")[:200],
        province=(rec.region or "")[:50],
        city=(rec.region or "")[:50],
        category=(rec.category or "")[:50],
        registration_start=rec.registration_start or None,
        registration_end=rec.registration_end or rec.deadline or None,
        official_url=rec.source_url or rec.url or None,
        source=rec.source_name or "招考来源",
        status=1,
        parse_status="pending",
        parse_confidence=0.3,
        evidence_json=json.dumps({"source": rec.source_name, "url": rec.url}, ensure_ascii=False),
    )
    db.add(post)
    db.flush()
    return post


def _published_datetime(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat((value or "").strip()[:10])
    except ValueError:
        return None


def _registration_fields(
    title: str, content: str, published: str
) -> tuple[str, str, str]:
    """从公告标题+正文提取结构化报名起止时间，用于岗位与雷达过滤。"""
    window = extract_registration_window(
        f"{title}\n{content}", published_at=_published_datetime(published)
    )
    if window is None:
        return "", "", ""
    return (
        format_datetime(window.start),
        format_datetime(window.end),
        window.evidence[:200],
    )


def _import_attachment_cached(
    db: Session,
    path: Path,
    *,
    recruitment_id: int,
    official_url: str,
    source_name: str,
    report: dict[str, Any],
) -> None:
    """下载后的附件按文件内容缓存导入结果，避免每次定时任务重复解析整张岗位表。"""
    marker = path.with_name(path.stem + ".imported.json")
    signature = f"{recruitment_id}:{path.stat().st_size}"
    try:
        cached = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cached = {}
    if cached.get("signature") == signature:
        return
    result = import_attachment(
        db,
        path,
        apply=True,
        recruitment_id=recruitment_id,
        official_url=official_url,
        source_name=source_name,
    )
    report["excel_files"] += result["excel_files"]
    report["excel_jobs"] += result["inserted"]
    report["errors"].extend(result["errors"])
    try:
        marker.write_text(
            json.dumps(
                {
                    "signature": signature,
                    "inserted": result["inserted"],
                    "rows": result["rows"],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    except OSError:
        pass


def collect_source(
    db: Session, source: RecruitmentSource, *, limit: int = 20, dry_run: bool = False
) -> dict[str, Any]:
    status = _source_status(db, source)
    report = {
        "source": source.code,
        "name": source.name,
        "adapter": source.adapter,
        "links": 0,
        "inserted": 0,
        "excel_attachments": 0,
        "excel_files": 0,
        "excel_jobs": 0,
        "duplicates": 0,
        "errors": [],
    }
    try:
        list_html, adapter = _fetch_with_retry(source.list_url, source)
        report["adapter"] = adapter
        links = _links(source, list_html, limit)
        report["links"] = len(links)
        for index, (link, list_title) in enumerate(links):
            if index > 0:
                _polite_delay()
            try:
                parsed_link = urlparse(link)
                if parsed_link.scheme not in ("http", "https") or parsed_link.netloc in {
                    "rszk.net",
                    "www.rszk.net",
                }:
                    report["errors"].append(f"{link[:100]}: invalid source host")
                    continue
                html, used = _fetch_with_retry(link, source)
                title, content, published = _parse_detail(html, link, source, list_title)
                category = classify_recruitment(title, content)
                excel_links = extract_excel_links(html, link)
                report["excel_attachments"] += len(excel_links)
                # 有官方岗位表附件即视为有效招录公告：即使标题/分类提取失败，
                # 也必须继续下载附件，否则整省职位表会被永久漏掉。
                # 站点通用标题（如「省政务服务」）是常见的解析失败表现。
                if excel_links:
                    if not title:
                        title = f"{source.name}招考职位表公告"
                    if category is None:
                        category = "国考省考"
                elif not title or len(content) < 80 or category is None:
                    report["errors"].append(f"{link[:100]}: not a recruitment article")
                    continue
                reg_start, reg_end, reg_evidence = _registration_fields(title, content, published)
                exists = db.query(RecruitmentInfo).filter(RecruitmentInfo.url == link).first()
                rec = exists
                if exists:
                    report["duplicates"] += 1
                    if not dry_run:
                        changed = False
                        if reg_start and not exists.registration_start:
                            exists.registration_start = reg_start
                            changed = True
                        if reg_end and not exists.registration_end:
                            exists.registration_end = reg_end
                            changed = True
                        if changed:
                            db.commit()
                elif not dry_run:
                    rec = RecruitmentInfo(
                        title=title,
                        organization=source.name,
                        category=category,
                        region=source.name.replace("人事考试网", "").replace("省", "")[:50],
                        content=content,
                        url=link,
                        source_url=link,
                        source_key=source.code,
                        source_name=source.name,
                        raw_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                        parse_status="pending",
                        last_seen_at=datetime.now(),
                        publish_date=published,
                        registration_start=reg_start or None,
                        registration_end=reg_end or None,
                        status=1,
                    )
                    db.add(rec)
                    db.flush()
                    db.commit()
                    report["inserted"] += 1
                # 公告已入库也要继续发现附件，避免“先入库→附件漏抓”永久漏掉岗位表。
                if not dry_run and rec is not None:
                    for attachment in excel_links:
                        try:
                            path = _download_attachment(attachment, source)
                            _import_attachment_cached(
                                db,
                                path,
                                recruitment_id=rec.recruitment_id,
                                official_url=link,
                                source_name=f"{source.name}:附件",
                                report=report,
                            )
                        except Exception as excel_exc:
                            report["errors"].append(
                                f"{attachment[:100]}: excel {excel_exc}"
                            )
            except Exception as exc:
                report["errors"].append(f"{link[:100]}: {exc}")
        status.status = "ok"
        status.last_error = None
        status.last_run_at = datetime.now()
        status.fetched += report["links"]
        status.inserted += report["inserted"]
    except Exception as exc:
        status.status = "blocked"
        status.last_error = str(exc)[:500]
        status.last_run_at = datetime.now()
        report["errors"].append(f"list: {exc}")
    db.commit()
    return report


def collect_all_recruitment_sources(
    db: Session,
    *,
    limit: int | None = None,
    dry_run: bool = False,
    source_codes: list[str] | None = None,
) -> list[dict[str, Any]]:
    """采集来源；source_codes 可临时指定（含未启用的来源），用于单省试跑。

    limit 默认读 RECRUITMENT_COLLECT_LIMIT（原硬编码 5）；批次由 SOURCES 的
    enabled 标记决定（分批逐步开），本函数不再重复过滤。
    """
    if limit is None:
        try:
            limit = int(getattr(settings, "RECRUITMENT_COLLECT_LIMIT", 20))
        except (TypeError, ValueError):
            limit = 20
    if source_codes:
        sources: list[RecruitmentSource] = []
        for code in source_codes:
            source = source_by_code(code.strip().lower())
            if source is not None and source not in sources:
                sources.append(source)
    else:
        sources = [source for source in SOURCES if source.enabled]
    return [
        collect_source(db, source, limit=limit, dry_run=dry_run)
        for source in sources
    ]


def collect_attachments_for_existing(
    db: Session,
    *,
    source_code: str = "",
    limit: int = 20,
    dry_run: bool = False,
) -> dict[str, Any]:
    """对已入库公告补抓岗位表附件（回填 800+ 条历史公告中的官方来源记录）。"""
    query = db.query(RecruitmentInfo).filter(
        RecruitmentInfo.status == 1,
        RecruitmentInfo.url.isnot(None),
    )
    if source_code:
        # 支持逗号分隔批量补抓（脚本 --source 的文档承诺了这一行为）。
        codes = [item.strip() for item in source_code.split(",") if item.strip()]
        if len(codes) == 1:
            query = query.filter(RecruitmentInfo.source_key == codes[0])
        elif codes:
            query = query.filter(RecruitmentInfo.source_key.in_(codes))
    else:
        enabled_codes = [source.code for source in SOURCES if source.enabled]
        query = query.filter(RecruitmentInfo.source_key.in_(enabled_codes))
    rows = query.order_by(RecruitmentInfo.recruitment_id.desc()).limit(limit).all()
    report: dict[str, Any] = {
        "scanned": len(rows),
        "source_code": source_code or "all",
        "excel_attachments": 0,
        "excel_files": 0,
        "excel_jobs": 0,
        "dry_run": dry_run,
        "errors": [],
    }
    for rec in rows:
        source = source_by_code(rec.source_key or "")
        if source is None:
            source = RecruitmentSource(
                code=rec.source_key or "unknown",
                name=rec.source_name or "招考来源",
                list_url=rec.url,
            )
        try:
            page_html, _ = _fetch(rec.url, source)
            attachment_urls = extract_excel_links(page_html, rec.url)
            report["excel_attachments"] += len(attachment_urls)
            if dry_run:
                continue
            for attachment in attachment_urls:
                try:
                    path = _download_attachment(attachment, source)
                    result = import_attachment(
                        db,
                        path,
                        apply=True,
                        recruitment_id=rec.recruitment_id,
                        official_url=rec.url,
                        source_name=f"{source.name}:附件",
                    )
                    report["excel_files"] += result["excel_files"]
                    report["excel_jobs"] += result["inserted"]
                    report["errors"].extend(result["errors"])
                except Exception as exc:
                    report["errors"].append(f"{rec.recruitment_id}: {attachment[:100]}: {exc}")
        except Exception as exc:
            report["errors"].append(f"{rec.recruitment_id}: {rec.url[:100]}: {exc}")
    return report
