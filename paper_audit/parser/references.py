"""参考文献：切分条目，解析作者、题名、出处、年份、卷期页、DOI。

支持三类常见格式：
1. GB/T 7714（中文论文的标准格式），以文献类型标识 [J][C][M][D] 等为特征：
       [1] HE K, ZHANG X, REN S, et al. Deep residual learning for image recognition[C]//Proceedings of CVPR. 2016: 770-778.
       [5] 张三, 李四. 显微图像分类方法综述[J]. 计算机学报, 2022, 12(3): 45-67.
   注意：GB/T 中英文作者写作 “姓 名首字母”（HE K），姓在前，取姓氏要用 author_surname()。
2. 顺序编码的英文格式（IEEE 等）：[1] K. He, X. Zhang, … Deep residual learning … In CVPR, pages 770–778, 2016.
3. 著者-出版年格式（APA 等）：He, K., & Sun, J. (2016). Title. Venue, 1(2), 3–4.
4. PNAS 格式：Smith A., Gupta R., Title. J. Neuroimmunol. 350, 577–591 (2023).
"""

from __future__ import annotations

import html
import re
import unicodedata

from ..models import Line, Location, Reference
from .text import ABBREVIATIONS, TextStream, has_cjk

# “1.” 后面接作者名：拉丁字母（含 Ø、Ł、É 等带符号字母，以及 van、de 等小写姓氏前缀）、汉字或引号；
# 不接数字（续行开头的 “2. 2019” 不是新条目）。是否真的切分还要看编号是否接续、行首是否对齐（_split_entries）
REF_START_RE = re.compile(r"^\[(\d{1,3})\]\s*|^(\d{1,3})(?:\.(?!\d)\s*|\s+)(?=[A-Za-z\u00c0-\u024f\u4e00-\u9fff\"“‘'])")
# 参考文献条目尾/单独的页脚污染：期刊下载页脚、“Cite this article as”、版权行、Scientific Reports 页眉等
REFERENCE_FOOTER_LINE_RE = re.compile(
    r"^(?:Cite this article as|Please cite this article as|Downloaded from|This article is protected by copyright|"
    r"Copyright\s*[©(]?|©\s*\d|Creative Commons|Publisher['’]s Note|Scientific Reports\s*\||Nature\s*\||"
    r"Journal\s*\|\s*www\.)", re.I)
REFERENCE_FOOTER_INLINE_RE = re.compile(
    r"\s+(?:Cite this article as:|Please cite this article as:|Downloaded from\s+|"
    r"This article is protected by copyright|Scientific Reports\s*\|\s*\(?\d{4}|Nature\s*\|\s*\(?\d{4})", re.I)
# APA 逗号-首字母作者对：“Klein, J.”“Holleitner, A. W.”“Kaya, ˙I.”（兼容带变音符的首字母）
# 姓可带大小写粒子（De Britto、Della Rocca、van der Berg）；首字母支持 1–6 组及 “S.-K.” 连字符写法。
_APA_PARTICLE = (r"(?:[Vv]an|[Vv]on|[Dd]e|[Dd]er|[Dd]en|[Dd]el|[Dd]ella|[Dd]i|[Dd]u|"
                 r"[Ll]a|[Ll]e|[Dd]os|[Dd]as|[Dd]a|[Aa]l|[Ee]l|[Bb]in|[Ii]bn|[Tt]er)")
_APA_INITIAL_TOKEN = r"[´¨¸˙]?[A-Z\u00c0-\u024f]\.?(?:\s*[-−–]\s*[´¨¸˙]?[A-Z\u00c0-\u024f]\.?)?"
APA_AUTHOR_PAIR_RE = re.compile(
    r"(?<![\w\u00c0-\u024f'’\-])"
    r"(?P<surname>(?:" + _APA_PARTICLE + r"\s+){0,3}"
    r"[A-Z\u00c0-\u024f][A-Za-z\u00c0-\u024f'’\-\u00a8\u00b4\u00b8\u02c6\u02dc]+)"
    r",\s*(?P<initials>" + _APA_INITIAL_TOKEN + r"(?:\s*" + _APA_INITIAL_TOKEN + r"){0,5})"
    r"(?![A-Za-z\u00c0-\u024f])")
