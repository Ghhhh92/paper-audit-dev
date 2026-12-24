"""第 13 轮误报修复的回归测试（对应 round12 评测报告中的高置信误报）。"""

from __future__ import annotations

import pytest

from paper_audit.checks._numbers import within_rounding
from paper_audit.checks.citation_metadata import CitationMetadataCheck
from paper_audit.checks.numbering import extract_mentions
from paper_audit.models import Figure, Location, Reference
from paper_audit.parser import parse_pdf
from paper_audit.parser.objects import _subfigure_labels
from paper_audit.parser.regions import REFERENCES_RE, match_caption
from paper_audit.parser.references import split_authors

from .conftest import by_reason, run, text_doc

LOC = Location(page=1, bboxes=[(0, 0, 100, 10)])


def _citation_check():
    return CitationMetadataCheck()


def _record(title: str, authors: list[str], year: str = "2024", container: str = "Foods"):
    return {
        "DOI": "10.1000/test",
        "title": [title],
        "author": [{"family": name, "given": "A."} for name in authors],
        "issued": {"date-parts": [[int(year)]]},
        "container-title": [container],
        "page": "",
        "URL": "https://doi.org/10.1000/test",
        "type": "journal-article",
    }


def _ref(**kwargs) -> Reference:
    base = dict(
        label="1",
        raw="[1] Kaim, U.; Labus, K. A paper title. Foods. 2024.",
        authors=["Kaim, U", "Labus, K"],
        title="A paper title",
        venue="Foods",
        year="2024",
        pages="",
        location=LOC,
        parse_status="parsed",
        confidence=0.9,
    )
    base.update(kwargs)
    return Reference(**base)


# ---------------------------------------------------------------------------
# 解析器
# ---------------------------------------------------------------------------

def test_subfigure_labels_support_unparenthesized_ranges_and_and_groups():
    assert _subfigure_labels("Figure 1. Overview. From a–h, the regions are shown.") == list("abcdefgh")
    assert _subfigure_labels("Figure 7. Results (A and B) and (C and D).") == ["a", "b", "c", "d"]
    caption = "Figure 2. a First. b Second. c Third. d, e. Shared panels. f Sixth. g Seventh."
    assert _subfigure_labels(caption) == list("abcdefg")


def test_caption_with_leading_line_number_is_recognized():
    assert match_caption("324 Figure 4. Principal component analysis") == ("figure", "4")
    assert match_caption("2020 Figure 4. This is a year, not a line number.") is None


def test_caption_with_leading_decoration_symbol_is_recognized():
    assert match_caption("◂Fig. 1 Expression of β-glucuronidase driven by promoters") == ("figure", "1")


def test_uppercase_period_and_missing_paren_subfigure_labels():
    assert _subfigure_labels("Figure 3. A and B. Growth (A) and (B). C. Doubling times. D. Cell cycle.") == list("abcd")
    assert _subfigure_labels("Figure 1. Lines (A) X, (B) Y, C) 8305C and D) MDA-T32 cells.") == list("abcd")


def test_caption_continuation_tolerates_tight_line_bbox_overlap():
    from paper_audit.models import Line
    from paper_audit.parser.regions import mark_regions

    lines = [
        Line(text="Figure 3. Analysis of the sequence: (A)", page=1, bbox=(40, 100, 295, 112), block=1, size=9.0),
        Line(text="Depiction of the variants identified in the genomic region.", page=1, bbox=(40, 110, 295, 122), block=2, size=9.0),
    ]
    mark_regions(lines, body_size=9.0, page_heights={1: 790})
    assert [ln.kind for ln in lines] == ["caption", "caption"]


def test_cross_column_caption_continuation_is_parsed():
    from paper_audit.models import Line
    from paper_audit.parser.regions import mark_regions

    def line(text, page, block, x0, x1, y, size):
        return Line(text=text, page=page, bbox=(x0, y, x1, y + 8), block=block, size=size)

    lines = [
        line("Fig. 1 | Overview of the system. a First part.", 1, 1, 40, 295, 50, 7.0),
        line("Body text in the left column with enough words to look like prose.", 1, 2, 40, 295, 200, 8.2),
        line("b Second part continued in the right column.", 1, 3, 306, 561, 50, 7.0),
        line("c Third part.", 1, 3, 306, 561, 60, 7.0),
    ]
    mark_regions(lines, body_size=8.2, page_heights={1: 790})
    assert [ln.kind for ln in lines] == ["caption", "body", "caption", "caption"]


def test_multilingual_reference_headings_recognized():
    for heading in ("References", "Referencias", "Referências", "Βιβλιογραφία", "Lähteet"):
        assert REFERENCES_RE.match(heading), heading


def test_semicolon_separated_authors_keep_surname_initials_pairs():
    assert split_authors("Kaim, U.; Labus, K.") == ["Kaim, U.", "Labus, K."]
    assert split_authors("Kaim, U.; Labus, K.; Wang, X.") == ["Kaim, U.", "Labus, K.", "Wang, X."]


def test_zero_page_pdf_is_not_silently_parsed(tmp_path, monkeypatch):
    from paper_audit.parser import pipeline

    class FakePdf:
        page_count = 0
        needs_pass = False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(pipeline.pymupdf, "open", lambda _path: FakePdf())
    with pytest.raises(RuntimeError, match="没有可读取的页面|页数为 0"):
        parse_pdf(tmp_path / "empty.pdf")


