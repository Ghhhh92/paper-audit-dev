"""Crossref 之外的文献源客户端。每个类把对方的返回格式转换为 BibRecord。

Crossref 本身仍由 checks/_crossref.py 负责；这里只补 Crossref 覆盖不到的情况：
    DataCite        https://api.datacite.org     （arXiv 等使用 10.48550 前缀的 DOI 注册在这里）
    OpenAlex        https://api.openalex.org     （未配 key 时共享免费额度，显式启用才访问）
    Semantic Scholar https://api.semanticscholar.org/graph/v1
    arXiv           https://export.arxiv.org/api/query
    DBLP            https://dblp.org/search/publ/api
    豆瓣读书         https://book.douban.com/subject_search（中文图书/方志，可选）
    Google Books    https://www.googleapis.com/books/v1/volumes（图书，可选）
    Open Library    https://openlibrary.org/search.json（图书，可选）
    维普检索网页      https://www.cqvip.com/search      （中文期刊题名兜底，可选）
    博查 Web Search  https://api.bochaai.com/v1/web-search（需 PA_BOCHA_API_KEY）
    360 搜索网页     https://www.so.com/s                （无 API key 的中文网页兜底，可选）

各来源默认全部关闭，由环境变量 PA_EXTRA_SOURCES 控制（见 config.py）。
豆瓣网页可能限流或改版；失败只降级为人工核验，不能把空结果当成“图书不存在”。
"""

from __future__ import annotations

import difflib
import json
import re
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET
from html import unescape
from typing import Any, Optional
from urllib.parse import quote, urlparse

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
        # 2026 年起 OpenAlex 优先要求 API key；未配置时仍可共享有限的免费日额度，
        # 因此只在显式启用 openalex 时才访问，避免默认审查消耗额度。
        self.enabled = True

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
# 维普检索网页兜底（可选，用于没有 DOI、Crossref 不收录的中文期刊文献）
# ---------------------------------------------------------------------------

CQVIP_SEARCH_URL = "https://www.cqvip.com/search"
CQVIP_BLOCKED_RE = re.compile(r"验证码|安全验证|访问过于频繁|异常访问")

# 维普检索页把结果放在 window.__NUXT__ 里，且 HTML 中的题名锚点是空的，
# 只能执行页面自带的 Nuxt 数据脚本拿到 records。这里用本机 Node 在隔离上下文里求值，
# 只取前 10 条记录的题名/作者/期刊/年份等基础字段，不执行任何页面脚本逻辑。
_CQVIP_NUXT_JS = r"""
const fs = require('fs');
const vm = require('vm');
const html = fs.readFileSync(0, 'utf8');
const i = html.indexOf('window.__NUXT__=');
if (i < 0) { process.stdout.write('[]'); process.exit(0); }
const j = html.indexOf('</script>', i);
if (j < 0) { process.stdout.write('[]'); process.exit(0); }
const sb = { window: {} };
try {
  vm.createContext(sb);
  vm.runInContext(html.slice(i, j), sb);
} catch (e) {
  process.stdout.write('[]');
  process.exit(0);
}
let recs = [];
(function walk(o) {
  if (!o || typeof o !== 'object' || recs.length) return;
  if (o.listData && Array.isArray(o.listData.records)) { recs = o.listData.records; return; }
  for (const k of Object.keys(o)) {
    walk(o[k]);
    if (recs.length) return;
  }
})(sb.window.__NUXT__);
const out = recs.slice(0, 10).map((r) => ({
  title: String(r.title || r.name || ''),
  year: r.year || ((r.journalInfo && r.journalInfo.year) || ''),
  authors: (r.authorInfo || []).map((a) => String(a.name || '')).filter(Boolean),
  journal: (r.journalInfo && r.journalInfo.name) || '',
  vol: (r.journalInfo && r.journalInfo.vol) || '',
  issue: (r.journalInfo && r.journalInfo.num) || '',
  begin: String(r.beginPage || ''),
  end: String(r.endPage || ''),
  id: String(r.id || ''),
  doi: String(r.doi || ''),
}));
process.stdout.write(JSON.stringify(out));
"""


def _web_norm(text: str) -> str:
    """网页匹配前去掉空格、标点和全半角差异，保留中文与字母数字。"""
    value = unicodedata.normalize("NFKC", str(text or "")).lower()
    return re.sub(r"[\W_]+", "", value)


def _clean_web_title(title: str) -> str:
    """去掉中文 APA/GB/T 题名后面可能粘连的期刊名。"""
    return re.split(r"[.．](?=[\u4e00-\u9fff])", (title or "").strip(), maxsplit=1)[0].strip()


