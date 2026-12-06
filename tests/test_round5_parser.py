"""第五轮解析器改进的回归测试（对应 docs/parser-improvement-options.md 的 A1–A5 与原文证据复核）。

每条用构造的数据单独验证一个规则，注释里写明在哪类论文上发现。
整篇论文的批量对比用 python -m paper_audit.regress（T18）。
"""

from types import SimpleNamespace

from paper_audit.models import Citation, Equation, Figure, Line, Location, Page, PaperDoc, Sentence, Status, Table
from paper_audit.parser.layout import (_continues_column, _Frag, _line_number_spans, _merge_rows, _Row,
                                       _three_columns)
from paper_audit.parser.objects import _equations, _merge_stacked, assign_tables
from paper_audit.parser.references import parse_reference, parse_references
from paper_audit.parser.regions import is_heading, mark_regions, match_caption
from paper_audit.parser.sentences import drop_numeric_intervals

from .conftest import by_reason, run

LOC = Location(page=1, bboxes=[(0, 0, 100, 10)])


def _line(text, block, y, size=10.0, page=1, x0=50, x1=500, bold=False, kind="body"):
    return Line(text=text, page=page, bbox=(x0, y, x1, y + size), block=block, size=size, bold=bold, kind=kind)


def _doc(sentences, lines, **objects) -> PaperDoc:
    sents = [Sentence(id=f"s-{i + 1}", text=t, kind="body", section="", location=LOC) for i, t in enumerate(sentences)]
    return PaperDoc(filename="synthetic.pdf", page_count=1, sentences=sents,
                    pages=[Page(number=1, width=600, height=800, lines=lines)], **objects)


# ---------------------------------------------------------------------------
# 原文证据复核：断言“不存在”之前回到全文文字再查一遍
# ---------------------------------------------------------------------------

def test_missing_figure_with_caption_in_raw_text_is_parse_miss():
    # Grobid_1：“Table 1 Name and Description of Bins” 被当成正文，解析结果里没有表 1
    lines = [_line("As shown in Figure 3, the error decreases.", 0, 100),
             _line("Figure 3: Training loss over epochs", 1, 300)]          # 图注被误判成正文
    doc = _doc(["As shown in Figure 3, the error decreases."], lines,
               figures=[Figure(label="1", caption="Figure 1: Overview", location=LOC)])
    found = by_reason(run(doc, "numbering"), "figure_number_missing")
    assert len(found) == 1 and found[0].status == Status.NOT_ASSESSABLE
    assert "Figure 3: Training loss" in found[0].message


def test_equation_line_ending_with_comma_is_evidence_but_mention_is_not():
    # grobid_0807：公式行 “κρ(r, t)c2 = 2M′(r)R2(r, t)R′(r, t), (6)” 以逗号结尾，原来被当成 “(5), (6)” 式的提及
    lines = [_line("The mass function follows from Eq. (6) and Eq. (7).", 0, 100),
             _line("κρ(r, t)c2 = 2M′(r)R2(r, t)R′(r, t), (6)", 1, 200, x0=130)]
    sentence = "The mass function follows from Eq. (6) and Eq. (7)."
    doc = _doc([sentence], lines, equations=[Equation(label="5", location=LOC)])
    found = {f.title: f.status for f in by_reason(run(doc, "numbering"), "equation_number_missing")}
    assert found["正文提到的公式 (6) 不存在"] == Status.NOT_ASSESSABLE      # 原文有 “…, (6)” 这一行
    assert found["正文提到的公式 (7) 不存在"] == Status.CONFIRMED           # 原文没有以 (7) 结尾的公式行


def test_footnote_marker_after_table_number():
    # olm_overrun：“shown in Table 1.28” 是 “Table 1.” 后面紧跟上标脚注号 28
    sentence = "Thus, the possible operator specifiers are shown in Table 1.28"
    doc = _doc([sentence], [_line(sentence, 0, 100)],
               tables=[Table(label="1", caption="Table 1. Operators", location=LOC, page=1)])
    findings = run(doc, "numbering")
    assert not by_reason(findings, "table_number_missing")
    assert not by_reason(findings, "table_not_mentioned")


