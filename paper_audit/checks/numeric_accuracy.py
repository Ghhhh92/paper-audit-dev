"""数值计算准确性：重新计算文中的占比、合计、变化幅度。

已实现（可作为写法示例）：
    reason_code       结论              严重程度  含义
    ratio_mismatch    确认问题/疑似问题  重要      “n (x%)” 或 “n/N (x%)” 中的百分比与重新计算的结果不符

    “n/N (x%)” 分母写明了，算错即确认问题。
    “n (x%)” 的分母要从句中找（“of the 120 …”“共 120 例”）：同一句中另有一个 “n (x%)” 用这个分母算是对的，
    说明分母找对了，判为确认问题；否则判为疑似问题。

待实现（见 TRAE_GUIDE.md）：
    任务 T1  relative_vs_pp_mixup / change_mismatch / pp_written_as_percent   百分点与相对变化
    任务 T2  sum_mismatch                                                    各部分之和与总数不符
    任务 T4  table_total_mismatch                                            表格合计行不符

新增一种写法：写一个 _detect_xxx(self, doc, sentence) 方法，返回 (发现项列表, 核算了几处)，
再把方法名加到 SENTENCE_DETECTORS。
"""

from __future__ import annotations

import re
from decimal import Decimal

from ..models import Finding, Location, PaperDoc, Sentence, Severity, Status
from ..parser import locate_text
from ._numbers import decimals_of, fmt, to_decimal, within_rounding
from .base import Check, CheckContext, CheckOutcome, register

NUM = r"\d+(?:\.\d+)?"

# “45/120 (37.5%)”
EXPLICIT_RATIO_RE = re.compile(rf"(?<![\d.])(?P<n>\d+)\s*/\s*(?P<N>\d+)\s*[(（]\s*(?P<p>{NUM})\s*[%％]\s*[)）]")
# “45 (37.5%)”，n 只取整数；前面是 “/” 的属于上一种写法
COUNT_PERCENT_RE = re.compile(rf"(?<![\d./])(?P<n>\d+)\s*[(（]\s*(?P<p>{NUM})\s*[%％]\s*[)）]")
# 句中的总数（分母）
TOTAL_PATTERNS = [
    re.compile(r"\bof (?:the |all |these )?(?P<N>\d+)\b", re.I),
    re.compile(r"\b(?P<N>\d+) (?:participants|patients|subjects|respondents|samples|images|cases)\b", re.I),
    re.compile(r"共\s*(?P<N>\d+)\s*(?:例|人|名|个|张|份)"),
]


@register
class NumericAccuracyCheck(Check):
    id = "numeric_accuracy"
    name = "数值计算准确性"
    description = "重新计算占比、合计和提升幅度，区分“提高几个百分点”和“相对提高百分之几”。"
    order = 60

    # 逐句运行的检测方法，按顺序调用
    SENTENCE_DETECTORS = ("_detect_explicit_ratio", "_detect_count_percent")

    def run(self, ctx: CheckContext) -> CheckOutcome:
        doc = ctx.doc
        findings: list[Finding] = []
        checked = 0
        for sentence in doc.sentences:
            for name in self.SENTENCE_DETECTORS:
                found, n = getattr(self, name)(doc, sentence)
                findings += found
                checked += n
        # 任务 T4：表格合计的检查不是逐句的，在这里调用，例如 findings += self._check_table_totals(doc)
        summary = f"核算了 {checked} 处数值，发现 {len(findings)} 处不符。"
        return CheckOutcome(findings=findings, summary=summary)

    # ---- 占比 ---------------------------------------------------------------

    def _detect_explicit_ratio(self, doc: PaperDoc, s: Sentence) -> tuple[list[Finding], int]:
        findings, checked = [], 0
        for m in EXPLICIT_RATIO_RE.finditer(s.text):
            n, total, reported = to_decimal(m.group("n")), to_decimal(m.group("N")), m.group("p")
            if total == 0:
                continue
            checked += 1
            computed = n / total * 100
            if not within_rounding(computed, reported):
                findings.append(self._ratio_finding(doc, s, m.group(0), Status.CONFIRMED, m.group("n"),
                                                    m.group("N"), computed, reported))
        return findings, checked

    def _detect_count_percent(self, doc: PaperDoc, s: Sentence) -> tuple[list[Finding], int]:
        pairs = list(COUNT_PERCENT_RE.finditer(s.text))
        total_raw = self._find_total(s.text)
        if not pairs or total_raw is None or to_decimal(total_raw) == 0:
            return [], 0
        total = to_decimal(total_raw)
        results = []      # (匹配, 重算结果, 是否一致)
        for m in pairs:
            n = to_decimal(m.group("n"))
            if n > total:
                continue  # 部分大于总数，说明找到的“总数”不是这个比例的分母
            computed = n / total * 100
            results.append((m, computed, within_rounding(computed, m.group("p"))))
        consistent = sum(1 for *_, ok in results if ok)
        findings = []
        for m, computed, ok in results:
            if ok:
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