def _web_number_tokens(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"\d+", unicodedata.normalize("NFKC", str(text or ""))))


def _web_title_score(cited: str, candidate: str) -> float:
    """题名相似度；数字不同直接拒绝，避免把改年份的编造题名匹配到真实论文。"""
    a, b = _web_norm(cited), _web_norm(candidate)
    if not a or not b:
        return 0.0
    if _web_number_tokens(cited) != _web_number_tokens(candidate):
        return 0.0
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    if a in b or b in a:
        ratio = max(ratio, min(len(a), len(b)) / max(len(a), len(b)))
    return ratio


_HTML_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.S | re.I)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SO_RESULT_RE = re.compile(r'<h3[^>]*class="[^"]*\bres-title\b[^"]*"[^>]*>', re.I)
_HTML_ANCHOR_RE = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.S | re.I)
_HTML_HREF_RE = re.compile(r'\bhref="([^"]+)"', re.I)
_HTML_MDURL_RE = re.compile(r'\bdata-mdurl="([^"]+)"', re.I)


def _visible_text(fragment: str) -> str:
    text = _HTML_SCRIPT_STYLE_RE.sub(" ", fragment or "")
    text = _HTML_TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", unescape(text)).strip()


def _web_corroborated(text: str, author: Optional[str], year: Optional[str], venue: Optional[str]) -> bool:
    """网页结果除了题名，还要有作者或期刊/出处佐证；作者与出处都缺失时退到年份。"""
    norm = _web_norm(text)
    author_norm = _web_norm(author or "")
    venue_norm = _web_norm(venue or "")
    author_ok = len(author_norm) >= 2 and author_norm in norm
    venue_ok = len(venue_norm) >= 2 and venue_norm in norm
    if author_norm or venue_norm:
        return author_ok or venue_ok
    return bool(year and str(year) in (text or ""))


def _web_records_from_candidates(source: str, title: str, author: Optional[str], year: Optional[str],
                                 venue: Optional[str], candidates: list[tuple[str, str, str]]) -> list[BibRecord]:
    """把网页搜索结果按“题名高相似 + 作者/出处佐证”过滤后转换成只证明存在性的 BibRecord。"""
    matched: list[tuple[float, str, str, Optional[str]]] = []
    for rec_title, url, text in candidates:
        if not rec_title:
            continue
        score = _web_title_score(title, rec_title)
        head = re.split(r"\s+[-–—_|｜]\s+", rec_title, maxsplit=1)[0].strip()
        if head and head != rec_title:
            head_score = _web_title_score(title, head)
            if head_score > score:
                rec_title, score = head, head_score
        if score < 0.93:
            continue
        if not _web_corroborated(text, author, year, venue):
            continue
        rec_year = str(year) if year and str(year) in text else None
        matched.append((score, rec_title, url, rec_year))
    matched.sort(key=lambda item: item[0], reverse=True)
    seen: set[str] = set()
    records: list[BibRecord] = []
    for _, rec_title, url, rec_year in matched:
        key = _web_norm(url or rec_title)
        if key in seen:
            continue
        seen.add(key)
        records.append(BibRecord(
            source=source, record_id=url or rec_title, url=url or None,
            title=rec_title, authors=[], year=rec_year, type="web", metadata_available=False))
        if len(records) >= 3:
            break
    return records


def _extract_cqvip_records(html: str) -> list[dict]:
    """解析维普检索页中的 Nuxt records；Node 不可用或页面改版时返回空。"""
    if "window.__NUXT__=" not in html:
        return []
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            ["node", "-e", _CQVIP_NUXT_JS],
            input=html, text=True, encoding="utf-8", errors="replace",
            capture_output=True, timeout=12, **kwargs,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []
    try:
        data = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError:
        return []
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


