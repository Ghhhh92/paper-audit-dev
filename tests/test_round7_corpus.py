"""第七轮扩面语料（跨学科 arXiv/PLOS/中文论文）测试发现的回归用例。

覆盖：PLOS 版式章节标题与图注、补充材料编号、图注跨块/跨页续行、分组子图标签、
带定位说明的文献引用、混合双栏页面阅读顺序、千分位占比、统计检验量/百分比与人数表格的区分。
"""

from paper_audit.checks.base import CheckContext
from paper_audit.checks.numbering import NumberingCheck, extract_mentions
from paper_audit.checks.numeric_accuracy import COUNT_PERCENT_RE, NumericAccuracyCheck
from paper_audit.models import Line
from paper_audit.parser import objects, references, regions, sentences
from paper_audit.parser.layout import _Frag, _Row, _reading_order
from paper_audit.parser.objects import _equations, _subfigure_labels, build_objects
from paper_audit.parser.regions import _caption_continuation, _is_footnote

from .conftest import run, text_doc


def _line(text, *, page=1, y=100, x=50, w=300, block=1, kind="body", size=10):
    return Line(text=text, page=page, bbox=(x, y, x + w, y + size), block=block, kind=kind, size=size)


# ---- 解析器：参考文献标题、补充材料图注、图注续行、子图标签 --------------------------------

def test_reference_heading_with_pipe_separator_and_chinese_colon():
    for heading in ("7 | References", "参考文献:"):
        lines = [
            Line(text=heading, page=1, bbox=(50, 100, 200, 112), block=1, size=12, bold=True),
            _line("[1] 张三. 测试文献[J]. 期刊, 2020, 1(2): 1-2.", y=116, block=2),
        ]
        regions.mark_regions(lines, 10, {1: 800})
        assert lines[0].kind == "heading"
        assert lines[1].kind == "references"
        parsed = references.parse_references(lines)
        assert len(parsed) == 1 and parsed[0].label == "1"


def test_plos_supplementary_captions_and_inline_mentions():
    assert regions.match_caption("S1 Fig. Expression of RSAD2.") == ("figure", "S1")
    assert regions.match_caption("S2 Table. Full search strategy.") == ("table", "S2")
    figs, tabs, _ = build_objects([
        _line("S1 Fig. Expression of RSAD2.", y=100, block=1, kind="caption"),
        _line("S2 Table. Full search strategy.", y=120, block=2, kind="caption"),
    ])
    assert [f.label for f in figs] == ["S1"] and [t.label for t in tabs] == ["S2"]
    assert ("table", "S8", []) in extract_mentions("Country trajectories are shown in Fig 3B and S8 Table.")
    assert ("table", "S1", []) in extract_mentions("The strategy is provided (S1 Table).")


def test_table_number_with_supplementary_alias_maps_to_s_label():
    # “provided in Table 3 (S1 Table)”：表 3 是引用者给补充表 S1 的编号，不应该报“表 3 不存在”
    assert extract_mentions("The search strategies are provided in Table 3 (S1 Table).") == [
        ("table", "S1", [])]


def test_plos_subfigure_groups_and_comma_style_caption_labels():
    caption = (
        "Fig 6. Knockdown effects. (A) Scores. (B) Enrichment. (C) Blot. (D) mRNA. (E) Growth. "
        "(F) Migration. (G, H) Western blotting in aorta (G) and liver (H). (H, I) Total p65 and phospho-p65."
    )
    labels = _subfigure_labels(caption)
    assert labels == [chr(ord("a") + i) for i in range(9)]
    caption2 = (
        "Fig 4. tlr3 deficiency. a, c Immunofluorescence images. b, d Immune cell infiltration. "
        "e, f Quantitative real-time PCR. g GSEA enrichment plots. h GSEA enrichment plots."
    )
    assert _subfigure_labels(caption2) == [chr(ord("a") + i) for i in range(8)]


