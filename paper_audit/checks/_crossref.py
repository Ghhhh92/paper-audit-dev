"""Crossref 核验工具（T5 与 T6 共用）。

DOI 查询、题名检索、候选打分、同一次审查内的结果缓存。
所有请求都通过调用方传入的 http（即 ctx.services.http），测试时会换成模拟接口。

补充来源（可选）：
- Crossref 查不到 DOI 时，先问 DataCite（arXiv 等等），再问 doi.org 是否存在；
- Crossref 题名检索没有可靠匹配时，可按 PA_EXTRA_SOURCES 查询 OpenAlex、Semantic Scholar、
  arXiv、DBLP，结果转换成 Crossref 记录格式后与 Crossref 候选一起打分；
- 额外来源默认关闭，中文文献也不查这些来源。

中文文献的特殊处理：
- 很多中文期刊的 DOI 不在 Crossref 登记（由其他 DOI 注册机构登记），Crossref 查不到时
  再问 doi.org 的 Handle 接口，DOI 存在就继续抓 DOI 落地页上的标准元数据（citation_* 标签
  或中文 DOI 多重解析页字段）；仍拿不到元数据才算“DOI 有效但无法比对”；
- 中文期刊在 Crossref 登记的记录常常只有英文题名，此时按年份、卷期、页码比对。
"""

from __future__ import annotations

import html
import re
import threading
import time
import unicodedata
import weakref
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Optional
from urllib.parse import quote

from ..parser import author_surname
from ..parser.references import SURNAME_PARTICLES
from ..sources.base import NOT_FOUND
from ..sources.direct import direct_url_lookup
from ..sources.resolver import (arxiv_lookup, bib_to_crossref, datacite_lookup, landing_lookup,
                                search_books, search_extra, source_cache)

CROSSREF_WORKS = "https://api.crossref.org/works"
DOI_HANDLES = "https://doi.org/api/handles"
DOI_TITLE_MATCH = 0.9
ACCEPT_SCORE = 0.85
REJECT_SCORE = 0.6

BOOK_DOC_TYPES = {"M", "G", "Z"}
NON_BOOK_DOC_TYPES = {"J", "C", "D", "N", "P", "EB", "DB", "CP", "R", "S"}
ANCIENT_BOOK_RE = re.compile(r"卷\s*\d+|乾隆|光绪|嘉靖|同治|万历|康熙|雍正|顺治|民国|刊本|刻本|抄本|钞本")
BOOK_TITLE_RE = re.compile(r"《([^》]{2,80})》")


def retraction_note(record: Optional[dict[str, Any]]) -> str:
    """返回撤稿说明；没有撤稿信息时返回空字符串。

    Crossref 用 updated-by 列出撤稿声明（含 Retraction Watch 数据），
    额外来源（OpenAlex 等）在转换记录时写入 retracted / retraction_note。
    """
    if not record:
        return ""
    if record.get("retracted"):
        return str(record.get("retraction_note") or "外部来源将这条文献标记为已撤稿")
    for update in record.get("updated-by") or []:
        if "retract" in str(update.get("type", "")).lower():
            doi = update.get("DOI")
            return f"撤稿声明 DOI：{doi}" if doi else "Crossref 记录包含撤稿声明"
    return ""


@dataclass
class Resolution:
    status: str                         # verified / doi_registered / weak_match / not_found / error
    record: Optional[dict[str, Any]] = None
    score: float = 0.0
    doi_not_found: bool = False         # Crossref 和 doi.org 都查不到这个 DOI
    doi_elsewhere: bool = False         # DOI 存在，但不是 Crossref 登记的（无法取得题名等信息）
    doi_record: Optional[dict[str, Any]] = None
    doi_points_elsewhere: bool = False
    candidates: list[tuple[float, dict[str, Any]]] = field(default_factory=list)
    error: str = ""


# 每个 http 客户端（即每次审查）一份缓存。用弱引用：客户端关闭回收后缓存随之消失；
# 不能用 id(http) 作键，旧客户端回收后新客户端可能拿到相同的 id，读到上一次审查的结果
_CACHE: "weakref.WeakKeyDictionary[Any, dict[tuple[str, str], Resolution]]" = weakref.WeakKeyDictionary()
_CACHE_LOCK = threading.Lock()

RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_RETRIES = 4
MAX_RETRY_WAIT = 30.0

