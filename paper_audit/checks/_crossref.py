"""Crossref 核验工具（T5 与 T6 共用）。

只做最小实现：DOI 查询、题名检索、候选打分、同一次审查内的结果缓存。
所有请求都通过调用方传入的 http（即 ctx.services.http），测试时会换成模拟接口。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Optional
from urllib.parse import quote

CROSSREF_WORKS = "https://api.crossref.org/works"
DOI_TITLE_MATCH = 0.9
ACCEPT_SCORE = 0.85
REJECT_SCORE = 0.6


@dataclass
class Resolution:
    status: str                         # verified / weak_match / not_found / error
    record: Optional[dict[str, Any]] = None
    score: float = 0.0
    doi_not_found: bool = False
    doi_record: Optional[dict[str, Any]] = None
    doi_points_elsewhere: bool = False
    candidates: list[tuple[float, dict[str, Any]]] = field(default_factory=list)
    error: str = ""


_CACHE: dict[tuple[int, str, str], Resolution] = {}


def resolve(http, ref) -> Resolution:
    """核验一条参考文献；同一条文献在同一个 http 客户端下只请求一次。"""
    key = (id(http), (ref.doi or "").lower(), _normalize(ref.title) + "|" + ref.year)
    if key in _CACHE:
        return _CACHE[key]
    try:
        result = _resolve(http, ref)
    except Exception as exc:  # 网络或 JSON 解析错误：单项失败，不影响其他文献
        result = Resolution(status="error", error=f"{type(exc).__name__}: {exc}")
    _CACHE[key] = result
    return result


def _resolve(http, ref) -> Resolution:
    doi_record = None
    doi_not_found = False

    if ref.doi:
        doi_record = _lookup_doi(http, ref.doi)
        if doi_record:
            if _title_similarity(ref.title, _title(doi_record)) >= DOI_TITLE_MATCH:
                return Resolution("verified", record=doi_record, score=1.0,
                                  doi_record=doi_record)
        else:
            doi_not_found = True

    candidates = _search(http, ref)
    if candidates:
        best_score, best_record = candidates[0]
        if best_score >= ACCEPT_SCORE:
            return Resolution("verified", record=best_record, score=best_score,
                              doi_not_found=doi_not_found, doi_record=doi_record,
                              doi_points_elsewhere=bool(doi_record and doi_record is not best_record),
                              candidates=candidates)
        if best_score >= REJECT_SCORE:
            return Resolution("weak_match", score=best_score, doi_not_found=doi_not_found,
                              doi_record=doi_record,
                              doi_points_elsewhere=bool(doi_record and doi_record is not best_record),
                              candidates=candidates)

    return Resolution("not_found", doi_not_found=doi_not_found, doi_record=doi_record,
                      doi_points_elsewhere=bool(doi_record), candidates=candidates)


def _lookup_doi(http, doi: str) -> Optional[dict[str, Any]]:
    url = f"{CROSSREF_WORKS}/{quote(doi, safe='/')}"
    resp = http.get(url)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.json()["message"]


def _search(http, ref) -> list[tuple[float, dict[str, Any]]]:
    author = _surname(ref.authors[0]) if ref.authors else ""
    query = " ".join(part for part in (ref.title, author, ref.year) if part)
    resp = http.get(CROSSREF_WORKS, params={"query.bibliographic": query, "rows": 5})
    resp.raise_for_status()
    items = resp.json().get("message", {}).get("items", [])
    scored = [(_score(ref, item), item) for item in items if isinstance(item, dict)]
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return scored


def _score(ref, record: dict[str, Any]) -> float:
    title = _title_similarity(ref.title, _title(record))
    author = 0.0
    if ref.authors:
        author = 1.0 if _same_surname(ref.authors[0], _record_authors(record)) else 0.0
    year = 0.0
    if ref.year and _year(record):
        year = 1.0 if ref.year == _year(record) else 0.0
    return round(0.6 * title + 0.25 * author + 0.15 * year, 3)


def _title_similarity(a: str, b: str) -> float:
    a, b = _normalize(a), _normalize(b)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (text or "").lower())


def _surname(name: str) -> str:
    parts = re.findall(r"[A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff'’-]*", name or "")
    return parts[-1] if parts else (name or "").strip()


def _same_surname(cited: str, record_authors: list[str]) -> bool:
    surname = _surname(cited).lower()
    return any(_surname(author).lower() == surname for author in record_authors)


def _record_authors(record: dict[str, Any]) -> list[str]:
    authors = record.get("author") or []
    return [str(a.get("family", "")) for a in authors if isinstance(a, dict)]


def _title(record: dict[str, Any]) -> str:
    titles = record.get("title") or [""]
    return str(titles[0]) if titles else ""


def _year(record: dict[str, Any]) -> str:
    parts = (record.get("issued") or {}).get("date-parts") or [[None]]
    return str(parts[0][0]) if parts and parts[0] else ""
