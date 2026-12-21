"""已实现的核查项，以及对所有核查项都适用的通用要求。"""

import pytest

from paper_audit.checks import REGISTRY, Check, CheckOutcome, Services, load_checks, register
from paper_audit.models import Status
from paper_audit.review import run_checks

from .conftest import CLEAN_PDF, by_reason, run


def test_six_checks_registered():
    ids = [c.id for c in load_checks()]
    assert ids == ["article_status", "reference_existence", "citation_metadata", "numbering", "ai_image",
                   "result_consistency", "numeric_accuracy"]


def test_numbering_citations(sample_doc):
    findings = run(sample_doc, "numbering")
    missing = by_reason(findings, "citation_number_missing")
    assert [f.title for f in missing] == ["正文引用了不存在的文献编号 [7]"]
    assert missing[0].status == Status.CONFIRMED and missing[0].location.page == 1
    uncited = by_reason(findings, "reference_not_cited")
    assert [f.title for f in uncited] == ["参考文献 [6] 在正文中没有被引用"]
    assert uncited[0].status == Status.ADVISORY


def test_numeric_ratio(sample_doc):
    findings = by_reason(run(sample_doc, "numeric_accuracy"), "ratio_mismatch")
    assert len(findings) == 1                     # “45 (37.5%)” 是对的，不能报
    f = findings[0]
    assert f.status == Status.CONFIRMED           # 同句另一个比例吻合，说明分母找对了
    assert f.computation == "30 / 120 × 100 = 25.0%，文中为 26.0%"
    assert f.location and len(f.location.bboxes) == 1


def test_every_finding_has_location_and_text(sample_doc):
    _, findings = run_checks(sample_doc, Services())
    for f in findings:
        assert f.title and f.reason_code
        if f.status in (Status.CONFIRMED, Status.SUSPECTED):
            assert f.location is not None and f.location.bboxes, f"{f.id} 缺少原文位置"


def test_no_false_positives_on_clean_paper(clean_doc):
    """误报回归：改正了全部错误的论文上，不应出现确认、疑似、待核实或提示。

    新增或修改规则后这个测试失败，说明规则在正常写法上产生了误报，需要收紧规则（不要修改这个测试）。
    """
    runs, findings = run_checks(clean_doc, Services(pdf_path=CLEAN_PDF))
    assert not [r for r in runs if r.status == "failed"], [r.error for r in runs if r.status == "failed"]
    problems = [f"{f.check_id}: {f.title}" for f in findings if f.status != Status.NOT_ASSESSABLE]
    assert problems == []


def test_failing_check_does_not_break_others(sample_doc, monkeypatch):
    from paper_audit.checks.numbering import NumberingCheck

    def boom(self, ctx):
        raise RuntimeError("故意出错")

    monkeypatch.setattr(NumberingCheck, "run", boom)
    runs, findings = run_checks(sample_doc, Services(), ["numbering", "numeric_accuracy"])
    status = {r.check_id: r.status for r in runs}
    assert status == {"numbering": "failed", "numeric_accuracy": "done"}
    assert findings


def test_duplicate_id_rejected():
    with pytest.raises(ValueError):
        @register
        class Duplicate(Check):
            id = "numbering"

            def run(self, ctx):
                return CheckOutcome()
    assert REGISTRY["numbering"].__name__ == "NumberingCheck"