# 同一个 http 客户端里，某个线程收到 429 后记下“冷却到什么时候”，
# 其他并发线程接下来请求前也先等一等，避免继续撞限流。
_COOLDOWNS: "weakref.WeakKeyDictionary[Any, float]" = weakref.WeakKeyDictionary()
_COOLDOWN_LOCK = threading.Lock()


def resolve(http, ref, adjudicator=None) -> Resolution:
    """核验一条参考文献；同一条文献在同一个 http 客户端下只请求一次。

    adjudicator：可选的大模型裁决函数，只在“弱匹配”时调用，返回候选下标或 None。
    """
    with _CACHE_LOCK:
        cache = _CACHE.setdefault(http, {})
    key = ((ref.doi or "").lower(), _normalize(ref.title) + "|" + ref.year)
    if key in cache:
        return cache[key]
    try:
        result = _resolve(http, ref, adjudicator)
    except Exception as exc:  # 网络或 JSON 解析错误：单项失败，不影响其他文献
        result = Resolution(status="error", error=f"{type(exc).__name__}: {exc}")
    cache[key] = result
    return result


def resolve_all(http, refs, workers: int = 2, adjudicator=None) -> dict[str, Resolution]:
    """并发核验一组文献，返回 {ref.label: Resolution}；后续 resolve 会命中缓存。"""
    if not refs:
        return {}
    workers = max(1, min(int(workers or 1), 4))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda ref: resolve(http, ref, adjudicator), refs))
    return {ref.label: result for ref, result in zip(refs, results)}


# 进程级重试统计；核查项运行前后取差，写入 CheckOutcome.details，便于报告/UI 观察限流与网络抖动。
RETRY_STATS = {"retry_count": 0, "retry_success": 0, "retry_exhausted": 0}
_RETRY_STATS_LOCK = threading.Lock()


def retry_stats_snapshot() -> dict[str, int]:
    with _RETRY_STATS_LOCK:
        return dict(RETRY_STATS)


def _retry_stats_incr(key: str) -> None:
    with _RETRY_STATS_LOCK:
        RETRY_STATS[key] = RETRY_STATS.get(key, 0) + 1


def _retryable_network_error(exc: Exception) -> bool:
    """连接重置、读取超时、SSL/代理错误等瞬时网络异常可以退避重试；4xx/解析错误不重试。"""
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return True
    name = type(exc).__name__.lower()
    return any(key in name for key in ("timeout", "connect", "proxy", "ssl", "network", "remotedisconnect",
                                       "readerror", "protoclerror", "protocolerror"))


def _get(http, url: str, params: Optional[dict] = None):
    """所有 Crossref / doi.org 请求都走这里；429、5xx 和瞬时网络异常最多重试 4 次，
    收到 429 时按 Retry-After（没有则指数退避）等待，并让同客户端的并发线程一起放缓。"""
    delay = 1.0
    for attempt in range(MAX_RETRIES + 1):
        if attempt:
            _retry_stats_incr("retry_count")
            _wait_cooldown(http)
        kwargs = {"params": params} if params is not None else {}
        try:
            resp = http.get(url, **kwargs)
        except Exception as exc:
            if attempt >= MAX_RETRIES or not _retryable_network_error(exc):
                if attempt:
                    _retry_stats_incr("retry_exhausted")
                raise
            pause = max(0.0, min(delay, MAX_RETRY_WAIT))
            time.sleep(pause)
            delay = min(delay * 2, 16)
            continue
        if resp.status_code not in RETRY_STATUSES:
            if attempt:
                _retry_stats_incr("retry_success")
            return resp
        if attempt >= MAX_RETRIES:
            _retry_stats_incr("retry_exhausted")
            raise RuntimeError(f"HTTP {resp.status_code}")
        wait = _retry_after(resp)
        pause = wait if wait is not None else delay
        pause = max(0.0, min(pause, MAX_RETRY_WAIT))
        if resp.status_code == 429:
            _note_rate_limit(http, pause)
        time.sleep(pause)
        delay = min(delay * 2, 16)
    raise RuntimeError("HTTP 请求失败")


def _wait_cooldown(http) -> None:
    now = time.monotonic()
    with _COOLDOWN_LOCK:
        until = _COOLDOWNS.get(http, 0.0)
    remaining = until - now
    if remaining > 0:
        time.sleep(min(remaining, MAX_RETRY_WAIT))