def test_scanned_document_confirmed_becomes_suspected():
    # ZNC-1988：整页扫描图像 + OCR 文字层，图注常漏识别
    sentence = "The result of these calculations is summarized in Fig. 3."
    doc = _doc([sentence], [_line(sentence, 0, 100)],
               figures=[Figure(label="1", caption="Fig. 1. Setup", location=LOC)])
    doc.pages[0].scanned = True
    found = by_reason(run(doc, "numbering"), "figure_number_missing")
    assert found and found[0].status == Status.SUSPECTED and "扫描件" in found[0].message


# ---------------------------------------------------------------------------
# A1 表格与表注配对
# ---------------------------------------------------------------------------

def _raw(bbox):
    return SimpleNamespace(bbox=bbox)


def test_caption_keeps_its_own_table_when_next_caption_is_closer():
    # discoverworld：表 4 的表体离表 5 的表注只有 22 pt，按间距贪心时表 5 抢走表 4 的表、表 4 落空
    captions = [(108, 78, 506, 98), (108, 474, 505, 494)]
    tables = [_raw((120, 164, 492, 452)), _raw((149, 550, 463, 644))]
    assert assign_tables(captions, tables) == {0: 0, 1: 1}


def test_captions_below_tables_pair_upwards():
    # IEEE/CVPR 排版：表注在表格下方，前一个表注不能抢走后一个表注上方的表
    captions = [(100, 210, 500, 220), (100, 520, 500, 530)]
    tables = [_raw((100, 100, 500, 200)), _raw((100, 300, 500, 510))]
    assert assign_tables(captions, tables) == {0: 0, 1: 1}


def test_stacked_table_fragments_are_merged():
    class Part:
        def __init__(self, bbox, rows):
            self.bbox, self.rows, self.row_count, self.col_count = bbox, rows, len(rows), 1

        def extract(self):
            return [["x"]] * len(self.rows)

    merged = _merge_stacked([Part((100, 100, 500, 200), [1, 2, 3]), Part((100, 205, 500, 260), [4, 5])])
    assert len(merged) == 1 and merged[0].row_count == 5 and tuple(merged[0].bbox) == (100, 100, 500, 260)


# ---------------------------------------------------------------------------
# 版面：审稿版行号、三栏、栏末正文行
# ---------------------------------------------------------------------------

def _span(text, x0, y0, x1, size=10.0):
    return {"text": text, "bbox": (x0, y0, x1, y0 + size), "size": size, "flags": 0, "font": "Times"}


def _page_dict(spans_per_line):
    return {"blocks": [{"type": 0, "lines": [{"spans": spans, "bbox": spans[0]["bbox"], "dir": (1, 0)}
                                              for spans in spans_per_line]}]}


def test_review_line_numbers_are_removed():
    # ICLR 审稿版：页边每行一个行号，原来每个行号都成了单独一行，段落、参考文献全部切碎
    pages = []
    for p in range(2):
        rows = []
        for i in range(30):
            y = 80 + 12 * i
            rows.append([_span(f"{p * 30 + i:03d}", 73, y, 86, 8)])
            rows.append([_span("Body text of the paper goes on in this line.", 108, y, 504)])
        pages.append(_page_dict(rows))
    drop = _line_number_spans(pages)
    assert all(len(d) == 30 for d in drop)


def test_table_index_column_is_not_line_numbers():
    # 表格的序号列被表头、表注横向盖住，不是页边行号
    pages = []
    for _ in range(2):
        rows = [[_span("Table 1: Results of all twenty runs", 60, 60, 400)]]
        for i in range(20):
            rows.append([_span(str(i + 1), 62, 80 + 12 * i, 70), _span("0.91 0.88 0.93", 120, 80 + 12 * i, 300)])
        pages.append(_page_dict(rows))
    assert all(not d for d in _line_number_spans(pages))


def _frag_row(text, x0, y0, x1, size=9.0):
    return _Row([_Frag(text=text, bbox=(x0, y0, x1, y0 + size), size=size, bold=False)])


