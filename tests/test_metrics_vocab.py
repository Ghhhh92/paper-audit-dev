"""指标词表与表格取值范围的测试（config/metrics.yaml）。"""

from __future__ import annotations

from paper_audit import config
from paper_audit.checks._vocab import load_vocabulary
from paper_audit.models import Status

from .conftest import by_reason, run, text_doc


def _tables(header, rows):
    return [[header] + rows]


def test_metric_vocabulary_direction_and_bounds():
    vocab = load_vocabulary(config.CONFIG_DIR)
    assert vocab.metric_in("Accuracy (%)").higher_is_better is True
    assert vocab.metric_in("误报率").higher_is_better is False
    assert vocab.metric_in("准确率").bounds == (0.0, 100.0)


def test_table_value_out_of_bounds_is_reported():
    doc = text_doc("结果见表 1。", tables=_tables(["方法", "准确率"],
                                                [["本文方法", "120.0"], ["对比方法", "95.0"]]))
    findings = by_reason(run(doc, "numeric_accuracy"), "value_out_of_bounds")
    assert len(findings) == 1
    assert findings[0].status == Status.CONFIRMED
    assert "120.0" in findings[0].title


def test_fraction_values_within_bounds_are_not_reported():
    """全列都是 0–1 的小数写法时按 0–1 判断，0.95 不应报越界。"""
    doc = text_doc("结果见表 1。", tables=_tables(["方法", "准确率"],
                                                [["本文方法", "0.95"], ["对比方法", "0.90"]]))
    assert not by_reason(run(doc, "numeric_accuracy"), "value_out_of_bounds")


def _with_caption(table_rows, caption):
    doc = text_doc("结果见表 1。", tables=[table_rows])
    doc.tables[0].caption = caption
    return doc


def test_caption_metric_is_not_applied_to_every_column():
    """表注提到 BLEU，但表格还有训练开销列（10^19）：不能把 BLEU 范围套到所有列。"""
    doc = _with_caption([
        ["Model", "", "EN-DE", "EN-FR", "EN-DE", "EN-FR"],
        ["GNMT + RL", "", "24.6", "39.92", "2.3", "1019"],
        ["ConvS2S", "", "25.16", "40.46", "9.6", "1018"],
    ], "Table 2: The Transformer achieves better BLEU scores at a fraction of the training cost.")
    assert not by_reason(run(doc, "numeric_accuracy"), "value_out_of_bounds")


def test_scientific_notation_tail_is_skipped():
    """科学计数法被切成 '2.3'、'·'、'1019' 时，'1019' 不是独立的指标值。"""
    doc = _with_caption([
        ["Model", "BLEU", "Note", "BLEU"],
        ["GNMT + RL", "24.6", "·", "1019"],
    ], "表 1 BLEU 结果")
    assert not by_reason(run(doc, "numeric_accuracy"), "value_out_of_bounds")


def test_caption_metric_still_works_for_single_value_column():
    """只有“方法 + 一个数值列”的简单表格仍可用表注中的指标名。"""
    doc = _with_caption([["方法", "数值"], ["本文方法", "120"]], "表 1 各方法准确率")
    findings = by_reason(run(doc, "numeric_accuracy"), "value_out_of_bounds")
    assert len(findings) == 1


def test_lower_is_better_metric_comes_from_vocabulary():
    """“误报率”不在旧的内置正则里，靠 metrics.yaml 判断“越小越好”。"""
    doc = text_doc("本文方法在误报率上最优。",
                   tables=_tables(["方法", "误报率"], [["本文方法", "5.0"], ["对比方法", "3.0"]]))
    findings = by_reason(run(doc, "result_consistency"), "superlative_contradicted")
    assert findings
    assert "越小越好" in findings[0].message
