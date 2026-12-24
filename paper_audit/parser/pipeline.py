"""解析流程：把 PDF 变成 PaperDoc。"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable, Optional

import pymupdf

from ..models import Location, PaperDoc
from ..pdf_lock import PYMUPDF_LOCK
from . import layout, objects, references, regions, sentences
from .text import TextStream

# 解析进度回调：(阶段代码, 当前实际动作, 解析阶段内比例 0–1)。只用于展示进度，不改变解析结果。
ProgressCallback = Callable[[str, str, float], None]


def _report(progress: Optional[ProgressCallback], stage: str, message: str, fraction: float) -> None:
    if progress is None:
        return
    try:
        progress(stage, message, max(0.0, min(1.0, fraction)))
    except Exception:
        # 进度回调失败不能影响文档解析
        pass


def parse_pdf(path: str | Path, filename: Optional[str] = None, *, ocr: bool = True,
              tessdata: str = "", progress: Optional[ProgressCallback] = None) -> PaperDoc:
    """依次：读出视觉行并分段 → 标注区域 → 检测表格区域 → 切句子、找引用 → 参考文献 → 图表公式对象。

    ocr/tessdata 只影响扫描页：原生文字很少且图片覆盖过半时才调用 Tesseract。
    整个解析过程持有进程内 PDF 锁：PyMuPDF 并发调用会让表格/版面结果串掉，
    解析线程与接口截图、AI 图像检测之间也要互斥。
    """
    with PYMUPDF_LOCK:
        if progress is None:
            return _parse_pdf(path, filename, ocr=ocr, tessdata=tessdata)
        return _parse_pdf(path, filename, ocr=ocr, tessdata=tessdata, progress=progress)


def _parse_pdf(path: str | Path, filename: Optional[str], *, ocr: bool, tessdata: str,
               progress: Optional[ProgressCallback] = None) -> PaperDoc:
    path = Path(path)
    timings: dict[str, float] = {}
    total_start = time.perf_counter()
    _report(progress, "pymupdf_open", "PyMuPDF 调用中（打开 PDF）", 0.0)
    with pymupdf.open(path) as pdf:
        if pdf.needs_pass:
            raise RuntimeError(f"PDF 已加密，无法读取：{path.name}")
        if pdf.page_count <= 0:
            raise RuntimeError(f"PDF 没有可读取的页面（页数为 0）：{path.name}")
        dense: dict[int, list] = {}            # 矢量图形特别多的页：版面阶段读出的图形，表格检测复用
        mark = time.perf_counter()
        pages = layout.read_document(pdf, dense, ocr=ocr, tessdata=tessdata, progress=progress)
        timings["layout"] = _elapsed(mark)
        lines = [ln for p in pages for ln in p.lines]
        mark = time.perf_counter()
        _report(progress, "regions", "正在识别标题与正文区域", 0.58)
        title = regions.mark_regions(lines, layout.body_font_size(lines), {p.number: p.height for p in pages})
        timings["regions"] = _elapsed(mark)
        mark = time.perf_counter()
        _report(progress, "tables", "正在检测表格（PyMuPDF）", 0.68)
        page_tables = objects.detect_tables(pdf, lines, dense)
        timings["tables"] = _elapsed(mark)
        mark = time.perf_counter()
        _report(progress, "sentences", "正在切分句子与引用", 0.78)
        sents, citations = sentences.build_sentences(lines)
        timings["sentences"] = _elapsed(mark)
        mark = time.perf_counter()
        _report(progress, "references", "正在解析参考文献", 0.86)
        refs = references.parse_references(lines)
        citations = sentences.drop_numeric_intervals(citations, refs)
        citations.extend(sentences.extract_author_year_citations(sents, refs))
        timings["references"] = _elapsed(mark)
        mark = time.perf_counter()
        _report(progress, "objects", "正在提取图、表、公式", 0.94)
        figures, tables, equations = objects.build_objects(lines)
        objects.fill_tables(tables, page_tables, pdf)
        objects.fill_empty_tables_with_layout(pdf, tables)
        # 只有表注、找不到表体的（如提示词示例框被当成表注）不是数据表格，不放进 tables；
        # 但表号要记下来，否则正文引用它会被误报成「表 N 不存在」。
        caption_only = objects.caption_only_tables(tables, page_tables, lines)
        if caption_only:
            only = set(caption_only)
            tables = [t for t in tables if t.label not in only]
        timings["objects"] = _elapsed(mark)
    timings["total"] = _elapsed(total_start)
    doc = PaperDoc(filename=filename or path.name, page_count=len(pages), title=title, pages=pages,
                   sentences=sents, references=refs, citations=citations,
                   figures=figures, tables=tables, equations=equations,
                   caption_only_tables=caption_only)
    doc.parse_quality["timings"] = timings
    _report(progress, "parsed", "文档解析完成", 0.96)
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
