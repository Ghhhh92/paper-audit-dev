"""第 16 轮 P0-3 重做结果一致性的回归测试（离线，不调用大模型）。"""

from __future__ import annotations

from paper_audit.checks.base import CheckContext, Services
from paper_audit.checks.result_consistency import ResultConsistencyCheck
from paper_audit.models import Location, PaperDoc, Sentence, Status
from paper_audit.review import run_checks

from .conftest import SAMPLE_PDF, by_reason

LOC = Location(page=1, bboxes=[(0, 0, 100, 10)])


def _doc(*items: tuple[str, str, str]) -> PaperDoc:
    """items: (kind, section, text)"""
    sents = [
        Sentence(id=f"s-{i + 1}", text=text, kind=kind, section=section, location=LOC)
        for i, (kind, section, text) in enumerate(items)
    ]
    return PaperDoc(filename="synthetic.pdf", page_count=1, sentences=sents, tables=[])


def _outcome(doc: PaperDoc):
    return ResultConsistencyCheck().run(CheckContext(doc=doc))


def test_text_claims_rounding_and_context_false_positive_cases_are_not_reported():
    # 81.19% vs 81.2%：同一指标按原文小数位舍入一致，不应报告
    doc = _doc(
        ("abstract", "Abstract", "The accuracy was 81.19% in the validation set."),
        ("body", "Results", "The accuracy was 81.2% in the validation set."),
    )
    assert _outcome(doc).findings == []

    # 24.19 vs 21.50：不同指标，不应拿来配对
    doc = _doc(
        ("abstract", "Abstract", "The accuracy was 24.19% in the test group."),
        ("body", "Results", "The F1 score was 21.50% in the test group."),
    )
    assert _outcome(doc).findings == []

    # 80% vs 相关系数 -0.165：百分比和相关系数不是同一类结果
    doc = _doc(
        ("abstract", "Abstract", "The accuracy reached 80.0% in the test group."),
        ("body", "Results", "The correlation coefficient was -0.165 in the test group."),
    )
    assert _outcome(doc).findings == []

    # 0.855 vs P=0.557：P 值是统计检验量，不能和结果数值比较
    doc = _doc(
        ("abstract", "Abstract", "The accuracy was 0.855 in the test group."),
        ("body", "Results", "The comparison gave P = 0.557 in the test group."),
    )
    assert _outcome(doc).findings == []


def test_same_metric_same_group_mismatch_is_confirmed():
    doc = _doc(
        ("abstract", "Abstract", "The accuracy was 85.0% in the treatment group."),
        ("body", "Results", "The accuracy was 72.0% in the treatment group."),
    )
    outcome = _outcome(doc)
    found = by_reason(outcome.findings, "text_claim_mismatch")
    assert len(found) == 1
    assert found[0].status == Status.CONFIRMED
    assert found[0].location and found[0].location.bboxes
    assert found[0].details["metric"] == "accuracy"
    assert found[0].details["left_value"] == 85.0
    assert found[0].details["right_value"] == 72.0


def test_different_metric_or_time_point_is_not_reported():
    doc = _doc(
        ("abstract", "Abstract", "The accuracy was 85.0% in the treatment group."),
        ("body", "Results", "The F1 score was 72.0% in the treatment group."),
    )
    assert _outcome(doc).findings == []

    doc = _doc(
        ("abstract", "Abstract", "The prevalence was 85.0% in the third trimester."),
        ("body", "Results", "The prevalence was 72.0% after 1 month."),
    )
    outcome = _outcome(doc)
    assert outcome.findings == []
    assert outcome.details["skip_reasons"].get("different_time", 0) >= 1


def test_list_metric_after_value_is_not_misattributed_to_previous_metric():
    # “F1-Score, 98% in recall”：98% 属于 recall，不能和摘要 F1 98% 配对
    doc = _doc(
        ("abstract", "Abstract", "The model reached 99% accuracy, precision, F1-Score, 98% recall, and 100% ROC AUC."),
        ("body", "Results", "The model reached 99% in accuracy, precision, and F1-Score, 98% in recall, and 100% ROC AUC."),
    )
    outcome = _outcome(doc)
    assert outcome.findings == []
    assert outcome.details["comparable_pairs"] >= 1
    assert not any(f.reason_code == "text_claim_mismatch" for f in outcome.findings)


def test_no_table_no_claims_reports_coverage_not_old_not_applicable():
    doc = _doc(("body", "Introduction", "This paper discusses the history of open science policy."))
    outcome = _outcome(doc)
    assert outcome.findings == []
    assert "没有识别到结果表格" not in outcome.summary
    assert "未抽到可比对的结果数值" in outcome.summary
    assert "抽取结果声明 0 条" in outcome.summary
    assert "来源：文本" in outcome.summary
    assert outcome.details["declared_claims"] == 0
    assert outcome.details["comparable_pairs"] == 0
    assert outcome.details["sources"] == ["文本"]


def test_no_table_with_claims_reports_counts_and_details():
    doc = _doc(
        ("abstract", "Abstract", "The accuracy was 85.0% in the treatment group."),
        ("body", "Results", "The accuracy was 72.0% in the treatment group."),
    )
    outcome = _outcome(doc)
    assert "抽取结果声明 2 条" in outcome.summary
    assert "对齐 1 组、比较 1 对" in outcome.summary
    assert "跳过：" in outcome.summary
    assert "来源：文本" in outcome.summary
    assert "没有识别到结果表格" not in outcome.summary
    assert outcome.details["declared_claims"] == 2
    assert outcome.details["aligned_groups"] == 1
    assert outcome.details["comparable_pairs"] == 1
    assert outcome.details["by_bucket"] == {"abstract": 1, "results": 1}
    assert outcome.details["skip_reasons"].get("mismatch") == 1
    assert outcome.details["sources"] == ["文本"]
    assert outcome.details["text_findings"] == 1

    runs, _ = run_checks(doc, Services(pdf_path=SAMPLE_PDF), ["result_consistency"])
    assert runs[0].details["declared_claims"] == 2
    assert runs[0].details["comparable_pairs"] == 1


def test_no_table_claims_without_comparable_pairs_still_outputs_skip_reasons():
    doc = _doc(
        ("abstract", "Abstract", "The accuracy was 85.0% in the treatment group."),
        ("body", "Results", "The prevalence was 12.0% in the control group."),
    )
    outcome = _outcome(doc)
    assert outcome.findings == []
    assert "抽取结果声明 2 条" in outcome.summary
    assert "对齐 0 组、比较 0 对" in outcome.summary
    assert "跳过：" in outcome.summary
    assert outcome.details["declared_claims"] == 2
    assert outcome.details["comparable_pairs"] == 0
    assert outcome.details["skip_reasons"]