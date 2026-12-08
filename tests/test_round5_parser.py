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


def test_figure_caption_at_page_bottom_is_not_running_footer():
    # Stable Diffusion：第 37/38 页是整页大图，图注排在页面最下方；
    # 两页图注只差编号和引导系数，去数字后完全相同，原来被当成重复页脚删掉，图 26/27 丢失
    from paper_audit.parser.layout import _drop_running_lines
    pages = []
    for number, scale in [("26", "5.0"), ("27", "3.0")]:
        pages.append([
            _frag_row("Random class conditional samples on the ImageNet dataset", 179, 76, 416, 10.0),
            _frag_row(f"Figure {number}. Random samples from LDM-4 trained on the ImageNet dataset. "
                      f"Sampled with classifier-free guidance scale s = {scale} and", 50, 699, 545, 9.0),
            _frag_row("200 DDIM steps with η = 1.0.", 50, 710, 162, 9.0),
            _frag_row(number, 300, 730, 310, 9.0),
        ])
    _drop_running_lines(pages, [792, 792])
    kept = [[row.text() for row in page] for page in pages]
    assert any("Figure 26" in text for text in kept[0])
    assert any("Figure 27" in text for text in kept[1])
    assert all("Random class conditional samples" not in text for page in kept for text in page)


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


def test_doi_with_space_inside_suffix():
    # 雷达学报 [5]：“doi: 10.1109/TAP. 2010.2041144”[19]：“doi: 10.1109/TGRS.2022. 3186283”
    ref5 = parse_reference("[5] XU Xiaoke. Low observable targets[J]. IEEE Transactions on Antennas and Propagation, "
                           "2010, 58(4): 1425–1429. doi: 10.1109/TAP. 2010.2041144.", "5", LOC)
    ref19 = parse_reference("[19] CHEN Simin, et al. Small target detection[J]. IEEE Transactions on Geoscience and "
                            "Remote Sensing, 2022, 60: 5115011. doi: 10.1109/TGRS.2022. 3186283.", "19", LOC)
    assert ref5.doi == "10.1109/tap.2010.2041144"
    assert ref19.doi == "10.1109/tgrs.2022.3186283"


def test_doi_with_space_after_10_and_year_from_publication():
    # 雷达学报：“doi: 10. 1109/TAP.2005.861541”，年份应取 2006，不是 DOI 里的 2005
    ref = parse_reference("[6] HU Jing, TUNG W W, and GAO Jianbo. Detection of low observable targets[J]. "
                          "IEEE Transactions on Antennas and Propagation, 2006, 54(1): 136–143. "
                          "doi: 10. 1109/TAP.2005.861541.", "6", LOC)
    assert ref.doi == "10.1109/tap.2005.861541"
    assert ref.year == "2006"


def test_initial_with_hyphen_is_not_segment_break():
    # DeepSeek-R1：“W.-L. Chiang, L. Zheng, …” 原来在 “W.-L.” 处切断，作者只留下 “W.-L”
    ref = parse_reference("W.-L. Chiang, L. Zheng, Y. Sheng. Chatbot arena. arXiv preprint, 2024.",
                          "9", LOC, first_year=True)
    assert ref.authors[0] == "W.-L. Chiang"


def test_author_surname_ignores_title_after_quote():
    # Mamba：“Guy E Blelloch. “Prefix Sums and Their Applications”” 题名被并进作者名
    from paper_audit.parser.references import author_surname
    assert author_surname("Guy E Blelloch. “Prefix Sums") == "Blelloch"
    assert author_surname("Rudolph Emil Kalman. “A New Approach") == "Kalman"


def test_author_year_surname_glued_to_et_al():
    # LoRA：“(Rebuffiet al., 2017)” 中姓氏和 “et al.” 之间没有空格
    from paper_audit.models import Reference
    ref = Reference(label="47", raw="Rebuffi, H. et al. Adapters. 2017.",
                    authors=["Sylvestre-Alvise Rebuffi"], year="2017", numbered=False, location=LOC)
    doc = _doc(["Existing techniques add latency (Rebuffiet al., 2017)."],
               [_line("Existing techniques add latency (Rebuffiet al., 2017).", 0, 100)],
               references=[ref])
    assert not by_reason(run(doc, "numbering"), "reference_not_cited")


