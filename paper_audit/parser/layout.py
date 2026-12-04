"""版面：从 PDF 页面读出“视觉行”，按阅读顺序排列，并按几何关系划分段落（文本块）。

为什么不直接用 PyMuPDF 的 block：
- Word 导出的 PDF 常把每一行、甚至一行中的上标引用 “[1]” 拆成单独的块，句子会被切碎、引用会丢失；
- xelatex 等排版的 PDF 一个块里可能混着标题和正文。
所以这里分三步：
1. 碎片：PyMuPDF 的每一行（同一块内纵向重叠的行先合并），带字号和粗体信息；
2. 视觉行：把同一高度、水平相邻的碎片合并成一行（上标、下标、行内公式也并进来）；
3. 段落：按栏、行距、缩进、字号变化划分文本块（Line.block），段落内的各行属于同一块。
"""

from __future__ import annotations

import re
import statistics
from collections import Counter
from dataclasses import dataclass, field

import pymupdf

from ..models import BBox, Line, Page
from .text import is_cjk, normalize_text, tighten_cjk_spaces


@dataclass
class _Frag:
    text: str
    bbox: BBox
    size: float
    bold: bool

    @property
    def height(self) -> float:
        return self.bbox[3] - self.bbox[1]


@dataclass
class _Row:
    frags: list[_Frag] = field(default_factory=list)

    @property
    def bbox(self) -> BBox:
        return _union_all([f.bbox for f in self.frags])

    @property
    def main(self) -> _Frag:
        """字数最多的碎片决定这一行的字号和粗细（上标不算）。"""
        return max(self.frags, key=lambda f: len(f.text))

    def text(self) -> str:
        parts = sorted(self.frags, key=lambda f: f.bbox[0])
        out = parts[0].text
        for prev, cur in zip(parts, parts[1:]):
            gap = cur.bbox[0] - prev.bbox[2]
            small = min(prev.size, cur.size)
            tight = gap < 0.25 * small or (is_cjk(out[-1:]) and is_cjk(cur.text[:1]) and gap < 0.6 * small)
            out += ("" if tight else " ") + cur.text
        return tighten_cjk_spaces(out)


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def read_document(pdf: pymupdf.Document) -> list[Page]:
    """读出所有页面的视觉行（按阅读顺序），去掉页眉页脚，并分好段落。"""
    pages = [Page(number=i + 1, width=pg.rect.width, height=pg.rect.height) for i, pg in enumerate(pdf)]
    all_rows = [_merge_rows(_fragments(pg), pg.rect.width) for pg in pdf]
    _drop_running_lines(all_rows, [p.height for p in pages])
    next_block = 0
    for page, rows in zip(pages, all_rows):
        ordered, columns = _reading_order(rows, page.width)
        page.lines, next_block = _paragraphs(ordered, columns, page.number, next_block)
    return pages


def body_font_size(lines: list[Line]) -> float:
    """正文字号：按字数加权出现最多的字号。"""
    weights: Counter = Counter()
    for ln in lines:
        if ln.size:
            weights[round(ln.size * 2) / 2] += len(ln.text)
    return weights.most_common(1)[0][0] if weights else 10.0


# ---------------------------------------------------------------------------
# 1. 碎片
# ---------------------------------------------------------------------------

_BOLD_FONT_RE = re.compile(r"bold|black|heavy|semibold|demi|hei|黑", re.I)


def _fragments(pg: pymupdf.Page) -> list[_Frag]:
    height = pg.rect.height
    frags: list[_Frag] = []
    for block in pg.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        current: list[_Frag] = []
        for ln in block["lines"]:
            spans = [s for s in ln["spans"] if s["text"].strip()]
            text = normalize_text("".join(s["text"] for s in ln["spans"]))
            if not text or not spans:
                continue
            main = max(spans, key=lambda s: len(s["text"]))
            frag = _Frag(text=text, bbox=tuple(round(v, 2) for v in ln["bbox"]), size=round(main["size"], 2),
                         bold=bool(main["flags"] & 16) or bool(_BOLD_FONT_RE.search(main.get("font", ""))))
            if _is_page_number(frag.text, frag.bbox, height):
                continue
            # 同一块内纵向重叠的行（如节号 “1” 和 “Introduction” 被拆开）直接合并
            if current and _overlap_ratio(current[-1].bbox, frag.bbox) > 0.6:
                prev = current[-1]
                left, right = (prev, frag) if frag.bbox[0] >= prev.bbox[0] else (frag, prev)
                merged_text = left.text + ("" if is_cjk(left.text[-1:]) and is_cjk(right.text[:1]) else " ") + right.text
                main_frag = prev if len(prev.text) >= len(frag.text) else frag
                current[-1] = _Frag(merged_text, _union(prev.bbox, frag.bbox), main_frag.size, main_frag.bold)
            else:
                current.append(frag)
        frags.extend(current)
    return frags