def _note_rate_limit(http, seconds: float) -> None:
    if seconds <= 0:
        return
    with _COOLDOWN_LOCK:
        until = max(_COOLDOWNS.get(http, 0.0), time.monotonic() + seconds)
        _COOLDOWNS[http] = until


def _cached_fetch(cache_key: str, fetch):
    """Crossref 查询结果写入与其他外部源共用的 SQLite 缓存，重复审查同一篇论文不再重复请求。"""
    cache = source_cache()
    if cache is not None:
        hit = cache.get(cache_key)
        if hit is not None:
            return None if hit == NOT_FOUND else hit
    value = fetch()
    if cache is not None:
        cache.set(cache_key, NOT_FOUND if value is None else value)
    return value


def _retry_after(resp) -> Optional[float]:
    raw = resp.headers.get("Retry-After")
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _arxiv_authors_in_raw(ref, record: dict[str, Any]) -> bool:
    """原文明确写了 arXiv 编号时，若 arXiv 记录前几位作者姓氏都出现在引文原文里，确认同一篇。"""
    raw_norm = _normalize(getattr(ref, "raw", "") or "")
    authors = (record.get("author") or [])[:3]
    families: list[str] = []
    for author in authors:
        family = author.get("family") or ""
        if not family and author.get("name"):
            family = str(author["name"]).split()[-1]
        if family:
            families.append(_normalize(str(family)))
    if not families:
        return False
    hits = sum(1 for family in families if len(family) >= 3 and family in raw_norm)
    return hits >= min(2, len(families))


def _resolve(http, ref, adjudicator=None) -> Resolution:
    doi_record = None
    doi_not_found = doi_elsewhere = False

    if ref.doi:
        doi_record = _lookup_doi(http, ref.doi) or datacite_lookup(http, ref.doi)
        if not doi_record:
            if _doi_registered(http, ref.doi):
                # DOI 由其他机构登记（中文期刊常见）：到 DOI 落地页取题名、作者等元数据
                doi_record = landing_lookup(http, ref.doi)
                if not doi_record:
                    doi_elsewhere = True
            else:
                doi_not_found = True
        if doi_record:
            if (_title_similarity(ref.title, _title(doi_record)) >= DOI_TITLE_MATCH
                    or _cross_language_match(ref, doi_record)
                    or _same_work(ref, doi_record)):
                return Resolution("verified", record=doi_record, score=1.0, doi_record=doi_record)

    # arXiv 编号能唯一确定文献；先按编号核验，避免题名检索匹配到年份或来源不对的版本
    if ref.arxiv_id:
        arxiv_record = arxiv_lookup(http, ref.arxiv_id)
        if arxiv_record:
            if not ref.title:
                return Resolution("verified", record=arxiv_record, score=1.0)
            score = _score(ref, arxiv_record)
            if score >= REJECT_SCORE:
                return Resolution("verified", record=arxiv_record, score=score)
            # 题名解析失败（如把作者串当成题名）时，用 arXiv 记录的作者姓氏与原文互证
            if _arxiv_authors_in_raw(ref, arxiv_record):
                return Resolution("verified", record=arxiv_record, score=max(score, ACCEPT_SCORE))

    # 图书（中文图书/方志以及带 M/G/Z 类型标识的专著）在 Crossref 的覆盖率低，
    # 且 Crossref 限流不应阻止图书源补查。
    # 先查图书源；未达到严格阈值时仍走原 Crossref 流程，不改变其他类型文献的行为。
    book_candidates: list[tuple[float, dict[str, Any]]] = []
    if _is_book(ref):
        book_ref = _book_query_ref(ref)
        book_candidates = search_books(http, book_ref, lambda cited, record: _score_book(book_ref, record),
                                        ACCEPT_SCORE)
        if book_candidates and book_candidates[0][0] >= ACCEPT_SCORE:
            return Resolution("verified", record=book_candidates[0][1], score=book_candidates[0][0],
                              doi_not_found=doi_not_found, doi_record=doi_record,
                              candidates=book_candidates)
        if book_ref is not ref:
            # 解析题名是“作者, 年份”或纯年份时，不再拿它检索 Crossref，也不允许弱匹配裁决升级。
            # 保留 doi_record，供外层继续独立判断 DOI 张冠李戴。
            return Resolution("not_found", doi_not_found=doi_not_found, doi_record=doi_record,
                              doi_points_elsewhere=bool(doi_record), candidates=book_candidates)

    candidates = _search(http, ref)
    if not candidates or candidates[0][0] < ACCEPT_SCORE:
        # 参考文献自带 URL 时直接抓原文页面/PDF 比对题名；比查维普/360 快且准确
        direct = direct_url_lookup(http, ref)
        if direct:
            title_score, direct_record = direct
            record = bib_to_crossref(direct_record)
            year_match = 1.0 if ref.year and _year(record) and ref.year == _year(record) else 0.0
            score = round(0.9 * title_score + 0.1 * year_match, 3)
            if score >= ACCEPT_SCORE:
                return Resolution("verified", record=record, score=score,
                                  doi_not_found=doi_not_found, doi_record=doi_record,
                                  doi_points_elsewhere=bool(doi_record and doi_record is not record),
                                  candidates=[(score, record)])
        extra = search_extra(http, ref, _score, ACCEPT_SCORE)
        if extra:
            candidates = _merge_candidates(ref, candidates, extra)
    if candidates:
        best_score, best_record = candidates[0]
        if best_score >= ACCEPT_SCORE:
            return Resolution("verified", record=best_record, score=best_score,
                              doi_not_found=doi_not_found, doi_record=doi_record,
                              doi_points_elsewhere=bool(doi_record and doi_record is not best_record),
                              candidates=candidates)
    if doi_elsewhere:      # DOI 有效但拿不到元数据：文献存在，只是无法比对题名
        return Resolution("doi_registered", doi_elsewhere=True, candidates=candidates)
    if candidates and candidates[0][0] >= REJECT_SCORE:
        if adjudicator:
            pick = adjudicator(ref, candidates[:3])
            if pick is not None and 0 <= pick < min(3, len(candidates)):
                score, record = candidates[pick]
                return Resolution("verified", record=record, score=score,
                                  doi_not_found=doi_not_found, doi_record=doi_record,
                                  doi_points_elsewhere=bool(doi_record and doi_record is not record),
                                  candidates=candidates)
        return Resolution("weak_match", score=candidates[0][0], doi_not_found=doi_not_found,
                          doi_record=doi_record,
                          doi_points_elsewhere=bool(doi_record and doi_record is not candidates[0][1]),
                          candidates=candidates)

    return Resolution("not_found", doi_not_found=doi_not_found, doi_record=doi_record,
                      doi_points_elsewhere=bool(doi_record), candidates=candidates)