def test_appendix_section_objects_not_reported_as_unmentioned():
    # DeepSeek-R1：附录在参考文献之前，表 19–31 在 “I. Open Weights…” 之后，不应报“正文未提及”
    lines = [_line("3. Experiments", 0, 60, kind="heading", bold=True, size=12),
             _line("I. Open Weights, Code, and Data", 1, 80, kind="heading", bold=True, size=12)]
    table = Table(label="19", caption="Table 19: Appendix results", page=2,
                  location=Location(page=2, bboxes=[(0, 100, 100, 110)]))
    doc = _doc([], lines, tables=[table])
    assert not by_reason(run(doc, "numbering"), "table_not_mentioned")


def test_caption_title_starting_with_lowercase_digit_word():
    # Llama 3：“Table 27 int8 Llama Guard. Effect of int8 quantization …”
    assert match_caption("Table 27 int8 Llama Guard. Effect of int8 quantization") == ("table", "27")
    assert match_caption("Table 27 illustrates that quantization has negligible impact.") is None


def test_vertical_bar_caption_separator():
    # DeepSeek-R1：“Figure 1 | (a) AIME accuracy …”“Table 2 | An interesting …”
    assert match_caption("Figure 1 | (a) AIME accuracy of DeepSeek-R1-Zero during training.") == ("figure", "1")
    assert match_caption("Table 2 | An interesting “aha moment” of an intermediate version.") == ("table", "2")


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


def test_alphanumeric_reference_labels_are_split():
    # GPT-3 / VAE：“[ADG+16]”“[BCV13]” 这类字母数字标签，原来整张文献表被并成一条
    lines = [_ref_line("[ADG+16] Marcin A. Learning to learn by gradient descent. 2016.", 0, 100),
             _ref_line("Brendan S. and Nando D. Continuation of the first entry.", 0, 110),
             _ref_line("[BCV13] Yoshua B. Representation learning: a review. 2013.", 1, 130),
             _ref_line("[BJP12] David B. and Michael J. Latent Dirichlet allocation. 2012.", 1, 140)]
    refs = parse_references(lines)
    assert [ref.label for ref in refs] == ["ADG+16", "BCV13", "BJP12"]
    assert refs[0].raw.endswith("Continuation of the first entry.")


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


def test_equation_line_after_variable_parenthesis():
    # SD3：“… ddtpt(z), (29)” 前面的 “(z)” 是变量，不是 “式 (28)” 那样的提及
    from paper_audit.checks import evidence
    lines = [_line("= Eϵ∼N(0,I)dtpt(z|ϵ) = d ddtpt(z), (29)", 0, 100)]
    doc = _doc([], lines, equations=[Equation(label="28", location=LOC)])
    assert evidence.equation_line(doc, "29") is not None


def test_equation_number_inside_algorithm_block_is_evidence():
    # 雷达 JR22228：算法表里 “2.4 生成新的目标样本向量： , (16)Xvec′r = …”，编号不在行末
    sentence = "从表1中的式(16)可以看出，少数样本生成的原理是邻域扰动。"
    lines = [_line(sentence, 0, 100),
             _line("2.4 生成新的目标样本向量： , (16)Xvec′r = Xvecs + γ ⊙(Xvec n ) γ = rand(1)", 1, 120,
                   kind="table")]
    doc = _doc([sentence], lines, equations=[Equation(label="15", location=LOC)])
    found = {f.title: f.status for f in by_reason(run(doc, "numbering"), "equation_number_missing")}
    assert found["正文提到的公式 (16) 不存在"] == Status.NOT_ASSESSABLE


def test_equation_number_inside_prose_block():
    # grobid_0807：公式与上下文分进同一块，整块像正文时原来整块跳过
    lines = [_line("The Einstein equations reduce, in the Λ = 0 case, to the following two:", 0, 100),
             _line("κρ(r, t)c2 = 2M′(r)R2(r, t)R′(r, t), (6)", 0, 112),
             _line("R. (9)", 0, 124),
             _line("where M(r) is another arbitrary function, see equation (7).", 0, 136)]
    assert [e.label for e in _equations(lines)] == ["6", "9"]


