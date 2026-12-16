"""第六轮真实撤稿论文（Cureus MACE、PLOS mlearning）测试发现的回归用例。

Cureus 撤稿论文：摘要写 hs-TnT 高组 30/45 天 MACE 为 58.6% / 63.8%、低组 1.7% / 1.9%，
Table 6 对应单元格却是 47 (27.98%)、60 (35.71%)、3 (1.06%)、5 (1.76%)。
旧逻辑因句子数字多被当成表格碎片、列名/行名空白不同、单元格带 n(%) 而漏报。
"""

from paper_audit.models import Line, Status

from .conftest import run, text_doc
from paper_audit.parser.objects import _merge_stacked

TABLE6 = [
    ["Risk Score Category", "MACE at 30 Days (n;%)", "MACE at 45 Days (n;%)", "No MACE (n=782)"],
    ["hs-TnT <5 ng/L", "3 (1.06%)", "5 (1.76%)", "279 (98.94%)"],
    ["hs-TnT 5-52 ng/L", "32 (11.43%)", "42 (15%)", "248 (88.57%)"],
    ["hs-TnT > 52 ng/L", "47 (27.98%)", "60 (35.71%)", "121 (72.02%)"],
]

ABSTRACT = (
    "Patients with hs-TnT >52 ng/L had markedly higher MACE risk "
    "(30-day: 58.6%; 45-day: 63.8%) compared with those with hs-TnT <5 ng/L "
    "(30-day: 1.7%; 45-day: 1.9%, p<0.001)."
)


def _mismatches(doc):
    return [f for f in run(doc, "result_consistency") if f.reason_code == "text_table_mismatch"]


def test_cureus_abstract_vs_table6_reports_four_mismatches():
    doc = text_doc(ABSTRACT, kind="abstract", tables=[TABLE6])
    found = _mismatches(doc)
    assert len(found) == 4
    assert all(f.status == Status.SUSPECTED for f in found)
    joined = "\n".join(f.title for f in found)
    for wrong, right in [("58.6%", "27.98%"), ("63.8%", "35.71%"), ("1.7%", "1.06%"), ("1.9%", "1.76%")]:
        assert wrong in joined and right in joined


def test_cureus_style_sentence_with_correct_values_is_clean():
    doc = text_doc(
        "Patients with hs-TnT >52 ng/L had MACE risk (30-day: 27.98%; 45-day: 35.71%) "
        "compared with those with hs-TnT <5 ng/L (30-day: 1.06%; 45-day: 1.76%, p<0.001).",
        kind="abstract", tables=[TABLE6],
    )
    assert _mismatches(doc) == []


def test_diagnostic_specificity_not_compared_with_incidence_column():
    # Cureus Discussion：该句的 79.35% 是 specificity，不是 Table 6 的 30 天 MACE 发生率
    doc = text_doc(
        "Our study found that hs-TnT >52 ng/L alone had a sensitivity of 73.17% "
        "and specificity of 79.35% for 30-day MACE prediction [23].",
        tables=[TABLE6],
    )
    assert _mismatches(doc) == []


def test_duplicate_row_labels_are_not_guessed_when_ambiguous():
    # CLIP 表里两行都叫 CLIP（99.2 和 88.4），正文 88% 无法唯一对应，不能拿第一行来报错
    table = [["Method", "MNIST"], ["CLIP", "99.2"], ["CLIP", "88.4"]]
    doc = text_doc("CLIP achieves 88% on MNIST.", tables=[table])
    assert _mismatches(doc) == []


def test_single_row_still_compared_when_row_label_unique():
    table = [["Method", "MNIST"], ["CLIP", "99.2"], ["ResNet", "88.4"]]
    doc = text_doc("CLIP achieves 88% on MNIST.", tables=[table])
    found = _mismatches(doc)
    assert len(found) == 1 and "99.2" in found[0].title