def _is_book(ref) -> bool:
    """图书补查范围：显式 M/G/Z 类型（不限语言）加中文图书/方志识别规则。"""
    doc_type = (getattr(ref, "doc_type", "") or "").upper()
    if doc_type in NON_BOOK_DOC_TYPES:
        return False
    if doc_type in BOOK_DOC_TYPES:
        return True
    return _is_chinese_book(ref)


def _is_chinese_book(ref) -> bool:
    """只把中文图书/方志交给豆瓣，避免给期刊、学位论文和英文书增加无效请求。

    无 GB/T 类型但原文含“卷N/刊本/刻本”等字样的按古籍处理；
    学位论文 [D]、报告 [R]、标准 [S] 等不是图书搜索的可靠对象。
    """
    raw = getattr(ref, "raw", "") or ""
    title = getattr(ref, "title", "") or ""
    if not _has_cjk(raw + title):
        return False
    doc_type = (getattr(ref, "doc_type", "") or "").upper()
    if doc_type in NON_BOOK_DOC_TYPES:
        return False
    if doc_type in BOOK_DOC_TYPES:
        return True
    # 无类型但《》出现在作者字段，通常是方志/古籍被解析错位；仍可按书名补查
    misplaced_book = any("《" in author for author in getattr(ref, "authors", []) or [])
    return not doc_type and bool(BOOK_TITLE_RE.search(raw)) and (
        bool(ANCIENT_BOOK_RE.search(raw)) or misplaced_book)


def _book_base_title(raw: str) -> str:
    """《浏阳市志·交通运输》检索整部《浏阳市志》；单书名直接使用。"""
    match = BOOK_TITLE_RE.search(raw or "")
    if not match:
        return ""
    return re.split(r"[·•・]", match.group(1), maxsplit=1)[0].strip()


