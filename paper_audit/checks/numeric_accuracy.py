"""数值计算准确性：重新计算文中的占比、合计、变化幅度。

已实现（可作为写法示例）：
    reason_code             结论              严重程度  含义
    ratio_mismatch          确认问题/疑似问题  重要      “n (x%)” 或 “n/N (x%)” 中的百分比与重新计算的结果不符
    relative_vs_pp_mixup    确认问题           重要      把百分点差写成相对变化，或把相对变化写成百分点
    change_mismatch         确认问题/疑似问题  重要/一般  变化幅度与重新计算的结果不符
    pp_written_as_percent   提示               一般      数值等于百分点差，却写成“提高 x%”
    table_total_mismatch    确认问题           重要      表格合计行与各数据行之和不符
    table_number_malformed  疑似问题           一般      表格中数值格式异常：同列都是 0.xxxx，某格写成 08630（漏写小数点）
    value_out_of_bounds     确认问题/疑似问题  重要      指标取值超出定义范围（如准确率 120%）；表格置信度低时降为疑似

    “n/N (x%)” 分母写明了，算错即确认问题。
    “n (x%)” 的分母要从句中找（“of the 120 …”“共 120 例”）：同一句中另有一个 “n (x%)” 用这个分母算是对的，
    说明分母找对了，判为确认问题；否则判为疑似问题。
    占比重算容忍 <1 个百分点的舍入偏差（含由中间近似分母造成的偏差）；差 ≥1.0 个百分点仍判不符。

新增一种写法：写一个 _detect_xxx(self, doc, sentence) 方法，返回 (发现项列表, 核算了几处)，
再把方法名加到 SENTENCE_DETECTORS。

中文支持：量词（45人/120例）、总数说法（在……中/共……）、单位相同的合计、“由……提升至……”，
以及年份不参与变化幅度核算。千分位整数（如“409,031 (8.0%)”）按完整数值参与占比核算，
不会被拆成“031 (8.0%)”，也不会把计数误当作分母。
"""

from __future__ import annotations

import re
from decimal import Decimal

from .. import config
from ..models import Finding, Location, PaperDoc, Sentence, Severity, Status
from ..parser import locate_text
from ._numbers import decimals_of, fmt, to_decimal, within_rounding
from ._vocab import load_vocabulary
from .base import Check, CheckContext, CheckOutcome, register

NUM = r"\d+(?:\.\d+)?"
# 千分位整数：“409,031”；COUNT_PERCENT_RE / TOTAL_PATTERNS 不能从 “409,031” 里截出 “031”
INT_COMMA = r"(?:\d{1,3}(?:,\d{3})+|\d+)"

# “45/120 (37.5%)”“409,031/5,100,000 (8.0%)”
EXPLICIT_RATIO_RE = re.compile(
    rf"(?<![\d.,])(?P<n>{INT_COMMA})\s*/\s*(?P<N>{INT_COMMA})\s*[(（]\s*(?P<p>{NUM})\s*[%％]\s*[)）]")
# “2 of 40 (5.0%)”“3 of 11 (27.3%)”：of 明确给出分母的占比写法
OF_RATIO_RE = re.compile(
    rf"(?<![\d.,])(?P<n>{INT_COMMA})\s+of\s+(?:the\s+|all\s+|these\s+)?(?P<N>{INT_COMMA})\s*"
    rf"[(（]\s*(?P<p>{NUM})\s*[%％]\s*[)）]", re.I)
# “45 (37.5%)”，n 只取整数；前面是 “/” 的属于上一种写法；前面是逗号时不能把 “409,031” 拆成 “031”
COUNT_PERCENT_RE = re.compile(
    rf"(?<![\d.,/])(?P<n>{INT_COMMA})\s*(?:[人名例个张份只篇所家次项位])?\s*[(（]\s*(?P<p>{NUM})\s*[%％]\s*[)）]"
)
# 句中的总数（分母）
TOTAL_PATTERNS = [
    # “rate of 785 (65.4%)” 里的 785 是占比的分子，不是总数；“of 36.7–38.7%”不能截出 36
    re.compile(rf"\bof (?:the |all |these )?(?P<N>{INT_COMMA})(?![\d.]|,\d)\b"
               rf"(?!\s*[(（]\s*{NUM}\s*[%％])", re.I),
    # “438,835 cases (8.6%)” 里的 438,835 是这一类的计数，不是总数：紧跟百分比时排除
    re.compile(rf"\b(?P<N>{INT_COMMA})(?![\d.]|,\d) (?:participants|patients|subjects|respondents|samples|images|cases)\b"
               rf"(?!\s*[(（]\s*{NUM}\s*[%％])", re.I),
    re.compile(rf"在[^，。；]{{0,20}}?(?P<N>{INT_COMMA})\s*(?:名|例|人|位|个|张|份)[^，。；]{{0,10}}?中"),
    re.compile(rf"共[^，。；]{{0,8}}?(?P<N>{INT_COMMA})\s*(?:名|例|人|位|个|张|份)"),
    re.compile(rf"(?P<N>{INT_COMMA})\s*(?:名|例|人|位|个|张|份)[^，。；]{{0,8}}?中"),
    # “受试者（n=120）中”是总数；“N = 1000 (55.8%)”里的 N 是实验参数，不是比例分母
    re.compile(rf"\b[nN]\s*=\s*(?P<N>{INT_COMMA})(?![\d.]|,\d)\s*[)）]?\s*(?:中|名|例|人|位|个|张|份|"
               r"participants?|patients?|subjects?|samples?|cases?|images?)", re.I),
]


