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

import re

from ..models import Line, Location, Reference
from .text import ABBREVIATIONS, TextStream, has_cjk

# “1.” 后面接作者名：拉丁字母（含 Ø、Ł、É 等带符号字母，以及 van、de 等小写姓氏前缀）、汉字或引号；
# 不接数字（续行开头的 “2. 2019” 不是新条目）。是否真的切分还要看编号是否接续、行首是否对齐（_split_entries）
REF_START_RE = re.compile(r"^\[(\d{1,3})\]\s*|^(\d{1,3})\.\s+(?=[A-Za-z\u00c0-\u024f\u4e00-\u9fff\"“‘'])")
# GPT-3 等使用字母数字标签：“[ADG+16]”“[BCV13]”“[RWC+19]”。必须带数字，避免把 “[J]” 当标签
ALNUM_REF_RE = re.compile(r"^\[([A-Za-z][A-Za-z0-9+.\-]*\d[A-Za-z0-9+.\-]*)\]\s+")
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s,;，；]+", re.I)
ARXIV_RE = re.compile(r"arXiv[:\s]*(\d{4}\.\d{4,5})", re.I)
YEAR_RE = re.compile(r"\b(?:19|20)\d{2}(?=[a-z]?\b)")         # 也认 “2020b”（著者-出版年制同一作者同年多篇）
MAX_YEAR = 2030                                   # 晚于此的四位数（“374(2065)” 的期号）不是出版年
CJK_START_RE = re.compile(r"^[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
OLD_YEAR_RE = re.compile(r"\b(?:1[5-9]|20)\d{2}(?=[a-z]?\b)")
# GB/T 7714 文献类型标识：J 期刊、C 会议论文集、M 专著、D 学位论文、R 报告、S 标准、P 专利、N 报纸、
# A 析出文献、G 汇编、Z 其他、EB 电子公告、DB 数据库、CP 计算机程序，可带 /OL（联机）
GBT_TYPE_RE = re.compile(r"\[(?P<type>J|C|M|D|R|S|P|N|A|G|Z|EB|DB|CP)(?:/OL)?\]")
VOL_ISSUE_PAGES_RE = re.compile(
    r"(?P<vol>\d{1,4})\s*(?:\((?P<issue>[^)]{1,12})\))?\s*:\s*(?P<pages>[A-Za-z]?\d+(?:\s*[-–—]\s*[A-Za-z]?\d+)?)")
# APA 作者表以 “姓, 名缩写.” 开头；IEEE 以名缩写开头（“K. He, X. Zhang”），两者都含 “, X.”，只能看开头
APA_AUTHORS_RE = re.compile(r"\s*(?:[a-z]+\s+)*[A-Z][\w'’\-]+(?:\s+[a-z]+)*,\s*(?:[A-Z]\.\s*-?)+")
PAGES_WORD_RE = re.compile(r"(?:pages?|pp\.?)\s*(?P<pages>\d+\s*[-–]\s*\d+)", re.I)


def parse_references(lines: list[Line]) -> list[Reference]:
    entries, numbered = _split_entries([ln for ln in lines if ln.kind == "references"])
    refs = []
    for i, entry in enumerate(entries, start=1):
        stream = TextStream.from_lines(entry)
        m = (REF_START_RE.match(stream.text) or ALNUM_REF_RE.match(stream.text)) if numbered else None
        label = (m.group(1) or m.group(2)) if m else str(i)
        ref = parse_reference(stream.text, label, stream.locate(0, len(stream.text)), first_year=not numbered)
        ref.numbered = numbered
        refs.append(ref)
    return refs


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
        # “1.” 形式：编号行的左边界（续行通常悬挂缩进，缩进的 “2. In Proceedings” 不是新条目）
        splits = _column_splits(lines)
        starts: dict[tuple[int, int], float] = {}
        for ln in lines:
            m = REF_START_RE.match(ln.text)
            if m and m.group(2) is not None:
                key = _column_index(ln, splits)
                starts[key] = min(starts.get(key, ln.bbox[0]), ln.bbox[0])
        entries: list[list[Line]] = []
        last = 0
        for ln in lines:
            m = REF_START_RE.match(ln.text)
            if m:
                n = int(m.group(1) or m.group(2))
                key = _column_index(ln, splits)
                # 编号右对齐时 “1.” 比 “10.” 靠右约一个数字宽；续行的悬挂缩进则在 1.5 个字宽以上
                flush = ln.bbox[0] - starts.get(key, ln.bbox[0]) < 1.2 * max(ln.size, 6)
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
    previous_key = None
    for ln, starts in zip(lines, flush):
        key = key_of(ln)
        if starts and entries:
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


def parse_reference(raw: str, label: str, location: Location, first_year: bool = False) -> Reference:
    """解析一条参考文献。first_year：著者-出版年制（年份紧跟著者，如 “达尔文. 1896. …译. 1996.”）取第一个年份，
    顺序编码制（年份在出处中，如 “期刊, 2020, 36(12)”）取最后一个。"""
    body = ALNUM_REF_RE.sub("", REF_START_RE.sub("", raw)).strip()
    # PDF 常在 DOI 中间插入空格：“10. 1109/TAP.2005.861541”“10.1038/ nature14539”
    body = re.sub(r"\b(10\.)\s*(\d{4,9})\s*/\s*", r"\1\2/", body)
    body = re.sub(r"(10\.\d{4,9}/)\s+(?=\S)", r"\1", body)
    # DOI 中间的空格：“10.1109/TAP. 2010.2041144”“10.1109/LGRS.2022. 3186283”
    # 以及 “10.1016/j.heliyon. 2022.e12657”（后半段是 e 编号）、“10.1073/pnas .1420441111”
    body = re.sub(r"\b(10\.\d{4,9}/[^\s]+?)\s+(?=\d{1,4}[.\-](?:\d|e\d)|\.\d|\d{5,})", r"\1", body)
    doi_m = DOI_RE.search(body)
    doi = doi_m.group(0).rstrip(".").lower() if doi_m else ""
    arxiv_m = ARXIV_RE.search(body)
    without_doi = re.sub(r"\s*(?:DOI|doi)\s*[:：]?\s*$", "", DOI_RE.sub("", body).strip())
    # arXiv 编号（“arXiv:2006.14799” 里的 2006）、网址中的数字、页码范围（“pages 1877–1901”）不是出版年
    # 著者-出版年制的年份紧跟著者，古籍、旧版书可以早于 1900；顺序编码制取最后一个年份，只认 19xx、20xx（避免把页码当年份）
    year_re = OLD_YEAR_RE if first_year else YEAR_RE
    cleaned = re.sub(r"https?://\S+|www\.\S+|\b\d{4}\.\s?\d{4,5}(?:v\d+)?\b|\b\d+\s*[–—-]\s*\d+\b"
                     r"|arXiv\s*[–—-]\s*\d+"            # “pp. arXiv–2008”：arXiv 编号残片，不是年份
                     r"|(?<=\d)\s*\(\s*\d+\s*\)",          # 卷（期）里的期号：“374(2065)” 去掉 “(2065)”，“2016(4)” 保留年份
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
    return "" if VENUE_YEAR_RE.match(value) or VENUE_URL_RE.match(value) else value


def _parse_gbt(text: str) -> dict:
    m = GBT_TYPE_RE.search(text)
    before, after = text[:m.start()].strip(), text[m.end():].strip()
    # 作者与题名之间是最后一个 “. ”（英文作者以 “et al.” 或姓名首字母结尾，中文作者后是 “.” 或 “．”）
    cut = max(before.rfind(". "), before.rfind("．"), before.rfind("。"))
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


def _parse_other(text: str) -> dict:
    apa = re.search(r"\((?:19|20)\d{2}[a-z]?\)\.?", text)
    if apa and apa.start() < 200:                            # 著者-出版年：作者 (年). 题名. 出处
        authors_text = text[:apa.start()]
        segments = _split_segments(text[apa.end():])
        title = segments[0] if segments else ""
        venue_raw = segments[1] if len(segments) > 1 else ""
    else:
        segments = _split_segments(text)
        authors_text = segments[0] if len(segments) > 1 else ""
        title = segments[1] if len(segments) > 1 else ""
        venue_raw = segments[2] if len(segments) > 2 else ""
    venue = re.split(r",\s*(?:\d|pages|vol|pp)", re.sub(r"^In\s+", "", venue_raw).strip(), flags=re.I)[0].strip()
    vip = VOL_ISSUE_PAGES_RE.search(text)
    pages_m = PAGES_WORD_RE.search(text) or vip
    return {
        "authors": split_authors(authors_text),
        "title": title.strip(),
        "venue": _clean_venue(venue),
        "volume": vip.group("vol") if vip else "",
        "issue": (vip.group("issue") or "") if vip else "",
        "pages": re.sub(r"\s+", "", pages_m.group("pages")).replace("–", "-") if pages_m else "",
        "doc_type": "",
    }


def _split_segments(text: str) -> list[str]:
    """按 “. ” 切分，跳过人名首字母（“K. He”）和缩写。"""
    segments, start = [], 0
    for m in re.finditer(r"\.\s+", text):
        token = re.search(r"(\S+)$", text[start:m.start()])
        word = token.group(1) if token else ""
        if re.fullmatch(r"[A-Z]|[A-Z]\.[A-Z]|[A-Z][a-z]?\.[A-Z]|[A-Z](?:[.-]+[A-Z])+\.?", word) \
                or word.lower() in ABBREVIATIONS - {"al"}:
            continue
        segments.append(text[start:m.start()].strip())
        start = m.end()
    tail = text[start:].strip().rstrip(".")
    if tail:
        segments.append(tail)
    return segments


# ---------------------------------------------------------------------------
# 作者
# ---------------------------------------------------------------------------

def split_authors(text: str) -> list[str]:
    text = re.sub(r"[,，]?\s*(?:et\s+al\.?|等)\s*$", "", (text or "").strip())
    if "&" in text or APA_AUTHORS_RE.match(text):              # APA：“He, K., & Sun, J.”
        parts = re.split(r",?\s*&\s*|(?<=\.),\s*(?=[A-Z][a-z])", text)
        return [p.strip(" ,") for p in parts if p.strip(" ,")]
    parts = re.split(r",\s*(?:and\s+)?|\s+and\s+|，|、|;|；", text)
    return [p.strip() for p in parts if p.strip()]


def author_surname(name: str) -> str:
    """从一个作者名中取姓氏，兼容各种写法：

        "K. He" / "Kaiming He"     → He        （名在前）
        "HE K" / "He K" / "LeCun Y" → HE / He / LeCun（GB/T、Vancouver：姓在前，名缩写在后）
        "HE Kaiming"               → HE         （全大写的是姓）
        "He, K."                   → He         （APA：逗号前是姓）
        "van der Maaten L"         → van der Maaten
        "张三"                      → 张三       （中文姓名整体比较）
    """
    name = (name or "").strip().strip(",.")
    name = re.sub(r"[,\s]+(?:Jr|Sr|II|III|IV)\.?$", "", name)       # “Peebles P Z Jr”“Smith, J., Jr.”
    name = re.split(r"\.\s+[“\"'‘]", name)[0]                       # “Guy E Blelloch. “Prefix Sums…”：去掉误并进来的题名
    if not name:
        return ""
    if has_cjk(name):
        return re.sub(r"\s+", "", name)
    if "," in name:
        return name.split(",")[0].strip()
    tokens = name.replace(".", ". ").split()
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
    return re.fullmatch(r"(?:[A-Z]\.?){1,3}", token) is not None
