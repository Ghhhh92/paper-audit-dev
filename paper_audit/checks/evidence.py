"""原文证据复核：断言“不存在 / 未被提及”的结论，报告之前回到全文文字里再查一遍。

为什么需要：
    编号检查依赖解析出的图、表、公式、参考文献。解析器漏掉一个对象的方式有很多（图注没认出、
    公式编号没认出、参考文献表被截断、正文行被误标成图注……），按版式逐一修补永远修不完；
    而漏掉一个对象，就会派生出“图 4 不存在”这类确认问题——那是解析的问题，不是论文的问题。

做法：
    复核不使用解析出的对象，只看全文的文字行（doc.lines()，不论被标成什么类别），
    用与解析规则无关的简单模式查找反证：
    - “图 4 不存在”     → 原文有没有以 “Figure 4:”“Fig. 4.”“图4 …” 开头的行（图注）；
    - “公式 (6) 不存在” → 原文有没有以 “(6)” 结尾、像公式的行；
    - “文献 [12] 不存在” → 参考文献标题之后有没有以 “[12]”“12.” 开头的行；
    - “图 2 未被提及”   → 除图 2 自己的图注外，原文有没有 “Figure 2”“图2” 字样。
    找到反证时，确认问题改为“无法评估”并写明原文出处，“未被提及”不再报告。
    只会降级，不会把任何结论升级。

这些函数返回找到的那一行（Line），找不到返回 None。
"""

from __future__ import annotations

import re
from typing import Optional

from ..models import Line, Location, PaperDoc
from ..parser.regions import match_caption
from ..parser.text import canonical_label

FIGURE_PREFIX = r"(?:Fig(?:ure)?s?\.?|FIG(?:URE)?S?\.?|图)"
TABLE_PREFIX = r"(?:Tab(?:le)?s?\.?|TABLE|表)"
PREFIXES = {"figure": FIGURE_PREFIX, "table": TABLE_PREFIX}

ROMAN = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X",
         "XI", "XII", "XIII", "XIV", "XV", "XVI", "XVII", "XVIII", "XIX", "XX"]

# 中文图注编号后不会紧跟这些字（“图4中”“图4所示”“图4为”“图6(a)—图6(d)所示”是正文）
CN_BODY_AFTER = "中所为是给展表显可的和与及、，,即示对比见直("
REFERENCES_HEADING_RE = re.compile(r"^\s*(?:\d+\.?\s*)?(?:references?|bibliography|参\s*考\s*文\s*献)\s*$", re.I)
# “见式 (6)”“Eqs. (5) and (6)”“equations (5), (6)”：编号前是提及用语或另一个编号，是提及而不是公式本身。
# 单独的逗号不算：公式行本身常以 “…R′(r, t), (6)” 结尾。
EQUATION_MENTION_BEFORE = re.compile(
    r"(?:(?:式|公式|Eqs?\.|Equations?|equations?|and|or|to|和|与|及|至|到)\s*"
    # 括号里必须含数字才是公式编号列表；公式行里的 “(z), (29)” 括号是变量，不是提及
    r"|[(（]\s*(?=[\dA-Za-z.\-–]*\d)[\dA-Za-z.\-–]{1,8}\s*[)）]\s*[,，、]\s*)$")
MATH_CHARS = re.compile(r"[=+−×·∑∏∫√≤≥<>^_∂∇∈αβγδεζηθλμνξπρστφχψωΩΣΔΘΛΦΨ]")


def label_pattern(label: str, roman: bool = False) -> str:
    """编号的正则：“2-1” 也匹配 “2.1”“2–1”；roman=True 时整数编号也匹配罗马数字（Table IV）。"""
    canon = canonical_label(label)
    if "-" in canon:
        head, tail = canon.split("-", 1)
        core = rf"{re.escape(head)}\s*[.\-–—]\s*{re.escape(tail)}"
    else:
        core = re.escape(canon)
        if roman and canon.isdigit() and 0 < int(canon) < len(ROMAN):
            core = rf"(?:{core}|{ROMAN[int(canon)]})"
    return rf"{core}(?![\dA-Za-z]|[.\-–—]\d)"


