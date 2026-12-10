"""第四轮：在 88 篇论文（中英文期刊、会议、学位论文模板、杂志）上批量运行发现的问题，对应规则的小测试。

整篇论文的回归见 test_real_radar_paper.py；这里每条用构造的数据单独验证一个规则，
注释里写明是在哪类论文上发现的。
"""

import pytest

from paper_audit.models import Location, Status
from paper_audit.parser.layout import _drop_running_lines, _Frag, _invisible, _Row
from paper_audit.parser.references import REF_START_RE, author_surname, parse_reference
from paper_audit.parser.regions import match_caption, mark_regions
from paper_audit.parser.sentences import build_sentences

from .conftest import run, text_doc

LOC = Location(page=1, bboxes=[(0, 0, 10, 10)])


def _row(text, x0, y0, x1, size=9.0):
    return _Row(frags=[_Frag(text=text, bbox=(x0, y0, x1, y0 + size), size=size, bold=False)])


def _line(text, block, y, size=10.0, page=1, x0=50, x1=500, bold=False):
    from paper_audit.models import Line
    return Line(text=text, page=page, bbox=(x0, y, x1, y + size), block=block, size=size, bold=bold)


# ---------------------------------------------------------------------------
# 版面
# ---------------------------------------------------------------------------

def test_two_line_running_header_removed():
    # ACM 模板奇数页页眉两行：“Paper Plain: …with Natural Language” / “Processing    31”，第二行混入参考文献会截断参考文献表
    pages = []
    for n in (29, 31, 33):
        pages.append([_row("Paper Plain: Making Medical Research Papers Approachable with Natural Language", 73, 68, 481),
                      _row(f"Processing {n}", 73, 79, 502),
                      _row("[20] Peter Brusilovsky and Leonid Pesin. 1998. Adaptive Navigation Support.", 77, 120, 502, 7),
                      _row("[21] Yixin Cao, Ruihao Shui. 2020. Expertise Style Transfer.", 77, 130, 502, 7)])
    _drop_running_lines(pages, [792.0] * 3)
    assert all([r.text() for r in rows] == ["[20] Peter Brusilovsky and Leonid Pesin. 1998. Adaptive Navigation Support.",
                                            "[21] Yixin Cao, Ruihao Shui. 2020. Expertise Style Transfer."] for rows in pages)


def test_invisible_white_boxes_are_not_figures():
    # 杂志在每栏文字后画白色填充、无描边的矩形；被当成图会吞掉整栏文字（包括 “References” 标题）
    assert _invisible({"fill": (1.0, 1.0, 1.0), "color": None, "width": None})
    assert not _invisible({"fill": (0.2, 0.4, 0.8), "color": None, "width": None})     # 柱状图的色块
    assert not _invisible({"fill": (1.0, 1.0, 1.0), "color": (0, 0, 0), "width": 0.5})  # 有描边的方框


def test_headingless_layout_falls_back_to_body():
    # 没有 “Abstract” 字样、也没有章节标题（杂志文章）：原来全文停在 front，一句正文都不切
    lines = [_line("Adapting Open Information Extraction", 0, 60, size=24, bold=True),
             _line("Information extraction has leaned heavily on human reading, see Figure 1.", 1, 120),
             _line("Our system achieves precision over 0.90 from as few as eight examples.", 2, 140)]
    mark_regions(lines, 10.0)
    assert [ln.kind for ln in lines] == ["front", "body", "body"]


def test_footnote_lines_keep_citations():
    # 页底脚注里的引用（“(Harvard, 2016; UMGC, 2020)”“[12]”）要算；脚注不进入正文句子
    lines = [_line("1 Introduction", 0, 100, bold=True, size=12),
             _line("We study fair use of copyrighted text in summarization datasets.", 1, 130),
             _line("1 See the guidance on fair use [12] for details.", 2, 740, size=8)]
    mark_regions(lines, 10.0, {1: 792.0})
    assert lines[2].kind == "footnote"
    sentences, citations = build_sentences(lines)
    assert not any("fair use [12]" in s.text for s in sentences)
    assert [c.labels for c in citations] == [["12"]]


