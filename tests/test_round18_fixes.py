"""第18轮：参考文献解析、引用元数据与编号误报修复回归。"""

from __future__ import annotations

from paper_audit.checks._crossref import _normalize, _surnames_equivalent
from paper_audit.checks.citation_metadata import _first_author_compatible, _looks_like_book
from paper_audit.checks.numbering import extract_mentions
from paper_audit.models import Location, Reference
from paper_audit.parser import parse_reference

LOC = Location(page=1, bboxes=[(0, 0, 10, 10)], quote="")


def test_mdpi_reference_fields_and_title():
    ref = parse_reference(
        "1. Feng, G.; Jiang, F.; Liang, J. Low-temperature preparation of ceramic fibers. "
        "Ceram. Int. 2019, 45, 15063–15072. https://doi.org/10.1016/j.ceramint.2019.04.236",
        "1", LOC)
    assert ref.title == "Low-temperature preparation of ceramic fibers"
    assert ref.venue == "Ceram. Int"
    assert ref.volume == "45"
    assert ref.pages == "15063-15072"
    assert ref.authors[:2] == ["Feng, G.", "Jiang, F."]


def test_reference_continuation_line_not_truncated_by_footer_cleanup():
    ref = parse_reference(
        "138. Tripathi A, Lammers KM, et al. Identification of human zonulin, a physiological modulator "
        "of tight junctions, as prehaptoglobin-2. Proc Natl Acad Sci USA. (2009) 106:16799–804. "
        "doi: 10.1073/pnas.0906773106", "138", LOC)
    assert "prehaptoglobin-2" in ref.title
    assert ref.doi == "10.1073/pnas.0906773106"


def test_doi_line_break_four_digits_and_colon_article_year():
    ref = parse_reference(
        "Hartfuss E, Galli R. Characterization of CNS precursor subtypes and radial glia. "
        "Dev Biol. (2001) 229:15–30. doi: 10.1006/dbio.2000. 9962", "1", LOC)
    assert ref.doi == "10.1006/dbio.2000.9962"
    ref2 = parse_reference(
        "Bhat AA, Uppada S, et al. Tight junction proteins and signaling pathways in cancer and inflammation. "
        "Front Physiol. (2019) 10:1942. doi: 10.3389/fphys.2018.01942", "2", LOC)
    assert ref2.year == "2019"
    assert ref2.pages == "1942"


def test_plos_comma_title_journal_format():
    ref = parse_reference(
        "1. Liu T., et al., Linking economic performance and sustainable operations: What role does government "
        "involvement play? Sustainable Cities and Society, 2021. 67: p. 102717.", "1", LOC)
    assert ref.title.startswith("Linking economic performance")
    assert ref.venue == "Sustainable Cities and Society"
    assert ref.volume == "67"
    assert ref.pages == "102717"


def test_stable103_is_not_table_mention():
    mentions = extract_mentions("crystals are stable103–105 but Table 10 lists caveats.")
    labels = [(kind, label) for kind, label, _ in mentions]
    assert ("table", "103-105") not in labels
    assert ("table", "10") in labels


def test_parenthesized_figure_followed_by_citation_with_line_number():
    mentions = extract_mentions("teixobactin produced by Eleftheria terrae (Figure 4) 233 [50].")
    assert not any(kind == "figure" and label == "4" for kind, label, _ in mentions)


def test_mojibake_and_suffix_surname_normalization():
    assert _surnames_equivalent("Noreña", "Nore??a")
    assert _surnames_equivalent("Sousa Vde", "Sousa")
    assert "&" not in _normalize("A &lt;sup&gt;2")


def test_title_match_requires_first_author_and_skips_books():
    ref = Reference(label="1", raw="Helson, H. (1964). Adaptation Level Theory. New York, NY: Harper and Row.",
                    authors=["Helson, H."], title="Adaptation Level Theory", venue="New York, NY: Harper and Row",
                    location=LOC)
    assert _looks_like_book(ref)
    record = {"author": [{"family": "Parducci"}], "title": ["Adaptation-Level Theory"]}
    assert not _first_author_compatible(ref, record)
    record2 = {"author": [{"family": "Helson"}], "title": ["Adaptation-Level Theory"]}
    assert _first_author_compatible(ref, record2)