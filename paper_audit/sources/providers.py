"""Crossref 之外的文献源客户端。每个类把对方的返回格式转换为 BibRecord。

Crossref 本身仍由 checks/_crossref.py 负责；这里只补 Crossref 覆盖不到的情况：
    DataCite        https://api.datacite.org     （arXiv 等使用 10.48550 前缀的 DOI 注册在这里）
    OpenAlex        https://api.openalex.org     （2026 年 2 月起需要 API key）
    Semantic Scholar https://api.semanticscholar.org/graph/v1
    arXiv           https://export.arxiv.org/api/query
    DBLP            https://dblp.org/search/publ/api
    豆瓣读书         https://book.douban.com/subject_search（中文图书/方志，可选）

各来源默认全部关闭，由环境变量 PA_EXTRA_SOURCES 控制（见 config.py）。
豆瓣网页可能限流或改版；失败只降级为人工核验，不能把空结果当成“图书不存在”。
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from html import unescape
from typing import Any, Optional
from urllib.parse import quote

from .base import BibRecord, HttpClient, SourceError


def _first(items: Any) -> Optional[str]:
    if isinstance(items, list):
        return str(items[0]) if items else None
    return str(items) if items else None


def _pages(first: Optional[str], last: Optional[str]) -> Optional[str]:
    if first and last and first != last:
        return f"{first}-{last}"
    return first or None


def _author_name(name: str) -> str:
    """“Kaiming He” → “He K”，与 Crossref 记录的姓氏写法保持一致。"""
    parts = (name or "").split()
    if len(parts) >= 2:
        return f"{parts[-1]} {''.join(p[0] for p in parts[:-1])}"
    return parts[0] if parts else ""


# ---------------------------------------------------------------------------
# DataCite
# ---------------------------------------------------------------------------

class DataCite:
    name = "datacite"
    base = "https://api.datacite.org"

    def __init__(self, http: HttpClient):
        self.http = http

    def lookup_doi(self, doi: str) -> Optional[BibRecord]:
        data = self.http.get(f"{self.base}/dois/{quote(doi, safe='/')}", cache_key=f"datacite:doi:{doi}")
        if not data or "data" not in data:
            return None
        a = data["data"].get("attributes", {})
        authors = []
        for c in a.get("creators", []) or []:
            family = c.get("familyName") or c.get("name") or ""
            given = c.get("givenName") or ""
            initials = "".join(p[0] for p in re.split(r"[\s\-.]+", given) if p)
            authors.append(f"{family} {initials}".strip())
        titles = a.get("titles") or [{}]
        container = (a.get("container") or {}).get("title") or a.get("publisher")
        arxiv = None
        if doi.lower().startswith("10.48550/arxiv."):
            arxiv = doi.split("arxiv.", 1)[1]
        return BibRecord(source=self.name, record_id=doi, url=f"https://doi.org/{doi}",
                         title=titles[0].get("title"), authors=authors,
                         year=str(a["publicationYear"]) if a.get("publicationYear") else None,
                         venue=container if isinstance(container, str) else None,
                         doi=doi.lower(), arxiv_id=arxiv,
                         type=(a.get("types") or {}).get("resourceTypeGeneral"))


# ---------------------------------------------------------------------------
# OpenAlex
# ---------------------------------------------------------------------------

class OpenAlex:
    name = "openalex"
    base = "https://api.openalex.org"

    def __init__(self, http: HttpClient, api_key: str = ""):
        self.http = http
        self.api_key = api_key
        # 2026 年 2 月起 OpenAlex 要求 API key，未配置时跳过该来源
        self.enabled = bool(api_key)

    def search(self, title: str, author: Optional[str] = None, year: Optional[str] = None) -> list[BibRecord]:
        params: dict[str, Any] = {"search": title, "per_page": 5}
        if self.api_key:
            params["api_key"] = self.api_key
        data = self.http.get(f"{self.base}/works", params=params, cache_key=f"openalex:search:{title}")
        return [self._record(w) for w in (data or {}).get("results", [])]

    def _record(self, w: dict) -> BibRecord:
        authors = []
        for au in w.get("authorships", []) or []:
            name = (au.get("author") or {}).get("display_name") or ""
            if name:
                authors.append(_author_name(name))
        biblio = w.get("biblio") or {}
        source = ((w.get("primary_location") or {}).get("source") or {})
        doi = (w.get("doi") or "").replace("https://doi.org/", "").lower() or None
        return BibRecord(source=self.name, record_id=w.get("id"), url=w.get("id"),
                         title=w.get("title") or w.get("display_name"), authors=authors,
                         year=str(w["publication_year"]) if w.get("publication_year") else None,
                         venue=source.get("display_name"), volume=biblio.get("volume"),
                         issue=biblio.get("issue"),
                         pages=_pages(biblio.get("first_page"), biblio.get("last_page")), doi=doi,
                         type=w.get("type"), retracted=bool(w.get("is_retracted")))


# ---------------------------------------------------------------------------
# Semantic Scholar
# ---------------------------------------------------------------------------

class SemanticScholar:
    name = "semantic_scholar"
    base = "https://api.semanticscholar.org/graph/v1"
    fields = "title,authors,year,venue,externalIds,journal"

    def __init__(self, http: HttpClient, api_key: str = ""):
        self.http = http
        self.api_key = api_key

    def search(self, title: str, author: Optional[str] = None, year: Optional[str] = None) -> list[BibRecord]:
        headers = {"x-api-key": self.api_key} if self.api_key else None
        data = self.http.get(f"{self.base}/paper/search",
                             params={"query": title, "limit": 5, "fields": self.fields},
                             headers=headers, cache_key=f"s2:search:{title}")
        return [self._record(p) for p in (data or {}).get("data", []) or []]

    def _record(self, p: dict) -> BibRecord:
        authors = []
        for a in p.get("authors", []) or []:
            name = _author_name(a.get("name") or "")
            if name:
                authors.append(name)
        ext = p.get("externalIds") or {}
        journal = p.get("journal") or {}
        return BibRecord(source=self.name, record_id=p.get("paperId"),
                         url=f"https://www.semanticscholar.org/paper/{p.get('paperId')}",
                         title=p.get("title"), authors=authors,
                         year=str(p["year"]) if p.get("year") else None,
                         venue=journal.get("name") or p.get("venue") or None,
                         volume=journal.get("volume"),
                         pages=(journal.get("pages") or "").strip() or None,
                         doi=(ext.get("DOI") or "").lower() or None, arxiv_id=ext.get("ArXiv"))


# ---------------------------------------------------------------------------
# SerpAPI · Google Scholar（可选，用于中文文献）
# ---------------------------------------------------------------------------

class SerpApiScholar:
    """通过 SerpAPI 的 Google Scholar 引擎做题名检索。

    CNKI / Google Scholar 本身没有可稳定调用的公开接口（会跳验证码或超时），
    配置 PA_SERPAPI_KEY 后由 SerpAPI 代为检索；不配置时只给人工核验链接。
    """

    name = "google_scholar"
    base = "https://serpapi.com/search.json"

    def __init__(self, http: HttpClient, api_key: str = ""):
        self.http = http
        self.api_key = api_key
        self.enabled = bool(api_key)

    def search(self, title: str, author: Optional[str] = None, year: Optional[str] = None) -> list[BibRecord]:
        if not self.enabled or not title:
            return []
        data = self.http.get(self.base,
                             params={"engine": "google_scholar", "q": title, "num": 5,
                                     "api_key": self.api_key},
                             cache_key=f"serpapi:scholar:{title}")
        return [self._record(item) for item in (data or {}).get("organic_results", []) or []
                if item.get("title")]

    def _record(self, item: dict) -> BibRecord:
        summary = ((item.get("publication_info") or {}).get("summary") or "").strip()
        year = re.search(r"\b(?:19|20)\d{2}\b", summary)
        authors = []
        head = summary.split(" - ", 1)[0]
        for part in re.split(r",\s*", head):
            part = part.strip()
            if part and not re.fullmatch(r"\d{4}", part):
                authors.append(part)
        venue = summary.split(" - ", 1)[1].split(",", 1)[0].strip() if " - " in summary else None
        return BibRecord(source=self.name, record_id=item.get("result_id") or item.get("link"),
                         url=item.get("link"), title=item.get("title"), authors=authors,
                         year=year.group(0) if year else None, venue=venue, type="web",
                         metadata_available=False)


# ---------------------------------------------------------------------------
# 豆瓣读书（可选，用于中文专著、方志等图书）
# ---------------------------------------------------------------------------

DOUBAN_DATA_RE = re.compile(r"window\.__DATA__\s*=\s*")
DOUBAN_YEAR_RE = re.compile(r"(?<!\d)((?:1[0-9]|20)\d{2})(?!\d)")


class DoubanBooks:
    """豆瓣读书网页搜索的只读适配。

    搜索页把结果内嵌在 window.__DATA__ JSON 中，没有稳定的公开 API。
    这里只提取书名、作者/出版社/年份摘要和详情页链接，并标记为“仅证明书目存在”，
    不参与卷期页码等字段比对。页面结构变化或触发反爬时抛出 SourceError，由调度层降级。
    """

    name = "douban_books"
    base = "https://book.douban.com/subject_search"

    def __init__(self, http: HttpClient):
        self.http = http

    def search(self, title: str, author: Optional[str] = None, year: Optional[str] = None) -> list[BibRecord]:
        if not title:
            return []
        query = " ".join(part for part in (title, author) if part)
        text = self.http.get(self.base, params={"search_text": query},
                             headers={"User-Agent": "Mozilla/5.0 (compatible; PaperAudit/1.0)"},
                             cache_key=f"douban:books:{query}", as_json=False)
        if not text:
            return []
        match = DOUBAN_DATA_RE.search(text)
        if not match:
            # 验证码页、地区限制页或页面改版：不能把“没有 JSON”误当成“没有这本书”
            raise SourceError("豆瓣读书页面没有返回可解析的搜索结果")
        try:
            data, _ = json.JSONDecoder().raw_decode(text[match.end():])
        except ValueError as exc:
            raise SourceError(f"豆瓣读书搜索结果无法解析：{exc}") from exc
        if isinstance(data, dict) and data.get("error_info"):
            # “搜索访问太频繁”时 items 也是空数组，绝不能据此判为“没有这本书”
            raise SourceError(f"豆瓣读书搜索暂不可用：{data['error_info']}")
        items = data.get("items", []) if isinstance(data, dict) else []
        records = []
        for item in items[:5]:
            if not isinstance(item, dict) or not item.get("title"):
                continue
            abstract = unescape(str(item.get("abstract") or "")).strip()
            segments = [part.strip() for part in abstract.split("/") if part.strip()]
            authors = [segments[0]] if segments else []
            years = DOUBAN_YEAR_RE.findall(abstract)
            records.append(BibRecord(
                source=self.name, record_id=str(item.get("id") or item.get("url") or ""),
                url=item.get("url") or None, title=unescape(str(item["title"]).strip()),
                authors=authors, year=years[-1] if years else None,
                venue=segments[1] if len(segments) > 1 else None,
                type="book", metadata_available=False,
            ))
        return records


# ---------------------------------------------------------------------------
# arXiv
# ---------------------------------------------------------------------------

ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


class Arxiv:
    name = "arxiv"
    base = "https://export.arxiv.org/api/query"

    def __init__(self, http: HttpClient):
        self.http = http

    def lookup_id(self, arxiv_id: str) -> Optional[BibRecord]:
        try:
            text = self.http.get(self.base, params={"id_list": arxiv_id}, cache_key=f"arxiv:id:{arxiv_id}",
                                 as_json=False)
        except SourceError:
            return self._lookup_abs(arxiv_id)      # API 超时/限流时改抓摘要页
        if not text:
            return self._lookup_abs(arxiv_id)
        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            raise SourceError(f"arXiv 返回内容无法解析：{exc}") from exc
        entry = root.find("a:entry", ATOM)
        record = self._record(entry) if entry is not None else None
        return record or self._lookup_abs(arxiv_id)

    def _lookup_abs(self, arxiv_id: str) -> Optional[BibRecord]:
        """arXiv API 不可用时抓 https://arxiv.org/abs/{id} 上的 citation_* 元标签。"""
        from .landing import parse_landing_page
        try:
            html = self.http.get(f"https://arxiv.org/abs/{quote(arxiv_id)}",
                                 headers={"Accept": "text/html"},
                                 cache_key=f"arxiv:abs:{arxiv_id}", as_json=False)
        except SourceError:
            return None
        parsed = parse_landing_page(html or "", doi="")
        if not parsed.title:
            return None
        return BibRecord(source=self.name, record_id=arxiv_id, url=f"https://arxiv.org/abs/{arxiv_id}",
                         title=parsed.title, authors=parsed.authors, year=parsed.year,
                         venue="arXiv", arxiv_id=arxiv_id, type="preprint")

    def search(self, title: str, author: Optional[str] = None, year: Optional[str] = None) -> list[BibRecord]:
        query = f'ti:"{title}"'
        if author:
            query += f' AND au:"{author}"'
        text = self.http.get(self.base, params={"search_query": query, "max_results": 5},
                             cache_key=f"arxiv:search:{query}", as_json=False)
        if not text:
            return []
        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            raise SourceError(f"arXiv 返回内容无法解析：{exc}") from exc
        return [record for entry in root.iterfind("a:entry", ATOM)
                if (record := self._record(entry)) is not None]

    def _record(self, entry: ET.Element) -> Optional[BibRecord]:
        title = " ".join((entry.findtext("a:title", default="", namespaces=ATOM)).split())
        if not title or title.lower() == "error":
            return None
        entry_id = entry.findtext("a:id", default="", namespaces=ATOM)
        arxiv_id = entry_id.rsplit("/", 1)[-1] if entry_id else None
        authors = []
        for name in entry.iterfind("a:author/a:name", ATOM):
            author = _author_name(name.text or "")
            if author:
                authors.append(author)
        published = entry.findtext("a:published", default="", namespaces=ATOM)
        doi = entry.findtext("arxiv:doi", default=None, namespaces=ATOM)
        return BibRecord(source=self.name, record_id=arxiv_id, url=entry_id or None,
                         title=title, authors=authors, year=published[:4] or None, venue="arXiv",
                         arxiv_id=arxiv_id, doi=doi.lower() if doi else None, type="preprint")


