"""表格结构重建：用页面字符（字号、基线、实际间距）还原单元格，而不是只信 find_tables().extract()。

为什么需要：
- extract() 只返回纯文本矩阵，字号、基线和合并信息已经丢失；
- 跨列表头（“BLEU” 覆盖下面的 EN-DE / EN-FR）落在检测框上方时会被整块丢掉；
- 科学计数法 “2.3 · 10^19” 被拆成多列，上标 19 变成普通数字 “1019”；
- 长方法名跨列时被切成 “GNMT + RL Ensem” + “ble [38]”。

做法（只在能明确判断时才替换原结果）：
1. 以 PyMuPDF 检出的列边界为基准，先合并“整列只含 - · × 等连接符的窄列”；
2. 把每一行内的字符按实际间距重组为单元格，字号明显变小且位置偏上的数字按上标处理；
3. 单元格按横向重叠归入列，整列都没有内容的列删除；
4. 检测框正上方漏掉的跨列表头按覆盖的列补回第一行（只补空位）；
5. 科学计数法统一写成 2.3e19。

没有发生列合并、也没有补回表头时返回 None，保持原解析结果不变，
这样普通表格（包括全部测试样例）的行为完全不受影响。
"""

from __future__ import annotations

import re
import statistics
from typing import NamedTuple, Optional

import pymupdf

from ..models import BBox
from .text import is_cjk, normalize_text, tighten_cjk_spaces

# 只含连接符的窄列：表头里的 “-” 和数据里的 “·”“×”，是科学计数法或 EN-DE 被拆开的痕迹。
# 不把 x/X 算进来：勾选表里只写 “x” 的窄列不是连接符。
CONNECTOR_RE = re.compile(r"^(?:[-–—−·×*/~∼]+)$")
# 2.3 · 10^19 / 2.3×10^19 / 2.3x10^19 → 2.3e19
SCIENCE_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*[·×xX*]\s*10\s*\^\s*([+-]?\d+)$")

LINE_TOLERANCE = 0.6       # 同一视觉行：字符中心 y 差 < 0.6 字号（上标也能并进主行）
TOKEN_GAP = 0.2            # 词内断开：相邻字符间距 > 0.2 字号
CELL_GAP = 1.0             # 单元格断开：相邻词间距 > 1.0 字号
SUPERSCRIPT_SIZE = 0.8     # 字号小于主字号的 0.8 倍，且底边明显偏高：上标
JOIN_GAP = 0.15            # 同一单元格内补空格：间距 > 0.15 字号
HEADER_BAND_ROWS = 1.8     # 表头上方搜索范围：1.8 倍行高


class PageChar(NamedTuple):
    text: str
    bbox: BBox
    size: float
    bottom: float


class TableGrid(NamedTuple):
    rows: list[list[str]]
    cell_bboxes: list[list[Optional[BBox]]]


def read_page_chars(page: pymupdf.Page) -> list[PageChar]:
    """读出页面上的所有非空白字符（带字号和底边），供表格结构重建复用。"""
    try:
        data = page.get_text("rawdict")
    except Exception:                      # 个别损坏页面读不出字符：调用方退回原结果
        return []
    chars: list[PageChar] = []
    for block in data.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                size = float(span.get("size", 0))
                for ch in span.get("chars", []):
                    text = ch.get("c", "")
                    if not text.strip():
                        continue
                    box = tuple(ch["bbox"])
                    chars.append(PageChar(text, box, size, float(box[3])))
    return chars


# ---------------------------------------------------------------------------
# 字符 → 行 → 词 → 单元格
# ---------------------------------------------------------------------------

def _median(values) -> float:
    return statistics.median(values) if values else 0.0


def _bbox_of(chars: list[PageChar]) -> BBox:
    return (min(c.bbox[0] for c in chars), min(c.bbox[1] for c in chars),
            max(c.bbox[2] for c in chars), max(c.bbox[3] for c in chars))


def _split_lines(chars: list[PageChar]) -> list[list[PageChar]]:
    """按字符中心 y 聚成视觉行；上标字号小、位置高，仍并入同一行。"""
    chars = sorted(chars, key=lambda c: ((c.bbox[1] + c.bbox[3]) / 2, c.bbox[0]))
    if not chars:
        return []
    tolerance = max(2.0, LINE_TOLERANCE * _median([c.size for c in chars]))
    lines: list[list[PageChar]] = []
    for char in chars:
        center = (char.bbox[1] + char.bbox[3]) / 2
        if lines:
            line = lines[-1]
            line_center = sum((c.bbox[1] + c.bbox[3]) / 2 for c in line) / len(line)
            if abs(center - line_center) <= tolerance:
                line.append(char)
                continue
        lines.append([char])
    return lines


