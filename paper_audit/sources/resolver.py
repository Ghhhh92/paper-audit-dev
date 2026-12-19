"""多源文献核验的调度：按需查询 DataCite 和额外的题名检索来源。

设计原则：
- 外部请求都通过调用方的 httpx.Client（ctx.services.http），不新建客户端；
- Crossref 查不到 DOI 时先问 DataCite（arXiv 等等），仍查不到再由 checks/_crossref.py 问 doi.org；
- 额外的题名检索来源默认关闭，由 PA_EXTRA_SOURCES 控制，避免每次审查都请求多个限速接口；
- 中文文献在配置 PA_SERPAPI_KEY 时用 Google Scholar 补查；PA_EXTRA_SOURCES=web_search 用维普
  检索网页兜底，web_cn 用 360 搜索网页兜底，bocha 用博查 Web Search API；图书可配置
  douban/google_books/open_library；都没有时只给知网/万方等人工核验链接。
"""

from __future__ import annotations

import re
import threading
import weakref
from typing import Any, Callable, Optional
from urllib.parse import quote

from .. import config
from ..parser.references import author_surname
from .base import DEFAULT_RATES, BibRecord, Cache, HttpClient, SourceError
from .landing import parse_landing_page
from .providers import (Arxiv, BochaWeb, CqvipWeb, DataCite, Dblp, DoubanBooks, GoogleBooks,
                        OpenAlex, OpenLibrary, SemanticScholar, SerpApiScholar, SoWeb)

SOURCE_ALIASES = {
    "openalex": "openalex",
    "semantic_scholar": "semantic_scholar",
    "semanticscholar": "semantic_scholar",
    "s2": "semantic_scholar",
    "arxiv": "arxiv",
    "dblp": "dblp",
    "douban": "douban_books",
    "douban_books": "douban_books",
    "web_search": "web_search",
    "cqvip": "web_search",
    "vip": "web_search",
    "bocha": "bocha",
    "bocha_web": "bocha",
    "web_cn": "web_cn",
    "so": "web_cn",
    "360": "web_cn",
    "google_books": "google_books",
    "googlebooks": "google_books",
    "open_library": "open_library",
    "openlibrary": "open_library",
}
SOURCE_ORDER = ("web_search", "web_cn", "bocha", "openalex", "semantic_scholar",
                "arxiv", "dblp", "google_scholar", "douban_books", "google_books", "open_library")
BOOK_SOURCES = ("douban_books", "google_books", "open_library")
WEB_VENUE_SOURCES = {"web_search", "web_cn", "bocha"}

# 每个 httpx.Client 一份适配器，复用限速器和持久缓存
_ADAPTERS: "weakref.WeakKeyDictionary[Any, HttpClient]" = weakref.WeakKeyDictionary()
_ADAPTERS_LOCK = threading.Lock()
_CACHE: Optional[Cache] = None

Scorer = Callable[[Any, dict[str, Any]], float]


def _source_cache() -> Optional[Cache]:
    """全进程共用一个 SQLite 缓存；PA_SOURCE_CACHE=0 时关闭。"""
    global _CACHE
    if not getattr(config, "SOURCE_CACHE", True):
        return None
    with _ADAPTERS_LOCK:
        if _CACHE is None:
            _CACHE = Cache(getattr(config, "SOURCE_CACHE_PATH", None),
                           getattr(config, "SOURCE_CACHE_DAYS", 30.0))
        return _CACHE


def source_cache() -> Optional[Cache]:
    """供 checks/_crossref.py 复用的持久缓存（Crossref 查询结果也缓存，减少重复请求触发 429）。"""
    return _source_cache()


def _http(client: Any) -> HttpClient:
    cache = _source_cache()          # 先取缓存，再进适配器锁，避免锁重入
    with _ADAPTERS_LOCK:
        adapter = _ADAPTERS.get(client)
        if adapter is None:
            adapter = HttpClient(client, DEFAULT_RATES, cache=cache)
            _ADAPTERS[client] = adapter
        return adapter


def enabled_source_names(*, include_books: bool = False) -> list[str]:
    """PA_EXTRA_SOURCES 中配置且支持的来源，按 SOURCE_ORDER 的优先级返回。

    图书源单独走 search_books 的严格图书匹配，默认不进入通用题名检索，避免绕过同名保护。
    """
    enabled = set()
    for raw in getattr(config, "EXTRA_SOURCES", set()):
        name = SOURCE_ALIASES.get(str(raw).strip().lower())
        if name:
            enabled.add(name)
    if not include_books:
        enabled -= set(BOOK_SOURCES)
    return [name for name in SOURCE_ORDER if name in enabled]


def datacite_lookup(client: Any, doi: str) -> Optional[dict[str, Any]]:
    """DataCite 的 DOI 记录，转换成与 Crossref message 相同的结构；查不到或出错时返回 None。"""
    try:
        record = DataCite(_http(client)).lookup_doi(doi)
    except SourceError:
        return None        # 补充来源失败不影响 Crossref 主流程
    return bib_to_crossref(record) if record else None


def arxiv_lookup(client: Any, arxiv_id: str) -> Optional[dict[str, Any]]:
    """按 arXiv 编号取元数据；编号能唯一确定文献，比题名检索可靠。"""
    try:
        record = Arxiv(_http(client)).lookup_id(arxiv_id)
    except SourceError:
        return None
    return bib_to_crossref(record) if record else None


