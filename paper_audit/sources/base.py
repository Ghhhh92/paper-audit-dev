"""外部文献源的公共部分：统一的文献记录格式、HTTP 适配、限速。

外部请求仍然使用调用方的 httpx.Client（即 ctx.services.http），这里只做协议适配，
不新建 HTTP 客户端。这样测试里的模拟接口、限速和“同一次审查只查一次”的缓存都照常生效。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import urlparse

import httpx


@dataclass
class BibRecord:
    """外部来源返回的一条文献记录，各来源都转换成这个格式。"""

    source: str
    record_id: Optional[str] = None
    url: Optional[str] = None
    title: Optional[str] = None
    authors: list[str] = field(default_factory=list)   # “Surname Initials” 或全名
    year: Optional[str] = None
    other_years: list[str] = field(default_factory=list)  # 在线发表年、印刷年等其他年份
    venue: Optional[str] = None
    venue_short: Optional[str] = None
    volume: Optional[str] = None
    issue: Optional[str] = None
    pages: Optional[str] = None
    doi: Optional[str] = None
    arxiv_id: Optional[str] = None
    type: Optional[str] = None
    retracted: bool = False
    retraction_note: Optional[str] = None
    metadata_available: bool = True       # 只确认存在、没有元数据时为 False（如部分国内 DOI）


class SourceError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# 限速
# ---------------------------------------------------------------------------

class RateLimiter:
    """简单的线程安全限速器：保证两次请求间隔不小于 1/rate 秒。"""

    def __init__(self, rate_per_sec: float):
        self.interval = 1.0 / rate_per_sec if rate_per_sec > 0 else 0.0
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        if not self.interval:
            return
        with self._lock:
            now = time.monotonic()
            delay = self._next - now
            self._next = max(now, self._next) + self.interval
        if delay > 0:
            time.sleep(delay)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_RETRIES = 2


class HttpClient:
    """包装调用方的 httpx.Client：统一 404、限速与重试，按 URL 做本次审查内的缓存。"""

    def __init__(self, client: httpx.Client, rates: Optional[dict[str, float]] = None,
                 cache: Optional[dict[str, Any]] = None):
        self.client = client
        self.rates = rates or {}
        self.cache = cache if cache is not None else {}
        self._limiters: dict[str, RateLimiter] = {}
        self._lock = threading.Lock()

    def _limiter(self, host: str) -> RateLimiter:
        with self._lock:
            if host not in self._limiters:
                self._limiters[host] = RateLimiter(self.rates.get(host, 3.0))
            return self._limiters[host]

    def get(self, url: str, *, params: Optional[dict] = None, headers: Optional[dict] = None,
            cache_key: Optional[str] = None, as_json: bool = True) -> Optional[Any]:
        """GET 请求。404 返回 None；网络错误重试后抛出 SourceError。"""
        if cache_key and cache_key in self.cache:
            return self.cache[cache_key]
        host = urlparse(url).netloc
        last_exc: Optional[Exception] = None
        for attempt in range(MAX_RETRIES + 1):
            if attempt:
                time.sleep(min(8.0, 1.5 * (2 ** (attempt - 1))))
            self._limiter(host).wait()
            try:
                resp = self.client.get(url, params=params, headers=headers)
            except httpx.HTTPError as exc:          # 网络错误：重试
                last_exc = exc
                continue
            if resp.status_code == 404:
                if cache_key:
                    self.cache[cache_key] = None
                return None
            if resp.status_code in RETRY_STATUSES:
                last_exc = SourceError(f"{host} 返回 {resp.status_code}")
                continue
            if resp.status_code >= 400:             # 其他客户端错误（如未授权）：重试无意义
                raise SourceError(f"{host} 返回 {resp.status_code}")
            try:
                data = resp.json() if as_json else resp.text
            except ValueError as exc:
                raise SourceError(f"{host} 返回内容无法解析：{exc}") from exc
            if cache_key:
                self.cache[cache_key] = data
            return data
        raise SourceError(f"请求失败：{url}（{last_exc}）")


# 不同来源的保守限速（次/秒）。Crossref 仍由 checks/_crossref.py 自己处理。
DEFAULT_RATES = {
    "api.datacite.org": 5.0,
    "doi.org": 5.0,
    "api.openalex.org": 5.0,
    "api.semanticscholar.org": 1.0,
    "export.arxiv.org": 0.34,     # arXiv 要求约 3 秒一次
    "dblp.org": 1.0,
}