def test_caption_continuation_across_block_and_page():
    prev = _line("Fig 5. First line of a caption", page=1, y=700, x=36, w=520, block=1, kind="caption", size=8)
    same_page = _line("second line continuing the caption, (L) Panel L.", page=1, y=709, x=36, w=520,
                      block=2, kind="body", size=8)
    assert _caption_continuation(prev, same_page, {1: 800})
    next_page = _line("heterogeneity. (L) Panel L. (M) Panel M.", page=2, y=95, x=36, w=520,
                      block=3, kind="body", size=8)
    assert _caption_continuation(prev, next_page, {1: 792, 2: 792})
    middle = _line("body text at page middle", page=2, y=400, x=36, w=520, block=4, kind="body", size=10)
    assert not _caption_continuation(prev, middle, {1: 792, 2: 792})
    doi = _line("https://doi.org/10.1371/journal.pone.0364584.g005", page=1, y=709, x=36, w=520,
                block=2, kind="body", size=8)
    assert not _caption_continuation(prev, doi, {1: 800})


# ---- 公式、引用与版面 ---------------------------------------------------------------------

def test_equation_line_in_prose_block_and_small_font_bottom_line():
    eq7 = _line("hjhj′(h∅+ hjj′) −h∅hjj′(hj + hj′) = 0, (7)", block=1, y=100)
    prose = _line("where the parameters satisfy the displayed identity and the remaining terms vanish", block=1, y=88)
    eq16 = _line("τslow ∼(β−βc)−1. (16)", block=2, y=740, size=7.57)
    assert "7" in [e.label for e in _equations([prose, eq7])]
    assert _is_footnote(eq16, 10.0, {1: 792}) is False
    footnote = _line("Corresponding author. Email: someone@example.org", page=1, y=740, size=7.5)
    assert _is_footnote(footnote, 10.0, {1: 792}) is True


def test_citation_with_locator_words_counts_as_cited():
    line = _line(
        "The normalized version is in [22, Section 5.1], and Markov's inequality [23, Proposition 1.6.2] applies; "
        "see also [21, Section 4, Table 2].",
        y=100,
    )
    _, citations = sentences.build_sentences([line])
    cited = {label for c in citations for label in c.labels}
    assert {"21", "22", "23"} <= cited
    # 引用括号里的 “Table 2” 是别的文献里的表，不算本文的表格提及
    assert extract_mentions("The normalized version is in [21, Section 4, Table 2].") == []
    assert extract_mentions("Fig 7 in 17 supports this interpretation.") == []


def test_mixed_two_column_band_reads_left_then_right_before_spanning_text():
    def row(text, x0, x1, y):
        return _Row([_Frag(text, (x0, y, x1, y + 10), 10.0, False)])

    rows = []
    for i in range(3):
        rows.append(row(f"L{i + 1}", 50, 250, 100 + 12 * i))
        rows.append(row(f"R{i + 1}", 320, 550, 100 + 12 * i))
    for i in range(5):
        rows.append(row(f"S{i + 1}", 50, 550, 200 + 12 * i))
    ordered, _ = _reading_order(rows, page_width=600)
    texts = [r.text() for r, _col in ordered]
    assert texts == ["L1", "L2", "L3", "R1", "R2", "R3", "S1", "S2", "S3", "S4", "S5"]


def test_front_matter_citations_count_for_author_year_references():
    # 首页“编者按”里的 (Kennedy & Norman, 2005) 不应导致参考文献被报“未引用”
    from paper_audit.models import Page
    from paper_audit.parser import references as refs_mod
    doc = text_doc("正文。", kind="body")
    front = _line("编者按：本文理论框架可追溯至正念研究 (Kennedy & Norman, 2005)。",
                  page=1, y=60, kind="front", block=0)
    ref = _line("Kennedy, D., & Norman, C. (2005). What Don't We Know? Science, 309(5731), 75.",
                page=1, y=120, kind="references", block=99)
    doc.pages = [Page(number=1, width=600, height=800, lines=[front, ref])]
    doc.references = refs_mod.parse_references(doc.lines())
    doc.references[0].numbered = False
    out = NumberingCheck().run(CheckContext(doc=doc))
    assert not [f for f in out.findings if f.reason_code == "reference_not_cited"]


# ---- 数值核查与结果一致性 ----------------------------------------------------------------

