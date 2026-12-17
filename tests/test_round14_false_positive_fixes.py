"""第 14 轮误报修复的回归测试：Vancouver 冒号参考文献、编号提及边界、公式引用与合计语境。"""

from __future__ import annotations

from paper_audit.checks.numbering import extract_mentions
from paper_audit.models import Equation, Line, Location, Reference
from paper_audit.parser.references import REF_START_RE, parse_reference, parse_references
from paper_audit.parser.regions import mark_regions

from .conftest import by_reason, run, text_doc

LOC = Location(page=1, bboxes=[(0, 0, 100, 10)])


def test_vancouver_colon_reference_parses_authors_title_and_venue():
    ref = parse_reference(
        "1. Blake RL, Ferguson H: Limb length discrepancies. J Am Podiatr Med Assoc. 1992, 82:33-8.",
        "1",
        LOC,
    )
    assert ref.authors == ["Blake RL", "Ferguson H"]
    assert ref.title == "Limb length discrepancies"
    assert ref.venue == "J Am Podiatr Med Assoc"
    assert ref.volume == "82"
    assert ref.pages == "33-8"


def test_vancouver_colon_reference_keeps_multi_sentence_title():
    ref = parse_reference(
        "10. Friberg O: Leg length asymmetry in stress fractures. A clinical and radiological study. "
        "J Sports Med Phys Fitness. 1982, 22:485-8.",
        "10",
        LOC,
    )
    assert ref.authors == ["Friberg O"]
    assert ref.title == "Leg length asymmetry in stress fractures. A clinical and radiological study"
    assert ref.venue == "J Sports Med Phys Fitness"


def test_reference_number_without_dot_is_recognized():
    assert REF_START_RE.match("10 Cremades M, Ferret G: Title. Journal. 2020, 1:1-2.")


def test_vancouver_colon_accepts_unicode_author_initials():
    ref = parse_reference(
        "9. Gençeli M, Akcan ÖM, Kılınç SB: Transient sinus bradycardia during the course of MIS-C. "
        "Pediatr Int. 2025, 67:e70114.",
        "9",
        LOC,
    )
    assert ref.authors[:3] == ["Gençeli M", "Akcan ÖM", "Kılınç SB"]
    assert ref.title == "Transient sinus bradycardia during the course of MIS-C"
    assert ref.venue == "Pediatr Int"


def test_percent_and_protein_name_after_comma_are_not_figure_mentions():
    assert extract_mentions("As shown in Fig. 2, 17.9% of patients were in the baseline group.") == [
        ("figure", "2", [])
    ]
    assert extract_mentions("As shown in Figure 4, 4E-BP1pSer65 was significantly higher.") == [
        ("figure", "4", [])
    ]
    # 正常并列仍要保留
    assert [(kind, label) for kind, label, *_ in extract_mentions("See Figures 2, 3 and 4.")] == [
        ("figure", "2"),
        ("figure", "3"),
        ("figure", "4"),
    ]


def test_parenthesized_reference_after_equations_word_is_not_equation_number():
    doc = text_doc(
        "TEE was calculated using the Institute of Medicine equations (28).",
        equations=[Equation(label="1", location=LOC)],
        references=[Reference(
            label="28",
            raw="28. Institute of Medicine. Dietary reference intakes 1995–2019 (2019) (accessed September 15, 2022).",
            authors=["Institute of Medicine. Dietary reference intakes 1995–2019"],
            title="Dietary reference intakes 1995–2019",
            year="2019",
            location=LOC,
            numbered=True,
        )],
    )
    assert not by_reason(run(doc, "numbering"), "equation_number_missing")


def test_second_count_clause_after_including_is_not_sum_parts():
    doc = text_doc(
        "Carbohydrate metabolism mainly contains a total of 14 pathway information, including "
        "glycolysis/gluconeogenesis (ko00010), amino sugar and nucleotide sugar metabolism (ko00520), "
        "pyruvate metabolism (ko00620), pentose phosphate pathway (ko00030), and the number of related "
        "genes is 32, 31, 23, and 24, respectively."
    )
    assert not by_reason(run(doc, "numeric_accuracy"), "sum_mismatch")


def test_singular_table_range_anchored_by_existing_table_is_not_single_missing_label():
    doc = text_doc(
        "These are shown in Table 14-25.",
        tables=[[["h1", "h2"], ["a", "1"]] for _ in range(14)],
    )
    findings = run(doc, "numbering")
    assert not by_reason(findings, "table_number_missing")