_PAGE_NUMBER_RE = re.compile(
    r"[-–—\s]*(?:第\s*)?(?:\d{1,4}|[ivxlc]{1,7}|[IVXLC]{1,7})(?:\s*页)?(?:\s*(?:/|共)\s*\d{1,4}\s*页?)?[-–—\s]*")


def _is_page_number(text: str, bbox: BBox, page_height: float) -> bool:
    near_edge = bbox[1] > page_height * 0.92 or bbox[3] < page_height * 0.08
    return near_edge and bool(_PAGE_NUMBER_RE.fullmatch(text))


# ---------------------------------------------------------------------------
# 页眉页脚
# ---------------------------------------------------------------------------

def _drop_running_lines(all_rows: list[list[_Row]], heights: list[float]) -> None:
    """去掉页眉页脚。页眉混在正文里会切断跨页的句子，章节名页眉还会被当成章节标题。

    1. 每页最上（最下）一行、且位于页边区域的，是候选；
    2. 去掉数字后文字在两页以上重复出现的，是页眉（页脚），记下它的位置和字号；
    3. 其他页上同一位置、同样字号、与正文之间有明显空白的行也是页眉——学位论文按章换页眉，
       只有一页的章节其页眉文字不重复，靠位置识别。
    """
    if len(all_rows) < 2:
        return
    candidates: list[list[tuple[str, _Row]]] = []
    seen: dict[tuple[str, str], set[int]] = {}
    for i, rows in enumerate(all_rows):
        found = []
        for edge in ("top", "bottom"):
            for row in _edge_rows(rows, heights[i], edge):
                key = re.sub(r"\d+|\b[ivxlcIVXLC]+\b", "#", re.sub(r"\s+", "", row.text()))
                found.append((edge, row))
                seen.setdefault((edge, key), set()).add(i)
        candidates.append(found)

    bands: dict[str, list[tuple[float, float]]] = {"top": [], "bottom": []}
    repeated: set[int] = set()
    for i, found in enumerate(candidates):
        for edge, row in found:
            key = re.sub(r"\d+|\b[ivxlcIVXLC]+\b", "#", re.sub(r"\s+", "", row.text()))
            if len(seen[(edge, key)]) >= 2:
                repeated.add(id(row))
                bands[edge].append(((row.bbox[1] + row.bbox[3]) / 2, row.main.size))

    for i, found in enumerate(candidates):
        drop = set()
        for edge, row in found:
            center = (row.bbox[1] + row.bbox[3]) / 2
            in_band = any(abs(center - c) <= 4 and abs(row.main.size - size) <= 0.6 for c, size in bands[edge])
            if id(row) in repeated or (in_band and _set_off(row, all_rows[i], edge)):
                drop.add(id(row))
        if drop:
            all_rows[i] = [r for r in all_rows[i] if id(r) not in drop]


def _edge_rows(rows: list[_Row], height: float, edge: str) -> list[_Row]:
    """页面最上（最下）的一行及与它同高的行，且必须位于页边区域（上下各 12%）。"""
    if not rows:
        return []
    if edge == "top":
        first = min(rows, key=lambda r: r.bbox[1])
        if first.bbox[3] > height * 0.12:
            return []
    else:
        first = max(rows, key=lambda r: r.bbox[3])
        if first.bbox[1] < height * 0.88:
            return []
    center = (first.bbox[1] + first.bbox[3]) / 2
    return [r for r in rows if abs((r.bbox[1] + r.bbox[3]) / 2 - center) <= 3]