def test_three_column_reading_order():
    # AI Magazine：三栏排版按双栏处理时中栏被当成跨栏内容，与左栏逐行交错
    rows = []
    for i in range(5):
        y = 100 + 10 * i
        rows += [_frag_row(f"left {i} text of the column", 51, y, 213),
                 _frag_row(f"middle {i} text of the column", 225, y, 387),
                 _frag_row(f"right {i} text of the column", 402, y, 564)]
    ordered, _ = _three_columns(rows, 621)
    texts = [r.text() for r, _ in ordered]
    assert texts[:5] == [f"left {i} text of the column" for i in range(5)]
    assert texts[5:10] == [f"middle {i} text of the column" for i in range(5)]


def test_three_column_gutters_split_rows():
    frags = []
    for i in range(4):
        y = 100 + 10 * i
        frags += [_Frag(f"left column words {i}", (51, y, 213, y + 9), 9.0, False),
                  _Frag(f"middle column words {i}", (225, y, 387, y + 9), 9.0, False),
                  _Frag(f"right column words {i}", (395, y, 564, y + 9), 9.0, False)]
    rows = _merge_rows(frags, 621)
    assert len(rows) == 12                         # 中栏与右栏只隔 8 pt，也不能并成一行


def test_column_end_line_repeated_on_pages_is_kept():
    # ACL：参考文献栏末的 “Linguistics.” 在几页上文字相同，原来被当成页脚删掉，条目被截断
    rows = [_frag_row("6470–6484, Online. Association for Computational", 317, 751, 524, 10.0),
            _frag_row("Linguistics.", 317, 762, 364, 10.0)]
    assert _continues_column(rows[1], rows, "bottom", set())


# ---------------------------------------------------------------------------
# 区域：目录与正文同页、附录标题、小型大写标题、图注与正文
# ---------------------------------------------------------------------------

def test_contents_on_same_page_as_introduction():
    # grobid_0807：目录和引言在同一页，整页引言原来都被当成封面信息，[1]–[8] 引用全部丢失
    lines = [_line("Contents", 0, 60, bold=True, size=12),
             _line("1. Introduction 2", 1, 80, bold=True, size=12),
             _line("2. The Buchert scheme 4", 1, 95, bold=True, size=12),
             _line("1. Introduction", 2, 140, bold=True, size=12),
             _line("Accelerated expansion was originally motivated by supernova observations [1] and is", 3, 170, size=12)]
    mark_regions(lines, 12.0)
    assert lines[3].kind == "heading" and lines[4].kind == "body"


def test_appendix_heading_ends_references():
    # VGG / ICLR 模板：参考文献后面的 “A APPENDIX”“C PAPER REVISIONS” 被并进参考文献
    lines = [_line("References", 0, 60, bold=True, size=12),
             _line("Yoshua Bengio and Yann LeCun. Scaling learning algorithms towards AI. 2007.", 1, 80),
             _line("A APPENDIX", 2, 120, size=9.6),
             _line("You may include other additional sections here.", 3, 140)]
    mark_regions(lines, 10.0)
    assert [ln.kind for ln in lines] == ["heading", "references", "heading", "body"]


def test_small_caps_numbered_heading():
    assert is_heading(_line("4 CITATIONS, FIGURES, TABLES, REFERENCES", 0, 100, size=9.6), 10.0)
    assert not is_heading(_line("4 out of 5 runs, the loss diverged", 0, 100, size=9.6), 10.0)


def test_chinese_body_mentions_are_not_captions():
    # 雷达 JR22228、JR21011：正文句子被当成图注
    assert match_caption("图8直观地展示了这些模型的大致训练过程，可以看出") is None
    assert match_caption("图6(a)—图6(d)所示，限于篇幅，仅给出部分结果") is None
    assert match_caption("表2、表3分别列出了两组实验的结果") is None
    assert match_caption("图3 实验结果展示") == ("figure", "3")
    assert match_caption("图 4 雷达回波示意图（a）原始数据，（b）处理后") == ("figure", "4")


def test_table_caption_after_table_text_in_same_block():
    # Grobid_1：表注紧接表格文字、分在同一块，字号不同
    lines = [_line("1 Introduction", 0, 60, bold=True, size=12),
             _line("Supportability", 1, 158, size=7.4, x0=347, x1=391),
             _line("The ability to support install, configure,", 1, 162, size=7.4, x0=427, x1=551),
             _line("Table 1 Name and Description of Bins", 1, 173, size=8.0, x0=369, x1=495)]
    mark_regions(lines, 10.0)
    assert lines[3].kind == "caption"


