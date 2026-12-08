"""第五轮真实论文评测中发现的核查规则误报回归测试。

对应问题：
- “+10%”“2-3%”“adds 3%”是相对变化或区间，不能拿去和表格里的绝对值比较；
- “N = 1000 (55.8%)”里的 N 是实验参数，不是占比分母；
- 按章编号的 “Figure 1” 是 Figure 1.1–1.3 的统称，不应报“图 1 不存在”。
"""

from paper_audit.models import Figure, Location, PaperDoc, Sentence, Status, Table

from .conftest import run, text_doc

LOC = Location(page=1, bboxes=[(0, 0, 100, 10)])


def _result_doc(sentence: str, rows: list[list[str]]) -> PaperDoc:
    table = Table(label="1", caption="Table 1", location=LOC, rows=rows, page=1)
    return PaperDoc(
        filename="synthetic.pdf",
        page_count=1,
        sentences=[Sentence(id="s-1", text=sentence, kind="body", section="", location=LOC)],
        tables=[table],
    )


def test_crossref_full_name_in_family_and_early_access_pages():
    # [5] Crossref family 是 “Xiao-Ke Xu”；[14] 记录页码 “1-5” 是早期访问占位
    from paper_audit.checks.citation_metadata import CitationMetadataCheck
    from paper_audit.models import Reference
    ref = Reference(label="5", raw="", authors=["XU Xiaoke"], title="Low observable targets",
                    venue="IEEE Transactions on Antennas and Propagation", year="2010", pages="1425-1429",
                    location=LOC)
    record = {"title": ["Low observable targets"], "author": [{"family": "Xiao-Ke Xu"}],
              "page": "1425-1429", "container-title": ["IEEE Transactions on Antennas and Propagation"],
              "issued": {"date-parts": [[2010]]}}
    assert CitationMetadataCheck()._compare(ref, record) == []

    ref14 = Reference(label="14", raw="", authors=["YAN Yujia"], title="Floating small target",
                      venue="IEEE Geoscience and Remote Sensing Letters", year="2022", pages="4023405",
                      location=LOC)
    record14 = {"title": ["Floating small target"], "author": [{"family": "Yan"}], "page": "1-5",
                "container-title": ["IEEE Geoscience and Remote Sensing Letters"],
                "issued": {"date-parts": [[2022]]}}
    assert CitationMetadataCheck()._compare(ref14, record14) == []


def test_version_fit_prefers_journal_over_conference():
    # 同一题名的会议版/期刊版：来源、页码、年份对得上的版本得分更高
    from types import SimpleNamespace
    from paper_audit.checks._crossref import _version_fit
    ref = SimpleNamespace(title="Detection of low observable targets", year="2006", pages="136-143",
                          venue="IEEE Transactions on Antennas and Propagation")
    journal = {"container-title": ["IEEE Transactions on Antennas and Propagation"],
               "page": "136-143", "issued": {"date-parts": [[2006, 1]]}}
    conference = {"container-title": ["Proceedings. (ICASSP '05). IEEE International Conference on Acoustics"],
                  "page": "709-712", "issued": {"date-parts": [[None]]}}
    assert _version_fit(ref, journal) > _version_fit(ref, conference)


def test_relative_change_not_compared_with_table():
    # LLaMA：“+10% compared to OPT-175B”是相对差异，不是表格里的绝对结果
    doc = _result_doc(
        "Our model is particularly biased in the religion category (+10% compared to OPT-175B), followed by age.",
        [["Method", "Religion"], ["OPT", "68.6"], ["Our model", "62.4"]],
    )
    assert not [f for f in run(doc, "result_consistency") if f.reason_code == "text_table_mismatch"]


def test_incremental_range_not_compared_with_table():
    # YOLO：“adds 2-3% in mAP”是增量区间
    doc = _result_doc(
        "Our method adds 2-3% in mAP over R-CNN.",
        [["Method", "mAP"], ["R-CNN", "49.6"], ["Ours", "63.4"]],
    )
    assert not [f for f in run(doc, "result_consistency") if f.reason_code == "text_table_mismatch"]


def test_absolute_claim_still_compared_with_table():
    # 绝对值说法仍要核对，不能因为上面的修复把正常比对也关掉
    doc = _result_doc(
        "However, our model only achieves 88% accuracy on MNIST.",
        [["Method", "MNIST"], ["Ours", "99.2"]],
    )
    findings = [f for f in run(doc, "result_consistency") if f.reason_code == "text_table_mismatch"]
    assert len(findings) == 1 and findings[0].status == Status.SUSPECTED


def test_parameter_n_not_used_as_ratio_denominator():
    # Faster R-CNN：“N = 1000 (55.8%)”中 55.8% 是 mAP，不是 1000 的占比
    doc = text_doc("The mAP is nearly unchanged with N = 1000 (55.8%), but degrades to 44.6% when N = 100.")
    assert not [f for f in run(doc, "numeric_accuracy") if f.reason_code == "ratio_mismatch"]


def test_section_numbered_figure_parent_mention():
    # GPT-3：图注是 1.1–1.3，正文写 “Figure 1” 不应报“图 1 不存在”
    doc = text_doc("The task is shown in Figure 1.",
                   figures=[Figure(label="1.1", caption="Figure 1.1", location=LOC),
                            Figure(label="1.2", caption="Figure 1.2", location=LOC)])
    titles = [f.title for f in run(doc, "numbering") if f.status != Status.NOT_ASSESSABLE]
    assert not any("图 1 不存在" in title for title in titles)


def test_section_numbered_table_parent_mention():
    doc = text_doc("Table 3 summarizes the results.")
    doc.tables = [Table(label="3.1", caption="Table 3.1", location=LOC, rows=[["a", "b"]], page=1),
                  Table(label="3.2", caption="Table 3.2", location=LOC, rows=[["a", "b"]], page=1)]
    titles = [f.title for f in run(doc, "numbering") if f.status != Status.NOT_ASSESSABLE]
    assert not any("表 3 不存在" in title for title in titles)


def test_really_missing_figure_still_reported():
    doc = text_doc("The task is shown in Figure 2.",
                   figures=[Figure(label="1.1", caption="Figure 1.1", location=LOC)])
    titles = [f.title for f in run(doc, "numbering") if f.status != Status.NOT_ASSESSABLE]
    assert "正文提到的图 2 不存在" in titles
