"""文字层面的工具：字符规范化、中文判断、正文判断、句子切分、行拼接与原文定位。"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..models import BBox, Line, Location

# ---------------------------------------------------------------------------
# 字符规范化
# ---------------------------------------------------------------------------

# 各种“看起来像连字符”的字符统一成 “-”。很多 PDF（尤其 xelatex、部分 Word 字体）
# 把普通连字符输出为 U+2011（不换行连字符），不处理的话 “[1‑2]”“770‑778” 都无法识别。
_HYPHENS = "\u2010\u2011\u2012\u2043\ufe63\uff0d"
_TRANSLATE = {ord(ch): "-" for ch in _HYPHENS}
# 全角的英文字母、数字和 [ ] % = + / < > 等符号改成半角；中文标点（，（）：；！？）保持原样，
# 各条规则都同时接受全角和半角写法。全角句点 “．” 有的期刊用作句号，只在数字之间改成小数点
_KEEP_FULLWIDTH = set("，（）：；！？．")
_TRANSLATE.update({code: chr(code - 0xFEE0) for code in range(0xFF01, 0xFF5F)
                   if chr(code) not in _KEEP_FULLWIDTH and code != 0xFF0D})
_TRANSLATE.update({0x00A0: " ", 0x3000: " ", 0x00AD: ""})                          # 不换行空格、全角空格、软连字符
# 零宽字符：有的 PDF（如 Word 导出的超链接）把 DOI 的每个字符之间插入 U+200B，
# 不去掉的话 DOI 无法被识别，文献核验会直接跳过这条 DOI
_TRANSLATE.update({0x200B: "", 0x200C: "", 0x200D: "", 0x2060: "", 0xFEFF: ""})
_TRANSLATE.update({0xFB00: "ff", 0xFB01: "fi", 0xFB02: "fl", 0xFB03: "ffi", 0xFB04: "ffl"})   # 连字


def normalize_text(text: str) -> str:
    """统一连字符、全角字母数字和符号、空白；数字之间的全角句点 “．” 改为小数点。"""
    text = text.translate(_TRANSLATE)
    text = re.sub(r"(?<=\d)．(?=\d)", ".", text)
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------------------
# 中文
# ---------------------------------------------------------------------------

CJK_CHARS = "\u3400-\u4dbf\u4e00-\u9fff"
CJK_PUNCT = "，。；：、！？（）《》“”‘’【】—…"
CJK_RE = re.compile(f"[{CJK_CHARS}]")
_CJK_SENTENCE_PUNCT_RE = re.compile("[，。；：！？、]")


# 中文与数字、英文之间的空格（排版软件或作者加的）：“120 名”“专家45 人”“在 CellBench 上”。
# 去掉后中文数值规则不必到处考虑可选空格；原文位置仍按行内字符插值，影响可以忽略。
_CJK_ASCII_SPACE_RE = re.compile(
    rf"(?<=[{CJK_CHARS}{CJK_PUNCT}])[ \t]+(?=[0-9A-Za-z%(\[])|(?<=[0-9A-Za-z%)\]])[ \t]+(?=[{CJK_CHARS}{CJK_PUNCT}])")


_LEADING_NUMBER_RE = re.compile(r"^\s*\d+(?:\.\d+)*\s+")


def tighten_cjk_spaces(text: str) -> str:
    """去掉中文与数字、英文之间的空格；行首的章节号后的空格保留（“1.1 数据”）。"""
    m = _LEADING_NUMBER_RE.match(text)
    head, rest = (m.group(0), text[m.end():]) if m else ("", text)
    return head + _CJK_ASCII_SPACE_RE.sub("", rest)


def is_cjk(ch: str) -> bool:
    return bool(ch) and (bool(CJK_RE.match(ch)) or ch in CJK_PUNCT)


def has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text or ""))


# ---------------------------------------------------------------------------
# 正文判断：表格行、公式行、图中文字不是正文
# ---------------------------------------------------------------------------

MATH_WORDS = {"exp", "log", "sin", "cos", "tan", "max", "min", "arg", "softmax", "sup", "inf", "lim", "det"}


def looks_like_prose(text: str) -> bool:
    """英文/拉丁/西里尔文等有大小写的语言：至少两个小写单词（排除 exp、log 等函数名）。
    中文：含中文句内标点（，。；：！？、），或有连续 12 个以上汉字。
    中文表格行（如 “训练 70 50”）没有标点、词很短，因此不算正文。
    """
    words = [w for w in re.findall(r"\b[^\W\d_]+\b", text)
             if len(w) >= 3 and w.islower() and w not in MATH_WORDS]
    if len(words) >= 2:
        return True
    if len(CJK_RE.findall(text)) >= 4 and _CJK_SENTENCE_PUNCT_RE.search(text):
        return True
    return bool(re.search(f"[{CJK_CHARS}]{{12,}}", text))


# ---------------------------------------------------------------------------
# 句子切分
# ---------------------------------------------------------------------------

# 句号后面不断句的缩写
ABBREVIATIONS = {"fig", "figs", "eq", "eqs", "al", "e.g", "i.e", "vs", "no", "tab", "sec", "ref", "refs", "cf",
                 "proc", "vol", "pp", "approx", "resp"}

_SENTENCE_END_RE = re.compile(r"[.!?](?=\s+(?:[A-ZА-ЯЁÀ-ÖØ-Þ0-9\[(“\"]))|[。！？．]")


def split_sentences(text: str) -> list[tuple[int, int]]:
    """返回各句的字符区间。英文按句号断句（跳过缩写和人名首字母），中文按。！？．断句。"""
    out, start = [], 0
    for m in _SENTENCE_END_RE.finditer(text):
        end = m.end()
        if m.group(0) == ".":
            token = re.search(r"(\S+)$", text[start:m.start()])
            word = token.group(1).lower().strip("(") if token else ""
            if word in ABBREVIATIONS or re.fullmatch(r"[a-z]", word):
                continue
        _append_span(text, start, end, out)
        start = end
    _append_span(text, start, len(text), out)
    return out


def _append_span(text: str, start: int, end: int, out: list[tuple[int, int]]) -> None:
    piece = text[start:end]
    stripped = piece.strip()
    if stripped:
        a = start + piece.index(stripped)
        out.append((a, a + len(stripped)))


# ---------------------------------------------------------------------------
# 行拼接与原文定位
# ---------------------------------------------------------------------------

def join_texts(left: str, right: str) -> str:
    """把两行（或同一行的两段）文字接起来：处理行末连字符、中文之间不加空格、网址和 DOI 不断开。"""
    if not left:
        return right
    if not right:
        return left
    if left.endswith("-"):
        if right[:1].islower():
            return left[:-1] + right        # 行末断词：“learn-” + “ing”
        if right[:1].isdigit():
            return left + right             # 编号区间被折行：“[1-” + “2]”
    if left.endswith("/"):
        return left + right                 # 网址、DOI 折行：“10.1038/” + “nature14539”
    if is_cjk(left[-1]) or is_cjk(right[0]):
        return left + right                 # 中文折行处不加空格：“见图” + “1(a)”
    return left + " " + right


@dataclass
class TextStream:
    """把若干行拼成一段文字，并记住每个字符来自哪一行，用于把句子映射回原文位置。"""
    text: str
    spans: list[tuple[int, int, Line]]   # (起, 止, 行)

    @classmethod
    def from_lines(cls, lines: list[Line]) -> "TextStream":
        text, spans = "", []
        for ln in lines:
            joined = join_texts(text, ln.text)
            start = len(joined) - len(ln.text)
            if spans and start < spans[-1][1]:      # 删掉了上一行末尾的连字符，上一行的区间相应缩短
                s0, _, prev = spans[-1]
                spans[-1] = (s0, start, prev)
            text = joined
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


# ---------------------------------------------------------------------------
# 编号
# ---------------------------------------------------------------------------

_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}


def roman_to_int(text: str) -> int | None:
    """罗马数字（IEEE 期刊的表号 TABLE IV）转成整数；不是规范的罗马数字时返回 None。"""
    if not text or not re.fullmatch(r"[IVXLC]{1,7}", text):
        return None
    total = 0
    for ch, nxt in zip(text, text[1:] + " "):
        value = _ROMAN[ch]
        total += -value if nxt != " " and _ROMAN[nxt] > value else value
    return total if 0 < total < 200 else None


def canonical_label(label: str) -> str:
    """图表公式编号的比较形式：“2.1”“2-1”“2–1” 视为同一个编号；去掉空格；罗马数字 “IV” 与 “4” 视为同一个。"""
    label = re.sub(r"\s+", "", label or "")
    number = roman_to_int(label)
    if number is not None:
        return str(number)
    return re.sub(r"[.\-–—]", "-", label)


def expand_citation(body: str) -> list[str]:
    """“1, 3–5” → ["1", "3", "4", "5"]。区间写反或过大时只保留两端。"""
    labels: list[str] = []
    for part in re.split(r"[,，;；]", body):
        part = part.strip()
        m = re.fullmatch(r"(\d+)\s*[–—~～-]\s*(\d+)", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            labels += [str(i) for i in range(a, b + 1)] if 0 < b - a <= 50 else [m.group(1), m.group(2)]
        elif part.isdigit():
            labels.append(part)
    return labels
