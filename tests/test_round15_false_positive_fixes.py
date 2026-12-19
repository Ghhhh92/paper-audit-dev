"""第 15 轮评测误报的回归测试：参考文献标题与文末声明、图表子编号、数值区间与行合并。"""

from __future__ import annotations

from paper_audit.checks.numbering import _matching_objects, _split_sub_label
from paper_audit.models import Citation, Line, Location, Reference
from paper_audit.parser.layout import _Frag, _merge_rows
from paper_audit.parser.regions import mark_regions
from paper_audit.parser.sentences import build_sentences, drop_numeric_intervals


def _line(text: str, kind: str = "body", block: int = 1, y: float = 10) -> Line:
    return Line(text=text, page=1, bbox=(40, y, 300, y + 10), block=block, kind=kind, size=10.0)


def test_reference_heading_variants_enter_references_region():
    for heading in ("【参考文献】", "References.", "6. Reference list:", "References and Notes"):
        lines = [
            _line(heading, block=1),
            _line("1. Smith A. A reference title. J Test. 2020, 1:1-2.", block=2, y=30),
        ]
        mark_regions(lines, 10.0, {1: 800})
        assert lines[0].kind == "heading", heading
        assert lines[1].kind == "references", heading


def test_reference_end_matter_is_not_swallowed_as_reference():
    lines = [
        _line("References", block=1),
        _line("1. Smith A. A reference title. J Test. 2020, 1:1-2.", block=2, y=30),
        _line("Conflict of Interest", block=3, y=50),
        _line("The authors declare no competing interests.", block=4, y=70),
    ]
    mark_regions(lines, 10.0, {1: 800})
    assert lines[1].kind == "references"
    assert lines[2].kind != "references"
    assert lines[3].kind != "references"


def test_sub_labels_match_base_figure_and_table_numbers():
    assert _split_sub_label("1a") == ("1", "a")
    assert _split_sub_label("6A") == ("6", "a")
    assert _matching_objects("1", {"1a": "a", "1b": "b", "2": "c"}) == ["a", "b"]
    assert _matching_objects("6", {"6a": "a", "6b": "b", "6c": "c"}) == ["a", "b", "c"]
    assert _matching_objects("2", {"1a": "a", "2a": "b"}) == ["b"]


def test_table_range_cell_is_not_a_citation():
    sentence_lines = [_line("IQR [8–25]", kind="table", block=1)]
    _, citations = build_sentences(sentence_lines)
    assert citations == []


def test_numeric_interval_with_comma_or_semicolon_is_dropped():
    refs = [
        Reference(label=str(i), raw=f"{i}. Ref", authors=["A"], title="T", location=Location(page=1, bboxes=[]), numbered=True)
        for i in range(1, 11)
    ]
    citations = [
        Citation(raw="[145, 180]", labels=["145", "180"], sentence_id="", location=Location(page=1, bboxes=[])),
        Citation(raw="[68; 152]", labels=["68", "152"], sentence_id="", location=Location(page=1, bboxes=[])),
        Citation(raw="[3, 5]", labels=["3", "5"], sentence_id="", location=Location(page=1, bboxes=[])),
    ]
    kept = drop_numeric_intervals(citations, refs)
    assert [c.raw for c in kept] == ["[3, 5]"]


def test_tightly_spaced_long_caption_and_continuation_are_not_merged():
    caption = _Frag("FIG. 4. Long caption title for a figure spanning the whole page width", (40, 241, 560, 256), 8.0, False)
    continuation = _Frag("Dashed lines indicate the 90% confidence contours for the two chips", (40, 251, 560, 260), 8.0, False)
    rows = _merge_rows([caption, continuation], 600)
    assert len(rows) == 2