# ---------------------------------------------------------------------------
# 第六、七轮：ICML 2023 随机 14 篇、DDPM、UniMERNet
# ---------------------------------------------------------------------------

def test_subfigure_range_in_caption():
    # wu23c：“t-SNE visualization (a-e) … (a): DKM …”，原来只认出 a、b，报“图 2 没有子图 c/e/f”
    from paper_audit.parser.objects import _subfigure_labels
    assert _subfigure_labels("Figure 2: t-SNE visualization (a-e) of embeddings. (a): DKM. (b): DKM + Entropy.") == \
        ["a", "b", "c", "d", "e"]
    assert _subfigure_labels("图 3 （a）~（d）四种方法的结果") == ["a", "b", "c", "d"]


def test_table_data_row_and_implausible_numbers_are_not_mentions():
    # qin23b：“Table 81.4 51.3 73.68 …” 是类别名 Table 开头的数据行；hoogeboom23a：“the figure 128²” → “figure 1282”
    sentences = ["Table 81.4 51.3 73.68 72.69 69.72 45.74", "This is resolved by finding the lowest resolution (in the figure 1282)."]
    doc = _doc(sentences, [_line(t, i, 100 + 20 * i) for i, t in enumerate(sentences)],
               figures=[Figure(label=str(i), caption=f"Figure {i}: x", location=LOC) for i in range(1, 11)],
               tables=[Table(label=str(i), caption=f"Table {i}: x", location=LOC, page=1) for i in range(1, 12)])
    findings = run(doc, "numbering")
    assert not by_reason(findings, "table_number_missing") and not by_reason(findings, "figure_number_missing")


def test_plural_table_range_is_expanded():
    # ren23c：“Tables 6-30 exhibit the certified accuracy …”
    sentence = "Tables 6-30 exhibit the certified accuracy of three watermark schemes."
    doc = _doc([sentence], [_line(sentence, 0, 100)],
               tables=[Table(label=str(i), caption=f"Table {i}: x", location=LOC, page=1) for i in range(1, 31)])
    assert not by_reason(run(doc, "numbering"), "table_number_missing")


def test_malformed_number_from_cell_split_is_not_reported():
    # barbiero23a：“98.0 ± 0.1” 被表格切分成 “98”“0 ±”“01”，原文这一页根本没有这个数
    rows = [["Method", "Acc", "Err"], ["A", "0.12", "x"], ["B", "0.13", "y"], ["C", "014", "z"], ["D", "0.15", "w"]]
    table = Table(label="2", caption="Table 2", location=LOC, rows=rows, page=1)
    lines = [_line("A 0.12 x B 0.13 y C 98.0 ± 0.14 z D 0.15 w", 0, 100)]
    doc = _doc([], lines, tables=[table])
    assert not by_reason(run(doc, "numeric_accuracy"), "table_number_malformed")
    real = _doc([], [_line("A 0.12 x B 0.13 y C 014 z D 0.15 w", 0, 100)], tables=[table])
    assert by_reason(run(real, "numeric_accuracy"), "table_number_malformed")   # 原文真有（JR23105 的 “08630”）：照常报


def test_author_year_publication_year():
    cases = {
        "Hoiem, D., Divvala, S. K., and Hays, J. H. Pascal voc 2008 results. World Literature Today, 24(1):1–5, 2009.": "2009",
        "KokA 2008. Promotion of equality Act 4 of 2000: Proposals. South African Journal, 24:445:456.": "2008",
        "Marra, G. and Gori, M. Integrating learning. In ECML PKDD 2019, September 16–20, 2019, Proceedings, "
        "pp. 517–532. Springer, 2020b.": "2020",
        "Jolliffe, I. T. and Cadima, J. Principal component analysis. Phil. Trans. A, 374(2065):20150202, 2016.": "2016",
        "Smith, J. (2009a). A title about 2010 things. Journal, 3, 1-2.": "2009",
        "达尔文. 1896. 物种起源[M]. 周建人, 译. 北京: 商务印书馆, 1996.": "1896",
    }
    for raw, year in cases.items():
        assert parse_reference(raw, "1", LOC, first_year=True).year == year, raw
    assert parse_reference("29. Fan J. VLC demonstration[N]. Yangtze Daily, 2016(4).", "29", LOC).year == "2016"


