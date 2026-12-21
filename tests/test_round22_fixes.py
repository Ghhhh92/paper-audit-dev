"""第22轮：补充材料图号、Vancouver 作者/页码、作者区损坏与 article_status OCR 豁免回归。"""

from __future__ import annotations

from types import SimpleNamespace

import httpx

from paper_audit.checks import Services
from paper_audit.checks.article_status import _match_identity
from paper_audit.checks.citation_metadata import _author_region_corrupt
from paper_audit.models import Figure, Line, Location, Page, Status
from paper_audit.parser import parse_reference
from paper_audit.parser.references import author_surname, split_authors

from .conftest import by_reason, run, text_doc

LOC = Location(page=1, bboxes=[(0, 0, 10, 10)], quote="")


def test_supplementary_material_main_figure_mentions_are_not_reported_missing():
    front = Line(text="Electronic Supplementary Material (ESI) for Chemical Society Reviews.",
                 page=1, bbox=(10, 10, 500, 25), block=1, kind="front")
    figs = [Figure(label="S1", caption="Figure S1", location=LOC),
            Figure(label="S2", caption="Figure S2", location=LOC)]
    doc = text_doc("These maxium monomer yields were used to construct Figure 14 and Figure 15.",
                   title="Chemicals from lignin",
                   pages=[Page(number=1, width=600, height=800, lines=[front])],
                   figures=figs)
    findings = run(doc, "numbering")
    assert by_reason(findings, "figure_number_missing") == []

    # 普通主文中的缺图仍然要报
    normal = text_doc("As shown in Figure 14.", figures=figs)
    assert by_reason(run(normal, "numbering"), "figure_number_missing")


def test_vancouver_year_colon_volume_semicolon_pages_parses_volume_and_pages():
    raw = ("Adrada B, Wu Y, Yang W. Hyperechoic lesions of the breast: radiologic-histopathologic "
           "correlation. AJR Am J Roentgenol 2013: 200;518–530.")
    ref = parse_reference(raw, "15", LOC)
    assert ref.year == "2013"
    assert ref.volume == "200"
    assert ref.pages == "518-530"
    assert "2013" not in (ref.venue or "")


def test_vancouver_comma_split_surname_and_single_initial_is_merged():
    authors = split_authors("Kerridge WD, Kryvenko ON, Thompson, A, Shah BA")
    assert [author_surname(a) for a in authors] == ["Kerridge", "Kryvenko", "Thompson", "Shah"]


def test_corrupt_author_region_is_detected_and_skips_author_count():
    corrupt = SimpleNamespace(raw="17. Daly CP, Jaeger B, essay SDS“P. Variable appearances of fat necrosis on breast MRI. AJR Am J Roentgenol. 2008;191:1374–80.")
    normal = SimpleNamespace(raw="17. Daly CP, Jaeger B, Sill D. Variable appearances of fat necrosis on breast MRI. AJR Am J Roentgenol. 2008;191:1374–80.")
    assert _author_region_corrupt(corrupt)
    assert not _author_region_corrupt(normal)


def test_article_status_high_identity_match_exempts_scanned_page_ocr_downgrade():
    doi = "10.1371/journal.pone.0046410"
    title = "GREB1 Functions as a Growth Promoter and Is Modulated by IL6/STAT3 in Breast Cancer"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": {
                "DOI": doi, "title": [title],
                "updated-by": [{"type": "retraction", "DOI": "10.1371/journal.pone.0099999"}]}})
        return httpx.Response(404)

    line = Line(text=f"https://doi.org/{doi}", page=1, bbox=(10, 10, 300, 25), block=1)
    doc = text_doc("This paper reports an experiment.", title=title,
                   pages=[Page(number=1, width=600, height=800, scanned=True,
                               read_status="ocr", lines=[line])])
    doc.filename = "10-1371-journal-pone-0046410.pdf"
    services = Services(http=httpx.Client(transport=httpx.MockTransport(handler)))
    findings = by_reason(run(doc, "article_status", services=services), "article_retracted")
    assert len(findings) == 1
    assert findings[0].status == Status.CONFIRMED
    assert findings[0].details["match_basis"] == "doi_text_title"
    assert findings[0].details["identity_confidence"] == "high"
    assert findings[0].details["ocr_downgrade_exempt"] is True
    assert _match_identity(doc, {"DOI": doi, "title": [title],
                                 "_pa_match_basis": "title_search"})[2] is False