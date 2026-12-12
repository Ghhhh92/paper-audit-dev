"""补充文献源（DataCite、OpenAlex 等）的核验测试。"""

from __future__ import annotations

from urllib.parse import unquote

import httpx
import pytest

from paper_audit import config
from paper_audit.checks import Services, _crossref
from paper_audit.checks.base import CheckContext
from paper_audit.models import Location, PaperDoc, Reference
from paper_audit.sources.base import Cache, HttpClient


def _reference(doi: str = "", title: str = "A Test Paper for Multi Source Verification",
               arxiv_id: str = "") -> Reference:
    return Reference(label="1", raw=title, doi=doi, arxiv_id=arxiv_id, title=title, authors=["Zhang, San"],
                     year="2024", venue="Journal of Simulated Studies",
                     location=Location(page=1, bboxes=[(0, 0, 10, 10)]))


def test_datacite_fallback_when_crossref_has_no_record():
    """Crossref 没有 DOI 记录时，用 DataCite 的元数据完成核验，不再只标“DOI 有效”。"""
    doi = "10.48550/arxiv.2401.00001"
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.host == "api.crossref.org":
            return httpx.Response(404)
        if request.url.host == "api.datacite.org":
            assert unquote(request.url.path).endswith(doi)
            return httpx.Response(200, json={"data": {"attributes": {
                "creators": [{"familyName": "Zhang", "givenName": "San"}],
                "titles": [{"title": "A Test Paper for Multi Source Verification"}],
                "publicationYear": 2024,
                "container": {"title": "arXiv"},
                "types": {"resourceTypeGeneral": "Preprint"},
            }}})
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    result = _crossref.resolve(http, _reference(doi=doi))

    assert result.status == "verified"
    assert result.record and result.record["title"] == ["A Test Paper for Multi Source Verification"]
    assert {request.url.host for request in requests} == {"api.crossref.org", "api.datacite.org"}


def test_extra_source_search_when_crossref_has_no_match(monkeypatch):
    """Crossref 题名检索只有不相关结果时，可从 OpenAlex 的候选里找到同一篇。"""
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"openalex"})
    monkeypatch.setattr(config, "OPENALEX_API_KEY", "test-key")
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        if request.url.host == "api.crossref.org":
            item = {"DOI": "10.1000/unrelated", "title": ["Microwave imaging of soil moisture"],
                    "author": [{"family": "Kim"}], "issued": {"date-parts": [[2019]]}}
            return httpx.Response(200, json={"message": {"items": [item]}})
        if request.url.host == "api.openalex.org":
            return httpx.Response(200, json={"results": [{
                "id": "https://openalex.org/W123",
                "title": "A Test Paper for Multi Source Verification",
                "publication_year": 2024,
                "authorships": [{"author": {"display_name": "San Zhang"}}],
                "primary_location": {"source": {"display_name": "Journal of Simulated Studies"}},
                "biblio": {"volume": "8", "issue": "2", "first_page": "101", "last_page": "110"},
                "doi": "https://doi.org/10.5555/sim.2024.1",
                "type": "article",
            }]})
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    result = _crossref.resolve(http, _reference())

    assert result.status == "verified"
    assert result.record and result.record["_source"] == "openalex"
    assert "api.openalex.org" in hosts


def test_serpapi_google_scholar_finds_chinese_reference(monkeypatch):
    """配置 SerpAPI 时，用 Google Scholar 证明中文文献存在；作者缺失也不影响“存在”判断。"""
    monkeypatch.setattr(config, "EXTRA_SOURCES", set())
    monkeypatch.setattr(config, "SERPAPI_KEY", "test-key")
    title = "地名变迁与地方治理——以长江流域撤县设市为例"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": {"items": []}})
        if request.url.host == "serpapi.com":
            return httpx.Response(200, json={"organic_results": [{
                "title": title,
                "link": "https://kns.cnki.net/kcms2/article/abstract?v=test",
                "publication_info": {"summary": "张三 - 地理学报, 2024"},
            }]})
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    ref = _reference(title=title)
    ref.doi, ref.authors, ref.year, ref.venue = "", ["张三"], "2024", "地理学报"
    result = _crossref.resolve(http, ref)

    assert result.status == "verified"
    assert result.record and result.record["_source"] == "google_scholar"
    assert result.record["_metadata_available"] is False
    from paper_audit.checks.citation_metadata import CitationMetadataCheck
    assert CitationMetadataCheck()._compare(ref, result.record) == []