class CqvipWeb:
    """维普检索页的只读兜底（仅在 PA_EXTRA_SOURCES 含 web_search 时启用）。

    只做“文献确实存在”的证据（metadata_available=False），不参与卷期页码等字段比对。
    题名允许轻微的写法差异（例如“近10年”与“近10年来”），但数字不一致直接拒绝；
    同时要求年份一致，并有作者或期刊/年份佐证，避免把搜索词回显或近似标题误判为真实文献。
    """

    name = "web_search"
    base = CQVIP_SEARCH_URL

    def __init__(self, http: HttpClient):
        self.http = http

    def search(self, title: str, author: Optional[str] = None, year: Optional[str] = None,
               venue: Optional[str] = None) -> list[BibRecord]:
        title = _clean_web_title(title)
        if not title:
            return []
        # 维普检索页默认按题名/摘要匹配，附加作者词反而经常把精确结果挤掉（实测
        # “市场化与人际信任变迁 辛自强”返回 0 条，只用题名能命中）；作者和期刊
        # 由下面拿到记录后再核对，不用来拼查询词。
        query = title
        html = self.http.get(
            self.base, params={"k": query},
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                   "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
                     "Accept-Language": "zh-CN,zh;q=0.9"},
            cache_key=f"cqvip:title:{_web_norm(title)}", as_json=False)
        if not html:
            return []
        if "window.__NUXT__=" not in html and CQVIP_BLOCKED_RE.search(html):
            raise SourceError("维普检索触发安全验证")

        author_norm = _web_norm(author or "")
        venue_norm = _web_norm(venue or "")
        matched: list[tuple[float, dict, str]] = []
        for item in _extract_cqvip_records(html):
            rec_title = str(item.get("title") or "").strip()
            score = _web_title_score(title, rec_title)
            if score < 0.93:
                continue
            rec_year = str(item.get("year") or "").strip()
            if year and rec_year and str(year) != rec_year:
                continue
            authors = [str(a) for a in (item.get("authors") or []) if str(a).strip()]
            author_ok = bool(author_norm and any(author_norm in _web_norm(a) for a in authors))
            rec_venue = str(item.get("journal") or "").strip()
            venue_ok = bool(venue_norm and _web_norm(rec_venue)
                            and (venue_norm in _web_norm(rec_venue) or _web_norm(rec_venue) in venue_norm))
            # 至少要有作者或期刊佐证；两者都识别不到时仅靠题名/年份容易误伤，交给人工。
            if not (author_ok or venue_ok):
                continue
            matched.append((score, item, rec_title))

        records: list[BibRecord] = []
        for _, item, rec_title in sorted(matched, key=lambda x: x[0], reverse=True)[:2]:
            rid = str(item.get("id") or "")
            url = f"https://www.cqvip.com/doc/journal/{rid}" if rid else None
            authors = [str(a) for a in (item.get("authors") or []) if str(a).strip()]
            year_val = str(item.get("year") or "").strip() or None
            venue_val = str(item.get("journal") or "").strip() or None
            records.append(BibRecord(
                source=self.name, record_id=rid or (url or re.sub(r"\s+", "", rec_title)),
                url=url, title=rec_title, authors=authors, year=year_val, venue=venue_val,
                volume=str(item.get("vol") or "").strip() or None,
                issue=str(item.get("issue") or "").strip() or None,
                pages=_pages(str(item.get("begin") or "").strip() or None,
                             str(item.get("end") or "").strip() or None),
                doi=str(item.get("doi") or "").strip() or None,
                type="web", metadata_available=False,
            ))
        return records


# ---------------------------------------------------------------------------
# 通用网页搜索（博查 API / 360 搜索网页兜底）
# ---------------------------------------------------------------------------

class BochaWeb:
    """博查 Web Search API（PA_BOCHA_API_KEY）；只确认网页上存在匹配题名和作者/出处的记录。"""

    name = "bocha"
    base = "https://api.bochaai.com/v1/web-search"

    def __init__(self, http: HttpClient, api_key: str = ""):
        self.http = http
        self.api_key = api_key
        self.enabled = bool(api_key)

    def search(self, title: str, author: Optional[str] = None, year: Optional[str] = None,
               venue: Optional[str] = None) -> list[BibRecord]:
        if not self.enabled or not title:
            return []
        query = " ".join(part for part in (title, author) if part)
        data = self.http.post(
            self.base, json_body={"query": query, "summary": True, "count": 10},
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            cache_key=f"bocha:web:{_web_norm(query)}")
        if not data:
            return []
        if isinstance(data, dict) and data.get("code") not in (None, 200):
            raise SourceError(f"博查检索失败：{data.get('msg') or data.get('code')}")
        pages = ((data or {}).get("data") or {}).get("webPages") or {}
        values = pages.get("value") if isinstance(pages, dict) else pages
        candidates = []
        for item in (values or [])[:10]:
            if not isinstance(item, dict):
                continue
            rec_title = str(item.get("name") or item.get("title") or "").strip()
            url = str(item.get("url") or "").strip()
            snippet = str(item.get("snippet") or item.get("summary") or "")
            site = str(item.get("siteName") or "")
            candidates.append((rec_title, url, f"{rec_title} {snippet} {site}"))
        return _web_records_from_candidates(self.name, title, author, year, venue, candidates)


