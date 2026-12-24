"""第20轮：论文自身撤稿/更正状态检查（article_status）回归。"""

from __future__ import annotations

import httpx

from paper_audit.checks import Services
from paper_audit.checks.article_status import _article_dois, _status_events
from paper_audit.models import Line, Page, PaperDoc, Status
from paper_audit.parser import parse_reference
from paper_audit.review import run_checks

from .conftest import by_reason, run, text_doc
from .fake_crossref import record

DOI = "10.5555/retracted.2020.1"
TITLE = "A Retracted Study of Something Important"


def _doc(title: str = TITLE, filename: str = "10-5555-retracted-2020-1.pdf") -> PaperDoc:
    doc = text_doc("This paper reports an experiment.", title=title)
    doc.filename = filename
    return doc


def _services(handler):
    return Services(http=httpx.Client(transport=httpx.MockTransport(handler)))


def _handler_for(item: dict, *, only_doi: bool = True):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host != "api.crossref.org":
            return httpx.Response(404)
        if request.url.path.startswith("/works/"):
            return httpx.Response(200, json={"message": item})
        if only_doi:
            return httpx.Response(404)
        return httpx.Response(200, json={"message": {"items": [item]}})
    return handler


def test_article_retraction_is_confirmed_with_location_and_notice_doi():
    item = record(DOI, TITLE, [("Zhang", "San")], 2020, "Journal of Simulated Studies")
    item["updated-by"] = [{"type": "retraction", "DOI": "10.9999/retraction.1"}]
    findings = run(_doc(), "article_status", services=_services(_handler_for(item)))
    retracted = by_reason(findings, "article_retracted")
    assert len(retracted) == 1
    assert retracted[0].status == Status.CONFIRMED
    assert retracted[0].location and retracted[0].location.bboxes
    assert any("10.9999/retraction.1" in ev.text for ev in retracted[0].evidence)
    assert retracted[0].details["article_doi"] == DOI


def test_expression_of_concern_and_correction_are_classified():
    concern = record(DOI, TITLE, [("Zhang", "San")], 2020, "J")
    concern["updated-by"] = [{"type": "expression-of-concern", "DOI": "10.9999/eoc.1"}]
    f1 = run(_doc(), "article_status", services=_services(_handler_for(concern)))
    assert by_reason(f1, "article_expression_of_concern")[0].status == Status.CONFIRMED

    correction = record(DOI, TITLE, [("Zhang", "San")], 2020, "J")
    correction["updated-by"] = [{"type": "correction", "DOI": "10.9999/corr.1"}]
    f2 = run(_doc(), "article_status", services=_services(_handler_for(correction)))
    assert by_reason(f2, "article_corrected")[0].status == Status.ADVISORY


def test_normal_record_reports_nothing():
    item = record(DOI, TITLE, [("Zhang", "San")], 2020, "Journal of Simulated Studies")
    findings = run(_doc(), "article_status", services=_services(_handler_for(item)))
    assert findings == []


def test_offline_pdf_marker_is_detected_and_offline_unmarked_is_not_assessable():
    line = Line(text="RETRACTED", page=1, bbox=(10, 10, 100, 30), block=1, size=18, bold=True)
    doc = PaperDoc(filename="paper.pdf", page_count=1, title="Some paper",
                   pages=[Page(number=1, width=600, height=800, lines=[line])])
    findings = run(doc, "article_status", services=Services())
    assert by_reason(findings, "article_retracted")[0].status == Status.CONFIRMED
    assert by_reason(findings, "article_retracted")[0].location.bboxes == [(10, 10, 100, 30)]

    plain = run(_doc(), "article_status", services=Services())
    assert by_reason(plain, "article_status_offline")[0].status == Status.NOT_ASSESSABLE


def test_lookup_error_is_not_a_false_positive():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json")

    findings = run(_doc(), "article_status", services=_services(handler))
    assert by_reason(findings, "article_status_lookup_failed")[0].status == Status.NOT_ASSESSABLE
    assert not [f for f in findings if f.status in (Status.CONFIRMED, Status.SUSPECTED)]


def test_doi_candidates_and_status_event_parsing():
    doc = _doc(filename="10-1002-ctm2-707.pdf")
    dois = [d for d, _ in _article_dois(doc)]
    assert "10.1002/ctm2-707" in dois and "10.1002/ctm2.707" in dois
    rec = {"title": ["RETRACTED: x"], "updated-by": [{"type": "retraction", "DOI": "10.1/r"}]}
    kinds = [kind for kind, _, _ in _status_events(rec)]
    assert kinds == ["retraction"]
    assert parse_reference("[1] X. Y. 2020.", "1", doc.sentences[0].location).label == "1"