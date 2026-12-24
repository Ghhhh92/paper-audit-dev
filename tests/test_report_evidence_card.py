"""证据卡报告：结构化展示问题、位置、依据、修改建议、人工核对结果和复制说明。"""

from __future__ import annotations

from paper_audit.report import _finding_location_label, render_html


def _finding(**overrides) -> dict:
    data = {
        "id": "result_consistency-1",
        "check_id": "result_consistency",
        "status": "suspected",
        "severity": "major",
        "reason_code": "text_table_mismatch",
        "title": "摘要中的 85.3% 与表 1 “Ours / CellBench” 的 84.27 不一致",
        "message": "数值与表格单元格的对应关系由规则推断，请人工确认。",
        "location": {"page": 1, "bboxes": [[0, 0, 10, 10]], "quote": "accuracy of 85.3%"},
        "evidence": [{"label": "表 1 单元格", "text": "84.27"}],
        "computation": "表 1 中 Ours / CellBench = 84.27，文中为 85.3%",
    }
    data.update(overrides)
    return data


def test_evidence_card_sections_and_location():
    finding = _finding()
    html = render_html({
        "filename": "demo.pdf", "page_count": 3, "created_at": "2026-12-23", "review_id": "abcdef123456",
        "checks": [{"check_id": "result_consistency", "name": "实验结果前后一致性"}],
        "findings": [finding],
        "verdicts": [{"finding_id": finding["id"], "decision": "confirmed", "reason": "人工核对后确认",
                      "reviewer": "审核员", "revision": 1}],
    })
    for needle in ("问题说明", "原文与依据", "计算 / 比对过程", "修改建议", "人工核对结果",
                   "复制说明", "摘要 · 第 1 页", "人工核对后确认", "审核员"):
        assert needle in html
    assert _finding_location_label(finding) == "摘要 · 第 1 页"


def test_evidence_card_location_uses_table_page_and_ref_label():
    table_finding = _finding(
        check_id="numeric_accuracy", reason_code="table_total_mismatch",
        title="表 2 “Abnormal”列合计不符", location={"page": 4, "bboxes": [[0, 0, 1, 1]]},
        evidence=[], computation="",
    )
    assert _finding_location_label(table_finding) == "表 2 · 第 4 页"

    ref_finding = _finding(
        check_id="reference_existence", reason_code="not_found", title="参考文献 [5] 待核实",
        ref_label="5", location={"page": 8, "bboxes": [[0, 0, 1, 1]]}, evidence=[], computation="",
    )
    assert _finding_location_label(ref_finding) == "参考文献 [5] · 第 8 页"