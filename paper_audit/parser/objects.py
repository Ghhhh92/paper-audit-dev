"""图、表、公式对象。

- 图、表由图注、表注生成（regions.match_caption 识别），编号支持 “2”“2-1”“2.1”“S1”“IV”。
- 表格内容用 PyMuPDF 的 find_tables 检测。检测比较慢（约 0.3 秒/页），只在有表注的页上运行；
  检测到的表格区域内的文字行标为 kind="table"，不参与句子切分。
- 带编号的公式：非正文块中、行末是 “(1)”“(2-1)” 的行。
"""

from __future__ import annotations

import re
from typing import Optional

import pymupdf

from ..models import BBox, Equation, Figure, Line, Location, Table
from .layout import horizontal_overlap, union_bboxes
from .regions import match_caption
from .text import join_texts, looks_like_prose, normalize_text, tighten_cjk_spaces

SUBFIGURE_RE = re.compile(r"[(（]\s*([a-z])\s*[)）]")
EQUATION_LABEL_RE = re.compile(r"[(（]\s*(\d{1,3}(?:[.\-]\d{1,3})?)\s*[)）]\s*$")

PageTables = dict[int, list]   # 页码 → PyMuPDF 检测到的表格


# ---------------------------------------------------------------------------
# 表格区域
# ---------------------------------------------------------------------------

def detect_tables(pdf: pymupdf.Document, lines: list[Line]) -> PageTables:
    """在有表注的页上检测表格，把表格区域内的行标为 kind="table"。

    先用 PyMuPDF 的默认策略（依据表格线，三线表也能识别）；某个表注附近没有找到时，
    再按文字对齐方式在表注下方（或上方）找无线表格。
    """
    captions = [ln for ln in lines if ln.kind == "caption" and (match_caption(ln.text) or ("", ""))[0] == "table"]
    found: PageTables = {}
    for page_no in sorted({ln.page for ln in captions}):
        page = pdf[page_no - 1]
        try:
            raw = [t for t in page.find_tables().tables if _has_content(t)]
        except Exception:   # 个别 PDF 上 find_tables 会出错，不影响其他部分
            raw = []
        page_lines = [ln for ln in lines if ln.page == page_no]
        for cap in [c for c in captions if c.page == page_no]:
            if _nearest_table(raw, cap.bbox, set()) is None:
                borderless = _borderless_table(page, page_lines, cap)
                if borderless is not None:
                    raw.append(borderless)
        found[page_no] = raw
        for ln in page_lines:
            if ln.kind in ("body", "abstract", "front", "caption") and any(_inside(ln.bbox, t.bbox) for t in raw):
                if not (ln.kind == "caption" and match_caption(ln.text)):
                    ln.kind = "table"
    return found


def _borderless_table(page: pymupdf.Page, page_lines: list[Line], caption: Line):
    """无线表格：表注下方（找不到再看上方）连续的、有明显列间距的行，用 PyMuPDF 的文字对齐策略切单元格。"""
    words = page.get_text("words")
    i = page_lines.index(caption)
    for below, candidates in ((True, page_lines[i + 1:]), (False, page_lines[:i][::-1])):
        rows: list[Line] = []
        for ln in candidates:
            if rows:
                gap = ln.bbox[1] - rows[-1].bbox[3] if below else rows[-1].bbox[1] - ln.bbox[3]
                if gap > 2.5 * max(ln.bbox[3] - ln.bbox[1], 1):
                    break
            if ln.kind not in ("body", "caption", "front", "abstract") or match_caption(ln.text) \
                    or looks_like_prose(ln.text) or _cell_count(ln, words) < 2:
                break
            rows.append(ln)
        if len(rows) >= 2:
            box = union_bboxes([ln.bbox for ln in rows])
            try:
                tables = page.find_tables(clip=pymupdf.Rect(box) + (-2, -2, 2, 2), strategy="text").tables
            except Exception:
                tables = []
            tables = [t for t in tables if _has_content(t) and t.col_count >= 2]
            if tables:
                return max(tables, key=lambda t: (t.bbox[2] - t.bbox[0]) * (t.bbox[3] - t.bbox[1]))
    return None


def _cell_count(line: Line, words: list) -> int:
    """一行里被明显空白（超过一个字宽）隔开的文字段数。"""
    xs = sorted((w[0], w[2]) for w in words if _inside(tuple(w[:4]), line.bbox))
    size = line.size or max(line.bbox[3] - line.bbox[1], 1)
    count, last_x1 = 0, None
    for x0, x1 in xs:
        if last_x1 is None or x0 - last_x1 > 1.0 * size:
            count += 1
        last_x1 = max(last_x1 or x1, x1)
    return count


def _has_content(table) -> bool:
    return any(any((c or "").strip() for c in row) for row in table.extract())


def _inside(box: BBox, region: BBox, tolerance: float = 2.0) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return region[0] - tolerance <= cx <= region[2] + tolerance and region[1] - tolerance <= cy <= region[3] + tolerance


# ---------------------------------------------------------------------------
# 图、表、公式对象
# ---------------------------------------------------------------------------

