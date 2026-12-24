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
from .table_structure import PageChar, read_page_chars, rebuild_table_grid
from .text import has_cjk, join_texts, looks_like_prose, normalize_text, tighten_cjk_spaces

SUBFIGURE_RE = re.compile(r"[(（]\s*([a-zA-Z])\s*[)）]")
# 分组子图：“(H, I)”“(G, H)”“(C and D)”“(A & B)”
SUBFIGURE_GROUP_RE = re.compile(r"[(（]\s*([a-zA-Z](?:\s*(?:,|and|&)\s*[a-zA-Z])+)\s*[)）]", re.I)
# 子图区间：“(a-e)”“(a)–(e)”“(a)~(d)”“a–c”“From a–h”（不要求括号和第二个字母用括号括起来）
SUBFIGURE_RANGE_RE = re.compile(
    r"(?<![A-Za-z0-9])[（(]?\s*([a-zA-Z])\s*[)）]?\s*[-–—~～至]\s*[（(]?\s*([a-zA-Z])\s*[)）]?(?![A-Za-z0-9])"
)
# PLOS 图注写法：“a, c Immunofluorescence…” “b, d Immune cells…”（分句开头、逗号分隔的一组子图标签）
SUBFIGURE_LIST_RE = re.compile(
    r"(?:^|[.;:！？。；：]\s*)([a-z](?:\s*,\s*[a-z])+)\s*\.?\s+(?=[A-Z0-9])")
# PLOS/Nature 单子图写法：“a Kaplan-Meier curve…”“g GSEA enrichment plots…”“b A summary…”（分句开头的小写字母 + 大写说明）
SUBFIGURE_SINGLE_RE = re.compile(r"(?:^|[.;:！？。；：]\s*)([a-z])\s+(?=[A-Z0-9]|[a-z][A-Z0-9])")
# 大写句首写法：“C. Measured doubling times. D. Cell cycle distribution…”
SUBFIGURE_UPPER_PERIOD_RE = re.compile(r"(?:^|[.;:！？。；：]\s*)([A-Z])\.\s+(?=[A-Z0-9])")
# 提取丢左括号的子图标签：“VLDL B) triglyceride…”“C) 8305C” → B / C
SUBFIGURE_CLOSE_PAREN_RE = re.compile(r"(?<![A-Za-z0-9])([A-Z])\)\s+(?=[A-Za-z0-9])")
EQUATION_LABEL_RE = re.compile(r"[(（]\s*(\d{1,3}(?:[.\-]\d{1,3})?)\s*[)）]\s*$")