def _set_off(row: _Row, rows: list[_Row], edge: str) -> bool:
    """这一行与相邻正文之间的空白超过一个行高。"""
    h = max(row.bbox[3] - row.bbox[1], 1)
    if edge == "top":
        below = [r.bbox[1] for r in rows if r.bbox[1] > row.bbox[3] - 1 and r is not row]
        return not below or min(below) - row.bbox[3] > h
    above = [r.bbox[3] for r in rows if r.bbox[3] < row.bbox[1] + 1 and r is not row]
    return not above or row.bbox[1] - max(above) > h


# ---------------------------------------------------------------------------
# 2. 视觉行
# ---------------------------------------------------------------------------

def _merge_rows(frags: list[_Frag], page_width: float) -> list[_Row]:
    """把同一高度、水平相邻的碎片并成一行。上标（字号小、位置略高）也并入所在行。"""
    rows: list[_Row] = []
    mid = page_width / 2
    for frag in sorted(frags, key=lambda f: ((f.bbox[1] + f.bbox[3]) / 2, f.bbox[0])):
        target = next((r for r in rows if _belongs_to(frag, r, mid)), None)
        if target is None:
            rows.append(_Row([frag]))
        else:
            target.frags.append(frag)
    return rows


def _belongs_to(frag: _Frag, row: _Row, mid: float) -> bool:
    main = row.main
    rb = row.bbox
    gap = max(frag.bbox[0] - rb[2], rb[0] - frag.bbox[2])
    if gap > max(1.2 * main.size, 6):            # 水平不相邻
        return False
    crosses_gutter = (rb[2] <= mid <= frag.bbox[0]) or (frag.bbox[2] <= mid <= rb[0])
    if crosses_gutter and gap > 0.5 * main.size:  # 双栏之间的栏距可能只有一个字宽，超过词间距就不合并
        return False
    if _overlap_ratio(frag.bbox, rb) >= 0.5:
        return True
    # 上标、下标：字号明显小，中心落在本行高度范围内（向上放宽）
    if frag.size <= 0.8 * main.size:
        center = (frag.bbox[1] + frag.bbox[3]) / 2
        h = rb[3] - rb[1]
        return rb[1] - 0.4 * h <= center <= rb[3] + 0.2 * h
    return False


# ---------------------------------------------------------------------------
# 3. 阅读顺序与分栏
# ---------------------------------------------------------------------------

def _column_of(bbox: BBox, mid: float) -> int:
    if bbox[2] <= mid + 8:
        return 0
    if bbox[0] >= mid - 8:
        return 1
    return -1   # 跨栏


def _reading_order(rows: list[_Row], page_width: float) -> tuple[list[tuple[_Row, int]], dict[int, tuple[float, float]]]:
    """返回 [(行, 栏)] 和各栏的左右边界。双栏：通栏的题名摘要 → 左栏 → 右栏 → 页底通栏内容。"""
    mid = page_width / 2
    cols = _continue_spanning([(r, _column_of(r.bbox, mid)) for r in rows])
    wide = page_width * 0.2
    left = [r for r, c in cols if c == 0 and r.bbox[2] - r.bbox[0] > wide]
    right = [r for r, c in cols if c == 1 and r.bbox[2] - r.bbox[0] > wide]
    spanning = [r for r, c in cols if c == -1 and r.bbox[2] - r.bbox[0] > page_width * 0.5]
    two_column = len(left) >= 3 and len(right) >= 3 and len(spanning) < 0.5 * (len(left) + len(right))

    if not two_column:
        ordered = sorted(((r, 0) for r in rows), key=lambda rc: (rc[0].bbox[1], rc[0].bbox[0]))
        return ordered, {0: _bounds([r for r, _ in ordered])}

    first_y = min((r.bbox[1] for r, c in cols if c >= 0), default=0)
    last_y = max((r.bbox[3] for r, c in cols if c >= 0), default=0)

    def key(rc: tuple[_Row, int]) -> tuple:
        r, c = rc
        y = r.bbox[1]
        if c == -1:
            return (0 if y < first_y else 3 if y > last_y - 1 else 1, y)   # 栏中间的跨栏内容（如通栏表格）随左栏
        return (1 + c, y)

    ordered = sorted(cols, key=key)
    bounds = {c: _bounds([r for r, cc in cols if cc == c]) for c in (-1, 0, 1) if any(cc == c for _, cc in cols)}
    return ordered, bounds


