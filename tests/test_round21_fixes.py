"""第21轮：覆盖率降级、占比舍入容忍、作者解析与发表来源噪声修复回归。"""

from __future__ import annotations

import httpx

from types import SimpleNamespace

from paper_audit.checks import Services
from paper_audit.checks._crossref import _surnames_equivalent
from paper_audit.checks.article_status import (_europepmc_lookup, _filename_dois, _openalex_lookup,
                                                _title_matches)
from paper_audit.checks.citation_metadata import _venue_abbreviation_compatible, _venue_unreliable
from paper_audit.models import Equation, Figure, Line, Location, Page, Status
from paper_audit.parser import parse_reference
from paper_audit.parser.references import author_surname, split_authors

from .conftest import by_reason, run, text_doc

LOC = Location(page=1, bboxes=[(0, 0, 10, 10)], quote="")


def test_sparse_and_far_beyond_numbering_is_downgraded_to_suspected():
    figs = [Figure(label="1", caption="Figure 1", location=LOC)]
    doc = text_doc("As shown in Figure 2 and Figure 3.", figures=figs)
    missing = by_reason(run(doc, "numbering"), "figure_number_missing")
    assert missing and all(f.status == Status.SUSPECTED for f in missing)

    many = [Figure(label=str(i), caption=f"Figure {i}", location=LOC) for i in range(1, 11)]
    doc2 = text_doc("See Figure 14 for details.", figures=many)
    missing2 = by_reason(run(doc2, "numbering"), "figure_number_missing")
    assert len(missing2) == 1 and missing2[0].status == Status.SUSPECTED

    eqs = [Equation(label=str(i), location=LOC) for i in range(1, 11)]
    doc3 = text_doc("See Eq. (17) for the full expression.", equations=eqs)
    missing3 = by_reason(run(doc3, "numbering"), "equation_number_missing")
    assert len(missing3) == 1 and missing3[0].status == Status.SUSPECTED


def test_ratio_mismatch_tolerates_sub_one_percentage_point_rounding():
    for sentence in ("51/65 (79%) samples were positive.",
                     "15/319 (4.8%) participants reported the outcome."):
        doc = text_doc(sentence)
        assert by_reason(run(doc, "numeric_accuracy"), "ratio_mismatch") == [], sentence
    bad = text_doc("Of the 120 participants, 45 (37.5%) were experts and 30 (26.0%) were students.")
    findings = by_reason(run(bad, "numeric_accuracy"), "ratio_mismatch")
    assert findings and findings[0].status == Status.CONFIRMED


def test_apa_mixed_full_name_and_initial_pairs_parse_authors():
    authors = split_authors("Bates, D., Mächler, M., Ben Bolker & Walker, S.")
    assert [author_surname(a) for a in authors] == ["Bates", "Mächler", "Bolker", "Walker"]
    ref = parse_reference(
        "Bates, D., Mächler, M., Ben Bolker & Walker, S. Fitting linear mixed-effects models "
        "using lme4. J. Stat. Softw. 67, 1–48 (2015).", "79", LOC)
    assert [author_surname(a) for a in ref.authors] == ["Bates", "Mächler", "Bolker", "Walker"]


def test_unicode_initials_and_trailing_title_words_are_not_authors():
    assert [author_surname(a) for a in split_authors("Kaya, ˙I., Uzmay, C., Ayyılmaz, T.")] == [
        "Kaya", "Uzmay", "Ayyılmaz"]
    assert [author_surname(a) for a in split_authors("Tın Ö, Kaya A, Güzen SA.")] == [
        "Tın", "Kaya", "Güzen"]
    assert author_surname("Jiménez-Molina Á") == "Jiménez-Molina"
    assert author_surname("Zheng C-Y") == "Zheng"
    assert split_authors("Spyrou G, Appelgren D, Rosén A, Ingelsson B, Sizing Up Extracellular DNA") == [
        "Spyrou G", "Appelgren D", "Rosén A", "Ingelsson B"]
    assert split_authors("Zheng P, Zhou C, Ding Y, Duan S, Disulfidptosis") == [
        "Zheng P", "Zhou C", "Ding Y", "Duan S"]
    assert split_authors("Cite this article: Park S-J, Chae S and Park H-S") == [
        "Park S-J", "Chae S", "Park H-S"]
    assert _surnames_equivalent("Tın", "TIN")
    assert _surnames_equivalent("Barth-Vedoy", "Vedøy")
    assert _surnames_equivalent("Lu’mu Cahyadi", "Lu'mu")


