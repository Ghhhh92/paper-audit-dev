"""直接核验参考文献自带的原文链接（网页/PDF）。

很多博客、技术报告、标准或课程页面没有 DOI，Crossref 不收录；如果参考文献本身
给了 URL，直接抓取该页面并比对题名，就能在不依赖人工点击的情况下确认文献存在。
只根据页面自身题目/PDF 首页题名确认，不把“链接能打开”当成文献一定匹配。
"""

from __future__ import annotations

import html as html_lib
import ipaddress
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Optional
from urllib.parse import urlparse

import pymupdf

from ..pdf_lock import PYMUPDF_LOCK
from .base import NOT_FOUND, BibRecord, HttpClient

URL_START_RE = re.compile(r"https?://|www\.", re.I)
PROTOCOL_SPACE_RE = re.compile(r"https?\s*:\s*//", re.I)
HTML_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
META_TAG_RE = re.compile(r"<meta\b[^>]*>", re.I | re.S)
TRAILING_URL_PUNCT = ".,;:!?)]}>\"'，。；：）】》"


def _should_join(url: str, nxt: str) -> bool:
    if not url or not nxt:
        return False
    if nxt[0] in "/?#&=%._-":
        return True
    if url.endswith(("_", "-", "/", "?", "&", "=", "%", "#")):
        return True
    # 域名被换行拆开：https://blog. + prepscholar.com/...
    after_scheme = url.split("://", 1)[1] if "://" in url else url
    return url.endswith(".") and "/" not in after_scheme


def extract_reference_urls(raw: str) -> list[str]:
    """从参考文献原文提取 URL，并修复 PDF 换行造成的 ``https: //``、``blog. com``。"""
    text = PROTOCOL_SPACE_RE.sub("https://", raw or "")
    urls: list[str] = []
    for match in URL_START_RE.finditer(text):
        parts = text[match.start():].split()
        if not parts:
            continue
        url = parts[0]
        for nxt in parts[1:]:
            if _should_join(url, nxt):
                url += nxt
            else:
                break
        url = url.rstrip(TRAILING_URL_PUNCT)
        if url.lower().startswith("www."):
            url = "https://" + url
        if _safe_public_url(url) and url not in urls:
            urls.append(url)
        if len(urls) >= 3:
            break
    return urls