def _book_query_ref(ref):
    """构造只用于图书检索的题名视图，不修改解析器返回的 Reference。

    部分古籍的书名在《》中，而解析器把编者/年份放进了 title。
    """
    base_title = _book_base_title(getattr(ref, "raw", "") or "")
    parsed_title = getattr(ref, "title", "") or ""
    if not base_title or base_title in parsed_title:
        # 题名正常（即使带《》）：保留完整题名和作者，避免把“《X》研究”截成“X”
        return ref
    return ref.model_copy(update={"title": base_title, "authors": []})


def _is_ancient_book(ref) -> bool:
    """无 GB/T 类型且带卷次/刊本标记的古籍、方志。

    现代 [M] 专著的书名也可能含“民国”等词，不能据此跳过作者/年份保护。
    """
    if (getattr(ref, "doc_type", "") or "").upper():
        return False
    return bool(ANCIENT_BOOK_RE.search(getattr(ref, "raw", "") or ""))


def _score_book(ref, record: dict[str, Any]) -> float:
    """图书只确认“同一部书”，不确认具体版本：题名必须高度一致。

    现代图书还要求作者或年份至少一项吻合，防止同名书误确认；
    古籍的作者/年份常被解析错位，仅凭准确书名确认，但调用方必须提示核对版本与卷次。
    """
    title = max((_title_similarity(ref.title, t) for t in _titles(record)), default=0.0)
    if title < 0.9:
        return round(0.6 * title, 3)
    if _is_ancient_book(ref):
        # 古籍/方志常只有书名可比较；“长沙府志”和“长沙县志”不能靠 0.9 相似度放过
        return 1.0 if title >= 0.999 else round(0.6 * title, 3)
    author_match = bool(ref.authors) and _same_surname(ref.authors[0], _record_authors(record))
    year_match = bool(ref.year and _record_years(record) and _year_matches(ref.year, record))
    if author_match or year_match:
        return round(0.9 + 0.1 * title, 3)
    # 题名完全相同但作者、年份都对不上：可能是同名不同书，最多作为弱候选
    return round(0.75 * title, 3)


def _lookup_doi(http, doi: str) -> Optional[dict[str, Any]]:
    def fetch():
        url = f"{CROSSREF_WORKS}/{quote(doi, safe='/')}"
        resp = _get(http, url)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json()["message"]
    return _cached_fetch(f"crossref:doi:{doi.lower()}", fetch)


def _doi_registered(http, doi: str) -> bool:
    """问 doi.org：这个 DOI 是否存在（任何注册机构登记的都算）。responseCode 1 表示存在，100 表示不存在。"""
    def fetch():
        resp = _get(http, f"{DOI_HANDLES}/{quote(doi, safe='/')}")
        if resp.status_code == 404:
            return False
        resp.raise_for_status()
        return resp.json().get("responseCode") == 1
    return bool(_cached_fetch(f"doi-handles:{doi.lower()}", fetch))


def _cross_language_match(ref, record: dict[str, Any]) -> bool:
    """中文文献对应的 Crossref 记录只有英文题名时：年份一致，且起始页或卷期一致，就认为是同一篇。"""
    if not _has_cjk(ref.title) or any(_has_cjk(t) for t in _titles(record)):
        return False
    if not ref.year or not _year_matches(ref.year, record):
        return False
    rec_page = _first_int(str(record.get("page") or ""))
    if ref.pages and rec_page is not None and _first_int(ref.pages) == rec_page:
        return True
    return bool(ref.volume and ref.volume == str(record.get("volume") or "")
                and ref.issue and ref.issue == str(record.get("issue") or ""))


def _search(http, ref) -> list[tuple[float, dict[str, Any]]]:
    author = author_surname(ref.authors[0]) if ref.authors else ""
    query = " ".join(part for part in (ref.title, author, ref.year) if part)

    def fetch():
        # rows 至少 10：热门论文的题名检索前几条常被 Commentaries / Faculty Opinions 推荐记录占满，
        # 原文可能排在第 6–10 条（如 Louveau 2015 Nature，前 7 条都是评论或推荐）。
        resp = _get(http, CROSSREF_WORKS, params={"query.bibliographic": query, "rows": 10})
        resp.raise_for_status()
        return resp.json().get("message", {}).get("items", [])

    # 缓存键带 v2：旧缓存只存了 rows=5 的检索结果，缺原文候选
    items = _cached_fetch(f"crossref:search:v2:{query}", fetch)
    scored = [(_score(ref, item), _version_fit(ref, item), item)
              for item in items if isinstance(item, dict)]
    # 同一题名常有会议版/期刊版：分数相同时，优先来源、页码、年份对得上的版本
    scored.sort(key=lambda triple: (triple[0], triple[1]), reverse=True)
    return [(score, item) for score, _, item in scored]