def _split_tokens(line: list[PageChar]) -> list[list[PageChar]]:
    """行内按字符间距和字号变化切词：字号突变（上标开始）即使没有间距也要断开。"""
    chars = sorted(line, key=lambda c: c.bbox[0])
    main = _median([c.size for c in chars])
    tokens = [[chars[0]]]
    for char in chars[1:]:
        prev = tokens[-1][-1]
        gap = char.bbox[0] - prev.bbox[2]
        size_change = abs(char.size - prev.size) > 0.25 * max(char.size, prev.size)
        if gap > TOKEN_GAP * main or size_change:
            tokens.append([char])
        else:
            tokens[-1].append(char)
    return tokens


def _split_cells(tokens: list[list[PageChar]]) -> list[list[list[PageChar]]]:
    """词之间出现明显列间距时切成单元格；同一单元格内的空格（2–4 pt）不会被切开。"""
    if not tokens:
        return []
    main = _median([token[0].size for token in tokens])
    cells = [[tokens[0]]]
    for token in tokens[1:]:
        prev = cells[-1][-1]
        gap = token[0].bbox[0] - max(c.bbox[2] for c in prev)
        if gap > CELL_GAP * main:
            cells.append([token])
        else:
            cells[-1].append(token)
    return cells


def _join_chars(chars: list[PageChar]) -> str:
    """单元格内按原顺序拼字：补空格、识别上标、去掉中文与数字之间的多余空格。"""
    chars = sorted(chars, key=lambda c: c.bbox[0])
    main = _median([c.size for c in chars])
    bottom = _median([c.bottom for c in chars if c.size >= SUPERSCRIPT_SIZE * main])
    out = ""
    prev: Optional[PageChar] = None
    for char in chars:
        text = normalize_text(char.text)
        if not text:
            continue
        superscript = char.size < SUPERSCRIPT_SIZE * main and char.bottom < bottom - 0.1 * main
        if not out:
            out = text
        elif superscript and text.isdigit() and re.search(r"10$", out):
            out += "^" + text              # 只给科学计数法的指数加上标标记，避免给脚注符号加 ^
        else:
            gap = char.bbox[0] - prev.bbox[2] if prev else 0
            tight = gap < JOIN_GAP * main or (prev is not None and is_cjk(prev.text) and is_cjk(char.text))
            out += ("" if tight else " ") + text
        prev = char
    return tighten_cjk_spaces(out)


# ---------------------------------------------------------------------------
# 列
# ---------------------------------------------------------------------------

def _column_ranges(raw) -> list[tuple[float, float]]:
    rows = getattr(raw, "rows", [])
    count = max((len(row.cells) for row in rows), default=0)
    ranges = []
    for i in range(count):
        pairs = [(row.cells[i][0], row.cells[i][2]) for row in rows if i < len(row.cells) and row.cells[i]]
        if pairs:
            ranges.append((_median([p[0] for p in pairs]), _median([p[1] for p in pairs])))
    return ranges


def _merge_fragment_columns(columns: list[tuple[float, float]],
                            texts: list[list[str]]) -> tuple[list[list[int]], bool]:
    """把“整列只含连接符的窄列”与左右邻居合并，返回列分组和是否发生了合并。"""
    median_width = _median([x1 - x0 for x0, x1 in columns])
    fragments = set()
    for i, (x0, x1) in enumerate(columns):
        values = [text.strip() for text in texts[i] if text and text.strip()]
        if x1 - x0 <= max(0.5 * median_width, 1.0) and values and all(CONNECTOR_RE.match(v) for v in values):
            fragments.add(i)
    groups: list[list[int]] = []
    i = 0
    merged = False
    while i < len(columns):
        if i not in fragments:
            groups.append([i])
            i += 1
            continue
        j = i
        while j + 1 in fragments:
            j += 1
        lo, hi = i, min(len(columns) - 1, j + 1)
        if groups and groups[-1][-1] == i - 1:      # 与左邻居合并时，把已分好的左列并进来
            lo = groups.pop()[0]
        groups.append(list(range(lo, hi + 1)))
        merged = True
        i = hi + 1
    return groups, merged


def _group_bbox(columns: list[tuple[float, float]], group: list[int]) -> BBox:
    return (min(columns[i][0] for i in group), 0.0, max(columns[i][1] for i in group), 1.0)


