"""PDF 解析：把 PDF 变成 PaperDoc。

处理步骤（parse_pdf 中依次调用）：
1. _read_pages        用 PyMuPDF 读出每页的文本行（带坐标），双栏论文按“左栏→右栏”排序
2. _mark_regions      标出每行属于哪个区域：题名作者区、摘要、章节标题、正文、图表注、参考文献
3. _build_sentences   把摘要和正文切成句子，记录每句在原文中的位置；同时找出文献引用 [n]
4. _parse_references  把参考文献表切成一条条，并粗略解析作者、题名、出处、年份、DOI
5. _build_objects     由图注、表注生成图/表对象，由非正文块生成带编号公式

尚未实现、留给后续任务的部分（见 TRAE_GUIDE.md）：
- 扫描版 PDF 的 OCR、DOCX 转 PDF：任务 T9

调试方法：python -m paper_audit.parser 论文.pdf    打印每行的区域和句子切分结果
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pymupdf

from .models import (
    BBox,
    Citation,
    Equation,
    Figure,
    Line,
    Location,
    Page,
    PaperDoc,
    Reference,
    Sentence,
    Table,
)

# ---------------------------------------------------------------------------
# 正则表达式（集中放在这里，便于修改）
# ---------------------------------------------------------------------------

# 章节标题：“1 Introduction”“2.1 Data”“Abstract”“References”“参考文献”等
KNOWN_HEADINGS = (r"abstract|introduction|related work|background|methods?|methodology|materials and methods|"
                  r"experiments?|results?|discussion|conclusions?|acknowledge?ments?|references|bibliography|"
                  r"appendix|摘要|引言|相关工作|方法|实验|结果|讨论|结论|致谢|参考文献|附录")
# 编号后须紧跟大写字母或汉字，避免把 “30 (26.0%) were …” 这样以数字开头的正文行当成标题
HEADING_RE = re.compile(rf"^(?:\d+(?:\.\d+)*\.?|[IVX]+\.)\s+[A-Z一-鿿].{{0,60}}$")
KNOWN_HEADING_RE = re.compile(rf"^(?:{KNOWN_HEADINGS})$", re.I)
ABSTRACT_RE = re.compile(r"^(abstract|摘\s*要)\b", re.I)
REFERENCES_RE = re.compile(r"^(?:\d+\.?\s+)?(references|bibliography|参考文献)$", re.I)

# 图注、表注的开头：“Fig. 1.”“Figure 2:”“Table 3.”“图 1”“表 2”
# 英文要求编号后有 “.” 或 “:”，以区分正文中的 “Table 1 compares …”
CAPTION_RE = re.compile(r"^(?:(?:Fig\.?|Figure|Table)\s*(S?\d+)\s*[.:]|(?:图|表)\s*(S?\d+)[\s.:：])")
# 从图注/表注开头判断类型和编号
CAPTION_KIND_RE = re.compile(
    r"^(?:(?P<figure>Fig\.?|Figure|图)|(?P<table>Table|表))\s*(?P<label>S?\d+)\s*[.:：\s]",
    re.I,
)
SUBFIGURE_RE = re.compile(r"[(（]\s*([a-z])\s*[)）]", re.I)
EQUATION_LABEL_RE = re.compile(r"\((\d{1,3})\)\s*$")

# 正文中的顺序编码引用：[1]、[1, 3]、[2–5]
CITATION_RE = re.compile(r"\[(\d{1,3}(?:\s*[,，–—-]\s*\d{1,3})*)\]")

# 参考文献条目
REF_START_RE = re.compile(r"^\[(\d{1,3})\]\s*")
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s,;]+", re.I)
ARXIV_RE = re.compile(r"arXiv[:\s]*(\d{4}\.\d{4,5})", re.I)
YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")

# 句号后面不断句的缩写
ABBREVIATIONS = {"fig", "figs", "eq", "eqs", "al", "e.g", "i.e", "vs", "no", "tab", "sec", "ref", "refs", "cf",
                 "proc", "vol", "pp", "approx", "resp"}


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def parse_pdf(path: str | Path, filename: Optional[str] = None) -> PaperDoc:
    path = Path(path)
    with pymupdf.open(path) as pdf:
        pages, sizes = _read_pages(pdf)
        lines = [ln for p in pages for ln in p.lines]
        title = _mark_regions(lines, sizes)
        sentences, citations = _build_sentences(lines)
        references = _parse_references(lines)
        figures, tables, equations = _build_objects(lines)
        _fill_tables(pdf, tables)
    return PaperDoc(filename=filename or path.name, page_count=len(pages), title=title, pages=pages,
                    sentences=sentences, references=references, citations=citations,
                    figures=figures, tables=tables, equations=equations)


# ---------------------------------------------------------------------------
# 1. 读取文本行
# ---------------------------------------------------------------------------

def _read_pages(pdf: pymupdf.Document) -> tuple[list[Page], list[float]]:
    """返回所有页面，以及与全文各行一一对应的字号列表（用于找题名）。"""
    pages: list[Page] = []
    sizes: list[float] = []
    block_no = 0
    for index, pg in enumerate(pdf):
        number = index + 1
        width, height = pg.rect.width, pg.rect.height
        blocks = [b for b in pg.get_text("dict")["blocks"] if b.get("type") == 0]
        page = Page(number=number, width=width, height=height)
        for block in _reading_order(blocks, width):
            for text, bbox, size in _block_lines(block):
                if _is_page_number(text, bbox, height):
                    continue
                page.lines.append(Line(text=text, page=number, bbox=bbox, block=block_no))
                sizes.append(size)
            block_no += 1
        pages.append(page)
    return pages, sizes


def _block_lines(block: dict) -> list[tuple[str, BBox, float]]:
    """一个文本块中的各行。PyMuPDF 有时把同一行拆成几段（如“1”和“Introduction”），这里按纵向重叠合并。"""
    rows: list[list] = []   # [text, bbox, size]
    for ln in block["lines"]:
        text = "".join(span["text"] for span in ln["spans"])
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        bbox = tuple(round(v, 2) for v in ln["bbox"])
        size = max((span["size"] for span in ln["spans"]), default=0.0)
        if rows and _same_row(rows[-1][1], bbox):
            prev = rows[-1]
            prev[0] = f"{prev[0]} {text}" if bbox[0] >= prev[1][0] else f"{text} {prev[0]}"
            prev[1] = _union(prev[1], bbox)
            prev[2] = max(prev[2], size)
        else:
            rows.append([text, bbox, size])
    return [(r[0], r[1], r[2]) for r in rows]


def _reading_order(blocks: list[dict], page_width: float) -> list[dict]:
    """双栏版式：先通栏的题名摘要，再左栏，再右栏；单栏版式：从上到下。"""
    mid = page_width / 2

    def column(b: dict) -> int:
        x0, _, x1, _ = b["bbox"]
        if x1 <= mid + 10:
            return 0
        if x0 >= mid - 10:
            return 1
        return -1  # 跨栏

    two_column = any(column(b) == 1 and (b["bbox"][2] - b["bbox"][0]) > page_width * 0.3 for b in blocks)
    if not two_column:
        return sorted(blocks, key=lambda b: (b["bbox"][1], b["bbox"][0]))
    first_column_y = min((b["bbox"][1] for b in blocks if column(b) >= 0), default=0)

    def key(b: dict) -> tuple:
        col, y = column(b), b["bbox"][1]
        if col == -1:
            return (0 if y < first_column_y else 3, y)
        return (1 + col, y)

    return sorted(blocks, key=key)


def _same_row(a: BBox, b: BBox) -> bool:
    overlap = min(a[3], b[3]) - max(a[1], b[1])
    return overlap > 0.6 * min(a[3] - a[1], b[3] - b[1])


def _union(a: BBox, b: BBox) -> BBox:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _is_page_number(text: str, bbox: BBox, page_height: float) -> bool:
    near_edge = bbox[1] > page_height * 0.92 or bbox[3] < page_height * 0.08
    return near_edge and bool(re.fullmatch(r"[-–\s]*\d{1,4}[-–\s]*", text))


# ---------------------------------------------------------------------------
# 2. 区域
# ---------------------------------------------------------------------------

def _mark_regions(lines: list[Line], sizes: list[float]) -> str:
    """标注每行的区域和所在章节，返回题名。"""
    region = "front"
    section = ""
    caption_block = -1
    seen_heading = False
    previous_block = -1
    for ln in lines:
        text = ln.text.strip()
        first_in_block = ln.block != previous_block
        previous_block = ln.block
        if CAPTION_RE.match(text) or ln.block == caption_block:
            caption_block = ln.block     # 图注常跨多行，同一块的后续行也算图注
            ln.kind, ln.section = "caption", section
            continue
        if REFERENCES_RE.match(text):
            region, section = "references", text
            ln.kind, ln.section = "heading", text
            continue
        if region == "references":
            ln.kind, ln.section = "references", section
            continue
        if ABSTRACT_RE.match(text) and not seen_heading:
            region, section = "abstract", "Abstract"
            rest = ABSTRACT_RE.sub("", text).lstrip(" .:：—-")
            if len(rest) < 3:      # 单独一行的“Abstract”标题
                ln.kind, ln.section = "heading", section
                continue
        elif first_in_block and _is_heading(text):
            region, section, seen_heading = "body", text, True
            ln.kind, ln.section = "heading", section
            continue
        ln.kind, ln.section = region, section
    return _guess_title(lines, sizes)


def _is_heading(text: str) -> bool:
    """章节标题：较短、不以句号结尾，形如 “2.1 Data” 或单独的 “Introduction”。"""
    if len(text) >= 70 or text.endswith((".", "。", ",", "，")):
        return False
    return bool(HEADING_RE.match(text) or KNOWN_HEADING_RE.match(text))


def _guess_title(lines: list[Line], sizes: list[float]) -> str:
    """第 1 页摘要之前字号最大的几行。"""
    front = [(ln, s) for ln, s in zip(lines, sizes) if ln.page == 1 and ln.kind == "front"]
    if not front:
        return ""
    biggest = max(s for _, s in front)
    return " ".join(ln.text for ln, s in front if s >= biggest - 0.5)


# ---------------------------------------------------------------------------
# 2b. 图、表、公式对象
# ---------------------------------------------------------------------------

def _subfigure_labels(caption: str) -> list[str]:
    """从图注里读取子图标签，只保留从 a 开始的连续字母。"""
    letters = sorted({m.group(1).lower() for m in SUBFIGURE_RE.finditer(caption)})
    result: list[str] = []
    for i, letter in enumerate(letters):
        if ord(letter) - ord("a") != i:
            break
        result.append(letter)
    return result


def _build_objects(lines: list[Line]) -> tuple[list[Figure], list[Table], list[Equation]]:
    """由图注/表注生成图、表对象，由非正文块生成带编号公式。"""
    figures: list[Figure] = []
    tables: list[Table] = []
    equations: list[Equation] = []

    caption_blocks: dict[int, list[Line]] = {}
    for ln in lines:
        if ln.kind == "caption":
            caption_blocks.setdefault(ln.block, []).append(ln)

    seen_figures: set[str] = set()
    seen_tables: set[str] = set()
    for group in caption_blocks.values():
        first = group[0]
        m = CAPTION_KIND_RE.match(first.text)
        if not m:
            continue
        label = m.group("label")
        caption = " ".join(ln.text for ln in group)
        location = Location(page=first.page, bboxes=[ln.bbox for ln in group], quote=caption[:300])
        if m.group("figure"):
            if label in seen_figures:
                continue
            seen_figures.add(label)
            figures.append(Figure(label=label, caption=caption,
                                  subfigures=_subfigure_labels(caption), location=location))
        else:
            if label in seen_tables:
                continue
            seen_tables.add(label)
            tables.append(Table(label=label, caption=caption, location=location, page=first.page))

    body_blocks: dict[int, list[Line]] = {}
    for ln in lines:
        if ln.kind == "body":
            body_blocks.setdefault(ln.block, []).append(ln)

    seen_equations: set[str] = set()
    for block in body_blocks.values():
        if _looks_like_prose(" ".join(ln.text for ln in block)):
            continue
        for ln in block:
            m = EQUATION_LABEL_RE.search(ln.text)
            if not m or m.group(1) in seen_equations:
                continue
            seen_equations.add(m.group(1))
            equations.append(Equation(
                label=m.group(1),
                location=Location(page=ln.page, bboxes=[ln.bbox], quote=ln.text),
            ))

    return figures, tables, equations


def _fill_tables(pdf: pymupdf.Document, tables: list[Table]) -> None:
    """把表格线框检测结果填入 Table.rows / cell_bboxes；找不到线框时退回文字行切分。"""
    for page_no in sorted({t.page for t in tables if t.page}):
        page = pdf[page_no - 1]
        try:
            raw_tables = page.find_tables().tables
        except Exception:
            raw_tables = []

        used: set[int] = set()
        for table in [t for t in tables if t.page == page_no]:
            caption_box = _union_bboxes(table.location.bboxes)
            if caption_box is None:
                continue
            best: Optional[tuple[float, int]] = None
            for i, raw in enumerate(raw_tables):
                if i in used or _horizontal_overlap(raw.bbox, caption_box) <= 0:
                    continue
                gap = raw.bbox[1] - caption_box[3]   # 表格通常在表注下方
                if gap < -5:
                    continue
                if best is None or gap < best[0]:
                    best = (gap, i)
            if best is not None:
                used.add(best[1])
                _fill_table_rows(table, raw_tables[best[1]])
            else:
                _fill_table_from_text(page, table, caption_box)


def _fill_table_rows(table: Table, raw) -> None:
    """把 PyMuPDF 的表格结果转成 rows；三线表常把多行数据合并进一个单元格，需要按换行拆开。"""
    rows = raw.extract()
    if not rows:
        return
    row_boxes = []
    for row in raw.rows:
        row_boxes.append(_union_bboxes([cell for cell in getattr(row, "cells", []) if cell]))

    out_rows: list[list[str]] = []
    out_boxes: list[list[Optional[BBox]]] = []
    for i, row in enumerate(rows):
        cells = [str(cell) if cell is not None else "" for cell in row]
        if not any(cell.strip() for cell in cells):
            continue
        cell_boxes = list(getattr(raw.rows[i], "cells", [])) if i < len(raw.rows) else []
        counts = {len(cell.split("\n")) for cell in cells if cell.strip()}
        if len(counts) == 1 and next(iter(counts)) > 1:
            n = next(iter(counts))
            split = [cell.split("\n") for cell in cells]
            for j in range(n):
                out_rows.append([parts[j].strip() if j < len(parts) else "" for parts in split])
                boxes: list[Optional[BBox]] = []
                for box in cell_boxes:
                    if box:
                        x0, y0, x1, y1 = box
                        h = (y1 - y0) / n
                        boxes.append((x0, y0 + h * j, x1, y0 + h * (j + 1)))
                    else:
                        boxes.append(None)
                if not any(boxes) and row_boxes[i]:
                    x0, y0, x1, y1 = row_boxes[i]
                    h = (y1 - y0) / n
                    boxes = [(x0, y0 + h * j, x1, y0 + h * (j + 1)) for _ in cells]
                out_boxes.append(boxes)
        else:
            out_rows.append([" ".join(cell.split()) for cell in cells])
            boxes = [box for box in cell_boxes] or ([row_boxes[i]] * len(cells) if row_boxes[i] else [])
            out_boxes.append(boxes or [None] * len(cells))

    if out_rows:
        table.rows, table.cell_bboxes = out_rows, out_boxes


def _fill_table_from_text(page: pymupdf.Page, table: Table, caption_box: BBox) -> None:
    """没有表格线框时，取表注下方同栏的非正文文本行，按空白切分。"""
    rows: list[list[str]] = []
    boxes: list[list[Optional[BBox]]] = []
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        bbox = tuple(round(v, 2) for v in block["bbox"])
        if bbox[1] < caption_box[3] - 2 or _horizontal_overlap(bbox, caption_box) <= 0:
            continue
        if bbox[1] - caption_box[3] > 300:
            continue
        text = " ".join("".join(span["text"] for span in line["spans"]) for line in block["lines"]).strip()
        if not text or _looks_like_prose(text):
            continue
        cells = text.split()
        if len(cells) < 2:
            continue
        rows.append(cells)
        boxes.append([bbox] * len(cells))
    if rows:
        table.rows, table.cell_bboxes = rows, boxes


def _union_bboxes(bboxes: list[BBox]) -> Optional[BBox]:
    if not bboxes:
        return None
    return (min(b[0] for b in bboxes), min(b[1] for b in bboxes),
            max(b[2] for b in bboxes), max(b[3] for b in bboxes))


def _horizontal_overlap(a: BBox, b: BBox) -> float:
    return min(a[2], b[2]) - max(a[0], b[0])


# ---------------------------------------------------------------------------
# 3. 句子与引用
# ---------------------------------------------------------------------------

@dataclass
class _Stream:
    """把若干行拼成一段文字，并记住每个字符来自哪一行，用于把句子映射回原文位置。"""
    text: str
    spans: list[tuple[int, int, Line]]   # (起, 止, 行)

    @classmethod
    def from_lines(cls, lines: list[Line]) -> "_Stream":
        text, spans = "", []
        for ln in lines:
            t = ln.text
            if text:
                if text.endswith("-") and t[:1].islower():        # 行末连字符断词
                    text = text[:-1]
                elif not (_is_cjk(text[-1]) and _is_cjk(t[0])):  # 中文之间不加空格
                    text += " "
            start = len(text)
            text += t
            spans.append((start, len(text), ln))
        return cls(text, spans)

    def locate(self, a: int, b: int) -> Location:
        """字符区间 [a, b) 在原文中的位置。首尾两行按字符比例截取，只保留首行所在页的框。"""
        boxes: list[BBox] = []
        page = None
        for s, e, ln in self.spans:
            if e <= a or s >= b:
                continue
            if page is None:
                page = ln.page
            if ln.page != page:
                break
            x0, y0, x1, y1 = ln.bbox
            n = max(e - s, 1)
            left = x0 + (x1 - x0) * max(0, a - s) / n
            right = x0 + (x1 - x0) * min(n, b - s) / n
            boxes.append((round(left, 2), y0, round(right, 2), y1))
        return Location(page=page or 1, bboxes=boxes, quote=self.text[a:b])


def _build_sentences(lines: list[Line]) -> tuple[list[Sentence], list[Citation]]:
    sentences: list[Sentence] = []
    citations: list[Citation] = []
    for group in _prose_groups(lines):
        stream = _Stream.from_lines(group)
        for a, b in _split_sentences(stream.text):
            sid = f"s-{len(sentences) + 1}"
            first = group[0]
            sentences.append(Sentence(id=sid, text=stream.text[a:b], kind=first.kind, section=first.section,
                                      location=stream.locate(a, b)))
            for m in CITATION_RE.finditer(stream.text, a, b):
                citations.append(Citation(raw=m.group(0), labels=expand_citation(m.group(1)), sentence_id=sid,
                                          location=stream.locate(m.start(), m.end())))
    return sentences, citations


def _prose_groups(lines: list[Line]) -> list[list[Line]]:
    """把同一章节中连续的正文块拼在一起（句子可能跨栏、跨页）；表格行、公式等非正文块不参与。"""
    groups: list[list[Line]] = []
    current: list[Line] = []
    blocks: dict[int, list[Line]] = {}
    for ln in lines:
        if ln.kind in ("abstract", "body"):
            blocks.setdefault(ln.block, []).append(ln)
    for block_lines in blocks.values():
        prose = _looks_like_prose(" ".join(ln.text for ln in block_lines))
        same_section = current and current[-1].section == block_lines[0].section \
            and current[-1].kind == block_lines[0].kind
        if not prose:
            if current:
                groups.append(current)
            current = []
            continue
        if current and not same_section:
            groups.append(current)
            current = []
        current.extend(block_lines)
    if current:
        groups.append(current)
    return groups


MATH_WORDS = {"exp", "log", "sin", "cos", "tan", "max", "min", "arg", "softmax", "sup", "inf", "lim", "det"}


def _looks_like_prose(text: str) -> bool:
    """至少两个小写英文单词（排除 exp、log 等公式函数名）或六个汉字。表格行、公式块返回 False。"""
    words = [w for w in re.findall(r"\b[a-z]{3,}\b", text) if w not in MATH_WORDS]
    return len(words) >= 2 or len(re.findall(r"[一-鿿]", text)) >= 6


def _split_sentences(text: str) -> list[tuple[int, int]]:
    """返回各句的字符区间。英文按句号断句（跳过缩写和人名首字母），中文按。！？断句。"""
    out, start = [], 0
    for m in re.finditer(r"[.!?](?=\s+[A-Z0-9\[(“\"])|[。！？]", text):
        end = m.end()
        if m.group(0) == ".":
            token = re.search(r"(\S+)$", text[start:m.start()])
            word = token.group(1).lower().strip("(") if token else ""
            if word in ABBREVIATIONS or re.fullmatch(r"[a-z]", word):
                continue
        sentence = text[start:end].strip()
        if sentence:
            a = text.index(sentence, start)
            out.append((a, a + len(sentence)))
        start = end
    tail = text[start:].strip()
    if tail:
        a = text.index(tail, start)
        out.append((a, a + len(tail)))
    return out


def expand_citation(body: str) -> list[str]:
    """“1, 3–5” → ["1", "3", "4", "5"]。区间写反或过大时只保留两端。"""
    labels: list[str] = []
    for part in re.split(r"[,，]", body):
        part = part.strip()
        m = re.fullmatch(r"(\d+)\s*[–—-]\s*(\d+)", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            labels += [str(i) for i in range(a, b + 1)] if 0 < b - a <= 50 else [m.group(1), m.group(2)]
        elif part.isdigit():
            labels.append(part)
    return labels


def _is_cjk(ch: str) -> bool:
    return "一" <= ch <= "鿿" or ch in "，。；：、（）"


# ---------------------------------------------------------------------------
# 4. 参考文献
# ---------------------------------------------------------------------------

def _parse_references(lines: list[Line]) -> list[Reference]:
    entries: list[list[Line]] = []
    for ln in lines:
        if ln.kind != "references":
            continue
        if REF_START_RE.match(ln.text) or not entries:
            entries.append([ln])
        else:
            entries[-1].append(ln)
    refs = []
    for i, entry in enumerate(entries, start=1):
        stream = _Stream.from_lines(entry)
        m = REF_START_RE.match(stream.text)
        label = m.group(1) if m else str(i)
        loc = stream.locate(0, len(stream.text))
        refs.append(parse_reference(stream.text, label, loc))
    return refs


def parse_reference(raw: str, label: str, location: Location) -> Reference:
    """粗略解析一条参考文献：作者. 题名. 出处, 年份."""
    body = REF_START_RE.sub("", raw).strip()
    doi_m = DOI_RE.search(body)
    doi = doi_m.group(0).rstrip(".").lower() if doi_m else ""
    arxiv_m = ARXIV_RE.search(body)
    years = [m.group(0) for m in YEAR_RE.finditer(DOI_RE.sub("", body))]   # 去掉 DOI，避免把 DOI 里的数字当年份
    segments = _split_segments(re.sub(r"\s*(?:doi:|https?://doi\.org/)\s*$", "", DOI_RE.sub("", body).strip()))
    authors = _split_authors(segments[0]) if len(segments) > 1 else []
    title = re.sub(r"\[[A-Z](?:/OL)?\]$", "", segments[1]).strip() if len(segments) > 1 else ""
    venue = re.sub(r"^In\s+", "", segments[2]).strip() if len(segments) > 2 else ""
    venue = re.split(r",\s*(?:\d|pages|vol)", venue)[0].strip()
    return Reference(label=label, raw=raw, authors=authors, title=title, venue=venue,
                     year=years[-1] if years else "", doi=doi,
                     arxiv_id=arxiv_m.group(1) if arxiv_m else "", location=location)


def _split_segments(text: str) -> list[str]:
    """按“. ”切分，跳过人名首字母（“K. He”）和缩写。"""
    segments, start = [], 0
    for m in re.finditer(r"\.\s+", text):
        token = re.search(r"(\S+)$", text[start:m.start()])
        word = token.group(1) if token else ""
        if re.fullmatch(r"[A-Z]|[A-Z]\.[A-Z]|[A-Z][a-z]?\.[A-Z]", word) or word.lower() in ABBREVIATIONS - {"al"}:
            continue
        segments.append(text[start:m.start()].strip())
        start = m.end()
    tail = text[start:].strip().rstrip(".")
    if tail:
        segments.append(tail)
    return segments


def _split_authors(text: str) -> list[str]:
    text = re.sub(r",?\s*(?:et al\.?|等)$", "", text.strip())
    parts = re.split(r",\s*(?:and\s+)?|\s+and\s+|，|、", text)
    return [p.strip() for p in parts if p.strip()]


# ---------------------------------------------------------------------------
# 工具函数（供核查项使用）
# ---------------------------------------------------------------------------

def locate_text(doc: PaperDoc, text: str, page: Optional[int] = None) -> Optional[Location]:
    """在原文中找一小段文字（不跨行），返回位置；找不到返回 None。可指定优先查找的页。"""
    lines = doc.lines()
    if page is not None:
        lines = sorted(lines, key=lambda ln: ln.page != page)
    for ln in lines:
        i = ln.text.find(text)
        if i >= 0:
            return _Stream.from_lines([ln]).locate(i, i + len(text))
    return None


# ---------------------------------------------------------------------------
# 调试
# ---------------------------------------------------------------------------

def _debug(path: str) -> None:
    doc = parse_pdf(path)
    print(f"题名：{doc.title}\n页数：{doc.page_count}\n")
    for ln in doc.lines():
        print(f"p{ln.page} b{ln.block:<3} {ln.kind:<10} {ln.text[:90]}")
    print(f"\n句子 {len(doc.sentences)} 句：")
    for s in doc.sentences:
        print(f"  [{s.id}] ({s.kind}) {s.text[:100]}")
    print(f"\n参考文献 {len(doc.references)} 条：")
    for r in doc.references:
        print(f"  [{r.label}] 作者={r.authors[:3]} 题名={r.title!r} 出处={r.venue!r} 年={r.year} doi={r.doi}")
    print(f"\n引用：{[c.raw for c in doc.citations]}")


if __name__ == "__main__":
    _debug(sys.argv[1])
