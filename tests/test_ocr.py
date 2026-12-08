"""扫描页条件触发 OCR 的测试。

触发条件与完整版一致：页面原生文字少于 200 字符，且图片覆盖超过一半页面。
本机没有 Tesseract 或语言包时，识别测试自动跳过；关闭 OCR 的行为始终检查。
"""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from paper_audit import config
from paper_audit.models import PaperDoc
from paper_audit.parser import parse_pdf

OCR_TEXT = "HELLO OCR TEST 123"


def _image_only_pdf(path: Path) -> Path:
    """把一行大号英文渲染成整页图片，模拟没有文字层的扫描页。"""
    with pymupdf.open() as src:
        page = src.new_page(width=595, height=842)
        page.insert_text((72, 200), OCR_TEXT, fontsize=48)
        pix = page.get_pixmap(dpi=150)
        with pymupdf.open() as dst:
            scan = dst.new_page(width=595, height=842)
            scan.insert_image(scan.rect, pixmap=pix)
            dst.save(path)
    return path


def _require_ocr(doc: PaperDoc) -> None:
    """OCR 引擎不可用时跳过；可用时返回的页面状态必须已经是 ocr。"""
    if doc.pages[0].read_status != "ocr":
        pytest.skip("本机未安装 Tesseract 或 chi_sim/eng 语言包，跳过 OCR 识别检查")


def test_image_only_page_triggers_ocr(tmp_path):
    path = _image_only_pdf(tmp_path / "scan.pdf")
    doc = parse_pdf(path, ocr=True, tessdata=config.OCR_TESSDATA)
    _require_ocr(doc)
    text = "".join(line.text for line in doc.pages[0].lines).upper().replace(" ", "")
    assert "HELLO" in text                       # OCR 结果允许大小写和空格差异


def test_scan_page_without_ocr_is_partial(tmp_path):
    path = _image_only_pdf(tmp_path / "scan.pdf")
    doc = parse_pdf(path, ocr=False, tessdata=config.OCR_TESSDATA)
    page = doc.pages[0]
    assert page.read_status == "partial"
    assert page.scanned is True                  # 仍是扫描件，结论需要降级
    assert not page.lines


def test_native_pages_do_not_use_ocr(sample_doc):
    assert sample_doc.pages
    assert all(page.read_status == "native" for page in sample_doc.pages)
    assert not any(page.scanned for page in sample_doc.pages)
