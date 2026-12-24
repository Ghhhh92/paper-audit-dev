from __future__ import annotations

import httpx

from paper_audit.checks import _crossref
from paper_audit.models import Location, Reference
from paper_audit.sources import direct
from paper_audit.sources.base import BibRecord, Cache, HttpClient


def _ref(raw: str, title: str, year: str = "2023", label: str = "1") -> Reference:
    return Reference(label=label, raw=raw, title=title, year=year, location=Location(page=1))


def test_extract_reference_urls_repairs_pdf_line_breaks_and_rejects_localhost():
    raw = ("[1] OpenAI. System card. https://openai.com/research/gpt-4, 2023. "
           "[2] Blog. https: //blog. prepscholar.com/how-to-calculate-sat-score. "
           "[3] Local. http://localhost:8000/private")
    urls = direct.extract_reference_urls(raw)
    assert urls == [
        "https://openai.com/research/gpt-4",
        "https://blog.prepscholar.com/how-to-calculate-sat-score",
    ]


def test_parse_html_titles_prefers_citation_metadata():
    html = ('<html><head><meta name="citation_title" content="GPU Kernels for Block-Sparse Weights">'
            '<meta property="og:title" content="OpenAI Research"><title>Site | OpenAI</title></head></html>')
    titles = direct.parse_html_titles(html)
    assert titles[0] == "GPU Kernels for Block-Sparse Weights"
    assert "Site | OpenAI" in titles


def test_title_match_score_rejects_short_generic_page_title():
    # 页面标题只有 "Score"，不能因为引文里也含 score 就判为同一篇
    assert direct.title_match_score("2020 USABO Semifinal exam score distribution", ["Score"], "Score") < 0.95
    # 只有 URL 的坏题名不能靠站点名反推
    assert direct.title_match_score("URL https://www.albert.io/blog/", ["Score Calculators Archives | Albert"]) == 0.0
    # 正常情况：机构前缀 / 年份后缀 / 站点后缀可以匹配
    assert direct.title_match_score("OpenAI: GPT-4, 2023", ["GPT-4"]) == 1.0
    assert direct.title_match_score("GRE sample issue task, 2022", ["sample-issue-task"]) == 1.0


def test_reference_title_key_reuses_same_title_with_org_prefix_and_year():
    assert direct.reference_title_key("OpenAI: Introducing ChatGPT, 2022") == direct.reference_title_key("Introducing chatgpt")
    assert direct.reference_title_key("OpenAI: OpenAI API, 2020") == direct.reference_title_key("Openai api")
    assert direct.reference_title_key("Language models are unsupervised multitask learners") == \
        direct.reference_title_key("Language Models are Unsupervised Multitask Learners, 2019")


def _client(handler) -> HttpClient:
    transport = httpx.MockTransport(handler)
    raw = httpx.Client(transport=transport)
    return HttpClient(raw, rates={"example.org": 1000.0, "example.com": 1000.0}, cache=Cache(None))


def test_direct_url_lookup_confirms_page_title_and_404_is_silent(monkeypatch):
    monkeypatch.setattr(direct, "_load_cache", lambda key: None)
    monkeypatch.setattr(direct, "_save_cache", lambda key, value: None)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/blog/gpt-4":
            return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"},
                                  text='<html><head><meta property="og:title" content="GPT-4"></head></html>')
        return httpx.Response(404)

    client = _client(handler)
    hit = direct.direct_url_lookup(client, _ref("[1] OpenAI. GPT-4. https://example.org/blog/gpt-4", "OpenAI: GPT-4, 2023"))
    assert hit is not None
    score, record = hit
    assert score == 1.0 and record.source == "direct_url" and record.title == "GPT-4"

    miss = direct.direct_url_lookup(client, _ref("[2] OpenAI. Old. https://example.org/gone", "GPT-4"))
    assert miss is None
    assert client.fetch_document("https://example.org/gone") is None


def test_resolve_uses_direct_url_when_other_sources_miss(monkeypatch):
    ref = _ref("[1] OpenAI. GPT-4. https://example.org/blog/gpt-4", "GPT-4", "2023", "65")
    monkeypatch.setattr(_crossref, "_search", lambda http, ref: [])
    monkeypatch.setattr(_crossref, "direct_url_lookup",
                        lambda http, ref: (1.0, BibRecord(source="direct_url", title="GPT-4",
                                                          url="https://example.org/blog/gpt-4",
                                                          metadata_available=False)))
    monkeypatch.setattr(_crossref, "search_extra", lambda *a, **k: [])
    http = _client(lambda request: httpx.Response(404))
    result = _crossref.resolve(http, ref)
    assert result.status == "verified"
    assert result.record is not None and result.record.get("_source") == "direct_url"


def test_resolve_arxiv_id_uses_author_names_when_title_parse_failed(monkeypatch):
    ref = _ref(
        "[33] Markus N. Rabe and Charles Staats. Self-attention does not need o(n2) memory. "
        "arXiv preprint arXiv:2112.05682, 2021.",
        "Rabe and Charles Staats", "2021", "33")
    ref.arxiv_id = "2112.05682"
    monkeypatch.setattr(_crossref, "arxiv_lookup", lambda http, aid: {
        "title": ["Self-attention Does Not Need $O(n^2)$ Memory"],
        "author": [{"family": "Rabe"}, {"family": "Staats"}],
        "issued": {"date-parts": [["2021"]]}, "_source": "arxiv",
    })
    http = _client(lambda request: httpx.Response(404))
    result = _crossref.resolve(http, ref)
    assert result.status == "verified"
    assert result.record is not None and result.record.get("_source") == "arxiv"