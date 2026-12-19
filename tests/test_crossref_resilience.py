"""Crossref 限流（429）与查询缓存。

覆盖：
    1. 连续 4 次 429 后第 5 次成功（重试次数从 3 次提到 4 次）
    2. Retry-After 等待时间被遵守
    3. 同一 http 客户端收到 429 后，其他线程/后续请求共享冷却时间
    4. Crossref 的 DOI 查询与题名检索结果写入 SQLite 缓存，换一个客户端再次审查不再重复请求
"""

from __future__ import annotations

from urllib.parse import unquote

import httpx
import pytest

from paper_audit import config
from paper_audit.checks import _crossref
from paper_audit.models import Location, Reference
from paper_audit.sources import resolver
from tests.fake_crossref import RECORDS, FakeCrossref, fake_http

LOC = Location(page=1, bboxes=[(0, 0, 100, 10)])
DOI_REF = dict(label="1", raw="", authors=["HE K"], title="Deep Residual Learning for Image Recognition",
               venue="CVPR", year="2016", location=LOC, doi="10.1109/CVPR.2016.90")
SEARCH_REF = dict(label="2", raw="", authors=["HE K"], title="Deep Residual Learning for Image Recognition",
                  venue="CVPR", year="2016", location=LOC)


class _FlakyFirst:
    """前 fail_times 次请求都返回 429，之后交给 FakeCrossref。"""

    def __init__(self, fail_times: int, retry_after: str = "0"):
        self.fail_times = fail_times
        self.retry_after = retry_after
        self.attempts = 0
        self.fake = FakeCrossref()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.attempts += 1
        if self.attempts <= self.fail_times:
            return httpx.Response(429, headers={"Retry-After": self.retry_after})
        return self.fake(request)


def test_retry_succeeds_after_four_429s(monkeypatch):
    monkeypatch.setattr(_crossref.time, "sleep", lambda seconds: None)
    flaky = _FlakyFirst(fail_times=4)
    http = httpx.Client(transport=httpx.MockTransport(flaky))
    result = _crossref.resolve(http, Reference(**DOI_REF))
    assert result.status == "verified"
    assert flaky.attempts == 5


def test_retry_after_is_respected(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(_crossref.time, "sleep", lambda seconds: sleeps.append(seconds))
    http = httpx.Client(transport=httpx.MockTransport(_FlakyFirst(fail_times=1, retry_after="7")))
    assert _crossref.resolve(http, Reference(**DOI_REF)).status == "verified"
    assert sleeps and sleeps[0] == 7.0


def test_rate_limit_cools_down_same_client(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(_crossref.time, "sleep", lambda seconds: sleeps.append(seconds))

    class FakeHttp:
        pass

    http = FakeHttp()
    _crossref._note_rate_limit(http, 5.0)
    _crossref._wait_cooldown(http)
    assert sleeps and 0 < sleeps[0] <= 5.0
    # 另一个客户端不受影响
    sleeps.clear()
    _crossref._wait_cooldown(FakeHttp())
    assert sleeps == []


def test_title_search_reads_beyond_first_five_results():
    """热门论文前几条常是 Commentary/Faculty Opinions，原文排在第 6–10 条时也要能找到。"""
    decoys = [{"title": [f"Commentary: Deep Residual Learning {i}"], "DOI": f"10.1000/junk.{i}"}
              for i in range(8)]
    real = {"title": ["Deep Residual Learning for Image Recognition"], "DOI": "10.1109/CVPR.2016.90",
            "author": [{"family": "He"}], "issued": {"date-parts": [[2016]]}}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org" and request.url.path == "/works":
            assert request.url.params.get("rows") == "10"
            return httpx.Response(200, json={"message": {"items": decoys + [real]}})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    result = _crossref.resolve(http, Reference(**SEARCH_REF))
    assert result.status == "verified"
    assert result.record and result.record.get("DOI") == "10.1109/CVPR.2016.90"


def test_transient_network_error_is_retried(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(_crossref.time, "sleep", lambda seconds: sleeps.append(seconds))

    class _FailThenOk:
        def __init__(self):
            self.attempts = 0
            self.fake = FakeCrossref()

        def __call__(self, request: httpx.Request) -> httpx.Response:
            self.attempts += 1
            if self.attempts == 1:
                raise httpx.ConnectError("connection reset", request=request)
            return self.fake(request)

    flaky = _FailThenOk()
    http = httpx.Client(transport=httpx.MockTransport(flaky))
    result = _crossref.resolve(http, Reference(**DOI_REF))
    assert result.status == "verified"
    assert flaky.attempts >= 2
    assert sleeps and sleeps[0] == 1.0


def test_crossref_results_cached_across_clients(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SOURCE_CACHE", True)
    monkeypatch.setattr(config, "SOURCE_CACHE_PATH", tmp_path / "sources.sqlite")
    monkeypatch.setattr(config, "SOURCE_CACHE_DAYS", 30.0)
    monkeypatch.setattr(resolver, "_CACHE", None)

    ref = Reference(**SEARCH_REF)
    http1, fake1 = fake_http()
    first = _crossref.resolve(http1, ref)
    assert first.status == "verified"
    assert len(fake1.requests) >= 1

    http2, fake2 = fake_http()
    second = _crossref.resolve(http2, ref)
    assert second.status == "verified"
    assert fake2.requests == []          # 第二次完全命中持久缓存

    # DOI 查询也会缓存：换客户端查同一个 DOI 不再发请求
    http3, fake3 = fake_http()
    assert _crossref.resolve(http3, Reference(**DOI_REF)).status == "verified"
    assert fake3.requests
    http4, fake4 = fake_http()
    assert _crossref.resolve(http4, Reference(**DOI_REF)).status == "verified"
    assert fake4.requests == []
    monkeypatch.setattr(resolver, "_CACHE", None)