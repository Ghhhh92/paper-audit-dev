"""第20轮：编号粘连、宽表数值、参考文献作者/题名/出处与撤稿状态误报修复回归。"""

from __future__ import annotations

from paper_audit.checks.citation_metadata import (_normalize_pages, _pages_consistent,
                                                  _venue_abbreviation_compatible)
from paper_audit.checks.numbering import _recover_glued_label, extract_mentions
from paper_audit.models import Location, Status
from paper_audit.parser import author_surname, parse_reference
from paper_audit.parser.sentences import _citation_labels, _crystal_bracket

from .conftest import by_reason, run, text_doc

LOC = Location(page=1, bboxes=[(0, 0, 10, 10)], quote="")


def test_authors_with_year_and_hyphen_initials_are_parsed():
    ref = parse_reference(
        "Afonso, J.S., Bruce, M., Keating, P., Raboisson, D., Clough, H., Oikonomou, G., "
        "Rushton, J., 2020. Profiling detection and classification of lameness methods in British "
        "dairy cattle research: a systematic review and meta-analysis. Front. Vet. Sci. 7 "
        "https://doi.org/10.3389/fvets.2020.00542.", "36", LOC, first_year=True)
    assert len(ref.authors) == 7
    assert ref.authors[0] == "Afonso, J.S."
    assert all(not a.strip().isdigit() for a in ref.authors)
    assert "Plant" not in ref.venue and "Front" in ref.venue
    assert author_surname("X-D") == ""
    assert author_surname("S-J") == ""
    assert author_surname("Su X-D") == "Su"
    assert author_surname("Xie H-J") == "Xie"
    assert author_surname("Afonso, J.S.") == "Afonso"


def test_title_keeps_journal_abbreviation_out_and_page_abbreviations_match():
    ref = parse_reference(
        "Meng, L. S., and Yao, S. Q. (2015). Transcription co-activator Arabidopsis ANGUSTIFOLIA3 "
        "(YDA). Plant Biotechnol. J. 13, 893–902. doi: 10.1111/pbi.12324", "1", LOC, first_year=True)
    assert "Plant Biotechnol" not in ref.title
    assert "Plant Biotechnol" in ref.venue
    assert _normalize_pages("e84-7") == "e84-e87"
    assert _pages_consistent("e84-7", "e84-e87")
    assert _pages_consistent("3-16", "03-16")
    assert _pages_consistent("S564", "S564-S564")
    assert _pages_consistent("255-63", "M255-M263")
    assert _venue_abbreviation_compatible("J Biol Chem", "Journal of Biological Chemistry")


def test_citation_brackets_crystal_directions_and_leading_zero_not_citations():
    assert _citation_labels("001") == []
    assert _citation_labels("110") == ["110"]
    text = "The sample is oriented along the [110] direction as shown in [12]."
    start = text.index("[110]")
    assert _crystal_bracket(text, start, start + len("[110]"))
    assert not _crystal_bracket("As shown in [12]", 12, 16)


def test_glued_table_superscript_citations_do_not_create_missing_tables():
    for text, unexpected in [
        ("fibers are listed in Table 3118,120–124.", "120-124"),
        ("polymers are listed in Table 4120,127–131.", "127-131"),
        ("peaks are listed in Table 653,154–157.", "154-157"),
        ("Table 159,77,79.", "77"),
    ]:
        mentions = extract_mentions(text)
        assert not any(kind == "table" and label == unexpected for kind, label, _ in mentions), text
    assert extract_mentions("historical figures93 and Table 2") == [("table", "2", [])]
    eqs = extract_mentions("Equations (1-4) and Eq. (2)")
    assert any(kind == "equation" and label == "1-4" for kind, label, _ in eqs)
    known = {"5": object()}
    assert _recover_glued_label("5141-144", known) is known["5"]


def test_wide_or_multiheader_table_is_not_reported_as_numeric_error():
    wide_header = ["Biome (e", "6 ha) (e", "6 ha)"] + [f"Regulati" for _ in range(23)]
    wide = [wide_header] + [[str(100 + (i % 3) * -5) for _ in range(26)] for i in range(3)]
    doc = text_doc("The regulation values are shown in Table 1.", tables=[wide])
    assert [f for f in by_reason(run(doc, "numeric_accuracy"), "value_out_of_bounds")
            if f.status == Status.CONFIRMED] == []
    assay = [["QC", "Nominal concentration (ng/mL)", "Measured concentration", "Accuracy (%)a", "Precision"],
             ["", "(ng/mL; mean ± SD)", "", "", ""],
             ["LQC", "2.0", "2.04", "102", "1.2"],
             ["HQC", "80", "80.8", "101", "2.0"]]
    doc2 = text_doc("The assay results are shown in Table 4.", tables=[assay])
    assert [f for f in run(doc2, "numeric_accuracy")
            if f.reason_code in ("value_out_of_bounds", "table_total_mismatch")
            and f.status == Status.CONFIRMED] == []