def _ratio_consistent(computed: Decimal, reported: str) -> bool:
    """百分比占比一致性：除按末位四舍五入/截断外，再容忍 <1 个百分点的舍入偏差。

    论文中常见 “51/65 (79%)”“15 of 319 (4.8%)” 这类由中间近似分母或去尾/进位造成的偏差；
    差恰好 1.0 个百分点（如 30/120 写成 26.0%）仍视为计算不符，避免放过真实错误。
    """
    if within_rounding(computed, reported, allow_truncation=True):
        return True
    try:
        return abs(computed - to_decimal(reported)) < Decimal("1")
    except Exception:
        return False


def _is_year(value: Decimal) -> bool:
    return value == value.to_integral_value() and Decimal(1900) <= value <= Decimal(2100)


_EXPLICIT_METRIC_RE = re.compile(
    r"(?:%|％|percent|percentage|accuracy|precision|recall|f1|auc|\bmap\b|\bbleu\b|\brouge\b|"
    r"rate\b|准确|精确|召回|误差|错误|恢复率|产率|率)", re.I)
_NUMERIC_CELL_RE = re.compile(r"^\s*[-–—−+]?\d[\d,]*(?:\.\d+)?(?:\s*(?:±|%|％|e[+-]?\d+))?\s*$", re.I)


def _explicit_metric_text(text: str) -> bool:
    """列头/表注必须明确写出百分比、率、准确率等指标名；避免 “MC_CER” 命中别名 “cer”。"""
    text = (text or "").strip()
    if not text:
        return False
    if text.lower() in {"cer", "wer", "acc", "map", "f1", "auc"}:
        return True
    return bool(_EXPLICIT_METRIC_RE.search(text))


