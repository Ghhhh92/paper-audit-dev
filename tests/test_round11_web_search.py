"""第十一轮：中文文献维普检索网页自动补查。

真实审查里中文期刊在 Crossref 查不到、万方/知网也没有稳定公开 API。配置
PA_EXTRA_SOURCES=web_search 后，用维普检索结果页的 Nuxt 数据核对“题名 + 作者/期刊”；
只确认文献存在，不参与卷期页码比对；题名允许轻微写法差异，但数字不同或其他论文不能误判。
"""

from __future__ import annotations

import json
import httpx

from paper_audit import config
from paper_audit.checks import _crossref
from paper_audit.checks.reference_existence import ReferenceExistenceCheck, _reference_kind, _uncovered_reason
from paper_audit.checks import CheckContext, Services
from paper_audit.models import Location, PaperDoc, Reference
from paper_audit.parser.references import parse_reference
from paper_audit.sources.providers import _extract_cqvip_records, _web_title_score

LOC = Location(page=14)


def _cqvip_html(records: list[dict]) -> str:
    """模拟维普检索页：结果在 window.__NUXT__ 的 listData.records 里。"""
    payload = json.dumps(records, ensure_ascii=False)
    return (
        "<html><body><script>window.__NUXT__=(function(r){return "
        "{data:[{listData:{records:r}}]};})(" + payload + ");</script></body></html>"
    )


def _article_ref() -> Reference:
    title = "中国高校教师心理健康变迁的横断历史研究: 2001-2010年"
    return Reference(
        label="109",
        raw=f"赵云龙. (2014). {title}. 现代预防医学, 41(15), 2864-2867.",
        title=title, authors=["赵云龙"], year="2014", venue="现代预防医学",
        doc_type="J", volume="41", issue="15", pages="2864-2867", location=LOC,
    )


def _record(**overrides) -> dict:
    record = {
        "title": "中国高校教师心理健康变迁的横断历史研究: 2001-2010年",
        "year": 2014,
        "authorInfo": [{"name": "赵云龙"}],
        "journalInfo": {"name": "现代预防医学", "vol": "41", "num": "15"},
        "beginPage": "2864", "endPage": "2867",
        "id": "123456", "doi": "",
    }
    record.update(overrides)
    return record


def test_parser_splits_glued_chinese_venue():
    ref = parse_reference(
        "蔡笑岳, 吴萍. (1999). 我国青少年学生观念现代性的研究.心理科学, (2), 148–151.",
        "1", LOC)
    assert ref.title == "我国青少年学生观念现代性的研究"
    assert ref.venue == "心理科学"


def test_parser_keeps_quoted_phrase_inside_chinese_apa_title():
    """中文题名里的引号不能被当成 IEEE 的引号题名，否则题名会被截成引号内那一小段。"""
    ref = parse_reference(
        "王洪亮, 屠亚富. (2016). 中国“幸福收入之谜”现象研究.南京审计大学学报, 13(2), 31–39.",
        "54", LOC)
    assert ref.title == "中国“幸福收入之谜”现象研究"
    assert ref.venue == "南京审计大学学报"

    ref2 = parse_reference(
        "肖计划, 许秀峰. (1996). “应付方式问卷”效度与信度研究.中国心理卫生杂志, 10(4), 164–168.",
        "59", LOC)
    assert ref2.title == "“应付方式问卷”效度与信度研究"
    assert ref2.venue == "中国心理卫生杂志"

    # 英文引号题名后面直接跟 “In 编者 (eds.)” 时仍按引号题名解析
    ref3 = parse_reference(
        "Bian, Y. J. (2008). “Urban occupational mobility and employment institutions: "
        "hierarchy, market, and networks in a mixed system.”In D. S. Davis & F. Wang (eds.), "
        "Creating wealth and poverty in postsocialist China (pp.165–183). Stanford, CA: "
        "Stanford University Press.", "114", LOC)
    assert ref3.title == ("Urban occupational mobility and employment institutions: "
                          "hierarchy, market, and networks in a mixed system")