def test_venue_abbreviations_and_unreliable_venue_noise_are_suppressed():
    for abbr, full in [
        ("J Exp Bot", "Journal of Experimental Botany"),
        ("Reg Anesth Pain Med", "Regional Anesthesia and Pain Medicine"),
        ("Zool Anz", "Zoologischer Anzeiger - A Journal of Comparative Zoology"),
        ("DNA", "Mitochondrial DNA Part A"),
    ]:
        assert _venue_abbreviation_compatible(abbr, full), (abbr, full)
    bad = SimpleNamespace(venue="Using functional magnetic resonance imaging to assess pain",
                          title="Using functional magnetic resonance imaging to assess pain")
    assert _venue_unreliable(bad)
    bad2 = SimpleNamespace(venue="PMID: 16410525", title="Some title")
    assert _venue_unreliable(bad2)
    good = SimpleNamespace(venue="Journal of Biological Chemistry", title="A different title")
    assert not _venue_unreliable(good)


def test_europepmc_retracted_publication_is_confirmed_with_notice_doi():
    doi = "10.1371/journal.pone.0121529"
    title = "Biochanin A Gastroprotective Effects in Ethanol-Induced Gastric Mucosal Ulceration in Rats"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": {
                "DOI": doi, "title": [title], "author": [{"family": "Zhang"}]}})
        if request.url.host == "www.ebi.ac.uk":
            return httpx.Response(200, json={"resultList": {"result": [{
                "doi": doi, "title": title,
                "pubTypeList": {"pubType": ["Retracted Publication", "Journal Article"]},
                "commentCorrectionList": {"commentCorrection": [{
                    "type": "Retraction in",
                    "reference": "PLoS One. 2023 Nov 10;18(11):e0294005. doi: 10.1371/journal.pone.0294005"}]},
            }]}})
        return httpx.Response(404)

    line = Line(text=f"https://doi.org/{doi}", page=1, bbox=(10, 10, 200, 25), block=1)
    doc = text_doc("This paper reports an experiment.", title=title,
                   pages=[Page(number=1, width=600, height=800, lines=[line])])
    doc.filename = "10-1371-journal-pone-0121529.pdf"
    services = Services(http=httpx.Client(transport=httpx.MockTransport(handler)))
    findings = by_reason(run(doc, "article_status", services=services), "article_retracted")
    assert len(findings) == 1 and findings[0].status == Status.CONFIRMED
    assert "Europe PMC" in findings[0].details["source"]
    assert "10.1371/journal.pone.0294005" in findings[0].details["notice_dois"]


def test_openalex_retracted_flag_conversion_and_europepmc_lookup():
    doi = "10.1172/jci.insight.125172"

    def handler(request: httpx.Request) -> httpx.Response:
        if "api.openalex.org" in str(request.url):
            return httpx.Response(200, json={"doi": f"https://doi.org/{doi}", "title": "T",
                                             "is_retracted": True})
        if "ebi.ac.uk" in str(request.url):
            return httpx.Response(200, json={"resultList": {"result": [{
                "doi": doi, "title": "T", "pubTypeList": {"pubType": ["Retracted Publication"]}}]}})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    oa = _openalex_lookup(http, doi)
    assert oa and oa["retracted"] is True
    epmc = _europepmc_lookup(http, doi)
    assert epmc and epmc["retracted"] is True and epmc["DOI"] == doi


def test_plos_filename_recovers_dot_doi_candidate():
    candidates = _filename_dois("10-1371-journal-pone-0121529.pdf")
    assert "10.1371/journal.pone.0121529" in candidates
    assert "10.1371/journal.pone.0294005" in _filename_dois("10-1371-journal-pone-0294005.pdf")
    # 多段 DOI 的每个连字符都可能是点号（JCI Insight 文件名 → jci.insight.129270）
    assert "10.1172/jci.insight.129270" in _filename_dois("10-1172-jci-insight-129270.pdf")


