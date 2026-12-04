"""区域：标出每一行属于哪个区域——题名作者区、摘要、章节标题、正文、图表注、参考文献；并找出题名。

支持的章节标题写法：
    英文：1 Introduction、2.1 Data、IV. RESULTS、Abstract、References
    中文：1 引言、0 引言、2.1 数据集、第1章 绪论、一、引言、（一）数据来源、摘要、参考文献、结束语
支持的图表注写法：
    Fig. 1. / Figure 2: / Table 3. / TABLE IV / Figure 2.1:
    图1 示例 / 图 1 示例 / 图2-1 示例 / 表3.1 结果 / 图1：示例
    中文正文中以 “图2给出了…” 开头的句子不是图注：编号后紧跟 “给出、展示、比较…” 等词时排除。
"""

from __future__ import annotations

import re
from typing import Optional

from ..models import Line
from .text import CJK_CHARS

# ---------------------------------------------------------------------------
# 章节标题
# ---------------------------------------------------------------------------

KNOWN_HEADINGS = (
    r"abstract|introduction|related work|background|preliminaries|methods?|methodology|materials and methods|"
    r"experiments?|experimental results|results?|discussion|conclusions?|acknowledge?ments?|references|"
    r"bibliography|appendix|"
    r"摘要|引言|前言|绪论|概述|相关工作|研究现状|方法|研究方法|材料与方法|资料与方法|对象与方法|实验|实验结果|"
    r"结果|讨论|结果与讨论|结论|结语|结束语|总结|展望|总结与展望|结论与展望|致谢|参考文献|附录"
)
KNOWN_HEADING_RE = re.compile(rf"^(?:{KNOWN_HEADINGS})$", re.I)
NUMBERED_HEADING_RE = re.compile(
    rf"^(?P<num>\d{{1,2}}(?:\.\d{{1,2}}){{0,3}})\.?\s*(?P<title>[A-Z{CJK_CHARS}].{{0,60}})$")
ROMAN_HEADING_RE = re.compile(r"^[IVX]{1,5}\.\s+[A-Z].{0,60}$")
CN_CHAPTER_RE = re.compile(r"^第\s*[0-9一二三四五六七八九十百]+\s*[章节篇部分]\s*\S.{0,40}$")
CN_ENUM_HEADING_RE = re.compile(r"^(?:[一二三四五六七八九十]+\s*[、.．]|[（(][一二三四五六七八九十]+[)）])\s*\S.{0,30}$")

# 目录、图表目录：标题行，以及带引导点和页码的条目（“第1章 绪论……1”）。条目里有章节名和图注，不能当标题、图注处理
TOC_HEADING_RE = re.compile(r"^(?:目录|图表目录|插图目录|表格目录|图目录|表目录|插图索引|表格索引|插图清单|附图目录|"
                            r"contents|tableofcontents|listoffigures|listoftables)$", re.I)
TOC_ENTRY_RE = re.compile(r"(?:\.{4,}|…{2,}|·{4,}|(?:\s?\.){4,})\s*(?:\d{1,4}|[ivxlcIVXLC]{1,7})?\s*$")
# 封面上字号最大的往往是 “本科毕业论文”“硕士学位论文”、校名，不是题名
COVER_WORDS_RE = re.compile(r"(?:毕业|学位|硕士|博士|本科|研究生)(?:论文|设计)|大学$|学院$|"
                            r"thesis|dissertation|university|college", re.I)

# 中文 “摘要” 后面常直接接正文（标签用黑体区分，没有冒号）
ABSTRACT_RE = re.compile(r"^(?:abstract(?=$|[\s:：.—-])|摘\s*要)\s*[:：.—-]?\s*", re.I)
KEYWORDS_RE = re.compile(r"^(?:关\s*键\s*[词字]|key\s*words?|index\s+terms)\s*[:：]?", re.I)
REFERENCES_RE = re.compile(r"^(?:\d+\.?\s*)?(?:references|bibliography|参考文献)$", re.I)
# 参考文献之后可能还有附录、致谢等，遇到这些标题就离开参考文献区
AFTER_REFERENCES_RE = re.compile(r"^(?:附录|致谢|作者简介|攻读|个人简历|appendix|acknowledg|supplementary)", re.I)

# ---------------------------------------------------------------------------
# 图表注
# ---------------------------------------------------------------------------

LABEL = r"S?\d+(?:[.\-]\d+)*"
EN_CAPTION_RE = re.compile(rf"^(?P<kind>Fig\.?|Figure|FIGURE|FIG\.?|Table|TABLE)\s*(?P<label>{LABEL}|[IVX]{{1,6}})\s*(?:[.:]|$)")
CN_CAPTION_RE = re.compile(rf"^(?P<kind>[图表])\s*(?P<label>{LABEL})(?:\s*[.:：、]\s*|\s+|(?=[{CJK_CHARS}])|$)(?P<rest>.*)$")
# 编号后面接这些词时，是正文句子（“图2给出了…”“表1比较了…”），不是图注
CN_SENTENCE_AFTER_LABEL_RE = re.compile(
    r"^(?:[(（][a-z][)）])?\s*(?:给出|展示|显示|表明|说明|列出|列举|比较|对比|描述|反映|呈现|为|是|中|和|与|及|所示|可见|可以|的|"
    r"则|将|对|在|分别|即|也|还|都|均|从|由|以|来|进行|包含|包括)")


