"""测试公共工具。所有测试都离线运行：外部数据库、AI 图像识别接口都用模拟实现代替。

样例论文 fixtures/sample_paper.pdf 中预埋的错误见 fixtures/EXPECTED.md；
fixtures/clean_paper.pdf 是改正了全部错误的版本，任何核查项都不应在上面报告问题。
中文样例在 fixtures/zh/，预埋的错误见 fixtures/zh/EXPECTED_zh.md。
"""

from __future__ import annotations

import os
from pathlib import Path

# 测试默认关闭外部接口的 SQLite 持久缓存：模拟接口的数据不能写进真实缓存目录，
# 否则不同测试、不同次运行之间会互相污染。需要测缓存的用例自己建临时 Cache。
os.environ.setdefault("PA_SOURCE_CACHE", "0")
# 测试不读取本机 .env 里的大模型配置，避免单元测试意外调用真实接口。
os.environ.setdefault("PA_LLM_BASE_URL", "")
os.environ.setdefault("PA_LLM_MODEL", "")
os.environ.setdefault("PA_LLM_API_KEY", "")
os.environ.setdefault("PA_LLM_REVIEW", "0")
os.environ.setdefault("PA_EXTRA_SOURCES", "")
os.environ.setdefault("PA_SERPAPI_KEY", "")

import pytest

from paper_audit.checks import Services
from paper_audit.models import Finding, Location, PaperDoc, Sentence, Table
from paper_audit.parser import parse_pdf
from paper_audit.review import run_checks

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE_PDF = FIXTURES / "sample_paper.pdf"
CLEAN_PDF = FIXTURES / "clean_paper.pdf"
ZH = FIXTURES / "zh"
ZH_SAMPLE_PDF = ZH / "zh_sample.pdf"                  # 中文期刊（xelatex 双栏），含预埋错误
ZH_CLEAN_PDF = ZH / "zh_clean.pdf"
ZH_THESIS_PDF = ZH / "zh_thesis_sample.pdf"           # 学位论文（Word 导出），含预埋错误
ZH_THESIS_CLEAN_PDF = ZH / "zh_thesis_clean.pdf"
ZH_THESIS_FULL_PDF = ZH / "zh_thesis_full.pdf"        # 完整学位论文结构（封面、目录、页眉页脚），内容无错误


@pytest.fixture(scope="session")
def sample_doc() -> PaperDoc:
    return parse_pdf(SAMPLE_PDF)


@pytest.fixture(scope="session")
def clean_doc() -> PaperDoc:
    return parse_pdf(CLEAN_PDF)


@pytest.fixture(scope="session")
def zh_doc() -> PaperDoc:
    return parse_pdf(ZH_SAMPLE_PDF)


@pytest.fixture(scope="session")
def zh_clean_doc() -> PaperDoc:
    return parse_pdf(ZH_CLEAN_PDF)


@pytest.fixture(scope="session")
def zh_thesis_doc() -> PaperDoc:
    return parse_pdf(ZH_THESIS_PDF)


@pytest.fixture(scope="session")
def zh_thesis_clean_doc() -> PaperDoc:
    return parse_pdf(ZH_THESIS_CLEAN_PDF)


@pytest.fixture(scope="session")
def zh_thesis_full_doc() -> PaperDoc:
    return parse_pdf(ZH_THESIS_FULL_PDF)


def text_doc(*sentences: str, kind: str = "body", section: str = "", tables: list[list[list[str]]] | None = None,
             **objects) -> PaperDoc:
    """用几句话（和可选的表格）构造一个最小的 PaperDoc，用来单独测试某种写法。

    tables 中每个表是二维列表，第 0 行为表头，表号依次为 1、2……；
    objects 可以传 figures=[Figure(...)] 等其他对象。
    """
    loc = Location(page=1, bboxes=[(0, 0, 100, 10)])
    sents = [Sentence(id=f"s-{i + 1}", text=t, kind=kind, section=section, location=loc)
             for i, t in enumerate(sentences)]
    tbls = [Table(label=str(i + 1), caption=f"表 {i + 1}", location=loc, rows=rows, page=1)
            for i, rows in enumerate(tables or [])]
    return PaperDoc(filename="synthetic.pdf", page_count=1, sentences=sents, tables=tbls, **objects)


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
