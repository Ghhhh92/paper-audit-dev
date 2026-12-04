"""在真实论文上发现的问题的回归测试（第三阶段）。

问题来源：用户在《雷达学报》论文上报告的误报（作者简介被当成参考文献、图 8 明明存在却报“不存在”），
以及在 arXiv、Elsevier 等真实英文论文上批量运行时发现的问题。真实论文受版权限制不放进仓库，
这里用仿《雷达学报》排版的样例 fixtures/zh/zh_radar.pdf（内容虚构，生成脚本 fixtures/zh/src/make_radar.py）
和构造的数据复现。
"""

import pytest

from paper_audit.models import Line, Location, Reference, Status
from paper_audit.parser import canonical_label
from paper_audit.parser.layout import _belongs_to, _Frag, _Row
from paper_audit.parser.references import _split_entries, parse_references
from paper_audit.parser.regions import match_caption
from paper_audit.parser.sentences import build_sentences

from .conftest import ZH, by_reason, run, text_doc

RADAR_PDF = ZH / "zh_radar.pdf"
LOC = Location(page=1, bboxes=[(0, 0, 10, 10)])


@pytest.fixture(scope="module")
def radar_doc():
    from paper_audit.parser import parse_pdf
    return parse_pdf(RADAR_PDF)


# ---------------------------------------------------------------------------
# 用户报告的两个问题
# ---------------------------------------------------------------------------

def test_author_bios_are_not_references(radar_doc):
    assert [r.label for r in radar_doc.references] == [str(i) for i in range(1, 16)]
    assert not any("博士生" in r.raw or "责任编辑" in r.raw for r in radar_doc.references)
    back = [ln.text for ln in radar_doc.lines() if ln.kind == "back"]
    assert any("作者简介" in t for t in back) and any("博士生" in t for t in back)


def test_figure_caption_after_plot_text_is_found(radar_doc):
    # 图 2 的坐标轴文字（“脉冲数”“距离单元”、刻度）与图注挨在一起，且图浮动到了参考文献所在的栏
    assert [(f.label, f.location.page) for f in radar_doc.figures] == [("1", 1), ("2", 2), ("3", 3)]
    findings = run(radar_doc, "numbering", pdf=RADAR_PDF)
    assert [f.title for f in findings if f.status != Status.NOT_ASSESSABLE] == []
    assert any(ln.kind == "figure" and "距离单元" in ln.text for ln in radar_doc.lines())
    assert not any("距离单元" in r.raw for r in radar_doc.references)


def test_front_matter_metadata_and_footnotes(radar_doc):
    kinds = {ln.text[:4]: ln.kind for ln in radar_doc.lines() if ln.page == 1}
    assert kinds["引用格式"] == "front" and kinds["收稿日期"] == "front" and kinds["基金项目"] == "front"
    assert not any("引用格式" in s.text or "收稿日期" in s.text for s in radar_doc.sentences)


def test_radar_paper_findings(radar_doc):
    """整篇只应报告表 1 中的 “08630”（疑似漏写小数点）。"""
    from paper_audit.checks import Services
    from paper_audit.review import run_checks
    _, findings = run_checks(radar_doc, Services(http=None, forensics=None, pdf_path=RADAR_PDF))
    reported = [(f.reason_code, f.title) for f in findings if f.status != Status.NOT_ASSESSABLE]
    assert reported == [("table_number_malformed", "表 1 “三特征 / VH” 的 “08630” 格式异常，疑似应为 0.8630")]


# ---------------------------------------------------------------------------
# 图注
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("图2“2021010150614_03_staring.mat”数据集幅度图", ("figure", "2")),   # 规范化后编号与引号之间没有空格
    ("Fig. 8 Amplitude image of the data set", ("figure", "8")),           # 中英双语期刊：编号后直接接题目
    ("Tab. 7 Averagely detection probability", ("table", "7")),
    ("Table 1Site characteristics for all catchments", ("table", "1")),   # 编号与题目之间没有空格
    ("TABLE IV RESULTS ON THE TEST SET", ("table", "IV")),
    ("Table 2 shows the results", None),
    ("Fig. 2 (a) and (b) show the input", None),
])
def test_caption_patterns(text, expected):
    assert match_caption(text) == expected


