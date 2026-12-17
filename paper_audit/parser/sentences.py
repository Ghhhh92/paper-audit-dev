"""句子与文献引用：把摘要和正文切成句子，记录每句的原文位置，并找出 [n] 形式的文献引用。"""

from __future__ import annotations

import re

from ..models import Citation, Line, Sentence
from .regions import ABSTRACT_RE
from .text import TextStream, expand_citation, looks_like_prose, split_sentences

# 正文中的顺序编码引用：[1]、[1, 3]、[2–5]、[1-3,5]，以及带定位说明的 [22, Section 5.1]、
# [23, Proposition 1.6.2]、[21, Section 4, Table 2]（全角括号在规范化时已转为半角）
CITATION_RE = re.compile(
    r"\[(\d{1,3}(?:\s*[,，;；–—~～-]\s*\d{1,3})*)"
    r"(?:\s*[,;]\s*(?:Sections?|Secs?\.?|Sect\.?|Chapters?|Ch\.?|Propositions?|Prop\.?|Theorems?|Thm\.?|"
    r"Lemmas?|Corollary|Cor\.?|Definitions?|Def\.?|Remarks?|Examples?|Appendix|App\.?|Tables?|Tab\.?|"
    r"Figures?|Figs?\.?|Equations?|Eqs?\.?|Parts?|Volumes?|Vol\.?|pp?\.?|§)\s*[^\[\]]{0,80})?\]",
    re.I,
)


def build_sentences(lines: list[Line]) -> tuple[list[Sentence], list[Citation]]:
    """切句子、找引用。

    引用不只出现在正文句子里：表格中的方法名后（“ByteNet [18]”）、项目列表（“PIQA [4], SIQA [22]”）、
    图表注中也常有引用。这些行不构成句子，但其中的引用同样要收集（sentence_id 为空），
    否则这些文献会被误报为“从未被引用”。
    """
    sentences: list[Sentence] = []
    citations: list[Citation] = []
    in_groups: set[int] = set()
    for group in prose_groups(lines):
        in_groups.update(id(ln) for ln in group)
        stream = TextStream.from_lines(group)
        offset = 0
        if group[0].kind == "abstract":                       # 去掉开头的 “摘要”“Abstract:” 标签
            m = ABSTRACT_RE.match(stream.text)
            offset = m.end() if m else 0
        for a, b in split_sentences(stream.text[offset:]):
            a, b = a + offset, b + offset
            sid = f"s-{len(sentences) + 1}"
            first = group[0]
            sentences.append(Sentence(id=sid, text=stream.text[a:b], kind=first.kind, section=first.section,
                                      location=stream.locate(a, b)))
            for m in CITATION_RE.finditer(stream.text, a, b):
                labels = [] if _latex_option(stream.text, m.start()) else _citation_labels(m.group(1))
                if labels:
                    citations.append(Citation(raw=m.group(0), labels=labels, sentence_id=sid,
                                              location=stream.locate(m.start(), m.end())))
    # 不在句子里的行：按文本块拼起来再找（引用可能在块内折行）
    blocks: dict[int, list[Line]] = {}
    for ln in lines:
        if ln.kind in ("abstract", "body", "caption", "table", "heading", "footnote") and id(ln) not in in_groups:
            blocks.setdefault(ln.block, []).append(ln)
    for block_lines in blocks.values():
        stream = TextStream.from_lines(block_lines)
        for m in CITATION_RE.finditer(stream.text):
            labels = [] if _latex_option(stream.text, m.start()) else _citation_labels(m.group(1))
            if labels:
                citations.append(Citation(raw=m.group(0), labels=labels, sentence_id="",
                                          location=stream.locate(m.start(), m.end())))
    return sentences, citations


def drop_numeric_intervals(citations: list[Citation], refs: list) -> list[Citation]:
    """去掉数值区间：“shorter side randomly sampled in [256, 480]”“scale jittering [256; 512]”。
    只有两个编号、用逗号或分号隔开、都超出参考文献表的编号，而且第一个远大于（1.5 倍以上）最大编号时才去掉。
    单个超出范围的编号仍保留——那正是“引用了不存在的文献”。"""
    numbered = [int(r.label) for r in refs if getattr(r, "numbered", False) and str(r.label).isdigit()]
    top = max(numbered) if numbered else len(refs)
    if top <= 0:
        return citations

    def interval(c: Citation) -> bool:
        if len(c.labels) != 2 or not re.fullmatch(r"\[\s*\d+\s*[,，;；]\s*\d+\s*\]", c.raw):
            return False
        a, b = (int(x) for x in c.labels)
        return a > top and b > top and a > 1.5 * top
    return [c for c in citations if not interval(c)]


def _citation_labels(inner: str) -> list[str]:
    """引用中的文献编号；“[0, 1]”“[0.5, 1]” 这类区间不是引用，编号 0 一律不算。"""
    labels = expand_citation(inner)
    if not labels or any(label == "0" for label in labels) or len(labels) > 60:
        return []
    return labels


def prose_groups(lines: list[Line]) -> list[list[Line]]:
    """把同一章节中连续的正文块拼在一起（句子可能跨栏、跨页）；表格行、公式等非正文块不参与。"""
    groups: list[list[Line]] = []
    current: list[Line] = []
    blocks: dict[int, list[Line]] = {}
    for ln in lines:
        if ln.kind in ("abstract", "body"):
            blocks.setdefault(ln.block, []).append(ln)
    for block_lines in blocks.values():
        text = " ".join(ln.text for ln in block_lines)
        if current and _continues(current, block_lines, text):
            current.extend(block_lines)          # 被分到下一块的句子尾巴，如摘要末行 “5.5%。”
            continue
        if not looks_like_prose(text):
            if current:
                groups.append(current)
            current = []
            continue
        if current and (current[-1].section != block_lines[0].section or current[-1].kind != block_lines[0].kind):
            groups.append(current)
            current = []
        current.extend(block_lines)
    if current:
        groups.append(current)
    return groups


SENTENCE_END = tuple("。．.!?！？")


def _continues(current: list[Line], block_lines: list[Line], text: str) -> bool:
    """单独一行、以句末标点结尾的短块，接在没有结束的句子后面。"""
    last = current[-1]
    return (len(block_lines) == 1 and text.rstrip().endswith(SENTENCE_END)
            and not last.text.rstrip().endswith(SENTENCE_END)
            and last.section == block_lines[0].section and last.kind == block_lines[0].kind)


def _latex_option(text: str, pos: int) -> bool:
    """模板说明中印出的 LaTeX 命令 “\\cite[42]{knuth86a}”：方括号是命令的可选参数（页码），不是引用。"""
    return re.search(r"\\[A-Za-z]+\*?$", text[max(0, pos - 30):pos]) is not None
