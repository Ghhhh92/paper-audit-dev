"""图、表、公式对象。

- 图、表由图注、表注生成（regions.match_caption 识别），编号支持 “2”“2-1”“2.1”“S1”“IV”。
- 表格内容用 PyMuPDF 的 find_tables 检测（经 find_tables 包装，关闭新版的版面模型）。只在有表注的页上运行；
  检测到的表格区域内的文字行标为 kind="table"，不参与句子切分。
- 带编号的公式：非正文块中、行末是 “(1)”“(2-1)” 的行。
"""

from __future__ import annotations

import inspect
import re
from typing import Optional

import pymupdf

from ..models import BBox, Equation, Figure, Line, Location, Table
from .layout import DENSE_DRAWINGS, horizontal_overlap, union_bboxes
from .regions import match_caption
from .text import join_texts, looks_like_prose, normalize_text, tighten_cjk_spaces

SUBFIGURE_RE = re.compile(r"[(（]\s*([a-z])\s*[)）]")
EQUATION_LABEL_RE = re.compile(r"[(（]\s*(\d{1,3}(?:[.\-]\d{1,3})?)\s*[)）]\s*$")

PageTables = dict[int, list]   # 页码 → PyMuPDF 检测到的表格


def _find_tables_params() -> set[str]:
    try:
        from pymupdf import table as _table
        return set(inspect.signature(_table.find_tables).parameters)
    except Exception:            # 很老的 PyMuPDF：没有这些参数，按默认方式调用
        return set()


_FIND_TABLES_PARAMS = _find_tables_params()


def find_tables(page: pymupdf.Page, drawings: Optional[list] = None, **kwargs):
    """PyMuPDF find_tables 的包装。

    - 新版 PyMuPDF（2.x）安装了 pymupdf-layout 时，find_tables 默认先跑一个版面识别模型：
      一页要几秒到十几秒，而且结果取决于有没有装这个模型（不同电脑结果不同）。这里关掉它，
      统一用基于线条和文字对齐的传统检测。
    - 矢量图形特别多的页（几万个散点），只把较长的线条交给表格检测；表格线不会是 1 pt 的小点。
    """
    if "use_layout" in _FIND_TABLES_PARAMS:
        kwargs.setdefault("use_layout", False)
    if drawings is not None and len(drawings) > DENSE_DRAWINGS and "paths" in _FIND_TABLES_PARAMS:
        kwargs.setdefault("paths", [d for d in drawings if max(d["rect"].width, d["rect"].height) >= 8])
    return page.find_tables(**kwargs)


# ---------------------------------------------------------------------------
# 表格区域
# ---------------------------------------------------------------------------

def detect_tables(pdf: pymupdf.Document, lines: list[Line],
                  dense_drawings: Optional[dict[int, list]] = None) -> PageTables:
    """在有表注的页上检测表格，把表格区域内的行标为 kind="table"。

    先用 PyMuPDF 的默认策略（依据表格线，三线表也能识别）；某个表注附近没有找到时，
    再按文字对齐方式在表注下方（或上方）找无线表格。
    dense_drawings：版面阶段已经读出的密集页矢量图形（页码 → 图形列表），避免重复读取。
    """
    captions = [ln for ln in lines if ln.kind == "caption" and (match_caption(ln.text) or ("", ""))[0] == "table"]
    found: PageTables = {}
    for page_no in sorted({ln.page for ln in captions}):
        page = pdf[page_no - 1]
        drawings = (dense_drawings or {}).get(page_no)
        try:
            raw = [t for t in find_tables(page, drawings).tables if _has_content(t)]
        except Exception:   # 个别 PDF 上 find_tables 会出错，不影响其他部分
            raw = []
        page_lines = [ln for ln in lines if ln.page == page_no]
        words = page.get_text("words")
        claimed: set[int] = set()            # 已经分给前面表注的表格：后一个表注不能再拿它当“自己的表”
        labels_done: set[str] = set()        # 中英双语表注（“表 1”“Tab. 1”）只处理一次
        for cap in [c for c in captions if c.page == page_no]:
            label = (match_caption(cap.text) or ("", ""))[1]
            if label and label in labels_done:
                continue
            labels_done.add(label)
            cap_box = _caption_block_box(page_lines, cap, words)
            best = _nearest_table(raw, cap_box, claimed)
            if best is None:
                taken = [raw[k].bbox for k in claimed]
                found_table = _borderless_table(page, page_lines, cap, drawings, taken) \
                    or _ruled_table(page, page_lines, cap, words, drawings, taken)
                if found_table is not None:
                    raw.append(found_table)
                    best = len(raw) - 1
            if best is not None:
                claimed.add(best)
        found[page_no] = raw
        for k, ln in enumerate(page_lines):
            if ln.kind in ("body", "abstract", "front", "footnote", "caption") and any(_inside(ln.bbox, t.bbox) for t in raw):
                if not (ln.kind == "caption" and match_caption(ln.text)):
                    ln.kind = "table"
        _mark_table_notes(page_lines, raw)
    return found