def landing_lookup(client: Any, doi: str) -> Optional[dict[str, Any]]:
    """DOI 不在 Crossref/DataCite 时，从 DOI 落地页取元数据（中文期刊常见）。

    doi.org 会把 DOI 重定向到期刊官网（citation_* 元标签）或中文 DOI 多重解析页。
    落地页打不开、没有可解析的元数据时返回 None，调用方仍按“DOI 有效但无法比对”处理。
    """
    try:
        html = _http(client).get(f"https://doi.org/{quote(doi, safe='/')}",
                                 headers={"Accept": "text/html"}, as_json=False,
                                 cache_key=f"doi-landing:{doi.lower()}")
    except SourceError:
        return None
    record = parse_landing_page(html or "", doi=doi)
    return bib_to_crossref(record) if record else None


def search_extra(client: Any, ref, scorer: Scorer, accept_score: float = 0.85,
                 names: Optional[list[str]] = None) -> list[tuple[float, dict[str, Any]]]:
    """在额外来源中按题名检索，返回 [(分数, Crossref 风格记录)]；找到可靠匹配就停止。

    names 用于只查适合该文献的来源（例如中文图书只查豆瓣）；默认读取 PA_EXTRA_SOURCES。
    """
    use_defaults = names is None
    names = list(enabled_source_names() if use_defaults else names)
    # 配置 SerpAPI 时，用 Google Scholar 补中文文献；中文不在 Crossref/OpenAlex 的可靠覆盖内。
    # 显式指定 names（如图书只查豆瓣）时不追加，避免扩大外部请求范围。
    if use_defaults and getattr(config, "SERPAPI_KEY", "") and "google_scholar" not in names:
        names.append("google_scholar")
    if not names or not ref.title:
        return []
    adapter = _http(client)
    author = author_surname(ref.authors[0]) if ref.authors else None
    found: list[tuple[float, dict[str, Any]]] = []
    for name in names:
        provider = _provider(name, adapter)
        if provider is None or not getattr(provider, "enabled", True):
            continue
        try:
            if name in WEB_VENUE_SOURCES:
                records = provider.search(ref.title, author, ref.year,
                                          venue=getattr(ref, "venue", None))
            else:
                records = provider.search(ref.title, author, ref.year)
        except SourceError:
            continue       # 单个来源失败不影响其他来源
        scored = []
        for record in records:
            item = bib_to_crossref(record)
            scored.append((scorer(ref, item), item))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        found.extend(scored)
        if scored and scored[0][0] >= accept_score:
            break          # 已有可靠匹配，不必再查其他来源
    return _dedupe(found)


def search_books(client: Any, ref, scorer: Scorer, accept_score: float = 0.85
                 ) -> list[tuple[float, dict[str, Any]]]:
    """图书专用补查：按配置启用豆瓣、Google Books、Open Library，使用严格图书打分。"""
    enabled = set(enabled_source_names(include_books=True))
    names = [name for name in BOOK_SOURCES if name in enabled]
    if not names:
        return []
    return search_extra(client, ref, scorer, accept_score, names=names)


def _provider(name: str, http: HttpClient):
    if name == "openalex":
        return OpenAlex(http, getattr(config, "OPENALEX_API_KEY", ""))
    if name == "semantic_scholar":
        return SemanticScholar(http, getattr(config, "SEMANTIC_SCHOLAR_API_KEY", ""))
    if name == "arxiv":
        return Arxiv(http)
    if name == "dblp":
        return Dblp(http)
    if name == "google_scholar":
        return SerpApiScholar(http, getattr(config, "SERPAPI_KEY", ""))
    if name == "douban_books":
        return DoubanBooks(http)
    if name == "web_search":
        return CqvipWeb(http)
    if name == "web_cn":
        return SoWeb(http)
    if name == "bocha":
        return BochaWeb(http, getattr(config, "BOCHA_API_KEY", ""))
    if name == "google_books":
        return GoogleBooks(http, getattr(config, "GOOGLE_BOOKS_API_KEY", ""))
    if name == "open_library":
        return OpenLibrary(http)
    return None


def bib_to_crossref(record: BibRecord) -> dict[str, Any]:
    """把 BibRecord 转成 Crossref message 的结构，复用现有的打分和引用信息比对逻辑。"""
    authors = []
    for name in record.authors:
        surname = author_surname(name) or name
        given = name[len(surname):].strip() if name.startswith(surname) else ""
        authors.append({"family": surname, "given": given})
    title = [record.title] if record.title else []
    venue = [record.venue] if record.venue else []
    url = record.url or (f"https://doi.org/{record.doi}" if record.doi else "")
    return {
        "DOI": record.doi or "",
        "title": title,
        "author": authors,
        "issued": {"date-parts": [[record.year]]} if record.year else {},
        "container-title": venue,
        "volume": record.volume or "",
        "issue": record.issue or "",
        "page": record.pages or "",
        "URL": url,
        "type": record.type or "",
        "_source": record.source,
        "_metadata_available": record.metadata_available,
        "retracted": record.retracted,
        "retraction_note": record.retraction_note or "",
    }


def _dedupe(items: list[tuple[float, dict[str, Any]]]) -> list[tuple[float, dict[str, Any]]]:
    """同一篇文献可能被多个来源返回：按 DOI 或规范化题名去重，保留分数最高的一条。"""
    best: dict[str, tuple[float, dict[str, Any]]] = {}
    for score, record in items:
        key = (record.get("DOI") or "").lower() or _normalize_title(record)
        if key and (key not in best or score > best[key][0]):
            best[key] = (score, record)
    return sorted(best.values(), key=lambda pair: pair[0], reverse=True)


def _normalize_title(record: dict[str, Any]) -> str:
    titles = record.get("title") or [""]
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(titles[0] if titles else "").lower())
