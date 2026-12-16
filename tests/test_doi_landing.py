"""DOI 落地页元数据：DOI 在 Crossref/DataCite 查不到（中文期刊常见）时，从落地页取题名等元数据。"""

import httpx
from urllib.parse import unquote

from paper_audit.checks import Services
from paper_audit.models import Location, Reference, Status
from paper_audit.sources.landing import parse_landing_page

from .conftest import by_reason, run, text_doc

LOC = Location(page=1)
DOI = "10.55555/zh.landing.2021.001"


def _ref(doi=DOI, title="X波段雷达对海探测试验与数据获取年度进展", authors=None, year="2021",
         venue="雷达学报", pages="173-182"):
    raw = f"[1] 刘宁波, 丁昊, 黄勇, 等. {title}[J]. {venue}, {year}, 10(1): {pages}. DOI: {doi}."
    return Reference(label="1", title=title, authors=authors if authors is not None else ["刘宁波", "丁昊", "黄勇"],
                     year=year, venue=venue, volume="10", issue="1", pages=pages, doi=doi, doc_type="J",
                     raw=raw, parse_status="parsed", confidence=0.95, location=LOC)


def _doc(ref):
    doc = text_doc("占位。")
    doc.references = [ref]
    return doc


def _highwire_html(title="X波段雷达对海探测试验与数据获取年度进展", year="2021/01/30", doi=DOI):
    return f"""<html><head>
<meta name="citation_title" content="{title}">
<meta name="citation_author" content="刘宁波">
<meta name="citation_author" content="丁昊">
<meta name="citation_author" content="黄勇">
<meta name="citation_journal_title" content="雷达学报">
<meta name="citation_publication_date" content="{year}">
<meta name="citation_volume" content="10">
<meta name="citation_issue" content="1">
<meta name="citation_firstpage" content="173">
<meta name="citation_lastpage" content="182">
<meta name="citation_doi" content="{doi.upper()}">
</head><body></body></html>"""


def _chndoi_html(title="X波段雷达对海探测试验与数据获取年度进展", year="2021", doi=DOI):
    return f"""<html><body><div class="fbHd">多重解析地址选择页面</div>
<table>
<tr><td><label>题名：</label>{title}</td></tr>
<tr><td><label>作者：</label>刘宁波;丁昊;黄勇;</td></tr>
<tr><td><label>来源：</label>雷达学报</td></tr>
<tr><td><label>出版机构：</label>同方知网（北京）技术有限公司</td></tr>
<tr><td><label>出版年:</label>{year}</td></tr>
<tr><td><label>DOI码：</label>{doi}</td></tr>
</table></body></html>"""


def _handler(landing_html, *, handle_registered=True, crossref_items=None):
    def handler(request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, unquote(request.url.path)
        if host == "api.crossref.org":
            if path.startswith("/works/"):
                return httpx.Response(404)
            return httpx.Response(200, json={"message": {"items": crossref_items or []}})
        if host == "api.datacite.org":
            return httpx.Response(404)
        if host == "doi.org" and path.startswith("/api/handles/"):
            return httpx.Response(200 if handle_registered else 404,
                                  json={"responseCode": 1 if handle_registered else 100})
        if host == "doi.org" and landing_html is not None:
            return httpx.Response(200, text=landing_html, headers={"content-type": "text/html"})
        return httpx.Response(404)

    return handler


def _services(handler):
    # 与真实审查一致：doi.org 的 DOI 链接会 302 到期刊落地页
    http = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    return Services(http=http)


def test_highwire_meta_verifies_chinese_doi():
    services = _services(_handler(_highwire_html()))
    doc = _doc(_ref())
    assert run(doc, "reference_existence", services) == []
    assert run(doc, "citation_metadata", services) == []


def test_chndoi_resolution_page_verifies_chinese_doi():
    services = _services(_handler(_chndoi_html()))
    assert run(_doc(_ref()), "reference_existence", services) == []


def test_landing_page_metadata_used_for_citation_comparison():
    # 落地页标注 2020 年，文中写 2021 年：已核实后进入引用信息比对，报一般差异（提示）
    services = _services(_handler(_chndoi_html(year="2020")))
    findings = run(_doc(_ref()), "citation_metadata", services)
    assert [(f.status, f.reason_code) for f in findings] == [(Status.ADVISORY, "metadata_mismatch")]
    assert "年份：文中 2021，记录 2020" in findings[0].computation


def test_empty_venue_on_landing_page_does_not_take_next_field():
    # 中文 DOI 页的“来源”经常为空，后面紧跟“出版机构”：不能把出版机构当成发表来源
    html = _chndoi_html().replace("<tr><td><label>来源：</label>雷达学报</td></tr>", "<tr><td><label>来源：</label></td></tr>")
    services = _services(_handler(html))
    assert run(_doc(_ref()), "reference_existence", services) == []
    assert run(_doc(_ref()), "citation_metadata", services) == []


def test_missing_year_on_landing_page_is_not_compared():
    # 中文 DOI 页的“出版年”也可能为空：缺失就是缺失，不能拿 "None" 去报年份不一致
    html = _chndoi_html().replace("<tr><td><label>出版年:</label>2021</td></tr>", "<tr><td><label>出版年:</label></td></tr>")
    services = _services(_handler(html))
    assert run(_doc(_ref()), "reference_existence", services) == []
    assert run(_doc(_ref()), "citation_metadata", services) == []


def test_landing_title_mismatch_reports_doi_mismatch():
    services = _services(_handler(_highwire_html(title="海杂波背景下的微弱目标检测方法研究", year="2015/01/01")))
    findings = run(_doc(_ref()), "reference_existence", services)
    mismatches = by_reason(findings, "doi_mismatch")
    assert [(f.status, f.reason_code) for f in mismatches] == [(Status.SUSPECTED, "doi_mismatch")]
    assert "海杂波背景下的微弱目标检测方法研究" in mismatches[0].computation
    assert not by_reason(findings, "doi_not_in_crossref")


def test_landing_page_without_metadata_keeps_doi_not_in_crossref():
    services = _services(_handler("<html><body>请登录后查看</body></html>"))
    findings = run(_doc(_ref()), "reference_existence", services)
    assert [(f.status, f.reason_code) for f in findings] == [(Status.NOT_ASSESSABLE, "doi_not_in_crossref")]


def test_landing_page_for_other_doi_is_ignored():
    # 被重定向到期刊首页等其他页面：页面上的 citation_doi 与请求的 DOI 不一致，不能当作该 DOI 的元数据
    html = _highwire_html(doi="10.55555/zh.landing.2021.999")
    services = _services(_handler(html))
    findings = run(_doc(_ref()), "reference_existence", services)
    assert [(f.status, f.reason_code) for f in findings] == [(Status.NOT_ASSESSABLE, "doi_not_in_crossref")]


def test_parse_landing_page_returns_none_without_title():
    assert parse_landing_page("<html><head><meta name='citation_author' content='张三'></head></html>", DOI) is None
    assert parse_landing_page("", DOI) is None