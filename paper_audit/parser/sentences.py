"""句子与文献引用：把摘要和正文切成句子，记录每句的原文位置，并找出 [n] 形式的文献引用。"""

from __future__ import annotations

import re

from ..models import Citation, Line, Sentence
from .regions import ABSTRACT_RE
from .text import TextStream, expand_citation, looks_like_prose, split_sentences

# 正文中的顺序编码引用：[1]、[1, 3]、[2–5]、[1-3,5]（全角括号在规范化时已转为半角）
CITATION_RE = re.compile(r"\[(\d{1,3}(?:\s*[,，;；–—~～-]\s*\d{1,3})*)\]")


def build_sentences(lines: list[Line]) -> tuple[list[Sentence], list[Citation]]:
    sentences: list[Sentence] = []
    citations: list[Citation] = []
    for group in prose_groups(lines):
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
                citations.append(Citation(raw=m.group(0), labels=expand_citation(m.group(1)), sentence_id=sid,
                                          location=stream.locate(m.start(), m.end())))
    return sentences, citations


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