def test_side_float_caption_not_merged_into_body_row():
    """嵌在正文旁的小表（wraptable）：表注与正文同一高度，不能并成一行。"""
    body = _Frag("changes made to FlashAttention yield a 2x", (108, 589, 385, 599), 10.0, False)
    caption = _Frag("Table 1: Model architecture.", (395, 585, 504, 594), 9.0, False)
    assert not _belongs_to(body, _Row([caption]), 306)
    assert not _belongs_to(caption, _Row([body]), 306)
    word = _Frag("and more", (388, 589, 420, 599), 10.0, False)
    assert _belongs_to(word, _Row([body]), 306)


# ---------------------------------------------------------------------------
# 参考文献切分与参考文献区的结束
# ---------------------------------------------------------------------------

def _line(text, x0=50, y=0, page=1, size=9.0, bold=False, kind="references"):
    return Line(text=text, page=page, bbox=(x0, y, x0 + 200, y + 9), block=y, kind=kind, size=size, bold=bold)


def test_numbered_refs_with_right_aligned_labels():
    """CVPR 等模板的编号右对齐：“[1]” 比 “[10]” 缩进几个点，不能按悬挂缩进把 [1][2] 并成一条。"""
    lines = [_line("[1] Carion N. End-to-end detection.", 313, 0), _line("Springer, 2020.", 325, 10),
             _line("[2] Chi Z. Table structure recognition.", 313, 20), _line("arXiv, 2019.", 325, 30),
             _line("[10] He Y. Solution for ICDAR.", 308, 40), _line("ArXiv, 2021.", 325, 50)]
    entries, numbered = _split_entries(lines)
    assert numbered and [e[0].text[:4] for e in entries] == ["[1] ", "[2] ", "[10]"]


def test_numbered_dot_style_does_not_split_on_continuation():
    lines = [_line("1. Smith J. A study of tables.", 50, 0), _line("2. In Proceedings of ICDAR, 2019.", 62, 10),
             _line("2. Lee K. Another study.", 50, 20), _line("3. Wang L. Third study.", 50, 30)]
    entries, numbered = _split_entries(lines)
    assert numbered and len(entries) == 3 and "In Proceedings" in entries[0][1].text


def test_hanging_indent_refs_in_right_column_starting_left_of_300():
    left = [_line("Bosch, J.M., 1979. Treatment effects.", 47, 0), _line("Journal 108, 29–37.", 59, 10)]
    right = [_line("Cornish, P.M., 2001. Forest age.", 286, 0), _line("Hydrology 242, 43–63.", 298, 10),
             _line("Fahey, B., 1997. Hydrological impacts.", 286, 20), _line("Meteorology 84, 69–82.", 298, 30)]
    entries, numbered = _split_entries(left + right)
    assert not numbered and len(entries) == 3


def _refs_then(*tail):
    from paper_audit.parser.regions import mark_regions
    lines = [_line("References", size=12, bold=True, kind="body"),
             _line("[1] Smith J. A study. Journal, 2020.", y=10, kind="body"),
             _line("[2] Lee K. Another. Journal, 2021.", y=20, kind="body"),
             _line("[3] Wang L. Third. Journal, 2022.", y=30, kind="body")]
    lines += [_line(text, y=40 + 10 * i, size=size, bold=bold, kind="body") for i, (text, size, bold) in enumerate(tail)]
    mark_regions(lines, 10.0)
    return [ln.kind for ln in lines[4:]]


def test_references_end_at_supplementary_material():
    assert _refs_then(("Supplementary Material", 14.9, False), ("1. Details on the datasets", 12, True),
                      ("As a first step of our data preparation process we computed statistics.", 10, False)) == [
        "heading", "heading", "body"]


