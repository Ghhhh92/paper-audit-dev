"""同一篇论文包含两段字号不同的参考文献时，后半段续行不能被误判为正文。"""

from __future__ import annotations

from paper_audit.models import Line
from paper_audit.parser import regions
from paper_audit.parser.references import parse_references


def _line(text: str, page: int, y: float, size: float, block: int) -> Line:
    return Line(text=text, page=page, bbox=(70, y, 500, y + 12), block=block,
                kind="body", size=size)


def test_second_reference_section_resets_font_size_baseline():
    lines = [
        _line("References", 1, 100, 10.0, 1),
        _line("[1] A. Alpha. Short title one. Journal, 2020.", 1, 120, 9.0, 2),
        _line("[2] B. Beta. Short title two. Journal, 2021.", 1, 135, 9.0, 3),
        _line("[3] C. Gamma. Short title three. Journal, 2022.", 1, 150, 9.0, 4),
        _line("References", 2, 100, 10.0, 5),
        _line("[1] D. Delta. Lessons learned on a longer title about things. Journal, 2022.",
              2, 120, 10.2, 6),
        _line("and E. Epsilon, “A continuation title about model safety and misuse.” 2022.",
              2, 135, 10.2, 7),
    ]
    regions.mark_regions(lines, 10.0, {1: 792, 2: 792})

    second = [ln for ln in lines if ln.page == 2]
    assert second[0].kind == "heading"
    assert all(ln.kind == "references" for ln in second[1:])

    refs = parse_references(lines)
    second_section = [ref for ref in refs if "Lessons learned on a longer title" in ref.raw]
    assert len(second_section) == 1
    assert "continuation title about model safety and misuse" in second_section[0].raw