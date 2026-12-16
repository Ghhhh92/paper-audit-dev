"""疑似编造参考文献的风险分层 + 两个解析器缺口（零宽字符、DOI 空格）。

背景：
    真实的 AI 编造参考文献论文里，“待核实”里混着两类文献：真存在但数据库覆盖不到的
    （图书、报告、政府文件、中文文献），和很可能是编造的（英文期刊格式、DOI 不存在、
    Crossref 连相近记录都没有）。这里只给“待核实”加风险等级和提示，不改结论。

覆盖：
    1. 零宽字符（U+200B 等，Word 导出 PDF 的超链接常见）不再把 DOI 拆碎
    2. DOI 中间空格（“pnas .1420441111”“heliyon. 2022.e12657”）能拼回完整 DOI
    3. 同一篇文献的副标题 / 收录年份差 2 年不再误报 DOI 指向另一篇
    4. 风险分层：DOI 查不到 / 英文期刊查无相近记录 → high；弱匹配 → medium；
       图书、报告、中文文献 → low
    5. 端到端：待核实 finding 带 details.fabrication_risk，且仍保留“不等于不存在”
"""

from __future__ import annotations

import httpx

from paper_audit.checks import Services
from paper_audit.checks._crossref import _same_work
from paper_audit.checks.base import CheckContext
from paper_audit.checks.reference_existence import (ReferenceExistenceCheck, _fabrication_risk,
                                                    _journal_like)
from paper_audit.models import Location, PaperDoc, Reference
from paper_audit.parser.references import parse_reference
from paper_audit.parser.text import normalize_text

LOC = Location(page=1, bboxes=[(0, 0, 100, 10)])
JOURNAL_RAW = ("Lee, J. (2020). Work-life balance policies in Hong Kong: Challenges and opportunities. "
               "International Journal of Human Resource Management, 31(5), 645–661.")


def _ref(**kwargs) -> Reference:
    base = dict(label="1", raw=JOURNAL_RAW, authors=["Lee, J."],
                title="Work-life balance policies in Hong Kong: Challenges and opportunities",
                venue="International Journal of Human Resource Management", year="2020", location=LOC)
    base.update(kwargs)
    return Reference(**base)


class _Resolution:
    def __init__(self, candidates=None, doi_not_found=False):
        self.candidates = candidates or []
        self.doi_not_found = doi_not_found


# ---------------------------------------------------------------------------
# 解析器：零宽字符与 DOI 空格
# ---------------------------------------------------------------------------

def test_zero_width_chars_removed_from_doi():
    raw = "Liu, X. (2018). Rural education in China. Asian Popula\u200btion Studies, 14(2), 1\u200b0.1080/17441730.2018.1491234."
    ref = parse_reference(normalize_text(raw), "3", LOC)
    assert ref.doi == "10.1080/17441730.2018.1491234"
    assert "\u200b" not in normalize_text("Popu\u200dl\u200cat\u200bion\u2060 \ufeffStudies")


def test_doi_space_before_dot_or_elocator_is_joined():
    plos = ("Picciano, A. G. (2017). Blended learning. Heliyon, 8(12), e12657. "
            "https://doi.org/10.1016/j.heliyon. 2022.e12657.")
    assert parse_reference(plos, "47", LOC).doi == "10.1016/j.heliyon.2022.e12657"
    pnas = ("Lesthaeghe, R. (2014). The second demographic transition. Proceedings of the National "
            "Academy of Sciences, 111(51), 18112–18115. https://doi.org/10.1073/pnas .1420441111")
    assert parse_reference(pnas, "38", LOC).doi == "10.1073/pnas.1420441111"


def test_pnas_style_reference_parsed():
    # PNAS 格式：作者. 题名. 期刊缩写 卷, 页码 (年份).（年份在末尾括号里）
    ref = parse_reference(
        "Smith A., Gupta R., Lee H., Adaptive immunity in the CNS under physiological conditions. "
        "J. Neuroimmunol. 350, 577–591 (2023).", "1", LOC)
    assert ref.title == "Adaptive immunity in the CNS under physiological conditions"
    assert ref.authors == ["Smith A.", "Gupta R.", "Lee H."]
    assert ref.venue == "J. Neuroimmunol"
    assert ref.year == "2023" and ref.volume == "350" and ref.pages == "577-591"
    # 带 e 编号、期刊缩写多个点、末尾粘连 PMID、et al. 前后空格
    eloc = parse_reference(
        "Herz J., et al. , Specialized vascular channels connect skull bone marrow. Science 375, eabj0647 (2022).",
        "2", LOC)
    assert eloc.title == "Specialized vascular channels connect skull bone marrow"
    assert eloc.pages == "eabj0647" and eloc.year == "2022"
    dotted = parse_reference(
        "Rao D. A., et al. , Pathologically expanded tissue-resident lymphoid structures. "
        "Nat. Rev. Immunol. 14, 719–729 (2014).25324123", "3", LOC)
    assert dotted.title == "Pathologically expanded tissue-resident lymphoid structures"
    assert dotted.venue == "Nat. Rev. Immunol" and dotted.year == "2014"


