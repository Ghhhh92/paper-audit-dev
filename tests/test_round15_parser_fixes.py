"""第 15 轮后续修复的回归测试：行内参考文献拆分、图/表题注、法文参考文献与俄语断句、作者-年份引用。"""

from __future__ import annotations

from paper_audit.models import Citation, Line, Location, Reference, Sentence
from paper_audit.parser.layout import _Frag, _merge_rows
from paper_audit.parser.objects import build_objects
from paper_audit.parser.references import parse_references
from paper_audit.parser.regions import mark_regions, match_caption
from paper_audit.parser.sentences import extract_author_year_citations
from paper_audit.parser.text import looks_like_prose, split_sentences


def _line(text: str, kind: str = "body", block: int = 1, y: float = 10,
          size: float = 10.0, bold: bool = False, x: float = 40) -> Line:
    return Line(text=text, page=1, bbox=(x, y, x + 260, y + size), block=block,
                kind=kind, size=size, bold=bold)


def test_inline_merged_reference_marker_is_split_into_new_entry():
    lines = [
        _line("[2] Masindi, V., Gitari, W.M. (2015) Removal of metal species from acidic[10] "
              "Chen, G., Qiao, C. (2014) Aqueous solutions using cryptocrystalline magnesite.", kind="references"),
        _line("[3] Kaparapu, J. (2015) Marine algae as bio-sorbents. Journal of Algal Biomass.", kind="references", y=30),
    ]
    refs = parse_references(lines)
    labels = [r.label for r in refs]
    assert len(refs) == 3
    assert set(labels) == {"2", "10", "3"}
    assert next(r for r in refs if r.label == "10").raw.startswith("[10] Chen")


def test_chinese_caption_starting_with_zai_is_caption_but_long_sentence_is_body():
    caption = _line("图3在训练队列中对模型进行评价", block=2)
    body = _line("图4在测试队列中对模型进行评价，结果显示模型区分度良好。", block=3, y=30)
    mark_regions([caption, body], 10.0, {1: 800})
    assert caption.kind == "caption"
    assert body.kind == "body"


def test_sentence_style_table_caption_with_smaller_font_is_recognized():
    cap = _line("Table 2 shows baseline clinical and laboratory characteristics of the participants", size=9.0, block=2)
    cont = _line("Ethiopia, 2018", size=9.0, block=3, y=22)
    body = _line("Table 2 shows the same trend in the main text.", size=10.0, block=4, y=40)
    mark_regions([cap, cont, body], 10.0, {1: 800})
    assert cap.kind == "caption"
    assert match_caption(cap.text, allow_sentence=True) == ("table", "2")
    assert body.kind == "body"
    assert match_caption(body.text) is None
    _, tables, _ = build_objects([cap, cont])
    assert [t.label for t in tables] == ["2"]


def test_heading_not_merged_with_long_smaller_reference_line():
    heading = _Frag("Referencias", (128, 475, 190, 490), 11.0, True)
    reference = _Frag("1. González Agudelo EM. Corrientes pedagógicas contemporáneas. Medellín Univ",
                      (42, 485, 276, 497), 7.0, False)
    rows = _merge_rows([heading, reference], 595)
    assert len(rows) == 2


def test_caption_with_cyrillic_homoglyph_keyword_is_recognized():
    # “Таble” 的 Т、а 为西里尔字母，字形与拉丁字母一致
    assert match_caption("Таble 3. Adsorption ability of natural zeolite") == ("table", "3")
    assert match_caption("Рисунок 1. Не подпись") is None


def test_bold_numbered_reference_line_does_not_leave_references_region():
    lines = [
        _line("References", block=1, bold=True),
        _line("10. Worms PM: Epidemiology of motor neuron diseases. Rev Neurol. 2010.", kind="references", block=2, y=30, size=8.0),
        _line("11. Worms PM: The epidemiology of motor neuron diseases: a review. J Neurol. 2001.", kind="references", block=3, y=45, size=8.0, bold=True),
    ]
    mark_regions(lines, 10.0, {1: 800})
    assert lines[1].kind == "references"
    assert lines[2].kind == "references"


def test_cyrillic_text_is_prose_and_sentence_split_handles_cyrillic_capital():
    text = "Это исследование посвящено анализу данных. Оно показывает важные результаты."
    assert looks_like_prose(text)
    assert len(split_sentences(text)) == 2


def test_author_year_citations_are_extracted_from_unnumbered_references():
    refs = [
        Reference(label="1", raw="Smith, J. 2020. Title.", authors=["Smith, J."], year="2020",
                  numbered=False, location=Location(page=1, bboxes=[])),
        Reference(label="2", raw="Tang, X., Bundhoo, D. 2017. Title.", authors=["Tang, X.", "Bundhoo, D."],
                  year="2017", numbered=False, location=Location(page=1, bboxes=[])),
    ]
    location = Location(page=1, bboxes=[(40, 10, 300, 20)], quote="")
    sentences = [
        Sentence(id="s-1", text="(Smith et al., 2020) and Tang and Bundhoo (2017) found effects.",
                 kind="body", section="1 Intro", location=location),
        Sentence(id="s-2", text="No citation here in 2020.", kind="body", section="1 Intro", location=location),
    ]
    citations = extract_author_year_citations(sentences, refs)
    assert {(c.raw, tuple(c.labels)) for c in citations} == {
        ("(Smith et al., 2020)", ("1",)), ("Tang and Bundhoo (2017)", ("2",)),
    }
    assert all(c.sentence_id == "s-1" and c.location.bboxes for c in citations)


def test_author_year_citations_skipped_for_numbered_references():
    refs = [Reference(label="1", raw="[1] Smith 2020", authors=["Smith, J."], year="2020",
                      numbered=True, location=Location(page=1, bboxes=[]))]
    sentence = Sentence(id="s-1", text="Smith (2020) found effects.", kind="body", section="1",
                        location=Location(page=1, bboxes=[(0, 0, 10, 10)]))
    assert extract_author_year_citations([sentence], refs) == []