# ---------------------------------------------------------------------------
# 引用信息
# ---------------------------------------------------------------------------

def test_semicolon_authors_do_not_double_author_count():
    ref = _ref(
        raw="[1] Kaim, U.; Labus, K. A paper title. Foods. 2024;12:1.",
        authors=["Kaim, U", "Labus, K"],
    )
    diffs = _citation_check()._compare(ref, _record("A paper title", ["Kaim", "Labus"]))
    assert not any(field == "作者人数" for field, *_ in diffs)


def test_corporate_first_author_does_not_report_personal_first_author():
    ref = _ref(
        raw="[1] EFSA Panel on Food Additives. A paper title. EFSA Journal. 2017.",
        authors=["EFSA Panel on Food Additives"],
    )
    diffs = _citation_check()._compare(ref, _record("A paper title", ["Younes"]))
    assert not any(field == "第一作者" for field, *_ in diffs)


def test_raw_full_title_protects_parser_subtitle_truncation():
    full = "A review of the state of sweeteners science: current issues, challenges and future directions"
    ref = _ref(
        raw=f"[1] Smith, A. {full}. Stevia rebaudiana into the spotlight. Foods. 2024.",
        authors=["Smith, A"],
        title="Stevia rebaudiana into the spotlight",
    )
    record = _record(full, ["Smith"])
    diffs = _citation_check()._compare(ref, record)
    assert not any(field == "题名" for field, *_ in diffs)


def test_web_reference_year_difference_is_not_reported():
    ref = _ref(
        raw="[1] COPE Council. COPE guidelines for peer reviewers. 2017. Available from: https://publicationethics.org/x",
        authors=["COPE Council"],
        title="COPE guidelines for peer reviewers",
        venue="Committee on Publication Ethics",
        year="2017",
    )
    record = _record("COPE guidelines for peer reviewers", ["COPE Council"], year="2013",
                     container="Committee on Publication Ethics")
    diffs = _citation_check()._compare(ref, record)
    assert not any(field == "年份" for field, *_ in diffs)


# ---------------------------------------------------------------------------
# 数值计算
# ---------------------------------------------------------------------------

def test_thousands_separated_parts_are_summed_as_whole_numbers():
    doc = text_doc(
        "A total of 19,888 patients were included, including 5,066 men, 8,284 women, and 6,538 children."
    )
    assert by_reason(run(doc, "numeric_accuracy"), "sum_mismatch") == []


def test_article_identifier_inside_sum_sentence_is_ignored():
    doc = text_doc("A total of 195 homes were included, including 175 owned and 20 rented. e0348496.")
    assert by_reason(run(doc, "numeric_accuracy"), "sum_mismatch") == []


def test_truncated_percentage_is_accepted():
    assert within_rounding(__import__("decimal").Decimal("17.2453703704"), "17.24", allow_truncation=True)
    doc = text_doc("Of the 864 patients, 149 (17.24%) experienced the outcome.")
    assert by_reason(run(doc, "numeric_accuracy"), "ratio_mismatch") == []


def test_blank_first_column_group_header_is_not_treated_as_data_row():
    doc = text_doc(
        "Results are shown in Table 1.",
        tables=[[
            ["Model", "Accuracy (%)"],
            ["", "210"],
            ["ResNet", "50"],
        ]],
    )
    assert by_reason(run(doc, "numeric_accuracy"), "value_out_of_bounds") == []


# ---------------------------------------------------------------------------
# 结果一致性
# ---------------------------------------------------------------------------

def test_correlation_matrix_diagonal_and_kappa_range_not_reported():
    doc = text_doc(
        "The agreement with DASH was κ = 0.05–0.07 in this sample.",
        tables=[[["", "DASH"], ["DASH", "1.000"]]],
    )
    assert run(doc, "result_consistency") == []


def test_interaction_table_not_compared_with_main_effect_coefficients():
    doc = text_doc(
        "Career satisfaction was predicted with β = −0.22, p = 0.022, R2 = 0.05.",
        tables=[[
            ["Outcome variable", "β (interaction term)", "p", "R2"],
            ["Career satisfaction", "−0.07", "0.298", "0.27"],
        ]],
    )
    assert run(doc, "result_consistency") == []


def test_time_index_column_is_not_a_result_column():
    doc = text_doc(
        "For Loneliness at 3 months, the value was −0.24 (95% CI: −0.34, −0.13).",
        tables=[[
            ["", "Months", "Full sample"],
            ["Loneliness", "0", "1.2"],
        ]],
    )
    assert run(doc, "result_consistency") == []


# ---------------------------------------------------------------------------
# 编号
# ---------------------------------------------------------------------------

def test_singular_table_range_is_not_expanded_into_many_mentions():
    mentions = extract_mentions("The values are listed in Table 14-25 for comparison.")
    assert [(kind, label) for kind, label, *_ in mentions] == [("table", "14-25")]


def test_figure_mentions_of_cited_references_and_axis_text_are_ignored():
    assert extract_mentions("Conditions followed Fig. 8(c) and Fig. 1(a) in ref. 23.") == []
    assert extract_mentions("generations 0 100 100 220 0 E. coli PCA03 E. coli PCA07 Fig. 25).") == []