# ---------------------------------------------------------------------------
# A3 参考文献条目
# ---------------------------------------------------------------------------

def _ref_line(text, block, y, x0=402, page=10):
    return Line(text=text, page=page, bbox=(x0, y, x0 + 162, y + 8), block=block, kind="references", size=8.0)


def test_unindented_references_continuation_lines():
    # AI Magazine：不缩进的著者-出版年制，“272.” 是上一条的末行
    lines = [_ref_line("Soderland, S. 1999. Learning Information", 0, 161),
             _ref_line("Extraction Rules for Semi-Structured and", 0, 171),
             _ref_line("Free Text. Machine Learning 34(1–3): 233–", 0, 182),
             _ref_line("272.", 0, 192),
             _ref_line("Talukdar, P. P.; Reisinger, J.; Pasca, M.;", 1, 205),
             _ref_line("Ravichandran, D.; and Pereira, F. 2008.", 1, 215)]
    refs = parse_references(lines)
    assert len(refs) == 2 and refs[0].raw.endswith("272.") and refs[1].raw.startswith("Talukdar")


def test_hanging_references_continue_across_pages():
    # fader11：换页后先接着上一条（“World wide web, pages 101–110 …”“ACM.”），再开始新条目
    lines = [Line(text="Jun Zhu, Zaiqing Nie, and Ji-Rong Wen. 2009. StatSnowball. In WWW’09:", page=1,
                  bbox=(313, 676, 540, 686), block=0, kind="references", size=9),
             Line(text="Proceedings of the 18th international conference on", page=1,
                  bbox=(324, 688, 540, 698), block=0, kind="references", size=9),
             Line(text="World wide web, pages 101–110, New York, NY, USA.", page=2,
                  bbox=(83, 75, 299, 85), block=1, kind="references", size=9),
             Line(text="ACM.", page=2, bbox=(83, 87, 108, 97), block=1, kind="references", size=9),
             Line(text="Kathrin Eichler and Gunter Neumann. 2008. Unsupervised", page=2,
                  bbox=(83, 99, 299, 109), block=2, kind="references", size=9),
             Line(text="relation extraction from web documents. In LREC.", page=2,
                  bbox=(94, 111, 299, 121), block=2, kind="references", size=9)]
    refs = parse_references(lines)
    assert len(refs) == 2 and refs[0].raw.endswith("ACM.")


def test_arxiv_fragment_is_not_publication_year():
    # CLIP：“arXiv e-prints, pp. arXiv–2008, 2020.” 的年份是 2020
    ref = parse_reference("Doe, J. and Roe, R. Some title. arXiv e-prints, pp. arXiv–2008, 2020.", "17", LOC,
                          first_year=True)
    assert ref.year == "2020"


# ---------------------------------------------------------------------------
# A4 数值区间、A5 公式编号
# ---------------------------------------------------------------------------

def test_numeric_intervals_are_not_citations():
    # ResNet “[256, 480]”、VGG “[256; 512]”
    refs = [SimpleNamespace(label=str(i), numbered=True) for i in range(1, 51)]
    cits = [Citation(raw=raw, labels=labels, sentence_id="", location=LOC)
            for raw, labels in [("[256, 480]", ["256", "480"]), ("[256; 512]", ["256", "512"]),
                                ("[61]", ["61"]), ("[45, 61]", ["45", "61"]), ("[3, 5]", ["3", "5"])]]
    assert [c.raw for c in drop_numeric_intervals(cits, refs)] == ["[61]", "[45, 61]", "[3, 5]"]


def test_equation_number_inside_prose_block():
    # grobid_0807：公式与上下文分进同一块，整块像正文时原来整块跳过
    lines = [_line("The Einstein equations reduce, in the Λ = 0 case, to the following two:", 0, 100),
             _line("κρ(r, t)c2 = 2M′(r)R2(r, t)R′(r, t), (6)", 0, 112),
             _line("R. (9)", 0, 124),
             _line("where M(r) is another arbitrary function, see equation (7).", 0, 136)]
    assert [e.label for e in _equations(lines)] == ["6", "9"]