# 双栏参考文献行被版面合并时，上一条末尾与下一条开头会在同一行：“…acidic[10] Chen, G…. ”
# 只在行中（前面是非空白字符）且 “[n]” 后紧跟作者名时拆分，避免拆到正文里的引用标记
INLINE_REF_START_RE = re.compile(r"(?<=\S)(?=\[\d{1,3}\]\s+[A-Z\u00c0-\u024f\u4e00-\u9fff\"“‘'])")
# GPT-3 等使用字母数字标签：“[ADG+16]”“[BCV13]”“[RWC+19]”。必须带数字，避免把 “[J]” 当标签
ALNUM_REF_RE = re.compile(r"^\[([A-Za-z][A-Za-z0-9+.\-]*\d[A-Za-z0-9+.\-]*)\]\s+")
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s,;，；]+", re.I)
# arXiv 编号在旧论文里常写成 “CoRR, abs/1412.0623v5”“Arxiv, abs/...”，不能只认 “arXiv:”
ARXIV_RE = re.compile(
    r"(?:(?:CoRR|arXiv)\s*[:,]?\s*(?:abs/)?|abs/)\s*(\d{4}\.\d{4,5})(?:v\d+)?",
    re.I,
)
YEAR_RE = re.compile(r"\b(?:19|20)\d{2}(?=[a-z]?\b)")         # 也认 “2020b”（著者-出版年制同一作者同年多篇）
MAX_YEAR = 2030                                   # 晚于此的四位数（“374(2065)” 的期号）不是出版年
CJK_START_RE = re.compile(r"^[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
AUTHOR_YEAR_START_RE = re.compile(
    r"^[A-Z][A-Za-z\u00c0-\u024f'’\-]+,\s+"
    r"(?:[A-Z]\.(?:\s?-?\s?[A-Z]\.)?\s*,?\s*)+[A-Z(]"
)
OLD_YEAR_RE = re.compile(r"\b(?:1[5-9]|20)\d{2}(?=[a-z]?\b)")
# GB/T 7714 文献类型标识：J 期刊、C 会议论文集、M 专著、D 学位论文、R 报告、S 标准、P 专利、N 报纸、
# A 析出文献、G 汇编、Z 其他、EB 电子公告、DB 数据库、CP 计算机程序，可带 /OL（联机）
GBT_TYPE_RE = re.compile(r"\[(?P<type>J|C|M|D|R|S|P|N|A|G|Z|EB|DB|CP)(?:/OL)?\]")
VOL_ISSUE_PAGES_RE = re.compile(
    r"(?P<vol>\d{1,4})\s*(?:\((?P<issue>[^)]{1,12})\))?\s*:\s*(?P<pages>[A-Za-z]?\d+(?:\s*[-–—]\s*[A-Za-z]?\d+)?)")
# 特殊 Vancouver 写法：“AJR Am J Roentgenol 2013: 200;518–530.”（年: 卷; 页码），
# 不能把年份 2013 当成卷号、把卷号 200 当成页码。
YEAR_COLON_VOL_SEMI_PAGES_RE = re.compile(
    r"(?P<year>(?:19|20)\d{2})\s*:\s*(?P<vol>[A-Za-z]?\d{1,4})"
    r"(?:\s*(?:\((?P<issue>[^)]{1,12})\))?)?\s*;\s*"
    r"(?P<pages>[A-Za-z]?\d+(?:\s*[-–—]\s*[A-Za-z]?\d+)?)")
# APA 作者表以 “姓, 名缩写.” 开头；IEEE 以名缩写开头（“K. He, X. Zhang”），两者都含 “, X.”，只能看开头
APA_AUTHORS_RE = re.compile(r"\s*(?:[a-z]+\s+)*[A-Z][\w'’\-]+(?:\s+[a-z]+)*,\s*(?:[A-Z]\.\s*-?)+")
PAGES_WORD_RE = re.compile(r"(?:pages?|pp\.?)\s*(?P<pages>\d+\s*[-–—−]\s*\d+)", re.I)
# 只包含年份的段（ACL Anthology 的 “Authors. 2018. Title.”，也认 2018a/2018b）
YEAR_ONLY_RE = re.compile(r"^(?:19|20)\d{2}[a-z]?$")
# APA 末尾的 “期刊, 卷(期), 页码” / “期刊, 卷, Article xxx” / “期刊. 卷, 页码”
APA_TAIL_RE = re.compile(
    r"(?P<sep>[.,])\s*"
    r"(?:(?P<vol>[A-Za-z]?\d{1,4})\s*)?"
    r"(?:\((?P<issue>[^)]{1,15})\)\s*)?"
    r",\s*(?P<pages>(?:Article\s+)?[A-Za-z]?\d+[A-Za-z0-9]*"
    r"(?:\s*[-–—−]\s*(?:Article\s+)?[A-Za-z]?\d+[A-Za-z0-9]*)?)\s*\.?\s*$",
    re.I,
)
# IEEE 风格引号题名：“Understanding ...,” Feb. 2021.
QUOTED_TITLE_RE = re.compile(r"“(?P<title>[^”]{3,}?)”|\"(?P<ascii>[^\"]{3,}?)\"")
APA_YEAR_RE = re.compile(r"\((?:19|20)\d{2}[a-z]?\)\.?")
MONTH_YEAR_RE = re.compile(
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+\d{2,4}",
    re.I,
)
# 姓名里的姓氏前缀/连接词（用于压缩多词姓的比较）
SURNAME_PARTICLES = {"de", "van", "von", "der", "den", "del", "della", "di", "du", "la", "le",
                     "dos", "das", "da", "al", "el", "bin", "ibn", "ter", "ben"}


def _split_inline_reference_lines(lines: list[Line]) -> list[Line]:
    """把同一行里被粘连的下一条编号文献拆成新行（双栏参考文献被版面横向合并时出现）。"""
    out: list[Line] = []
    for ln in lines:
        cuts = [m.start() for m in INLINE_REF_START_RE.finditer(ln.text)]
        if not cuts:
            out.append(ln)
            continue
        bounds = [0, *cuts, len(ln.text)]
        x0, y0, x1, y1 = ln.bbox
        total = max(len(ln.text), 1)
        for a, b in zip(bounds, bounds[1:]):
            piece = ln.text[a:b].strip()
            if not piece:
                continue
            bx0 = x0 + (x1 - x0) * a / total
            bx1 = x0 + (x1 - x0) * b / total
            out.append(ln.model_copy(update={"text": piece, "bbox": (bx0, y0, bx1, y1)}))
    return out


def _cut_reference_footer(raw: str) -> str:
    """截断同一条 raw 里的期刊页脚；若 Cite this article as 前紧贴本文 DOI，也一并去掉。"""
    m = REFERENCE_FOOTER_INLINE_RE.search(raw or "")
    if not m:
        return raw or ""
    prefix = raw[:m.start()].rstrip()
    if re.match(r"(?:Cite this article as|Please cite this article as)", raw[m.start():].lstrip(), re.I):
        prefix = re.sub(r"\s*(?:doi:\s*)?10\.\d{4,9}/\S+\.?$", "", prefix, flags=re.I).rstrip()
    return prefix


def _strip_reference_furniture(lines: list[Line]) -> list[Line]:
    out: list[Line] = []
    in_comment = False
    for ln in lines:
        text = ln.text.strip()
        if in_comment:
            if re.search(r"\(accessed\b|accessed\s+[A-Z]", text, re.I) or text.endswith(")."):
                in_comment = False
            continue
        if re.match(r"^\d{1,3}\.\s*Comment\s+by\b", text, re.I):
            in_comment = True                 # 首页 PubPeer 评论被误归入参考文献区，不是参考文献条目
            continue
        if REFERENCE_FOOTER_LINE_RE.match(text):
            if re.match(r"Cite this article as", text, re.I) and out \
                    and re.fullmatch(r"(?:doi:\s*)?10\.\S+\.?", out[-1].text.strip(), re.I):
                out.pop()                      # footer 的 DOI 单独一行紧贴在 Cite this article as 前
            continue
        out.append(ln)
    return out


_REF_NOISE_PATTERNS = [
    re.compile(r"\b(?:Received|Revised|Accepted|Published online)\s*:?\s*(?:A\s*00,\s*)?\d{4}(?=\d{1,3}\.\s*[A-Z]|\b)", re.I),
    re.compile(r"\b(?:Received|Revised|Accepted|Published online)\s*:\s*", re.I),
    re.compile(r"\bFirst\s+published\s+online\b", re.I),
    re.compile(r"\bA\s*00,\s*\d{4}", re.I),
    re.compile(r"\*Corresponding\s+author\b", re.I),
    re.compile(r"\b(?:Phone|Fax|Tel|E-?mail)\s*:\s*\+?\s*;?", re.I),
    re.compile(r"\bS?\s*upplementary\s+data\s+for\s+this\b", re.I),
    re.compile(r"\bpaper\s+are\s+available\s+on-?line\s+only\s+at\b", re.I),
    re.compile(r"https?://jmb\.or\.kr\.\S*", re.I),
    re.compile(r"\bpISSN\s*\d[\d\-]*\s*,?\s*eISSN\s*[\d\-]+", re.I),
]
_REF_NOISE_LINE_RE = re.compile(
    r"^(?:\*?Corresponding author|Phone\s*:|Fax\s*:|E-?mail\s*:|A\s*00,\s*\d{4}|Copyright\b|©|"
    r"and\s+Biotechnology\b|S\s*upplementary\s+data\s+for\s+this|"
    r"paper\s+are\s+available\s+on-?line\s+only\s+at|pISSN\b)", re.I)


def _clean_reference_lines(lines: list[Line]) -> list[Line]:
    """清除和参考文献同栏/重叠印刷的投稿日期、通讯作者、期刊页眉等噪声。"""
    out: list[Line] = []
    for ln in lines:
        text = ln.text
        if _REF_NOISE_LINE_RE.match(text.strip()):
            continue
        cleaned = text
        for pat in _REF_NOISE_PATTERNS:
            cleaned = pat.sub("", cleaned)
        # 与期刊页脚重叠印刷的参考文献行：“The Korean Society for Microbiology8. Kim …”“Introduction9. Kim …”
        # 只处理“页眉词紧贴页码、号码后接作者名”的少见重叠，不能把正常续行里的
        # “prehaptoglobin-2. Proc …”“p300. Science …”当成页脚截断。
        if cleaned and not re.match(r"^\s*\d", cleaned) and cleaned[:1].isupper():
            m = re.search(r"\d{1,3}\.\s*[A-Z]", cleaned)
            before = cleaned[:m.start()] if m else ""
            last_word = before.split()[-1] if before.split() else ""
            if (m and 0 < m.start() <= 70 and m.start() > 0 and cleaned[m.start() - 1].isalpha()
                    and len(last_word) >= 6 and "," not in before and ";:" not in before
                    and re.fullmatch(r"[A-Za-z&©\s.,;:'’\-]+", before)):
                cleaned = cleaned[m.start():]
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if not cleaned:
            continue
        if cleaned != text:
            ln = ln.model_copy(update={"text": cleaned})
        out.append(ln)
    return out


def parse_references(lines: list[Line]) -> list[Reference]:
    ref_lines = _split_inline_reference_lines(
        _clean_reference_lines(_strip_reference_furniture([ln for ln in lines if ln.kind == "references"])))
    entries, numbered = _split_entries(ref_lines)
    # 著者-出版年制偶尔把两条文献并进一个段落：“…111:17–26 Matusoka R, Akazawa H … (2020) …”
    # 第二条以“多作者 + (年份)”开头；在这里拆开，避免把两条文献的题名拼成一条并错配 DOI。
    pieces: list[tuple[str, Location]] = []
    for entry in entries:
        stream = TextStream.from_lines(entry)
        text = stream.text
        matches = list(_GLUED_AUTHOR_YEAR_RE.finditer(text)) if not numbered else []
        if not matches:
            pieces.append((text, stream.locate(0, len(text))))
            continue
        offset = 0
        for match in matches:
            chunk = text[offset:match.start()].strip()
            if chunk:
                start = text.find(chunk, offset)
                pieces.append((chunk, stream.locate(start, start + len(chunk))))
            offset = match.end()
        chunk = text[offset:].strip()
        if chunk:
            start = text.find(chunk, offset)
            pieces.append((chunk, stream.locate(start, start + len(chunk))))
    refs = []
    for i, (text, location) in enumerate(pieces, start=1):
        m = (REF_START_RE.match(text) or ALNUM_REF_RE.match(text)) if numbered else None
        label = (m.group(1) or m.group(2)) if m else str(i)
        ref = parse_reference(text, label, location, first_year=not numbered)
        ref.numbered = numbered
        refs.append(ref)
    return refs


_GLUED_AUTHOR_YEAR_RE = re.compile(
    r"(?<=[\d\)])\s+(?=(?:[A-Z\u00c0-\u024f][A-Za-z\u00c0-\u024f'’\-]+(?:\s+[A-Z]\.?)?"
    r"(?:,\s*[A-Z\u00c0-\u024f][A-Za-z\u00c0-\u024f'’\-]+(?:\s+[A-Z]\.?)?){1,8})"
    r"\s*\((?:19|20)\d{2}\)\s)")


def _split_entries(lines: list[Line]) -> tuple[list[list[Line]], bool]:
    """切分条目，返回 (条目列表, 是否顺序编码制)。

    有编号（[1] 或 1.）时按编号切分。是否有编号看编号序列（大多数相邻编号连续递增），而不是看
    编号行占所有行的比例——参考文献后面若跟着很长的附录，比例会很低。
    “1.” 形式的编号只在等于上一条加一时才切分，避免把续行开头的 “2. In Proceedings” 当成新条目。
    没有编号（著者-出版年制）时按悬挂缩进切分（每条第一行顶格，续行缩进）。
    """
    if not lines:
        return [], False
    alnum = [m for m in (ALNUM_REF_RE.match(ln.text) for ln in lines) if m]
    if len(alnum) >= 3:
        # 字母数字标签（GPT-3、VAE 等）：每个 “[XXX00]” 行开始一条新文献
        entries: list[list[Line]] = []
        for ln in lines:
            if ALNUM_REF_RE.match(ln.text) or not entries:
                entries.append([ln])
            else:
                entries[-1].append(ln)
        return entries, True
    matches = [m for m in (REF_START_RE.match(ln.text) for ln in lines) if m]
    labels = [int(m.group(1) or m.group(2)) for m in matches]
    brackets = sum(1 for m in matches if m.group(1) is not None)
    if brackets >= 3 or _looks_numbered(labels):
        # “1.” 形式：同一位数的编号左边界应一致（右对齐编号的 “1.” 与 “10.” 位数不同，分别比较），
        # 比同位数编号的最左边界缩进超过半个字宽的是续行（如续行开头的 “2. In Proceedings”）
        splits = _column_splits(lines)
        starts: dict[tuple[int, int, int], float] = {}
        for ln in lines:
            m = REF_START_RE.match(ln.text)
            if m and m.group(2) is not None:
                key = (*_column_index(ln, splits), len(m.group(2)))
                starts[key] = min(starts.get(key, ln.bbox[0]), ln.bbox[0])
        entries: list[list[Line]] = []
        last = 0
        for ln in lines:
            m = REF_START_RE.match(ln.text)
            if m:
                n = int(m.group(1) or m.group(2))
                key = (*_column_index(ln, splits), len(m.group(2) or m.group(1)))
                flush = ln.bbox[0] - starts.get(key, ln.bbox[0]) < 0.6 * max(ln.size, 6)
                if m.group(1) is not None or (n == last + 1 and flush) or not entries:
                    entries.append([ln])
                    last = n
                    continue
            if entries:
                entries[-1].append(ln)
            else:
                entries.append([ln])
        return entries, True
    entries = []
    splits = _column_splits(lines)
    margins: dict[tuple[int, int], float] = {}

    def key_of(ln: Line) -> tuple[int, int]:
        return _column_index(ln, splits)

    for ln in lines:
        key = key_of(ln)                                  # 每页每栏的左边界
        margins[key] = min(margins.get(key, ln.bbox[0]), ln.bbox[0])
    flush = [ln.bbox[0] - margins[key_of(ln)] < 0.5 * max(ln.size, 6) for ln in lines]
    hanging = sum(not f for f in flush) >= 0.2 * len(lines)      # 悬挂缩进排版：续行缩进
    inverted = False
    if hanging:
        # 少数期刊反向缩进：每条第一行顶进、续行回左边界（Frontiers 等）。
        # 若这种缩进行大多是 “Surname, I. N., ...” 作者条目开头，就按反向缩进切分。
        indented_starts = sum(1 for ln, f in zip(lines, flush)
                              if not f and AUTHOR_YEAR_START_RE.match(ln.text.strip()))
        flush_starts = sum(1 for ln, f in zip(lines, flush)
                           if f and AUTHOR_YEAR_START_RE.match(ln.text.strip()))
        inverted = indented_starts >= 3 and indented_starts > flush_starts * 2
    previous_key = None
    for ln, starts in zip(lines, flush):
        key = key_of(ln)
        if inverted:
            starts = not starts
        if starts and entries and not inverted:
            text = ln.text.strip()
            last = entries[-1][-1].text.strip()
            if hanging:
                # 悬挂缩进：顶格行基本都是新条目；例外是换栏、换页后的续行（“World wide web, pages 101–110”“ACM.”）
                if _not_entry_start(text) or (key != previous_key and _unfinished(last)):
                    starts = False
            elif not _could_start_entry(text) or _unfinished(last):
                # 不缩进的排版：只能靠上一行是否结束、这一行像不像条目开头（“272.”“pp. 199-215.” 是续行）
                starts = False
        previous_key = key
        if starts or not entries:
            entries.append([ln])
        else:
            entries[-1].append(ln)
    return entries, False


def _could_start_entry(text: str) -> bool:
    """著者-出版年制条目的第一行：以著者（大写字母、引号或汉字）开头，前 80 个字符里有逗号、年份或 et al。"""
    if not text:
        return False
    if CJK_START_RE.match(text):
        return True
    if re.match(r"\d{1,3}\.?\s+(?:[A-Z\u00c0-\u024f]|[\u4e00-\u9fff])", text):
        return True                       # “2 Wroe D. Tobacco ad …”：编号后不加点的顺序编码
    particle = NAME_PARTICLE_RE.match(text)
    if particle:
        text = text[particle.end() - 1:]                                        # “van Stokkum IHM (1997)”
    if not re.match(r"[A-Z\u00c0-\u024f\"“‘'(]", text):
        return False
    head = text[:80]
    return bool(re.search(r"[,，;]|\b(?:1[5-9]|20)\d{2}\b|\bet al\b|\bn\.\s?d\.", head))


NAME_PARTICLE_RE = re.compile(r"(?:(?:van|von|de|da|del|della|di|du|le|la|den|der|ter|dos|das|al|el|bin|ibn)\s+)+[A-Z]"
                              r"|d['’][A-Z]")                               # “van der Maaten, L.”


def _not_entry_start(text: str) -> bool:
    """明显不是条目开头的顶格行：小写字母或数字开头（“pp. 199-215.”“272.”），或很短又没有逗号、年份（“ACM.”）。"""
    if not text:
        return True
    if CJK_START_RE.match(text) or re.match(r"\d{1,3}\.?\s+(?:[A-Z\u00c0-\u024f]|[\u4e00-\u9fff])", text) \
            or re.match(r"[(（\[［]\s*\d{1,3}\s*[)）\]］]\s*\S", text):
        return False                      # “(10) Krugman，P.” “［3］…”：编号开头
    year = re.search(r"\b(?:1[5-9]|20)\d{2}[a-z]?\b", text[:40])
    if re.match(r"[a-z]", text) and not NAME_PARTICLE_RE.match(text) and not year:
        return True                       # 小写开头：续行（“pdf2image. 2023.” 这类小写软件名后面紧跟年份，不算）
    if re.match(r"[\d(\[{:;,.\-–—]", text):
        return True
    return len(text) < 15 and not re.search(r"[,，;]|\b(?:1[5-9]|20)\d{2}\b", text)


def _unfinished(text: str) -> bool:
    """条目还没结束：末尾不是句点、问号、括号等，也不是网址、DOI。"""
    if not text or re.search(r"(?:https?://|www\.|doi\.org/|10\.\d{4,9}/)\S*$", text) or text.isdigit():
        return False                      # 网址、DOI 结尾；单独的数字是混进来的页码
    if re.search(r"(?:[.。]|^)\s*\d{1,3}(?:\s*,\s*\d{1,3})*,?$", text):
        return False                      # 条目末尾的反向引用页码（hyperref backref）：“… PMLR. 1, 2, 3, 10, 11”“7, 10, 11”
    return not re.search(r"[.。．?？!！)）\]】」』]$", text)


def _column_splits(lines: list[Line]) -> dict[int, list[float]]:
    """每页各栏的分界（行首横坐标中超过 100 点的空档；双栏一个分界，三栏两个）。"""
    splits: dict[int, list[float]] = {}
    for page in {ln.page for ln in lines}:
        xs = sorted({round(ln.bbox[0]) for ln in lines if ln.page == page})
        cuts = [(a + b) / 2 for a, b in zip(xs, xs[1:]) if b - a > 100]
        if cuts:
            splits[page] = cuts
    return splits


def _column_index(ln: Line, splits: dict[int, list[float]]) -> tuple[int, int]:
    """(页, 栏序号)。"""
    return ln.page, sum(1 for cut in splits.get(ln.page, []) if ln.bbox[0] > cut)


def _looks_numbered(labels: list[int]) -> bool:
    """编号序列是否像顺序编码的参考文献表：至少 2 条，且相邻编号大多连续递增。"""
    if len(labels) < 2:
        return False
    steps = sum(1 for a, b in zip(labels, labels[1:]) if b == a + 1)
    return steps >= 0.6 * (len(labels) - 1)


def _clean_title(text: str) -> str:
    """题名清理：去 HTML 标签/实体、压缩空白；去掉无空格排版粘在题名尾部的期刊名。"""
    value = html.unescape(str(text or ""))
    value = re.sub(r"</?[A-Za-z][^>]{0,120}>", " ", value)
    value = re.sub(r"\s+", " ", value).strip(" .;,")
    # “... lung cancerhistologyusingCTimages.SciRep11(1):1” 这类 PDF 无空格粘连
    value = re.sub(r"\.\s*[A-Z][A-Za-z&]{2,30}\d+(?:\(\d+\))?(?::[^\s]+)?$", "", value).strip()
    return value


def parse_reference(raw: str, label: str, location: Location, first_year: bool = False) -> Reference:
    """解析一条参考文献。first_year：著者-出版年制（年份紧跟著者，如 “达尔文. 1896. …译. 1996.”）取第一个年份，
    顺序编码制（年份在出处中，如 “期刊, 2020, 36(12)”）取最后一个。"""
    raw = _cut_reference_footer(raw)
    body = ALNUM_REF_RE.sub("", REF_START_RE.sub("", raw)).strip()
    # PDF 常在 DOI 中间插入空格：“10. 1109/TAP.2005.861541”“10.1038/ nature14539”
    body = re.sub(r"\b(10\.)\s*(\d{4,9})\s*/\s*", r"\1\2/", body)
    body = re.sub(r"(10\.\d{4,9}/)\s+(?=\S)", r"\1", body)
    # DOI 中间的空格：“10.1109/TAP. 2010.2041144”“10.1109/LGRS.2022. 3186283”
    # 以及 “10.1016/j.heliyon. 2022.e12657”（后半段是 e 编号）、“10.1073/pnas .1420441111”
    body = re.sub(r"\b(10\.\d{4,9}/[^\s]+?)\s+(?=\d{1,4}[.\-](?:\d|e\d)|\.\d|\d{5,})", r"\1", body)
    # 中文 DOI 的分段空格：“10.16386/j.cjpccd. issn.1004-6194.2024.04.017”
    body = re.sub(r"(10\.\d{4,9}/[^\s]+?\.)\s+(?=[A-Za-z][\w\-]*[./]\S*\d)", r"\1", body)
    # 跨行断开的 DOI 尾号：“10.7759/cureus.848 86.” → “10.7759/cureus.84886.”
    body = re.sub(r"(?P<pre>10\.\d{4,9}/[^\s]+?)\s+(?P<tail>\d{1,3})(?=[.,;]|$)", r"\g<pre>\g<tail>", body)
    # 跨行断在最后一段前的 DOI：“10.1006/dbio.2000. 9962” → “10.1006/dbio.2000.9962”
    body = re.sub(r"(?P<pre>10\.\d{4,9}/[^\s]+\.)\s+(?P<tail>\d{1,5})(?=[.,;]|$)", r"\g<pre>\g<tail>", body)
    doi_m = DOI_RE.search(body)
    doi = doi_m.group(0).rstrip(".").lower() if doi_m else ""
    arxiv_m = ARXIV_RE.search(body)
    without_doi = re.sub(r"\s*(?:DOI|doi)\s*[:：]?\s*$", "", DOI_RE.sub("", body).strip())
    # arXiv 编号（“arXiv:2006.14799” 里的 2006）、网址中的数字、页码范围（“pages 1877–1901”）不是出版年
    # 著者-出版年制的年份紧跟著者，古籍、旧版书可以早于 1900；顺序编码制取最后一个年份，只认 19xx、20xx（避免把页码当年份）
    year_re = OLD_YEAR_RE if first_year else YEAR_RE
    cleaned = re.sub(r"https?://\S+|www\.\S+|\b\d{4}\.\s?\d{4,5}(?:v\d+)?\b|\b\d+\s*[–—-]\s*\d+\b"
                     r"|arXiv\s*[–—-]\s*\d+"            # “pp. arXiv–2008”：arXiv 编号残片，不是年份
                     r"|(?<=\d)\s*\(\s*\d+\s*\)"           # 卷（期）里的期号：“374(2065)” 去掉 “(2065)”，“2016(4)” 保留年份
                     r"|(?<=\d):\s*(?:19|20)\d{2}(?=[a-z]?\b)",  # “2019) 10:1942” 里的文章号 1942 不是年份
                     " ", without_doi)
    years = [y for y in year_re.findall(cleaned) if int(y) <= MAX_YEAR]
    pnas_year = ""
    if GBT_TYPE_RE.search(without_doi):
        fields = _parse_gbt(without_doi)
    else:
        pnas_fields = _parse_pnas_like(without_doi)
        fields = pnas_fields or _parse_other(without_doi)
        if pnas_fields:
            year_match = PNAS_YEAR_RE.search(without_doi)
            pnas_year = year_match.group("year") if year_match else ""
    fields["title"] = _clean_title(fields.get("title", ""))
    if fields.get("venue"):
        fields["venue"] = _clean_venue(fields["venue"])
    return Reference(label=label, raw=raw, doi=doi, arxiv_id=arxiv_m.group(1) if arxiv_m else "",
                     year=_year(body, years, first_year, cleaned) or pnas_year, location=location, **fields)


def _year(body: str, years: list[str], first_year: bool, cleaned: str = "") -> str:
    """出版年。著者-出版年制中著者后紧跟 “n.d.”（无出版日期）时记为 “n.d.”，正文引用写作 “(邱泽奇, n.d.)”。"""
    if first_year and re.search(r"^[^\[(（]{0,80}?[.,，．]\s*(?:n\.\s?d|N\.d|N\.D(?=\.\s*[^A-Z\s]))\.", body):  # “N. D.” 是名字缩写
        return "n.d."
    if not years:
        return ""
    if not first_year:
        return years[-1]
    # 著者-出版年制：年份紧跟著者时取它——“Smith, J. (2009).”“Smith, J., 2009.”“Bhandari … Neubig. 2020.”
    # “Kok A 2008.”“达尔文. 1896.”；
    # ICML/NeurIPS 的 plainnat 格式年份在末尾（“Hoiem, D. … Pascal voc 2008 results. …, 2009.”），取最后一个
    early = re.search(r"(?:[(（]|[.,，．]\s*|\s)((?:1[5-9]|20)\d{2})[a-z]?(?:[)）]|[.,，．:：])", cleaned)
    # 紧跟著者：年份前面只有人名（不含 “learning”“with” 这类题名里的小写词；van、de 等姓氏前缀除外）
    if early and int(early.group(1)) <= MAX_YEAR and not [
            w for w in re.findall(r"\b[a-z]{3,}\b", cleaned[:early.start()])
            if w not in ("and", "van", "von", "der", "den", "del", "della", "dos", "das", "les", "editors", "eds")]:
        return early.group(1)
    # 出处末尾的年份 “…, Curran Associates, Inc., 2014.”：取第一个（条目切分不准时，后面可能粘着下一条的年份）
    venue = [m.group(1) for m in re.finditer(r"[,，.]\s*((?:19|20)\d{2})[a-z]?(?=\.(?:\s|$)|\s*$)", cleaned)
             if int(m.group(1)) <= MAX_YEAR]
    if venue:
        return venue[0]
    modern = [y for y in years if y[:2] in ("19", "20")]
    return (modern or years)[-1]


# ---------------------------------------------------------------------------
# GB/T 7714
# ---------------------------------------------------------------------------

VENUE_YEAR_RE = re.compile(r"^(?:19|20)\d{2}[a-z]?$", re.I)
VENUE_URL_RE = re.compile(r"^(?:doi\s*[:：]|https?://)", re.I)


def _clean_venue(text: str) -> str:
    """出处字段不是年份或 DOI/网址。专著只有 “2026. DOI: …” 时，旧逻辑会把年份当成出版者。"""
    value = (text or "").strip(" .．")
    # “Human Arenas, Advance online publication”里的在线首发占位不是期刊名
    value = re.sub(r"[,，.]?\s*(?:Advance\s+online\s+publication|Online\s+ahead\s+of\s+print|"
                   r"Ahead\s+of\s+print|Epub\s+ahead\s+of\s+print|Epub\s+\d{4}.*).*$", "", value, flags=re.I).strip(" ,，.;")
    if re.match(r"^(?:Epub|Published|Available\s+online|Advance\s+online)\b", value, re.I):
        return ""                      # 出版状态/在线日期被解析器误当成期刊名
    # IEEE 引文常把 URL 接在出处后面
    value = re.sub(r"\s+(?:URL\s+)?https?://\S+.*$", "", value, flags=re.I).strip()
    value = re.sub(r"^(?:URL\s+)?(?:https?://|www\.)\S+.*$", "", value, flags=re.I).strip()
    # 出处末尾粘着的 “年: 卷; 页码” 已单独解析为出版年/卷/页码，不留在期刊名里
    value = re.sub(
        r"\s+(?:19|20)\d{2}\s*:\s*[A-Za-z]?\d{1,4}(?:\s*\([^)]{1,12}\))?\s*;\s*"
        r"[A-Za-z]?\d+(?:\s*[-–—]\s*[A-Za-z]?\d+)?\s*$", "", value).strip(" ,，.;")
    return "" if VENUE_YEAR_RE.match(value) or VENUE_URL_RE.match(value) else value


def _parse_gbt(text: str) -> dict:
    m = GBT_TYPE_RE.search(text)
    before, after = text[:m.start()].strip(), text[m.end():].strip()
    # 作者与题名之间是最后一个 “. ”（英文作者以 “et al.” 或姓名首字母结尾，中文作者后是 “.” 或 “．”）
    cut = max(before.rfind(". "), before.rfind("． "), before.rfind("。"), before.rfind("．"))
    if cut < 0 and "." in before:
        cut = before.rfind(".")                             # 中文著者后的句点可能不带空格：“乔冬菊,等.2010—”
    if cut >= 0:
        authors_text, title = before[:cut], before[cut + 1:].strip()
    else:
        authors_text, title = "", before
    venue = ""
    if after.startswith("//"):                              # [C]//论文集名. 出版地: 出版者, 年: 页码.
        venue = re.split(r"\.\s|[.．]$|,\s*(?:19|20)\d{2}", after[2:], maxsplit=1)[0]
    else:
        rest = after.lstrip(".．。 ")
        if m.group("type") in ("M", "D", "R", "S"):          # 专著、学位论文等：出版地: 出版者, 年.
            pm = re.match(r"[^:：,，]{1,20}[:：]\s*(?P<pub>[^,，]+)", rest)
            venue = pm.group("pub") if pm else re.split(r"[,，]", rest, maxsplit=1)[0]
        else:                                                # 期刊等：刊名, 年, 卷(期): 页码.
            venue = re.split(r"[,，]", rest, maxsplit=1)[0]
    vip = VOL_ISSUE_PAGES_RE.search(after)
    pages = vip.group("pages") if vip else ""
    if not pages:
        pm = re.search(r"(?:19|20)\d{2}\s*[:：]\s*(\d+\s*-\s*\d+)", after)
        pages = pm.group(1) if pm else ""
    return {
        "authors": split_authors(authors_text),
        "title": title,
        "venue": _clean_venue(venue),
        "volume": vip.group("vol") if vip and m.group("type") == "J" else "",
        "issue": (vip.group("issue") or "") if vip and m.group("type") == "J" else "",
        "pages": re.sub(r"\s+", "", pages),
        "doc_type": m.group("type"),
    }


# ---------------------------------------------------------------------------
# 其他格式（IEEE、APA 等）
# ---------------------------------------------------------------------------

PNAS_TAIL_RE = re.compile(
    r"(?P<volume>[A-Za-z]?\d+[A-Za-z]?),\s*"
    r"(?P<pages>[A-Za-z]*\d+[A-Za-z0-9]*(?:\s*[–\-—]\s*[A-Za-z]*\d+[A-Za-z0-9]*)?)\s*$")
PNAS_YEAR_RE = re.compile(r"\((?P<year>(?:19|20)\d{2})\)\.?\s*\d*\s*$")


def _parse_pnas_like(text: str) -> dict | None:
    """PNAS / 部分英文期刊格式：作者. 题名. 期刊缩写 卷, 页码 (年份).

    例：“Smith A., Gupta R., Adaptive immunity in the CNS. J. Neuroimmunol. 350, 577–591 (2023).”
    年份在末尾括号，期刊名常带缩写点，题名和作者之间用 “, ” 分隔。
    不是这种格式时返回 None，交给 _parse_other。
    """
    year_match = PNAS_YEAR_RE.search(text)
    if not year_match:
        return None
    head = text[:year_match.start()].strip()
    tail = PNAS_TAIL_RE.search(head)
    if not tail:
        return None
    front = head[:tail.start()].strip()
    split = _split_pnas_front(front)
    if not split:
        return None
    authors_text, title, venue = split
    pages = re.sub(r"\s+", "", tail.group("pages")).replace("–", "-").replace("—", "-")
    return {
        "authors": split_authors(authors_text),
        "title": title.strip(),
        "venue": _clean_venue(venue),
        "volume": tail.group("volume"),
        "issue": "",
        "pages": pages,
        "doc_type": "",
    }


def _split_pnas_front(front: str) -> tuple[str, str, str] | None:
    """把 “作者, 题名. 期刊缩写” 拆成 (作者, 题名, 期刊)。"""
    for m in re.finditer(r"\.\s+", front):
        venue = front[m.end():].strip().rstrip(".")
        left = front[:m.start()].strip()
        if not left or not venue or not _looks_like_venue(venue):
            continue
        parts = re.split(r",\s*", left)
        authors: list[str] = []
        idx = 0
        while idx < len(parts):
            part = parts[idx].strip()
            if part.rstrip(".").lower() == "et al" or PNAS_AUTHOR_RE.fullmatch(part):
                authors.append(part)
                idx += 1
            else:
                break
        if authors and idx < len(parts):
            title = ", ".join(p.strip() for p in parts[idx:]).strip()
            return ", ".join(authors), title, front[m.end():].strip()
    return None


PNAS_AUTHOR_RE = re.compile(r"[^\d,;]{2,48}?\s+(?:[A-Z]\.\s*){1,4}")
PNAS_VENUE_TOKEN_RE = re.compile(r"(?:[A-Z][A-Za-z&]*\.?|[A-Z](?:\.[A-Z])+\.?|[A-Z]\.)+")


def _looks_like_venue(venue: str) -> bool:
    tokens = venue.split()
    if not tokens or len(tokens) > 8:
        return False
    return all(PNAS_VENUE_TOKEN_RE.fullmatch(token) for token in tokens)


def _remove_urls(text: str) -> str:
    """去掉引文中的网址/DOI 链接，避免它们被当成出处或页码的一部分。"""
    return re.sub(r"(?:URL\s+)?(?:https?://\S+|www\.\S+|doi:\s*\S+)", " ", text or "", flags=re.I)


def _normalize_page_range(text: str) -> str:
    value = re.sub(r"^Article\s+", "", (text or "").strip(), flags=re.I)
    value = re.sub(r"\s+", "", value)
    return value.replace("–", "-").replace("—", "-").replace("−", "-")


def _match_apa_tail(text: str) -> re.Match | None:
    """匹配 APA 末尾的 “, 卷(期), 页码”，返回 match；before 为前面的题名/出处部分。"""
    match = APA_TAIL_RE.search(text)
    if not match or not text[:match.start()].strip(" ,;.;"):
        return None
    return match


def _join_segments(parts: list[str]) -> str:
    if not parts:
        return ""
    result = parts[0].strip()
    for part in parts[1:]:
        sep = " " if result.endswith(("?", "!", "？", "！")) else ". "
        result += sep + part.strip()
    return result


def _looks_like_journal_segment(segment: str) -> bool:
    """APA 末尾被点号切开的期刊名片段：“Plant Biotechnol”“J”“Aust. J.”“Plant Physiol”。"""
    value = (segment or "").strip()
    if not value or len(value) > 60:
        return False
    tokens = value.replace(".", " ").split()
    if not 1 <= len(tokens) <= 4:
        return False
    if len(tokens) == 1 and not (len(value.rstrip(".")) == 1 or value.endswith(".") or value.isupper()):
        return False              # 单个普通大写词（China/Science）留给末尾 fallback，避免吞掉题名末词
    return all(re.fullmatch(r"[A-Z][A-Za-z&]{0,20}|[A-Z]", token) for token in tokens)


def _split_title_venue(text: str) -> tuple[str, str]:
    """把 APA 年份之后的 “题名. 出处” 拆开；题名里的问号/副标题段会合并回题名。"""
    editor_venue = _editor_book_venue(text)
    segments = _split_segments(text)
    if not segments:
        return "", editor_venue
    if editor_venue:
        venue_idx = next((i for i, seg in enumerate(segments) if re.match(r"^In\s+", seg)), len(segments))
        return _join_segments(segments[:venue_idx]) if venue_idx else segments[0], editor_venue
    # “In Proceedings ...”/“In 编者 (eds.), 书名” 是出处段，后面可能还有出版社/备注段
    venue_idx = next((i for i, seg in enumerate(segments) if re.match(r"^In\s+", seg)), None)
    if venue_idx is not None:
        return _join_segments(segments[:venue_idx]) if venue_idx else "", segments[venue_idx]
    if len(segments) == 1:
        return segments[0].strip(), ""
    # 带点期刊缩写（Annu. Rev. Biochem. / J. Biol. Chem.）会被切成多个首字母大写片段，
    # 末尾连续这样的片段合并回出处，避免期刊名残片留在题名里。
    k = len(segments)
    while k > 1 and _looks_like_journal_segment(segments[k - 1]):
        k -= 1
    if 0 < k < len(segments):
        return _join_segments(segments[:k]), " ".join(s.strip(" .,") for s in segments[k:])
    return _join_segments(segments[:-1]), segments[-1].strip()


def _editor_book_venue(text: str) -> str:
    """书章 “In 编者 (eds.), 书名. 出版社” 取书名作出处。"""
    match = re.search(r"\(eds?\.\),\s*(?P<venue>.+?)(?=\.\s|\.\s*$)", text or "", flags=re.I)
    if not match:
        return ""
    return _clean_venue(match.group("venue"))


def _quote_venue(rest: str) -> str:
    """从引号题名之后的剩余文本里取出处（去掉页码、日期、地点括号）。"""
    tail = re.sub(r"^In\s+", "", (rest or "").strip(), flags=re.I).strip(" ,;.(")
    if not tail or re.match(r"^(?:https?://|www\.|doi:|10\.\d)", tail, re.I):
        return ""
    if MONTH_YEAR_RE.match(tail) or re.match(r"^\d{4}\b", tail):
        return ""
    # 书章 “In 编者 (eds.), 书名 (pp.x-y). 出版地: 出版社” 取出书名
    editor = re.search(r"\(eds?\.\),\s*", tail, flags=re.I)
    if editor:
        tail = tail[editor.end():].strip()
    stops = [
        r"(?:,\s*|\s+)(?=(?:pp?\.?|pages?\b|vol\.?\b))",
        r"(?:,\s*|\s+)(?=" + MONTH_YEAR_RE.pattern + r")",
        r"(?:,\s*|\s+)(?=\d{4}\b)",
        r",\s*(?=\(\s*(?:New York|NY|USA|UK|London|Berlin|Cham|Singapore|Piscataway|Los Angeles)\b)",
    ]
    cut = len(tail)
    for pattern in stops:
        m = re.search(pattern, tail, flags=re.I)
        if m and m.start() < cut:
            cut = m.start()
    return tail[:cut].strip(" ,.;(")


def _parse_quoted_other(text: str) -> dict | None:
    """IEEE 风格引号题名：“作者, “题名,” 会议/日期.”；无作者网页引文也走这里。"""
    match = QUOTED_TITLE_RE.search(text)
    if not match:
        return None
    title = (match.group("title") or match.group("ascii") or "").strip().strip(",，;；").rstrip(".").strip()
    if len(title) < 4:
        return None
    prefix = text[:match.start()].strip()
    apa = APA_YEAR_RE.search(prefix)
    if apa:
        # 作者-出版年制题名里自带中文引号（如 “应付方式问卷”效度与信度研究），
        # 不是 IEEE 的引号题名；交给下面的 APA 分支保留完整题名。
        if prefix[apa.end():].strip():
            return None
        after_quote = re.sub(r"^[.,;:，；：\s]+", "", text[match.end():]).lstrip()
        if re.match(r"[\u4e00-\u9fff]", after_quote):
            return None
    authors_text = prefix[:apa.start()] if apa else prefix.rstrip(" ,，;；")
    rest = _remove_urls(text[match.end():]).strip()
    rest = re.sub(r"^[.,;:，；：]+", "", rest).strip()
    tail = _match_apa_tail(rest)
    volume = issue = pages = ""
    rest_head = rest
    if tail:
        rest_head = rest[:tail.start()].strip(" ,;.")
        volume = tail.group("vol") or ""
        issue = tail.group("issue") or ""
        pages = _normalize_page_range(tail.group("pages"))
    page_match = PAGES_WORD_RE.search(rest) or PAGES_WORD_RE.search(text)
    if page_match:
        pages = _normalize_page_range(page_match.group("pages"))
        if page_match.group(0) in rest_head:
            rest_head = rest_head[:rest_head.find(page_match.group(0))].strip(" ,;.(")
    return {
        "authors": split_authors(authors_text),
        "title": title,
        "venue": _clean_venue(_quote_venue(rest_head)),
        "volume": volume,
        "issue": issue,
        "pages": pages,
        "doc_type": "",
    }


VANCOUVER_COLON_RE = re.compile(r"^(?P<authors>[^:：]{4,200}?)[:：]\s*(?P<rest>\S.{5,})$")
_VANCOUVER_NAME_RE = re.compile(
    r"^(?:(?:van|von|de|der|den|del|della|di|da|la|le|du|dos|das)\s+)*"
    r"[A-Z\u00c0-\u024f][A-Za-z\u00c0-\u024f'’\-]*(?:\s+[A-Za-z\u00c0-\u024f'’\-]+){0,3}\s+"
    r"[A-Z\u00c0-\u024f]{1,3}(?:-[A-Z\u00c0-\u024f]{1,2})?$"
)
_VANCOUVER_CORP_STOP = {"of", "the", "and", "for", "on", "in", "to", "a", "an", "de", "la", "du", "des", "et"}
VANCOUVER_TAIL_RE = re.compile(
    r"^(?P<before>.+)[.?!]\s+\(?(?P<year>(?:19|20)\d{2}[a-z]?)\)?\s*(?P<tail>.*)$", re.S)


def _looks_like_vancouver_authors(text: str) -> bool:
    parts = [p.strip().rstrip(".") for p in re.split(r",\s*", (text or "").strip()) if p.strip()]
    if not parts or len(parts) > 40:
        return False
    for part in parts:
        if re.fullmatch(r"et\s+al", part, re.I):
            continue
        if _VANCOUVER_NAME_RE.fullmatch(part):
            continue
        words = part.split()
        if (
            len(words) >= 3
            and words[0].lower() not in _VANCOUVER_CORP_STOP
            and all(re.fullmatch(r"[A-Z][A-Za-z\u00c0-\u024f'’&\-®]*", w) or w.lower() in _VANCOUVER_CORP_STOP
                    or re.fullmatch(r"\d+", w) for w in words)
        ):
            continue
        return False
    return True


def _parse_vancouver_rest(rest: str):
    """解析 Vancouver 题名之后的 “题名. 期刊. 年, 卷:页”/“题名. 期刊. (年) 卷:页”。"""
    tail_match = VANCOUVER_TAIL_RE.match(rest)
    if tail_match:
        before = tail_match.group("before")
        separators = list(re.finditer(r"[.?!]\s+", before))
        if not separators:
            return None
        last_sep = separators[-1]
        title = before[:last_sep.start()].strip(" ,;")
        venue_raw = before[last_sep.end():].strip(" ,;")
        tail = tail_match.group("tail")
        vip = (YEAR_COLON_VOL_SEMI_PAGES_RE.search(tail)
               or VOL_ISSUE_PAGES_RE.search(tail))
        pages_match = PAGES_WORD_RE.search(tail) or vip
    else:
        segments = _split_segments(rest)
        if len(segments) < 2:
            return None
        title = segments[0].strip()
        venue_raw = segments[1].strip() if len(segments) > 1 else ""
        vip = (YEAR_COLON_VOL_SEMI_PAGES_RE.search(rest)
               or VOL_ISSUE_PAGES_RE.search(rest))
        pages_match = PAGES_WORD_RE.search(rest) or vip
    if re.fullmatch(r"\((?:19|20)\d{2}[a-z]?\)", venue_raw):
        venue_raw = ""
    if not title:
        return None
    return title, venue_raw, vip, pages_match


def _parse_vancouver_colon(text: str) -> dict | None:
    """Cureus 等 Vancouver 冒号格式：“作者列表: 题名. 期刊. 年, 卷:页. DOI”。"""
    match = VANCOUVER_COLON_RE.match(text or "")
    if not match:
        return None
    authors_text = match.group("authors").strip()
    if not _looks_like_vancouver_authors(authors_text):
        return None
    parsed = _parse_vancouver_rest(match.group("rest").strip())
    if not parsed:
        return None
    title, venue_raw, vip, pages_match = parsed
    return {
        "authors": split_authors(authors_text),
        "title": title,
        "venue": _clean_venue(venue_raw),
        "volume": vip.group("vol") if vip else "",
        "issue": (vip.group("issue") or "") if vip else "",
        "pages": _normalize_page_range(pages_match.group("pages")) if pages_match else "",
        "doc_type": _infer_doc_type(text),
    }


def _parse_vancouver_dot(text: str) -> dict | None:
    """无冒号的 Vancouver 格式：“作者列表. 题名. 期刊. 年;卷(期):页”。"""
    split = None
    for match in re.finditer(r"\.\s+", (text or "")[:260]):
        prefix = text[:match.start()].strip()
        if not prefix:
            continue
        if _looks_like_vancouver_authors(prefix):
            rest = text[match.end():].strip()
            if len(rest) >= 10:
                split = (prefix, rest)
            break
    if not split:
        return None
    authors_text, rest = split
    # 前几位作者以逗号分隔、最后一位作者用句点分隔：“Coulombe J, Sawan M. Gervais JF. Title…”
    while True:
        extra = re.match(r"^([A-Z][A-Za-z'’\-]+(?:\s+[A-Z]{1,3}){1,3})\.\s+(?=[A-Z])", rest)
        if not extra or not _looks_like_vancouver_authors(extra.group(1)):
            break
        authors_text = authors_text + ", " + extra.group(1)
        rest = rest[extra.end():].strip()
    parsed = _parse_vancouver_rest(rest)
    if not parsed:
        return None
    title, venue_raw, vip, pages_match = parsed
    # 冒号式参考文献由冒号分支处理；这里要求确实存在期刊/出处，避免误吃普通叙述句里的句点
    if not venue_raw:
        return None
    return {
        "authors": split_authors(authors_text),
        "title": title,
        "venue": _clean_venue(venue_raw),
        "volume": vip.group("vol") if vip else "",
        "issue": (vip.group("issue") or "") if vip else "",
        "pages": _normalize_page_range(pages_match.group("pages")) if pages_match else "",
        "doc_type": _infer_doc_type(text),
    }


def _looks_like_author_segment(seg: str) -> bool:
    """判断 _split_segments 切出的一段是否是作者块（Klein, J., Lorke, M. / & Holleitner, A. W. / Chin A, Paw M）。"""
    s = seg.strip(" ,;&")
    if not s or len(s) > 220:
        return False
    if re.search(r"\bet\s+al\.?$", s, re.I):
        return True
    parts = [p.strip() for p in re.split(r",|\s+&\s+|\s+and\s+", s) if p.strip()]
    if not parts or re.search(r"[a-z]{4,}\s+[a-z]{4,}", s):
        return False
    particles = {"van", "von", "de", "der", "den", "del", "della", "di", "da", "du", "la", "le", "dos", "das"}
    for p in parts:
        if re.fullmatch(r"et\s+al\.?", p, re.I):
            continue
        toks = p.split()
        if not (1 <= len(toks) <= 6):
            return False
        if not all(re.fullmatch(r"[A-Za-z\u00c0-\u024f'’\-\.]+", t) for t in toks):
            return False
        if any(t[:1].islower() and t.lower().strip(".") not in particles for t in toks):
            return False
    return True


ACS_REF_RE = re.compile(
    r"^(?P<authors>(?:[A-Z][A-Za-z'’\-]+,\s*(?:[A-Z]\.\s*){1,4})(?:\s*;\s*[A-Z][A-Za-z'’\-]+,\s*(?:[A-Z]\.\s*){1,4})*)"
    r"\s+(?P<venue>[A-Z][^;]*?)\.\s+(?P<year>(?:19|20)\d{2}),\s*(?P<vol>\d+)"
    r"(?:\s*\((?P<issue>[^)]+)\))?(?:,\s*(?P<pages>\d+(?:\s*[–\-]\s*\d+)?))?", re.I)


def _parse_acs_style(text: str) -> dict | None:
    """ACS 化学期刊风格：“Marks, P. A.; Breslow, R. Nat. Biotechnol. 2007, 25, 84–90.”（常无文章题名）。"""
    m = ACS_REF_RE.match(text.strip())
    if not m:
        return None
    venue = _clean_venue(m.group("venue"))
    if not venue:
        return None
    return {
        "authors": split_authors(m.group("authors")),
        "title": "",
        "venue": venue,
        "volume": m.group("vol") or "",
        "issue": m.group("issue") or "",
        "pages": _normalize_page_range(m.group("pages")) if m.group("pages") else "",
        "doc_type": _infer_doc_type(text),
    }


# MDPI 风格：“作者（分号分隔，逗号接名缩写）. 题名. 期刊缩写 年, 卷, 页.”
# 不能走 ACS 分支（ACS 常无题名，会把整段题名当成期刊名并留下空题名）。
MDPI_AUTHOR_RE = re.compile(
    r"(?P<name>[A-Z][A-Za-z\u00c0-\u024f'’\-]+(?:\s+[A-Za-z\u00c0-\u024f'’\-]+){0,2},\s*"
    r"[A-Z]\.(?:\s*[-–]?\s*[A-Z]\.)*)")
MDPI_YEAR_VOL_RE = re.compile(r"(?P<year>(?:19|20)\d{2}),\s*(?P<vol>[A-Za-z]?\d+[A-Za-z]?)\b")


def _parse_mdpi_style(text: str) -> dict | None:
    """解析 MDPI 风格参考文献；作者用分号分隔，题名在作者之后、期刊之前。"""
    raw = (text or "").strip()
    if raw.count(";") < 1 or not re.search(r"(?:19|20)\d{2},\s*\d+", raw):
        return None
    pos = 0
    authors: list[str] = []
    while True:
        match = MDPI_AUTHOR_RE.match(raw, pos)
        if not match:
            break
        authors.append(match.group("name").strip())
        pos = match.end()
        if raw.startswith(";", pos):
            pos += 1
            while pos < len(raw) and raw[pos] == " ":
                pos += 1
            continue
        if raw.startswith(".", pos):
            pos += 1
            break
        if pos >= len(raw) or raw[pos].isspace():
            # 姓名缩写末尾的句点已被 MDPI_AUTHOR_RE 吸收，后面直接是 “题名”
            break
        return None
    if not authors:
        return None
    rest = raw[pos:].lstrip(" ,.;")
    year_match = None
    for candidate in MDPI_YEAR_VOL_RE.finditer(rest):
        year_match = candidate
    if not year_match:
        return None
    before = rest[:year_match.start()].strip(" ,.;")
    if not before:
        return None
    # ACS 无题名：“Marks, P. A.; Breslow, R. Nat. Biotechnol. 2007, 25, 84–90.”
    # 年份前只有期刊缩写词，没有正常题名里的小写词，不能按 MDPI 处理。
    if not any(tok[:1].islower() for tok in before.split()):
        return None
    # 从年份前倒着取短的、首字母大写的期刊段（如 “Ceram. Int.”“Gels”“Int. J. Mol. Sci.”）。
    # 单个题名末词若是首字母大写可能被一起并入期刊，但题名主体保持完整，不影响后续检索与比对。
    pieces = [p for p in re.split(r"(?<=\.)\s+|\s+", before) if p]
    journal_parts: list[str] = []
    while pieces:
        token = pieces[-1]
        bare = token.strip(".")
        if (len(bare) <= 12 and token[:1].isupper()
                and re.fullmatch(r"[A-Za-z&.\-]+", token)
                and not token.lower().endswith(("ing.", "tion.", "ment."))):
            journal_parts.insert(0, pieces.pop())
            if len(journal_parts) >= 6:
                break
            continue
        break
    if not journal_parts or not pieces:
        title = before
        venue = " ".join(journal_parts) if pieces else ""
    else:
        title = " ".join(pieces).strip(" ,.;")
        venue = " ".join(journal_parts).strip(" ,.;")
    if not title:
        return None
    tail = rest[year_match.end():]
    pages_match = re.match(r"\s*,\s*(?P<pages>[A-Za-z]?\d+(?:\s*[–\-—]\s*[A-Za-z]?\d+)?)", tail)
    pages = _normalize_page_range(pages_match.group("pages")) if pages_match else ""
    return {
        "authors": split_authors("; ".join(authors)),
        "title": title,
        "venue": _clean_venue(venue),
        "volume": year_match.group("vol") or "",
        "issue": "",
        "pages": pages,
        "doc_type": _infer_doc_type(text),
    }


def _parse_author_year_dot(text: str) -> dict | None:
    """“Akai H. 1999. Title. Journal 34: 45-47.”（J. Microbiol. Biotechnol. 等期刊格式）。"""
    m = re.match(r"^(?P<authors>[^.!?]{2,160}?)\.\s+(?P<year>(?:19|20)\d{2})\.\s+(?P<rest>.+)$", text.strip())
    if not m:
        return None
    authors = m.group("authors").strip()
    if not re.match(r"^[A-Z\u00c0-\u024f]", authors) or not re.search(r"[A-Za-z\u00c0-\u024f]", authors):
        return None
    rest = m.group("rest").strip()
    tail = re.match(
        r"^(?P<title>.+?)\.\s+(?P<venue>.+?)\s+(?P<vol>\d+)(?:\s*\((?P<issue>[^)]+)\))?\s*:\s*"
        r"(?P<pages>\d+(?:\s*[–\-]\s*\d+)?)\.?\s*$", rest)
    if not tail:
        return None
    return {
        "authors": split_authors(authors),
        "title": tail.group("title").strip(),
        "venue": _clean_venue(tail.group("venue")),
        "volume": tail.group("vol") or "",
        "issue": tail.group("issue") or "",
        "pages": _normalize_page_range(tail.group("pages")),
        "doc_type": _infer_doc_type(text),
    }


_COMMA_TITLE_TAIL_RE = re.compile(
    r"^(?P<head>.+?)[.?!]\s+(?P<venue>[A-Z][A-Za-z&’'\-]*(?:[,\s]+[A-Za-z&’'\-]+)*),\s*"
    r"(?P<year>(?:19|20)\d{2})\.\s*(?P<vol>[A-Za-z]?\d+)(?:\((?P<issue>[^)]+)\))?\s*:\s*"
    r"(?:p\.?\s*)?(?P<pages>[A-Za-z]?\d+(?:\s*[–\-]\s*[A-Za-z]?\d+)?)\.?")
_COMMA_AUTHOR_TOKEN_RE = re.compile(
    r"^(?:[A-Z][A-Za-z\u00c0-\u024f’'\-]+(?:\s+[A-Z][A-Za-z\u00c0-\u024f’'\-]+)?"
    r"(?:\s+[A-Z]\.(?:\s?-?\s?[A-Z]\.)*)?|et\s+al\.?|and)$")


def _looks_like_comma_authors(text: str) -> bool:
    tokens = [t.strip() for t in re.split(r",|\band\b", text or "") if t.strip()]
    return bool(tokens) and all(_COMMA_AUTHOR_TOKEN_RE.fullmatch(t) for t in tokens)


def _split_comma_authors_title(head: str) -> tuple[str, str]:
    """“Liu T., et al., Title”“Zhang D., Rong Z., and Ji Q., Title”：取最后一个合法作者/题名切分点。"""
    best = (-1, "", "")
    for m in re.finditer(r",\s+", head):
        left, right = head[:m.start()], head[m.end():]
        if len(right) < 8 or not re.match(r"[A-Z\u00c0-\u024f]", right):
            continue
        if _looks_like_comma_authors(left):
            best = (m.end(), left, right)
    return (best[1], best[2]) if best[0] >= 0 else ("", head)


def _parse_comma_title_style(text: str) -> dict | None:
    """“作者, 题名. 期刊, 年. 卷(期): p. 页码.”（Emerald/PLOS 等常见格式）。"""
    m = _COMMA_TITLE_TAIL_RE.match((text or "").strip())
    if not m or ";" in m.group("head"):
        return None
    authors, title = _split_comma_authors_title(m.group("head").strip())
    if not authors or not title:
        return None
    return {
        "authors": split_authors(authors),
        "title": title.strip(" ,.;"),
        "venue": _clean_venue(m.group("venue")),
        "volume": m.group("vol") or "",
        "issue": m.group("issue") or "",
        "pages": _normalize_page_range(m.group("pages")),
        "doc_type": _infer_doc_type(text),
    }


def _parse_other(text: str) -> dict:
    comma = _parse_comma_title_style(text)
    if comma:
        return comma
    ayd = _parse_author_year_dot(text)
    if ayd:
        return ayd
    mdpi = _parse_mdpi_style(text)
    if mdpi:
        return mdpi
    acs = _parse_acs_style(text)
    if acs:
        return acs
    vancouver = _parse_vancouver_colon(text)
    if vancouver:
        return vancouver
    quoted = _parse_quoted_other(text)
    if quoted:
        return quoted
    vancouver_dot = _parse_vancouver_dot(text)
    if vancouver_dot:
        return vancouver_dot
    apa = re.search(r"\((?:19|20)\d{2}[a-z]?\)\.?", text)
    volume = issue = pages = ""
    after = _remove_urls(text[apa.end():]).strip(" .;,") if apa else ""
    if apa and apa.start() < 200 and after:                 # 著者-出版年：作者 (年). 题名. 出处；年份后必须有题名内容
        authors_text = text[:apa.start()]
        tail = _match_apa_tail(after)
        if tail:
            before = after[:tail.start()].strip(" ,;.")
            title, venue_raw = _split_title_venue(before)
            volume = tail.group("vol") or ""
            issue = tail.group("issue") or ""
            pages = _normalize_page_range(tail.group("pages"))
        else:
            title, venue_raw = _split_title_venue(after)
            page_match = PAGES_WORD_RE.search(after)
            if page_match:
                pages = _normalize_page_range(page_match.group("pages"))
    else:
        segments = _split_segments(text)
        # 作者块可能被 “Surname, J., Surname, K. & Surname, L. W.” 里的逗号/与号切成多段
        author_end = 0
        while author_end < len(segments) - 1 and _looks_like_author_segment(segments[author_end]):
            author_end += 1
        if author_end:
            authors_text = ", ".join(segments[:author_end])
            rest = segments[author_end:]
        else:
            authors_text = segments[0] if len(segments) > 1 else ""
            rest = segments[1:]
        if len(rest) > 1 and YEAR_ONLY_RE.match(rest[0].strip()):
            # ACL Anthology：“作者. 2018. 题名. In 会议, pages ...” 年份被切成独立一段
            venue_idx = next((i for i, seg in enumerate(rest) if re.match(r"^In\s+", seg)), None)
            if venue_idx is not None:
                title = _join_segments(rest[1:venue_idx]) if venue_idx > 1 else ""
                venue_raw = rest[venue_idx]
            elif len(rest) >= 2:
                title = rest[1] if len(rest) > 1 else ""
                venue_raw = rest[2] if len(rest) > 2 else ""
            else:
                title = rest[0] if rest else ""
                venue_raw = ""
        else:
            title = rest[0] if len(rest) > 0 else ""
            venue_raw = rest[1] if len(rest) > 1 else ""
            # “Front. Vet. Sci. 7 …” 被句点切成多段：把连续的期刊缩写段合并回出处
            j = 2
            while j < len(rest) and re.fullmatch(r"[A-Z][A-Za-z]{0,8}", rest[j].strip()):
                venue_raw = (venue_raw + ". " if venue_raw else "") + rest[j].strip()
                j += 1
            editor_venue = _editor_book_venue(text)
            if editor_venue:
                venue_raw = editor_venue
            elif not venue_raw:
                title = re.sub(r",\s*(?:19|20)\d{2}[a-z]?\s*$", "", title).strip()
        vip = (YEAR_COLON_VOL_SEMI_PAGES_RE.search(text)
               or VOL_ISSUE_PAGES_RE.search(text))
        pages_match = PAGES_WORD_RE.search(text) or vip
        volume = vip.group("vol") if vip else ""
        issue = (vip.group("issue") or "") if vip else ""
        pages = _normalize_page_range(pages_match.group("pages")) if pages_match else ""
    venue_text = re.sub(r"^In\s+", "", (venue_raw or "").strip(), flags=re.I)
    # 出处末尾的 “年: 卷; 页码” 已经单独解析，不能继续留在期刊名里
    venue_text = re.sub(
        r"\s+(?:19|20)\d{2}\s*:\s*[A-Za-z]?\d{1,4}(?:\s*\([^)]{1,12}\))?\s*;\s*"
        r"[A-Za-z]?\d+(?:\s*[-–—]\s*[A-Za-z]?\d+)?\s*\.?$", "", venue_text).strip()
    venue_text = re.split(r",\s*(?:\d|pages|vol|pp|" + MONTH_YEAR_RE.pattern + r")", venue_text, flags=re.I)[0].strip()
    title, volume = _strip_title_notes(title, volume)
    return {
        "authors": split_authors(authors_text),
        "title": title.strip(),
        "venue": _clean_venue(venue_text),
        "volume": volume,
        "issue": issue,
        "pages": pages,
        "doc_type": _infer_doc_type(text),
    }


def _strip_title_notes(title: str, volume: str = "") -> tuple[str, str]:
    """去掉 APA 题名末尾的学位论文类型标注和 “(Vol. N)”。"""
    value = (title or "").strip()
    value = re.sub(r"\s*\[(?:Unpublished\s+)?(?:doctoral|master['’]?s?|ph\.?d\.?)[^\]]*\]\s*$",
                   "", value, flags=re.I).strip()
    match = re.search(r"\s*\(Vol\.\s*(\d+)\)\s*$", value, flags=re.I)
    if match:
        volume = volume or match.group(1)
        value = value[:match.start()].strip()
    return value, volume


def _infer_doc_type(text: str) -> str:
    """从 APA/IEEE 描述里推断文献类型，仅用于判断 Crossref 是否覆盖这类文献。"""
    if re.search(r"\[(?:Unpublished\s+)?(?:doctoral|master['’]?s?|ph\.?d\.?)[^\]]*(?:thesis|dissertation)[^\]]*\]"
                 r"|\b(?:unpublished\s+)?(?:doctoral|master['’]?s?)\s+(?:thesis|dissertation)\b"
                 r"|\b(?:ph\.?d\.?\s+)?dissertation\b", text or "", flags=re.I):
        return "D"
    if re.search(r"(?:University Press|Press|Publishing|Publications|Publishers|Books)\s*\.?\s*$",
                 (text or "").strip(), flags=re.I) or re.search(r"\(Vol\.\s*\d+\)", text or "", flags=re.I):
        return "M"
    return ""


def _next_looks_like_surname(text: str, pos: int) -> bool:
    """句点后是 “Surname,”/“Surname.” 或 “P. Surname” 时，前面的单个大写字母是名字首字母。"""
    return bool(re.match(r"\s*(?:[A-Z]\.\s*)*[A-Z\u00c0-\u024f][A-Za-z\u00c0-\u024f'’\-]+"
                         r"(?=\s*(?:[,.;&]|\band\b|$))", text[pos:]))


def _split_segments(text: str) -> list[str]:
    """按 “. / ? / ! + 空格” 切分，跳过人名首字母（“K. He”）和缩写。"""
    # 中文 APA/GB/T 常见 “标题.期刊名” 之间没有空格（如 “研究.心理科学”）；
    # 先补一个空格再切分，否则期刊名会被粘进题名，后续检索和比对都用错词。
    text = re.sub(r"(?<=[\u4e00-\u9fff])[.．](?=[\u4e00-\u9fff])", ". ", text or "")
    segments, start = [], 0
    for m in re.finditer(r"(\.|\?|!)\s+", text):
        end = m.start()
        if m.group(1) == ".":
            token = re.search(r"(\S+)$", text[start:m.start()])
            word = token.group(1) if token else ""
            if re.fullmatch(r"[A-Z]|[A-Z]\.[A-Z]|[A-Z][a-z]?\.[A-Z]|[A-Z](?:[.-]+[A-Z])+\.?", word):
                # 单个大写字母可能是名字缩写（K. He / Zemel, R. S.），也可能是作者结尾（Bala, K. Title）
                if re.fullmatch(r"[A-Z]", word):
                    next_is_initial = bool(re.match(r"^[A-Z]\.(?:[,;]|\s|$)", text[m.end():]))
                    if next_is_initial or _next_looks_like_surname(text, m.end()):
                        continue
                    end = m.end(1)      # 作者末尾的首字母缩写保留句点：“Bala, K.”
                else:
                    continue
            elif word.lower() in ABBREVIATIONS - {"al"}:
                continue
        elif m.group(1) in "?!":
            end = m.end(1)
        segments.append(text[start:end].strip())
        start = m.end()
    tail = text[start:].strip().rstrip(".")
    if tail:
        segments.append(tail)
    return [seg for seg in segments if seg]


# ---------------------------------------------------------------------------
# 作者
# ---------------------------------------------------------------------------

def _strip_terminal_dot(name: str) -> str:
    """去掉作者条目末尾的句点，但保留 “He, K.” 这类首字母缩写后面的点。"""
    value = (name or "").strip(" ,，;；")
    if value.endswith(".") and not re.fullmatch(r"[A-Z]\.", value) and not re.search(r"[,，\s][A-Z]\.$", value):
        value = value[:-1].rstrip()
    return value


def _looks_like_surname(part: str) -> bool:
    if not part or len(part) > 60 or re.search(r"\d", part):
        return False
    if re.search(r"[.。]", part):                            # 排除 “K. He” 这种名在前
        return False
    if re.search(r"\s[´¨¸˙]?[A-Z\u00c0-\u024f](?:-?[A-Z\u00c0-\u024f])*\.?$", part):
        return False                                        # 排除 GB/T “HE K”“ZHANG X”、温哥华 “Zheng C-Y”
    return bool(re.search(r"[^\W\d_]", part, re.UNICODE)) and bool(
        re.fullmatch(r"[\w\s'’\-\u00a8\u00b4\u00b8\u00c0-\u024f\u02c6\u02dc]+", part, re.UNICODE))


def _looks_like_given(part: str) -> bool:
    if not part or len(part) > 60 or re.search(r"\d", part):
        return False
    if not re.match(r"^[A-Z\u00c0-\u024f]", part):
        return False
    if not re.fullmatch(r"[A-Za-z\u00a8\u00b4\u00b8\u00c0-\u024f\u02c6\u02dc'’\-.\s]+", part):
        return False
    tokens = part.split()
    # “Kaya A”“An T”：姓 + 无点缩写的温哥华写法，不是“姓, 名”里的名；
    # 保留 APA 的 “Alexander C.” 这类“完整名 + 中间名缩写（带点）”。
    if (len(tokens) > 1 and _is_initials(tokens[-1]) and "." not in tokens[-1]
            and not _is_initials(tokens[0])):
        return False
    # “Tong Zhang” 是两个完整单词，更像另一位作者的 “名 姓”，不是名字缩写
    full_words = [w for w in tokens if re.fullmatch(r"[A-Z][a-z\u00c0-\u024f'’\-]{2,}", w)]
    return len(full_words) <= 1


def _looks_like_standalone_author(part: str) -> bool:
    """成对作者表末尾多出来的单个作者：“L. Sundararajan”或机构名。"""
    if not part or re.search(r"\d", part):
        return False
    if re.match(r"^(?:[A-Z]\.\s*)+(?:[a-z]+\s+)*[A-Z][\w'’\-]+(?:\s+[A-Z][\w'’\-]+)*$", part):
        return True
    if "." in part:
        return False
    words = part.split()
    return (len(words) >= 2 and bool(re.match(r"^[A-Z]", part)) and bool(re.search(r"[a-z]", part))
            and all(re.fullmatch(r"[A-Za-z\u00c0-\u024f'’\-]+", w) for w in words))


def _looks_like_full_name(part: str) -> bool:
    """“Jianpeng Cheng”/“T. Schick”/“´Eric Thibodeau-Laufer” 这种 名 姓 连续写法。"""
    part = (part or "").strip()
    if not part or "," in part or re.search(r"\d", part):
        return False
    tokens = part.split()
    if len(tokens) < 2:
        return False
    if not re.fullmatch(r"[A-Z\u00c0-\u024f][\w\u00c0-\u024f'’\-]+", tokens[-1]):
        return False
    particles = {"van", "von", "de", "der", "la", "le", "da", "di", "du", "del", "della", "den"}
    if all(token.lower() in particles for token in tokens[:-1]):
        return False           # “de Diego-Cordero”/“van der Berg” 是复姓，不是 名 姓
    for token in tokens[:-1]:
        if token.lower() in particles:
            continue
        if re.fullmatch(r"(?:[A-Z]\.\s*){1,3}", token + " "):
            continue
        if re.fullmatch(r"[´¨¸]?(?:[A-Z\u00c0-\u024f]\.?|[A-Z\u00c0-\u024f][\w\u00c0-\u024f'’\-]+)", token):
            continue
        return False
    return True


def _split_paired_full_names(pieces: list[str]) -> list[str]:
    """把 “姓, 名, 姓, 名” 成对写法还原成作者列表；不是这种写法时返回空列表。"""
    if len(pieces) < 2:
        return []
    if all(_looks_like_full_name(piece) for piece in pieces):
        return pieces          # “Jianpeng Cheng, Li Dong, Mirella Lapata” 不是成对写法

    def pair(seq: list[str]) -> list[str]:
        if len(seq) % 2:
            return []
        result = []
        for i in range(0, len(seq), 2):
            if not _looks_like_surname(seq[i]) or not _looks_like_given(seq[i + 1]):
                return []
            result.append(f"{seq[i]}, {seq[i + 1]}")
        return result

    paired = pair(pieces)
    if paired:
        return paired
    if len(pieces) >= 3 and len(pieces) % 2 == 1 and _looks_like_standalone_author(pieces[-1]):
        paired = pair(pieces[:-1])
        if paired:
            return paired + [pieces[-1]]
    return []


def split_authors(text: str) -> list[str]:
    text = (text or "").strip()
    # “Cite this article: Park S-J, Chae S ...”：期刊引用格式的前缀不是作者
    text = re.sub(r"^(?:Cite\s+this\s+article(?:\s+as)?|Please\s+cite\s+this\s+article\s+as)\s*:?\s*",
                  "", text, flags=re.I).strip()
    # 作者表末尾常粘着出版年：“Afonso, J.S., Bruce, M., ..., 2020.” / “... Samaj J (2020)”；年份不是作者
    text = re.sub(r"[,，]\s*(?:1[5-9]|20)\d{2}[a-z]?\.?\s*$", "", text).strip()
    text = re.sub(r"\s*[（(](?:1[5-9]|20)\d{2}[a-z]?[)）]\s*$", "", text).strip()
    # 编著者标记 “(Eds.)”“(ed.)” 不是作者名的一部分
    text = re.sub(r"\s*[（(]\s*(?:eds?|editors?)\.?\s*[)）]\.?\s*$", "", text, flags=re.I).strip()
    text = re.sub(r"[,，]?\s*(?:et\s+al\.?|等)\s*$", "", text)
    if not text:
        return []
    # 省略号（… / ... / APA 的 “. . .”）代表中间还有作者，不能把它粘到相邻作者名上
    text = re.sub(r"[,，]?\s*(?:(?:\.\s*){3,}|…)\s*(?:&\s*)?", ", ", text)
    # MDPI/ACS 等格式用分号分隔作者，作者内部用逗号（"Kaim, U.; Labus, K."）：
    # 必须在按逗号拆之前按分号拆，否则姓和名缩写会被当成两位作者。
    if re.search(r"[;；]", text):
        out = []
        for part in re.split(r"[;；]", text):
            value = re.sub(r"^(?:,|and|&)\s*", "", part.strip(), flags=re.I).strip(" ,，")
            value = _strip_terminal_dot(value)
            if value and not re.fullmatch(r"et\s+al\.?|等人?", value, re.I) and not re.fullmatch(r"[\s.,，;；…&]+", value):
                out.append(value)
        return out
    # “Surname, A. B., Surname, C. & Surname, D. E.”：按 (姓, 名缩写) 对切，避免把每个逗号都当作者分隔。
    # 混有完整姓名作者（“Bates, D., Mächler, M., Ben Bolker & Walker, S.”）时，
    # 把成对作者间夹着的独立作者保留下来，而不是整段退回按逗号硬拆。
    pair_matches = list(APA_AUTHOR_PAIR_RE.finditer(text))
    first_prefix = text[:pair_matches[0].start()].strip(" ,，") if pair_matches else ""
    # 只有作者表从成对写法开头（或开头是一个完整姓名作者）时才按成对作者解析；
    # “K. He, X. Zhang”里的 “He, X.” 是跨作者的假成对，必须走下面的常规拆分。
    if pair_matches and (not first_prefix or _looks_like_full_name(first_prefix)):
        combined: list[str] = []
        pos = 0
        aligned = True

        def add_gap(gap: str) -> bool:
            # 成对作者间只允许夹着“完整姓名/机构作者”；若夹着裸缩写、粒子或残片，
            # 说明成对正则在作者表中间错位（如 “Prasad, T. N. V. K. V.” 只吃 4 组缩写），
            # 交给下面的常规拆分处理，避免把残片当成新作者。
            raw = re.sub(r"\bet\s+al\.?", "", gap or "", flags=re.I)
            items = re.split(r"[,，]|\s+&\s+|\s+\band\b\s+", raw)
            for item in items:
                value = item.strip(" ,，;；&").strip()
                value = re.sub(r"^(?:and|&)\s+", "", value, flags=re.I).strip(" ,，;；&")
                if not value or re.fullmatch(r"et\s+al\.?|and|&", value, re.I):
                    continue
                value = _strip_terminal_dot(value)
                if not (_looks_like_full_name(value) or _looks_like_standalone_author(value)):
                    return False
                combined.append(value)
            return True

        for m in pair_matches:
            gap = text[pos:m.start()]
            surname_prefix = ""
            # “..., and Ranjith Santhosh Kumar, D. S.”：and 后面的全名是当前成对作者的完整名字前缀，
            # 不是另一位独立作者（与 “Ben Bolker & Walker, S.” 里有 & 分隔的情况不同）。
            m_and = re.search(r"(?:^|[,，]\s*)and\s+"
                              r"([A-Z][A-Za-z\u00c0-\u024f'’\-]+(?:\s+[A-Z][A-Za-z\u00c0-\u024f'’\-]+)*)\s*$",
                              gap)
            if m_and and _looks_like_full_name(m_and.group(1)):
                surname_prefix = m_and.group(1)
                gap = gap[:m_and.start()] if m_and.start() > 0 else ""
            if not add_gap(gap):
                aligned = False
                break
            surname = f"{surname_prefix} {m.group('surname')}".strip()
            combined.append(f"{surname}, {m.group('initials').strip()}")
            pos = m.end()
        if aligned:
            aligned = add_gap(text[pos:])
        if aligned and combined:
            return combined
    # “..., and Last”“A and B”统一成逗号分隔，但不动 “Sand” 这类单词内部的 and
    text = re.sub(r"\s*&\s*", ", ", text)
    text = re.sub(r",?\s+\band\b\s+", ", ", text, flags=re.I).strip(" ,，;；")
    if has_cjk(text):
        parts = re.split(r"[,，、;；]", text)
        return [_strip_terminal_dot(p.strip()) for p in parts
                if p.strip() and not re.fullmatch(r"等+人?|et\s+al\.?", p.strip(), re.I)]
    pieces = [_strip_terminal_dot(p.strip()) for p in re.split(r"[,，]", text)
              if p.strip() and not re.fullmatch(r"[\s.,，;；…&]+", p.strip())]
    paired = _split_paired_full_names(pieces)
    if paired:
        return paired
    parts = re.split(r"[,，;；]|\s+and\s+|\s*&\s*", text)
    out = []
    for part in parts:
        value = _strip_terminal_dot(part.strip())
        if value and not re.fullmatch(r"et\s+al\.?|等人?", value, re.I) and not re.fullmatch(r"[\s.,，;；…&]+", value):
            out.append(value)
    # 温哥华作者表里偶见“Thompson, A”被逗号拆成姓和单字母缩写两段，合并回一位作者
    if len(out) >= 3 and sum(1 for p in out if _looks_like_vancouver_author(p)) >= 2:
        merged: list[str] = []
        for piece in out:
            if (merged
                    and re.fullmatch(r"[A-Z\u00c0-\u024f][A-Za-z\u00c0-\u024f'’\-]+", merged[-1])
                    and re.fullmatch(r"[A-Z\u00c0-\u024f]\.?", piece)
                    and _looks_like_vancouver_author(f"{merged[-1]} {piece}")):
                merged[-1] = f"{merged[-1]} {piece}"
                continue
            merged.append(piece)
        out = merged
    return _drop_trailing_title_pieces(out)


# 温哥华格式“姓 名缩写”（“Spyrou G”“Zheng C-Y”“Güzen SA”“Alca´zar R”“Gingeras TRJB”）
_VANCOUVER_WORD = r"[A-Z\u00c0-\u024f][\w\u00c0-\u024f'’\-\u00a8\u00b4\u00b8\u02c6\u02dc]*"
_VANCOUVER_INITIALS = r"[´¨¸˙]?[A-Z\u00c0-\u024f](?:\.?[A-Z\u00c0-\u024f.\-−–]*){0,5}\.?"
_VANCOUVER_AUTHOR_RE = re.compile(
    r"^(?:" + _APA_PARTICLE + r"\s+){0,2}" + _VANCOUVER_WORD
    + r"(?:\s+" + _APA_PARTICLE + r"\s+" + _VANCOUVER_WORD + r")?"
    r"\s+" + _VANCOUVER_INITIALS + r"$")
_NAME_SUFFIX_RE = re.compile(r"^(?:Jr|Sr|2nd|3rd|4th|II|III|IV)\.?$", re.I)


def _looks_like_vancouver_author(piece: str) -> bool:
    """判断温哥华作者片段；比严格正则更宽容 PDF 断行把姓/名拆开的情况
    （“Wolp ert M”“Kor ten V”“Ursache AM, Charles McCoy D”“Kohl HW 3rd”）。
    题名残片（“Disulfidptosis”“Sizing Up Extracellular DNA”）没有合法尾部缩写，仍会被丢弃。"""
    if _VANCOUVER_AUTHOR_RE.match(piece):
        return True
    tokens = piece.split()
    while tokens and _NAME_SUFFIX_RE.fullmatch(tokens[-1]):
        tokens.pop()
    if len(tokens) < 2 or not tokens[0][:1].isupper():
        return False
    last = tokens[-1]
    if re.fullmatch(r"[´¨¸˙]?[A-Z\u00c0-\u024f]\.?", last):
        return True                                           # 单字母缩写：Wolp ert M / Charles McCoy D
    if len(tokens) >= 3 and re.fullmatch(r"[A-Z\u00c0-\u024f]{3,4}\.?", last):
        return False                                          # “Sizing Up … DNA”：多词+3/4 位全大写更像题名
    if re.fullmatch(r"[´¨¸˙]?[A-Z\u00c0-\u024f](?:\.?[A-Z\u00c0-\u024f.\-−–]*){0,5}\.?", last):
        return True                                           # 复姓/断词 + 1–4 位缩写：Laparra Llopis JM
    if re.fullmatch(r"[A-Z\u00c0-\u024f]{2,}[a-z]{1,4}", last):
        return True                                           # 缩写粘连期刊缩写：Lynd LDJPo
    return False


def _drop_trailing_title_pieces(pieces: list[str]) -> list[str]:
    """温哥华作者表末尾常粘进题名首词（“... Duan S, Disulfidptosis”“... Law MR, Policy”）：
    前面至少已有 2 位作者时，只丢掉末尾明显不像作者（无尾部名缩写）的题名片段。
    PDF 断词造成的 “Wolp ert M”“Charles McCoy D”“Van Der Leeden M”等仍保留为作者。"""
    if len(pieces) < 3:
        return pieces
    vancouver = sum(1 for piece in pieces if _looks_like_vancouver_author(piece))
    if vancouver < 2:
        return pieces
    end = len(pieces)
    while end > 1 and not _looks_like_vancouver_author(pieces[end - 1]):
        end -= 1
    return pieces[:end]


def author_surname(name: str) -> str:
    """从一个作者名中取姓氏，兼容各种写法：

        "K. He" / "Kaiming He"     → He        （名在前）
        "HE K" / "He K" / "LeCun Y" → HE / He / LeCun（GB/T、Vancouver：姓在前，名缩写在后）
        "HE Kaiming"               → HE         （全大写的是姓）
        "He, K."                   → He         （APA：逗号前是姓）
        "van der Maaten L"         → van der Maaten
        "张三"                      → 张三       （中文姓名整体比较）
    """
    name = (name or "").strip().strip(",.").strip()
    name = re.sub(r"[,\s]+(?:Jr|Sr|2nd|3rd|4th|II|III|IV)\.?$", "", name, flags=re.I)   # “Peebles P Z Jr”“Rizzo JF 3rd”“Smith, J., Jr.”
    name = re.split(r"\.\s+[“\"'‘]", name)[0]                       # “Guy E Blelloch. “Prefix Sums…”：去掉误并进来的题名
    if not name:
        return ""
    if has_cjk(name):
        return re.sub(r"\s+", "", name)
    if "," in name:
        return name.split(",")[0].strip()
    compact = re.sub(r"[\s.]", "", name)
    if re.fullmatch(r"[A-Z](?:-?[A-Z]){1,3}", compact) and not re.search(r"[AEIOU]", compact):
        return ""                                             # “X-D”“S-J”“X.-K.” 只有名缩写，没有姓氏
    tokens = name.replace(".", ". ").split()
    if not tokens:
        return ""
    if len(tokens) == 1 and re.fullmatch(r"(?:[A-Z]{2,3}|[A-Z]-[A-Z])\.?", tokens[0]) \
            and not re.search(r"[AEIOU]", tokens[0]):
        return ""                                             # “Y-L”“BN”“ML” 只有名缩写，没有姓氏；HE/XU 是姓氏
    if len(tokens) >= 2:
        caps_word = re.fullmatch(r"[A-Z][A-Z'’\-]+", tokens[0]) is not None
        if caps_word and all(_is_initials(t) for t in tokens[1:]):
            return tokens[0]                                  # GB/T：HE K、LECUN Y、WU JH
        if _is_initials(tokens[-1]) and not _is_initials(tokens[0]):
            k = len(tokens)
            while k > 1 and _is_initials(tokens[k - 1]):
                k -= 1
            return " ".join(tokens[:k])                       # He K、Smith JA、van der Maaten L
        if caps_word and not tokens[-1].isupper():
            return tokens[0]                                  # HE Kaiming
    return tokens[-1]                                         # K. He、Kaiming He


def _is_initials(token: str) -> bool:
    # 支持 “K”“JA”“J.A.”“X-D”“X.-K.”“Á”“Ö”“C-Y” 这类名缩写（含变音符；连字符缩写不能当姓氏）
    text = (token or "").strip()
    if not text or len(text) > 12:
        return False
    letters = [c for c in text if c.isalpha()]
    if not letters or not all(c.isupper() for c in letters):
        return False
    return all(c.isalpha() or c in ".-−–" or unicodedata.category(c).startswith("M") for c in text)
