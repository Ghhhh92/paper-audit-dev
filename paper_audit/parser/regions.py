"""区域：标出每一行属于哪个区域——题名作者区、摘要、章节标题、正文、图表注、参考文献、文末附属内容；并找出题名。

文末附属内容（kind="back"）：作者简介、责任编辑、英文期刊的作者小传等，跟在参考文献后面但不是参考文献。
首页的“中图分类号、DOI、引用格式、收稿日期、通信作者、基金项目”等著录信息和页脚注释标为 front，不进入句子。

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
from .references import AUTHOR_YEAR_START_RE
from .text import CJK_CHARS, looks_like_prose

# ---------------------------------------------------------------------------
# 章节标题
# ---------------------------------------------------------------------------

KNOWN_HEADINGS = (
    r"abstract|introduction|related work|background|preliminaries|methods?|methodology|materials and methods|"
    r"experiments?|experimental results|results?|discussion|conclusions?|acknowledge?ments?|references|"
    r"bibliography|appendix|"
    r"resumen|resumo|introducci[oó]n|introdu[cç][aã]o|introdu[cç][ií]o|metodolog[ií]a|m[eé]tod[oa]s?|"
    r"resultados?|discusi[oó]n|discuss[aã]o|conclus(?:i[oó]n|iones|oes|ões|aos)|consideraciones|"
    r"literaturverzeichnis|einleitung|methodik|ergebnisse|diskussion|schlussfolgerung|"
    r"introduction|m[eé]thodes?|r[eé]sultats?|discussion|conclusion|"
    r"περίληψη|εισαγωγή|μεθοδολογία|αποτελέσματα|συζήτηση|συμπεράσματα|"
    r"johdanto|menetelmät|tulokset|keskustelu|johtopäätökset|"
    r"摘要|引言|前言|绪论|概述|相关工作|研究现状|方法|研究方法|材料与方法|资料与方法|对象与方法|实验|实验结果|"
    r"结果|讨论|结果与讨论|结论|结语|结束语|总结|展望|总结与展望|结论与展望|致谢|参考文献|附录"
)
KNOWN_HEADING_RE = re.compile(rf"^(?:{KNOWN_HEADINGS})$", re.I)
NUMBERED_HEADING_RE = re.compile(
    rf"^(?P<num>\d{{1,2}}(?:\.\d{{1,2}}){{0,3}})\.?\s*[|｜]?\s*(?P<title>[A-Z{CJK_CHARS}].{{0,60}})$")
ROMAN_HEADING_RE = re.compile(r"^[IVX]{1,5}\.\s+[A-Z].{0,60}$")
LETTER_HEADING_RE = re.compile(r"^[A-H](?:\.\d{1,2}){0,2}\.?\s+[A-Z].{0,60}$")      # 附录：A Proofs、A.1 Details
# 参考文献之后的附录标题，常用小型大写字母、字号不比正文大：“A APPENDIX”“C PAPER REVISIONS”“APPENDIX A: PROOFS”
APPENDIX_CAPS_RE = re.compile(r"^(?:[A-H](?:\.\d{1,2}){0,2}\.?\s+[A-Z][A-Z0-9 ,:;&()\-–—]{3,60}"
                              r"|(?:APPENDIX|APPENDICES|SUPPLEMENTARY MATERIALS?)(?:\s+[A-Z0-9][A-Z0-9 ,:;&()\-–—]{0,60})?"
                              r"|(?:Appendix|Appendices|Supplementary Materials?)(?:\s*[A-Z0-9]?[.:]?(?:\s+[A-Z].{0,50})?)?"
                              r"|附\s*录(?:\s*[A-Z0-9一二三四五六七八九十].{0,30})?)$")
CN_CHAPTER_RE = re.compile(r"^第\s*[0-9一二三四五六七八九十百]+\s*[章节篇部分]\s*\S.{0,40}$")
CN_ENUM_HEADING_RE = re.compile(r"^(?:[一二三四五六七八九十]+\s*[、.．]|[（(][一二三四五六七八九十]+[)）])\s*\S.{0,30}$")

# 目录、图表目录：标题行，以及带引导点和页码的条目（“第1章 绪论……1”）。条目里有章节名和图注，不能当标题、图注处理
TOC_HEADING_RE = re.compile(r"^(?:目录|图表目录|插图目录|表格目录|图目录|表目录|插图索引|表格索引|插图清单|附图目录|"
                            r"contents|tableofcontents|listoffigures|listoftables)$", re.I)
TOC_ENTRY_RE = re.compile(r"(?:\.{4,}|…{2,}|·{4,}|(?:\s?\.){4,})\s*(?:\d{1,4}|[ivxlcIVXLC]{1,7})?\s*$")
# 没有点线的目录条目：“1. Introduction 2”“Appendix. Model specification 11”
TOC_PLAIN_ENTRY_RE = re.compile(r"^(?P<title>.*?\S)\s+(?:\d{1,4}|[ivxlc]{1,7})$", re.I)
# 封面上字号最大的往往是 “本科毕业论文”“硕士学位论文”、校名，不是题名
COVER_WORDS_RE = re.compile(r"(?:毕业|学位|硕士|博士|本科|研究生)(?:论文|设计)|大学$|学院$|"
                            r"thesis|dissertation|university|college", re.I)

# 中文 “摘要” 后面常直接接正文（标签用黑体区分，没有冒号）
ABSTRACT_RE = re.compile(r"^(?:abstract(?=$|[\s:：.—-])|摘\s*要)\s*[:：.—-]?\s*", re.I)
KEYWORDS_RE = re.compile(r"^(?:关\s*键\s*[词字]|key\s*words?|index\s+terms)\s*[:：]?", re.I)
# “7 | References”（PLOS 版式的竖线分隔）、“参考文献:”，以及西语/葡语/法语/德语/希腊语/芬兰语等常见写法
REFERENCE_TERMS = (
    r"references?(?:\s+(?:list|and\s+notes?|&\s*notes?))?|bibliography|"
    r"referencias?(?:\s+bibliogr[aá]ficas?)?|refer[eê]ncias?(?:\s+bibliogr[aá]ficas?)?|"
    r"r[eé]f[eé]rences?(?:\s+bibliographiques?)?|refer[eè]ncies?|"
    r"bibliograf[ií]as?|bibliografias?|bibliografi[eë]n?|"
    r"literatur(?:verzeichnis)?|literature|l[aä]hteet|viitteet|litteraturlista|"
    r"riferimenti(?:\s+bibliografici)?|βιβλιογραφία|αναφορές|"
    r"список\s+литературы|литература|参考文献|參考文獻|"
    r"daftar\s+pustaka|kaynak[cç]a|piśmiennictwo"
)
REFERENCES_RE = re.compile(
    rf"^(?:\d{{1,2}}\s*[.|｜]?\s*)?(?:{REFERENCE_TERMS})\s*[.:：]?$", re.I)
# 参考文献之后可能还有附录、致谢等，遇到这些标题就离开参考文献区
AFTER_REFERENCES_RE = re.compile(r"^(?:[\d.]+\s*)?(?:附录|致谢|作者简介|作者介绍|通讯作者简介|攻读|在学期间|个人简历|作者简历|"
                                 r"(?:学术|研究)?成果|发表(?:的)?(?:学术)?论文|"
                                 r"appendix|appendices|acknowledg|supplementary|about the authors?|authors?\s*biograph|biograph|"
                                 r"ap[eé]ndices?|anexos?|agradecimientos?|agradecimentos?|"
                                 r"παράρτημα|ευχαριστίες|liite|kiitokset|"
                                 r"anhang|danksagung|annexe|remerciements)",
                                 re.I)
# 其中属于文末附属内容（不是正文）的
BACK_MATTER_RE = re.compile(r"^(?:[\d.]+\s*)?(?:作者简介|作者介绍|通讯作者简介|个人简历|作者简历|攻读|在学期间|"
                            r"(?:学术|研究)?成果|发表(?:的)?(?:学术)?论文|"
                            r"about the authors?|authors?\s*biograph|biograph)", re.I)
# 参考文献末尾常见的期刊声明/版权页脚，不是参考文献条目
REFERENCE_END_MATTER_RE = re.compile(
    r"^(?:Publisher['’]s\s+Note|Copyright\s*©|©\s*\d{4}|Creative\s+Commons|"
    r"This\s+is\s+an\s+open[- ]access\s+article|"
    r"(?:Conflict(?:s)?\s+of\s+Interests?|Competing\s+Interests?|Declaration\s+of\s+"
    r"(?:Competing\s+)?Interests?|Data\s+Availability(?:\s+Statement)?|Author\s+Contributions?|"
    r"Consent\s+for\s+Publication|Ethics\s+Approval|Funding(?:\s*:)))", re.I)
# 没有标题的作者简介：“王 一，博士生，主要研究方向为…”“张三(1980-)，男，…”
CN_BIO_RE = re.compile(rf"^[{CJK_CHARS}]{{1,2}}\s*[{CJK_CHARS}]{{1,3}}\s*(?:[(（]\d{{4}}[-–—]?\s*[)）])?\s*[，,]\s*"
                       r"(?:男|女|\d{4}\s*年生|博士|硕士|学士|教授|副教授|讲师|研究员|副研究员|助理研究员|"
                       r"高级工程师|工程师|主任医师|副主任医师|在读)")
# 英文期刊文末的作者小传：“Kaiming He received the B.S. degree …”“Jane Doe (S'18–M'21) is currently …”
EN_BIO_RE = re.compile(r"^[A-Z][a-zA-Z\-']+(?:\s+[A-Z]\.)*(?:\s+[A-Z][a-zA-Z\-']+){1,3}\s+"
                       r"(?:\((?:S|M|SM|F|LS|GS)[^)]{0,30}\)\s*)?"
                       r"(?:received|is currently|is a|is an|was born|is with|has been|is pursuing|is working)\b")
EDITOR_RE = re.compile(r"^[(（]?\s*责任编辑")
REF_START_RE = re.compile(r"^\[(\d{1,3})\]|^(\d{1,3})(?:\.(?!\d)\s*|\s+)(?=[A-Za-z\u00c0-\u024f\u4e00-\u9fff\"“‘'])")
# 首页著录信息、页脚注释（不进入句子）
META_LINE_RE = re.compile(r"^(?:中图分类号|中图法分类号|文献标识码|文献标志码|文章编号|DOI\s*[:：]|引用格式|引文格式|"
                          r"收稿日期|修回日期|改回日期|录用日期|网络出版|通信作者|通讯作者|\*\s*通信作者|基金项目|"
                          r"作者简介|Received|Revised|Accepted|Published online|Citation\s*[:：]|Cite this|"
                          r"Corresponding author|\*\s*Corresponding|E-?mail\s*[:：]|Foundation item|Manuscript received)",
                          re.I)

# ---------------------------------------------------------------------------
# 图表注
# ---------------------------------------------------------------------------

LABEL = r"S?\d+(?:[.\-]\d+)*[A-Za-z]?"
# 英文图注：“Fig. 3.”“Table 2:”，或中英双语期刊的 “Fig. 8 Amplitude image …”“Tab. 7 Detection …”（编号后直接接大写词）
EN_CAPTION_RE = re.compile(
    rf"^(?P<kind>Fig\.?|Figure|FIGURE|FIG\.?|Table|TABLE|Tab\.)\s*(?P<label>{LABEL}|[IVX]{{1,6}})"
    r"(?:\s*[.:|](?!\d)|$|\s+(?=[A-Z\u00c0-\u024f\u0370-\u03ff“\"'])|\s+(?=[a-z][a-z0-9\-]*\d)|"
    r"(?=[A-Z][a-z])|\s+[a-z]\s+(?=[A-Z0-9\u00c0-\u024f\u0370-\u03ff“\"']))")  # 也接受 “Fig. 1 a Growth…”“Fig. 8 β-catenin …” 等；
                                                                                    # “Table 5.3, surpassing…” 是正文
# PLOS 补充材料图注：“S1 Fig. …”“S2 Table. …”（编号写在 Fig/Table 前面）
PLOS_CAPTION_RE = re.compile(r"^(?P<label>S\d+)\s+(?P<kind>Figs?\.?|Figures?|Tables?|Tab\.)\s*(?:[.:|]|$|\s+)", re.I)
# 中文图注：编号后接空格、冒号、汉字，或引号书名号括号（“图 8 “xxx.mat”数据集幅度图”，规范化后空格被去掉）
CN_CAPTION_RE = re.compile(rf"^(?P<kind>[图表])\s*(?P<label>{LABEL})"
                           rf"(?:\s*[.:：、]\s*|\s+|(?=[{CJK_CHARS}“‘「《（(\[\"])|$)(?P<rest>.*)$")
# 编号后面接这些词时，是正文句子（“图2给出了…”“表1比较了…”），不是图注
CN_SENTENCE_AFTER_LABEL_RE = re.compile(
    r"^(?:[(（][a-z][)）])?\s*(?:给出|展示|显示|表明|说明|列出|列举|比较|对比|描述|反映|呈现|为|是|中|和|与|及|所示|可见|可以|的|"
    r"则|将|对|分别|即|也|还|都|均|从|由|以|来|进行|包含|包括)")


# “图6(a)—图6(d)所示”“表2、表3”：编号后接连接号、顿号再接另一个编号，是正文中的提及
CN_LABEL_RANGE_RE = re.compile(r"^(?:[(（][a-z][)）])?\s*(?:[—–~～\-至到、和与及]|以及)\s*(?:[图表]\s*)?[(（]?\d")
# 个别期刊把表注写成句子：“Table 2 shows baseline clinical …”
# 只在字号明显小于正文（表注通常比正文小一号）时才按表注处理，避免把正文里的
# “Table 2 shows …”句子误判成表注
TABLE_SENTENCE_CAPTION_RE = re.compile(
    rf"^(?P<kind>Table|Tab\.|TABLE)\s*(?P<label>{LABEL})\s+"
    r"(?:shows?|presents?|summari[sz]es?|lists?|displays?|reports?|describes?|details?|provides?)\b", re.I)


# 个别 PDF 的西里尔字母和拉丁字母共用字形编码，提取出来是 “Таble 3” 而不是 “Table 3”
_CYR_HOMOGLYPHS = str.maketrans({
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P",
    "С": "C", "Т": "T", "У": "Y", "Х": "X", "І": "I", "Ј": "J", "Ѕ": "S",
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x",
    "і": "i", "ј": "j", "ѕ": "s",
})


_CAPTION_SPACE_RE = re.compile(r"[\u00a0\u1680\u2000-\u200b\u202f\u205f\u3000]")


def _caption_match_text(text: str) -> str:
    text = _CAPTION_SPACE_RE.sub(" ", text)
    return text.translate(_CYR_HOMOGLYPHS) if re.search(r"[\u0400-\u04ff]", text) else text


def _table_sentence_caption(text: str, line_size: float, body_size: float) -> Optional[tuple[str, str]]:
    if not line_size or not body_size or line_size > body_size - 0.5:
        return None
    m = TABLE_SENTENCE_CAPTION_RE.match(_caption_match_text(text))
    return ("table", m.group("label")) if m else None


def _follows_sentence_end(lines: list[Line], ln: Line) -> bool:
    """同一块里上一行以句末标点结束：下一行即使和图/表文字在同一块，也可能是新起的图注/表注。"""
    same = [x for x in lines if x is not ln and x.page == ln.page and x.block == ln.block and x.bbox[1] < ln.bbox[1]]
    if not same:
        return False
    prev = max(same, key=lambda x: x.bbox[1])
    return prev.text.strip().endswith((".", "。", "！", "？", "!", "?"))
# “地”后常见谓语动词：只有“状语 + 动词”才是正文（“图8直观地展示了…”）。
# 只凭“1–4 个汉字 + 地”会把“表8六县驿铺地名保留率”里的“地名”当成状语，整条表注被当成正文。
CN_ADVERB_VERB = (
    "展示|给出|表明|显示|说明|列出|列举|反映|呈现|描述|指出|证明|揭示|讨论|分析|比较|对比|"
    "介绍|总结|梳理|阐释|调整|提高|降低|增加|减少|上升|下降|达到|超过|低于|高于|支持|验证|"
    "解释|强调|认为|发现|观察|看到|注意|采用|使用|计算|统计|绘制|标注|表示|代表|意味着|"
    "体现|构成|形成|存在|发生|出现|具有|包含|包括|涉及|针对|围绕|基于|通过|随着|根据|按照|"
    "利用|借助|结合|区分|划分|定义|衡量|评估|预测|推断|估计|检验|测试|实验|仿真|模拟|优化|"
    "改进|提升|增强|影响|决定|导致|引起|造成|产生|带来|提供|获得|得到|取得|实现|完成|建立|"
    "构建|设计|提出|引入|扩展|推广|应用|处理|转换|映射|编码|解码|提取|选择|筛选|排序|分类|"
    "聚类|回归|拟合|训练|学习|推理|识别|检测|分割|跟踪|定位|测量|观测|记录|保存|输出|输入|"
    "读取|写入|更新|修改|删除|添加|插入|合并|拆分|连接|匹配|对齐|校准|归一化|标准化|规范化|可视化"
)
CN_ADVERB_AFTER_LABEL_RE = re.compile(
    rf"^(?:[(（][a-z][)）])?\s*[{CJK_CHARS}]{{1,4}}地(?:{CN_ADVERB_VERB})")
# 编号后不远处出现谓语动词、且整行带句内标点：句子（图注是名词短语，很少带逗号）
CN_VERB_NEAR_START_RE = re.compile(r"^.{0,8}?(?:展示|给出|表明|显示|说明|列出|反映|呈现|描述|所示|可见|看出|对比了|比较了)")


def _cn_sentence_after_label(rest: str) -> bool:
    rest = rest.strip()
    if re.match(r"[图表]\s*\d", rest):          # “表2、表3分别列出”（顿号被当成了编号后的分隔符）
        return True
    # “图3由矩张量快速反演得到的芦山地震矩张量解”：无句内标点的名词短语图注
    if rest.startswith("由") and len(rest) <= 60 and not re.search(r"[，,。；;！？!?]", rest):
        return False
    if rest.startswith("在"):                   # “图3在训练队列中对模型进行评价”是图注标题；
        # 带句内标点或很长的“图3在……中显示……”才是正文句子
        if len(rest) > 24 or re.search(r"[，,。；;！？!?]", rest):
            return True
    if CN_SENTENCE_AFTER_LABEL_RE.match(rest) or CN_LABEL_RANGE_RE.match(rest) or CN_ADVERB_AFTER_LABEL_RE.match(rest):
        return True
    return bool(CN_VERB_NEAR_START_RE.match(rest)) and bool(re.search(r"[，,。；;]", rest))


CAPTION_LINE_NUMBER_RE = re.compile(
    rf"^\d{{1,3}}\s+(?=(?:S\d+\s+)?(?:Fig\.?|Figure|FIGURE|FIG\.?|Table|TABLE|Tab\.|图|表))")
CAPTION_DECORATION_RE = re.compile(r"^[\s◂◃▸▹►◄◀▶■□▪▫●○◆◇★☆※•·†‡*]+")


def _strip_caption_line_number(text: str) -> str:
    """去掉图注/表注前的装饰符号和期刊校样行号（“◂Fig. 1”“324 Figure 4. …”）。"""
    text = text.strip()
    for _ in range(2):
        text = CAPTION_DECORATION_RE.sub("", text)
        text = CAPTION_LINE_NUMBER_RE.sub("", text)
    return text.strip()


def match_caption(text: str, allow_sentence: bool = False) -> Optional[tuple[str, str]]:
    """判断一行是否为图注或表注的开头，返回 ("figure" | "table", 编号)。

    allow_sentence=True 时也接受 “Table 2 shows …” 这种句子式表注（调用方需已确认
    该行属于 caption 区域，或已按字号确认它是表注）。
    """
    text = _caption_match_text(_strip_caption_line_number(text))
    if allow_sentence:
        m = TABLE_SENTENCE_CAPTION_RE.match(text)
        if m:
            return ("table", m.group("label"))
    m = PLOS_CAPTION_RE.match(text)
    if m:
        kind = "table" if m.group("kind").lower().startswith("tab") else "figure"
        return kind, m.group("label")
    m = EN_CAPTION_RE.match(text)
    if m:
        if m.group("kind").lower().startswith("tab") or m.group("kind") == "TABLE":
            return "table", m.group("label")
        return "figure", m.group("label")
    m = CN_CAPTION_RE.match(text)
    if m and not _cn_sentence_after_label(m.group("rest")):
        return ("figure" if m.group("kind") == "图" else "table"), m.group("label")
    return None


# ---------------------------------------------------------------------------
# 标注区域
# ---------------------------------------------------------------------------

def compact(text: str) -> str:
    """去掉汉字之间的空格（“摘 要”“参 考 文 献”）。"""
    return re.sub(rf"(?<=[{CJK_CHARS}])\s+(?=[{CJK_CHARS}])", "", text.strip())


def is_heading(line: Line, body_size: float, in_body: bool = True) -> bool:
    text = compact(line.text)
    if len(text) > 60 or text.endswith((".", "。", ",", "，", ";", "；", ":", "：")):
        return False
    styled = line.bold or line.size >= body_size + 0.8
    if KNOWN_HEADING_RE.match(text) or CN_CHAPTER_RE.match(text) or ROMAN_HEADING_RE.match(text):
        return True
    if LETTER_HEADING_RE.match(line.text.strip()):
        return in_body and styled and len(text) <= 60       # 正文开始之后才可能是附录标题（避免 “A. Author”）
    if CN_ENUM_HEADING_RE.match(text):
        return styled or len(text) <= 20
    m = NUMBERED_HEADING_RE.match(text)
    if not m or any(int(p) > 30 for p in m.group("num").split(".")):
        return False
    title = m.group("title")
    # 小型大写字母的标题（ICLR 等模板：“4 CITATIONS, FIGURES, TABLES”），主体字号反而比正文小
    small_caps = len(title) >= 6 and re.fullmatch(r"[A-Z0-9 ,:;&()'’/\-–—]+", title) and re.search(r"[A-Z]{3,}", title)
    if styled or small_caps:
        return True
    # 没有字体线索时更保守：标题短，且不含数值、标点（排除 “120 例患者…” 这类以数字开头的正文行）
    return len(text) <= 25 and not re.search(r"[，,。%=（(]|\d", m.group("title"))


def _is_references_heading(ln: Line, flat: str, body_size: float) -> bool:
    normalized = flat.strip("【】[]［］〖〗「」")
    if not REFERENCES_RE.match(normalized):
        return False
    # 正文句子换行后的 “literature:”（如 “…gaps in the research literature:”）不是文献标题
    if flat.lower().rstrip(":：") == "literature" and not (ln.bold or ln.size >= body_size + 0.8):
        return False
    return True


def _looks_like_author_year_ref_start(text: str) -> bool:
    """著者-出版年制条目开头： “Desjardins, C. A., Giamberardino, S., ...”"""
    return bool(AUTHOR_YEAR_START_RE.match(text))


def mark_regions(lines: list[Line], body_size: float, page_heights: Optional[dict[int, float]] = None) -> str:
    """标注每行的 kind 和 section，返回题名。page_heights（页号 → 页高）用于识别页脚注释。"""
    region, section = "front", ""
    caption_block = keyword_block = meta_block = -1
    caption_styles: dict[int, list[tuple[float, float, float]]] = {}   # 页 → 图注字号/横向范围，用于接续跨栏图注
    refs_sizes: list[float] = []
    last_ref_number = 0                       # 最近一条 “[n]”/“n.” 参考文献的编号
    last_ref_page = 0                         # 最近一篇参考文献所在页
    seen_references = False                   # 是否已经进入过参考文献区（用于无编号文献被文末栏目打断后续接）
    previous_line: Optional[Line] = None      # 上一行（判断居中的图注末行）
    seen_heading = False
    previous_block = -1
    toc_page = 0                              # 正在目录中时，记录目录所在的（最近一）页
    toc_titles: set[str] = set()              # 目录条目的标题（去掉页码）
    for ln in lines:
        text = ln.text.strip()
        flat = compact(text)
        first_in_block = ln.block != previous_block
        previous_block = ln.block
        if ln.kind == "figure" and not _is_references_heading(ln, flat, body_size):  # 图内文字（版面阶段已识别）
            ln.section = section
            continue

        if TOC_HEADING_RE.match(flat.lower()):
            toc_page = ln.page
            ln.kind, ln.section = "front", section
            continue
        if toc_page and not TOC_ENTRY_RE.search(text):
            # 目录和正文在同一页（短论文常见）：遇到与目录条目同名的标题、或成段的正文，目录结束
            plain = TOC_PLAIN_ENTRY_RE.match(text)
            if plain:
                toc_titles.add(compact(plain.group("title")).lower())
            elif compact(text).lower() in toc_titles or (len(text) >= 60 and looks_like_prose(text)):
                toc_page = 0
        if TOC_ENTRY_RE.search(text) or (toc_page and ln.page == toc_page):
            if TOC_ENTRY_RE.search(text):
                toc_page = toc_page and ln.page   # 目录跨页：新的一页仍是目录条目
            ln.kind, ln.section = "front", section
            continue
        toc_page = 0

        size_break = previous_line is not None and previous_line.block == ln.block and previous_line.page == ln.page \
            and abs(previous_line.size - ln.size) >= 0.5          # 表注紧接表格文字、分在同一块，但字号不同
        caption_match = match_caption(text) or _table_sentence_caption(text, ln.size, body_size)
        if ln.block == caption_block \
                or (caption_match and (first_in_block or size_break or _after_figure_text(lines, ln)
                                       or _follows_sentence_end(lines, ln))) \
                or _centered_caption_tail(previous_line, ln) \
                or _caption_continuation(previous_line, ln, page_heights) \
                or _caption_column_continuation(ln, text, lines, caption_styles):
            caption_block = ln.block          # 图注常跨多行、跨栏，同一块的后续行也算图注
            ln.kind, ln.section = "caption", section
            caption_styles.setdefault(ln.page, []).append((ln.size or 0, ln.bbox[0], ln.bbox[2]))
            previous_line = ln
            continue
        previous_line = ln
        if region in ("references", "back"):
            if _is_references_heading(ln, flat, body_size):       # 学位论文：致谢之后才是参考文献
                region, section, seen_references = "references", text, True
                refs_sizes = []                                  # 新的一段参考文献可能有不同字号，不能沿用上一段的字号中位数
                ln.kind, ln.section = "heading", text
                continue
            label = REF_START_RE.match(text)
            ref_num = int(label.group(1) or label.group(2)) if label else 0
            if region == "back" and label and last_ref_number and ref_num == last_ref_number + 1:
                region = "references"                           # 作者简介之后编号接着出现：版面顺序乱了，参考文献还没完
            if region == "references" and label:
                last_ref_number = ref_num
                last_ref_page = ln.page
            leaving = _leaves_references(ln, text, flat, first_in_block, body_size, refs_sizes)
            if leaving == "back" or (region == "back" and leaving is None):
                region = "back"
                ln.kind, ln.section = "back", section
            elif leaving == "heading":
                region, section = "body", text
                ln.kind, ln.section = "heading", text
            elif leaving == "body":
                region = "body"
                ln.kind, ln.section = "body", section
            else:
                ln.kind, ln.section = "references", section
                seen_references = True
                last_ref_page = ln.page
                refs_sizes.append(ln.size)
            continue
        if ln.block == meta_block or (first_in_block and META_LINE_RE.match(flat)):
            meta_block = ln.block              # 著录信息可能折行
            ln.kind, ln.section = "front", section
            continue
        if region == "body" and last_ref_number and 0 <= ln.page - last_ref_page <= 1:
            # 双栏排版：参考文献左栏被 Funding/Acknowledgments 等文末栏目打断后，
            # 右栏或下一页接着出现下一条编号参考文献（如 “7. Government of Canada…”）。
            resume = REF_START_RE.match(text)
            resume_num = int(resume.group(1) or resume.group(2)) if resume else 0
            if (resume and resume_num == last_ref_number + 1
                    and not is_heading(ln, body_size, in_body=seen_heading)):
                region, section = "references", "References"
                ln.kind, ln.section = "references", section
                last_ref_number = resume_num
                last_ref_page = ln.page
                refs_sizes.append(ln.size)
                continue
        if (region == "body" and seen_references and not last_ref_number and last_ref_page
                and 0 <= ln.page - last_ref_page <= 1 and _looks_like_author_year_ref_start(text)
                and not is_heading(ln, body_size, in_body=seen_heading)):
            # 无编号（著者-出版年制）参考文献被 Generative AI statement 等文末栏目打断后，
            # 同页或下一页继续出现 “Surname, I. N., Surname2, I., ... (Year).” 形式的条目
            region, section = "references", "References"
            ln.kind, ln.section = "references", section
            last_ref_page = ln.page
            refs_sizes.append(ln.size)
            continue
        if _is_references_heading(ln, flat, body_size):
            region, section, seen_references = "references", text, True
            refs_sizes = []                                      # 新的一段参考文献（如正文/附录各有一份）重置字号统计
            ln.kind, ln.section = "heading", text
            continue
        if region in ("body", "abstract") and _is_footnote(ln, body_size, page_heights):
            ln.kind, ln.section = "footnote", section    # 脚注：不成正文句子，但其中的引用、图表提及要算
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
        elif first_in_block and is_heading(ln, body_size, in_body=seen_heading):
            region, section, seen_heading = "body", text, True
            ln.kind, ln.section = "heading", section
            continue
        ln.kind, ln.section = region, section
    front_like_body = [ln for ln in lines if ln.kind == "front" and ln.size and abs(ln.size - body_size) <= 0.6]
    if len(front_like_body) > sum(1 for ln in lines if ln.kind in ("body", "abstract")):
        # 正文行比“正文字号的封面信息行”还少：没有 “Abstract” 字样、章节标题也认不出来的排版（杂志文章），
        # 前面的内容都停在了 front。字号与正文相同的 front 行按正文处理（题名、作者等字号不同的行不变）
        for ln in front_like_body:
            ln.kind = "body"
    return guess_title(lines)


def _centered_caption_tail(previous: Optional[Line], ln: Line) -> bool:
    """居中排的多行图注，末行较短、居中，版面阶段会分到新的一块：

        Tab. 7 Averagely detection probability of various detectors in
                  IPIX database with different polarizations

    紧接在图注行下方、字号相同、行距正常、比上一行窄且与它居中对齐的行，仍是图注。
    """
    if previous is None or previous.kind != "caption" or previous.page != ln.page:
        return False
    height = max(min(previous.bbox[3] - previous.bbox[1], ln.bbox[3] - ln.bbox[1]), 1)
    gap = ln.bbox[1] - previous.bbox[3]
    center_shift = abs((ln.bbox[0] + ln.bbox[2]) / 2 - (previous.bbox[0] + previous.bbox[2]) / 2)
    inset_both = ln.bbox[0] > previous.bbox[0] + 3 and ln.bbox[2] < previous.bbox[2] - 3   # 首行缩进的正文右端对齐，不是居中
    return (abs((ln.size or 0) - (previous.size or 0)) <= 0.3 and -1 <= gap <= 0.6 * height
            and inset_both and center_shift <= 6)


def _caption_continuation(previous: Optional[Line], ln: Line,
                          page_heights: Optional[dict[int, float]] = None) -> bool:
    """图注续行被版面阶段分到了新块或被挤到下一页（PLOS 等排版常见：图注跨块但左对齐、字号相同、行距正常）。

    只接在上一行图注正下方、左端对齐、字号相同的行；跨页时要求上一页图注在页底、续行在下一页页顶。
    DOI 链接和新的图注不接。
    """
    if previous is None or previous.kind != "caption":
        return False
    if match_caption(ln.text) or re.match(r"^(?:https?://|doi\b|www\.)", ln.text.strip(), re.I):
        return False
    if abs((ln.size or 0) - (previous.size or 0)) > 0.35 or abs(ln.bbox[0] - previous.bbox[0]) > 4:
        return False
    if previous.page == ln.page:
        height = max(min(previous.bbox[3] - previous.bbox[1], ln.bbox[3] - ln.bbox[1]), 1)
        gap = ln.bbox[1] - previous.bbox[3]
        return -0.35 * height <= gap <= 0.75 * height
    if ln.page == previous.page + 1 and page_heights:
        prev_h, cur_h = page_heights.get(previous.page), page_heights.get(ln.page)
        if not prev_h or not cur_h:
            return False
        return (prev_h - previous.bbox[3] <= 0.15 * prev_h
                and ln.bbox[1] <= 0.15 * cur_h)
    return False


def _caption_column_continuation(ln: Line, text: str, lines: list[Line],
                                 caption_styles: dict[int, list[tuple[float, float, float]]]) -> bool:
    """双栏排版的长图注：左栏图注写到栏末，续文从右栏顶部继续（小字号图注与正文不同）。"""
    styles = caption_styles.get(ln.page) or []
    if not styles or not text or KNOWN_HEADING_RE.match(compact(text)):
        return False
    size, x0, x1 = ln.size or 0, ln.bbox[0], ln.bbox[2]
    width = x1 - x0
    matching = [(sz, a, b) for sz, a, b in styles
                if abs((sz or 0) - size) <= 0.35 and abs((b - a) - width) <= max(6.0, 0.2 * width)]
    if not matching:
        return False
    # 和已经出现的图注在不同栏（横向不重叠）
    if not any(x1 <= a + 2 or x0 >= b - 2 for _, a, b in matching):
        return False
    # 续文所在栏上方不能已有正文（图内文字除外）
    for other in lines:
        if other is ln or other.page != ln.page or other.kind not in ("body", "abstract", "caption", "references", "heading"):
            continue
        if other.bbox[1] >= ln.bbox[1]:
            continue
        if len(other.text.strip()) < 30 or not re.search(r"[,.;:，。；：]", other.text):
            continue
        if min(other.bbox[2], x1) - max(other.bbox[0], x0) > 20:
            return False
    return True


def _after_figure_text(lines: list[Line], ln: Line) -> bool:
    """图注没有单独成块时（例如和图内文字分在一块）：同一块中它前面的行都不像正文。"""
    from .text import looks_like_prose

    same = [x for x in lines if x.block == ln.block and x.page == ln.page]
    before = same[:same.index(ln)] if ln in same else []
    return bool(before) and not any(len(x.text) > 30 and looks_like_prose(x.text) for x in before)


def _leaves_references(ln: Line, text: str, flat: str, first_in_block: bool, body_size: float,
                       refs_sizes: list[float]) -> Optional[str]:
    """参考文献区中的这一行是否已经离开参考文献：返回 "back"（作者简介等）、"heading"（附录等新章节）、
    "body"（双栏排版中参考文献被另一栏正文打断，如 Frontiers）或 None。"""
    if EDITOR_RE.match(flat) or CN_BIO_RE.match(flat) or EN_BIO_RE.match(text):
        return "back"
    if REFERENCE_END_MATTER_RE.match(flat):
        # 版权行常是叠在参考文献栏上的页脚（“Copyright© 2015 by477.”），不能据此结束整个参考文献区
        if not re.match(r"^(?:Copyright|©)", flat, re.I):
            return "back"
    if not first_in_block or re.match(r"^\[\d{1,3}\]", text):
        return None
    if AFTER_REFERENCES_RE.match(flat) and (is_heading(ln, body_size) or len(flat) <= 12):
        return "back" if BACK_MATTER_RE.match(flat) else "heading"
    if APPENDIX_CAPS_RE.match(text) and not re.search(r"(?:19|20)\d\d", text):
        return "heading"
    if REF_START_RE.match(text):
        # 参考文献条目本身可能因某段文字加粗/字号变化被误当成编号章节标题（如 “11. Worms PM: …”）
        return None
    refs_size = sorted(refs_sizes)[len(refs_sizes) // 2] if len(refs_sizes) >= 3 else body_size
    # 参考文献字号明显小于正文时，遇到与正文同字号的长散文行，说明另一栏的正文穿插进了
    # 参考文献区（Frontiers 常见：左栏底部开始 REFERENCES，接着读右栏顶部正文，再接右栏底部文献）。
    if (len(refs_sizes) >= 3 and ln.size >= refs_size + 1.0
            and ln.size >= body_size - 0.8 and len(text) >= 25 and looks_like_prose(text)):
        return "body"
    styled = ln.bold or ln.size >= refs_size + 1.0
    if styled and len(flat) <= 80 and (is_heading(ln, body_size) or ln.size >= refs_size + 2.0):
        return "heading"                      # 参考文献后的附录、补充材料（字号明显更大或加粗的标题）
    return None


_EQ_NUM_END_RE = re.compile(r"[(（]\s*\d{1,3}(?:[.\-]\d{1,3})?\s*[)）]\s*$")
_MATH_HINT_RE = re.compile(r"[=+−×·∑∏∫√≤≥<>^∂∇∈∝≈≡αβγδεζηθλμνξπρστφχψωΩΣΔ]")


def _is_footnote(ln: Line, body_size: float, page_heights: Optional[dict[int, float]]) -> bool:
    """页面底部字号小于正文的行：脚注、首页的收稿日期和基金信息。"""
    if not page_heights or ln.page not in page_heights or not body_size:
        return False
    # 公式里的下标/希腊字母会让行字号偏小，行末又带编号：位于页底也是正文里的公式，不是脚注
    if _EQ_NUM_END_RE.search(ln.text) and _MATH_HINT_RE.search(ln.text):
        return False
    # ICML 等模板首页的作者单位脚注只比正文小 1 pt（9 pt 对 10 pt），按 0.92 倍判断
    return ln.size <= 0.92 * body_size and ln.bbox[1] >= 0.72 * page_heights[ln.page]


def guess_title(lines: list[Line]) -> str:
    """第 1 页摘要之前字号最大的几行。"""
    front = [ln for ln in lines if ln.page == 1 and ln.kind == "front"]
    candidates = [ln for ln in front if not COVER_WORDS_RE.search(compact(ln.text)) and len(compact(ln.text)) >= 4]
    front = candidates or front
    if not front:
        return ""
    biggest = max(ln.size for ln in front)
    return " ".join(ln.text for ln in front if ln.size >= biggest - 0.5)