def test_uncovered_non_journal_refs_are_classified_with_specific_tips():
    cases = [
        ("45", "个人现代化程度与人格之关系(硕士学位论文). 台北: 国立台湾大学心理学研究所.",
         "thesis", "学位论文"),
        ("55", "中国社会心态研究报告(2012~2013). 北京: 社会科学文献出版社.",
         "book", "图书"),
        ("14", "大学生的个人现代性、传统性及其与心理健康的关系. 第八届全国心理学学术会议文摘选集.",
         "conference", "会议"),
        ("61", "2019年度人类社会发展十大科学问题发布. 新华网, 取自http://www.xinhuanet.com/tech/2019-10/17/c_1.htm.",
         "news", "新闻"),
    ]
    for label, raw, kind, keyword in cases:
        ref = Reference(label=label, raw=raw, title=raw.split(".")[0], authors=["张三"],
                        venue="", doc_type="", location=LOC)
        assert _reference_kind(ref) == kind
        code, message = _uncovered_reason(ref)
        assert keyword in message
        assert code == "cjk_not_supported"

    journal = Reference(label="1", raw="蔡笑岳. (1999). 我国青少年学生观念现代性的研究.心理科学.",
                        title="我国青少年学生观念现代性的研究", authors=["蔡笑岳"],
                        venue="心理科学", doc_type="J", location=LOC)
    assert _reference_kind(journal) == ""
    assert "维普" in _uncovered_reason(journal)[1]


def test_web_search_verifies_chinese_article_from_title_author_and_venue(monkeypatch):
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"web_search"})
    monkeypatch.setattr(config, "SERPAPI_KEY", "")
    ref = _article_ref()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": {"items": []}})
        if request.url.host == "www.cqvip.com":
            assert request.url.path == "/search"
            assert "中国高校教师心理健康变迁" in request.url.params["k"]
            return httpx.Response(200, text=_cqvip_html([_record()]))
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    result = _crossref.resolve(http, ref)

    assert result.status == "verified"
    assert result.record and result.record["_source"] == "web_search"
    assert result.record["_metadata_available"] is False
    # 只确认存在，不进入引用信息字段比对
    from paper_audit.checks.citation_metadata import CitationMetadataCheck
    assert CitationMetadataCheck()._compare(ref, result.record) == []


def test_web_search_accepts_minor_title_variant_but_rejects_changed_numbers(monkeypatch):
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"web_search"})
    monkeypatch.setattr(config, "SERPAPI_KEY", "")
    # 真实维普题名比引文多一个“来”字；“改年份”的近似题名则不能算通过
    cited = "近10年中国飞行员心理健康状况的元分析"
    rec = _record(title="近10年来中国飞行员心理健康状况的元分析", year=2013,
                  authors=["邓丽芳"], journal="心理科学")
    assert _web_title_score(cited, rec["title"]) >= 0.93
    assert _web_title_score("中国高校教师心理健康变迁的横断历史研究: 2021-2030年", rec["title"]) == 0.0
    assert _web_title_score("中国高校教师心理健康变迁的横断历史研究: 2001-2010年",
                            rec["title"]) < 0.5


def test_web_search_rejects_fabricated_title(monkeypatch):
    """维普结果中没有对应题名时，不能把检索词回显或另一篇文献当成证据。"""
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"web_search"})
    monkeypatch.setattr(config, "SERPAPI_KEY", "")
    title = "人工智能时代大学生心理健康干预机制研究"
    ref = Reference(label="1", raw=f"张三. (2024). {title}. 心理科学, 1(1), 1-2.",
                    title=title, authors=["张三"], year="2024", venue="心理科学",
                    doc_type="J", location=LOC)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": {"items": []}})
        if request.url.host == "www.cqvip.com":
            return httpx.Response(200, text=_cqvip_html([_record()]))
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    result = _crossref.resolve(http, ref)

    assert result.status != "verified"


def test_web_search_hit_removes_cjk_not_assessable_finding(monkeypatch):
    monkeypatch.setattr(config, "EXTRA_SOURCES", {"web_search"})
    monkeypatch.setattr(config, "SERPAPI_KEY", "")
    ref = _article_ref()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": {"items": []}})
        if request.url.host == "www.cqvip.com":
            return httpx.Response(200, text=_cqvip_html([_record()]))
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    doc = PaperDoc(filename="demo.pdf", page_count=1, references=[ref])
    outcome = ReferenceExistenceCheck().run(CheckContext(doc=doc, services=Services(http=http)))

    assert outcome.findings == []
    assert "已核实 1 条" in outcome.summary
    assert "无法自动核验" not in outcome.summary