"""版面：从 PDF 页面读出“视觉行”，按阅读顺序排列，并按几何关系划分段落（文本块）。

为什么不直接用 PyMuPDF 的 block：
- Word 导出的 PDF 常把每一行、甚至一行中的上标引用 “[1]” 拆成单独的块，句子会被切碎、引用会丢失；
- xelatex 等排版的 PDF 一个块里可能混着标题和正文。
所以这里分几步：
1. 碎片：PyMuPDF 的每一行（同一块内纵向重叠的行先合并），带字号和粗体信息；
2. 视觉行：把同一高度、水平相邻的碎片合并成一行（上标、下标、行内公式也并进来）；
3. 图内文字：矢量图（坐标轴刻度、轴标签、图例）和图片上的文字单独标为 kind="figure"，
   不参与分段，否则会和图注并成一段，图注就认不出来了，还会混进正文或参考文献；
4. 段落：按栏、行距、缩进、字号变化划分文本块（Line.block），段落内的各行属于同一块。
"""

from __future__ import annotations

import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Optional

import pymupdf

from ..models import BBox, Line, Page
from .text import is_cjk, normalize_text, tighten_cjk_spaces

DENSE_DRAWINGS = 3000   # 一页矢量图形超过这个数（散点图、密集曲线），按“密集页”处理
SCAN_MIN_CHARS = 200    # 原生文字少于这个数，才考虑扫描页 OCR
SCAN_IMAGE_AREA_RATIO = 0.5   # 图片覆盖超过一半页面，才考虑 OCR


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

def _report(progress: Optional[Callable[[str, str, float], None]],
            stage: str, message: str, fraction: float) -> None:
    if progress is None:
        return
    try:
        progress(stage, message, max(0.0, min(1.0, fraction)))
    except Exception:
        pass


def read_document(pdf: pymupdf.Document, dense_drawings: Optional[dict[int, list]] = None,
                  ocr: bool = True, tessdata: str = "",
                  progress: Optional[Callable[[str, str, float], None]] = None) -> list[Page]:
    """读出所有页面的视觉行（按阅读顺序），去掉页眉页脚，并分好段落。

    dense_drawings：传入一个字典时，矢量图形特别多的页（见 DENSE_DRAWINGS）的图形列表会存进去
    （页码 → 列表），供表格检测复用，避免同一页的几万个图形读两遍。

    ocr：只对“原生文字很少且图片覆盖过半”的扫描页尝试 Tesseract，不会每页都跑。
    tessdata：Tesseract 语言包目录；为空时使用系统默认目录。
    progress：可选的进度回调，按实际读到的页和 OCR 调用报告当前动作。
    """
    pages = [Page(number=i + 1, width=pg.rect.width, height=pg.rect.height) for i, pg in enumerate(pdf)]
    total = pdf.page_count
    page_dicts: list[dict] = []
    read_statuses: list[str] = []
    scanned_flags: list[bool] = []
    for index, pg in enumerate(pdf, start=1):
        denominator = max(total, 1)
        _report(progress, "pymupdf_page", f"PyMuPDF 读取第 {index}/{total} 页中",
                (index - 1) / denominator * 0.55)

        def on_ocr(index: int = index, total: int = total, denominator: int = denominator) -> None:
            _report(progress, "ocr", f"OCR 调用中（第 {index}/{total} 页）",
                    (index - 0.5) / denominator * 0.55)

        page_dict, read_status, page_scanned = _page_dict(pg, ocr, tessdata, on_ocr=on_ocr)
        page_dicts.append(page_dict)
        read_statuses.append(read_status)
        scanned_flags.append(page_scanned)
        _report(progress, "pymupdf_page", f"PyMuPDF 已读取第 {index}/{total} 页",
                index / denominator * 0.55)
    page_dicts, read_statuses, scanned_flags = page_dicts, read_statuses, scanned_flags
    gutters = _line_number_spans(list(page_dicts))
    all_rows = [_merge_rows(_fragments(pg, d, drop), pg.rect.width) for pg, d, drop in zip(pdf, page_dicts, gutters)]
    _drop_running_lines(all_rows, [p.height for p in pages])
    next_block = 0
    for page, pg, rows, read_status, page_scanned in zip(pages, pdf, all_rows, read_statuses, scanned_flags):
        try:
            drawings = pg.get_drawings()
        except Exception:
            drawings = []
        if dense_drawings is not None and len(drawings) > DENSE_DRAWINGS:
            dense_drawings[page.number] = drawings
        page.read_status = read_status
        page.scanned = read_status != "native" or page_scanned
        figure_rows = _rows_in_figures(rows, _figure_regions(pg, drawings))
        ordered, columns = _reading_order(rows, page.width)
        page.lines, next_block = _paragraphs(ordered, columns, page.number, next_block, figure_rows)
    return pages