def _book_reference(title: str = "中国地方行政制度史", author: str = "周振鹤", year: str = "2005",
                    raw: str = "", doc_type: str = "M") -> Reference:
    return Reference(label="8", raw=raw or f"[8]{author}. {title}[M]. 上海: 上海人民出版社, {year}.",
                     title=title, authors=[author], year=year, doc_type=doc_type,
                     location=Location(page=1, bboxes=[(0, 0, 10, 10)]))


def _douban_html(items: list[dict]) -> str:
    import json
    return "<html><script>window.__DATA__ = " + json.dumps({"items": items}, ensure_ascii=False) + ";</script></html>"


def test_douban_finds_chinese_book_with_matching_year(monkeypatch):
    """中文专著可用豆瓣确认书目存在，但只作存在性证据，不进入版本字段比对。"""
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"douban"})
    title = "中国地方行政制度史"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "book.douban.com":
            assert request.url.params["search_text"].startswith(title)
            return httpx.Response(200, text=_douban_html([{
                "id": 26434753, "title": title,
                "abstract": "周振鹤 / 上海人民出版社 / 2005-08-01 / 58.00",
                "url": "https://book.douban.com/subject/26434753/",
            }]))
        raise AssertionError(f"图书已命中后不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    ref = _book_reference()
    result = _crossref.resolve(http, ref)

    assert result.status == "verified"
    assert result.record and result.record["_source"] == "douban_books"
    assert result.record["_metadata_available"] is False
    from paper_audit.checks.citation_metadata import CitationMetadataCheck
    assert CitationMetadataCheck()._compare(ref, result.record) == []


def test_reference_check_reports_douban_book_record(monkeypatch):
    """端到端：豆瓣命中后不再把中文专著标成“无法自动核验”，并明确版本限制。"""
    from paper_audit.checks.reference_existence import ReferenceExistenceCheck

    monkeypatch.setattr(config, "EXTRA_SOURCES", {"douban"})
    title = "中国地方行政制度史"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "book.douban.com":
            return httpx.Response(200, text=_douban_html([{
                "id": 26434753, "title": title, "abstract": "周振鹤 / 上海人民出版社 / 2005-08-01",
                "url": "https://book.douban.com/subject/26434753/",
            }]))
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    ref = _book_reference()
    doc = PaperDoc(filename="demo.pdf", page_count=1, references=[ref])
    outcome = ReferenceExistenceCheck().run(CheckContext(doc=doc, services=Services(http=http)))

    assert len(outcome.findings) == 1
    finding = outcome.findings[0]
    assert finding.reason_code == "book_record_found"
    assert finding.status.value == "advisory" and finding.location is not None
    assert "具体版本" in finding.message
    assert finding.evidence[0].url == "https://book.douban.com/subject/26434753/"


def test_douban_same_title_without_author_or_year_is_not_verified(monkeypatch):
    """同名但作者、年份都对不上可能是另一本书，不能仅凭书名自动确认。"""
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"douban"})
    title = "明清驿传制度研究"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "book.douban.com":
            return httpx.Response(200, text=_douban_html([{
                "id": 1, "title": title, "abstract": "另一位作者 / 另一出版社 / 2020-1",
                "url": "https://book.douban.com/subject/1/",
            }]))
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": {"items": []}})
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    result = _crossref.resolve(http, _book_reference(title=title, author="张旭", year="2019"))

    assert result.status != "verified"


def test_douban_unparseable_page_degrades_to_crossref_without_error(monkeypatch):
    """验证码或改版页面不是“没有这本书”：降级到原流程，不让整篇审查失败。"""
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"douban"})

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "book.douban.com":
            return httpx.Response(200, text="<html>captcha</html>")
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": {"items": []}})
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    result = _crossref.resolve(http, _book_reference())

    assert result.status == "not_found"