def test_publications_list_after_references_is_back_matter():
    # 学位论文参考文献后的 “1.2 成果简介” 中的 [1]…[n] 是作者自己的论文列表，不是引用
    lines = [_line("参考文献", 0, 100, bold=True, size=12), _line("[1] KNUTH D E. The TEX Book[M]. 1989.", 1, 120),
             _line("[2] 阎真. 沧浪之水[M]. 2001.", 2, 135), _line("1.2 成果简介", 3, 160, bold=True, size=12),
             _line("[1] Yang Y, Ren T L. Miniature microphone[J]. 2003.", 4, 180)]
    mark_regions(lines, 10.0)
    assert [ln.kind for ln in lines] == ["heading", "references", "references", "back", "back"]


# ---------------------------------------------------------------------------
# 参考文献
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text, starts", [
    ("24. Øvretveit J: Formulating a health quality improvement strategy.", True),     # BMC：作者名以 Ø 开头
    ("12. van der Maaten L, Hinton G. Visualizing data using t-SNE.", True),
    ("3. 2019, 45(2): 12-15.", False),                                                  # 续行开头的数字
])
def test_numbered_reference_start(text, starts):
    assert bool(REF_START_RE.match(text)) is starts


@pytest.mark.parametrize("raw, first_year, year", [
    ("Asli Celikyilmaz, Elizabeth Clark. 2020. Evaluation of text generation. arXiv preprint arXiv:2006.14799.",
     True, "2020"),                                                                     # arXiv 编号不是年份
    ("Tom Brown, Benjamin Mann. 2020. Language models are few-shot learners. In NeurIPS, pages 1877–1901.",
     True, "2020"),                                                                     # 页码范围不是年份
    ("达尔文. 1896. 同种植物的不同花型. 第二版. 叶笃庄译. 1996. 北京: 科学出版社.", True, "1896"),  # 著者-出版年制取第一个
    ("[3] 郭子薰, 水鹏朗. 海面小目标检测[J]. 雷达学报, 2020, 9(4): 654–663.", False, "2020"),
    ("邱泽奇，n.d.．建构与分化[C]．中国社会学学术讨论会，1996，北京．", True, "n.d."),
    ("Ratliff, N. D., Bagnell, J. A. 2006. Maximum margin planning.", True, "2006"),     # “N. D.” 是名字缩写
])
def test_reference_year(raw, first_year, year):
    assert parse_reference(raw, "1", LOC, first_year=first_year).year == year


def test_book_with_only_year_has_no_venue():
    # 专著只有 “2026. DOI: …” 时，不能把年份当成出版者，否则引用信息核查会误报“发表来源不一致”
    ref = parse_reference("[22]李毅芃. 错位的时间: 为什么我们总是来不及[M]. 2026. "
                          "DOI: 10.5281/zenodo.23217100.", "22", LOC)
    assert ref.year == "2026" and ref.venue == ""


@pytest.mark.parametrize("name, surname", [
    ("Peebles P Z Jr", "Peebles"), ("Smith, J., Jr.", "Smith"), ("Kaiming He", "He"), ("HE K", "HE"),
])
def test_author_surname_suffix(name, surname):
    assert author_surname(name) == surname


def test_author_year_citations_with_numbered_list():
    # 参考文献表带编号（[1] KNUTH D E…），正文却用著者-出版年引用：按著者和年份核对，不报“从未被引用”
    from paper_audit.models import PaperDoc, Reference, Sentence
    refs = [Reference(label=str(i), raw=raw, authors=[a], year=y, location=LOC, numbered=True)
            for i, (raw, a, y) in enumerate([("[1] KNUTH D E. The TEX Book[M]. 1989.", "KNUTH D E", "1989"),
                                             ("[2] 阎真. 沧浪之水[M]. 2001.", "阎真", "2001"),
                                             ("[3] 班固. 苏武传[G]. 1998.", "班固", "1998")], start=1)]
    s = Sentence(id="s-1", text="看看这个例子(Knuth, 1989)，还有这些(阎真, 2001)。", kind="body", section="", location=LOC)
    doc = PaperDoc(filename="x.pdf", page_count=1, sentences=[s], references=refs)
    titles = [f.title for f in run(doc, "numbering") if f.status != Status.NOT_ASSESSABLE]
    assert titles == ["参考文献“班固（1998）”在正文中没有被引用"]