def _merge_candidates(ref, *groups: list[tuple[float, dict[str, Any]]]) -> list[tuple[float, dict[str, Any]]]:
    """合并多个来源的候选：同一 DOI 只保留分数最高的一条，再按分数和版本匹配度排序。"""
    best: dict[str, tuple[float, dict[str, Any]]] = {}
    for group in groups:
        for score, record in group:
            key = (str(record.get("DOI") or "").lower()
                   or "_title:" + _normalize(_title(record)))
            if key not in best or score > best[key][0]:
                best[key] = (score, record)
    merged = list(best.values())
    merged.sort(key=lambda pair: (pair[0], _version_fit(ref, pair[1])), reverse=True)
    return merged


def _version_fit(ref, record: dict[str, Any]) -> int:
    """来源、页码、年份各对上一项得 1 分，用于同分候选的版本选择。"""
    fit = 0
    rec_venue = _container_title(record)
    if ref.venue and rec_venue and _has_cjk(ref.venue) == _has_cjk(rec_venue):
        if SequenceMatcher(None, _normalize(ref.venue), _normalize(rec_venue)).ratio() >= 0.6:
            fit += 1
    if ref.pages and _first_int(ref.pages) is not None and _first_int(ref.pages) == _first_int(str(record.get("page") or "")):
        fit += 1
    if ref.year and ref.year == _year(record):
        fit += 1
    elif ref.year and _record_years(record) and _year_matches(ref.year, record):
        fit += 1
    return fit


def _container_title(record: dict[str, Any]) -> str:
    titles = record.get("container-title") or [""]
    return str(titles[0]) if titles else ""


def _title_match_score(cited: str, candidate: str) -> float:
    score = _title_similarity(cited, candidate)
    a, b = _normalize(cited), _normalize(candidate)
    shorter, longer = sorted((a, b), key=len)
    # Crossref 有些记录只保留主标题，漏了副标题（Mindfulness Revisited vs
    # Mindfulness revisited: A Buddhist-based conceptualization）；较长标题以较短标题开头视为同一题名
    if len(shorter) >= 12 and longer.startswith(shorter):
        return max(score, 1.0)
    return score


def _score(ref, record: dict[str, Any]) -> float:
    title = max((_title_match_score(ref.title, t) for t in _titles(record)), default=0.0)
    if record.get("_metadata_available") is False:
        # 网页/Google Scholar 结果只用来证明“存在”，作者等字段经常缺失：
        # 题名高度一致即可，不因为解析不到作者而漏掉真实文献
        year = 1.0 if ref.year and _year(record) and ref.year == _year(record) else 0.0
        return round(0.9 * title + 0.1 * year, 3)
    author = 0.0
    if ref.authors:
        author = 1.0 if _same_surname(ref.authors[0], _record_authors(record)) else 0.0
    years = _record_years(record)
    year = 0.0
    if ref.year and years:
        year = 1.0 if _year_matches(ref.year, record) else 0.0
        gap = _min_year_gap(ref.year, years)
        if gap is not None and gap > 3 and author > 0:
            # 题名、作者都对但年份差很多，多半是 Crossref 的同题重复/污染记录；
            # 压低分数避免仅靠题名+作者就把它当成已核实记录（作者也对不上时仍保留原分数，交给来源/人工裁决）。
            return round(max(0.0, 0.6 * title + 0.25 * author - 0.35), 3)
    return round(0.6 * title + 0.25 * author + 0.15 * year, 3)


def _title_similarity(a: str, b: str) -> float:
    a, b = _normalize(a), _normalize(b)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


SAME_WORK_MIN_TITLE = 8