def is_caption_text(text: str, kind: str, label: str) -> bool:
    """这行文字是不是这个图、表的图注、表注开头：“Figure 4: …”“Fig. 4. …”“TABLE IV …”“图4 …”“表 9 …”。"""
    text = text.strip()
    hit = match_caption(text)
    if hit and hit[0] == kind and canonical_label(hit[1]) == canonical_label(label):
        return True
    number = label_pattern(label, roman=kind == "table")
    if text.startswith(("图", "表")):
        # 与解析器共用同一套图注判定；否则“表8六县驿铺地名…”会被解析器漏掉、
        # 这里也找不到反证，最后错报成确认问题。罗马数字等 match_caption 不支持的写法再走旧规则。
        hit = match_caption(text)
        if hit and hit[0] == kind and canonical_label(hit[1]) == canonical_label(label):
            return True
        head = "图" if kind == "figure" else "表"
        return bool(re.match(rf"^{head}\s*{number}\s*(?:[:：.]|\s+(?![{CN_BODY_AFTER}])\S|$)", text)) \
            and not re.match(rf"^{head}\s*{number}\s*[{CN_BODY_AFTER}]", text)
    return bool(re.match(rf"^{PREFIXES[kind]}\s*{number}\s*(?:[.:：|](?!\d)|\s+[A-Z“\"(]|$)", text))


def caption_line(doc: PaperDoc, kind: str, label: str) -> Optional[Line]:
    """原文中这个图、表的图注、表注行。"""
    return next((ln for ln in doc.lines() if is_caption_text(ln.text, kind, label)), None)


def mention_line(doc: PaperDoc, kind: str, label: str, own: Optional[Location] = None) -> Optional[Line]:
    """图注、表注本身以外，提到这个图、表的行（“Figure 2 decomposes …”“图8直观地展示了……”）。"""
    pattern = re.compile(rf"{PREFIXES[kind]}\s*{label_pattern(label, roman=kind == 'table')}")
    for ln in doc.lines():
        if own is not None and ln.page == own.page and any(_overlaps(ln.bbox, box) for box in own.bboxes):
            continue          # 这个图、表自己的图注
        if pattern.search(ln.text) and not is_caption_text(ln.text, kind, label):
            return ln
    return None


def equation_line(doc: PaperDoc, label: str) -> Optional[Line]:
    """带公式编号 “(6)”“（2-1）” 的行，且像公式本身（含数学符号，或编号前的内容很短）。

    编号不一定在行末：算法表、多栏排版会把 “(16)” 夹在公式中间（“… , (16)X = …”）。
    """
    number = re.compile(rf"[(（]\s*{label_pattern(label)}\s*[)）]")
    for ln in doc.lines():
        if ln.kind in ("references", "back"):
            continue
        text = ln.text.strip()
        m = number.search(text)
        if not m:
            continue
        before, after = text[:m.start()], text[m.end():]
        if EQUATION_MENTION_BEFORE.search(before):
            continue          # “见式 (6)”“Eqs. (5) and (6)”：是提及，不是公式本身
        if not after.strip():
            if MATH_CHARS.search(before) or len(before.strip()) <= 40:
                return ln
        elif MATH_CHARS.search(before) or MATH_CHARS.search(after):
            return ln
    return None


def reference_entry_line(doc: PaperDoc, label: str) -> Optional[Line]:
    """参考文献标题之后、以 “[12]”“12.” 开头的行。"""
    lines = doc.lines()
    start = next((i for i, ln in enumerate(lines)
                  if ln.kind == "references" or REFERENCES_HEADING_RE.match(ln.text)), None)
    if start is None:
        return None
    entry = re.compile(rf"^\s*(?:\[\s*{re.escape(label)}\s*\]|{re.escape(label)}\.\s+\S)")
    return next((ln for ln in lines[start:] if entry.match(ln.text)), None)


def subfigure_line(doc: PaperDoc, page: int, letter: str) -> Optional[Line]:
    """图所在页上带子图标签 “(f)” 的行（图内文字、图注续行等）。图注里没有列出、只标在子图下方的子图很常见。"""
    tag = re.compile(rf"(?:^|[\s,，;；])[(（]\s*{re.escape(letter)}\s*[)）]")
    for ln in doc.lines():
        if ln.page == page and ln.kind not in ("references", "back") and tag.search(ln.text):
            return ln
    return None


def is_scanned(doc: PaperDoc) -> bool:
    """多数页面是扫描图像（文字层由 OCR 生成）。OCR 常漏掉图注、公式编号，“找不到”不能当作确定的证据。"""
    return bool(doc.pages) and sum(p.scanned for p in doc.pages) * 2 > len(doc.pages)


SCANNED_NOTE = "本文件是扫描件，文字由 OCR 识别，可能有缺字、错字或漏行，请对照原文确认。"


def quote(ln: Line, limit: int = 40) -> str:
    text = ln.text.strip()
    return text if len(text) <= limit else text[:limit] + "…"


def _overlaps(a, b) -> bool:
    return min(a[2], b[2]) - max(a[0], b[0]) > 0 and min(a[3], b[3]) - max(a[1], b[1]) > 0