class SoWeb:
    """360 搜索结果页兜底（无搜索 API key 时使用）；结果只证明网页题名存在。"""

    name = "web_cn"
    base = "https://www.so.com/s"

    def __init__(self, http: HttpClient):
        self.http = http

    def search(self, title: str, author: Optional[str] = None, year: Optional[str] = None,
               venue: Optional[str] = None) -> list[BibRecord]:
        if not title:
            return []
        query = " ".join(part for part in (title, author) if part)
        html = self.http.get(
            self.base, params={"q": query},
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                   "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
                     "Accept-Language": "zh-CN,zh;q=0.9"},
            cache_key=f"so:web:{_web_norm(query)}", as_json=False)
        if not html:
            return []
        starts = [m.start() for m in _SO_RESULT_RE.finditer(html)]
        if not starts and ("安全验证" in html or "验证码" in html):
            raise SourceError("360 搜索触发安全验证")
        candidates = []
        for index, start in enumerate(starts[:10]):
            end = starts[index + 1] if index + 1 < len(starts) else min(len(html), start + 5000)
            chunk = html[start:end]
            anchor = _HTML_ANCHOR_RE.search(chunk)
            if not anchor:
                continue
            attrs, inner = anchor.groups()
            url_match = _HTML_MDURL_RE.search(attrs) or _HTML_HREF_RE.search(attrs)
            url = unescape(url_match.group(1)) if url_match else ""
            if url.startswith("/"):
                url = "https://www.so.com" + url
            rec_title = _visible_text(inner)
            candidates.append((rec_title, url, _visible_text(chunk)))
        return _web_records_from_candidates(self.name, title, author, year, venue, candidates)


# ---------------------------------------------------------------------------
# 图书元数据源：Google Books / Open Library
# ---------------------------------------------------------------------------

class GoogleBooks:
    """Google Books Volumes API（可选 key 提高配额），只确认书目存在，不比对具体版本。"""

    name = "google_books"
    base = "https://www.googleapis.com/books/v1/volumes"

    def __init__(self, http: HttpClient, api_key: str = ""):
        self.http = http
        self.api_key = api_key

    def search(self, title: str, author: Optional[str] = None, year: Optional[str] = None,
               venue: Optional[str] = None) -> list[BibRecord]:
        if not title:
            return []
        params: dict[str, Any] = {"q": f"intitle:{title}", "maxResults": 5}
        if self.api_key:
            params["key"] = self.api_key
        data = self.http.get(self.base, params=params, cache_key=f"googlebooks:search:{_web_norm(title)}")
        records = []
        for item in (data or {}).get("items", []) or []:
            info = item.get("volumeInfo") or {}
            published = str(info.get("publishedDate") or "")
            year_match = re.search(r"(?:19|20)\d{2}", published)
            ids = {str(x.get("type")): str(x.get("identifier") or "")
                   for x in (info.get("industryIdentifiers") or []) if isinstance(x, dict)}
            volume_id = str(item.get("id") or "")
            url = (info.get("infoLink") or info.get("canonicalVolumeLink") or info.get("previewLink")
                   or (f"https://books.google.com/books?id={volume_id}" if volume_id else None))
            records.append(BibRecord(
                source=self.name, record_id=volume_id or url, url=url, title=info.get("title"),
                authors=[str(a) for a in (info.get("authors") or []) if str(a).strip()],
                year=year_match.group(0) if year_match else None, venue=info.get("publisher"),
                doi=None, type="book", metadata_available=False))
            if ids:
                records[-1].record_id = volume_id or next(iter(ids.values()), url)
        return records


class OpenLibrary:
    """Open Library Search API（无需 key），只确认书目存在，不比对具体版本。"""

    name = "open_library"
    base = "https://openlibrary.org/search.json"

    def __init__(self, http: HttpClient):
        self.http = http

    def search(self, title: str, author: Optional[str] = None, year: Optional[str] = None,
               venue: Optional[str] = None) -> list[BibRecord]:
        if not title:
            return []
        params = {"title": title, "limit": 5,
                  "fields": "key,title,author_name,first_publish_year,publisher,isbn,edition_key"}
        data = self.http.get(self.base, params=params, cache_key=f"openlibrary:search:{_web_norm(title)}")
        records = []
        for doc in (data or {}).get("docs", []) or []:
            key = str(doc.get("key") or "")
            publisher = doc.get("publisher") or []
            if isinstance(publisher, list):
                publisher = publisher[0] if publisher else None
            records.append(BibRecord(
                source=self.name, record_id=key or str(doc.get("title") or ""),
                url=f"https://openlibrary.org{key}" if key.startswith("/") else None,
                title=doc.get("title"),
                authors=[str(a) for a in (doc.get("author_name") or []) if str(a).strip()],
                year=str(doc["first_publish_year"]) if doc.get("first_publish_year") else None,
                venue=str(publisher) if publisher else None, type="book", metadata_available=False))
        return records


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