def _same_work(ref, record: dict[str, Any]) -> bool:
    """DOI 记录是否只是同一篇文献的另一种题名写法：副标题、英文译名、主标题截断。

    DOI 记录的题名常把中文副标题和英文译名放在同一个字段里，整串相似度被稀释到 0.2 左右；
    如果“较短题名是较长题名的开头 + 第一作者相同 + 年份相差不超过 2 年”，视为同一篇，
    不再报 DOI 张冠李戴。作者信息缺失时不启用保护（宁可漏报，不放过真正的串号）。
    """
    cited = _normalize(getattr(ref, "title", "") or "")
    titles = [_normalize(title) for title in _titles(record)]
    if len(cited) < SAME_WORK_MIN_TITLE or not titles:
        return False
    ref_authors = [author for author in (getattr(ref, "authors", None) or []) if author]
    record_authors = _record_authors(record)
    if not ref_authors or not record_authors:
        return False
    if not _same_surname(ref_authors[0], record_authors):
        return False
    ref_year, record_year = getattr(ref, "year", "") or "", _year(record)
    if ref_year and _record_years(record):
        gap = _min_year_gap(ref_year, _record_years(record))
        try:
            # 数据库登记的 online-first / 收录年份常比正式卷期年份晚 1–2 年
            # （如 Lutz 2006 被 Crossref 记为 2008），留 2 年余量；
            # 题名开头已一致且有第一作者保护，不会放过指向无关文献的 DOI
            if gap is not None and gap > 2:
                return False
        except (TypeError, ValueError):
            pass
    for title in titles:
        if len(title) < SAME_WORK_MIN_TITLE:
            continue
        shorter, longer = sorted((cited, title), key=len)
        if longer.startswith(shorter):
            return True
    return False


# 部分期刊/外部库把变音字母登记成不同编码（ød、Tın、Łukasz 等），NFKD 不会拆开这些字符
_SPECIAL_FOLD = str.maketrans({
    "ø": "o", "Ø": "o", "ı": "i", "İ": "i", "ł": "l", "Ł": "l",
    "đ": "d", "Đ": "d", "ð": "d", "Ð": "d", "þ": "th", "Þ": "Th",
    "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ß": "ss",
})


def _normalize(text: str) -> str:
    value = re.sub(r"</?[A-Za-z][^>]{0,120}>", " ", text or "")
    value = html.unescape(value).translate(_SPECIAL_FOLD).lower().replace("β", "beta").replace("α", "alpha").replace("γ", "gamma")
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", value)


def _surname(name: str) -> str:
    """作者姓氏（兼容 “K. He”“HE K”“He, K.”“张三” 等写法），见 parser.author_surname。"""
    return author_surname(name)


def _fold(text: str) -> str:
    """小写、去掉变音符号，把连字符/标点归一成空格（用于姓名比较）。"""
    value = (text or "").translate(_SPECIAL_FOLD).lower()
    value = re.sub(r"[\u00a8\u00b4\u00b8\u02c6\u02dc]", "", value)
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", value).strip()


def _surname_tokens(name: str) -> list[str]:
    # 入参可能已经是提取出的姓氏（如 “HE”“Xu”），也可能是“Abdul Manan, H.”这样的整段作者名；
    # 不能再走 author_surname，否则两字母全大写姓氏会被当成名缩写清空。
    text = (name or "").strip()
    if "," in text:
        text = text.split(",", 1)[0]
    tokens = _fold(text).split()
    meaningful = [t for t in tokens if t not in SURNAME_PARTICLES]
    return meaningful or tokens


def _surnames_equivalent(cited: str, recorded: str) -> bool:
    """兼容复姓、姓氏前缀、变音符和 “Abdul Manan” vs “Manan” 这类记录差异。"""
    a_tokens, b_tokens = _surname_tokens(cited), _surname_tokens(recorded)
    if not a_tokens or not b_tokens:
        return False
    if a_tokens == b_tokens:
        return True
    if _mojibake_equivalent(cited, recorded):
        return True
    if all(re.search(r"[\u4e00-\u9fff]", t) for t in (a_tokens[0], b_tokens[0])):
        return a_tokens[0].startswith(b_tokens[0]) or b_tokens[0].startswith(a_tokens[0])
    shorter, longer = sorted((a_tokens, b_tokens), key=len)
    # “Abdul Manan” vs “Manan”、“Sutirta Yasa” vs “Yasa”：记录只保留最后一段姓
    if len(shorter) == 1 and len(longer) <= 3 and longer[-1] == shorter[-1]:
        return True
    # 外部记录把名字当姓氏（“Lu’mu” vs 文中 “Lu’mu Cahyadi”）：文中多出的尾段是名字/中间名
    if len(shorter) >= 2 and len(longer) <= len(shorter) + 2 and longer[:len(shorter)] == shorter:
        return True
    # “Sousa Vde” vs “Sousa”：姓氏后粘了名字缩写残片（Vde、Jr 等短后缀）
    return bool(len(shorter) == 1 and len(longer) == 2 and longer[0] == shorter[0]
                and 1 <= len(longer[1]) <= 3)