def match_caption(text: str) -> Optional[tuple[str, str]]:
    """判断一行是否为图注或表注的开头，返回 ("figure" | "table", 编号)。"""
    m = EN_CAPTION_RE.match(text)
    if m:
        return ("table" if m.group("kind").lower().startswith("tab") else "figure"), m.group("label")
    m = CN_CAPTION_RE.match(text)
    if m and not CN_SENTENCE_AFTER_LABEL_RE.match(m.group("rest").strip()):
        return ("figure" if m.group("kind") == "图" else "table"), m.group("label")
    return None


# ---------------------------------------------------------------------------
# 标注区域
# ---------------------------------------------------------------------------

def compact(text: str) -> str:
    """去掉汉字之间的空格（“摘 要”“参 考 文 献”）。"""
    return re.sub(rf"(?<=[{CJK_CHARS}])\s+(?=[{CJK_CHARS}])", "", text.strip())


def is_heading(line: Line, body_size: float) -> bool:
    text = compact(line.text)
    if len(text) > 60 or text.endswith((".", "。", ",", "，", ";", "；", ":", "：")):
        return False
    styled = line.bold or line.size >= body_size + 0.8
    if KNOWN_HEADING_RE.match(text) or CN_CHAPTER_RE.match(text) or ROMAN_HEADING_RE.match(text):
        return True
    if CN_ENUM_HEADING_RE.match(text):
        return styled or len(text) <= 20
    m = NUMBERED_HEADING_RE.match(text)
    if not m or any(int(p) > 30 for p in m.group("num").split(".")):
        return False
    if styled:
        return True
    # 没有字体线索时更保守：标题短，且不含数值、标点（排除 “120 例患者…” 这类以数字开头的正文行）
    return len(text) <= 25 and not re.search(r"[，,。%=（(]|\d", m.group("title"))


def mark_regions(lines: list[Line], body_size: float) -> str:
    """标注每行的 kind 和 section，返回题名。"""
    region, section = "front", ""
    caption_block = keyword_block = -1
    seen_heading = False
    previous_block = -1
    toc_page = 0                              # 正在目录中时，记录目录所在的（最近一）页
    for ln in lines:
        text = ln.text.strip()
        flat = compact(text)
        first_in_block = ln.block != previous_block
        previous_block = ln.block

        if TOC_HEADING_RE.match(flat.lower()):
            toc_page = ln.page
            ln.kind, ln.section = "front", section
            continue
        if TOC_ENTRY_RE.search(text) or (toc_page and ln.page == toc_page):
            if TOC_ENTRY_RE.search(text):
                toc_page = toc_page and ln.page   # 目录跨页：新的一页仍是目录条目
            ln.kind, ln.section = "front", section
            continue
        toc_page = 0

        if ln.block == caption_block or (first_in_block and match_caption(text)):
            caption_block = ln.block          # 图注常跨多行，同一块的后续行也算图注
            ln.kind, ln.section = "caption", section
            continue
        if region == "references":
            if first_in_block and AFTER_REFERENCES_RE.match(flat) and is_heading(ln, body_size):
                region, section = "body", text
                ln.kind, ln.section = "heading", text
            else:
                ln.kind, ln.section = "references", section
            continue
        if REFERENCES_RE.match(flat):
            region, section = "references", text
            ln.kind, ln.section = "heading", text
            continue
        if ABSTRACT_RE.match(flat) and not seen_heading:
            region, section = "abstract", "Abstract"
            if len(ABSTRACT_RE.sub("", flat).strip(" .:：—-")) < 3:   # 单独一行的 “Abstract”“摘要” 标题
                ln.kind, ln.section = "heading", section
                continue
        elif ln.block == keyword_block or (region in ("front", "abstract") and KEYWORDS_RE.match(flat)):
            keyword_block = ln.block           # 关键词不算正文句子
            ln.kind, ln.section = "front", section
            continue
        elif first_in_block and is_heading(ln, body_size):
            region, section, seen_heading = "body", text, True
            ln.kind, ln.section = "heading", section
            continue
        ln.kind, ln.section = region, section
    return guess_title(lines)


def guess_title(lines: list[Line]) -> str:
    """第 1 页摘要之前字号最大的几行。"""
    front = [ln for ln in lines if ln.page == 1 and ln.kind == "front"]
    candidates = [ln for ln in front if not COVER_WORDS_RE.search(compact(ln.text)) and len(compact(ln.text)) >= 4]
    front = candidates or front
    if not front:
        return ""
    biggest = max(ln.size for ln in front)
    return " ".join(ln.text for ln in front if ln.size >= biggest - 0.5)