# ---------------------------------------------------------------------------
# 图表编号
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("sentence", [
    "Their implementation [9, Table 6b] has a throughput of less than 150 documents.",   # 被引文献的表
    "This follows earlier results (Smith et al., 2020, Fig. 3).",
    "As shown in Table 1, S2ORC provides substantially more full text papers.",         # S2ORC 不是编号
])
def test_mentions_that_are_not_this_papers_objects(sentence):
    from paper_audit.models import Table
    doc = text_doc(sentence, tables=[[["a", "b"], ["x", "1"]]])
    titles = [f.title for f in run(doc, "numbering") if f.status != Status.NOT_ASSESSABLE]
    assert not any("不存在" in t for t in titles), titles


def test_footnote_mark_after_figure_label():
    # “… are reported in Figure 8.⁵ We fit …”：脚注上标抽取后变成 “Figure 8.5”
    from paper_audit.models import Figure
    figs = [Figure(label=str(i), caption=f"Figure {i}", location=LOC) for i in range(1, 9)]
    doc = text_doc("Estimates for each strategy are reported in Figure 8.5 We fit one model per task.",
                   "Figures 1–7 show the interface.", figures=figs)
    titles = [f.title for f in run(doc, "numbering") if f.status != Status.NOT_ASSESSABLE]
    assert titles == []


def test_body_line_starting_with_table_label_is_not_caption():
    assert match_caption("Table 5.3, surpassing the best unsupervised result") is None
    assert match_caption("Table 5. Results on the test set") == ("table", "5")


def test_chinese_caption_adverb_requires_verb():
    # “地名”“各地”“城市地图”是名词，不是“状语 + 动词”，不能因此把整条表注当成正文
    assert match_caption("表8六县驿铺地名保留率（截面）") == ("table", "8")
    assert match_caption("表1各地数据") == ("table", "1")
    assert match_caption("图6城市地图") == ("figure", "6")
    assert match_caption("图8直观地展示了结果") is None
    assert match_caption("表3清楚地表明了差异") is None
    assert match_caption("表4相应地调整了参数") is None


def test_missing_table_with_caption_line_is_not_confirmed():
    """解析器漏掉表注时，编号核查找到原文表注行就不能再给“确认问题”。"""
    from paper_audit.models import Line, Page, PaperDoc, Sentence, Table

    loc = Location(page=1, bboxes=[(0, 0, 100, 10)])
    caption = Line(text="表8六县驿铺地名保留率（截面）", page=1, bbox=(0, 100, 200, 110), block=1)
    mention = Sentence(id="s-1", text="结果见表8。", kind="body", section="", location=loc)
    table1 = Table(label="1", caption="表 1", location=loc, rows=[["A", "B"], ["1", "2"]], page=1)
    doc = PaperDoc(filename="synthetic.pdf", page_count=1, sentences=[mention], tables=[table1],
                   pages=[Page(number=1, width=595, height=842, lines=[caption])])

    missing = [f for f in run(doc, "numbering") if f.reason_code == "table_number_missing"]
    assert missing and missing[0].status == Status.NOT_ASSESSABLE


def test_figure_content_discussed_without_number_is_not_reported():
    """正文没写“图1”，但同一页在讨论图的内容（关键词重合）时，不再报“未提及”。"""
    from paper_audit.models import Figure, PaperDoc, Sentence

    fig = Figure(label="1", caption="GEPF三层模型：底层G/P、中层E、上层F",
                 location=Location(page=1, bboxes=[(0, 300, 10, 310)]))
    s = Sentence(id="s-1", text="GEPF三层模型由底层、中层和上层构成，分别对应不同的时间尺度。",
                 kind="body", section="", location=LOC)
    doc = PaperDoc(filename="x.pdf", page_count=1, figures=[fig], sentences=[s])
    assert not [f for f in run(doc, "numbering") if f.reason_code == "figure_not_mentioned"]


def test_figure_without_content_discussion_is_still_reported():
    from paper_audit.models import Figure, PaperDoc, Sentence

    fig = Figure(label="1", caption="GEPF三层模型：底层G/P、中层E、上层F",
                 location=Location(page=1, bboxes=[(0, 300, 10, 310)]))
    s = Sentence(id="s-1", text="本文研究无关内容。", kind="body", section="", location=LOC)
    doc = PaperDoc(filename="x.pdf", page_count=1, figures=[fig], sentences=[s])
    titles = [f.title for f in run(doc, "numbering") if f.reason_code == "figure_not_mentioned"]
    assert titles == ["图 1 在正文中没有被提及"]