def test_references_end_at_author_bios():
    assert _refs_then(("Kaiming He received the B.S. degree from Tsinghua University in 2007.", 10, False)) == ["back"]
    assert _refs_then(("作 者 简 介", 12, False), ("王 一，博士生，主要研究方向为雷达目标检测。", 10, False),
                      ("（责任编辑：某某）", 10, False)) == ["back", "back", "back"]
    assert _refs_then(("王 一，博士生，主要研究方向为雷达目标检测。", 10, False)) == ["back"]   # 没有 “作者简介” 标题


def test_unnumbered_references_flagged():
    lines = [_line("Bosch, J.M., 1979. Treatment effects on annual flow.", 47, 0),
             _line("South African Forestry Journal 108, 29–37.", 59, 10),
             _line("Chiew, F.H.S., 1993. Assessing the adequacy.", 47, 20)]
    refs = parse_references(lines)
    assert [r.numbered for r in refs] == [False, False]


# ---------------------------------------------------------------------------
# 引用
# ---------------------------------------------------------------------------

def test_interval_is_not_a_citation():
    lines = [_line("Values are normalized to the range [0, 1] as in prior work [3].", kind="body", y=0),
             _line("The second sentence follows here with words.", kind="body", y=10)]
    _, citations = build_sentences(lines)
    assert [c.labels for c in citations] == [["3"]]


def test_citations_in_tables_and_lists_are_collected():
    lines = [_line("ByteNet [18] 23.75 1.0", kind="table", y=0),
             _line("Commonsense: PIQA [4], SIQA [22]", kind="body", y=20)]
    _, citations = build_sentences(lines)
    assert sorted(label for c in citations for label in c.labels) == ["18", "22", "4"]


def _author_year_doc(*sentences):
    doc = text_doc(*sentences)
    doc.references = [
        Reference(label="1", raw="Smith, J., 2010. A.", authors=["Smith, J."], year="2010", location=LOC, numbered=False),
        Reference(label="2", raw="Jones, K., 2012. B.", authors=["Jones, K."], year="2012", location=LOC, numbered=False),
        Reference(label="3", raw="张三, 2020. C.", authors=["张三"], year="2020", location=LOC, numbered=False),
    ]
    return doc


def test_author_year_citations():
    doc = _author_year_doc("As shown by Smith et al. (2010) and in (张三等, 2020), the effect is large.")
    findings = by_reason(run(doc, "numbering"), "reference_not_cited")
    assert [f.title for f in findings] == ["参考文献“Jones, K.（2012）”在正文中没有被引用"]
    assert by_reason(run(_author_year_doc("No author names appear here at all."), "numbering"),
                     "reference_not_cited") == []        # 一条都对不上：多半是解析问题，不判断


def test_numbered_refs_without_any_bracket_citation_not_flagged():
    doc = text_doc("Superscript citations¹² cannot be parsed as brackets.")
    doc.references = [Reference(label=str(i), raw=f"[{i}] X.", location=LOC) for i in (1, 2, 3)]
    assert by_reason(run(doc, "numbering"), "reference_not_cited") == []


# ---------------------------------------------------------------------------
# 编号：罗马数字
# ---------------------------------------------------------------------------

def test_roman_table_labels():
    from paper_audit.checks.numbering import extract_mentions
    from paper_audit.models import Table
    assert canonical_label("IV") == "4" and canonical_label("2.1") == "2-1"
    assert extract_mentions("as summarized in Tables I–III and Table IV") == [
        ("table", "1-3", []), ("table", "4", [])]
    tables = [Table(label=str(i), caption=f"Table {i}", location=LOC) for i in (1, 2, 3, 4)]
    doc = text_doc("The sites are listed in Tables I–III and evaluated in Table IV.", tables=None)
    doc.tables = tables
    findings = run(doc, "numbering")
    assert [f.reason_code for f in findings if f.status != Status.NOT_ASSESSABLE] == []


# ---------------------------------------------------------------------------
# 结果一致性：本文方法的名字、指标方向、小数、表注中的指标
# ---------------------------------------------------------------------------

DETECT = [["检测器名称", "实际虚警率", "检测概率"], ["MFF", "0.0004", "0.9870"], ["CA-CFAR", "0.0083", "0.9265"],
          ["SO-CFAR", "0.0225", "0.9588"]]