def _mojibake_equivalent(a: str, b: str) -> bool:
    """外部记录偶发把带变音字母登记成 “??”（Nore??a）；把问号当单字符通配比较。"""
    if not any(ch in (a or "") + (b or "") for ch in "?\ufffd"):
        return False
    def canon(value: str) -> str:
        text = (value or "").strip().lower().split(",", 1)[0]
        text = unicodedata.normalize("NFKD", text)
        text = "".join(ch for ch in text if not unicodedata.combining(ch))
        text = re.sub(r"[\u00a8\u00b4\u00b8\u02c6\u02dc]", "", text)
        text = re.sub(r"\?+|\ufffd+", ".", text)
        return re.sub(r"\s+", "", text)
    x, y = canon(a), canon(b)
    if x == y:
        return True
    # 两边长度差不超过 1 时，用通配模式互相匹配
    try:
        if "." in x and re.fullmatch(x, y):
            return True
        if "." in y and re.fullmatch(y, x):
            return True
    except re.error:
        return False
    return False


def _same_surname(cited: str, record_authors: list[str]) -> bool:
    surname = _surname(cited)
    if not surname or (_has_cjk(surname) and not any(_has_cjk(a) for a in record_authors)):
        return False   # 中文姓名与拼音记录无法可靠比较
    for author in record_authors:
        if _surnames_equivalent(surname, author):
            return True
        if _has_cjk(author) and surname.startswith(author):      # 记录只登记了姓 “张”，文中写全名 “张三”
            return True
    return False


def _has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def _first_int(text: str) -> Optional[int]:
    m = re.search(r"\d+", text or "")
    return int(m.group(0)) if m else None


def _record_authors(record: dict[str, Any]) -> list[str]:
    authors = record.get("author") or []
    personal, organizations = [], []
    for author in authors:
        if isinstance(author, dict):
            # 机构作者只有 name，没有 family；但个人作者记录里偶尔混入院系名条目，
            # 只有整条记录没有个人作者时才采用 name，避免把院系当成第一作者
            if author.get("family"):
                personal.append(str(author["family"]))
            elif author.get("name"):
                organizations.append(str(author["name"]))
        elif isinstance(author, str) and author.strip():
            personal.append(author.strip())
    return personal or organizations


def _title(record: dict[str, Any]) -> str:
    titles = record.get("title") or [""]
    return str(titles[0]) if titles else ""


def _titles(record: dict[str, Any]) -> list[str]:
    """记录中的所有题名：Crossref 的中文期刊记录可能同时有中英文题名，或把原文题名放在 original-title。"""
    out: list[str] = []
    for key in ("title", "original-title", "short-title"):
        out += [str(t) for t in (record.get(key) or []) if t]
    return out or [""]


DATE_FIELDS = ("issued", "published-print", "published-online", "published", "posted")


def _record_years(record: dict[str, Any]) -> list[str]:
    """记录里所有可能的出版年份：在线首发年、正式卷期年、issued 年都算。"""
    years: list[str] = []
    for key in DATE_FIELDS:
        parts = (record.get(key) or {}).get("date-parts") or []
        if not parts or not parts[0]:
            continue
        value = parts[0][0]
        if value not in (None, ""):
            text = str(value)
            if text not in years:
                years.append(text)
    return years


def _base_year(value: str) -> str:
    return re.sub(r"[a-z]$", "", str(value or "").strip(), flags=re.I)


def _year_matches(ref_year: str, record: dict[str, Any]) -> bool:
    y = _base_year(ref_year)
    return bool(y) and any(_base_year(item) == y for item in _record_years(record))


def _min_year_gap(ref_year: str, years: list[str]) -> int | None:
    try:
        cited = int(_base_year(ref_year))
    except ValueError:
        return None
    gaps = []
    for item in years:
        try:
            gaps.append(abs(cited - int(_base_year(item))))
        except ValueError:
            continue
    return min(gaps) if gaps else None


def _year(record: dict[str, Any]) -> str:
    years = _record_years(record)
    return years[0] if years else ""