def _overlap(a: BBox, b: BBox) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0]))


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def rebuild_table_grid(raw, page: pymupdf.Page,
                       chars: Optional[list[PageChar]] = None) -> Optional[TableGrid]:
    """重建表格网格；没有发生列合并或表头补回时返回 None（保持原解析结果）。"""
    rows = getattr(raw, "rows", [])
    if len(rows) < 2:
        return None
    bbox = tuple(raw.bbox)
    columns = _column_ranges(raw)
    if len(columns) < 2:
        return None

    extract = raw.extract()
    texts = [[row[i] if i < len(row) else "" for row in extract] for i in range(len(columns))]
    groups, merged = _merge_fragment_columns(columns, texts)

    chars = read_page_chars(page) if chars is None else chars
    table_chars = [c for c in chars
                   if bbox[0] - 2 <= (c.bbox[0] + c.bbox[2]) / 2 <= bbox[2] + 2
                   and bbox[1] - 2 <= (c.bbox[1] + c.bbox[3]) / 2 <= bbox[3] + 2]
    grid: list[list[str]] = [["" for _ in groups] for _ in rows]
    boxes: list[list[Optional[BBox]]] = [[None for _ in groups] for _ in rows]
    for row_index, row in enumerate(rows):
        row_texts, row_boxes = _rebuild_row(row, table_chars, groups, columns)
        grid[row_index] = row_texts
        boxes[row_index] = row_boxes

    recovered = []
    if sum(bool(cell) for cell in grid[0]) <= 1:      # 第一行只有 “Model” 之类的一个词：表头大概率在上方
        recovered = _recover_parent_headers(chars, bbox, tuple(rows[0].bbox), groups, columns)
    for text, box, covered in recovered:
        for k in covered:
            if not grid[0][k]:
                grid[0][k] = text
                boxes[0][k] = box
    if not merged and not recovered:
        return None

    used = [k for k in range(len(groups)) if any(row[k] for row in grid)]
    if len(used) < 2:
        return None
    grid = [[row[k] for k in used] for row in grid]
    boxes = [[row[k] for k in used] for row in boxes]
    for row in grid:
        for k, cell in enumerate(row):
            match = SCIENCE_RE.match(cell.replace(" ", ""))
            if match:
                row[k] = f"{match.group(1)}e{match.group(2).lstrip('+')}"
    if any(not any(row) for row in grid):             # 有行整体丢了内容：说明重建不可靠，保持原结果
        return None
    return TableGrid(grid, boxes)


def _rebuild_row(row, chars: list[PageChar], groups: list[list[int]],
                 columns: list[tuple[float, float]]) -> tuple[list[str], list[Optional[BBox]]]:
    """按原始行框收集字符，重组成单元格后按横向重叠归列；同一列的多行文字用换行连接。"""
    row_box = tuple(row.bbox)
    row_chars = [c for c in chars
                 if row_box[1] - 1 <= (c.bbox[1] + c.bbox[3]) / 2 <= row_box[3] + 1]
    slots: list[list] = []          # [单元格列表, 合并后的 bbox, 列序号]
    for line in _split_lines(row_chars):
        for cell in _split_cells(_split_tokens(line)):
            box = _bbox_of([c for token in cell for c in token])
            index = max(range(len(groups)), key=lambda k: _overlap(box, _group_bbox(columns, groups[k])))
            found = None
            for slot in slots:
                narrower = min(slot[1][2] - slot[1][0], box[2] - box[0])
                if slot[2] == index and _overlap(slot[1], box) >= 0.5 * narrower:
                    found = slot
                    break
            if found is None:
                slots.append([[cell], box, index])
            else:
                found[0].append(cell)
                old = found[1]
                found[1] = (min(old[0], box[0]), min(old[1], box[1]), max(old[2], box[2]), max(old[3], box[3]))
    texts = ["" for _ in groups]
    boxes: list[Optional[BBox]] = [None for _ in groups]
    for cells, box, index in slots:
        texts[index] = "\n".join(_join_chars([c for token in cell for c in token]) for cell in cells)
        boxes[index] = box
    return texts, boxes


def _recover_parent_headers(chars: list[PageChar], table_box: BBox, first_row_box: BBox,
                            groups: list[list[int]], columns: list[tuple[float, float]]):
    """找回检测框上方被漏掉的跨列表头（如 “BLEU”“Training Cost (FLOPs)”）。

    限制：只接受覆盖两列以上、且没有覆盖全部列的短行；正文段落或图注不会满足。
    """
    table_chars = [c for c in chars
                   if table_box[0] - 2 <= (c.bbox[0] + c.bbox[2]) / 2 <= table_box[2] + 2
                   and table_box[1] - 2 <= (c.bbox[1] + c.bbox[3]) / 2 <= table_box[3] + 2]
    unit = max(first_row_box[3] - first_row_box[1], _median([c.size for c in table_chars]), 10.0)
    band = (table_box[1] - HEADER_BAND_ROWS * unit, table_box[1] + 0.5 * unit)
    candidates = [c for c in chars
                  if band[0] <= (c.bbox[1] + c.bbox[3]) / 2 <= band[1] and c.size <= 1.5 * unit]
    recovered = []
    for line in _split_lines(candidates):
        tokens = _split_tokens(line)
        if len(line) > 60 or len(tokens) > 12:
            continue
        if re.search(r"[。.;；:,，]\s*$", _join_chars(line)):
            continue
        for cell in _split_cells(tokens):
            cell_chars = [c for token in cell for c in token]
            box = _bbox_of(cell_chars)
            covered = [k for k, group in enumerate(groups)
                       if _overlap(box, _group_bbox(columns, group)) > 3]
            if 2 <= len(covered) <= max(2, len(groups) - 1):
                recovered.append((_join_chars(cell_chars), box, covered))
    return recovered