def _rc(*sentences, tables=(DETECT,)):
    doc = text_doc("本文提出一种多特征融合（MFF）检测器。", *sentences, tables=[list(t) for t in tables])
    return run(doc, "result_consistency")


def test_proposed_method_name_and_lower_is_better():
    assert _rc("所提MFF检测器的检测概率为0.9870，高于其他检测器；实际虚警率为0.0004，在所有检测器中最低。") == []
    found = _rc("所提MFF检测器的实际虚警率在所有检测器中最低。",
                tables=([["检测器名称", "实际虚警率"], ["MFF", "0.0090"], ["CA-CFAR", "0.0083"], ["SO-CFAR", "0.0225"]],))
    assert [f.title for f in found] == ["“在 实际虚警率 上最优”与表 1不符：实际虚警率 上 CA-CFAR（0.0083）低于本文方法（0.0090）"]


def test_decimal_claims_compared():
    found = by_reason(_rc("所提MFF检测器的检测概率为0.9780。"), "text_table_mismatch")
    assert [f.computation for f in found] == ["表 1 中 MFF / 检测概率 = 0.9870，文中为 0.9780"]
    assert by_reason(_rc("所提MFF检测器的检测概率达到98.70%。"), "text_table_mismatch") == []   # 0.987 与 98.70% 一致


def test_metric_named_only_in_caption():
    t = [["检测器名称", "HH", "HV"], ["MFF", "0.0014", "0.0016"], ["MDCCNN", "0.0047", "0.0012"]]
    doc = text_doc("本文提出一种多特征融合（MFF）检测器。", "所提MFF检测器在两种极化下的平均实际虚警率均为最低。", tables=[t])
    doc.tables[0].caption = "表 1 不同检测器在不同极化数据上的平均实际虚警率"
    found = run(doc, "result_consistency")
    assert [f.computation for f in found] == ["表 1 中 HV：MDCCNN = 0.0012，MFF = 0.0016"]


def test_proposed_method_in_several_rows_is_skipped():
    t = [["Model", "Dataset", "Complex"], ["EDD", "PTN", "88.7"], ["TableFormer", "PTN", "95.0"],
         ["TableFormer", "FTN", "96.0"]]
    doc = text_doc("We propose TableFormer, a transformer model.", "TableFormer outperforms all methods on every dataset.",
                   tables=[t])
    assert by_reason(run(doc, "result_consistency"), "superlative_contradicted") == []


# ---------------------------------------------------------------------------
# 表格数值格式
# ---------------------------------------------------------------------------

def test_table_number_malformed():
    t = [["方法", "VH"], ["MFF", "1.0000"], ["三特征", "08630"], ["SVM", "0.7761"], ["CNN", "0.9100"]]
    found = by_reason(run(text_doc("占位句子。", tables=[t]), "numeric_accuracy"), "table_number_malformed")
    assert [f.title for f in found] == ["表 1 “三特征 / VH” 的 “08630” 格式异常，疑似应为 0.8630"]
    ok = [["方法", "数量"], ["A", "0120"], ["B", "1200"], ["C", "300"], ["D", "45"]]   # 整数列不判断
    assert by_reason(run(text_doc("占位句子。", tables=[ok]), "numeric_accuracy"), "table_number_malformed") == []


# ---------------------------------------------------------------------------
# 批量评测的异常提示
# ---------------------------------------------------------------------------

def test_suspicious_sentence_rule():
    from paper_audit.evaluate import _suspicious_sentence
    english = "word " * 100                      # 500 字符的正常英文长句
    assert not _suspicious_sentence(english)
    assert _suspicious_sentence("中文" * 200)
    assert _suspicious_sentence("MFF 1.0000 1.0000 1.0000 1.0000 三特征 0.6465 0.8620 0.5848 0.8630 支持向量机 "
                                "0.6767 0.7673 0.6053 0.7761 MDCCNN 0.8224 0.8998 0.8217 0.9100")     # 混进句子的表格
