"""句子与文献引用：把摘要和正文切成句子，记录每句的原文位置，并找出 [n] 形式的文献引用。"""

from __future__ import annotations

import re

from ..models import Citation, Line, Location, Sentence
from .references import author_surname
from .regions import ABSTRACT_RE
from .text import TextStream, expand_citation, looks_like_prose, split_sentences

# 正文中的顺序编码引用：[1]、[1, 3]、[2–5]、[1-3,5]，以及带定位说明的 [22, Section 5.1]、
# [23, Proposition 1.6.2]、[21, Section 4, Table 2]（全角括号在规范化时已转为半角）
CITATION_RE = re.compile(
    r"\[(\d{1,3}(?:\s*[,，;；–—~～-]\s*\d{1,3})*)"
    r"(?:\s*[,;]\s*(?:Sections?|Secs?\.?|Sect\.?|Chapters?|Ch\.?|Propositions?|Prop\.?|Theorems?|Thm\.?|"
    r"Lemmas?|Corollary|Cor\.?|Definitions?|Def\.?|Remarks?|Examples?|Appendix|App\.?|Tables?|Tab\.?|"
    r"Figures?|Figs?\.?|Equations?|Eqs?\.?|Parts?|Volumes?|Vol\.?|pp?\.?|§)\s*[^\[\]()]{0,80})?\]",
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
                labels = ([] if _latex_option(stream.text, m.start())
                          or _crystal_bracket(stream.text, m.start(), m.end())
                          or _math_or_interval_bracket(stream.text, m.start(), m.end())
                          else _citation_labels(m.group(1)))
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
        table_block = all(ln.kind == "table" for ln in block_lines)
        for m in CITATION_RE.finditer(stream.text):
            if table_block and _looks_like_range_only(m.group(0)):
                # 表格单元格里的“[14–25]”“[8–25]”是数值区间/四分位距，不是文献引用区间
                continue
            labels = ([] if _latex_option(stream.text, m.start())
                      or _crystal_bracket(stream.text, m.start(), m.end())
                      or _math_or_interval_bracket(stream.text, m.start(), m.end())
                      else _citation_labels(m.group(1)))
            if labels:
                citations.append(Citation(raw=m.group(0), labels=labels, sentence_id="",
                                          location=stream.locate(m.start(), m.end())))
    return sentences, citations


# 数值区间：整数或小数（含 “65,5 – 451,75” 这类逗号小数点 + 连接号写法）
_RANGE_INTERVAL_RE = re.compile(
    r"\[\s*(\d+(?:[.,]\d+)?)\s*[,，;；–—~～-]\s*(\d+(?:[.,]\d+)?)\s*\]")
_DECIMAL_RANGE_RE = re.compile(r"\[\s*\d+,\d+\s*[–—~～-]\s*\d+(?:,\d+)?\s*\]")


def _to_number(raw: str) -> float:
    try:
        return float(raw.replace(",", "."))
    except ValueError:
        return 0.0


def _math_or_interval_bracket(text: str, start: int, end: int) -> bool:
    """数学/统计写法里的方括号数字不是文献引用。

    典型误报：“let S = [5]”“shift functor [1]”“subsets of [4]”“the fenced count
    interval is [20, 44]”。只在方括号前文有明确数学/区间语义时排除，避免漏掉正常引用。
    """
    inner = text[start + 1:end - 1].strip()
    before = text[max(0, start - 90):start]
    near = text[max(0, start - 34):start]
    after = text[end:end + 30]
    if _DECIMAL_RANGE_RE.fullmatch(text[start:end]):
        return True
    # 逗号分隔/区间型数字集合前的区间、统计量词（要求紧邻方括号，避免句中出现“区间/范围”就误伤正常引用）
    if re.search(r"(?:interval|range|bounds?|CI|credible|IQR|quartiles?|percentiles?|"
                 r"值域|区间|范围|置信区间|四分位)\s*(?:is|are|was|were|of|为|是|[:：=])?\s*$",
                 near, re.I):
        return True
    if re.search(r"(?:lies?|fall|falls|contained|included|located)\s+(?:in|within)\s*$", near, re.I) \
            and re.fullmatch(r"\d+(?:\.\d+)?(?:\s*[,，;；–—~～-]\s*\d+(?:\.\d+)?)+", inner):
        return True
    # 单编号：等号右侧、集合/代数结构名词之后，或紧接在数学运算符之后
    if re.fullmatch(r"\d{1,3}", inner):
        if re.search(r"(?:=|＝|∈|\\in)\s*$", before):
            return True
        if re.search(r"(?:functor|shift|grading|degree|dimension|subsets?\s+of|set\s+of|"
                     r"cardinality|simplicial\s+complex[^.;]{0,50}\bof|complex\s+on|"
                     r"manifold|module|polynomial|operator|norm|metric|topology|category|"
                     r"cohomology|homology|group\s+of)\s*(?:the\s+)?$", before, re.I):
            return True
        if re.match(r"^\s*(?:direction|plane|axis|space|norm|is\s+the|denotes?|represents?)\b", after, re.I):
            return True
    return False


def _looks_like_range_only(raw: str) -> bool:
    return bool(re.fullmatch(r"\[\s*\d{1,3}\s*[–—~～-]\s*\d{1,3}\s*\]", raw))


def drop_numeric_intervals(citations: list[Citation], refs: list) -> list[Citation]:
    """去掉数值区间：“shorter side randomly sampled in [256, 480]”“scale jittering [256; 512]”
    以及表格中的范围值 “[64–95]”。

    只有两个编号、用逗号/分号/连接号隔开，且两个端点都超出参考文献表最大编号时才去掉。
    单个超出范围的编号仍保留——那正是“引用了不存在的文献”。"""
    numbered = [int(r.label) for r in refs if getattr(r, "numbered", False) and str(r.label).isdigit()]
    top = max(numbered) if numbered else len(refs)
    if top <= 0:
        return citations

    def interval(c: Citation) -> bool:
        raw = c.raw.strip()
        m = _RANGE_INTERVAL_RE.fullmatch(raw)
        if not m:
            return False
        a, b = _to_number(m.group(1)), _to_number(m.group(2))
        # “65,5 – 451,75”这类带小数/逗号小数点的数值区间一律不是引用；
        # “[5,7]”这种逗号列表可能是正常多篇引用，只有两端都超出参考文献最大编号时才判为数值集合。
        if re.search(r"[–—~～-]", raw) and ("." in raw or re.search(r"\d,\d", raw)):
            return True
        if "." in raw:
            return True
        return a > top and b > top
    return [c for c in citations if not interval(c)]


_AUTHOR_YEAR_TOKEN_RE = re.compile(r"\b((?:19|20)\d{2})[a-z]?\b")
# 姓氏和年份之间允许的连接词：et al.、and/& 第二作者、逗号/括号等
_AUTHOR_YEAR_TAIL_RE = re.compile(
    r"^(?:\s|[,，;；]|\(|（)*"
    r"(?:(?:et\s+al\.?|等)\s*)?"
    r"(?:(?:and|&|和)\s*(?:[A-Z][A-Za-z\u00c0-\u024f'’\-]+(?:\s+[A-Z][A-Za-z\u00c0-\u024f'’\-]+)?|[\u4e00-\u9fff]{1,4})\s*)?"
    r"(?:\s|[,，;；]|\(|（)*$"
)


def extract_author_year_citations(sentences: list[Sentence], references: list) -> list[Citation]:
    """为著者-出版年制参考文献提取正文引用，如 “(Smith et al., 2020)”“Smith and Lee (2019)”。

    仅处理整张参考文献表都不是顺序编码制的情况；按第一作者姓氏 + 年份匹配，
    定位沿用所在句子的位置。年份没写或姓氏解析不出的条目不强行匹配。
    """
    if not references or any(getattr(ref, "numbered", True) for ref in references):
        return []
    by_year: dict[str, list[tuple[str, str, re.Pattern]]] = {}
    for ref in references:
        if not ref.authors:
            continue
        surname = author_surname(ref.authors[0]).strip()
        year_match = re.search(r"(?:19|20)\d{2}", ref.year or "")
        if len(surname) < 2 or not year_match:
            continue
        year = year_match.group(0)
        if re.search(r"[\u4e00-\u9fff]", surname):
            pattern = re.compile(re.escape(surname), re.I)
        else:
            parts = [re.escape(part) for part in surname.split() if part]
            if not parts:
                continue
            pattern = re.compile(rf"(?<![A-Za-z\u00c0-\u024f])" + r"\s+".join(parts) + r"(?![A-Za-z\u00c0-\u024f])", re.I)
        by_year.setdefault(year, []).append((ref.label, surname, pattern))

    citations: list[Citation] = []
    seen: set[tuple[str, str, str]] = set()
    for sentence in sentences:
        text = sentence.text
        for year_match in _AUTHOR_YEAR_TOKEN_RE.finditer(text):
            candidates = by_year.get(year_match.group(1))
            if not candidates:
                continue
            window_start = max(0, year_match.start() - 90)
            before = text[window_start:year_match.start()]
            for label, _surname, pattern in candidates:
                for found in pattern.finditer(before):
                    gap = before[found.end():]
                    if not _AUTHOR_YEAR_TAIL_RE.fullmatch(gap):
                        continue
                    raw_start = window_start + found.start()
                    if raw_start > 0 and text[raw_start - 1] in "(（":
                        raw_start -= 1
                    raw_end = year_match.end()
                    if raw_end < len(text) and text[raw_end] in "))":
                        raw_end += 1
                    raw = text[raw_start:raw_end]
                    key = (sentence.id, raw, label)
                    if key in seen:
                        continue
                    seen.add(key)
                    citations.append(Citation(
                        raw=raw, labels=[label], sentence_id=sentence.id,
                        location=Location(page=sentence.location.page,
                                          bboxes=list(sentence.location.bboxes), quote=raw[:80]),
                    ))
                    break
    return citations


def _citation_labels(inner: str) -> list[str]:
    """引用中的文献编号；“[0, 1]”“[0.5, 1]” 这类区间不是引用，编号 0 一律不算。"""
    labels = expand_citation(inner)
    if not labels or any(label == "0" or (len(label) > 1 and label.startswith("0")) for label in labels) \
            or len(labels) > 60:
        return []
    return labels


# 材料/化学论文里的晶向、晶面指数：“along [001]”“the [110] direction”“(110) plane”
_CRYSTAL_BEFORE_RE = re.compile(
    r"(?:along|parallel\s+to|perpendicular\s+to|normal\s+to|direction|orientation|axis|axes|"
    r"crystal(?:line)?|facet|surface|plane|planes|zone(?:\s+axis)?|projected|oriented|polarized|"
    r"slip\s+(?:system|plane|direction)|magnetic\s+field|magnetization)\s*"
    r"(?:the\s+|of\s+|along\s+|in\s+|on\s+|to\s+|a\s+)?$", re.I)
_CRYSTAL_AFTER_RE = re.compile(
    r"^\s*(?:direction|directions|axis|axes|plane|planes|orientation|texture|facet|surface|"
    r"zone|projection|reflection|normal|parallel|perpendicular|family)\b", re.I)


def _crystal_bracket(text: str, start: int, end: int) -> bool:
    """三/四位数字方括号在材料学上下文里是晶向/晶面指数，不是文献引用。"""
    inner = text[start + 1:end - 1]
    if not re.fullmatch(r"\d{3,4}", inner):
        return False
    before = text[max(0, start - 80):start]
    after = text[end:end + 40]
    return bool(_CRYSTAL_BEFORE_RE.search(before) or _CRYSTAL_AFTER_RE.match(after))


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