def _page_dict(pg: pymupdf.Page, ocr: bool, tessdata: str,
               on_ocr: Optional[Callable[[], None]] = None) -> tuple[dict, str, bool]:
    """返回这一页的文字 dict、读取状态和扫描标记；扫描页才尝试 OCR。"""
    data = pg.get_text("dict")
    image_infos = _image_infos(pg)
    text_chars = sum(len(span.get("text", "")) for block in data.get("blocks", [])
                     if block.get("type") == 0 for line in block.get("lines", []) for span in line.get("spans", []))
    image_ratio = _image_area_ratio(pg, image_infos)
    page_scanned = _is_scanned(pg, image_infos)
    if text_chars == 0 and image_ratio == 0:
        return data, "failed", page_scanned
    if text_chars >= SCAN_MIN_CHARS or image_ratio <= SCAN_IMAGE_AREA_RATIO:
        return data, "native", page_scanned
    if not ocr:
        return data, "partial", page_scanned
    try:
        kwargs = {"language": "chi_sim+eng", "dpi": 200, "full": True}
        if tessdata:
            kwargs["tessdata"] = tessdata
        if on_ocr is not None:
            on_ocr()             # 真正要调用 OCR 的页才报告“OCR 调用中”
        textpage = pg.get_textpage_ocr(**kwargs)
        ocr_data = pg.get_text("dict", textpage=textpage)
        ocr_chars = sum(len(span.get("text", "")) for block in ocr_data.get("blocks", [])
                        if block.get("type") == 0 for line in block.get("lines", []) for span in line.get("spans", []))
        if ocr_chars:
            return ocr_data, "ocr", page_scanned
    except Exception:
        # Tesseract/语言包不可用：保持原有文字，页级状态标记为部分读取
        pass
    return data, "partial", page_scanned


def _image_infos(pg: pymupdf.Page) -> list:
    try:
        return pg.get_image_info()
    except Exception:
        return []


def _image_area_ratio(pg: pymupdf.Page, infos: Optional[list] = None) -> float:
    area = pg.rect.width * pg.rect.height
    if not area:
        return 0.0
    infos = _image_infos(pg) if infos is None else infos
    covered = 0.0
    for info in infos:
        x0, y0, x1, y1 = info["bbox"]
        covered += max(0.0, x1 - x0) * max(0.0, y1 - y0)
    return min(1.0, covered / area)


def _is_scanned(pg: pymupdf.Page, infos: Optional[list] = None) -> bool:
    """整页被一张图片覆盖（面积 80% 以上）：扫描件，文字是 OCR 叠加上去的。"""
    area = pg.rect.width * pg.rect.height
    infos = _image_infos(pg) if infos is None else infos
    for info in infos:
        x0, y0, x1, y1 = info["bbox"]
        if area and (x1 - x0) * (y1 - y0) >= 0.8 * area:
            return True
    return False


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


def _fragments(pg: pymupdf.Page, page_dict: Optional[dict] = None, drop: frozenset = frozenset()) -> list[_Frag]:
    """drop：要丢掉的 span（块序号, 行序号, span 序号），即投稿稿件页边的行号。"""
    height = pg.rect.height
    frags: list[_Frag] = []
    for bi, block in enumerate((page_dict or pg.get_text("dict"))["blocks"]):
        if block.get("type") != 0:
            continue
        current: list[_Frag] = []
        for li, ln in enumerate(block["lines"]):
            direction = ln.get("dir", (1, 0))
            rotated = abs(direction[0] - 1) > 0.02
            if drop:
                ln = {**ln, "spans": [s for si, s in enumerate(ln["spans"]) if (bi, li, si) not in drop]}
            spans = [s for s in ln["spans"] if s["text"].strip()]
            # 旋转的文字（arXiv 页边水印、竖排的坐标轴标签）不是正文，丢掉；
            # 横放的大表格的表注也是旋转的，以 “Table 1”“表 1” 开头的保留，否则会误报 “表 1 不存在”
            if rotated and not _ROTATED_CAPTION_RE.match("".join(s["text"] for s in spans)):
                continue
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


_LINE_NUMBER_RE = re.compile(r"^\s*\d{1,4}\s*$")


