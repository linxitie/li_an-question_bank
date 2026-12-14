"""R2.1 通用新闻采集器：配置驱动，首批 8 个来源。"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from io import BytesIO
from typing import Callable
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..core.news_sources import NEWS_SOURCES, SOURCE_BY_CODE, NewsSourceConfig
from ..models.models import NewsArticle, NewsImage, NewsSource
from .news_storage import NewsStorage, get_news_storage
from .news_time import safe_publish_datetime

logger = logging.getLogger(__name__)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
# 这些源的页面含扩展汉字，apparent_encoding 易误判为 GB 系列导致大面积乱码；
# 固定按 utf-8 解码，不参与编码猜测（详见「新闻存量数据治理方案」问题 B）。
_FIXED_UTF8_HOSTS = ("12309.gov.cn",)
_NAV_WORDS = ("登录", "注册", "首页", "更多", "English", "网站地图", "联系我们")
_BAD_HOST_PREFIXES = ("en.", "mail.", "search.")
_PUBLISH_META_KEYS = (
    "article:published_time",
    "og:published_time",
    "publishdate",
    "publish_date",
    "pubdate",
    "date",
    "dcterms.date",
)
_PUBLISH_SELECTORS = (
    "time[datetime]",
    ".publish-time",
    ".pubtime",
    ".release-time",
    ".article-time",
    ".article-date",
    ".publish-date",
    "#pubtime",
)
_CONTENT_SELECTORS = (
    "article",
    ".article-content",
    ".article",
    ".content_main",
    ".content",
    ".TRS_Editor",
    ".p2j_con3",
    "#content",
    "#article",
    ".main-content",
    ".detail",
)
_DATE_RE = re.compile(r"(20\d{2})[-年/.](\d{1,2})[-月/.](\d{1,2})")
_DATETIME_RE = re.compile(
    r"(20\d{2})[-年/.](\d{1,2})[-月/.](\d{1,2})\D+(\d{1,2}):(\d{2})"
)
_URL_DATE_RE = re.compile(r"(?:t|/)(20\d{2})(\d{2})(\d{2})(?:\D|$)")

_NOISE_IMAGE_PARTS = (
    "/template/",
    "logo",
    "icon",
    "banner",
    "qrcode",
    "qr-code",
    "二维码",
    "avatar",
    "share",
    "广告",
)
_AD_IMAGE_RE = re.compile(r"(?:^|[/_.-])ad(?:[/_.-]|$)", re.I)
_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp")


def _image_text(img) -> str:
    return " ".join(
        str(value or "")
        for value in (
            img.get("alt"),
            img.get("title"),
            " ".join(img.get("class") or []),
        )
    ).lower()


def _is_noise_image(src: str, img=None) -> bool:
    value = f"{src} {_image_text(img) if img is not None else ''}".lower()
    if any(part in value for part in _NOISE_IMAGE_PARTS):
        return True
    return bool(_AD_IMAGE_RE.search(value))


def _is_acceptable_image(data: bytes, *, min_size: int = 100, min_area: int = 90000) -> bool:
    """用真实像素尺寸排除 icon、头像、二维码等小图；无法解码的图片不下载。"""
    try:
        from PIL import Image

        with Image.open(BytesIO(data)) as image:
            width, height = image.size
    except Exception:
        return False
    if width < min_size or height < min_size:
        return False
    long_side, short_side = max(width, height), min(width, height)
    if short_side / long_side >= 0.85 and width * height <= min_area:
        return False
    # 可选：直接识别二维码，避免“尺寸够大但实际是下载二维码”的图片。
    try:
        import cv2
        import numpy as np

        matrix = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if matrix is not None:
            decoded, points, _ = cv2.QRCodeDetector().detectAndDecode(matrix)
            if decoded or points is not None:
                return False
    except Exception:
        pass
    return True


@dataclass
class ArticleData:
    url: str
    title: str
    content: str
    published_at: datetime | None = None
    images: list[str] = field(default_factory=list)


def _fetch_html(
    url: str,
    adapter: str = "http",
    timeout: int = 20,
    headers: dict[str, str] | None = None,
    state_path: str | None = None,
    wait_ms: int = 2000,
) -> str:
    if adapter == "playwright":
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(
                    headless=True,
                    channel="msedge",
                    args=["--disable-blink-features=AutomationControlled"],
                )
            except Exception:
                browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent=UA,
                storage_state=state_path or None,
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
            )
            page = context.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=timeout * 1000)
                page.wait_for_timeout(wait_ms)
                if len(page.content()) < 2000:
                    page.reload(wait_until="domcontentloaded", timeout=timeout * 1000)
                    page.wait_for_timeout(wait_ms)
                html = page.content()
            finally:
                browser.close()
        return html

    request_headers = {"User-Agent": UA}
    request_headers.update(headers or {})
    resp = requests.get(url, headers=request_headers, timeout=timeout)
    resp.raise_for_status()
    host = (urlparse(url).hostname or "").lower()
    if any(host == h or host.endswith("." + h) for h in _FIXED_UTF8_HOSTS):
        # jcy 源固定 utf-8；源站字节流偶发坏字节仍会产生 U+FFFD，但不再被误判编码。
        resp.encoding = "utf-8"
    elif not resp.encoding or resp.encoding.lower() in ("iso-8859-1", "ascii"):
        resp.encoding = resp.apparent_encoding or "utf-8"
    return resp.text


def parse_list_links(
    html: str,
    page_url: str,
    limit: int = 10,
    allowed_hosts: tuple[str, ...] = (),
    link_contains: str = "",
) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    links: list[str] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        title = " ".join(anchor.get_text(" ", strip=True).split())
        href = anchor["href"].strip()
        if len(title) < 8 or len(title) > 100:
            continue
        if href.startswith(("#", "javascript:", "mailto:")):
            continue
        if any(word in title for word in _NAV_WORDS):
            continue
        url = urljoin(page_url, href)
        if not url.startswith(("http://", "https://")):
            continue
        host = urlparse(url).netloc.lower()
        if link_contains and link_contains not in url:
            continue
        if any(host.startswith(prefix) for prefix in _BAD_HOST_PREFIXES):
            continue
        if allowed_hosts and not any(
            host == allowed or host.endswith("." + allowed) for allowed in allowed_hosts
        ):
            continue
        if url in seen:
            continue
        seen.add(url)
        links.append(url)
        if len(links) >= limit:
            break
    return links


def _clean_title(value: str) -> str:
    # <br> 与文本节点内的 \r\n 都归一为空格：原实现只压缩 [ \t\u3000]，
    # 换行原样保留会让多行标题进 DB，卡片首行被导回误判为人工编辑（2026-12-13 取证）。
    value = re.sub(r"<br\s*/?>", " ", value or "", flags=re.I)
    value = BeautifulSoup(value, "html.parser").get_text(" ", strip=True)
    value = re.sub(r"\[\[IMG:\d+\]\]", "", value).strip()
    value = re.sub(r"[\r\n]+", " ", value)
    value = re.sub(r"^(?:中国法学会|地方动态|要闻|新闻)\s*[-|｜:：]\s*", "", value)
    value = re.sub(r"\s+20\d{2}[-/年]\d{1,2}[-/月]\d{1,2}.*$", "", value)
    value = re.sub(r"\s+(?:来源|分享)[:：].*$", "", value)
    value = re.sub(r"\s*-\s*标准\s*\+\s*$", "", value)
    return re.sub(r"\s+", " ", value).strip()


_UNWANTED_CONTENT_SELECTORS = (
    "footer",
    "aside",
    "nav",
    ".related",
    ".related-news",
    ".recommend",
    ".recommend-list",
    ".share",
    ".copyright",
    ".footer",
    ".sidebar",
    ".list_box_right",
    ".list_img",
    ".list_list",
    ".list_tit2",
    ".list_rows",
    ".article_photo_title",
    ".photo",
    ".address",
    ".ad",
    ".advertisement",
)
_JUNK_MARKERS = (
    "相关阅读",
    "相关链接",
    "推荐阅读",
    "延伸阅读",
    "猜你喜欢",
    "热门推荐",
    "更多推荐",
    "版权所有",
    "Copyright",
    "ICP备",
    "主办单位",
    "承办单位",
    "网站标识码",
    "举报电话",
    "举报邮箱",
    "服务邮箱",
    "(责编",
    "责编：",
    "微信“扫一扫”",
    "扫一扫添加",
    "《 人民日报 》",
    "责任编辑",
    "编辑：",
    "审核：",
    "签发：",
    "--相关机构--",
    "--新闻媒体--",
)
_LINE_NOISE_PREFIXES = (
    "来源：",
    "发布时间：",
    "时间：",
    "字号：",
    "打印本页",
    "分享",
    "[ English ]",
    "中国共产党新闻网",
)

# 站点署名后缀：标题常自带 "-中国法院网" / "_中华人民共和国最高人民检察院"，
# 正文首段重复标题时这些后缀不在正文里，比对前需剥离。
_LEADING_TITLE_SITE_SUFFIX = re.compile(
    r"(?:[-_—]|\s)*(?:中国法院网|中华人民共和国最高人民检察院|人民网|新华网|央视网|"
    r"光明网|法治日报|检察日报|最高人民法院).*$"
)
# 粘连在正文首段的导航/发布噪音（行内，非行首），按出现顺序剥离。
_LEADING_INLINE_NOISE = (
    re.compile(r"/col\d+/index(?:_\d+)?\.html[\s\u00a0]*"),
    re.compile(
        r"(?:发布日期|发布时间)[：:][\s\u00a0]*\d{4}[-/年]\d{1,2}[-/月]\d{1,2}"
        r"(?:日)?[\s\u00a0]*(?:\d{1,2}:\d{2})?[\s\u00a0]*"
    ),
    re.compile(r"(?:浏览次数|点击数|点击量)[：:]?[\s\u00a0]*\d*[\s\u00a0]*"),
    re.compile(r"(?:作者|通讯员)[：:][\s\u00a0]*"),
)


def _lcp_len(a: str, b: str) -> int:
    """最长公共前缀长度。"""
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _strip_leading_title_noise(title: str, first: str) -> str | None:
    """剥离正文首段粘连的标题重复块与发布噪音。

    返回 None 表示不属于此类噪音（交给原有逻辑处理）；
    返回 "" 表示整段是噪音应丢弃；其余为剥离后的正文开头。

    策略（保守，避免误伤）：
    1. 标题先剥离站点署名后缀，得标题主体；主体 <12 字不动。
    2. 主体在首段（去空白）连续出现 >=2 次 → 剥到最后一个重复块结束；
       否则仅当 LCP 完整覆盖主体时剥 LCP（修复原 find(title) 找不到原文的 bug）。
    3. 行内剥离栏目路径/发布日期/浏览次数/作者。
    4. 护栏：残留 <20 字或无句读 → 判为整段噪音("")；
       残留以书名号/引号闭合符开头 → 剥到半截，放弃(None)。
    """
    title_key = re.sub(r"\s+", "", title or "")
    body = _LEADING_TITLE_SITE_SUFFIX.sub("", title_key)
    compact = re.sub(r"\s+", "", first)
    if not body or len(body) < 12:
        return None
    occurrences = 0
    pos = 0
    last_end = 0
    while True:
        idx = compact.find(body, pos)
        if idx < 0:
            break
        if idx == 0 or occurrences > 0:
            occurrences += 1
            last_end = idx + len(body)
            pos = last_end
        else:
            break
    if occurrences >= 2:
        rest = compact[last_end:]
    else:
        n = _lcp_len(body, compact)
        if n >= len(body):
            rest = compact[n:]
        else:
            return None
    for pattern in _LEADING_INLINE_NOISE:
        rest = pattern.sub("", rest)
    if len(rest) < 20 or not re.search(r"[。！？；：]", rest):
        return ""
    if rest[0] in "》」』）)]":
        return None
    return rest


def _is_link_only(paragraph: str) -> bool:
    value = paragraph.strip()
    if not value:
        return True
    if re.fullmatch(r"!\[[^\]]*\]\([^)]+\)", value):
        return False
    if re.fullmatch(r"\[\[IMG:\d+\]\]", value):
        return False
    if value.count("http://") + value.count("https://") >= 2:
        return True
    if re.fullmatch(r"(?:https?://|www\.)\S+", value):
        return True
    if re.fullmatch(r"[\d\s.,，。、:：\-—（）()【】]+", value):
        return True
    return len(value) < 10 and not re.search(r"[。！？；：]", value)


def clean_article_text(title: str, text: str) -> str:
    """把正文规范为 Markdown 段落，去标题重复、尾部版权/推荐和纯链接。"""
    if "<" in (text or ""):
        text = BeautifulSoup(text, "html.parser").get_text("\n", strip=True)
    raw = re.split(r"\r?\n+", text or "")
    title_key = re.sub(r"\s+", "", title or "")
    paragraphs: list[str] = []
    for item_index, item in enumerate(raw):
        paragraph = re.sub(r"[ \t\u3000]+", " ", item).strip()
        if not paragraph:
            continue
        repeated = re.match(r"^(.{2,30}?)\1", paragraph)
        if repeated:
            paragraph = repeated.group(1) + paragraph[repeated.end() :]
        # 首段：标题重复块 + 行内导航噪音剥离（S1 模糊前缀 + S2 行内正则）。
        # 只在第一段生效，返回 "" 表示整段噪音直接丢弃。
        if item_index == 0:
            stripped = _strip_leading_title_noise(title or "", paragraph)
            if stripped == "":
                continue
            if stripped is not None:
                paragraph = stripped
        compact = re.sub(r"\s+", "", paragraph)
        if title_key and compact.startswith(title_key):
            rest = paragraph[paragraph.find(title) + len(title) :]
            rest = re.sub(
                r"^.*?时间[:：]\s*\d{4}[-/]\d{1,2}[-/]\d{1,2}" r"(?:\s+\d{1,2}:\d{2})?\s*",
                "",
                rest,
            ).lstrip(" -—_|｜")
            if not rest:
                continue
            paragraph = rest
            compact = re.sub(r"\s+", "", paragraph)
        if compact == title_key:
            continue
        if any(paragraph.startswith(prefix) for prefix in _LINE_NOISE_PREFIXES):
            continue
        # 相关新闻列表里的截断标题通常以 .. / ... 结尾，出现在正文之后。
        if paragraphs and re.search(r"(?:\.{2,}|…{1,})$", paragraph):
            break
        if any(marker in paragraph for marker in _JUNK_MARKERS):
            if paragraphs:
                break
            continue
        if _is_link_only(paragraph):
            continue
        paragraphs.append(paragraph)
        if len(paragraphs) >= 80:
            break
    while (
        paragraphs
        and len(paragraphs[0]) < 20
        and not re.search(r"[。！？；：.!?;:]", paragraphs[0])
    ):
        paragraphs.pop(0)
    merged: list[str] = []
    for paragraph in paragraphs:
        if (
            merged
            and len(merged[-1]) < 80
            and not re.search(r"[。！？；：.!?;:”\"』】）)]$", merged[-1])
        ):
            merged[-1] = f"{merged[-1]}{paragraph}"
        else:
            merged.append(paragraph)
    return "\n\n".join(merged)


def _content_paragraphs(node) -> list[str]:
    for unwanted in node.select(", ".join(_UNWANTED_CONTENT_SELECTORS)):
        unwanted.decompose()
    paragraph_nodes = node.find_all("p")
    if paragraph_nodes:
        return [
            re.sub(r"[ \t\u3000]+", " ", item.get_text(" ", strip=True)).strip()
            for item in paragraph_nodes
            if item.get_text(" ", strip=True).strip()
        ]
    return [
        re.sub(r"[ \t\u3000]+", " ", line).strip()
        for line in node.get_text("\n", strip=True).splitlines()
        if line.strip()
    ]


def _parse_publish_value(value: str | None) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    datetime_match = _DATETIME_RE.search(text)
    if datetime_match:
        try:
            return datetime(*map(int, datetime_match.groups()))
        except ValueError:
            return None
    match = _DATE_RE.search(text)
    if not match:
        return None
    try:
        return datetime(*map(int, match.groups()))
    except ValueError:
        return None


def _json_publish_date(value) -> str | None:
    if isinstance(value, dict):
        for key in ("datePublished", "dateCreated", "uploadDate"):
            if isinstance(value.get(key), str):
                return value[key]
        for child in value.values():
            found = _json_publish_date(child)
            if found:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _json_publish_date(child)
            if found:
                return found
    return None


def _extract_published_at(soup: BeautifulSoup, url: str) -> datetime | None:
    """只从发布元数据/时间节点/URL 路径提取，不扫描正文。"""
    for meta in soup.find_all("meta"):
        key = (
            meta.get("property")
            or meta.get("name")
            or meta.get("itemprop")
            or ""
        ).strip().lower()
        if key in _PUBLISH_META_KEYS:
            parsed = _parse_publish_value(meta.get("content"))
            if parsed:
                return safe_publish_datetime(parsed, label=url)

    for selector in _PUBLISH_SELECTORS:
        for node in soup.select(selector):
            value = node.get("datetime") or node.get_text(" ", strip=True)
            parsed = _parse_publish_value(value)
            if parsed:
                return safe_publish_datetime(parsed, label=url)

    for script in soup.find_all("script", type="application/ld+json"):
        try:
            parsed_json = json.loads(script.string or "")
        except (TypeError, ValueError):
            continue
        parsed = _parse_publish_value(_json_publish_date(parsed_json))
        if parsed:
            return safe_publish_datetime(parsed, label=url)

    # URL 路径只作为可信的发布路径提示，例如 t20261113。
    path = urlparse(url).path
    match = _URL_DATE_RE.search(path)
    if not match:
        match = re.search(r"/(20\d{2})/(\d{1,2})/(\d{1,2})/", path)
    if match:
        try:
            parsed = datetime(*map(int, match.groups()))
            return safe_publish_datetime(parsed, label=url)
        except ValueError:
            pass
    return None


def parse_article(html: str, url: str) -> ArticleData:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    title = ""
    for selector in (
        'meta[property="og:title"]',
        'meta[name="ArticleTitle"]',
        ".article-title",
        ".intr_title",
        "h1",
        "h2",
        ".title",
    ):
        for node in soup.select(selector):
            candidate = (node.get("content") or node.get_text(" ", strip=True) or "").strip()
            candidate = _clean_title(candidate)
            if len(candidate) < 6 or candidate in {"工作链接", "专题专栏", "地方特色"}:
                continue
            if len(candidate) > len(title):
                title = candidate
    if not title:
        node = soup.select_one("title")
        if node:
            title = _clean_title(node.get_text(" ", strip=True))
    body = ""
    best_score = 0
    content_node = None
    for selector in _CONTENT_SELECTORS:
        for node in soup.select(selector):
            text = "\n".join(
                line.strip()
                for line in node.get_text("\n", strip=True).splitlines()
                if line.strip()
            )
            if len(text) > best_score:
                body = text
                best_score = len(text)
                content_node = node
    preferred_content = soup.select_one(".content_main")
    if preferred_content is not None and len(preferred_content.get_text(" ", strip=True)) >= 100:
        content_node = preferred_content
    if not body:
        body = "\n".join(
            line.strip()
            for line in soup.get_text("\n", strip=True).splitlines()
            if len(line.strip()) >= 8
        )
    if content_node is not None:
        body = clean_article_text(title, "\n".join(_content_paragraphs(content_node)))
    else:
        body = clean_article_text(title, body)
    published_at = _extract_published_at(soup, url)
    images = []
    image_nodes = []
    seen_images = set()
    # 只在最佳正文容器内取图；没有识别到正文时不回退到全页 <img>。
    for img in (content_node.find_all("img") if content_node is not None else []):
        src = (
            img.get("src")
            or img.get("data-src")
            or img.get("data-original")
            or img.get("data-url")
            or ""
        ).strip()
        if not src or src.startswith("data:"):
            continue
        src = urljoin(url, src)
        if _is_noise_image(src, img):
            continue
        if not src.lower().split("?")[0].endswith(_IMAGE_EXTS):
            continue
        if src in seen_images:
            continue
        seen_images.add(src)
        images.append(src)
        image_nodes.append((img, len(images) - 1))
        if len(images) >= 5:
            break
    if content_node is not None and image_nodes:
        for img, order in image_nodes:
            alt = _clean_title(img.get("alt") or "新闻图片")
            if not alt:
                alt = "新闻图片"
            img.replace_with(f"\n\n![{alt}]({images[order]})\n\n")
        # 图片替换后必须从整个正文容器取文本，否则只取 <p> 会丢掉图片 Markdown。
        body = clean_article_text(title, content_node.get_text("\n", strip=True))
    return ArticleData(
        url=url, title=title, content=body.strip(), published_at=published_at, images=images
    )


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _content_hash(text: str) -> str:
    return hashlib.sha256(_normalize(text).encode("utf-8")).hexdigest()


def _suffix(url: str) -> str:
    path = urlparse(url).path.lower()
    for ext in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"):
        if path.endswith(ext):
            return ext
    return ".jpg"


def _download_image(url: str, storage: NewsStorage, timeout: int = 15) -> str | None:
    try:
        resp = requests.get(url, headers={"User-Agent": UA}, timeout=timeout)
        resp.raise_for_status()
        if len(resp.content) > 8 * 1024 * 1024:
            return None
        if not _is_acceptable_image(resp.content):
            logger.info("news image ignored by size/filter: %s", url[:100])
            return None
        return storage.save_image(resp.content, _suffix(url), source_url=url)
    except Exception as exc:
        logger.warning("news image failed %s: %s", url[:100], exc)
        return None


def _download_image_playwright(
    image_url: str,
    page_url: str,
    storage: NewsStorage,
    *,
    state_path: str | None = None,
    timeout: int = 30,
    wait_ms: int = 8000,
) -> str | None:
    """在与正文相同的浏览器上下文内取图，解决 MPS 图片 521。"""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(
                headless=True,
                channel="msedge",
                args=["--disable-blink-features=AutomationControlled"],
            )
        except Exception:
            browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=UA,
            storage_state=state_path or None,
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
        )
        page = context.new_page()
        try:
            page.goto(page_url, wait_until="domcontentloaded", timeout=timeout * 1000)
            page.wait_for_timeout(wait_ms)
            if len(page.content()) < 2000:
                page.reload(wait_until="domcontentloaded", timeout=timeout * 1000)
                page.wait_for_timeout(wait_ms)
            resp = context.request.get(
                image_url,
                headers={"Referer": page_url},
                timeout=timeout * 1000,
            )
            if not resp.ok:
                logger.warning("news playwright image HTTP %s: %s", resp.status, image_url[:100])
                return None
            data = resp.body()
            if not data or len(data) > 8 * 1024 * 1024:
                return None
            if not _is_acceptable_image(data):
                logger.info("news playwright image ignored by size/filter: %s", image_url[:100])
                return None
            return storage.save_image(data, _suffix(image_url), source_url=image_url)
        except Exception as exc:
            logger.warning("news playwright image failed %s: %s", image_url[:100], exc)
            return None
        finally:
            browser.close()


def _authorized_headers(source: NewsSourceConfig) -> dict[str, str]:
    """MPS 授权访问：仅使用用户配置的 Cookie/Headers，不做绕过。"""
    headers: dict[str, str] = {}
    raw = os.environ.get("MPS_HEADERS_JSON", "").strip()
    if source.code == "mps" and raw:
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, dict):
                headers.update({str(k): str(v) for k, v in loaded.items()})
        except ValueError:
            logger.warning("MPS_HEADERS_JSON 不是合法 JSON，已忽略")
    cookie = os.environ.get("MPS_COOKIE", "").strip()
    if source.code == "mps" and cookie:
        headers["Cookie"] = cookie
    return headers


def _playwright_state(source: NewsSourceConfig) -> str | None:
    if source.code == "mps":
        return os.environ.get("MPS_PLAYWRIGHT_STATE") or os.environ.get("NEWS_PLAYWRIGHT_STATE")
    return os.environ.get("NEWS_PLAYWRIGHT_STATE") or None


def collect_source(
    db: Session,
    source: NewsSourceConfig,
    *,
    limit: int = 5,
    scan_limit: int | None = None,
    daily_limit: int | None = 5,
    dry_run: bool = False,
    fetcher: Callable[[str], str] | None = None,
    storage: NewsStorage | None = None,
) -> dict:
    headers = _authorized_headers(source)
    state_path = _playwright_state(source)
    fetch = fetcher or (
        lambda url: _fetch_html(
            url,
            source.adapter,
            headers=headers,
            state_path=state_path,
            wait_ms=10000 if source.code == "mps" else 2000,
        )
    )
    storage = storage or get_news_storage()
    report = {
        "source": source.code,
        "ok": False,
        "links": 0,
        "inserted": 0,
        "duplicates": 0,
        "images": 0,
        "errors": [],
        "samples": [],
    }
    if daily_limit is not None:
        day_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        used_today = (
            db.query(NewsArticle)
            .filter(
                NewsArticle.source == source.code,
                NewsArticle.create_time >= day_start,
            )
            .count()
        )
        remaining_today = max(0, daily_limit - used_today)
        report["daily_used"] = used_today
        report["daily_remaining"] = remaining_today
        if remaining_today == 0:
            report["ok"] = True
            report["daily_skipped"] = True
            return report
        limit = min(limit, remaining_today)
    try:
        list_html = fetch(source.list_url)
        host = urlparse(source.base_url).netloc.lower()
        allowed_hosts = (host, host.removeprefix("www."))
        links = parse_list_links(
            list_html,
            source.list_url,
            limit=max(limit, scan_limit or limit * 3),
            allowed_hosts=allowed_hosts,
            link_contains=source.link_contains,
        )
        report["links"] = len(links)
        for link in links:
            try:
                article = parse_article(fetch(link), link)
            except Exception as exc:
                report["errors"].append(f"{link[:120]}: {exc}")
                continue
            if not article.title or len(article.content) < 80:
                report["errors"].append(f"{link[:120]}: empty title/content")
                continue
            digest = _content_hash(article.content)
            existing = (
                db.query(NewsArticle)
                .filter(
                    or_(
                        NewsArticle.url == link,
                        NewsArticle.title == article.title,
                        NewsArticle.content_hash == digest,
                    )
                )
                .first()
            )
            if existing:
                report["duplicates"] += 1
                continue
            report["samples"].append(
                {"title": article.title, "url": link, "chars": len(article.content)}
            )
            if dry_run:
                report["inserted"] += 1
                if report["inserted"] >= limit:
                    break
                continue
            published_at = safe_publish_datetime(article.published_at, label=link)
            news = NewsArticle(
                title=article.title[:500],
                url=link[:1000],
                source=source.code,
                category=source.category,
                category_code=source.category_code,
                region_code=source.region_code,
                publish_date=published_at,
                event_date=published_at.date(),
                summary=article.content[:180],
                content=article.content,
                content_hash=digest,
                review_status="published",
                summary_status="processing",
                status=1,
            )
            db.add(news)
            db.flush()
            for order, image_url in enumerate(article.images):
                if source.code == "mps":
                    rel = _download_image_playwright(
                        image_url, link, storage, state_path=state_path
                    )
                else:
                    rel = _download_image(image_url, storage)
                if rel:
                    db.add(NewsImage(news_id=news.news_id, image_path=rel, image_order=order))
                    report["images"] += 1
                else:
                    # 抓取失败/防盗链：删除对应 Markdown 图片，不留占位符。
                    news.content = re.sub(
                        r"!\[[^\]]*\]\(" + re.escape(image_url) + r"\)",
                        "",
                        news.content or "",
                    )
            report["inserted"] += 1
            if report["inserted"] >= limit:
                break
        if not dry_run:
            db.commit()
        report["ok"] = True
    except Exception as exc:
        db.rollback()
        report["errors"].append(str(exc))
    return report


def collect_all_sources(
    db: Session,
    *,
    limit: int = 5,
    scan_limit: int | None = None,
    daily_limit: int | None = 5,
    dry_run: bool = False,
) -> list[dict]:
    enabled = {
        row.source_code: bool(row.enabled)
        for row in db.query(NewsSource.source_code, NewsSource.enabled).all()
    }
    reports = []
    for source in NEWS_SOURCES:
        if not enabled.get(source.code, bool(source.enabled)):
            continue
        reports.append(
            collect_source(
                db,
                source,
                limit=limit,
                scan_limit=scan_limit,
                daily_limit=daily_limit,
                dry_run=dry_run,
            )
        )
    return reports


def source_by_code(code: str) -> NewsSourceConfig | None:
    return SOURCE_BY_CODE.get(code)