TABLE_NOTE_RE = re.compile(r"^(?:注|附注|说明|Note|Notes)\s*[:：.]", re.I)


def _mark_table_notes(page_lines: list[Line], raw: list) -> None:
    """表格正下方 “注：…”“Note: …” 开头的表注（及同一段的续行）属于表格，不进入正文句子。"""
    for k, ln in enumerate(page_lines):
        if ln.kind not in ("body", "abstract", "front", "footnote") or not TABLE_NOTE_RE.match(ln.text.strip()):
            continue
        height = max(ln.bbox[3] - ln.bbox[1], 1)
        if not any(horizontal_overlap(t.bbox, ln.bbox) > 0 and -2 <= ln.bbox[1] - t.bbox[3] <= 2.5 * height for t in raw):
            continue
        ln.kind = "table"
        for nxt in page_lines[k + 1:]:
            if nxt.block != ln.block or nxt.kind not in ("body", "abstract", "front", "footnote"):
                break
            nxt.kind = "table"


def _caption_block_lines(page_lines: list[Line], caption: Line, words: Optional[list] = None) -> list[Line]:
    """表注本身占的行：表注行及紧随其后的表注续行（中英双语表注 “表1…/概率/Tab. 1…/…” 有好几行）。

    表格紧贴表注排时，表格行可能和表注分在同一段、也被标成 caption；
    有 2 段以上明显隔开的文字（单元格）的行、或上一行已经以句号结束时，表注到此为止。
    """
    i = page_lines.index(caption)
    block = [caption]
    for ln in page_lines[i + 1:]:
        if ln.kind != "caption" or ln.bbox[1] - block[-1].bbox[3] > 1.5 * max(ln.bbox[3] - ln.bbox[1], 1):
            break
        if words is not None and not match_caption(ln.text) and _cell_count(ln, words) >= 2:
            break
        if not match_caption(ln.text) and re.search(r"[.。]\s*$", block[-1].text) and not ln.text[:1].islower():
            break                          # 表注已经以句号结束，下一行（表格第一行）不再是表注
        block.append(ln)
    return block


def _caption_block_box(page_lines: list[Line], caption: Line, words: Optional[list] = None) -> BBox:
    return union_bboxes([ln.bbox for ln in _caption_block_lines(page_lines, caption, words)]) or caption.bbox


def _borderless_table(page: pymupdf.Page, page_lines: list[Line], caption: Line, drawings: Optional[list] = None,
                      taken: Optional[list] = None):
    """无线表格：表注下方（找不到再看上方）连续的、有明显列间距的行，用 PyMuPDF 的文字对齐策略切单元格。

    taken：已经分给其他表注的表格区域，其中的行不再收入（上一张表紧挨着本表注时，往上找会捡到它）。
    纯中文表头（“检测器名称实际虚警率检测概率”）去掉空白后像一句话，但有 3 段以上明显隔开的文字时仍算表格行。
    """
    words = page.get_text("words")
    block = _caption_block_lines(page_lines, caption, words)
    i, j = page_lines.index(block[0]), page_lines.index(block[-1])
    taken = taken or []
    for below, candidates in ((True, page_lines[j + 1:]), (False, page_lines[:i][::-1])):
        rows: list[Line] = []
        for ln in candidates:
            if rows:
                gap = ln.bbox[1] - rows[-1].bbox[3] if below else rows[-1].bbox[1] - ln.bbox[3]
                if gap > 2.5 * max(ln.bbox[3] - ln.bbox[1], 1):
                    break
            cells = _cell_count(ln, words)
            if ln.kind not in ("body", "caption", "front", "footnote", "abstract") or match_caption(ln.text) \
                    or (looks_like_prose(ln.text) and cells < 3) or cells < 2 \
                    or any(_inside(ln.bbox, box) for box in taken):
                break
            rows.append(ln)
        if len(rows) >= 2:
            box = union_bboxes([ln.bbox for ln in rows])
            try:
                tables = find_tables(page, drawings, clip=pymupdf.Rect(box) + (-2, -2, 2, 2), strategy="text").tables
            except Exception:
                tables = []
            tables = [t for t in tables if _has_content(t) and t.col_count >= 2]
            if tables:
                return max(tables, key=lambda t: (t.bbox[2] - t.bbox[0]) * (t.bbox[3] - t.bbox[1]))
    return None


