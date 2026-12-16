"""DOI 落地页元数据：针对在 Crossref / DataCite 查不到记录的中文期刊 DOI。

很多中文期刊的 DOI 由中文 DOI 注册机构（chndoi.org）或期刊自己的采编平台登记，
不在 Crossref 里。但用 `https://doi.org/{doi}` 访问时，落地页通常带有可解析的元数据：

- 期刊官网（如雷达学报、电子与信息学报使用的平台）：HTML <meta name="citation_*"> 标准标签；
- 中文 DOI 多重解析页（chndoi.org）："题名 / 作者 / 来源 / 出版年 / DOI码" 字段。

这里只负责把落地页 HTML 解析成 BibRecord；请求、缓存和限速由 resolver.landing_lookup 统一处理。
解析不到、页面上的 DOI 与请求的不一致（例如被重定向到期刊首页）时返回 None，不影响原流程。
"""

from __future__ import annotations

import re
from html import unescape
from typing import Optional

from .base import BibRecord

_META_TAG_RE = re.compile(r"<meta\b[^>]*>", re.I | re.S)
_YEAR_RE = re.compile(r"(?:19|20)\d{2}")


def _attr(tag: str, key: str) -> str:
    """取 HTML 标签里的属性值，支持双引号、单引号和无引号写法。"""
    match = re.search(rf"""\b{key}\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""", tag, re.I)
    if not match:
        return ""
    return next((group for group in match.groups() if group is not None), "").strip()


def _meta_values(html: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for tag in _META_TAG_RE.findall(html):
        name = (_attr(tag, "name") or _attr(tag, "property")).lower()
        content = unescape(_attr(tag, "content")).strip()
        if name and content:
            out.setdefault(name, []).append(content)
    return out


def _first(values: Optional[list[str]]) -> str:
    return values[0] if values else ""


def _pages(first: str, last: str) -> Optional[str]:
    if first and last and first != last:
        return f"{first}-{last}"
    return first or last or None


def _normalize_doi(doi: str) -> str:
    text = (doi or "").strip().lower()
    text = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text)
    return text.strip().rstrip(".,;")


def _from_highwire_meta(html: str, doi: str, url: str) -> Optional[BibRecord]:
    meta = _meta_values(html)
    title = _first(meta.get("citation_title"))
    if not title:
        return None
    page_doi = _first(meta.get("citation_doi"))
    if page_doi and doi and _normalize_doi(page_doi) != _normalize_doi(doi):
        return None
    authors = list(meta.get("citation_author") or [])
    if not authors:
        # citation_authors 是整串：“刘宁波, 丁昊, 黄勇” 或 “Smith J; Doe A”
        for chunk in meta.get("citation_authors") or []:
            authors += [part.strip() for part in re.split(r"[;；]", chunk) if part.strip()]
    authors = list(dict.fromkeys(authors))
    date = (_first(meta.get("citation_publication_date")) or _first(meta.get("citation_date"))
            or _first(meta.get("citation_online_date")))
    year = _YEAR_RE.search(date)
    venue = (_first(meta.get("citation_journal_title"))
             or _first(meta.get("citation_conference_title"))
             or _first(meta.get("citation_book_title")))
    return BibRecord(
        source="doi_landing",
        record_id=doi or page_doi or None,
        url=url or (f"https://doi.org/{doi}" if doi else None),
        title=title,
        authors=authors,
        year=year.group(0) if year else None,
        venue=venue or None,
        volume=_first(meta.get("citation_volume")) or None,
        issue=_first(meta.get("citation_issue")) or None,
        pages=_pages(_first(meta.get("citation_firstpage")), _first(meta.get("citation_lastpage"))),
        doi=_normalize_doi(doi or page_doi) or None,
        type="journal-article",
    )


def _label(text: str, label: str) -> str:
    # 只在同一行内取值：字段为空时不能把下一行的“出版机构”等误当成“来源”
    match = re.search(rf"[ \t]*{label}[ \t]*[：:][ \t]*([^\n]*)", text)
    return match.group(1).strip() if match else ""


def _from_chndoi_page(html: str, doi: str, url: str) -> Optional[BibRecord]:
    """解析中文 DOI 多重解析页（chndoi.org/Resolution/Handler）上的字段。"""
    text = re.sub(r"<br\s*/?>|</tr>|</p>|</div>", "\n", html, flags=re.I)
    text = unescape(re.sub(r"<[^>]+>", "", text))
    title = _label(text, "题名")
    if not title:
        return None
    page_doi = _label(text, r"DOI\s*码?")
    if page_doi and doi and _normalize_doi(page_doi) != _normalize_doi(doi):
        return None
    authors = [part.strip() for part in re.split(r"[;；、]", _label(text, "作者")) if part.strip()]
    year = _YEAR_RE.search(_label(text, "出版年"))
    return BibRecord(
        source="doi_landing",
        record_id=doi or page_doi or None,
        url=url or (f"https://doi.org/{doi}" if doi else None),
        title=title,
        authors=list(dict.fromkeys(authors)),
        year=year.group(0) if year else None,
        venue=_label(text, "来源") or None,
        doi=_normalize_doi(doi or page_doi) or None,
        type="journal-article",
    )


def parse_landing_page(html: str, doi: str = "", url: str = "") -> Optional[BibRecord]:
    """从 DOI 落地页解析文献记录；没有任何可用题名时返回 None。"""
    if not html:
        return None
    return _from_highwire_meta(html, doi, url) or _from_chndoi_page(html, doi, url)