def test_same_work_allows_database_year_lag_two():
    ref = _ref(title="The low fertility trap hypothesis", authors=["Lutz, W."], year="2006")
    record = {"title": ["The Low Fertility Trap Hypothesis. Forces that May Lead to Further Postponement "
                        "and Fewer Births in Europe"],
              "author": [{"family": "Lutz"}], "issued": {"date-parts": [[2008]]}}
    assert _same_work(ref, record)
    record["issued"] = {"date-parts": [[2010]]}
    assert not _same_work(ref, record)


# ---------------------------------------------------------------------------
# 疑似编造风险分层
# ---------------------------------------------------------------------------

def test_journal_like_detection():
    assert _journal_like(_ref())
    assert _journal_like(_ref(raw="Graham C. R. (2006). Blended learning systems. "
                                    "International Journal, 6 (8), 230–235."))
    assert not _journal_like(_ref(raw="Brinton, M. C. (2019). Lost in transition. Cambridge University Press.",
                                  venue="Cambridge University Press"))
    # 书里的页码字段不能让图书被误判成期刊论文
    assert not _journal_like(_ref(raw="Graham, C. R. (2006). Blended learning systems. In C. J. Bonk & C. R. Graham "
                                      "(Eds.), The Handbook of Blended Learning, 3–21. Pfeiffer.",
                                  venue="Pfeiffer", pages="3-21"))
    assert not _journal_like(_ref(title="香港生育率研究", raw="张三. 香港生育率研究[J]. 人口研究, 2020, 44(2): 1-10."))


def test_fabrication_risk_levels():
    # DOI 在 doi.org 也查不到：无论什么类型都是高嫌疑
    assert _fabrication_risk(_ref(), _Resolution(doi_not_found=True))[0] == "high"
    # 英文期刊格式，Crossref 没有相近记录 / 弱匹配 < 0.7 → high
    assert _fabrication_risk(_ref(), _Resolution(candidates=[]))[0] == "high"
    assert _fabrication_risk(_ref(), _Resolution(candidates=[(0.65, {})]))[0] == "high"
    # 弱匹配 0.7–0.85 → medium
    assert _fabrication_risk(_ref(), _Resolution(candidates=[(0.78, {})]))[0] == "medium"
    # 图书、政府报告：Crossref 覆盖本来就少 → low，不提示编造
    book = _ref(raw="Brinton, M. C. (2019). Lost in transition. Cambridge University Press.",
                venue="Cambridge University Press")
    assert _fabrication_risk(book, _Resolution(candidates=[]))[0] == "low"
    report = _ref(raw="Census and Statistics Department. (2021). Hong Kong population projections. "
                      "Hong Kong SAR Government.", venue="Hong Kong SAR Government")
    assert _fabrication_risk(report, _Resolution(candidates=[(0.406, {})]))[0] == "low"
    # 原文残留大模型对话文字（PLOS ONE 撤稿论文真实案例）→ high
    residue = _ref(raw="Picciano, A. G. (2017). Blending in. Babson Survey Research Group. "
                       "Retrieved from https://example.org/a.pdf Regenerate response")
    risk, signals = _fabrication_risk(residue, _Resolution(candidates=[]))
    assert risk == "high" and any("大模型对话" in s for s in signals)


def test_finding_carries_risk_details_end_to_end():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org" and request.url.path == "/works":
            return httpx.Response(200, json={"message": {"items": []}})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    doc = PaperDoc(filename="t.pdf", page_count=1, references=[_ref()])
    check = ReferenceExistenceCheck()
    outcome = check.run(CheckContext(doc=doc, services=Services(http=http), config=check.default_config))
    found = [f for f in outcome.findings if f.reason_code == "not_found"]
    assert len(found) == 1
    assert found[0].status.value == "to_verify"            # 仍然只是待核实，不改成确认/疑似
    assert "不等于文献不存在" in found[0].message
    assert "编造" in found[0].message
    assert found[0].details["fabrication_risk"] == "high"
    assert found[0].details["fabrication_signals"]