def _horizontal_rules(page: pymupdf.Page, drawings: Optional[list]) -> list[tuple[float, float, float]]:
    """页面上的水平线 (y, x0, x1)：同一高度、首尾相接的线段合并成一条（三线表的线常按单元格分段画）。"""
    if drawings is None:
        try:
            drawings = page.get_drawings()
        except Exception:
            drawings = []
    segments = sorted((round((r.y0 + r.y1) / 2, 1), r.x0, r.x1)
                      for r in (pymupdf.Rect(d["rect"]) for d in drawings) if r.height < 2.5 and r.width > 10)
    rules: list[list[float]] = []
    for y, x0, x1 in segments:
        last = rules[-1] if rules else None
        if last and abs(last[0] - y) < 1.0 and x0 <= last[2] + 40:
            last[2] = max(last[2], x1)
            last[1] = min(last[1], x0)
        else:
            rules.append([y, x0, x1])
    return [(y, x0, x1) for y, x0, x1 in rules if x1 - x0 > 40]


def _ruled_table(page: pymupdf.Page, page_lines: list[Line], caption: Line, words: list,
                 drawings: Optional[list] = None, taken: Optional[list] = None):
    """三线表：表注下方（找不到再看上方）紧挨着的一组横线围成的区域，按文字对齐切单元格。

    只有横线、没有竖线的表格，PyMuPDF 按线条找不到；单元格内容折行时按列间距也找不到。
    横线组从离表注最近的一条开始，相邻两条间距不超过 450 pt（超过 120 pt 的“表体”间隔只跨一次），
    中间不能隔着其他图注表注，
    且不能比最近那条线更宽（三线表的顶线、底线最宽，中间的分隔线只会更窄）。
    """
    block = _caption_block_lines(page_lines, caption, words)
    cap_box = union_bboxes([ln.bbox for ln in block]) or caption.bbox
    all_rules = [r for r in _horizontal_rules(page, drawings) if min(r[2], cap_box[2]) - max(r[1], cap_box[0]) > 0]
    other_captions = [ln.bbox for ln in page_lines if ln.kind == "caption" and ln not in block and match_caption(ln.text)]

    def between(y0: float, y1: float, rule) -> bool:
        lo, hi = min(y0, y1), max(y0, y1)
        return any(lo < box[1] < hi and min(box[2], rule[2]) - max(box[0], rule[1]) > 0 for box in other_captions)

    for below in (True, False):
        rules = sorted((r for r in all_rules if (r[0] >= cap_box[3] - 2 if below else r[0] <= cap_box[1] + 2)),
                       key=lambda r: r[0], reverse=not below)
        if not rules or abs(rules[0][0] - (cap_box[3] if below else cap_box[1])) > 40:
            continue
        chosen = [rules[0]]
        first = rules[0]
        crossed_body = False               # 已经跨过一次“表体”大间隔（表头线 → 底线）
        for rule in rules[1:]:
            gap = abs(rule[0] - chosen[-1][0])
            if gap > 450 or between(chosen[-1][0], rule[0], rule) or (crossed_body and gap > 40):
                break
            if rule[1] < first[1] - 10 or rule[2] > first[2] + 10:     # 比最近那条线更宽：另一张表或别的结构
                break
            if gap > 120 and rule[2] - rule[1] < 0.9 * (first[2] - first[1]):
                break                      # 跨过表体的那条线应是满宽的底线；页底脚注的短分隔线不是
            crossed_body = crossed_body or gap > 120
            chosen.append(rule)
        ys = [r[0] for r in chosen]
        if len(chosen) < 2 or max(ys) - min(ys) < 15:
            continue
        region = pymupdf.Rect(min(r[1] for r in chosen), min(ys), max(r[2] for r in chosen), max(ys))
        if any(_inside((region.x0, region.y0, region.x1, region.y1), box) for box in (taken or [])):
            continue
        try:
            tables = find_tables(page, drawings, clip=region + (-2, -2, 2, 2), strategy="text").tables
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