def _line_number_spans(page_dicts: list[dict]) -> list[frozenset]:
    """投稿稿件页边的行号（ICLR/NeurIPS/CVPR 审稿版、Word 的“行号”）：每页一列纯数字，
    自上而下递增，横向上不与任何正文重叠，并且在多数页的同一位置出现。
    不去掉的话每个行号都成了单独的一行，段落被切成一行一块，标题、句子、参考文献全部切碎。
    返回每页要丢掉的 span 位置（块序号, 行序号, span 序号）。"""
    per_page: list[dict[tuple[str, int], list]] = []
    for d in page_dicts:
        numbers, others = [], []
        for bi, block in enumerate(d.get("blocks", [])):
            if block.get("type") != 0:
                continue
            for li, ln in enumerate(block["lines"]):
                if abs(ln.get("dir", (1, 0))[0] - 1) > 0.02:
                    continue                      # 旋转的文字（arXiv 页边水印）
                for si, sp in enumerate(ln["spans"]):
                    text = sp["text"].strip()
                    if not text:
                        continue
                    if _LINE_NUMBER_RE.match(text):
                        numbers.append(((bi, li, si), int(text), sp["bbox"]))
                    elif len(text) >= 3:
                        others.append(sp["bbox"])
        columns: dict[tuple[str, int], list] = {}
        for item in numbers:
            x0, _, x1, _ = item[2]
            columns.setdefault(("right", round(x1 / 3)), []).append(item)      # 右对齐的行号
            columns.setdefault(("left", round(x0 / 3)), []).append(item)       # 左对齐（补零）的行号
        good: dict[tuple[str, int], list] = {}
        for key, items in columns.items():
            if len(items) < 8:
                continue
            items.sort(key=lambda it: it[2][1])
            rising = sum(b[1] > a[1] for a, b in zip(items, items[1:]))
            if rising < 0.8 * (len(items) - 1):
                continue
            left = min(it[2][0] for it in items)
            right = max(it[2][2] for it in items)
            # 页边行号在正文区域之外，本页没有任何文字横向盖住这一列；表格的序号列会被表注、表头或上下的正文盖住
            if any(min(b[2], right) - max(b[0], left) > 1 for b in others):
                continue
            good[key] = items
        per_page.append(good)
    pages_with = Counter(key for good in per_page for key in good)
    needed = 2 if len(page_dicts) >= 2 else 1
    keep = {key for key, n in pages_with.items() if n >= max(needed, 0.5 * len(page_dicts))}
    if len(page_dicts) == 1:              # 单页时要求更多行号，避免把一列编号当成行号
        keep = {key for key in keep if len(per_page[0][key]) >= 20}
    return [frozenset(it[0] for key, items in good.items() if key in keep for it in items) for good in per_page]


_ROTATED_CAPTION_RE = re.compile(r"^\s*(?:Fig\.?|Figure|Table|Tab\.|TABLE|图|表)\s*\d+")

_PAGE_NUMBER_RE = re.compile(
    r"[-–—\s]*(?:第\s*)?(?:\d{1,4}|[ivxlc]{1,7}|[IVXLC]{1,7})(?:\s*页)?(?:\s*(?:/|共)\s*\d{1,4}\s*页?)?[-–—\s]*")


def _is_page_number(text: str, bbox: BBox, page_height: float) -> bool:
    near_edge = bbox[1] > page_height * 0.92 or bbox[3] < page_height * 0.08
    return near_edge and bool(_PAGE_NUMBER_RE.fullmatch(text))


# ---------------------------------------------------------------------------
# 页眉页脚
# ---------------------------------------------------------------------------

# 图注、表注即使在页边，也不是页眉页脚（整页大图的图注常排在页面最下方）
CAPTION_EDGE_RE = re.compile(r"^\s*(?:Fig(?:ure)?s?\.?|Tables?|图|表)\s*S?\d+", re.I)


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
    inner: set[int] = set()                  # 双行页眉的第二行：只在文字重复时去掉
    for i, rows in enumerate(all_rows):
        found = []
        for edge in ("top", "bottom"):
            outer = _edge_rows(rows, heights[i], edge)
            second = _next_edge_rows(rows, outer, heights[i], edge)
            inner.update(id(r) for r in second)
            for row in outer + second:
                if CAPTION_EDGE_RE.match(row.text()):
                    continue          # 整页大图的图注常排在页脚位置，不能当页脚删掉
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
                if id(row) not in inner:
                    bands[edge].append(((row.bbox[1] + row.bbox[3]) / 2, row.main.size))

    for i, found in enumerate(candidates):
        drop = set()
        for edge, row in found:
            center = (row.bbox[1] + row.bbox[3]) / 2
            in_band = any(abs(center - c) <= 4 and abs(row.main.size - size) <= 0.6 for c, size in bands[edge])
            if (id(row) in repeated and not _continues_column(row, all_rows[i], edge, repeated)) \
                    or (id(row) not in inner and in_band and _set_off(row, all_rows[i], edge)):
                drop.add(id(row))
        if drop:
            all_rows[i] = [r for r in all_rows[i] if id(r) not in drop]


