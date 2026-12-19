"""第十六轮：中文/英文文献的外部来源扩展测试。

覆盖 360 搜索网页兜底、博查 Web Search API、Google Books、Open Library，
以及来源启用/图书过滤规则。所有外部来源都只确认“文献存在”，不参与卷期页码比对。
"""

from __future__ import annotations

import json

import httpx

from paper_audit import config
from paper_audit.checks import CheckContext, Services, _crossref
from paper_audit.checks.reference_existence import ReferenceExistenceCheck
from paper_audit.models import Location, PaperDoc, Reference
from paper_audit.sources.base import HttpClient
from paper_audit.sources.providers import BochaWeb, SoWeb
from paper_audit.sources.resolver import enabled_source_names

LOC = Location(page=12)


def _journal_ref(title: str = "大学生人际信任变迁的横断历史研究", authors=None,
                 year: str = "2012", venue: str = "心理科学进展") -> Reference:
    authors = authors or ["辛自强", "周正"]
    return Reference(
        label="77",
        raw=f"{', '.join(authors)}. ({year}). {title}. {venue}, 20(3), 344–353.",
        title=title, authors=authors, year=year, venue=venue, doc_type="J", location=LOC)


def _book_ref_en() -> Reference:
    return Reference(
        label="9",
        raw="[9]Arthur, W. B. Technology and Growth[M]. Boston: Addison-Wesley, 1994.",
        title="Technology and Growth", authors=["Arthur, W. B."], year="1994", doc_type="M",
        location=LOC)


def _so_html(*results: tuple[str, str, str], mdurls: tuple[str, ...] | None = None) -> str:
    parts = []
    for index, (title, snippet, href) in enumerate(results):
        mdurl = mdurls[index] if mdurls and index < len(mdurls) else href
        parts.append(
            f'<li class="res-list"><h3 class="res-title "><a href="{href}" data-mdurl="{mdurl}">{title}</a></h3>'
            f'<p class="res-desc">{snippet}</p></li>')
    return "<html><body>" + "".join(parts) + "</body></html>"


def test_so_web_verifies_chinese_journal_from_title_and_venue(monkeypatch):
    """360 网页结果题名一致且出现作者/期刊时，只作为存在性证据，不参与卷期页码比对。"""
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"web_cn"})
    monkeypatch.setattr(config, "SERPAPI_KEY", "")
    title = "大学生人际信任变迁的横断历史研究"
    html = _so_html((title, "辛自强 周正 心理科学进展 2012 年第 3 期 344-353",
                     "https://www.so.com/link?url=abc"),
                    mdurls=("https://max.book118.com/html/2019/0123.shtm",))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": {"items": []}})
        if request.url.host == "www.so.com":
            assert request.url.params["q"] == f"{title} 辛自强"
            return httpx.Response(200, text=html)
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    result = _crossref.resolve(http, _journal_ref())

    assert result.status == "verified"
    assert result.record and result.record["_source"] == "web_cn"
    assert result.record["_metadata_available"] is False
    assert result.record["URL"] == "https://max.book118.com/html/2019/0123.shtm"
    assert result.record["title"] == [title]
    from paper_audit.checks.citation_metadata import CitationMetadataCheck
    assert CitationMetadataCheck()._compare(_journal_ref(), result.record) == []


def test_so_web_allows_site_suffix_but_requires_corroboration():
    """站点后缀可去掉后比对；题名相同却没有作者/期刊/年份佐证或搜索结果回显时拒绝。"""
    title = "大学生人际信任变迁的横断历史研究"
    html = _so_html((f"{title} - 道客巴巴", "辛自强 周正 心理科学进展 2012",
                     "https://www.so.com/link?url=ok"))
    client = HttpClient(httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, text=html))),
                        rates={"www.so.com": 1000})
    records = SoWeb(client).search(title, "辛自强", "2012", "心理科学进展")
    assert len(records) == 1
    assert records[0].metadata_available is False
    assert records[0].title == title
    assert records[0].url == "https://www.so.com/link?url=ok"

    echo = _so_html((title, "大学生人际信任变迁的横断历史研究 相关网页", "https://www.so.com/link?url=echo"))
    client = HttpClient(httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, text=echo))),
                        rates={"www.so.com": 1000})
    assert SoWeb(client).search(title, "辛自强", "2012", "心理科学进展") == []

    wrong_number = _so_html(("近10年大学生人际信任变迁研究", "辛自强 心理科学进展 2012",
                             "https://www.so.com/link?url=n1"))
    client = HttpClient(httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, text=wrong_number))), rates={"www.so.com": 1000})
    assert SoWeb(client).search("近20年大学生人际信任变迁研究", "辛自强", "2012", "心理科学进展") == []


