"""第 16 轮已验证修复的回归测试（离线，不调用大模型）。"""

from __future__ import annotations

from types import SimpleNamespace

from paper_audit.checks.citation_metadata import CitationMetadataCheck
from paper_audit.checks.numbering import extract_mentions
from paper_audit.models import Figure, Location, Reference, Status
from paper_audit.parser.objects import SUBFIGURE_SINGLE_RE
from paper_audit.parser.references import author_surname, parse_reference
from paper_audit.parser.regions import EN_CAPTION_RE, REF_START_RE
from paper_audit.parser.sentences import CITATION_RE

from .conftest import by_reason, run, text_doc

LOC = Location(page=1, bboxes=[(0, 0, 100, 10)])


def test_reference_parser_round16_formats():
    foot = parse_reference(
        "Smith J. Title. Journal. 2020;1:1-2. Cite this article as: Smith J. Title. Journal. 2020.",
        "1", LOC)
    assert (foot.title, foot.venue, foot.pages) == ("Title", "Journal", "1-2")

    cureus = parse_reference(
        "Doe J. A study. Cureus. 2024;16:e123. DOI: 10.7759/cureus.848 86.", "2", LOC)
    assert cureus.doi == "10.7759/cureus.84886"

    acs = parse_reference("Marks, P. A.; Breslow, R. Nat. Biotechnol. 2007, 25, 84–90.", "3", LOC)
    assert (acs.title, acs.venue, acs.volume, acs.pages) == ("", "Nat. Biotechnol", "25", "84-90")

    ayd = parse_reference("Akai H. 1999. Title of paper. J. Microbiol. Biotechnol. 34: 45-47.", "4", LOC)
    assert (ayd.title, ayd.venue, ayd.volume, ayd.pages) == (
        "Title of paper", "J. Microbiol. Biotechnol", "34", "45-47")


def test_author_surname_keeps_two_letter_surnames_but_drops_bare_initials():
    assert author_surname("HE K") == "HE"
    assert author_surname("HE") == "HE"
    assert author_surname("BN") == ""
    assert author_surname("Y-L") == ""


def test_regions_objects_and_citation_regex_round16_cases():
    assert REF_START_RE.match("10.Marks, P. A. Nat. Biotechnol. 2007.")
    assert EN_CAPTION_RE.match("Fig. 1 a Growth curve")
    assert SUBFIGURE_SINGLE_RE.match("i qRT-PCR")
    assert CITATION_RE.search("see [12, 15]") is not None
    assert CITATION_RE.search("see [121, Fig. 15)]") is None


def test_external_figure_chains_are_not_counted_as_own_mentions():
    assert extract_mentions("See Figure 3 of Smith, 2018a.") == []
    assert extract_mentions("见文献[6]中的图4和图10。") == []


def test_missing_figure_inside_parsed_range_is_downgraded():
    doc = text_doc(
        "As shown in Fig. 2, accuracy improves.",
        figures=[
            Figure(label="1", caption="Fig. 1. Setup", location=LOC),
            Figure(label="4", caption="Fig. 4. Results", location=LOC),
        ])
    found = by_reason(run(doc, "numbering"), "figure_number_missing")
    assert found and found[0].status == Status.SUSPECTED


def test_numeric_round16_false_positive_cases():
    for sentence in ("In total, 2 of 40 (5.0%) samples failed.",
                     "In total, 3 of 11 (27.3%) samples failed.",
                     "Rates ranged from 36.7–38.7%."):
        assert run(text_doc(sentence), "numeric_accuracy") == []

    doc = text_doc("The results are shown in Table 1.",
                   tables=[[["Year", "Value"], ["2020", "10"], ["2021", "20"], ["Total", "30"]]])
    assert by_reason(run(doc, "numeric_accuracy"), "table_total_mismatch") == []


def test_metadata_strong_verification_requires_real_match():
    check = CitationMetadataCheck()
    ref = Reference(label="1", raw="", authors=[],
                    title="Deep Residual Learning for Image Recognition", location=LOC)
    assert check._strong_verification(
        ref, SimpleNamespace(record={"DOI": "10.1000/wrong", "title": ["Microwave imaging"]})) is False
    assert check._strong_verification(
        ref, SimpleNamespace(record={"DOI": "10.1000/wrong",
                                     "title": ["Deep Residual Learning for Image Recognition"]})) is True