def _edge_rows(rows: list[_Row], height: float, edge: str) -> list[_Row]:
    """页面最上（最下）的一行及与它同高的行，且必须位于页边区域（上下各 15%；LNCS 等模板的页眉离顶边较远）。"""
    if not rows:
        return []
    if edge == "top":
        first = min(rows, key=lambda r: r.bbox[1])
        if first.bbox[3] > height * 0.15:
            return []
    else:
        first = max(rows, key=lambda r: r.bbox[3])
        if first.bbox[1] < height * 0.85:
            return []
    center = (first.bbox[1] + first.bbox[3]) / 2
    return [r for r in rows if abs((r.bbox[1] + r.bbox[3]) / 2 - center) <= 3]


def _next_edge_rows(rows: list[_Row], outer: list[_Row], height: float, edge: str) -> list[_Row]:
    """双行页眉（页脚）的另一行：紧贴最外一行（间距不到半个行高）、仍在页边区域的行。

    例：ACM 模板奇数页页眉 “Paper Plain: …with Natural Language” / “Processing          31”。
    """
    if not outer:
        return []
    h = max(max(r.bbox[3] - r.bbox[1] for r in outer), 1)
    ids = {id(r) for r in outer}
    if edge == "top":
        edge_y = max(r.bbox[3] for r in outer)
        near = [r for r in rows if id(r) not in ids and 0 <= r.bbox[1] - edge_y <= 0.5 * h and r.bbox[3] <= height * 0.15]
    else:
        edge_y = min(r.bbox[1] for r in outer)
        near = [r for r in rows if id(r) not in ids and 0 <= edge_y - r.bbox[3] <= 0.5 * h and r.bbox[1] >= height * 0.85]
    if not near:
        return []
    center = (near[0].bbox[1] + near[0].bbox[3]) / 2
    return [r for r in near if abs((r.bbox[1] + r.bbox[3]) / 2 - center) <= 3]


def _continues_column(row: _Row, rows: list[_Row], edge: str, repeated: set[int]) -> bool:
    """栏末（栏首）的正文行碰巧在几页上文字相同（ACL 参考文献栏末的 “Linguistics.”）：
    与相邻正文行（本身不是重复的页眉页脚）行距正常、左端对齐、字号相同，不是页眉页脚。"""
    h = max(row.bbox[3] - row.bbox[1], 1)
    for r in rows:
        if r is row or id(r) in repeated or abs(r.bbox[0] - row.bbox[0]) > 2 or abs(r.main.size - row.main.size) > 0.3:
            continue
        gap = row.bbox[1] - r.bbox[3] if edge == "bottom" else r.bbox[1] - row.bbox[3]
        if -2.5 <= gap <= 0.5 * h:
            return True
    return False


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
    gutters = _column_gutters([f.bbox for f in frags], page_width)
    for frag in sorted(frags, key=lambda f: ((f.bbox[1] + f.bbox[3]) / 2, f.bbox[0])):
        target = next((r for r in rows if _belongs_to(frag, r, gutters)), None)
        if target is None:
            rows.append(_Row([frag]))
        else:
            target.frags.append(frag)
    return rows


_CAPTION_START_RE = re.compile(r"^\s*(?:(?:Fig\.?|Figure|Table|Tab\.)\s*\d+[.:]|[图表]\s*\d+(?:[.\-]\d+)?\s)")


def _column_gutters(boxes: list[BBox], page_width: float) -> list[float]:
    """栏间空白的横坐标：默认页面中线（双栏）；栏宽的文字（页宽 15%–38%）横向聚成三团时是两条三栏的栏距。"""
    narrow = sorted((b[0], b[2]) for b in boxes if 0.15 * page_width < b[2] - b[0] < 0.38 * page_width)
    clusters: list[list[float]] = []
    for x0, x1 in narrow:
        if clusters and x0 < clusters[-1][1] - 2:
            clusters[-1][1] = max(clusters[-1][1], x1)
            clusters[-1][2] += 1
        else:
            clusters.append([x0, x1, 1])
    if len(clusters) == 3 and min(c[2] for c in clusters) >= 3:
        return [(a[1] + b[0]) / 2 for a, b in zip(clusters, clusters[1:])]
    return [page_width / 2]