def test_percent_only_cell_and_long_column_alias():
    # 单元格只有百分比（没有 “n (%)”）时也能核对；“MACE at 30 Days” 可对应 “30-day”
    table = [["Method", "MACE at 30 Days (%)"], ["Drug A", "12.5"], ["Drug B", "31.0"]]
    ok = text_doc("Drug A had 12.5% MACE (30-day).", tables=[table])
    assert _mismatches(ok) == []
    bad = text_doc("Drug A had 22.5% MACE (30-day).", tables=[table])
    found = _mismatches(bad)
    assert len(found) == 1 and "12.5" in found[0].title


def test_signed_regression_coefficient_compared_with_sign():
    # PLOS Digital Health：摘要/正文写 β = –0.223（en dash 负号），Table 4 的 β 为 –0.223
    table = [["Predictor", "β"], ["Age", "–0.223"], ["Training", "0.243"]]
    ok = text_doc("Age was a significant negative predictor (β = –0.223, p = 0.037).", tables=[table])
    assert _mismatches(ok) == []
    # 正负号写反（0.223 vs –0.223）必须报出来，不能只比绝对值
    bad = text_doc("Age was a significant predictor (β = 0.223, p = 0.037).", tables=[table])
    found = _mismatches(bad)
    assert len(found) == 1 and "0.223" in found[0].title and ("–0.223" in found[0].title or "-0.223" in found[0].title)


def test_relative_improvement_phrase_not_compared_with_table():
    # BERT：“4.5% and 7.0% respective average accuracy improvement over the prior state of the art”
    table = [["System", "Average"], ["BERT LARGE", "82.1"]]
    doc = text_doc(
        "Both BERT BASE and BERT LARGE outperform all systems on all tasks by a substantial margin, "
        "obtaining 4.5% and 7.0% respective average accuracy improvement over the prior state of the art.",
        tables=[table],
    )
    assert _mismatches(doc) == []


def test_parse_lock_serializes_concurrent_parses(monkeypatch):
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor
    from paper_audit.models import PaperDoc
    from paper_audit.parser import pipeline

    state = {"active": 0, "peak": 0}
    guard = threading.Lock()

    def fake_parse(path, filename, *, ocr, tessdata):
        with guard:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
        time.sleep(0.03)
        with guard:
            state["active"] -= 1
        return PaperDoc(filename=str(path), page_count=1)

    monkeypatch.setattr(pipeline, "_parse_pdf", fake_parse)
    with ThreadPoolExecutor(max_workers=3) as pool:
        docs = list(pool.map(lambda i: pipeline.parse_pdf(f"p{i}.pdf", ocr=False), range(4)))
    assert len(docs) == 4
    assert state["peak"] == 1


def test_merge_stacked_tables_across_short_group_label_rows():
    """PLOS mlearning Table 4：无竖线表被 “Gender/Age/Academic year” 分组标签切成 4 块。"""
    class Part:
        def __init__(self, bbox, rows):
            self.bbox, self.rows, self.row_count, self.col_count = bbox, rows, len(rows), 1

        def extract(self):
            return [["x"]] * len(self.rows)

    top = Part((100, 100, 500, 200), [1, 2, 3])
    bottom = Part((100, 213, 500, 300), [4, 5])
    label = Line(text="Gender", page=1, bbox=(100, 202, 160, 211), block=1, kind="table")

    # 没有页面行上下文时保持原来的 10 pt 阈值
    assert len(_merge_stacked([top, bottom])) == 2
    # 间隙里只有短分组标签：合并
    merged = _merge_stacked([top, bottom], lines=[label])
    assert len(merged) == 1 and merged[0].row_count == 5
    # 间隙里是正文句子 / 表注：不合并，避免把相邻两张表拼一起
    prose = Line(text="Participants were recruited from two hospitals in 2021.", page=1,
                 bbox=(100, 202, 500, 211), block=1, kind="body")
    caption = Line(text="Table 5. Scores by group", page=1, bbox=(100, 202, 500, 211), block=1, kind="caption")
    assert len(_merge_stacked([top, bottom], lines=[prose])) == 2
    assert len(_merge_stacked([top, bottom], lines=[caption])) == 2
    # 左右边界错开超过 3 pt：不合并
    shifted = Part((104, 213, 500, 300), [4, 5])
    assert len(_merge_stacked([top, shifted], lines=[label])) == 2