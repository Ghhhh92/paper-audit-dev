"""被引文献撤稿提示的测试。"""

from __future__ import annotations

import httpx

from paper_audit.checks import Services
from paper_audit.models import Location, Reference, Status
from paper_audit.sources.base import BibRecord
from paper_audit.sources.resolver import bib_to_crossref

from .conftest import by_reason, run, text_doc
from .fake_crossref import record

DOI = "10.5555/retracted.2020.1"
TITLE = "A Retracted Study of Something Important"


def _doc():
    ref = Reference(label="1", raw=f"[1] Zhang, S. {TITLE}. 2020.", doi=DOI, title=TITLE,
                    authors=["Zhang, San"], year="2020", venue="Journal of Simulated Studies",
                    location=Location(page=1, bboxes=[(0, 0, 10, 10)]))
    doc = text_doc("As shown in [1], the effect is significant.")
    doc.references = [ref]
    return doc


def _services(handler):
    return Services(http=httpx.Client(transport=httpx.MockTransport(handler)))


def test_crossref_retraction_is_reported_as_advisory():
    item = record(DOI, TITLE, [("Zhang", "San")], 2020, "Journal of Simulated Studies")
    item["updated-by"] = [{"type": "retraction", "DOI": "10.9999/retraction.1"}]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": item})
        return httpx.Response(404)

    findings = run(_doc(), "reference_existence", services=_services(handler))
    retracted = by_reason(findings, "cited_work_retracted")
    assert len(retracted) == 1
    assert retracted[0].status == Status.ADVISORY
    assert "撤稿" in retracted[0].title
    assert "撤稿声明 DOI" in retracted[0].evidence[0].text


def test_normal_record_has_no_retraction_finding():
    item = record(DOI, TITLE, [("Zhang", "San")], 2020, "Journal of Simulated Studies")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": item})
        return httpx.Response(404)

    findings = run(_doc(), "reference_existence", services=_services(handler))
    assert not by_reason(findings, "cited_work_retracted")


def test_openalex_retraction_flag_is_propagated():
    """额外来源的 retracted 标记转换后不能丢，检查项才能据此提示撤稿。"""
    record_ = BibRecord(source="openalex", title=TITLE, retracted=True,
                        retraction_note="撤稿声明 DOI：10.9999/retraction.2")
    converted = bib_to_crossref(record_)
    assert converted["retracted"] is True
    assert "10.9999/retraction.2" in converted["retraction_note"]