class PageTables(dict):
    """页码 → PyMuPDF 检测到的表格。assigned 记录检测阶段的配对：(页码, 表注首行位置) → 表格序号，
    fill_tables 直接复用，保证检测和填充用的是同一个配对。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.assigned: dict[tuple[int, tuple], int] = {}


def _caption_key(page: int, bbox: BBox) -> tuple[int, tuple]:
    return page, tuple(round(v, 1) for v in bbox)


def caption_only_tables(tables: list[Table], page_tables: PageTables,
                         lines: list[Line]) -> list[str]:
    """找出「只有表注、找不到表体」的表号。

    有些排版里 “Table 18 | …” 后面跟的不是数据表格，而是提示词示例框、代码片段
    或纯描述段落。PyMuPDF 在这些页上一个表格都检测不到，解析器却照样按表注
    生成一个 Table 对象，结果是一个永远填不满的空表。

    判定条件：表注所在页一格表格都没检出（无线表兜底也没找到），表注下方也没有
    横向对齐的多列短标签行（真表格体的样子）。返回这些表号，调用方据此不生成
    Table 对象。
    """
    labels: list[str] = []
    for table in tables:
        if table.rows or not table.page:
            continue
        if str(table.label).upper().startswith("S"):
            continue                      # 补充材料表（S1 等）常常只有标题没有表体，属于正常情况
        raw = page_tables.get(table.page, [])
        if raw:
            continue                      # 这一页有检出表格，只是没配对到本表注
        page_lines = [ln for ln in lines if ln.page == table.page]
        # 表注位置用 Table 自己的 location（表注 bbox），不能用“表号出现在文字里”来找：
        # 表格体内也可能出现 “Table 1” 字样（如 “ConvNet config. (Table 1)”），会把位置找错。
        cap_boxes = table.location.bboxes or []
        if not cap_boxes:
            continue
        cap_bottom = max(box[3] for box in cap_boxes)
        below = [ln for ln in page_lines
                 if ln.kind == "table" and ln.bbox[1] >= cap_bottom - 2]
        if below:
            continue                      # 表注下面确实有表格体，只是没解析出内容
        if _has_columnar_body(page_lines, cap_bottom) or _has_short_label_rows(page_lines, cap_bottom):
            continue                      # 表注下方有表格体（哪怕没检出结构），是真表格
        if _has_wide_body(page_lines, cap_bottom):
            continue                      # 表体在表注上方，且是横跨版心的宽行：真表格
        labels.append(table.label)
    return labels


def _has_wide_body(page_lines, cap_bottom: float) -> bool:
    """表注上方是否有横跨版心的宽行（表格体在表注上方的版式）。

    正文行通常只占一栏或两栏，表格体常常横跨整个版心；这里比较行宽与整页正文行的
    常见宽度，明显更宽且在表注附近的行说明这里原本是一张表。
    """
    widths = [ln.bbox[2] - ln.bbox[0] for ln in page_lines
              if ln.kind == "body" and ln.bbox[2] > ln.bbox[0]]
    if not widths:
        return False
    widths.sort()
    typical = widths[len(widths) // 2]
    if typical <= 0:
        return False
    for ln in page_lines:
        if ln.kind != "body":
            continue
        width = ln.bbox[2] - ln.bbox[0]
        if width > typical * 1.4 and -260 < ln.bbox[3] - cap_bottom < 60:
            return True
    return False


def _has_short_label_rows(page_lines, cap_bottom: float) -> bool:
    """表注下方是否有多行短标签（真表格体，即使横向没对齐也说明这里有表格）。

    竖排表头（“ConvNet Configuration | 11 weight | 13 weight …”）每一行只有一格，
    横向并不对齐，但仍然是表格；提示词示例框里每行都是整段文字，标签很长。
    """
    short = 0
    for ln in page_lines:
        if ln.kind not in ("body", "table", "front", "footnote", "abstract"):
            continue
        if ln.bbox[1] < cap_bottom - 2:
            continue
        if match_caption(ln.text, allow_sentence=True):
            break
        if ln.bbox[1] - cap_bottom > 200:
            break                          # 离表注太远，不是表体
        if len(ln.text.strip()) <= 20:
            short += 1
        if short >= 3:
            return True
    return False


def _has_columnar_body(page_lines: list[Line], cap_bottom: float) -> bool:
    """表注下方是否有横向对齐的多列短标签行（真表格体的样子）。

    真表格体常见两种形态：横排的表头（“A | A-LRN | B …”）或竖排的表头（“ConvNet
    Configuration | 11 weight | 13 weight …”，每行只有一格）。两者都表现为同一行里
    多个短标签横向排开；提示词示例框和描述段落则是整段文字，不会这样对齐。
    """
    rows: list[list[Line]] = []
    for ln in page_lines:
        if ln.kind not in ("body", "table", "front", "footnote", "abstract"):
            continue
        if ln.bbox[1] < cap_bottom - 2:
            continue
        if match_caption(ln.text, allow_sentence=True):
            break
        if rows and ln.bbox[1] - rows[-1][0].bbox[1] > 24:
            break                          # 与上一行间距过大：已经不是表体了
        if rows and abs(ln.bbox[1] - rows[-1][0].bbox[1]) <= 2:
            rows[-1].append(ln)
        else:
            rows.append([ln])
    aligned = 0
    for row in rows:
        if len(row) < 3:
            continue
        if any(len(ln.text.strip()) > 24 for ln in row):
            continue                      # 是句子不是表格标签
        xs = sorted(ln.bbox[0] for ln in row)
        gaps = [b - a for a, b in zip(xs, xs[1:])]
        if gaps and min(gaps) > 12 and max(gaps) - min(gaps) <= 40:
            aligned += 1
    return aligned >= 2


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
    captions = [ln for ln in lines if ln.kind == "caption" and (match_caption(ln.text, allow_sentence=True) or ("", ""))[0] == "table"]
    found = PageTables()
    prepared = {}
    for page_no in sorted({ln.page for ln in captions}):
        page = pdf[page_no - 1]
        drawings = (dense_drawings or {}).get(page_no)
        page_lines = [ln for ln in lines if ln.page == page_no]
        try:
            raw = _merge_stacked([t for t in find_tables(page, drawings).tables if _has_content(t)], page_lines)
        except Exception:   # 个别 PDF 上 find_tables 会出错，不影响其他部分
            raw = []
        words = page.get_text("words")
        page_caps: list[Line] = []
        labels_done: set[str] = set()        # 中英双语表注（“表 1”“Tab. 1”）只处理一次
        for cap in [c for c in captions if c.page == page_no]:
            label = (match_caption(cap.text, allow_sentence=True) or ("", ""))[1]
            if label and label in labels_done:
                continue
            labels_done.add(label)
            page_caps.append(cap)
        boxes = [_caption_block_box(page_lines, cap, words) for cap in page_caps]
        prepared[page_no] = (page, drawings, raw, page_lines, words, page_caps, boxes)
    votes = [caption_side_votes(v[6], v[2]) for v in prepared.values()]
    votes += [_rule_side_votes(v[6], _horizontal_rules(v[0], v[1])) for v in prepared.values()]
    document_votes = (sum(v[0] for v in votes), sum(v[1] for v in votes))
    for page_no, (page, drawings, raw, page_lines, words, page_caps, boxes) in prepared.items():
        page_votes = [caption_side_votes(boxes, raw), _rule_side_votes(boxes, _horizontal_rules(page, drawings))]
        below_votes, above_votes = sum(v[0] for v in page_votes), sum(v[1] for v in page_votes)
        if below_votes == above_votes:
            below_votes, above_votes = document_votes
        directions = (False, True) if above_votes > below_votes else (True, False)   # True：表格在表注下方
        assigned = assign_tables(boxes, raw, document_votes)
        for ci, cap in enumerate(page_caps):
            if ci in assigned:
                continue
            found_table = None
            for below in directions:            # 先在本页（或全文）多数表格所在的一侧找
                taken = [raw[k].bbox for k in assigned.values()]
                found_table = _borderless_table(page, page_lines, cap, drawings, taken, below=below,
                                                words=words) \
                    or _ruled_table(page, page_lines, cap, words, drawings, taken, below=below)
                if found_table is not None:
                    break
            if found_table is not None:
                raw.append(found_table)
                assigned[ci] = len(raw) - 1
        for ci, ti in assigned.items():
            found.assigned[_caption_key(page_no, page_caps[ci].bbox)] = ti
        found[page_no] = raw
        for k, ln in enumerate(page_lines):
            if ln.kind in ("body", "abstract", "front", "footnote", "caption") and any(_inside(ln.bbox, t.bbox) for t in raw):
                if not (ln.kind == "caption" and match_caption(ln.text, allow_sentence=True)):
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
        if words is not None and not match_caption(ln.text, allow_sentence=True) and _cell_count(ln, words) >= 2:
            break
        if not match_caption(ln.text, allow_sentence=True) and re.search(r"[.。]\s*$", block[-1].text) and not ln.text[:1].islower():
            break                          # 表注已经以句号结束，下一行（表格第一行）不再是表注
        block.append(ln)
    return block


def _caption_block_box(page_lines: list[Line], caption: Line, words: Optional[list] = None) -> BBox:
    return union_bboxes([ln.bbox for ln in _caption_block_lines(page_lines, caption, words)]) or caption.bbox


def _borderless_table(page: pymupdf.Page, page_lines: list[Line], caption: Line, drawings: Optional[list] = None,
                      taken: Optional[list] = None, below: Optional[bool] = None,
                      words: Optional[list] = None):
    """无线表格：表注下方（找不到再看上方）连续的、有明显列间距的行，用 PyMuPDF 的文字对齐策略切单元格。

    taken：已经分给其他表注的表格区域，其中的行不再收入（上一张表紧挨着本表注时，往上找会捡到它）。
    纯中文表头（“检测器名称实际虚警率检测概率”）去掉空白后像一句话，但有 3 段以上明显隔开的文字时仍算表格行。
    """
    words = words if words is not None else page.get_text("words")
    block = _caption_block_lines(page_lines, caption, words)
    i, j = page_lines.index(block[0]), page_lines.index(block[-1])
    taken = taken or []
    sides = ((True, page_lines[j + 1:]), (False, page_lines[:i][::-1]))
    for side_below, candidates in (sides if below is None else [x for x in sides if x[0] == below]):
        rows: list[Line] = []
        for ln in candidates:
            if rows:
                gap = ln.bbox[1] - rows[-1].bbox[3] if side_below else rows[-1].bbox[1] - ln.bbox[3]
                if gap > 2.5 * max(ln.bbox[3] - ln.bbox[1], 1):
                    break
            cells = _cell_count(ln, words)
            if ln.kind not in ("body", "caption", "front", "footnote", "abstract") or match_caption(ln.text, allow_sentence=True) \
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
                 drawings: Optional[list] = None, taken: Optional[list] = None, below: Optional[bool] = None):
    """三线表：表注下方（找不到再看上方）紧挨着的一组横线围成的区域，按文字对齐切单元格。

    只有横线、没有竖线的表格，PyMuPDF 按线条找不到；单元格内容折行时按列间距也找不到。
    横线组从离表注最近的一条开始，相邻两条间距不超过 450 pt（超过 120 pt 的“表体”间隔只跨一次），
    中间不能隔着其他图注表注，
    且不能比最近那条线更宽（三线表的顶线、底线最宽，中间的分隔线只会更窄）。
    """
    block = _caption_block_lines(page_lines, caption, words)
    cap_box = union_bboxes([ln.bbox for ln in block]) or caption.bbox
    cap_box = _extend_caption_box(page_lines, cap_box, block, words)
    # 横线与表注横向重叠超过较窄一方的一半（并排的两张表，左表横线伸进右栏 1 pt 不算）
    all_rules = [r for r in _horizontal_rules(page, drawings)
                 if min(r[2], cap_box[2]) - max(r[1], cap_box[0]) > 0.5 * min(r[2] - r[1], cap_box[2] - cap_box[0])]
    other_captions = [ln.bbox for ln in page_lines if ln.kind == "caption" and ln not in block and match_caption(ln.text, allow_sentence=True)]

    def between(y0: float, y1: float, rule) -> bool:
        lo, hi = min(y0, y1), max(y0, y1)
        # 并排的另一个表注（DDPM：左表的横线右端比右栏表注的左端多出 1 pt）不算夹在中间
        return any(lo < box[1] < hi and min(box[2], rule[2]) - max(box[0], rule[1]) > 5 for box in other_captions)

    for side_below in ((True, False) if below is None else (below,)):
        rules = sorted((r for r in all_rules if (r[0] >= cap_box[3] - 2 if side_below else r[0] <= cap_box[1] + 2)),
                       key=lambda r: r[0], reverse=not side_below)
        if not rules or abs(rules[0][0] - (cap_box[3] if side_below else cap_box[1])) > 40:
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


def _extend_caption_box(page_lines: list[Line], box: BBox, block: list[Line], words: list) -> BBox:
    """表注的续行没被标成 caption 时（DDPM 右栏的表 2，表注 5 行，与左栏表格的行交错），按几何关系补上：
    左端与表注对齐、不超出表注右端、紧接在下方、不是多列的表格行、不是另一个图注表注。"""
    x0, y0, x1, y1 = box
    h = max(block[0].bbox[3] - block[0].bbox[1], 1)
    candidates = sorted((ln for ln in page_lines if ln not in block and ln.bbox[1] >= y1 - 1), key=lambda ln: ln.bbox[1])
    for ln in candidates:
        if ln.bbox[1] - y1 > 0.8 * h:
            break
        if abs(ln.bbox[0] - x0) > 3 or ln.bbox[2] > x1 + 5:
            continue
        if match_caption(ln.text, allow_sentence=True) or _cell_count(ln, words) >= 2:
            break
        y1 = ln.bbox[3]
    return (x0, y0, x1, y1)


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

def _same_column(a: Line, b: Line) -> bool:
    return min(a.bbox[2], b.bbox[2]) - max(a.bbox[0], b.bbox[0]) > 20


def _attach_orphan_caption(groups: list[list[Line]], ln: Line, allow_single_fallback: bool = True) -> bool:
    """把没有图注开头的续行接回同页同一排的图注组（双栏排版的长图注常跨到另一栏顶部）。"""
    candidates = [g for g in groups if g and g[0].page == ln.page and match_caption(g[0].text, allow_sentence=True)]
    if not candidates:
        return False
    # 优先：横向与续行分属两栏，且组里有一行与续行在同一高度（图注起始行）
    for group in reversed(candidates):
        if any(not _same_column(other, ln) and abs(other.bbox[1] - ln.bbox[1]) <= 20 for other in group):
            group.append(ln)
            return True
    # 同页只有一个图注组时直接接上（单栏跨块续行）
    if allow_single_fallback and len(candidates) == 1:
        candidates[0].append(ln)
        return True
    return False


def build_objects(lines: list[Line]) -> tuple[list[Figure], list[Table], list[Equation]]:
    figures: list[Figure] = []
    tables: list[Table] = []
    seen: set[tuple[str, str]] = set()

    groups: list[list[Line]] = []
    current: list[Line] = []
    for ln in lines:
        if ln.kind != "caption":
            if ln.kind != "figure" and current:       # 图内文字不打断图注；其他区域结束当前图注
                groups.append(current)
                current = []
            continue
        hit = match_caption(ln.text, allow_sentence=True)
        if current and hit and hit != match_caption(current[0].text, allow_sentence=True):
            # 并排的两个图注会分进同一块，或紧挨着出现：遇到新的图注开头就拆开
            groups.append(current)
            current = []
        if not hit:
            # 跨栏图注续行可能被栏间正文/其他图注隔开：按同页、同一排高度接回对应图注组
            if current and _same_column(current[0], ln):
                current.append(ln)
            elif _attach_orphan_caption(groups, ln, allow_single_fallback=False):
                continue
            elif current:
                current.append(ln)
            else:
                _attach_orphan_caption(groups, ln, allow_single_fallback=True)
            continue
        current.append(ln)
    if current:
        groups.append(current)
    for group in groups:
        hit = match_caption(group[0].text, allow_sentence=True)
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
    letters = {m.group(1).lower() for m in SUBFIGURE_RE.finditer(caption)}
    for m in SUBFIGURE_GROUP_RE.finditer(caption):
        letters |= {part.strip().lower() for part in re.split(r"\s*(?:,|and|&)\s*", m.group(1), flags=re.I)
                    if part.strip()}
    for m in SUBFIGURE_RANGE_RE.finditer(caption):
        a, b = m.group(1).lower(), m.group(2).lower()
        if a < b and ord(b) - ord(a) <= 12:
            letters |= {chr(c) for c in range(ord(a), ord(b) + 1)}
    for m in SUBFIGURE_LIST_RE.finditer(caption):
        letters |= {part.strip().lower() for part in m.group(1).split(",") if part.strip()}
    for m in SUBFIGURE_SINGLE_RE.finditer(caption):
        letters.add(m.group(1).lower())
    for m in SUBFIGURE_UPPER_PERIOD_RE.finditer(caption):
        letters.add(m.group(1).lower())
    for m in SUBFIGURE_CLOSE_PAREN_RE.finditer(caption):
        letters.add(m.group(1).lower())
    letters = sorted(letters)
    result: list[str] = []
    for i, letter in enumerate(letters):
        if ord(letter) - ord("a") != i:
            break
        result.append(letter)
    return result


# 编号前是提及用语或另一个编号：“见式 (6)”“Eqs. (5) and (6)”“equations (5), (6)”，不是公式本身
_EQUATION_MENTION_BEFORE_RE = re.compile(
    r"(?:(?:式|公式|Eqs?\.|Equations?|equations?|and|or|to|和|与|及|至|到)\s*"
    r"|[(（]\s*[\dA-Za-z.\-–]{1,8}\s*[)）]\s*[,，、]\s*)$")
_MATH_RE = re.compile(r"[=+−×·∑∏∫√≤≥<>^∂∇∈∝≈≡αβγδεζηθλμνξπρστφχψωΩΣΔΘΛΦΨ]")


def _equations(lines: list[Line]) -> list[Equation]:
    """公式编号：行末的 “(6)”“（2-1）”。

    整块不像正文时，块里行末带编号的行都是公式；公式和正文被版面分进同一块时（公式紧贴上下文），
    逐行判断：编号前的内容含数学符号或很短（编号单独一行、公式本体在上一行），本行不像正文句子，
    并且编号前不是 “式”“Eq.”“and” 这类提及用语。
    """
    blocks: dict[int, list[Line]] = {}
    for ln in lines:
        if ln.kind == "body":
            blocks.setdefault(ln.block, []).append(ln)
    equations: list[Equation] = []
    seen: set[str] = set()
    for block in blocks.values():
        prose_block = looks_like_prose(" ".join(ln.text for ln in block))
        for ln in block:
            m = EQUATION_LABEL_RE.search(ln.text)
            if not m or m.group(1) in seen:
                continue
            if prose_block:
                before = ln.text[:m.start()].rstrip()
                # 句子里出现 “equation (10)” 是提及；但带数学符号的行（hjh… = 0, (7)）是公式本体，
                # 即使和前后文分到同一块、被 looks_like_prose 判成散文也不能跳过。
                if _EQUATION_MENTION_BEFORE_RE.search(before):
                    continue
                if not (_MATH_RE.search(before) or len(before) <= 12):
                    continue
            seen.add(m.group(1))
            equations.append(Equation(label=m.group(1),
                                      location=Location(page=ln.page, bboxes=[ln.bbox], quote=ln.text)))
    return equations


# ---------------------------------------------------------------------------
# 表格内容
# ---------------------------------------------------------------------------

def fill_tables(tables: list[Table], page_tables: PageTables,
                pdf: Optional[pymupdf.Document] = None) -> None:
    """把检测到的表格分给表注（assign_tables），填入 rows / cell_bboxes。

    传入 pdf 时，用页面字符重建表格结构（见 table_structure.py）；不传则沿用 extract() 的纯文本矩阵。
    """
    pages = sorted({t.page for t in tables if t.page})
    per_page = {p: ([union_bboxes(t.location.bboxes) for t in tables if t.page == p], page_tables.get(p, []))
                for p in pages}
    votes = [caption_side_votes(boxes, raw) for boxes, raw in per_page.values()]
    document_votes = (sum(v[0] for v in votes), sum(v[1] for v in votes))
    chars_cache: dict[int, list[PageChar]] = {}
    for page_no in pages:
        page_objs = [t for t in tables if t.page == page_no]
        boxes, raw_tables = per_page[page_no]
        recorded = getattr(page_tables, "assigned", {})
        if recorded:
            assigned = {ci: recorded[key] for ci, t in enumerate(page_objs) if t.location.bboxes
                        for key in [_caption_key(page_no, t.location.bboxes[0])] if key in recorded}
        else:                                     # 直接传入普通字典（测试）时现场配对
            assigned = assign_tables(boxes, raw_tables, document_votes)
        page = pdf[page_no - 1] if pdf is not None else None
        for ci, ti in assigned.items():
            chars = None
            if page is not None:
                if page_no not in chars_cache:
                    chars_cache[page_no] = read_page_chars(page)
                chars = chars_cache[page_no]
            _fill_table_rows(page_objs[ci], raw_tables[ti], page, chars)


class _StackedTable:
    """上下紧挨的几块检测结果合成的一张表（PyMuPDF 常在粗分隔线处把一张表切成几块）。
    提供 fill_tables 用到的 bbox、extract()、rows。"""

    def __init__(self, parts: list):
        self.parts = parts
        self.bbox = tuple(union_bboxes([tuple(p.bbox) for p in parts]))
        self.rows = [row for p in parts for row in p.rows]
        self.row_count = sum(p.row_count for p in parts)
        self.col_count = max(p.col_count for p in parts)

    def extract(self) -> list:
        return [row for p in self.parts for row in p.extract()]


def _merge_stacked(tables: list, lines: Optional[list[Line]] = None) -> list:
    """把上下间距 10 pt 以内、左右范围基本重合（重叠部分占较窄一块宽度的 80% 以上）的检测结果合并。

    部分无竖线表格会在分组标题行（“Gender”“Age”“Academic year” 这类没被识别成表格行的短标签）
    处断成几块：左右边界几乎完全对齐、间隙不超过 35 pt，且间隙里只有短标签行（没有正文/表注）时也合并。
    """
    def can_merge(last, t) -> bool:
        if t.bbox[1] < last.bbox[3] - 0.5:
            return False
        narrower = min(last.bbox[2] - last.bbox[0], t.bbox[2] - t.bbox[0])
        if narrower <= 0 or horizontal_overlap(last.bbox, t.bbox) < 0.8 * narrower:
            return False
        gap = t.bbox[1] - last.bbox[3]
        if gap <= 10:
            return True
        if gap > 35 or abs(last.bbox[0] - t.bbox[0]) > 3 or abs(last.bbox[2] - t.bbox[2]) > 3:
            return False
        if lines is None:
            return False
        for ln in lines:
            cy = (ln.bbox[1] + ln.bbox[3]) / 2
            if not (last.bbox[3] - 1 <= cy <= t.bbox[1] + 1):
                continue
            if horizontal_overlap(ln.bbox, t.bbox) <= 0:
                continue
            text = ln.text.strip()
            if (not text or match_caption(text) or looks_like_prose(text)
                    or len(text) > 60 or len(text.split()) > 8 or re.search(r"[.!?。！？]$", text)):
                return False
        return True

    tables = sorted(tables, key=lambda t: (t.bbox[1], t.bbox[0]))
    groups: list[list] = []
    for t in tables:
        for group in groups:
            if can_merge(group[-1], t):
                group.append(t)
                break
        else:
            groups.append([t])
    return [g[0] if len(g) == 1 else _StackedTable(g) for g in groups]


def caption_side_votes(caption_boxes: list[Optional[BBox]], raw_tables: list) -> tuple[int, int]:
    """（表格在表注下方的票数, 在上方的票数）：间距 30 pt 内只有一侧有表的表注各投一票。"""
    below_votes = above_votes = 0
    for box in caption_boxes:
        below = above = None
        for raw in raw_tables:
            if box is None or horizontal_overlap(raw.bbox, box) <= 0:
                continue
            gb, ga = raw.bbox[1] - box[3], box[1] - raw.bbox[3]
            if gb >= -5 and (below is None or gb < below):
                below = gb
            if ga >= -5 and (above is None or ga < above):
                above = ga
        below_votes += below is not None and below < 30 and (above is None or above > 30)
        above_votes += above is not None and above < 30 and (below is None or below > 30)
    return below_votes, above_votes


def _rule_side_votes(caption_boxes: list[Optional[BBox]], rules: list) -> tuple[int, int]:
    """表注正上方 15 pt 内紧贴一条横线（三线表底线）而正下方没有：表格在上方，反之在下方。
    表格本身没检测出来时也能判断表注在哪一侧。"""
    below_votes = above_votes = 0
    for box in caption_boxes:
        if box is None:
            continue
        near = [r for r in rules if min(r[2], box[2]) - max(r[1], box[0]) > 0]
        up = any(0 <= box[1] - r[0] < 15 for r in near)
        down = any(0 <= r[0] - box[3] < 15 for r in near)
        below_votes += down and not up
        above_votes += up and not down
    return below_votes, above_votes


def assign_tables(caption_boxes: list[Optional[BBox]], raw_tables: list,
                  document_votes: tuple[int, int] = (0, 0)) -> dict[int, int]:
    """一页上的表注与表格配对（表注序号 → 表格序号），每张表、每个表注只用一次。

    候选组合：表格在表注下方时间距 < 200 pt，在上方时 < 60 pt；在其中选“配上的表注最多、总间距最小”的一组。
    不能“每个表注各自优先找下方的表”：表注在表格下方的排版（IEEE、CVPR 常见）里，
    前一个表注会抢走后一个表注上方的表。本页多数表注的表格在哪一侧（间距 30 pt 内只有一侧有表），
    另一侧的组合间距加 20 pt，用来区分夹在两个表注中间的表；本页打平时按全文多数（document_votes）。
    """
    votes_below, votes_above = caption_side_votes(caption_boxes, raw_tables)
    if votes_below == votes_above:                 # 本页打平：看全文多数
        votes_below, votes_above = document_votes
    prefer_above = votes_above > votes_below
    cost: dict[tuple[int, int], float] = {}
    for ci, box in enumerate(caption_boxes):
        if box is None:
            continue
        for ti, raw in enumerate(raw_tables):
            if horizontal_overlap(raw.bbox, box) <= 0:
                continue
            gap_below = raw.bbox[1] - box[3]          # 表注在表格上方
            gap_above = box[1] - raw.bbox[3]          # 表注在表格下方
            options = []
            if -5 <= gap_below < 200:
                options.append(max(gap_below, 0) + (20 if prefer_above else 0))
            if -5 <= gap_above < 60:
                options.append(max(gap_above, 0) + (0 if prefer_above else 20))
            if options:
                cost[(ci, ti)] = min(options)
    return _best_matching(len(caption_boxes), len(raw_tables), cost)


def _best_matching(n_captions: int, n_tables: int, cost: dict[tuple[int, int], float]) -> dict[int, int]:
    """配上表的表注尽量多，其次总间距最小（每张表、每个表注只用一次）。

    不能按间距从小到大贪心：表 4 的表体离下一个表注（表 5）更近时，贪心会让表 5 抢走它、表 4 落空。
    每页表格很少，按表格集合做动态规划求精确解；表格超过 12 张时退回贪心。
    """
    if n_tables > 12:
        out: dict[int, int] = {}
        for (ci, ti), _ in sorted(cost.items(), key=lambda kv: kv[1]):
            if ci not in out and ti not in out.values():
                out[ci] = ti
        return out
    # best[mask] = (配对数, -总间距, 配对列表)：处理到第 i 个表注时，已用表格集合为 mask 的最优解
    best: dict[int, tuple[int, float, tuple]] = {0: (0, 0.0, ())}
    for ci in range(n_captions):
        nxt = dict(best)                               # 这个表注不配表
        for mask, (count, neg, pairs) in best.items():
            for ti in range(n_tables):
                if (ci, ti) not in cost or mask >> ti & 1:
                    continue
                cand = (count + 1, neg - cost[(ci, ti)], pairs + ((ci, ti),))
                key = mask | 1 << ti
                if key not in nxt or cand[:2] > nxt[key][:2]:
                    nxt[key] = cand
        best = nxt
    winner = max(best.values(), key=lambda v: v[:2])
    return dict(winner[2])


def fill_empty_tables_with_layout(pdf: pymupdf.Document, tables: list[Table]) -> None:
    """对仍然没有内容的表，用 PyMuPDF 默认的版面模型按表注位置再检测一次。

    传统线条/文字对齐检测接不住的表格（VGG 的宽表、SAM 的附录表等），版面模型往往能找到；
    这里只补空表，不修改已经解析出的表格，也不把模型结果用于其他判断。
    """
    cache: dict[tuple[int, int, int], list] = {}
    chars_cache: dict[int, list[PageChar]] = {}
    used: dict[int, list[BBox]] = {}
    for table in tables:
        if table.rows:
            continue
        page_no = table.page or table.location.page
        if not page_no or not table.location.bboxes:
            continue
        if table.caption and has_cjk(table.caption):
            continue              # 中文表格用规则检测；版面模型对中文表格既慢又不稳定
        page = pdf[page_no - 1]
        try:
            if len(page.get_drawings()) > DENSE_DRAWINGS:
                continue          # 密集页跑版面模型极慢（round4 的性能问题），保持传统检测结果
        except Exception:
            pass
        cap = union_bboxes(table.location.bboxes)
        # 只在表注上下 360 pt 的横带内跑版面模型：整页跑会慢很多，表不会离表注那么远
        y0 = max(0, int(cap[1] - 360))
        y1 = min(int(page.rect.height), int(cap[3] + 360))
        key = (page_no, y0, y1)
        if key not in cache:
            try:
                clip = pymupdf.Rect(36, y0, page.rect.width - 36, y1)
                cache[key] = [t for t in page.find_tables(clip=clip).tables
                              if _has_content(t) and t.col_count >= 2]
            except Exception:
                cache[key] = []
        candidates = []
        for raw in cache[key]:
            if any(_inside(raw.bbox, box) for box in used.get(page_no, [])):
                continue
            if horizontal_overlap(raw.bbox, cap) <= 0:
                continue
            # 表体在表注下方或上方，取纵向距离最近的一张
            if raw.bbox[1] >= cap[1]:
                dy = max(0.0, raw.bbox[1] - cap[3])
            else:
                dy = max(0.0, cap[1] - raw.bbox[3])
            if dy > 360:
                continue
            area = (raw.bbox[2] - raw.bbox[0]) * (raw.bbox[3] - raw.bbox[1])
            candidates.append((dy, -area, raw))
        if not candidates:
            continue
        raw = min(candidates, key=lambda item: item[:2])[2]
        if page_no not in chars_cache:
            chars_cache[page_no] = read_page_chars(page)
        _fill_table_rows(table, raw, page, chars_cache[page_no])
        if table.rows:
            used.setdefault(page_no, []).append(raw.bbox)


def _fill_table_rows(table: Table, raw, page: Optional[pymupdf.Page] = None,
                     chars: Optional[list[PageChar]] = None) -> None:
    """把 PyMuPDF 的表格结果转成 rows；三线表常把多行数据合并进一个单元格，需要按换行拆开。

    传入 page 时先尝试重建表格结构（table_structure.rebuild_table_grid）；
    重建条件不满足（普通表格）时仍用 extract() 的原结果。
    """
    grid = rebuild_table_grid(raw, page, chars) if page is not None else None
    if grid is not None:
        rows, all_boxes = grid.rows, grid.cell_bboxes
    else:
        rows = raw.extract()
        all_boxes = [list(getattr(row, "cells", [])) for row in getattr(raw, "rows", [])]
        all_boxes += [[] for _ in range(len(rows) - len(all_boxes))]
    out_rows: list[list[str]] = []
    out_boxes: list[list[Optional[BBox]]] = []
    for i, row in enumerate(rows):
        cells = [str(cell) if cell is not None else "" for cell in row]
        if not any(cell.strip() for cell in cells):
            continue
        cell_boxes = list(all_boxes[i]) if i < len(all_boxes) else []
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