def build_objects(lines: list[Line]) -> tuple[list[Figure], list[Table], list[Equation]]:
    figures: list[Figure] = []
    tables: list[Table] = []
    seen: set[tuple[str, str]] = set()

    caption_blocks: dict[int, list[Line]] = {}
    for ln in lines:
        if ln.kind == "caption":
            caption_blocks.setdefault(ln.block, []).append(ln)
    for group in caption_blocks.values():
        hit = match_caption(group[0].text)
        if not hit:
            continue
        kind, label = hit
        if (kind, label) in seen:          # 中英双语图注、重复识别只保留第一个
            continue
        seen.add((kind, label))
        first = group[0]
        caption = ""
        for ln in group:
            caption = join_texts(caption, ln.text)
        location = Location(page=first.page, bboxes=[ln.bbox for ln in group if ln.page == first.page],
                            quote=caption[:300])
        if kind == "figure":
            figures.append(Figure(label=label, caption=caption, subfigures=_subfigure_labels(caption),
                                  location=location))
        else:
            tables.append(Table(label=label, caption=caption, location=location, page=first.page))
    return figures, tables, _equations(lines)


def _subfigure_labels(caption: str) -> list[str]:
    """从图注里读取子图标签，只保留从 a 开始的连续字母。"""
    letters = sorted({m.group(1) for m in SUBFIGURE_RE.finditer(caption)})
    result: list[str] = []
    for i, letter in enumerate(letters):
        if ord(letter) - ord("a") != i:
            break
        result.append(letter)
    return result


def _equations(lines: list[Line]) -> list[Equation]:
    blocks: dict[int, list[Line]] = {}
    for ln in lines:
        if ln.kind == "body":
            blocks.setdefault(ln.block, []).append(ln)
    equations: list[Equation] = []
    seen: set[str] = set()
    for block in blocks.values():
        if looks_like_prose(" ".join(ln.text for ln in block)):
            continue
        for ln in block:
            m = EQUATION_LABEL_RE.search(ln.text)
            if m and m.group(1) not in seen:
                seen.add(m.group(1))
                equations.append(Equation(label=m.group(1),
                                          location=Location(page=ln.page, bboxes=[ln.bbox], quote=ln.text)))
    return equations


# ---------------------------------------------------------------------------
# 表格内容
# ---------------------------------------------------------------------------

def fill_tables(tables: list[Table], page_tables: PageTables) -> None:
    """把检测到的表格分给最近的表注（优先表注下方，其次上方），填入 rows / cell_bboxes。"""
    for page_no in sorted({t.page for t in tables if t.page}):
        raw_tables = page_tables.get(page_no, [])
        used: set[int] = set()
        for table in [t for t in tables if t.page == page_no]:
            caption_box = union_bboxes(table.location.bboxes)
            if caption_box is None:
                continue
            best = _nearest_table(raw_tables, caption_box, used)
            if best is not None:
                used.add(best)
                _fill_table_rows(table, raw_tables[best])


def _nearest_table(raw_tables: list, caption_box: BBox, used: set[int]) -> Optional[int]:
    below, above = None, None
    for i, raw in enumerate(raw_tables):
        if i in used or horizontal_overlap(raw.bbox, caption_box) <= 0:
            continue
        gap_below = raw.bbox[1] - caption_box[3]       # 表注在表格上方（最常见）
        gap_above = caption_box[1] - raw.bbox[3]       # 表注在表格下方
        if gap_below >= -5 and (below is None or gap_below < below[0]):
            below = (gap_below, i)
        elif gap_above >= -5 and (above is None or gap_above < above[0]):
            above = (gap_above, i)
    if below and below[0] < 200:
        return below[1]
    if above and above[0] < 60:
        return above[1]
    return None


def _fill_table_rows(table: Table, raw) -> None:
    """把 PyMuPDF 的表格结果转成 rows；三线表常把多行数据合并进一个单元格，需要按换行拆开。"""
    rows = raw.extract()
    out_rows: list[list[str]] = []
    out_boxes: list[list[Optional[BBox]]] = []
    for i, row in enumerate(rows):
        cells = [str(cell) if cell is not None else "" for cell in row]
        if not any(cell.strip() for cell in cells):
            continue
        cell_boxes = list(getattr(raw.rows[i], "cells", [])) if i < len(raw.rows) else []
        cell_boxes += [None] * (len(cells) - len(cell_boxes))
        counts = {len(cell.split("\n")) for cell in cells if cell.strip()}
        n = counts.pop() if len(counts) == 1 else 1
        if n > 1:
            split = [cell.split("\n") for cell in cells]
            for j in range(n):
                out_rows.append([parts[j].strip() if j < len(parts) else "" for parts in split])
                out_boxes.append([_slice(box, j, n) for box in cell_boxes])
        else:
            out_rows.append([" ".join(cell.split()) for cell in cells])
            out_boxes.append(cell_boxes)
    if out_rows:
        # 单元格文字与正文一样规范化（连字符 U+2011、全角字符），否则 “CA‑CFAR” 与正文中的 “CA-CFAR” 对不上
        table.rows = [[tighten_cjk_spaces(normalize_text(cell)) for cell in row] for row in out_rows]
        table.cell_bboxes = out_boxes


def _slice(box: Optional[BBox], j: int, n: int) -> Optional[BBox]:
    if not box:
        return None
    x0, y0, x1, y1 = box
    h = (y1 - y0) / n
    return (x0, y0 + h * j, x1, y0 + h * (j + 1))
