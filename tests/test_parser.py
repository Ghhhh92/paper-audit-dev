"""解析器：样例论文的文本行、区域、句子、引用、参考文献。"""

from paper_audit.parser import expand_citation, locate_text
from paper_audit.quality import assess_parse_quality


def test_parse_timings_recorded(sample_doc):
    timings = sample_doc.parse_quality["timings"]
    assert set(timings) == {"layout", "regions", "tables", "sentences", "references", "objects", "total"}
    assert all(value >= 0 for value in timings.values())


def test_assess_parse_quality_keeps_timings(sample_doc):
    doc = sample_doc.model_copy(deep=True)
    before = dict(doc.parse_quality["timings"])
    assess_parse_quality(doc)
    assert doc.parse_quality["timings"] == before


def test_basic_structure(sample_doc):
    assert sample_doc.page_count == 2
    assert sample_doc.title == "Robust Cell Image Classification with Lightweight Attention"
    headings = [ln.text for ln in sample_doc.lines("heading")]
    assert headings == ["Abstract", "1 Introduction", "2 Methods", "2.1 Data", "2.2 Model", "3 Results",
                        "4 Conclusion", "References"]


def test_captions_marked(sample_doc):
    captions = [ln.text for ln in sample_doc.lines("caption")]
    assert captions[0].startswith("Table 1:")
    assert any(c.startswith("Figure 2:") for c in captions)


def test_sentences(sample_doc):
    texts = [s.text for s in sample_doc.sentences]
    assert ("Of the 120 participants who labelled the data, 45 (37.5%) were experts and 30 (26.0%) were students."
            in texts)
    assert "Training curves are given in Fig. 3." in texts          # “Fig.” 后不断句
    assert all(s.location.bboxes for s in sample_doc.sentences)
    abstract = [s for s in sample_doc.sentences if s.kind == "abstract"]
    assert len(abstract) == 3


def test_table_and_equation_lines_are_not_sentences(sample_doc):
    texts = " ".join(s.text for s in sample_doc.sentences)
    assert "Ours 84.27 91.2" not in texts
    assert "exp(sj)" not in texts


def test_citations(sample_doc):
    assert [c.labels for c in sample_doc.citations] == [["1", "2"], ["3"], ["4"], ["5", "7"], ["3"]]
    c = sample_doc.citations[3]
    assert c.raw == "[5, 7]" and c.location.page == 1


def test_references(sample_doc):
    refs = sample_doc.references
    assert [r.label for r in refs] == ["1", "2", "3", "4", "5", "6"]
    assert refs[0].title == "Deep residual learning for image recognition"
    assert refs[0].authors == ["K. He", "X. Zhang", "S. Ren", "J. Sun"]
    assert refs[0].doi == "10.1109/cvpr.2016.90" and refs[0].year == "2016"
    assert refs[1].arxiv_id == "1706.03762"
    assert refs[2].venue == "Nature"
    assert refs[3].title.startswith("An image is worth 16x16 words")
    assert refs[4].year == "2022"                                     # 不被 DOI 中的数字干扰


def test_expand_citation():
    assert expand_citation("1, 3–5") == ["1", "3", "4", "5"]
    assert expand_citation("9-2") == ["9", "2"]


def test_locate_text(sample_doc):
    loc = locate_text(sample_doc, "30 (26.0%)")
    assert loc and loc.page == 1 and len(loc.bboxes) == 1
    assert locate_text(sample_doc, "不存在的文字") is None