def _table_is_reliable(table) -> bool:
    """表格进入合计/越界等数值断言前的结构合法性检查。

    表格切列碎片化（``6 ha) (e``、``Regulati`` + ``on``）、多级表头错位、兜底空列名、
    行列数不一致、过宽或置信度低时，宁可跳过也不能据此确认论文数值错误。
    """
    rows = getattr(table, "rows", None) or []
    if len(rows) < 2 or getattr(table, "confidence", 0) < 0.6:
        return False
    width = len(rows[0])
    if width < 2 or width > 12:
        return False
    if any(len(row) != width for row in rows):
        return False
    header = [str(cell or "").strip() for cell in rows[0]]
    nonempty = [cell for cell in header if cell]
    if len(nonempty) < max(2, (width + 1) // 2):
        return False
    # 表头括号不配对、单词被拆成相邻列（Regulation / Regulati / on）都说明切列不可靠
    for cell in nonempty:
        if cell.count("(") != cell.count(")") or cell.count("（") != cell.count("）"):
            return False
    lowered = [cell.lower() for cell in header]
    for i, left in enumerate(lowered):
        if len(left) < 4:
            continue
        for right in lowered[i + 1:i + 3]:
            if len(right) >= 2 and right != left and (
                    (left.startswith(right) and len(left) - len(right) >= 2)
                    or (right.startswith(left) and len(right) - len(left) >= 2)
                    or (left + right == right + left)):
                return False
    # 紧接表头的第二行只在少数列有非数值文字：很可能是跨列表头/合并单元格的子表头，列已错位
    if len(rows) >= 3:
        sub = [str(cell or "").strip() for cell in rows[1]]
        sub_nonempty = [cell for cell in sub if cell]
        if sub_nonempty and len(sub_nonempty) <= width // 2 \
                and all(not _NUMERIC_CELL_RE.match(cell) for cell in sub_nonempty):
            return False
    return True


# “from 82.1% to 87.6%”“从 82.1% 提高到 87.6%”
CHANGE_RE = re.compile(
    rf"(?:from|从|由)\s*(?P<a>{NUM})\s*(?P<a_pct>[%％])?\s*"
    rf"(?:to|提高到|提升到|增加到|上升到|降低到|下降到|减少到|"
    rf"提升至|提高至|增加至|增至|上升至|降低至|下降至|减少至|降至|到|至)\s*"
    rf"(?P<b>{NUM})\s*(?P<b_pct>[%％])?",
    re.I,
)
# “relative improvement of 5.5%”“相对提高 5.5%”
RELATIVE_CHANGE_RE = re.compile(
    rf"(?:relative(?:ly)?\s+(?:improvement|increase|gain|reduction|decrease|drop)\s+(?:of\s+)?(?:by\s+)?"
    rf"|相对(?:提高|提升|增加|增长|降低|下降|减少)了?\s*)(?P<y>{NUM})\s*[%％]"
    rf"|(?P<y2>{NUM})\s*[%％]\s+relative",
    re.I,
)
# “2.2 percentage points”“2.2 个百分点”
PERCENTAGE_POINT_RE = re.compile(
    rf"(?P<y>{NUM})\s*(?:percentage\s+points?|pp\b|p\.p\.|个百分点|百分点)",
    re.I,
)
# “improvement of 5.5%”“提高 5.5%”（前面没有 relative / 相对）
PLAIN_CHANGE_RE = re.compile(
    rf"(?:improvement|increase|gain|reduction|decrease|drop)\s+(?:of|by)?\s*(?P<y>{NUM})\s*[%％]"
    rf"|(?:提高|提升|增加|增长|降低|下降|减少)了?\s*(?P<y2>{NUM})\s*[%％]",
    re.I,
)

# “A total of 200 …”“200 in total”“共 200 例”
SUM_TOTAL_PATTERNS = [
    re.compile(rf"共[^，。；]{{0,8}}?(?P<N>{INT_COMMA})\s*(?P<unit>张|例|名|人|个|份|篇|只|项)"),
    re.compile(rf"(?:a\s+total\s+of|in\s+total\s+of|total\s+of)\s+(?P<N>{INT_COMMA})", re.I),
    re.compile(rf"(?P<N>{INT_COMMA})\s+in\s+total", re.I),
    re.compile(rf"(?:共|总计|合计)\s*(?P<N>{INT_COMMA})"),
]
# “of which …”“including …”“其中 …”
SUM_PARTS_START_RE = re.compile(r"(?:of\s+which|including|among\s+(?:them|which)|其中|包括)", re.I)
# “... includes 14 pathways, including A, B, and the number of related genes is 32, 31, …”：
# “number of genes is …” 引导的是另一组数量（每个通路的基因数），不能当成前面总数 14 的组成部分
SECONDARY_COUNT_RE = re.compile(
    r"\b(?:the\s+)?(?:number|count|total)\s+of\b[^.;:]{0,80}?\b(?:is|are|was|were)\b", re.I)

# 表格合计行：“Total”“合计”“总计”等
TABLE_TOTAL_ROW_RE = re.compile(r"^\s*(?:total|sum|overall|all|合计|总计|总数|总和|共计|小计)\s*$", re.I)

# 可参与取值范围检查的单元格：纯数字，可带百分号；带 ±、<、> 的格跳过，避免把区间当成单值
CELL_NUMBER_RE = re.compile(rf"^\s*(?P<v>{NUM})\s*(?P<pct>[%％])?\s*$")


def _collapse_hierarchical_rows(data_texts: list[str]) -> list[str] | None:
    """层级表格：父行（如 Road traffic Crash=970）后紧跟若干子行（650+299+21=970）。

    顺序累加会把父行和子行重复计算；按“父行 = 后续连续子行之和”把子行折叠掉，
    返回只含顶层行的列表；没有识别到层级关系时返回 None。
    """
    vals = [to_decimal(t) for t in data_texts]
    selected: list[str] = []
    i = 0
    collapsed_any = False
    while i < len(vals):
        selected.append(data_texts[i])
        j, acc, collapsed = i + 1, Decimal(0), False
        while j < len(vals) and acc < vals[i]:
            acc += vals[j]
            if acc == vals[i] and j > i:
                collapsed = True
                break
            j += 1
        if collapsed:
            collapsed_any = True
            i = j + 1
        else:
            i += 1
    return selected if collapsed_any else None


def _looks_like_table_sentence(text: str) -> bool:
    """把表格内容误拼成的“句子”：数字令牌远多于正常单词，容易把跨列数值配成 n/N (p%)。"""
    nums = re.findall(r"(?<![\w.])\d+(?:[.,]\d+)?%?", text)
    words = re.findall(r"[A-Za-z\u4e00-\u9fff]{2,}", text)
    if len(re.findall(r"\b\d+/\d+\b", text)) >= 3 and len(re.findall(r"\d+(?:\.\d+)?%", text)) >= 4:
        return True
    return len(nums) >= 10 and len(nums) >= 1.5 * max(1, len(words))


@register
class NumericAccuracyCheck(Check):
    id = "numeric_accuracy"
    name = "数值计算准确性"
    description = "重新计算占比、合计和提升幅度，区分“提高几个百分点”和“相对提高百分之几”。"
    order = 60

    # 逐句运行的检测方法，按顺序调用
    SENTENCE_DETECTORS = ("_detect_explicit_ratio", "_detect_count_percent", "_detect_change", "_detect_sum")

    def run(self, ctx: CheckContext) -> CheckOutcome:
        doc = ctx.doc
        findings: list[Finding] = []
        checked = 0
        for sentence in doc.sentences:
            if sentence.kind == "table" or _looks_like_table_sentence(sentence.text):
                continue      # 表格被误当成正文句子时，列错位会产生大量假“占比”配对
            for name in self.SENTENCE_DETECTORS:
                found, n = getattr(self, name)(doc, sentence)
                findings += found
                checked += n
        findings += self._check_table_totals(doc)
        findings += self._check_table_bounds(doc)
        findings += self._check_number_format(doc)
        summary = f"核算了 {checked} 处数值，发现 {len(findings)} 处不符。"
        return CheckOutcome(findings=findings, summary=summary)

    # ---- 占比 ---------------------------------------------------------------

    def _detect_explicit_ratio(self, doc: PaperDoc, s: Sentence) -> tuple[list[Finding], int]:
        findings, checked = [], 0
        seen: set[tuple[int, int]] = set()
        for regex in (EXPLICIT_RATIO_RE, OF_RATIO_RE):
            for m in regex.finditer(s.text):
                if any(a <= m.start() < b for a, b in seen):
                    continue
                seen.add(m.span())
                n, total, reported = to_decimal(m.group("n")), to_decimal(m.group("N")), m.group("p")
                if total == 0:
                    continue
                checked += 1
                computed = n / total * 100
                if not _ratio_consistent(computed, reported):
                    findings.append(self._ratio_finding(doc, s, m.group(0), Status.CONFIRMED, m.group("n"),
                                                        m.group("N"), computed, reported))
        return findings, checked

    def _detect_count_percent(self, doc: PaperDoc, s: Sentence) -> tuple[list[Finding], int]:
        pairs = list(COUNT_PERCENT_RE.finditer(s.text))
        explicit_spans = [m.span() for m in EXPLICIT_RATIO_RE.finditer(s.text)] + \
                         [m.span() for m in OF_RATIO_RE.finditer(s.text)]
        pairs = [m for m in pairs if not any(a <= m.start() and m.end() <= b for a, b in explicit_spans)]
        masked = list(s.text)
        for a, b in explicit_spans:
            for i in range(a, b):
                masked[i] = " "
        total_raw = self._find_total("".join(masked))
        if not pairs or total_raw is None or to_decimal(total_raw) == 0:
            return [], 0
        total = to_decimal(total_raw)
        results = []      # (匹配, 重算结果, 是否一致, 是否被同句前文基数解释)
        prior_bases: list[Decimal] = []
        for m in pairs:
            n = to_decimal(m.group("n"))
            computed = n / total * 100
            ok = n <= total and _ratio_consistent(computed, m.group("p"))
            explained_by_prior = False
            if not ok:
                for base in prior_bases:
                    if base >= n and _ratio_consistent(n / base * 100, m.group("p")):
                        explained_by_prior = True
                        break
            if n <= total:
                results.append((m, computed, ok, explained_by_prior))
            # “20 (16.5%) ... including 4 patients (20%) ... 8 (40%)”：前面的分组计数可作后文隐含分母
            if n > 0:
                prior_bases.append(n)
        consistent = sum(1 for _, _, ok, explained in results if ok or explained)
        if consistent == 0:
            # 句中找到的总数一个比例都解释不了，说明分母候选不对；宁可跳过，不拿它报确认/疑似
            return [], len(results)
        findings = []
        for m, computed, ok, explained in results:
            if ok or explained:
                continue
            status = Status.CONFIRMED if consistent >= 1 else Status.SUSPECTED
            findings.append(self._ratio_finding(doc, s, m.group(0), status, m.group("n"), total_raw, computed,
                                                m.group("p")))
        return findings, len(results)

    @staticmethod
    def _find_total(text: str) -> str | None:
        for pattern in TOTAL_PATTERNS:
            m = pattern.search(text)
            if m:
                return m.group("N")
        return None

    def _ratio_finding(self, doc: PaperDoc, s: Sentence, quote: str, status: Status, n: str, total: str,
                       computed: Decimal, reported: str) -> Finding:
        d = decimals_of(reported)
        return self.finding(
            status, "ratio_mismatch", f"占比计算不符：{quote}（总数 {total}）", severity=Severity.MAJOR,
            message="" if status == Status.CONFIRMED else "总数是从句中推断的，请人工确认分母。",
            location=self._locate(doc, s, quote),
            computation=f"{n} / {total} × 100 = {fmt(computed, d)}%，文中为 {reported}%",
        )

    @staticmethod
    def _locate(doc: PaperDoc, s: Sentence, quote: str) -> Location:
        """尽量定位到出错的那几个字；跨行找不到时退回整句。"""
        return locate_text(doc, quote, page=s.location.page) or s.location

    # ---- 变化幅度 -----------------------------------------------------------

    def _detect_change(self, doc: PaperDoc, s: Sentence) -> tuple[list[Finding], int]:
        change = CHANGE_RE.search(s.text)
        if not change:
            return [], 0
        a_raw, b_raw = change.group("a"), change.group("b")
        a, b = to_decimal(a_raw), to_decimal(b_raw)
        if a == 0:
            return [], 0
        # “from 2019 to 2021”这类年份不是变化；带 % 的数值仍然核算
        if (not change.group("a_pct") and not change.group("b_pct")
                and (_is_year(a) or _is_year(b))):
            return [], 0

        # 只比较幅度，不比较升降方向：降低类表述同样可能写成“降低 5%”。
        diff = abs(b - a)
        rel = diff / a * 100
        pp_decimals = max(decimals_of(a_raw), decimals_of(b_raw))
        pp_text, rel_text = fmt(diff, pp_decimals), fmt(rel, 2)
        left, right = (b_raw, a_raw) if b >= a else (a_raw, b_raw)
        computation = (f"{left} − {right} = {pp_text} 个百分点；"
                       f"相对变化 = ({left} − {right}) / {a_raw} × 100 = {rel_text}%；文中为 ")
        tail = s.text[change.end():]

        relative = RELATIVE_CHANGE_RE.search(tail)
        if relative:
            y_raw = relative.group("y") or relative.group("y2")
            if within_rounding(rel, y_raw):
                return [], 1
            if within_rounding(diff, y_raw):
                finding = self.finding(
                    Status.CONFIRMED, "relative_vs_pp_mixup",
                    f"把百分点差写成了相对变化：{y_raw}%",
                    severity=Severity.MAJOR,
                    message=(f"文中的数值等于百分点差，却写成了相对变化。"
                             f"应改为“提高 {pp_text} 个百分点”或“相对提高 {rel_text}%”。"),
                    location=self._locate(doc, s, relative.group(0)),
                    computation=computation + f"{y_raw}%",
                )
            else:
                finding = self.finding(
                    Status.CONFIRMED, "change_mismatch",
                    f"变化幅度计算不符：{relative.group(0)}",
                    severity=Severity.MAJOR,
                    message="按文中给出的起止值重算，与作者给出的相对变化不一致。",
                    location=self._locate(doc, s, relative.group(0)),
                    computation=computation + f"{y_raw}%",
                )
            return [finding], 1

        points = PERCENTAGE_POINT_RE.search(tail)
        if points:
            y_raw = points.group("y")
            if within_rounding(diff, y_raw):
                return [], 1
            if within_rounding(rel, y_raw):
                finding = self.finding(
                    Status.CONFIRMED, "relative_vs_pp_mixup",
                    f"把相对变化写成了百分点：{y_raw} 个百分点",
                    severity=Severity.MAJOR,
                    message=(f"文中的数值等于相对变化，却写成了百分点。"
                             f"应改为“相对提高 {rel_text}%”或“提高 {pp_text} 个百分点”。"),
                    location=self._locate(doc, s, points.group(0)),
                    computation=computation + f"{y_raw} 个百分点",
                )
            else:
                finding = self.finding(
                    Status.CONFIRMED, "change_mismatch",
                    f"变化幅度计算不符：{points.group(0)}",
                    severity=Severity.MAJOR,
                    message="按文中给出的起止值重算，与作者给出的百分点差不一致。",
                    location=self._locate(doc, s, points.group(0)),
                    computation=computation + f"{y_raw} 个百分点",
                )
            return [finding], 1

        plain = PLAIN_CHANGE_RE.search(tail)
        if plain:
            y_raw = plain.group("y") or plain.group("y2")
            if within_rounding(rel, y_raw):
                return [], 1
            if within_rounding(diff, y_raw):
                return [self.finding(
                    Status.ADVISORY, "pp_written_as_percent",
                    f"“提高 {y_raw}%”实为百分点差",
                    severity=Severity.MINOR,
                    message="数值等于百分点差。对百分比指标，“提高 x%”通常被理解为相对变化，建议写成“提高 x 个百分点”。",
                    location=self._locate(doc, s, plain.group(0)),
                    computation=computation + f"{y_raw}%",
                )], 1
            return [self.finding(
                Status.SUSPECTED, "change_mismatch",
                f"变化幅度计算不符：{plain.group(0)}",
                severity=Severity.MINOR,
                message="按文中给出的起止值重算，与作者给出的幅度不一致。",
                location=self._locate(doc, s, plain.group(0)),
                computation=computation + f"{y_raw}%",
            )], 1

        return [], 0

    # ---- 合计 ---------------------------------------------------------------

    def _detect_sum(self, doc: PaperDoc, s: Sentence) -> tuple[list[Finding], int]:
        total_match = None
        for pattern in SUM_TOTAL_PATTERNS:
            total_match = pattern.search(s.text)
            if total_match:
                break
        if not total_match:
            return [], 0
        parts_start = SUM_PARTS_START_RE.search(s.text, total_match.end())
        if not parts_start:
            return [], 0

        total = to_decimal(total_match.group("N"))
        unit = total_match.groupdict().get("unit")
        parts: list[tuple[str, Decimal]] = []
        parts_text = s.text[parts_start.end():]
        secondary = SECONDARY_COUNT_RE.search(parts_text)
        if secondary:
            parts_text = parts_text[:secondary.start()]
        for m in re.finditer(rf"(?<![A-Za-z0-9./:])(?P<num>{INT_COMMA}(?:\.\d+)?)(?![A-Za-z0-9])", parts_text):
            raw = m.group(0)
            if len(raw) > 1 and raw.startswith("0") and not raw.startswith("0."):
                continue  # 前导零编号/文章号（e0348496、0348496）不是计数
            if "." in raw:
                continue  # 小数不是计数
            if re.match(r"\s*[%％]", parts_text[m.end():]):
                continue  # 百分比不是计数
            # “stage 3”“grade 2”“week 4”里的数字是分期/分级/时间标签，不是样本数
            if re.search(r"\b(?:stage|phase|step|grade|class|level|group|type|arm|line|week|day|month|year|visit|cycle|"
                         r"figure|fig\.?|table|section|chapter|appendix|supplement(?:ary)?)\s*$",
                         parts_text[max(0, m.start() - 22):m.start()], re.I):
                continue
            if re.search(r"\b(?:stage|phase|step|grade|class|level)\s*$",
                         parts_text[max(0, m.start() - 22):m.start()], re.I):
                continue
            if unit and not re.match(rf"\s*{re.escape(unit)}", parts_text[m.end():]):
                continue  # 总数带单位时，只取同单位的部分
            value = to_decimal(raw)
            if Decimal(1900) <= value <= Decimal(2099):
                continue  # 年份不是样本数
            if value == total:
                continue  # 总数本身不是部分
            parts.append((raw, value))

        if len(parts) < 2:
            return [], 0
        total_parts = sum((value for _, value in parts), Decimal(0))
        if total_parts == total:
            return [], 1
        expr = " + ".join(raw for raw, _ in parts)
        return [self.finding(
            Status.SUSPECTED, "sum_mismatch",
            f"各部分之和与总数不符：{expr} ≠ {total_match.group('N')}",
            severity=Severity.MINOR,
            message="列举的部分可能不完整，请核对各部分数量与总数。",
            location=s.location,
            computation=f"{expr} = {fmt(total_parts, 0)}，文中总数为 {total_match.group('N')}",
        )], 1

    # ---- 表格合计 -----------------------------------------------------------

    def _check_number_format(self, doc: PaperDoc) -> list[Finding]:
        """表格同一列的数值格式应一致：同列至少 3 格是 “0.dddd”，某格却是 “0dddd”（漏写小数点）或 “0.dd.dd”。"""
        findings: list[Finding] = []
        page_text: dict[int, str] = {}
        for ln in doc.lines():
            page_text[ln.page] = page_text.get(ln.page, "") + " " + ln.text
        for table in doc.tables:
            if not table.rows or len(table.rows) < 4 or table.confidence < 0.6:
                continue
            header = table.rows[0]
            for col in range(1, len(header)):
                cells = [(r, table.rows[r][col].strip()) for r in range(1, len(table.rows)) if col < len(table.rows[r])]
                decimals = [len(m.group(1)) for _, text in cells if (m := re.fullmatch(r"\d\.(\d+)", text))]
                if len(decimals) < 3:
                    continue
                places = max(set(decimals), key=decimals.count)
                for r, text in cells:
                    bad = re.fullmatch(rf"0\d{{{places}}}", text) or re.fullmatch(r"\d+\.\d+\.\d+", text)
                    if not bad:
                        continue
                    if doc.pages and not re.search(rf"(?<![\d.]){re.escape(text)}(?![\d.])", page_text.get(table.page, "")):
                        continue      # 原文这一页没有这个数：表格切分把 “98.0 ± 0.1” 切成了 “98”“0 ±”“01”，不是论文的问题
                    suggestion = f"0.{text[1:]}" if text.startswith("0") and "." not in text else ""
                    bbox = table.cell_bboxes[r][col] if r < len(table.cell_bboxes) and col < len(table.cell_bboxes[r]) else None
                    name = f"表 {table.label}" if table.label else "表格"
                    row_name = table.rows[r][0].strip() or f"第 {r + 1} 行"
                    column = header[col].strip() or f"第 {col + 1} 列"
                    examples = "、".join(t for _, t in cells if re.fullmatch(r"\d\.\d+", t))[:40]
                    findings.append(self.finding(
                        Status.SUSPECTED, "table_number_malformed",
                        f"{name} “{row_name} / {column}” 的 “{text}” 格式异常" + (f"，疑似应为 {suggestion}" if suggestion else ""),
                        severity=Severity.MINOR,
                        message=f"同列其他数值都是 x.{'d' * places} 格式，这一格疑似漏写或多写了小数点，请核对原始数据。",
                        location=Location(page=table.page or 1, bboxes=[bbox] if bbox else table.location.bboxes,
                                          quote=text),
                        computation=f"同列数值：{examples}；本格为 {text}",
                    ))
        return findings

    def _check_table_totals(self, doc: PaperDoc) -> list[Finding]:
        """逐列累计数据行，遇到合计行就核算并清零。

        一张表可能包含多个分组面板（如 AO 分型、性别、对线各有一行 Total），
        必须在每个合计行之后清零，否则后一个合计会错误地累加前面分组的行。
        第一行如果本身就是数据（没有表头），则使用空表头并把第一行纳入数据。
        """
        findings: list[Finding] = []
        for table in doc.tables:
            if not table.rows or not _table_is_reliable(table):
                continue
            rows = table.rows
            header = list(rows[0])
            header_confident = True
            data_start = 1
            header_tail = [c.strip() for c in header[1:] if c.strip()]
            # 表头通常包含列名文字；如果首行除首格外几乎全是数字/括号数值，说明第一行其实是数据
            if header_tail and all(re.fullmatch(r"[\d.,()%％±\s\-–—]+", c) for c in header_tail) \
                    and any(re.search(r"\d", c) for c in header_tail):
                header = [""] * len(header)
                data_start = 0
                header_confident = False
            total_rows = [r for r in range(data_start, len(rows))
                          if rows[r] and TABLE_TOTAL_ROW_RE.match(rows[r][0].strip())]
            acc: dict[int, list[str]] = {}
            for r in range(data_start, len(rows)):
                row = rows[r] or []
                first = row[0].strip() if row else ""
                if r in total_rows:
                    total_cells = row
                    for col in range(1, min(len(header), len(total_cells))):
                        if re.search(r"\b(?:year|years|date|timepoint|月份|年份|年度)\b",
                                     header[col], re.I) or re.search(r"年份|年度|日期", header[col]):
                            continue
                        total_text = total_cells[col].strip()
                        tm = re.fullmatch(r"\s*(\d[\d,]*)\s*\(?\s*", total_text)
                        if not tm:
                            continue
                        total_text = tm.group(1)
                        data_texts = acc.get(col, [])
                        if len(data_texts) < 2:
                            continue
                        computed = sum((to_decimal(text) for text in data_texts), Decimal(0))
                        total = to_decimal(total_text)
                        # LSS 表等首行被并入子表头/分组行：去掉第一行数据后恰好等于合计，按解析问题跳过
                        if computed == total or (len(data_texts) >= 3 and
                                                 sum((to_decimal(t) for t in data_texts[1:]), Decimal(0)) == total):
                            continue
                        collapsed = _collapse_hierarchical_rows(data_texts) if len(data_texts) >= 3 else None
                        if collapsed is not None:
                            if sum((to_decimal(t) for t in collapsed), Decimal(0)) == total:
                                continue      # 父行 + 子行同时列出，折叠后与合计一致
                            data_texts = collapsed      # 报告时只列顶层行，避免把重复累加当成差额
                            computed = sum((to_decimal(t) for t in data_texts), Decimal(0))
                        bbox = None
                        if r < len(table.cell_bboxes) and col < len(table.cell_bboxes[r]):
                            bbox = table.cell_bboxes[r][col]
                        location = Location(page=table.page or 1,
                                            bboxes=[bbox] if bbox else table.location.bboxes,
                                            quote=total_text)
                        name = f"表 {table.label}" if table.label else "表格"
                        column = header[col].strip() or f"第 {col + 1} 列"
                        status = Status.CONFIRMED if header_confident else Status.SUSPECTED
                        findings.append(self.finding(
                            status, "table_total_mismatch", f"{name} “{column}”列合计不符",
                            severity=Severity.MAJOR,
                            message=("各数据行相加与合计行不一致，请核对原表。" if header_confident else
                                     "表格首行疑似数据行，列结构由规则推断；各数据行相加与合计行不一致，请核对原表。"),
                            location=location,
                            computation=f"{' + '.join(data_texts)} = {fmt(computed, 0)}，表中合计为 {total_text}",
                        ))
                    acc = {}      # 合计行之后进入下一个分组面板，重新累计
                    continue
                # 数据行：首列为空且无任何数值的是分组/说明行，直接跳过；非空行累计各纯数字列
                if not first and not any(str(c).strip() for c in row[1:]):
                    continue
                for col in range(1, min(len(header), len(row))):
                    text = str(row[col]).strip()
                    # 有些表格把 “5 (12.3%)” 拆成 “5 (” 和 “12.3%)”，计数格按 “数字 + 左括号” 读取
                    nm = re.fullmatch(r"(\d[\d,]*)\s*\(?", text)
                    if not nm:
                        continue
                    text = nm.group(1)
                    if len(text) > 1 and text.startswith("0"):
                        continue      # 前导零是被截断的小数（如 021 实为 0.21），不是整数计数
                    if len(text) > 12:
                        continue      # 超长编号/文章号，不是计数
                    acc.setdefault(col, []).append(text)
        return findings

    def _check_table_bounds(self, doc: PaperDoc) -> list[Finding]:
        """指标列的取值应落在定义范围内（如准确率、错误率为 0–100%）。

        取值范围来自 config/metrics.yaml；只检查纯数字单元格，带 ± 或不等号的格跳过。
        表格解析置信度低时结论降为疑似，避免把列错位当成论文问题。

        表注里的指标只在“方法 + 一个数值列”的简单表格中作为列指标兜底；
        多列表格必须由列头命中指标，否则会把 BLEU 表注套到训练开销（10^19）列上。
        """
        vocab = load_vocabulary(config.CONFIG_DIR)
        findings: list[Finding] = []
        for table in doc.tables:
            if not table.rows or not _table_is_reliable(table):
                continue
            header = table.rows[0]
            caption_metric = vocab.metric_in(table.caption or "")
            for col in range(1, len(header)):
                header_cell = header[col].strip()
                if not header_cell:
                    continue
                if re.search(r"年份|年度|日期", header[col]) or re.fullmatch(r"\s*(?:year|years|date|timepoint)\s*", header[col], re.I):
                    continue
                metric = vocab.metric_in(header_cell)
                if metric is not None and not _explicit_metric_text(header_cell):
                    metric = None         # “MC_CER” 等变量名里含 cer 别名，不代表这一列是错误率
                if metric is None and caption_metric and len(header) == 2 \
                        and _explicit_metric_text(table.caption or ""):
                    metric = caption_metric
                if not metric or not metric.bounds:
                    continue
                cells = []      # (行号, 原文, 数值, 是否带百分号)
                for row in range(1, len(table.rows)):
                    if col >= len(table.rows[row]):
                        continue
                    if not table.rows[row][0].strip() and any(cell.strip() for cell in table.rows[row][1:]):
                        # 首列为空的分组/续行（如 2^10 序列长度组头），不是数据行
                        continue
                    if TABLE_TOTAL_ROW_RE.match(table.rows[row][0].strip()):
                        continue
                    previous = table.rows[row][col - 1].strip() if col > 0 else ""
                    if previous in {"·", "×"} or previous.endswith(("·", "×")):
                        # 科学计数法被表格切分：'2.3', '·', '1019'；'1019' 是 10^19 的指数部分
                        continue
                    text = table.rows[row][col].strip()
                    m = CELL_NUMBER_RE.match(text)
                    if m:
                        cells.append((row, text, Decimal(m.group("v")), bool(m.group("pct"))))
                if not cells:
                    continue
                # 全列都是 0–1 的小数写法且没有百分号时，按 0–1 的范围比较
                fraction = all(cell[2] <= 1 for cell in cells) and not any(cell[3] for cell in cells)
                lo, hi = metric.bounds
                if fraction:
                    lo, hi = lo / 100, hi / 100
                for row, text, value, _ in cells:
                    if Decimal(str(lo)) <= value <= Decimal(str(hi)):
                        continue
                    bbox = None
                    if row < len(table.cell_bboxes) and col < len(table.cell_bboxes[row]):
                        bbox = table.cell_bboxes[row][col]
                    status = Status.CONFIRMED if table.confidence >= 0.7 else Status.SUSPECTED
                    name = f"表 {table.label}" if table.label else "表格"
                    row_name = table.rows[row][0].strip() or f"第 {row + 1} 行"
                    column = header[col].strip()
                    findings.append(self.finding(
                        status, "value_out_of_bounds",
                        f"{name} 中 {metric.display_name} 取值越界：{text}",
                        severity=Severity.MAJOR,
                        message=f"“{row_name} / {column}”的值超出常见范围，可能是排印错误或表格列错位，请核对原表。",
                        location=Location(page=table.page or 1,
                                          bboxes=[bbox] if bbox else table.location.bboxes, quote=text),
                        computation=f"{text} 不在 {lo}–{hi} 范围内（{metric.display_name}）",
                    ))
        return findings