# ---------------------------------------------------------------------------
# DBLP
# ---------------------------------------------------------------------------

class Dblp:
    name = "dblp"
    base = "https://dblp.org/search/publ/api"

    def __init__(self, http: HttpClient):
        self.http = http

    def search(self, title: str, author: Optional[str] = None, year: Optional[str] = None) -> list[BibRecord]:
        data = self.http.get(self.base, params={"q": title, "format": "json", "h": 5},
                             cache_key=f"dblp:{title}")
        hits = (((data or {}).get("result") or {}).get("hits") or {}).get("hit") or []
        out = []
        for h in hits:
            info = h.get("info") or {}
            raw_authors = (info.get("authors") or {}).get("author") or []
            if isinstance(raw_authors, dict):
                raw_authors = [raw_authors]
            authors = []
            for a in raw_authors:
                name = re.sub(r"\s+\d{4}$", "", a.get("text", ""))
                author_name = _author_name(name)
                if author_name:
                    authors.append(author_name)
            out.append(BibRecord(source=self.name, record_id=info.get("key"), url=info.get("url"),
                                 title=(info.get("title") or "").rstrip("."), authors=authors,
                                 year=info.get("year"),
                                 venue=info.get("venue") if isinstance(info.get("venue"), str) else None,
                                 volume=info.get("volume"), pages=info.get("pages"),
                                 doi=(info.get("doi") or "").lower() or None))
        return out
