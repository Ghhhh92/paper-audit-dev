"""解析质量契约测试：对象置信度、低置信降级、参考文献不完整时的处理。"""

from __future__ import annotations

import httpx

from paper_audit.checks import Services
from paper_audit.models import (Equation, Figure, Finding, Location, Page, PaperDoc, Reference, Table, Severity,
                                Status)
from paper_audit.quality import assess_parse_quality, downgrade_low_confidence
from paper_audit.review import run_checks

from .fake_crossref import FakeCrossref

LOC = Location(page=1, bboxes=[(0, 0, 100, 20)])


def _ref(label: str, **kwargs) -> Reference:
    return Reference(label=label, raw=kwargs.pop("raw", "[1] A paper."), location=LOC, **kwargs)


def test_assess_parse_quality_marks_partial_and_missing():
    doc = PaperDoc(
        filename="demo.pdf", page_count=1,
        references=[
            _ref("1", title="A complete paper", authors=["Zhang San"], year="2024", venue="Journal"),
            _ref("2", title="Only a title"),
            _ref("3", raw="", title=""),
            _ref("4", doi="10.1000/xyz"),
        ],
        figures=[
            Figure(label="1", caption="Figure 1: result", location=LOC, image_bboxes=[(0, 0, 50, 50)]),
            Figure(label="2", caption="", location=Location(page=1, bboxes=[])),
        ],
        tables=[
            Table(label="1", caption="Table 1", location=LOC, rows=[["A", "B"], ["1", "2"]], page=1),
            Table(label="2", caption="Table 2", location=LOC, page=1),
        ],
        equations=[Equation(label="1", location=LOC)],
    )
    quality = assess_parse_quality(doc)

    assert [ref.parse_status for ref in doc.references] == ["parsed", "partial", "missing", "partial"]
    assert [fig.parse_status for fig in doc.figures] == ["parsed", "partial"]
    assert [table.parse_status for table in doc.tables] == ["parsed", "missing"]
    assert quality["tables"] == {"total": 2, "parsed": 1, "partial": 0, "missing": 1, "min_confidence": 0.2}


def test_downgrade_absence_when_object_type_has_no_confident_parse():
    doc = PaperDoc(
        filename="demo.pdf", page_count=1,
        tables=[Table(label="1", caption="Table 1", location=LOC, page=1)],
        figures=[Figure(label="1", caption="Figure 1: result", location=LOC, image_bboxes=[(0, 0, 50, 50)])],
    )
    assess_parse_quality(doc)
    finding = Finding(id="numbering-1", check_id="numbering", status=Status.CONFIRMED,
                      severity=Severity.MAJOR, reason_code="table_number_missing",
                      title="正文提到的表 2 不存在", location=LOC)
    figure_finding = Finding(id="numbering-2", check_id="numbering", status=Status.CONFIRMED,
                             severity=Severity.MAJOR, reason_code="figure_number_missing",
                             title="正文提到的图 2 不存在", location=LOC)

    assert downgrade_low_confidence(doc, [finding, figure_finding]) == 1
    assert finding.status == Status.SUSPECTED
    assert finding.details["parse_downgrade"]
    assert figure_finding.status == Status.CONFIRMED      # 图有高置信对象，不因表格解析差而连带降级


def test_downgrade_only_findings_on_incomplete_pages():
    doc = PaperDoc(
        filename="mixed.pdf", page_count=2,
        pages=[Page(number=1, width=100, height=100),
               Page(number=2, width=100, height=100, read_status="partial")],
    )
    native = Finding(id="numeric_accuracy-1", check_id="numeric_accuracy", status=Status.CONFIRMED,
                     severity=Severity.MAJOR, reason_code="value_out_of_bounds",
                     title="第 1 页的数值越界", location=Location(page=1, bboxes=[(0, 0, 10, 10)]))
    partial = Finding(id="numeric_accuracy-2", check_id="numeric_accuracy", status=Status.CONFIRMED,
                      severity=Severity.MAJOR, reason_code="value_out_of_bounds",
                      title="第 2 页的数值越界", location=Location(page=2, bboxes=[(0, 0, 10, 10)]))

    quality = assess_parse_quality(doc)
    assert quality["pages"] == {"total": 2, "native": 1, "ocr": 0, "partial": 1,
                                "failed": 0, "scanned": 0}
    assert downgrade_low_confidence(doc, [native, partial]) == 1
    assert native.status == Status.CONFIRMED              # 第 1 页是原生文字，不受第 2 页影响
    assert partial.status == Status.SUSPECTED
    assert "第 2 页" in partial.details["parse_downgrade"]


def test_scanned_page_downgrade_note():
    doc = PaperDoc(
        filename="scan.pdf", page_count=2,
        pages=[Page(number=1, width=100, height=100),
               Page(number=2, width=100, height=100, scanned=True, read_status="ocr")],
    )
    finding = Finding(id="numeric_accuracy-1", check_id="numeric_accuracy", status=Status.CONFIRMED,
                      severity=Severity.MAJOR, reason_code="value_out_of_bounds",
                      title="扫描页上的数值越界", location=Location(page=2, bboxes=[(0, 0, 10, 10)]))

    assess_parse_quality(doc)
    assert downgrade_low_confidence(doc, [finding]) == 1
    assert finding.status == Status.SUSPECTED
    assert "OCR" in finding.details["parse_downgrade"]


def test_reference_existence_skips_unparsed_reference():
    doc = PaperDoc(filename="demo.pdf", page_count=1,
                   references=[_ref("1", raw="", title="")])
    assess_parse_quality(doc)
    http = httpx.Client(transport=httpx.MockTransport(FakeCrossref()))

    runs, findings = run_checks(doc, Services(http=http), ["reference_existence"])

    assert runs[0].status == "done"
    assert findings[0].status == Status.NOT_ASSESSABLE
    assert findings[0].reason_code == "reference_parse_incomplete"
