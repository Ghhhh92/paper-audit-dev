"""结果一致性：从摘要 / 结果 / 结论抽取结果数值声明并做跨章节比较。

设计原则：
- 只抽带明确指标或指标短语的百分比 / 小数结果，统计量（p、CI、OR/HR、r、β）、
  差值（提高/降低、vs.、±）、范围与阈值不参与比较；
- 对齐键至少包含“归一化指标 + 统计量类型”，能提取分组/数据集/时间点时再比较分组；
  同章节同一指标出现多个不同值且分组不明确时跳过，不猜测配对；
- 没有明确分组且两句话结构差异较大时最多给 suspected，只有同组同指标或句子骨架高度相似才给 confirmed；
- 无论是否有表格，都在 summary 中输出抽取声明数、对齐组数、比较对数和跳过原因，避免静默 0。
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from difflib import SequenceMatcher

from ..models import Sentence
from ._numbers import to_decimal, within_rounding

# (canonical_key, readable_label, aliases)
METRIC_ALIASES: list[tuple[str, str, tuple[str, ...]]] = [
    ("accuracy", "准确率", ("accuracy", "准确率", "正确率")),
    ("precision", "精确率", ("precision", "精确率", "查准率", "精确度")),
    ("recall", "召回率", ("recall", "召回率", "查全率")),
    ("f1", "F1", ("f1-score", "f1 score", "f1值", "f1")),
    ("auc", "AUC", ("auroc", "roc-auc", "roc auc", "auc")),
    ("sensitivity", "敏感度", ("sensitivity", "敏感度", "灵敏度")),
    ("specificity", "特异度", ("specificity", "特异度", "特异性")),
    ("ppv", "阳性预测值", ("positive predictive value", "阳性预测值", "ppv")),
    ("npv", "阴性预测值", ("negative predictive value", "阴性预测值", "npv")),
    ("detection_probability", "检测概率", ("detection probability", "检测概率")),
    ("false_alarm_rate", "虚警率", ("false alarm rate", "虚警概率", "虚警率")),
    ("false_positive_rate", "假阳性率", ("false positive rate", "假阳性率", "误报率", "fpr")),
    ("error_rate", "错误率", ("misclassification rate", "error rate", "错误率", "误差率")),
    ("incidence", "发生率", ("cumulative incidence", "incidence rate", "incidence", "累积发生率", "发生率", "发病率")),
    ("prevalence", "患病率", ("prevalence", "患病率", "流行率")),
    ("mortality", "死亡率", ("mortality rate", "mortality", "death rate", "死亡率")),
    ("survival", "生存率", ("overall survival", "survival rate", "survival", "生存率", "总生存率")),
    ("response_rate", "应答率", ("response rate", "缓解率", "应答率", "有效率")),
    ("recurrence", "复发率", ("recurrence rate", "relapse rate", "复发率")),
    ("complication", "并发症发生率", ("complication rate", "并发症发生率", "并发症率")),
    ("infection", "感染率", ("infection rate", "感染率")),
    ("adherence", "依从性", ("adherence rate", "adherence", "compliance rate", "依从性")),
    ("retention", "保留率", ("retention rate", "retention", "保留率", "留存率")),
    ("detection_rate", "检出率", ("detection rate", "检出率")),
    ("positive_rate", "阳性率", ("positive rate", "positivity rate", "阳性率")),
    ("coverage", "覆盖率", ("coverage rate", "coverage", "覆盖率")),
    ("variance_explained", "解释方差", ("variance explained", "explained variance", "解释方差")),
    ("dice", "Dice", ("dice score", "dice coefficient", "dice")),
    ("psnr", "PSNR", ("psnr",)),
    ("ssim", "SSIM", ("ssim",)),
    ("bleu", "BLEU", ("bleu",)),
    ("rouge", "ROUGE", ("rouge",)),
    ("latency", "耗时", ("running time", "run time", "runtime", "latency", "耗时", "运行时间", "延迟")),
    ("rmse", "RMSE", ("rmse",)),
    ("mae", "MAE", ("mae",)),
]

_DELTA_BEFORE_RE = re.compile(
    r"(?:\bby|\bfrom|\bthan|compared\s+(?:with|to)|versus|\bvs\.?|difference\s+of|"
    r"improvement\s+(?:of|in)|increase\s+(?:of|in)|decrease\s+(?:of|in)|reduction\s+(?:of|in)|\bof\s+the\s+total\b|"
    r"提高|提升|增加|增长|降低|下降|减少|高出|低于|高于|相差|优于|超过|相比|较|百分点)\s*$", re.I)
_DELTA_AFTER_RE = re.compile(
    r"^\s*(?:[-–—]\s*)?(?:%|％)?\s*(?:higher|lower|more|less|greater|smaller|"
    r"percentage\s+points?|百分点|fold|倍|increase|decrease|reduction|improvement)", re.I)
_STAT_BEFORE_RE = re.compile(
    r"(?:\b(?:p|P)(?:[-\s]?values?)?\s*(?:[=<>≤≥]|of|:|：)\s*$|"
    r"\b(?:or|hr|rr|se|sd|df|t|f|z|r|q)\s*(?:值)?\s*[=＝:]\s*[-−–—]?\s*$|"
    r"\b(?:95|99)\s*%\s*(?:CI|confidence|credible|UI)\s*[=:：]\s*$|"
    r"\b(?:CI|confidence\s+interval)\s*[=:：]\s*$|"
    r"[χκ]\s*(?:²|2)?\s*(?:值)?\s*[=＝:]\s*$)", re.I)
_STAT_AFTER_RE = re.compile(
    r"^\s*(?:confidence|CI\b|credible|interval|limits?\s+of\s+agreement|LoA\b|"
    r"significance|false\s+discovery|FDR|alpha|threshold|power|置信|可信)", re.I)
_APPROX_BEFORE_RE = re.compile(
    r"(?:\b(?:about|approximately|around|roughly|nearly|almost|over|under|above|below|"
    r"at\s+least|at\s+most|up\s+to|more\s+than|less\s+than|exceeding|between)\s*$|[<>≤≥~≈±]\s*$|"
    r"约|大约|左右|近|超过|低于|高于|[<>≤≥~≈±]\s*$)", re.I)
_RANGE_PREV_RE = re.compile(r"\d\s*[-–—]\s*$")
_RANGE_NEXT_RE = re.compile(r"^\s*[-–—]\s*\d")
_NEG_SIGN_BEFORE_RE = re.compile(r"[−+-]\s*$")
_PAREN_COUNT_BEFORE_RE = re.compile(r"\d+\s*\(\s*$")
_BUCKET_SKIP_SECTIONS_RE = re.compile(
    r"\b(?:introduction|background|method|methods|materials|experimental|patients\s+and\s+methods|"
    r"acknowledg|funding|conflict|competing|ethic|supplementary|appendix|abbreviation|reference)\b|"
    r"引言|前言|方法|材料|致谢|基金|利益冲突|伦理|附录|参考文献", re.I)
_RESULT_SECTION_RE = re.compile(r"\b(?:results?|findings?)\b|结果", re.I)
_CONCLUSION_SECTION_RE = re.compile(r"\b(?:conclusions?)\b|结论|总结|结束语", re.I)
_FIGURE_SENTENCE_RE = re.compile(r"(?:\bFig(?:ure)?s?\.?\s*\d|图\s*\d)", re.I)
_TABLE_SENTENCE_RE = re.compile(r"(?:\bTables?\s*[\dA-Z]|表\s*[\dA-Z])", re.I)

_ALIAS_HITS: list[tuple[str, str, re.Pattern]] = []
for _key, _label, _aliases in METRIC_ALIASES:
    _variants: list[str] = []
    for _alias in _aliases:
        _variants.append(_alias)
        if re.search(r"(?i)(?:rate|incidence|score)$", _alias):
            _variants.append(_alias + "s")
    for _alias in sorted(set(_variants), key=len, reverse=True):
        _escaped = re.escape(_alias).replace(r"\ ", r"\s+")
        if re.fullmatch(r"[A-Za-z0-9 .\-]+", _alias):
            _pat = re.compile(rf"(?<![A-Za-z0-9]){_escaped}(?![A-Za-z0-9])", re.I)
        else:
            _pat = re.compile(_escaped, re.I)
        _ALIAS_HITS.append((_key, _label, _pat))

# 纯百分比名单
_PCT_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*[%％]")
# 小数（0.85、12.3）；不带百分号
_DEC_RE = re.compile(r"(?<![\d.])(\d+\.\d+)(?![\d.%])")
_WORD_RE = re.compile(r"[A-Za-z]+(?:[-'][A-Za-z]+)*|[\u4e00-\u9fff]{1,4}|\d+(?:\.\d+)?")
_STOP = {
    "the", "a", "an", "this", "these", "that", "those", "of", "in", "on", "for", "among", "with",
    "was", "were", "is", "are", "be", "been", "being", "to", "from", "by", "at", "as", "and", "or",
    "but", "respectively", "study", "result", "results", "value", "values", "number", "numbers",
    "total", "overall", "table", "figure", "fig", "supplementary", "data", "we", "our", "it", "there",
    "than", "compared", "versus", "vs", "between", "after", "before", "during", "when", "while",
    "which", "who", "that", "their", "its", "has", "have", "had", "showed", "shown", "found",
    "observed", "reported", "estimated", "approximately", "about", "around", "nearly", "almost",
    "higher", "lower", "more", "less", "greater", "smaller", "significant", "significantly",
    "respectively", "percent", "percentage", "%", "％",
}
_GENERIC_GROUP_TOKENS = {
    "patient", "patients", "subject", "subjects", "participant", "participants", "case", "cases",
    "sample", "samples", "group", "groups", "arm", "arms", "cohort", "cohorts", "data", "study",
    "total", "all", "overall", "population", "individual", "individuals", "model", "models",
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
}
_GROUP_LEAD_RE = re.compile(
    r"(?i)\b(?:in|among|for|within|on)\s+(?:the\s+)?([A-Za-z0-9][A-Za-z0-9\- /%≥≤]{1,42}?)\s*,"
    r"|\b(?:in|on|for|among|with|of)\s+(?:the\s+)?([A-Za-z0-9][A-Za-z0-9\- /%≥≤]{1,38}?)\s*$")
_AFTER_GROUP_RE = re.compile(
    r"^\s*[\)\]]*\s*(?:with|in|for|among|on|of)\s+(?:the\s+)?"
    r"([A-Za-z0-9][A-Za-z0-9\-/ +%≥≤]{1,42}?)(?=\s*(?:[,.;()（）]|vs\.?|versus\b|compared\b|and\b|or\b|respectively\b|$))",
    re.I)
_CONNECTOR_SPLIT_RE = re.compile(
    r"\b(?:was|were|is|are|be|been|being|reached|achieved|showed|shows|observed|found|"
    r"demonstrated|exhibited|displayed|had|has|have|of|at|in|on|for|among|with|to)\b|"
    r"达到|为|是|占|约|有", re.I)


@dataclass
class ResultClaim:
    metric: str
    metric_label: str
    value: Decimal
    raw: str
    kind: str                       # percent | fraction
    group: str                      # normalized group key（空 = 未提取到）
    group_label: str
    bucket: str                     # abstract | results | conclusion | body
    sentence: Sentence
    quote: str
    alias: bool = False             # 是否命中已知指标词表
    start: int = 0
    end: int = 0
    time: str = ""                  # 归一化时间点（空 = 未提取到）


@dataclass
class ClaimCoverage:
    declared: int = 0
    by_bucket: dict[str, int] = field(default_factory=dict)
    pairs: int = 0
    groups: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    declarations: list[ResultClaim] = field(default_factory=list)

    def skip(self, reason: str) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1

    def summary(self) -> str:
        buckets = "/".join(f"{k} {self.by_bucket.get(k, 0)}" for k in
                           ("abstract", "results", "conclusion", "body") if self.by_bucket.get(k, 0))
        skip_items = [(k, v) for k, v in sorted(self.skipped.items(), key=lambda kv: (-kv[1], kv[0]))
                      if v and k not in ("consistent", "mismatch")]
        skip = "、".join(f"{k} {v}" for k, v in skip_items) or "无"
        return (f"抽取结果声明 {self.declared} 条"
                + (f"（{buckets}）" if buckets else "")
                + f"，对齐 {self.groups} 组、比较 {self.pairs} 对；跳过：{skip}。")


def _norm_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").lower()
    return re.sub(r"\s+", " ", text).strip()


def _bucket(sentence: Sentence) -> str:
    kind = (sentence.kind or "").lower()
    section = _norm_text(sentence.section or "")
    if kind == "abstract" or "abstract" in section or "摘要" in section:
        return "abstract"
    if _CONCLUSION_SECTION_RE.search(section):
        return "conclusion"
    if _RESULT_SECTION_RE.search(section):
        return "results"
    return "body"


def _skip_sentence(sentence: Sentence) -> bool:
    kind = (sentence.kind or "").lower()
    if kind not in ("abstract", "body"):
        return True
    section = _norm_text(sentence.section or "")
    if section and _BUCKET_SKIP_SECTIONS_RE.search(section):
        return True
    text = sentence.text or ""
    if len(text.strip()) < 12:
        return True
    if re.search(r"creativecommons|creative commons|open access|licensed under|copyright|"
                 r"conflict of interest|competing interest", text, re.I):
        return True
    # 只跳图/表题注式开头；正文里“(Fig. 3a)”引用的结果句仍应抽取
    if re.match(r"^\s*(?:fig(?:ure)?\.?|table)\s*[\dA-Z]+[.:：\s]", text, re.I):
        return True
    # 与表格碎片启发式一致：数值多且几乎没有逗号、不以句末标点结束
    numbers = len(re.findall(r"(?<![\w.])\.?\d+(?:\.\d+)?[%kKMB]?", text))
    commas = len(re.findall(r"[,，;；、]", text))
    if numbers >= 8 and commas < numbers / 3:
        words = len(re.findall(r"[A-Za-z]{2,}|[\u4e00-\u9fff]{2,}", text))
        if not (words >= 8 and re.search(r"[.!?。！？]\s*$", text.strip())):
            return True
    return False


def _alias_hits(text: str) -> list[tuple[int, int, str, str]]:
    hits: list[tuple[int, int, str, str]] = []
    for key, label, pat in _ALIAS_HITS:
        for m in pat.finditer(text):
            hits.append((m.start(), m.end(), key, label))
    # 长词优先，去重叠
    hits.sort(key=lambda x: (-(x[1] - x[0]), x[0]))
    kept: list[tuple[int, int, str, str]] = []
    for h in hits:
        if all(h[1] <= k[0] or h[0] >= k[1] for k in kept):
            kept.append(h)
    return sorted(kept)


def _norm_tokens(text: str) -> list[str]:
    words = [w.lower() for w in _WORD_RE.findall(text or "")]
    out = []
    for w in words:
        if w in _STOP or w in {"%", "％"}:
            continue
        if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "is", "us")):
            w = w[:-1]
        out.append(w)
    return out


def _norm_group(text: str) -> tuple[str, str]:
    if not text:
        return "", ""
    raw = " ".join(_WORD_RE.findall(text))

    def _keep(tok: str) -> bool:
        if tok in _GENERIC_GROUP_TOKENS:
            return False
        if re.fullmatch(r"\d+(?:\.\d+)?", tok):
            # 保留 1–3 这类分组序号（1-day ART / 3-day ART），丢弃 15 cases 之类样本数
            try:
                return float(tok) <= 3
            except ValueError:
                return False
        if re.search(r"\d", tok):
            return False
        return True

    toks = [t for t in _norm_tokens(raw) if _keep(t)]
    if not toks:
        return "", ""
    return " ".join(toks), raw[:80]


def _generic_metric_phrase(text: str, start: int) -> tuple[str, str]:
    """从数值前面的同一分句里取指标短语，用于未命中词表的指标。"""
    before = text[max(0, start - 100):start]
    # 只保留最后一个分句
    before = re.split(r"[,;:.!?。；，！？]|\b(?:respectively|and)\b", before)[-1].strip()
    # 去掉句末连接词（“prevalence of X was”“tumor volume was”）
    before = re.sub(
        r"(?:\b(?:was|were|is|are|be|been|being|reached|achieved|showed|shows|observed|found|"
        r"demonstrated|exhibited|displayed|had|has|have|of|at|in|on|for|among|with|to)\b|"
        r"达到|为|是|占|约|有)\s*$", "", before, flags=re.I).strip()
    # “... bp with an A + T content of 54.2%”：指标在 with 之后，不要把前面的数值/单位当指标
    m_with = re.search(r"\bwith\s+(?:an?\s+|the\s+)?([^,;]+)$", before, re.I)
    if m_with and not re.search(r"\d", m_with.group(1)):
        before = m_with.group(1).strip()
    # 取核心名词短语（第一个介词前）；例如 “the 90th-percentile contribution of organic ...”
    head = re.split(r"\b(?:of|in|on|for|among|from|with|by|at|when|while|compared|versus|vs)\b",
                    before, maxsplit=1, flags=re.I)[0]
    words = _norm_tokens(head)
    # 去掉纯数字或含数字的噪声（“39.8”）与空词；单字母量词（A + T content 里的 T）也去掉
    words = [w for w in words if not re.search(r"\d", w) and not (len(w) == 1 and w.isascii())]
    leading_verbs = {"show", "shows", "showed", "represent", "representing", "represented",
                     "account", "accounts", "accounted", "comprise", "comprising", "comprised",
                     "constitute", "constituted", "achieve", "achieved", "reach", "reached"}
    while words and words[0] in leading_verbs:
        words.pop(0)
    if not words:
        return "", ""
    if any(w in {"reason", "reasons", "factor", "factors", "cause", "causes"} for w in words):
        return "", ""
    if all(w in _GENERIC_GROUP_TOKENS or w in _STOP or
           w in {"most", "majority", "only", "all", "half", "both", "each", "some", "many", "few", "several",
                 "respondent", "reported", "show", "showed", "achieve", "achieved", "instead", "using"}
           for w in words):
        return "", ""
    if len(words) == 1 and (words[0].endswith("ed") or
                            words[0].endswith(("able", "ible", "ive", "ous", "ful", "less"))):
        return "", ""
    if len(words) > 4:
        words = words[:4]
    label = " ".join(words)
    return label, label


_ABBREV_RE = re.compile(r"(?i)\b(vs|etc|al|fig|no|approx|ca|cf|dr|prof|e\.g|i\.e|compare|resp)\.(?=\s|$|[),;])")


def _no_abbrev_dots(text: str) -> str:
    return _ABBREV_RE.sub(lambda m: m.group(0).replace(".", ""), text)


def _has_sentence_break(text: str) -> bool:
    text = _no_abbrev_dots(text)
    return bool(re.search(r"(?<!\d)\.(?!\d)|[!?。！？;；]", text))


def _extract_alias(text: str, hits: list[tuple[int, int, str, str]], start: int, end: int):
    """选离数值最近、且没有被句界隔开的指标词。

    数值前是指标（“sensitivity 85%”）时优先取前面；但列表里 “F1-Score, 98% in recall”
    这类前面指标被逗号隔开、后面又紧跟 “in recall” 时，取后面紧跟的指标。
    """
    before_hit = None
    before_comma = False
    before = [h for h in hits if h[1] <= start and start - h[1] <= 300]
    if before:
        h = before[-1]
        between = text[h[1]:start]
        if not _has_sentence_break(between):
            before_hit = h
            before_comma = bool(re.search(r"[,;，；]", between))
    after_hit = None
    after = [h for h in hits if h[0] >= end and h[0] - end <= 45]
    if after:
        h = after[0]
        between = text[end:h[0]]
        stripped = between.strip().lower()
        if (not _has_sentence_break(between) and len(between) <= 20
                and not re.search(r"[,;，；\d]", between)
                and re.fullmatch(r"(?:in|for|of|on|among|with|was|were|is|are|reached|achieved|=|:|：)?",
                                 stripped)):
            after_hit = h
    if after_hit is not None and (before_hit is None or before_comma):
        h = after_hit
        return h[2], h[3], h
    if before_hit is not None:
        return before_hit[2], before_hit[3], before_hit
    if after_hit is not None:
        return after_hit[2], after_hit[3], after_hit
    return None


_GRADE_RE = re.compile(r"\b(grade|stage|type|class|level)\s*[≥≤><=]?\s*(\d+[A-Za-z]?)\b", re.I)
_QUALIFIER_METRICS = {
    "incidence", "prevalence", "mortality", "survival", "response_rate", "recurrence",
    "complication", "infection", "detection_rate", "positive_rate",
}


def _metric_qualifier(text: str, alias_hit) -> str:
    """给发生率/死亡率等指标补上分级与结局词（grade 2 sensory neuropathy）。

    避免同一指标下不同分级/不同结局的数值被误配成同一组。
    """
    if alias_hit is None:
        return ""
    segment = text[alias_hit[1]:]
    segment = re.split(r"(?<!\d)\.(?!\d)|[!?。！？;；]", segment, maxsplit=1)[0]
    m = _GRADE_RE.search(segment[:160])
    if not m:
        return ""
    word, num = m.group(1).lower(), m.group(2).lower()
    after = segment[m.end():m.end() + 80]
    after = re.sub(r"(?i)^\s*(?:or|and)\s+(?:higher|greater|more|above)\b\s*", "", after)
    after = re.split(r"\b(?:was|were|is|are|at|in|on|for|with|among|by|the|a|an|of|and|or|higher|greater)\b|[,;，；]", after,
                     maxsplit=1, flags=re.I)[0]
    syndrome = " ".join(_norm_tokens(after)[:3])
    if not syndrome:
        # “the incidence of grade 2 was …” 这种省略结局词的列表句，沿用同句第一次出现的结局词
        m2 = re.search(r"(?i)\b(?:grade|stage|type|class|level)\s*[≥≤><=]?\s*\d+[A-Za-z]?"
                       r"(?:\s+(?:or|and)\s+(?:higher|greater|more|above))?\s+"
                       r"([A-Za-z][A-Za-z\-]{2,}(?:\s+[A-Za-z][A-Za-z\-]{2,}){0,2})"
                       r"(?=\s+(?:was|were|is|are|at|in|,|;|\.|$))", text)
        if m2:
            syndrome = " ".join(_norm_tokens(m2.group(1))[:3])
    return f"{word}{num}" + (f":{syndrome}" if syndrome else "")


def _is_metric_phrase(text: str) -> bool:
    """“in accuracy / in recall” 是指标短语，不是分组。"""
    stripped = (text or "").strip()
    if not stripped:
        return False
    for _, _, pat in _ALIAS_HITS:
        m = pat.fullmatch(stripped)
        if m:
            return True
    return False


def _extract_group(text: str, start: int, end: int, alias_hit) -> tuple[str, str]:
    tail = text[end:end + 90]
    # 紧跟括注（如 “(95% CI ...)”“(p = ...)”“(8)”“(Fig. 2)”）时跳过括注内容，继续看后面的分组
    tail_wo_paren = re.sub(r"^\s*[（(][^()（）]{0,60}[)）]\s*", "", tail)
    m = _AFTER_GROUP_RE.match(tail_wo_paren)
    if m:
        g = m.group(1)
        g = re.split(r"\b(?:respectively|compared|versus|vs\.?|and|or)\b", g, maxsplit=1, flags=re.I)[0]
        if _is_metric_phrase(g):
            key, label = "", ""
        else:
            key, label = _norm_group(g)
        if key:
            return key, label
    # 数值前同一句里的 “on Dataset A”“in male patients”
    pre = text[max(0, start - 110):start]
    if alias_hit is not None:
        alias_end = alias_hit[1]
        pre2 = text[alias_end:start] if alias_end <= start else pre
    else:
        pre2 = pre
    pre2 = re.sub(
        r"(?:\b(?:was|were|is|are|be|been|being|reached|achieved|showed|shows|observed|found|"
        r"demonstrated|exhibited|displayed|had|has|have)\b|达到|为|是|占|约|有)\s*$",
        "", pre2, flags=re.I).strip()
    m_out = re.search(r"(?i)\bout\s+of\s+(?:the\s+)?([^,;]{2,70}?)\s*,", pre2)
    if m_out:
        key, label = _norm_group(m_out.group(1))
        if key:
            return key, label
    ms = list(_GROUP_LEAD_RE.finditer(pre2))
    if ms:
        g = next((x for x in ms[-1].groups() if x), "")
        key, label = ("", "") if _is_metric_phrase(g.strip(" ,;")) else _norm_group(g)
        if key:
            return key, label
    # 句首/前文 “In male patients, ...”
    for m2 in _GROUP_LEAD_RE.finditer(pre):
        g = next((x for x in m2.groups() if x), "")
        if _is_metric_phrase(g.strip(" ,;")):
            continue
        key, label = _norm_group(g)
        if key:
            return key, label
    return "", ""


def _inside_stat_bracket(text: str, start: int) -> bool:
    """数值是否位于未闭合的 CI / 置信区间 / 范围括号内。"""
    prefix = text[max(0, start - 100):start]
    for open_ch, close_ch in (("[", "]"), ("(", ")")):
        idx = prefix.rfind(open_ch)
        if idx == -1 or close_ch in prefix[idx + 1:]:
            continue
        seg = prefix[idx + 1:]
        if re.search(r"(?i)(?:\bCI\b|confidence|credible|interval|interquartile|\bIQR\b|quartile|"
                     r"range|置信|可信区间|四分位)", seg):
            return True
    return False


def _skip_value(text: str, start: int, end: int, is_percent: bool, has_alias: bool = False) -> str | None:
    before = text[max(0, start - 90):start]
    after = text[end:end + 60]
    if _inside_stat_bracket(text, start):
        return "statistic"
    if _STAT_BEFORE_RE.search(before) or _STAT_AFTER_RE.match(after):
        return "statistic"
    if re.search(r"\b(?:ci|confidence)\s*$", before, re.I):
        return "statistic"
    if _DELTA_BEFORE_RE.search(before) or _DELTA_AFTER_RE.match(after):
        return "delta"
    if _APPROX_BEFORE_RE.search(before) or _NEG_SIGN_BEFORE_RE.search(before):
        return "approximate_or_delta"
    if _RANGE_PREV_RE.search(before) or _RANGE_NEXT_RE.match(after):
        return "range"
    if is_percent and _PAREN_COUNT_BEFORE_RE.search(before) and not has_alias:
        return "count_percent"
    if is_percent and re.match(
            r"^\s*(?:CO2|CO₂|O2|O₂|N2|N₂|air|oxygen|nitrogen|relative\s+humidity|humidity|RH\b|temperature)\b",
            after, re.I):
        return "non_result"
    if not is_percent and re.match(
            r"^\s*(?:cases?|deaths?|events?|per\s+\d|per\s+million|patients?|studies|articles?|"
            r"manuscripts?|units?)\b", after, re.I):
        return "non_result"
    return None


def _generic_metric_after(text: str, end: int) -> tuple[str, str]:
    """数值后面跟着的指标短语，如 “46.7% show strong positivity”“67.3% were women”。"""
    tail = text[end:end + 80]
    tail = re.sub(r"^\s*[\)\]]*\s*", "", tail)
    # 跳过紧跟的样本数括注 “53.3% (8) cases showed …”“35.8% (n = 253) of nurses”
    tail = re.sub(
        r"^[（(]\s*(?:n\s*=\s*\d+|\d+(?:\s*/\s*\d+)?)\s*[)）]\s*", "", tail)
    # 到分句边界、并列连词或介词为止（“53% male with an average age…” → “male”）
    tail = re.split(r"""(?<!\d)\.(?!\d)|[,;:!?。；，！？]|\b(?:and|or|vs\.?|versus|compared|respectively|with|in|for|among|on|of|from|at|by|to)\b""",
                    tail, maxsplit=1, flags=re.I)[0].strip()
    if not tail:
        return "", ""
    # “with placebo”“in mice”“of patients” 是分组/对象，不是指标
    if re.match(r"(?i)^(?:with|in|for|among|on|of)\s+(?:the\s+)?", tail):
        return "", ""
    tail = re.sub(
        r"(?i)^(?:was|were|is|are|showed|show|shows|displayed|exhibited|had|have|has|"
        r"reported|accounted\s+for|represented|comprised|comprising)\s+", "", tail).strip()
    tail = re.sub(r"(?i)^(?:the\s+)?(?:patients?|cases?|samples?|subjects?|participants?)\s+"
                  r"(?:showed|show|shows|had|have|were|was)?\s*", "", tail).strip()
    words = [w for w in _norm_tokens(tail) if not re.search(r"\d", w)]
    if not words:
        return "", ""
    if any(w in {"reason", "reasons", "factor", "factors", "cause", "causes"} for w in words):
        return "", ""
    if all(w in _GENERIC_GROUP_TOKENS or w in _STOP or
           w in {"most", "majority", "only", "all", "half", "both", "each", "some", "many", "few", "several"}
           for w in words):
        return "", ""
    if len(words) == 1 and (words[0].endswith("ed") or
                            words[0].endswith(("able", "ible", "ive", "ous", "ful", "less"))):
        return "", ""
    if len(words) > 4:
        words = words[:4]
    label = " ".join(words)
    return label, label


def _claim_from_match(sentence: Sentence, text: str, m: re.Match, kind: str,
                      hits: list[tuple[int, int, str, str]], bucket: str) -> tuple[ResultClaim | None, str | None]:
    raw = m.group(1)
    start, end = m.span()
    # 排除孤立年份/小数位过多噪声
    if kind == "fraction":
        try:
            val0 = to_decimal(raw)
        except Exception:
            return None, "parse"
        if val0 > 100:
            return None, "non_result"
    alias = _extract_alias(text, hits, start, end)
    if not alias and kind == "fraction":
        return None, "no_metric"
    reason = _skip_value(text, start, end, kind == "percent", has_alias=bool(alias))
    if reason:
        return None, reason
    if alias:
        metric, label, hit = alias
        if metric in _QUALIFIER_METRICS:
            qualifier = _metric_qualifier(text, hit)
            if qualifier:
                metric = f"{metric}:{qualifier}"
                label = f"{label}（{qualifier}）"
        is_alias = True
    else:
        # 先看数值后紧跟的指标/性状短语；它通常与另一章节的表述更一致，
        # 再退回数值前面的分句主语。
        metric, label = _generic_metric_after(text, end)
        if not metric:
            metric, label = _generic_metric_phrase(text, start)
        hit = None
        is_alias = False
        if not metric:
            return None, "no_metric"
    group_key, group_label = _extract_group(text, start, end, hit)
    try:
        value = to_decimal(raw)
    except Exception:
        return None, "parse"
    quote = m.group(0).strip()
    return ResultClaim(
        metric=metric, metric_label=label, value=value, raw=raw, kind=kind,
        group=group_key, group_label=group_label, bucket=bucket, sentence=sentence,
        quote=quote, alias=is_alias, start=start, end=end, time=_extract_time(text),
    ), None


def _normalize_time(raw: str) -> str:
    raw = _norm_text(raw)
    raw = re.sub(r"(?i)^(?:the\s+)?(?:at|after|before|by|during|for|over|up\s+to|among|within)\s+", "", raw).strip()
    raw = re.sub(r"(?i)\b(?:months?|years?|weeks?|days?|hours?|minutes?)\b",
                 lambda m: {"months": "month", "years": "year", "weeks": "week", "days": "day",
                            "hours": "hour", "minutes": "minute"}.get(m.group(0).lower(), m.group(0).lower()), raw)
    raw = re.sub(r"(?i)\bthird\s+trimester\b", "third trimester", raw)
    raw = re.sub(r"(?i)\bsecond\s+trimester\b", "second trimester", raw)
    raw = re.sub(r"(?i)\bfirst\s+trimester\b", "first trimester", raw)
    raw = re.sub(r"(?i)\bprior\s+to\s+surgery\b|\bpre[- ]?operative\b", "preoperative", raw)
    raw = re.sub(r"(?i)\bpost[- ]?operative\b|\bafter\s+surgery\b", "postoperative", raw)
    raw = re.sub(r"(?i)\bin[- ]hospital\b|\bduring\s+hospitali[sz]ation\b", "in-hospital", raw)
    return re.sub(r"\s+", " ", raw).strip()


def _extract_time(text: str) -> str:
    """抽取时间点/阶段限定词（第三孕期 / 术后 1 个月 / cycle 12 / 1 年随访）。"""
    t = _norm_text(text)
    patterns = [
        r"\b(?:first|second|third)\s+trimester\b",
        r"\bcycle\s*\d+\b",
        r"\b(?:prior\s+to\s+surgery|pre[- ]?operative)\b",
        r"\b(?:post[- ]?operative|after\s+surgery)\b",
        r"\b(?:in[- ]hospital|during\s+hospitali[sz]ation)\b",
        r"\b\d+\s*[- ]?\s*(?:months?|years?|weeks?|days?|hours?)\s*[- ]?\s*follow[- ]?up\b",
        r"\b(?:at|after|before|by|during|among|within|over)\s+(?:the\s+)?\d+(?:\.\d+)?\s*[- ]?\s*"
        r"(?:months?|years?|weeks?|days?|hours?|minutes?)\b",
        r"\b(?:at|on)\s+(?:admission|discharge|baseline|follow[- ]?up)\b",
        r"\bbaseline\b",
    ]
    for pat in patterns:
        m = re.search(pat, t)
        if m:
            return _normalize_time(m.group(0))
    return ""


def _times_compatible(a: str, b: str) -> bool:
    if not a or not b:
        return True
    return a == b


_RESP_GROUPS_RE = re.compile(
    r"(?i)\b(?:in|for|among|with|across|between)\s+(?:the\s+)?"
    r"([^.;()]{2,160}?)(?:\s+(?:groups?|arms?|cohorts?|categories|conditions|datasets?))?"
    r"\s*,?\s*respectively\b")


def _apply_respectively(sentence: Sentence, sentence_claims: list[ResultClaim]) -> None:
    """把 “… v1, v2, v3 … in A, B, C …, respectively” 按顺序映射到分组。"""
    text = sentence.text or ""
    m = _RESP_GROUPS_RE.search(text)
    if not m:
        return
    raw_groups = m.group(1)
    parts = re.split(r",\s*(?:and\s+)?|\s+and\s+", raw_groups)
    groups: list[tuple[str, str]] = []
    for p in parts:
        key, label = _norm_group(p.strip(" ,;"))
        if key:
            groups.append((key, label))
    if len(groups) < 2:
        return
    eligible = [c for c in sorted(sentence_claims, key=lambda c: c.start)
                if c.start < m.start() and c.end <= m.start()]
    if not eligible or len(eligible) % len(groups) != 0:
        return
    for idx, c in enumerate(eligible):
        c.group, c.group_label = groups[idx % len(groups)]


def extract_claims(sentences: list[Sentence]) -> tuple[list[ResultClaim], ClaimCoverage]:
    claims: list[ResultClaim] = []
    cov = ClaimCoverage()
    seen: set[tuple[str, str, str, str, str]] = set()
    for s in sentences:
        if _skip_sentence(s):
            continue
        text = s.text or ""
        bucket = _bucket(s)
        hits = _alias_hits(text)
        sentence_claims: list[ResultClaim] = []
        for kind, pattern in (("percent", _PCT_RE), ("fraction", _DEC_RE)):
            for m in pattern.finditer(text):
                claim, reason = _claim_from_match(s, text, m, kind, hits, bucket)
                if reason:
                    cov.skip(reason)
                    continue
                if claim is not None:
                    sentence_claims.append(claim)
        _apply_respectively(s, sentence_claims)
        for claim in sentence_claims:
            key = (bucket, claim.metric, str(claim.value), claim.kind, claim.group, claim.time)
            if key in seen:
                continue
            seen.add(key)
            claims.append(claim)
    cov.declarations = claims
    cov.declared = len(claims)
    cov.by_bucket = dict(Counter(c.bucket for c in claims))
    return claims, cov


def _bucket_values(claims: list[ResultClaim], bucket: str, metric: str) -> list[ResultClaim]:
    return [c for c in claims if c.bucket == bucket and c.metric == metric]


def _norm_value(c: ResultClaim) -> Decimal:
    """把百分数与 0–1 小数统一成可比较的百分比口径。"""
    if c.kind == "percent":
        return c.value
    if c.value <= 1 and c.metric in {
        "accuracy", "precision", "recall", "f1", "auc", "sensitivity", "specificity",
        "ppv", "npv", "detection_probability", "false_alarm_rate", "false_positive_rate",
        "error_rate", "dice", "adherence", "retention", "coverage",
    }:
        return c.value * 100
    return c.value


def _comparable_kind(a: ResultClaim, b: ResultClaim) -> bool:
    if a.kind == b.kind:
        return True
    if {a.kind, b.kind} == {"percent", "fraction"}:
        frac = a if a.kind == "fraction" else b
        return frac.value <= 1
    return False


def _consistent(a: ResultClaim, b: ResultClaim) -> bool:
    if not _comparable_kind(a, b):
        return False
    if a.kind == b.kind == "percent":
        return within_rounding(a.value, b.raw) or within_rounding(b.value, a.raw)
    if a.kind == b.kind == "fraction":
        return within_rounding(a.value, b.raw) or within_rounding(b.value, a.raw)
    frac, pct = (a, b) if a.kind == "fraction" else (b, a)
    scaled = frac.value * 100
    return within_rounding(scaled, pct.raw) or within_rounding(pct.value, str(scaled))


def _groups_compatible(ga: str, gb: str) -> bool:
    if not ga or not gb:
        return False
    if ga == gb:
        return True
    sa, sb = set(ga.split()), set(gb.split())
    return bool(sa and sb and (sa <= sb or sb <= sa))


def _metrics_compatible(a: str, b: str) -> bool:
    if a == b:
        return True
    if ":" in a or ":" in b:
        return False                       # 带 grade/结局限定的指标必须完全一致
    ta, tb = set(a.split()), set(b.split())
    if not ta or not tb:
        return False
    if ta <= tb or tb <= ta:
        # 只容忍一个修饰词差异且中心词相同（positivity ↔ survivin positivity），
        # “species resolution” ↔ “species resolution using tiered” 这类方法限定不配对
        if abs(len(ta) - len(tb)) != 1:
            return False
        return a.split()[-1] == b.split()[-1]
    return False


def _unique_values_for(claims: list[ResultClaim], bucket: str, metric: str, time: str = "") -> set[str]:
    return {str(_norm_value(c)) for c in claims
            if c.bucket == bucket and c.metric == metric and _times_compatible(c.time, time)}


def _unique_for_group(claims: list[ResultClaim], bucket: str, metric: str, group: str,
                      time: str = "") -> bool:
    vals = {str(_norm_value(c)) for c in claims
            if c.bucket == bucket and c.metric == metric and _times_compatible(c.time, time)
            and (not group or _groups_compatible(c.group, group) or (not c.group and group == ""))}
    return len(vals) <= 1


def _skeleton(text: str) -> str:
    return re.sub(r"\d+(?:\.\d+)?", "#", _norm_text(text))


def pair_is_strong(a: ResultClaim, b: ResultClaim) -> bool:
    """同指标同分组明确匹配，或两句去掉数字后的骨架高度相似。"""
    if a.group and b.group and _groups_compatible(a.group, b.group):
        return True
    sim = SequenceMatcher(None, _skeleton(a.sentence.text), _skeleton(b.sentence.text)).ratio()
    return sim >= 0.55


def compare_text_claims(sentences: list[Sentence]) -> tuple[list[tuple[ResultClaim, ResultClaim]], ClaimCoverage]:
    claims, cov = extract_claims(sentences)
    metric_keys = sorted({c.metric for c in claims})
    mismatches: list[tuple[ResultClaim, ResultClaim]] = []
    compared_groups: set[tuple[str, str]] = set()
    seen_findings: set[tuple] = set()
    seen_metric_pairs: set[tuple[str, str]] = set()
    bucket_order = ("abstract", "results", "conclusion", "body")
    for i, m1 in enumerate(metric_keys):
        for m2 in metric_keys[i:]:
            if not _metrics_compatible(m1, m2):
                continue
            pair_key = (m1, m2)
            if pair_key in seen_metric_pairs:
                continue
            seen_metric_pairs.add(pair_key)
            items = [c for c in claims if c.metric in {m1, m2}]
            present = [b for b in bucket_order if any(c.bucket == b for c in items)]
            for bi in range(len(present)):
                for bj in range(bi + 1, len(present)):
                    ba, bb = present[bi], present[bj]
                    if "body" in (ba, bb) and ("results" in present or "conclusion" in present):
                        continue
                    ca_list = [c for c in items if c.bucket == ba]
                    cb_list = [c for c in items if c.bucket == bb]
                    if not ca_list or not cb_list:
                        continue
                    for a in ca_list:
                        for b in cb_list:
                            if not _comparable_kind(a, b):
                                cov.skip("unit_mismatch")
                                continue
                            if not _times_compatible(a.time, b.time):
                                cov.skip("different_time")
                                continue
                            ga, gb = a.group, b.group
                            if ga and gb:
                                if not _groups_compatible(ga, gb):
                                    cov.skip("different_group")
                                    continue
                                # 同章节同一指标同一分组出现多个值（如不同分级混在一起）时不猜配对
                                if not _unique_for_group(claims, a.bucket, a.metric, ga, a.time) or \
                                        not _unique_for_group(claims, b.bucket, b.metric, gb, b.time):
                                    cov.skip("ambiguous_group")
                                    continue
                                group_key = ga if len(ga) >= len(gb) else gb
                            else:
                                va = _unique_values_for(claims, a.bucket, a.metric, a.time)
                                vb = _unique_values_for(claims, b.bucket, b.metric, b.time)
                                if len(va) != 1 or len(vb) != 1:
                                    cov.skip("ambiguous_group")
                                    continue
                                group_key = ""
                            cov.pairs += 1
                            metric_name = a.metric if len(a.metric) >= len(b.metric) else b.metric
                            time_key = a.time or b.time
                            compared_groups.add((metric_name, group_key or time_key or f"{a.bucket}:{b.bucket}"))
                            if _consistent(a, b):
                                cov.skip("consistent")
                                continue
                            key = (metric_name, a.bucket, b.bucket, a.raw, b.raw, group_key, time_key)
                            if key in seen_findings:
                                continue
                            seen_findings.add(key)
                            cov.skip("mismatch")
                            mismatches.append((a, b))
    if cov.declared and cov.pairs == 0 and not cov.skipped:
        # 有声明但没有任何可比对组合时也给出跳过原因，避免看起来像“静默返回 0”
        cov.skip("single_bucket" if len([b for b, n in cov.by_bucket.items() if n]) < 2
                 else "no_compatible_metric")
    cov.groups = len(compared_groups)
    return mismatches, cov