def _belongs_to(frag: _Frag, row: _Row, gutters: list[float] | float) -> bool:
    """gutters：栏距的横坐标（_column_gutters），也可以只传页面中线。"""
    if isinstance(gutters, (int, float)):
        gutters = [gutters]
    main = row.main
    rb = row.bbox
    gap = max(frag.bbox[0] - rb[2], rb[0] - frag.bbox[2])
    if gap > max(1.2 * main.size, 6):            # 水平不相邻
        return False
    crosses_gutter = any((rb[2] <= g <= frag.bbox[0]) or (frag.bbox[2] <= g <= rb[0]) for g in gutters)
    if crosses_gutter and gap > 0.5 * main.size:  # 双栏之间的栏距可能只有一个字宽，超过词间距就不合并
        return False
    if gap > 0.5 * main.size:                     # 嵌在正文旁边的小图表（wrapfigure）的图注，不和正文并成一行
        right_text = frag.text if frag.bbox[0] >= rb[2] else min(row.frags, key=lambda f: f.bbox[0]).text
        if _CAPTION_START_RE.match(right_text):
            return False
    if len(frag.text.strip()) > 25 and len(main.text.strip()) > 25:
        # 两行很长的独立文字（行距很紧导致外框上下重叠）不能并成一行；
        # 上标/下标只会是短碎片，不受影响
        f_center = (frag.bbox[1] + frag.bbox[3]) / 2
        m_center = (rb[1] + rb[3]) / 2
        h = min(max(frag.height, 1), max(rb[3] - rb[1], 1))
        if abs(f_center - m_center) > 0.35 * h:
            return False
    if _overlap_ratio(frag.bbox, rb) >= 0.5:
        return True
    # 上标、下标：字号明显小，中心落在本行高度范围内（向上放宽）
    # 但整行长文字（如紧挨标题的下一行小字号参考文献）不是上标/下标
    if frag.size <= 0.8 * main.size:
        if len(frag.text.strip()) > 20:
            return False
        center = (frag.bbox[1] + frag.bbox[3]) / 2
        h = rb[3] - rb[1]
        return rb[1] - 0.4 * h <= center <= rb[3] + 0.2 * h
    return False


# ---------------------------------------------------------------------------
# 3. 图内文字
# ---------------------------------------------------------------------------

def _figure_regions(pg: pymupdf.Page, drawings: Optional[list] = None) -> list[pymupdf.Rect]:
    """页面上的图：图片，以及成团的矢量图形（坐标轴、曲线、示意图）。

    只由水平线（三线表、分数线、页眉线）或细长横竖线（表格边框）组成的图形团不算图。
    drawings：已经读出的 pg.get_drawings() 结果（不传则在这里读）。
    """
    page_area = pg.rect.width * pg.rect.height
    boxes: list[pymupdf.Rect] = []
    try:
        images = pg.get_image_info()
    except Exception:
        images = []
    for info in images:
        r = pymupdf.Rect(info["bbox"]) & pg.rect
        if r.width >= 30 and r.height >= 30 and r.width * r.height < 0.8 * page_area:
            boxes.append(r)
    if drawings is None:
        try:
            drawings = pg.get_drawings()
        except Exception:
            drawings = []
    drawings = [d for d in drawings if not _invisible(d)]
    rects = [pymupdf.Rect(d["rect"]) for d in drawings]
    try:
        if len(drawings) > DENSE_DRAWINGS:     # 几万个散点：PyMuPDF 的聚类要好几秒，改用网格聚类
            clusters = _grid_clusters(rects)
        else:
            clusters = pg.cluster_drawings(drawings=drawings) if drawings else []
    except Exception:
        clusters = []
    for c in clusters:
        if c.width < 40 or c.height < 25 or c.width * c.height > 0.8 * page_area:
            continue
        items = [d for d, r in zip(drawings, rects) if r.intersects(c)]
        if _lines_only(items):
            continue
        boxes.append(pymupdf.Rect(c))
    # 合并重叠的区域
    merged: list[pymupdf.Rect] = []
    for b in sorted(boxes, key=lambda r: (r.y0, r.x0)):
        for m in merged:
            if m.intersects(b):
                m.include_rect(b)
                break
        else:
            merged.append(pymupdf.Rect(b))
    return merged


