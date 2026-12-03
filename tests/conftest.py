"""测试公共工具。所有测试都离线运行：外部数据库、AI 图像识别接口都用模拟实现代替。

样例论文 fixtures/sample_paper.pdf 中预埋的错误见 fixtures/EXPECTED.md；
fixtures/clean_paper.pdf 是改正了全部错误的版本，任何核查项都不应在上面报告问题。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from paper_audit.checks import Services
from paper_audit.models import Finding, PaperDoc
from paper_audit.parser import parse_pdf
from paper_audit.review import run_checks

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE_PDF = FIXTURES / "sample_paper.pdf"
CLEAN_PDF = FIXTURES / "clean_paper.pdf"


@pytest.fixture(scope="session")
def sample_doc() -> PaperDoc:
    return parse_pdf(SAMPLE_PDF)


@pytest.fixture(scope="session")
def clean_doc() -> PaperDoc:
    return parse_pdf(CLEAN_PDF)


def run(doc: PaperDoc, check_id: str, services: Services | None = None, pdf: Path = SAMPLE_PDF) -> list[Finding]:
    """运行单个核查项，返回发现项。默认离线（services.http 为 None）。"""
    services = services or Services(pdf_path=pdf)
    if services.pdf_path is None:
        services.pdf_path = pdf
    runs, findings = run_checks(doc, services, [check_id])
    assert runs and runs[0].status == "done", f"{check_id}：{runs[0].status} {runs[0].error or runs[0].summary}"
    return findings


def by_reason(findings: list[Finding], reason_code: str) -> list[Finding]:
    return [f for f in findings if f.reason_code == reason_code]