def _safe_public_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host == "localhost" or host.endswith(".local"):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." in host
    return not (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").lower()
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", text)


def _title_variants(text: str) -> list[str]:
    """页面标题常带站点后缀，引文题名常带“机构: 标题”前缀，两边都拆出核心题名。"""
    raw = unicodedata.normalize("NFKC", html_lib.unescape(text or "")).strip()
    if not raw:
        return []
    variants = [raw]
    for sep in (" | ", " — ", " – ", " - "):
        if sep in raw:
            variants.extend(part.strip() for part in raw.split(sep) if part.strip())
    if ":" in raw:
        head, tail = raw.split(":", 1)
        if len(tail.strip()) >= 4:
            variants.append(tail.strip())
        if len(head.strip()) >= 4:
            variants.append(head.strip())
    out: list[str] = []
    for item in variants:
        norm = _normalize(item)
        if norm and norm not in out:
            out.append(norm)
    return out


def _clean_ref_title(title: str) -> str:
    """去掉误解析进题名的 URL/“URL”前缀和末尾年份，避免只有链接的条目拿站点名反推命中。"""
    text = re.sub(r"https?://\S+|www\.\S+", " ", title or "", flags=re.I)
    text = re.sub(r"^\s*URL\s*[:：]?\s*", "", text, flags=re.I)
    text = re.sub(r"[\s,.;:，。]+(?:19|20)\d{2}\s*$", "", text)
    return re.sub(r"\s+", " ", text).strip()


def reference_title_key(title: str) -> str:
    """给“同一篇文献重复出现”的复用做键：去掉机构前缀（OpenAI:）、年份和标点。"""
    cleaned = _clean_ref_title(title)
    if ":" in cleaned:
        head, tail = cleaned.split(":", 1)
        if len(_normalize(head)) <= 30 and len(_normalize(tail)) >= 4:
            cleaned = tail
    return _normalize(cleaned)


def title_match_score(ref_title: str, page_titles: list[str], page_text: str = "") -> float:
    """返回引文题名与页面标题/PDF 首页文字的最高匹配度（0~1）。"""
    ref_variants = _title_variants(_clean_ref_title(ref_title))
    if not ref_variants:
        return 0.0
    page_variants: list[str] = []
    for title in page_titles:
        page_variants.extend(_title_variants(title))
    best = 0.0
    for a in ref_variants:
        for b in page_variants:
            if len(b) < 4:
                continue
            if a == b:
                return 1.0
            shorter, longer = sorted((a, b), key=len)
            # 只有长短相差不大时才允许包含匹配（如“机构: 题名”“题名 | 站点名”），
            # 否则页面上的通用短词（"Score"）会被长引文误命中
            if len(shorter) >= 4 and shorter in longer and len(shorter) / len(longer) >= 0.5:
                return 1.0
            best = max(best, SequenceMatcher(None, a, b).ratio())
    if page_text:
        norm_text = _normalize(page_text[:5000])
        for a in ref_variants:
            if len(a) >= 8 and a in norm_text:
                return 1.0
    return best


def _meta_content(html: str, keys: tuple[str, ...]) -> list[str]:
    out: list[str] = []
    for tag in META_TAG_RE.findall(html):
        name_match = re.search(r"""\b(?:name|property)\s*=\s*["']([^"']+)""", tag, re.I)
        content_match = re.search(r"""\bcontent\s*=\s*(?:"([^"]*)"|'([^']*)')""", tag, re.I)
        if not name_match or not content_match:
            continue
        if name_match.group(1).lower() in keys:
            value = html_lib.unescape(next(g for g in content_match.groups() if g is not None)).strip()
            if value:
                out.append(value)
    return out


def parse_html_titles(html: str) -> list[str]:
    titles = _meta_content(html, ("citation_title", "og:title", "twitter:title"))
    match = HTML_TITLE_RE.search(html or "")
    if match:
        raw = html_lib.unescape(re.sub(r"<[^>]+>", "", match.group(1))).strip()
        if raw:
            titles.append(raw)
    return list(dict.fromkeys(t for t in titles if t))


def _pdf_titles_and_text(content: bytes) -> tuple[list[str], str]:
    try:
        with PYMUPDF_LOCK:
            with pymupdf.open(stream=content, filetype="pdf") as doc:
                meta_title = ((doc.metadata or {}).get("title") or "").strip()
                first_text = doc[0].get_text("text") if doc.page_count else ""
    except Exception:
        return [], ""
    lines = [line.strip() for line in first_text.splitlines() if len(line.strip()) >= 4]
    titles = [meta_title] if meta_title else []
    titles.extend(lines[:8])
    return [t for t in dict.fromkeys(titles) if t], first_text


def _load_cache(key: str):
    try:
        from .resolver import source_cache  # 延迟导入，避免模块循环
        cache = source_cache()
        return cache.get(key) if cache is not None else None
    except Exception:
        return None


def _save_cache(key: str, value) -> None:
    try:
        from .resolver import source_cache
        cache = source_cache()
        if cache is not None:
            cache.set(key, value)
    except Exception:
        pass


def direct_url_lookup(http, ref) -> Optional[tuple[float, BibRecord]]:
    """尝试抓取参考文献中的 URL，返回 (题名匹配分, BibRecord) 或 None。

    任何网络/解析错误都静默返回 None，由后续来源继续处理，不影响主流程。
    """
    urls = extract_reference_urls(getattr(ref, "raw", "") or "")
    if not urls or len(_normalize(_clean_ref_title(getattr(ref, "title", "") or ""))) < 4:
        return None
    try:
        client = http if isinstance(http, HttpClient) else _adapter(http)
    except Exception:
        return None
    for url in urls:
        cache_key = f"direct-url:v2:{url}"
        cached = _load_cache(cache_key)
        if cached == NOT_FOUND:
            continue
        if isinstance(cached, dict):
            try:
                return float(cached["score"]), BibRecord(**cached["record"])
            except Exception:
                pass
        try:
            resp = client.fetch_document(url)
        except Exception:
            continue
        if resp is None:
            _save_cache(cache_key, NOT_FOUND)
            continue
        content_type = (resp.headers.get("content-type") or "").lower()
        final_url = str(resp.url)
        content = resp.content or b""
        if not content or len(content) > 8 * 1024 * 1024:
            continue
        is_pdf = "pdf" in content_type or url.lower().endswith(".pdf") or content[:5] == b"%PDF-"
        if is_pdf:
            titles, page_text = _pdf_titles_and_text(content)
            kind = "pdf"
        else:
            text = content.decode(resp.encoding or "utf-8", errors="replace")
            titles, page_text, kind = parse_html_titles(text), "", "webpage"
        score = title_match_score(getattr(ref, "title", "") or "", titles, page_text)
        if score < 0.95 or not titles:
            continue
        record = BibRecord(source="direct_url", record_id=final_url, url=final_url,
                           title=titles[0], metadata_available=False, type=kind)
        _save_cache(cache_key, {"score": score, "record": record.__dict__})
        return score, record
    return None


def _adapter(http):
    """复用 resolver 里按 httpx.Client 缓存的 HttpClient 适配器。"""
    from .resolver import _http
    return _http(http)