def test_many_unmentioned_figures_are_aggregated():
    from paper_audit.models import Figure, PaperDoc

    figs = [Figure(label=str(i), caption=f"Figure {i}: pipeline", location=Location(page=i, bboxes=[(0, 300, 10, 310)]))
            for i in (1, 2, 3)]
    doc = PaperDoc(filename="x.pdf", page_count=3, figures=figs)

    findings = [f for f in run(doc, "numbering") if f.reason_code == "figure_not_mentioned"]
    assert len(findings) == 1
    assert "共 3 个" in findings[0].title and len(findings[0].evidence) == 3


def test_many_unmentioned_tables_are_aggregated():
    from paper_audit.models import PaperDoc, Table

    tables = [Table(label=str(i), caption=f"Table {i}", location=Location(page=i, bboxes=[(0, 300, 10, 310)]),
                    rows=[["Method", "Score"], ["Ours", "1.0"]])
              for i in (1, 2)]
    doc = PaperDoc(filename="x.pdf", page_count=2, tables=tables)

    findings = [f for f in run(doc, "numbering") if f.reason_code == "table_not_mentioned"]
    assert len(findings) == 1
    assert "共 2 个" in findings[0].title and len(findings[0].evidence) == 2


def test_appendix_objects_not_reported_as_unmentioned():
    from paper_audit.models import Figure, PaperDoc, Reference, Sentence
    ref = Reference(label="1", raw="[1] A. B. 2020.", location=Location(page=5, bboxes=[(0, 100, 10, 110)]))
    figs = [Figure(label="1", caption="Figure 1", location=Location(page=2, bboxes=[(0, 300, 10, 310)])),
            Figure(label="2", caption="Figure 2", location=Location(page=3, bboxes=[(0, 300, 10, 310)])),
            Figure(label="9", caption="Figure 9", location=Location(page=7, bboxes=[(0, 300, 10, 310)]))]  # 附录
    s = Sentence(id="s-1", text="Figure 1 shows the pipeline [1].", kind="body", section="", location=LOC)
    doc = PaperDoc(filename="x.pdf", page_count=7, sentences=[s], references=[ref], figures=figs)
    titles = [f.title for f in run(doc, "numbering") if f.status != Status.NOT_ASSESSABLE]
    assert titles == ["图 2 在正文中没有被提及"]


# ---------------------------------------------------------------------------
# 结果比对
# ---------------------------------------------------------------------------

TABLE = [["Dataset", "COARSE", "FINE"], ["SQuALITY", "18.5", "6.8"], ["PubMed", "11.8", "7.3"], ["Average", "14.0", "7.8"]]


@pytest.mark.parametrize("sentences", [
    # 没识别出的表格内容拼成的“句子”
    ["Papers w/ PDF 28.9M (35.6%) Papers w/ bibliographies 27.6M (34.1%) Papers w/ GROBID full text 8.1M (10.0%) "
     "Papers w/ LaTeX 1.5M (1.8%) Papers w/ DOIs 52.2M (64.3%) PubMed 21.5M (26.5%)"],
    # 置信水平、p 值不是结果
    ["In PubMed COARSE has lower variance than FINE for f <= 0.3 with 95% confidence."],
    # “average” 是普通词，不是表中的 Average 汇总行
    ["FINE data leads to much narrower intervals (0.15 vs 0.35 average uncertainty)."],
    # 说的是图中的数
    ["In Figure 2, we plot the confidence intervals.", "On PubMed, FINE reaches 0.15 while COARSE reaches 0.35."],
])
def test_text_table_comparison_skips(sentences):
    doc = text_doc(*sentences, tables=[TABLE])
    titles = [f.title for f in run(doc, "result_consistency") if f.status != Status.NOT_ASSESSABLE]
    assert titles == []


def test_numeric_header_is_not_a_column_name():
    # 表格第一行其实是数据（“Children | 11.77 | 2.40 | …”），“2.40” 不能当列名去匹配正文 “95% CI 2.40 …”
    rows = [["Children", "11.77", "2.40", "21.15"], ["Adult", "15.11", "7.87", "22.35"]]
    doc = text_doc("The WMD of Hb for children was 11.77 g/l (95% CI 2.40 to 21.15 g/l).", tables=[rows])
    titles = [f.title for f in run(doc, "result_consistency") if f.status != Status.NOT_ASSESSABLE]
    assert titles == []