def _invisible(d: dict) -> bool:
    """白色填充、没有描边的形状：杂志排版在每个文字栏后面画的白色底框，页面上看不见，不是图。"""
    fill = d.get("fill")
    stroked = d.get("color") is not None and (d.get("width") or 0) > 0
    return fill is not None and len(fill) >= 3 and min(fill[:3]) >= 0.98 and not stroked


def _grid_clusters(rects: list[pymupdf.Rect], tolerance: float = 3.0, cell: float = 6.0) -> list[pymupdf.Rect]:
    """把相距不超过约 tolerance 的图形聚成团（网格 + 并查集，线性时间），返回各团的外框。

    与 PyMuPDF 的 cluster_drawings 作用相同，用在图形特别多的页上。
    """
    parent = list(range(len(rects)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    owner: dict[tuple[int, int], int] = {}
    for i, r in enumerate(rects):
        gx0, gx1 = int((r.x0 - tolerance) // cell), int((r.x1 + tolerance) // cell)
        gy0, gy1 = int((r.y0 - tolerance) // cell), int((r.y1 + tolerance) // cell)
        if (gx1 - gx0 + 1) * (gy1 - gy0 + 1) > 20000:      # 整页大小的底框：不参与聚类
            continue
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                j = owner.setdefault((gx, gy), i)
                if j != i:
                    ri, rj = find(i), find(j)
                    if ri != rj:
                        parent[ri] = rj
    groups: dict[int, pymupdf.Rect] = {}
    for i, r in enumerate(rects):
        root = find(i)
        if root in groups:
            groups[root].include_rect(r)
        else:
            groups[root] = pymupdf.Rect(r)
    return list(groups.values())


def _lines_only(items: list[dict]) -> bool:
    """图形团是否只由横线、竖线组成（表格线、分数线、方框），没有曲线和小记号。"""
    tiny = 0
    for d in items:
        for it in d.get("items", []):
            if it[0] in ("c", "qu"):          # 曲线、任意四边形：图
                return False
        r = pymupdf.Rect(d["rect"])
        if r.width < 6 and r.height < 6:      # 刻度、数据点标记
            tiny += 1
            continue
        if min(r.width, r.height) > 2.5 and d.get("fill") is not None and r.width * r.height > 200:
            return False                      # 填充的色块：柱状图、示意图
    return tiny < 5


def _rows_in_figures(rows: list[_Row], boxes: list[pymupdf.Rect]) -> set[int]:
    """落在图里的行（返回 id）。

    图框内的行都算；图框外围（左侧放纵轴标签和刻度、下方放横轴标签和子图标签）只收短行。
    图注、像正文的行不算；图框内大部分是正文时（带边框的文本框），整个区域都不算图。
    """
    from .regions import match_caption
    from .text import looks_like_prose

    found: set[int] = set()
    captions = [r for r in rows if match_caption(r.text())]

    def continues_caption(r: _Row) -> bool:          # 图注的续行（“(d) 类别四”）紧跟在图注行下方
        h = r.bbox[3] - r.bbox[1]
        return any(-2 <= r.bbox[1] - c.bbox[3] <= 1.5 * h and min(r.bbox[2], c.bbox[2]) > max(r.bbox[0], c.bbox[0])
                   for c in captions)

    for box in boxes:
        core: list[_Row] = []
        margin: list[_Row] = []
        outer = pymupdf.Rect(box.x0 - 40, box.y0 - 6, box.x1 + 12, box.y1 + 26)
        for r in rows:
            text = r.text()
            if match_caption(text) or continues_caption(r):
                continue
            cx, cy = (r.bbox[0] + r.bbox[2]) / 2, (r.bbox[1] + r.bbox[3]) / 2
            if box.contains(pymupdf.Point(cx, cy)):
                core.append(r)
            elif outer.contains(pymupdf.Point(cx, cy)) and _figure_like(text):
                margin.append(r)
        prose_chars = sum(len(r.text()) for r in core if len(r.text()) > 40 and looks_like_prose(r.text()))
        all_chars = sum(len(r.text()) for r in core) or 1
        if prose_chars > 0.5 * all_chars:
            continue
        found.update(id(r) for r in core + margin)
    return found


def _figure_like(text: str) -> bool:
    """图框外围的行是否像图内文字：很短，或几乎全是数字（刻度），或是子图标签 “(a) xxx”。"""
    from .regions import compact

    flat = compact(text)
    if re.match(r"^[(（][a-z][)）]", flat):
        return len(flat) <= 40
    digits = sum(ch.isdigit() or ch in ".,-−–+% " for ch in text)
    return len(flat) <= 12 or digits >= 0.7 * len(text)


# ---------------------------------------------------------------------------
# 4. 阅读顺序与分栏
# ---------------------------------------------------------------------------

def _column_of(bbox: BBox, mid: float) -> int:
    if bbox[2] <= mid + 8:
        return 0
    if bbox[0] >= mid - 8:
        return 1
    return -1   # 跨栏


def _reading_order(rows: list[_Row], page_width: float) -> tuple[list[tuple[_Row, int]], dict[int, tuple[float, float]]]:
    """返回 [(行, 栏)] 和各栏的左右边界。双栏：通栏的题名摘要 → 左栏 → 右栏 → 页底通栏内容。"""
    three = _three_columns(rows, page_width)
    if three is not None:
        return three
    mid = page_width / 2
    cols = _continue_spanning([(r, _column_of(r.bbox, mid)) for r in rows])
    wide = page_width * 0.2
    left = [r for r, c in cols if c == 0 and r.bbox[2] - r.bbox[0] > wide]
    right = [r for r, c in cols if c == 1 and r.bbox[2] - r.bbox[0] > wide]
    spanning = [r for r, c in cols if c == -1 and r.bbox[2] - r.bbox[0] > page_width * 0.5]
    two_column = len(left) >= 3 and len(right) >= 3 and _columns_overlap(left, right)

    if not two_column:
        ordered = sorted(((r, 0) for r in rows), key=lambda rc: (rc[0].bbox[1], rc[0].bbox[0]))
        return ordered, {0: _bounds([r for r, _ in ordered])}

    first_y = min((r.bbox[1] for r, c in cols if c >= 0), default=0)
    last_y = max((r.bbox[3] for r, c in cols if c >= 0), default=0)
    breaks = _band_breaks(cols, first_y, last_y)

    def key(rc: tuple[_Row, int]) -> tuple:
        r, c = rc
        y = r.bbox[1]
        if c == -1:
            if y < first_y:
                return (0, 0, 0, y)
            if y > last_y - 1:
                return (3, 0, 0, y)
            band = sum(1 for b in breaks if b < y - 0.5)
            if any(abs(b - y) <= 0.5 for b in breaks):
                return (1, band, 2, y)       # 分隔行：排在本带左右两栏之后、下一带之前
            return (1, band, 0, y)           # 栏中间其他跨栏内容（如通栏表格的行）随本带左栏
        band = sum(1 for b in breaks if b <= y + 0.5)
        return (1, band, c, y)

    ordered = sorted(cols, key=key)
    bounds = {c: _bounds([r for r, cc in cols if cc == c]) for c in (-1, 0, 1) if any(cc == c for _, cc in cols)}
    return ordered, bounds


def _columns_overlap(left: list[_Row], right: list[_Row]) -> bool:
    """左、右两栏的行在纵向上有足够重叠，才算双栏区。

    有的页面上半页是双栏参考文献、下半页是通栏摘要：通栏行再多，上半页的左右栏仍然是
    并排的两栏，需要按左栏→右栏读；仅凭“通栏行少于一半”会把这种页面误判成单栏，逐行交错。
    """
    ly0 = min(r.bbox[1] for r in left)
    ly1 = max(r.bbox[3] for r in left)
    ry0 = min(r.bbox[1] for r in right)
    ry1 = max(r.bbox[3] for r in right)
    overlap = min(ly1, ry1) - max(ly0, ry0)
    return overlap > 0 and overlap >= 0.25 * min(ly1 - ly0, ry1 - ry0)


def _three_columns(rows: list[_Row], page_width: float):
    """三栏排版（杂志）：每栏都有至少 3 行较宽的行、通栏行很少时，按 通栏上方 → 左 → 中 → 右 → 通栏下方 排序。
    不是三栏时返回 None。按双栏处理会把中栏当成“跨栏”内容，和左栏逐行交错。
    栏的位置由栏宽的行（页宽 15%–38%）横向聚类得到，不假定三等分（页边距常不对称）。"""
    narrow = sorted((r.bbox[0], r.bbox[2]) for r in rows if 0.15 * page_width < r.bbox[2] - r.bbox[0] < 0.38 * page_width)
    if len(narrow) < 9:
        return None
    clusters: list[list[float]] = []                 # [左, 右, 行数]
    for x0, x1 in narrow:
        if clusters and x0 < clusters[-1][1] - 2:
            clusters[-1][1] = max(clusters[-1][1], x1)
            clusters[-1][2] += 1
        else:
            clusters.append([x0, x1, 1])
    if len(clusters) != 3 or min(c[2] for c in clusters) < 3:
        return None

    def col(bbox: BBox) -> int:
        for k, (x0, x1, _) in enumerate(clusters):
            if bbox[0] >= x0 - 8 and bbox[2] <= x1 + 8:
                return k
        return -1

    cols = [(r, col(r.bbox)) for r in rows]
    spanning = sum(1 for r, c in cols if c == -1 and r.bbox[2] - r.bbox[0] > page_width * 0.5)
    if spanning >= 0.3 * sum(c[2] for c in clusters):
        return None
    inside = [r for r, c in cols if c >= 0]
    first_y = min(r.bbox[1] for r in inside)
    last_y = max(r.bbox[3] for r in inside)

    def key(rc: tuple[_Row, int]) -> tuple:
        r, c = rc
        if c == -1:
            return (0 if r.bbox[1] < first_y else 2 if r.bbox[1] > last_y - 1 else 1, 0, r.bbox[1])
        return (1, c, r.bbox[1])

    ordered = sorted(cols, key=key)
    bounds = {c: _bounds([r for r, cc in cols if cc == c]) for c in (-1, 0, 1, 2) if any(cc == c for _, cc in cols)}
    return ordered, bounds


_BAND_HEADING_RE = re.compile(r"^(?:作者简介|作者介绍|作者信息|通讯作者简介|aboutthe?authors?|authorbiograph(?:y|ies)|biograph(?:y|ies))[:：]?$",
                              re.I)


def _band_breaks(cols: list[tuple[_Row, int]], first_y: float, last_y: float) -> list[float]:
    """双栏页中间的分隔行（返回其上沿 y）。

    例：上半页双栏参考文献，中间一个居中的通栏标题“作 者 简 介”，下半页双栏作者简介。
    阅读顺序应是：上半左栏 → 上半右栏 → 标题 → 下半左栏 → 下半右栏。
    只有左右两栏在它上方、下方都有内容，且同一高度上没有任何栏内的行时才算分隔
    （左栏某行略微超出中线也会被判为跨栏，但它旁边有右栏的行，不是分隔）。
    """
    left = [r.bbox for r, c in cols if c == 0]
    right = [r.bbox for r, c in cols if c == 1]
    breaks: list[float] = []
    for r, c in cols:
        if c != -1 or not (first_y <= r.bbox[1] <= last_y - 1):
            continue
        top, bottom = r.bbox[1], r.bbox[3]
        if any(min(b[3], bottom) - max(b[1], top) > 1 for b in left + right):
            continue
        if all(any(b[3] <= top + 1 for b in side) and any(b[1] >= bottom - 1 for b in side) for side in (left, right)):
            breaks.append(top)
    # 栏内的文末标题（“作 者 简 介” 居中在左栏上方，下面另起一个双栏区）：另一栏同一高度是空白时，从这里横切
    for r, c in cols:
        if c not in (0, 1) or not _BAND_HEADING_RE.match(re.sub(r"\s+", "", r.text())):
            continue
        top = r.bbox[1]
        this_side, other_side = (left, right) if c == 0 else (right, left)
        if any(b[1] < top - 1 < b[3] for b in other_side):          # 另一栏这一高度上有行：不是分区
            continue
        if any(b[3] <= top + 1 for b in this_side if b != r.bbox) and any(b[3] <= top + 1 for b in other_side):
            breaks.append(top)
    return sorted(set(breaks))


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
# 5. 段落
# ---------------------------------------------------------------------------

def _paragraphs(ordered: list[tuple[_Row, int]], columns: dict[int, tuple[float, float]], page_no: int,
                next_block: int, figure_rows: set[int] = frozenset()) -> tuple[list[Line], int]:
    """按几何关系划分段落：换栏、行距明显变大、字号变化、首行缩进、居中行与普通行交替、上一行提前结束。

    图内文字（figure_rows 中的行）每行单独成块，且不作为下一行的“上一行”，所以紧跟其后的图注总是新的一块。
    """
    heights = [r.bbox[3] - r.bbox[1] for r, _ in ordered if id(r) not in figure_rows]
    line_h = statistics.median(heights) if heights else 10.0
    lines: list[Line] = []
    prev: tuple[_Row, int, str] | None = None
    block = next_block - 1
    for row, col in ordered:
        if id(row) in figure_rows:
            block += 1
            lines.append(Line(text=row.text(), page=page_no, bbox=row.bbox, block=block, kind="figure",
                              size=row.main.size, bold=row.main.bold))
            prev = None
            continue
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