def test_vancouver_broken_spacing_authors_and_apa_ellipsis_are_kept():
    got = split_authors("Humphrey N, Kalambouka A, Wigelsworth M, Lendrum A, Deighton J, Wolp ert M")
    assert len(got) == 6 and got[-1] == "Wolp ert M"
    got = split_authors("Raver CC, Roy AL, Pressler E, Ursache AM, Charles McCoy D")
    assert len(got) == 5 and got[-1] == "Charles McCoy D"
    got = split_authors("Reid MJ, Webster- Stratton C")
    assert got == ["Reid MJ", "Webster- Stratton C"]
    got = split_authors("Walker TJ, Tullar JM, Diamond PM, Kohl HW 3rd, Amick BC 3rd")
    assert len(got) == 5 and got[-2:] == ["Kohl HW 3rd", "Amick BC 3rd"]
    got = split_authors("Knoop J, Dekker J, Klein J-P, Van Der Leeden M, Van Der Esch M, "
                        "Reiding D and Steultjens MPM")
    assert len(got) == 7 and got[-1] == "Steultjens MPM"
    # APA 的 “. . .” 省略号不能作为作者，也不能让作者姓氏提取崩溃
    got = split_authors("Keenan, M., Kourea, L., . . . & Gallagher, S.")
    assert got == ["Keenan, M.", "Kourea, L.", "Gallagher, S."]
    assert author_surname(". .") == ""
    assert split_authors("Samakovli D, Hatzopoulos P, Samaj J (2020)") == [
        "Samakovli D", "Hatzopoulos P", "Samaj J"]
    # “and Ranjith Santhosh Kumar, D. S.” 是完整姓名前缀 + 姓, 缩写，不是两位作者
    got = split_authors("Senthilkumar, P., Surendran, L., Sudhagar, B., and Ranjith Santhosh Kumar, D. S.")
    assert got[-1] == "Ranjith Santhosh Kumar, D. S." and len(got) == 4


def test_author_parser_keeps_particles_hyphen_initials_and_trailing_authors():
    assert split_authors("Petit, P., Feuillet-Palma, C., Della Rocca, M. L. & Lafarge, P.") == [
        "Petit, P.", "Feuillet-Palma, C.", "Della Rocca, M. L.", "Lafarge, P."]
    assert split_authors("Poopathi, S., De Britto, L. J., Praba, V. L., Mani, C., and Praveen, M.") == [
        "Poopathi, S.", "De Britto, L. J.", "Praba, V. L.", "Mani, C.", "Praveen, M."]
    assert len(split_authors("Supraja, N., Prasad, T. N. V. K. V., Krishna, T. G., and David, E.")) == 4
    assert len(split_authors("Venkatesan, J., Manivasagan, P., Kim, S.-K., Kirthi, A. V., "
                             "Marimuthu, S., and Rahuman, A. A.")) == 6
    assert split_authors("Dobin A, Davis CA, Schlesinger F, Drenkow J, Zaleski C, Jha S, Batut P, "
                         "Chaisson M, Gingeras TRJB")[-1] == "Gingeras TRJB"
    assert split_authors("Liu C, Atanasov KE, Tiburcio AF, Alca´zar R")[-1] == "Alca´zar R"
    assert split_authors("Knoop J, Dekker J, Klein J-P, Van Der Leeden M, Van Der Esch M, "
                         "Reiding D and Steultjens MPM")[-1] == "Steultjens MPM"


def test_article_status_title_matches_when_pdf_title_is_record_title_substring():
    doc = text_doc("Body.", title="Carboxymethyl Cellulose Fabricated Silver-Based Nanocomposite "
                                  "for Various Therapeutic Applications")
    record = {"title": ["Green Synthesis and Characterization of Carboxymethyl Cellulose Fabricated "
                        "Silver-Based Nanocomposite for Various Therapeutic Applications"]}
    assert _title_matches(doc, record) >= 0.85


def test_article_status_accepts_container_title_when_pdf_title_is_journal_name():
    doi = "10.1371/journal.pone.0157431"
    title = "The Gastroprotective Effect of Vitex pubescens Leaf Extract against Ethanol-Provoked Ulcer"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": {
                "DOI": doi, "title": [title], "container-title": ["PLOS ONE"]}})
        if request.url.host == "www.ebi.ac.uk":
            return httpx.Response(200, json={"resultList": {"result": [{
                "doi": doi, "title": title,
                "journalInfo": {"journal": {"title": "PLOS ONE"}},
                "pubTypeList": {"pubType": ["Retracted Publication", "Journal Article"]},
            }]}})
        return httpx.Response(404)

    doc = text_doc("This paper reports an experiment.", title="PLOS ONE",
                   pages=[Page(number=1, width=600, height=800, lines=[])])
    doc.filename = "10-1371-journal-pone-0157431.pdf"
    services = Services(http=httpx.Client(transport=httpx.MockTransport(handler)))
    findings = by_reason(run(doc, "article_status", services=services), "article_retracted")
    assert len(findings) == 1 and findings[0].status == Status.CONFIRMED
    assert "Europe PMC" in findings[0].details["source"]