def test_backref_page_numbers_end_reference_entries():
    # UniMERNet（AAAI）：条目末尾是 backref 页码 “… PMLR. 1, 2, 3, 10, 11”，原来下一条被并进来，42 条只剩 7 条
    lines = [_ref_line("Blecher, L. 2022. pix2tex - LaTeX OCR. https://github.com/", 0, 351, x0=54),
             _ref_line("lukas-blecher/LaTeX-OCR. Accessed: 2024-2-29. 1, 2, 3,", 0, 362, x0=54),
             _ref_line("7, 10, 11", 0, 373, x0=54),
             _ref_line("Blecher, L.; Cucurull, G.; Scialom, T.; and Stojnic, R. 2023.", 1, 386, x0=54),
             _ref_line("Nougat: Neural optical understanding for academic docu-", 1, 397, x0=54),
             _ref_line("ments. arXiv.org, 2308.13418. 1, 2, 4, 6", 1, 408, x0=54)]
    assert len(parse_references(lines)) == 2


def test_side_by_side_captions_in_one_block():
    # DDPM：“Figure 3: LSUN Church samples.” 与 “Figure 4: LSUN Bedroom samples.” 并排、分在同一块，图 4 丢失
    from paper_audit.parser.objects import build_objects
    lines = [_line("Figure 3: LSUN Church samples. FID=7.89", 5, 208, x0=123, x1=287, kind="caption"),
             _line("Figure 4: LSUN Bedroom samples. FID=4.90", 5, 208, x0=319, x1=490, kind="caption")]
    figures, _, _ = build_objects(lines)
    assert [f.label for f in figures] == ["3", "4"]


def test_superlative_skipped_when_table_header_is_missing():
    # UniMERNet：表头（BLEU ↑ / EditDis ↓）没解析出来，第一行就是数据，不能判断哪一列越大越好
    from .conftest import text_doc
    doc = text_doc("Our UniMER-1M achieves the best results on all datasets.",
                   tables=[[["Pix2tex", "0.911", "0.063"], ["Pix2tex&HWE", "0.909", "0.063"],
                            ["UniMER-1M", "0.915", "0.060"]]])
    assert not by_reason(run(doc, "result_consistency"), "superlative_contradicted")


def test_first_page_affiliation_footnote_one_point_smaller():
    # ICML：首页作者单位脚注 9 pt、正文 10 pt，原来插进句子打断 “(Yatracos, 1985)”
    lines = [_line("1. Introduction", 0, 60, bold=True, size=12),
             _line("The work of Scheffe (Scheffe, 1947), Yatracos (Yatracos,", 1, 579, size=10.0),
             _line("∗Authors listed alphabetically. 1Computer Science and Artificial", 2, 600, size=9.0)]
    mark_regions(lines, 10.0, {1: 792.0})
    assert lines[2].kind == "footnote"


def test_supplementary_figures_are_not_missing():
    # Nature Neuroscience（pdffigures2 测试集）：“Supplementary Fig. 10”“Supplementary\nFigures 11–13” 指另附的材料
    lines = [_line("The STP of each neuron is shown in Supplementary", 0, 100),
             _line("Figures 11–13. The peak of STP is attributed to the stimulus.", 0, 110)]
    sentence = "Synaptic transmission occurs (Supplementary Fig. 10), as a result of the blockers."
    doc = _doc([sentence], lines + [_line(sentence, 1, 300)],
               figures=[Figure(label=str(i), caption=f"Figure {i}", location=LOC) for i in range(1, 5)])
    assert not by_reason(run(doc, "numbering"), "figure_number_missing")