def test_ancient_book_uses_title_from_book_marks(monkeypatch):
    """古籍字段错位时按《》中的书名检索；卷篇名不作为整本书名。"""
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"douban"})
    raw = "[21]《浏阳市志·交通运输》. 浏阳市地方志编纂委员会, 2010."
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "book.douban.com":
            seen.append(request.url.params["search_text"])
            return httpx.Response(200, text=_douban_html([{
                "id": 2, "title": "浏阳市志", "abstract": "方志出版社 / 2010",
                "url": "https://book.douban.com/subject/2/",
            }]))
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    ref = _book_reference(title="浏阳市地方志编纂委员会, 2010", author="《浏阳市志·交通运输》",
                          year="2010", raw=raw, doc_type="")
    result = _crossref.resolve(http, ref)

    assert seen and seen[0].startswith("浏阳市志") and "交通运输" not in seen[0]
    assert result.status == "verified"


def test_ancient_book_requires_exact_main_title(monkeypatch):
    """《长沙府志》不能因高度相似而匹配到《长沙县志》。"""
    from paper_audit.checks._crossref import _score_book

    raw = "[1]乾隆《长沙府志》卷22《驿传》. 吕肃高修, 张雄图纂, 1747."
    ref = _book_reference(title="长沙府志", author="", year="", raw=raw, doc_type="")
    wrong = {"title": ["长沙县志"], "_metadata_available": False}
    right = {"title": ["长沙府志"], "_metadata_available": False}

    assert _score_book(ref, wrong) < 0.85
    assert _score_book(ref, right) >= 0.85


def test_journal_and_thesis_do_not_query_douban(monkeypatch):
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"douban"})
    assert not _crossref._is_chinese_book(_book_reference(doc_type="J"))
    assert not _crossref._is_chinese_book(_book_reference(doc_type="D"))


def test_arxiv_id_is_checked_before_title_search():
    """有 arXiv 编号时按编号核验，不再用题名检索，避免匹配到年份不对的版本。"""
    atom = """<feed xmlns="http://www.w3.org/2005/Atom">
      <entry><id>http://arxiv.org/abs/1706.03762v5</id><published>2017-06-12T17:57:34Z</published>
      <title>Attention Is All You Need</title>
      <author><name>Ashish Vaswani</name></author></entry></feed>"""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "export.arxiv.org":
            return httpx.Response(200, text=atom)
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    ref = Reference(label="2", raw="arXiv:1706.03762", arxiv_id="1706.03762",
                    title="Attention is all you need", authors=["A. Vaswani"], year="2017",
                    location=Location(page=1, bboxes=[(0, 0, 10, 10)]))
    result = _crossref.resolve(http, ref)

    assert result.status == "verified"
    assert result.record and result.record["issued"]["date-parts"] == [["2017"]]


def test_source_cache_persists_across_http_clients(tmp_path):
    """外部接口响应写入 SQLite：新的 httpx 客户端也能命中，避免重跑时重复请求。"""
    path = tmp_path / "sources.sqlite"
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"ok": True})

    client = HttpClient(httpx.Client(transport=httpx.MockTransport(handler)),
                        rates={"example.com": 1000}, cache=Cache(path))
    assert client.get("https://example.com/api", cache_key="k") == {"ok": True}
    assert client.get("https://example.com/api", cache_key="k") == {"ok": True}
    assert len(calls) == 1

    client2 = HttpClient(httpx.Client(transport=httpx.MockTransport(handler)),
                         rates={"example.com": 1000}, cache=Cache(path))
    assert client2.get("https://example.com/api", cache_key="k") == {"ok": True}
    assert len(calls) == 1


def test_source_cache_caches_404_and_expires(tmp_path):
    path = tmp_path / "sources.sqlite"
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(404)

    client = HttpClient(httpx.Client(transport=httpx.MockTransport(handler)),
                        rates={"example.com": 1000}, cache=Cache(path))
    assert client.get("https://example.com/missing", cache_key="missing") is None
    assert client.get("https://example.com/missing", cache_key="missing") is None
    assert len(calls) == 1

    expired = Cache(path, max_age_days=0)
    expired.set("k", {"x": 1})
    assert expired.get("k") is None


def test_extra_sources_are_off_by_default(monkeypatch):
    """未配置 PA_EXTRA_SOURCES 时只查 Crossref，不访问其他来源。"""
    monkeypatch.setattr(config, "EXTRA_SOURCES", set())
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": {"items": []}})
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    result = _crossref.resolve(http, _reference())

    assert result.status == "not_found"
    assert set(hosts) == {"api.crossref.org"}
