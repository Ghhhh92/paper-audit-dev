"""解析流程：把 PDF 变成 PaperDoc。"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

import pymupdf

from ..models import Location, PaperDoc
from ..pdf_lock import PYMUPDF_LOCK
from . import layout, objects, references, regions, sentences
from .text import TextStream


def parse_pdf(path: str | Path, filename: Optional[str] = None, *, ocr: bool = True,
              tessdata: str = "") -> PaperDoc:
    """依次：读出视觉行并分段 → 标注区域 → 检测表格区域 → 切句子、找引用 → 参考文献 → 图表公式对象。

    ocr/tessdata 只影响扫描页：原生文字很少且图片覆盖过半时才调用 Tesseract。
    整个解析过程持有进程内 PDF 锁：PyMuPDF 并发调用会让表格/版面结果串掉，
    解析线程与接口截图、AI 图像检测之间也要互斥。
    """
    with PYMUPDF_LOCK:
        return _parse_pdf(path, filename, ocr=ocr, tessdata=tessdata)


def _parse_pdf(path: str | Path, filename: Optional[str], *, ocr: bool, tessdata: str) -> PaperDoc:
    path = Path(path)
    timings: dict[str, float] = {}
    total_start = time.perf_counter()
    with pymupdf.open(path) as pdf:
        dense: dict[int, list] = {}            # 矢量图形特别多的页：版面阶段读出的图形，表格检测复用
        mark = time.perf_counter()
        pages = layout.read_document(pdf, dense, ocr=ocr, tessdata=tessdata)
        timings["layout"] = _elapsed(mark)
        lines = [ln for p in pages for ln in p.lines]
        mark = time.perf_counter()
        title = regions.mark_regions(lines, layout.body_font_size(lines), {p.number: p.height for p in pages})
        timings["regions"] = _elapsed(mark)
        mark = time.perf_counter()
        page_tables = objects.detect_tables(pdf, lines, dense)
        timings["tables"] = _elapsed(mark)
        mark = time.perf_counter()
        sents, citations = sentences.build_sentences(lines)
        timings["sentences"] = _elapsed(mark)
        mark = time.perf_counter()
        refs = references.parse_references(lines)
        citations = sentences.drop_numeric_intervals(citations, refs)
        timings["references"] = _elapsed(mark)
        mark = time.perf_counter()
        figures, tables, equations = objects.build_objects(lines)
        objects.fill_tables(tables, page_tables, pdf)
        objects.fill_empty_tables_with_layout(pdf, tables)
        timings["objects"] = _elapsed(mark)
    timings["total"] = _elapsed(total_start)
    doc = PaperDoc(filename=filename or path.name, page_count=len(pages), title=title, pages=pages,
                   sentences=sents, references=refs, citations=citations,
                   figures=figures, tables=tables, equations=equations)
    doc.parse_quality["timings"] = timings
    return doc


def _elapsed(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


def locate_text(doc: PaperDoc, text: str, page: Optional[int] = None) -> Optional[Location]:
    """在原文中找一小段文字（不跨行），返回位置；找不到返回 None。可指定优先查找的页。"""
    lines = doc.lines()
    if page is not None:
        lines = sorted(lines, key=lambda ln: ln.page != page)
    for ln in lines:
        i = ln.text.find(text)
        if i >= 0:
            return TextStream.from_lines([ln]).locate(i, i + len(text))
    return None