def _continue_spanning(cols: list[tuple[_Row, int]]) -> list[tuple[_Row, int]]:
    """通栏段落（如中文摘要）的末行往往很短，只落在左半页；紧接在通栏行下方、行距正常且左端对齐的行仍算通栏。"""
    if not cols:
        return cols
    line_h = statistics.median(r.bbox[3] - r.bbox[1] for r, _ in cols)
    result: list[tuple[_Row, int]] = []
    prev: tuple[_Row, int] | None = None
    for r, c in sorted(cols, key=lambda rc: (rc[0].bbox[1], rc[0].bbox[0])):
        if c != -1 and prev is not None and prev[1] == -1:
            pb = prev[0].bbox
            if 0 <= r.bbox[1] - pb[3] <= 0.8 * line_h and abs(r.bbox[0] - pb[0]) <= 2:
                c = -1
        result.append((r, c))
        prev = (r, c)
    return result


def _bounds(rows: list[_Row]) -> tuple[float, float]:
    """一栏的左右边界：用较长的行估计，避免居中的短行干扰。"""
    if not rows:
        return (0.0, 0.0)
    widths = sorted(r.bbox[2] - r.bbox[0] for r in rows)
    long_rows = [r for r in rows if r.bbox[2] - r.bbox[0] >= widths[len(widths) // 2]] or rows
    return (min(r.bbox[0] for r in long_rows), max(r.bbox[2] for r in long_rows))


# ---------------------------------------------------------------------------
# 4. 段落
# ---------------------------------------------------------------------------

def _paragraphs(ordered: list[tuple[_Row, int]], columns: dict[int, tuple[float, float]], page_no: int,
                next_block: int) -> tuple[list[Line], int]:
    """按几何关系划分段落：换栏、行距明显变大、字号变化、首行缩进、居中行与普通行交替、上一行提前结束。"""
    heights = [r.bbox[3] - r.bbox[1] for r, _ in ordered]
    line_h = statistics.median(heights) if heights else 10.0
    lines: list[Line] = []
    prev: tuple[_Row, int, str] | None = None
    block = next_block - 1
    for row, col in ordered:
        bbox = row.bbox
        size = row.main.size
        left, right = columns.get(col, columns.get(0, (bbox[0], bbox[2])))
        shape = _shape(bbox, size, left, right)
        new_block = prev is None
        if prev is not None:
            p_row, p_col, p_shape = prev
            pb = p_row.bbox
            gap = bbox[1] - pb[3]
            new_block = (
                col != p_col
                or gap > 0.8 * line_h
                or gap < -line_h                          # 回到页面上方（换栏或浮动体）
                or abs(size - p_row.main.size) > 1.0
                or shape == "indent"                      # 首行缩进：新段落
                or (shape == "other") != (p_shape == "other")
                or (p_shape in ("flush", "indent") and pb[2] < right - 3 * size and shape == "flush")
            )
        if new_block:
            block += 1
        lines.append(Line(text=row.text(), page=page_no, bbox=bbox, block=block, size=size, bold=row.main.bold))
        prev = (row, col, shape)
    return lines, block + 1


def _shape(bbox: BBox, size: float, left: float, right: float) -> str:
    """flush：顶格；indent：首行缩进且写到行尾；other：居中或很短的行（标题、公式、图注）。"""
    indent = bbox[0] - left
    if indent < 0.8 * size:
        return "flush"
    if indent <= 4.5 * size and bbox[2] >= right - 1.5 * size:
        return "indent"
    return "other"


# ---------------------------------------------------------------------------
# 几何工具
# ---------------------------------------------------------------------------

def _overlap_ratio(a: BBox, b: BBox) -> float:
    overlap = min(a[3], b[3]) - max(a[1], b[1])
    smaller = min(a[3] - a[1], b[3] - b[1])
    return overlap / smaller if smaller > 0 else 0.0


def _union(a: BBox, b: BBox) -> BBox:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _union_all(boxes: list[BBox]) -> BBox:
    out = boxes[0]
    for b in boxes[1:]:
        out = _union(out, b)
    return out


def union_bboxes(boxes: list[BBox]) -> BBox | None:
    return _union_all(boxes) if boxes else None


def horizontal_overlap(a: BBox, b: BBox) -> float:
    return min(a[2], b[2]) - max(a[0], b[0])