def test_thousand_separator_count_not_split_in_ratio_checks():
    text = (
        "Bangladesh contributed a further 438,835 cases (8.6%), followed by Pakistan with 409,031 (8.0%), "
        "Sri Lanka with 89,598 (1.8%), Nepal with 74,000 (1.5%) and Afghanistan with 60,827 (1.2%)."
    )
    counts = [m.group("n") for m in COUNT_PERCENT_RE.finditer(text)]
    assert counts == ["409,031", "89,598", "74,000", "60,827"]
    assert NumericAccuracyCheck._find_total(text) is None
    findings = run(text_doc(text), "numeric_accuracy")
    assert not [f for f in findings if f.reason_code == "ratio_mismatch"]


def test_statistical_values_and_share_percent_not_compared_with_count_table():
    table = [["死因", "男性", "女性"], ["恶性肿瘤", "6059", "1750"]]
    sentences_text = [
        "性别对比显示，男性恶性肿瘤死亡率显著高于女性（χ²值为241.00，统计学上P值小于0.01）。",
        "肺癌居男性恶性肿瘤死亡首位，占据了男性因恶性肿瘤死亡总数的81.37%。",
    ]
    for sentence in sentences_text:
        findings = run(text_doc(sentence, tables=[table]), "result_consistency")
        assert not [f for f in findings if f.reason_code == "text_table_mismatch"], sentence
    # 表头明确是百分比/准确率时，整数单元格（85%）仍然正常参与比较
    ok = run(text_doc("Drug A achieved 85% accuracy.",
                      tables=[[["Method", "Accuracy (%)"], ["Drug A", "85"]]]),
             "result_consistency")
    assert not [f for f in ok if f.reason_code == "text_table_mismatch"]
    bad = run(text_doc("Drug A achieved 95% accuracy.",
                       tables=[[["Method", "Accuracy (%)"], ["Drug A", "85"]]]),
              "result_consistency")
    assert [f for f in bad if f.reason_code == "text_table_mismatch"]


def test_hyphenated_task_name_is_not_map_metric():
    # Stable Diffusion 表头 “Semantic-Map-to-Image” 不是指标 mAP，不能拿 16384/1000/128 去套 0–100 范围
    table = [["Task", "Text-to-Image", "Semantic-Map-to-Image"],
             ["|Z|", "8192", "16384"],
             ["Diffusion steps", "1000", "1000"]]
    findings = run(text_doc("Table 1 lists hyperparameters.", tables=[table]), "numeric_accuracy")
    assert not [f for f in findings if f.reason_code == "value_out_of_bounds"]
    # 真正的 mAP 列仍检查取值范围
    bad = run(text_doc("Table 1 lists results.", tables=[[["Method", "mAP"], ["Ours", "105"]]]),
              "numeric_accuracy")
    assert [f for f in bad if f.reason_code == "value_out_of_bounds"]


def test_gender_grouped_rows_compare_with_matching_gender():
    # 第一列合并单元格：Environment 下分 Male/Female 两行，不能把 Female 的均值只和 Male 行比
    table = [
        ["Factors", "Gender", "N", "Mean", "Std. Deviation", "p-value"],
        ["Environment", "Male", "200", "3.2595", ".76606", ".007"],
        ["", "Female", "200", "3.4515", ".64019", ""],
        ["Benefits", "Male", "200", "3.5230", ".85987", ".026"],
        ["", "Female", "200", "3.6895", ".60421", ""],
    ]
    sentence = (
        "Results show that female students had better agreement with the blended environment "
        "(Mean = 3.4515, SD = .64019) while male students had less agreement with the blended "
        "environment (Mean = 3.2595, SD = .76606), (p-value = .007 < .05 level)."
    )
    findings = run(text_doc(sentence, tables=[table]), "result_consistency")
    assert not [f for f in findings if f.reason_code == "text_table_mismatch"]


def test_of_count_with_percent_is_not_denominator():
    # “rate of 785 (65.4%)” 里的 785 是分子，不是 785 人的总数
    text = "The questionnaire was distributed to 1,200 students, with a final participation rate of 785 (65.4%)."
    assert NumericAccuracyCheck._find_total(text) is None
    findings = run(text_doc(text), "numeric_accuracy")
    assert not [f for f in findings if f.reason_code == "ratio_mismatch"]