def test_bocha_posts_query_and_verifies_match(monkeypatch):
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"bocha"})
    monkeypatch.setattr(config, "SERPAPI_KEY", "")
    monkeypatch.setattr(config, "BOCHA_API_KEY", "test-key")
    title = "大学生人际信任变迁的横断历史研究"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": {"items": []}})
        if request.url.host == "api.bochaai.com":
            assert request.method == "POST"
            assert request.headers["authorization"] == "Bearer test-key"
            payload = json.loads(request.content.decode("utf-8"))
            assert payload["query"] == f"{title} 辛自强"
            assert payload["count"] == 10
            return httpx.Response(200, json={"code": 200, "data": {"webPages": {"value": [{
                "name": title,
                "url": "https://www.cnki.com.cn/Article/CJFDTotal-XLXDT201203012.htm",
                "snippet": "辛自强，周正. 心理科学进展, 2012, 20(3): 344-353.",
                "siteName": "中国知网",
            }]}}})
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    result = _crossref.resolve(http, _journal_ref())

    assert result.status == "verified"
    assert result.record and result.record["_source"] == "bocha"
    assert result.record["_metadata_available"] is False
    assert result.record["URL"].startswith("https://www.cnki.com.cn/")


def test_bocha_without_key_does_not_send_request():
    called = []
    client = HttpClient(httpx.Client(transport=httpx.MockTransport(
        lambda request: called.append(request) or httpx.Response(200, json={}))))
    assert BochaWeb(client, "").search("大学生人际信任变迁的横断历史研究", "辛自强") == []
    assert called == []


def test_google_books_finds_english_monograph(monkeypatch):
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"google_books"})
    monkeypatch.setattr(config, "SERPAPI_KEY", "")
    monkeypatch.setattr(config, "GOOGLE_BOOKS_API_KEY", "")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.googleapis.com":
            assert request.url.path == "/books/v1/volumes"
            assert request.url.params["q"].startswith("intitle:")
            return httpx.Response(200, json={"items": [{
                "id": "vol123",
                "volumeInfo": {
                    "title": "Technology and Growth",
                    "authors": ["W. Brian Arthur"],
                    "publishedDate": "1994-05-01",
                    "publisher": "Addison-Wesley",
                    "infoLink": "https://books.google.com/books?id=vol123",
                    "industryIdentifiers": [{"type": "ISBN_10", "identifier": "0201408705"}],
                },
            }]})
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    result = _crossref.resolve(http, _book_ref_en())

    assert result.status == "verified"
    assert result.record and result.record["_source"] == "google_books"
    assert result.record["_metadata_available"] is False
    assert result.record["URL"] == "https://books.google.com/books?id=vol123"


def test_open_library_book_record_triggers_advisory_without_version_claim(monkeypatch):
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"open_library"})
    monkeypatch.setattr(config, "SERPAPI_KEY", "")
    ref = _book_ref_en()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "openlibrary.org":
            assert request.url.path == "/search.json"
            assert request.url.params["title"] == "Technology and Growth"
            return httpx.Response(200, json={"docs": [{
                "key": "/works/OL123W",
                "title": "Technology and growth",
                "author_name": ["W. Brian Arthur"],
                "first_publish_year": 1994,
                "publisher": ["Addison-Wesley"],
            }]})
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    doc = PaperDoc(filename="demo.pdf", page_count=1, references=[ref])
    outcome = ReferenceExistenceCheck().run(CheckContext(doc=doc, services=Services(http=http)))

    assert len(outcome.findings) == 1
    finding = outcome.findings[0]
    assert finding.reason_code == "book_record_found"
    assert "Open Library" in finding.message
    assert "具体版本" in finding.message
    assert finding.evidence[0].url == "https://openlibrary.org/works/OL123W"


def test_enabled_source_names_order_and_book_filter(monkeypatch):
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"douban", "google_books", "open_library", "bocha",
                                                  "web_cn", "web_search", "unknown"})
    assert enabled_source_names() == ["web_search", "web_cn", "bocha"]
    assert enabled_source_names(include_books=True) == [
        "web_search", "web_cn", "bocha", "douban_books", "google_books", "open_library"]


def test_openalex_can_be_explicitly_enabled_without_key(monkeypatch):
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"openalex"})
    monkeypatch.setattr(config, "OPENALEX_API_KEY", "")
    monkeypatch.setattr(config, "SERPAPI_KEY", "")
    title = "A Test Paper for Multi Source Verification"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": {"items": []}})
        if request.url.host == "api.openalex.org":
            return httpx.Response(200, json={"results": [{
                "id": "https://openalex.org/W1",
                "title": title,
                "publication_year": 2024,
                "authorships": [{"author": {"display_name": "San Zhang"}}],
                "primary_location": {"source": {"display_name": "Journal of Simulated Studies"}},
                "type": "article",
            }]})
        raise AssertionError(f"不应请求 {request.url}")

    ref = Reference(label="1", raw=title, title=title, authors=["Zhang, San"], year="2024",
                    venue="Journal of Simulated Studies", location=LOC)
    http = httpx.Client(transport=httpx.MockTransport(handler))
    result = _crossref.resolve(http, ref)
    assert result.status == "verified"
    assert result.record and result.record["_source"] == "openalex"