def test_right_aligned_small_font_numbered_references_split():
    lines = [
        Line(text="References", page=1, bbox=(300, 10, 380, 20), block=1, kind="heading", size=9.0, bold=True),
        Line(text="1. Smith A. First reference title. J Test. 2020, 1:1-2.", page=1, bbox=(313.9, 30, 520, 40), block=2, kind="references", size=7.5),
        Line(text="2. Jones B. Second reference title. J Test. 2021, 2:3-4.", page=1, bbox=(304.8, 42, 520, 52), block=3, kind="references", size=7.5),
        Line(text="3. Wang C. Third reference title. J Test. 2022, 3:5-6.", page=1, bbox=(304.8, 54, 520, 64), block=4, kind="references", size=7.5),
    ]
    refs = parse_references(lines)
    assert [r.label for r in refs] == ["1", "2", "3"]
    assert refs[1].title == "Second reference title"


def test_inverted_indent_author_year_references_split():
    lines = [
        Line(text="References", page=1, bbox=(300, 10, 370, 20), block=1, kind="heading", size=9.0, bold=True),
        Line(text="Bonhoeffer, S., Lenski, R. E., and Ebert, D. (1996). The curse of the pharaoh.", page=1, bbox=(311.4, 30, 520, 38), block=2, kind="references", size=7.0),
        Line(text="Evolution of virulence. J Test. 1, 1-10.", page=1, bbox=(304.9, 40, 520, 48), block=2, kind="references", size=7.0),
        Line(text="Casadevall, A. (2025). Pathogenicity and virulence of Cryptococcus.", page=1, bbox=(311.4, 50, 520, 58), block=3, kind="references", size=7.0),
        Line(text="Virulence 16. doi: 10.1080/21505594.2025.2547090", page=1, bbox=(304.9, 60, 520, 68), block=3, kind="references", size=7.0),
        Line(text="Chang, L., Lee, P. L., and Ernst, T. (2024). A multicenter proton-MRS study.", page=1, bbox=(311.4, 70, 520, 78), block=4, kind="references", size=7.0),
        Line(text="NeuroImage 23, 1336-1347.", page=1, bbox=(304.9, 80, 520, 88), block=4, kind="references", size=7.0),
    ]
    refs = parse_references(lines)
    assert len(refs) == 3
    assert refs[0].authors[0] == "Bonhoeffer, S."
    assert refs[1].title.startswith("Pathogenicity and virulence")
    assert refs[2].authors[0] == "Chang, L."


def test_literature_word_in_prose_is_not_a_references_heading():
    lines = [
        Line(text="The review identified gaps in the research", page=1, bbox=(50, 100, 500, 110), block=1, size=10.0),
        Line(text="literature:", page=1, bbox=(50, 112, 150, 122), block=1, size=10.0),
        Line(text="References", page=1, bbox=(50, 200, 150, 212), block=2, size=12.0, bold=True),
        Line(text="1. Smith A: Reference title. J Test. 2020, 1:1-2.", page=1, bbox=(50, 220, 400, 230), block=3, size=10.0),
    ]
    mark_regions(lines, body_size=10.0, page_heights={1: 792.0})
    assert lines[1].kind != "references"
    assert lines[2].kind == "heading" and lines[3].kind == "references"


def test_right_column_numbered_references_resume_after_back_matter_heading():
    lines = [
        Line(text="References", page=1, bbox=(50, 500, 150, 512), block=0, size=12.0, bold=True),
    ]
    y = 520.0
    for n in range(1, 7):
        lines.append(Line(
            text=f"{n}. Smith A: Reference title {n}. J Test. 2020, 1:1-2.",
            page=1, bbox=(50, y, 320, y + 10), block=n, size=10.0,
        ))
        y += 12
    lines.append(Line(text="Funding", page=1, bbox=(340, 100, 410, 112), block=7, size=12.0, bold=True))
    lines.append(Line(text="This research was funded by a grant.", page=1, bbox=(340, 120, 520, 130), block=8, size=10.0))
    lines.append(Line(
        text="7. Government of Canada. Regulations amending certain regulations under the food and drugs act.",
        page=1, bbox=(340, 540, 520, 550), block=9, size=10.0,
    ))
    mark_regions(lines, body_size=10.0, page_heights={1: 792.0})
    assert lines[-1].kind == "references"
    assert lines[1].kind == "references" and lines[6].kind == "references"