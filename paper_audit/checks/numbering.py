"""文中编号对应：正文提到的编号是否真的存在，存在的对象是否被提到过。

已实现（可作为写法示例）：
    reason_code               结论      严重程度   含义
    citation_number_missing   确认问题  重要       正文引用了参考文献表中不存在的编号
    reference_not_cited       提示      一般       参考文献从未在正文中被引用
    figure_number_missing     确认问题  重要       正文提到的图不存在
    subfigure_missing         确认问题  一般       正文提到的子图（如 2e）在图注中不存在
    table_number_missing      确认问题  重要       正文提到的表不存在
    equation_number_missing   确认问题  一般       正文提到的公式编号不存在
    figure_not_mentioned      提示      一般       图在正文中没有被提及
    table_not_mentioned       提示      一般       表在正文中没有被提及
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..models import Evidence, Finding, PaperDoc, Sentence, Severity, Status
from ..parser import canonical_label, locate_text
from .base import Check, CheckContext, CheckOutcome, register

# 编号：1、S1（附录）、2-1 / 2.1（学位论文按章编号）。比较时用 canonical_label，“2.1”“2-1”视为同一个
LABEL = r"S?\d+(?:[.\-–—]\d+)?"

# 正文中的图、表、公式提及
FIGURE_RE = re.compile(rf"(?:Figs?\.|Figures?)\s*({LABEL})([a-z])?(?![a-z])", re.I)
TABLE_RE = re.compile(rf"(?:Tables?|Tab\.)\s*({LABEL})", re.I)
EQUATION_RE = re.compile(rf"(?:Eqs?\.|Equations?)\s*\(({LABEL})\)", re.I)
CN_FIGURE_RE = re.compile(rf"图\s*({LABEL})\s*(?:[（(]([a-z])[)）])?")
CN_TABLE_RE = re.compile(rf"表\s*({LABEL})")
CN_EQUATION_RE = re.compile(rf"(?:式|公式)\s*[（(]({LABEL})[)）]")


@dataclass
class _Mention:
    kind: str                # figure / table / equation
    label: str
    subfigures: list[str]
    raw: str
    sentence: Sentence


@register
class NumberingCheck(Check):
    id = "numbering"
    name = "文中编号对应"
    description = "正文中的文献编号、图号、表号、子图号、公式号是否存在，有没有从未被引用的文献和图表。"
    order = 30

    def run(self, ctx: CheckContext) -> CheckOutcome:
        doc = ctx.doc
        findings = self._check_citations(doc)
        mentions = self._collect_mentions(doc)
        findings += self._check_figures(doc, mentions)
        findings += self._check_tables(doc, mentions)
        findings += self._check_equations(doc, mentions)
        problems = sum(1 for f in findings if f.status == Status.CONFIRMED)
        summary = (f"检查了 {len(doc.citations)} 处文献引用、{len(mentions)} 处图表公式提及；"
                   f"确认问题 {problems} 个，提示 {len(findings) - problems} 个。")
        return CheckOutcome(findings=findings, summary=summary)

    # ---- 文献编号 -------------------------------------------------------------

    def _check_citations(self, doc: PaperDoc) -> list[Finding]:
        if not doc.references:
            return []    # 没有解析出参考文献表时不做判断，避免把所有引用都报成“不存在”
        known = {r.label for r in doc.references}
        numbers = sorted(int(x) for x in known if x.isdigit())
        listed = f"编号 {numbers[0]}–{numbers[-1]}" if numbers else "编号见参考文献表"
        findings: list[Finding] = []
        cited: set[str] = set()
        reported: set[str] = set()

        for c in doc.citations:
            for label in c.labels:
                cited.add(label)
                if label in known or label in reported:
                    continue
                reported.add(label)           # 同一个不存在的编号只报一次（第一次出现的位置）
                sentence = doc.sentence(c.sentence_id)
                findings.append(self.finding(
                    Status.CONFIRMED, "citation_number_missing", f"正文引用了不存在的文献编号 [{label}]",
                    severity=Severity.MAJOR,
                    message=f"参考文献表共 {len(known)} 条（{listed}），没有编号 [{label}]。",
                    location=c.location,
                    evidence=[Evidence(label="所在句子", text=sentence.text)] if sentence else [],
                ))

        for ref in doc.references:
            if ref.label not in cited:
                findings.append(self.finding(
                    Status.ADVISORY, "reference_not_cited", f"参考文献 [{ref.label}] 在正文中没有被引用",
                    message="请确认是否漏写了引用，或者删除这条文献。", location=ref.location,
                ))
        return findings

    # ---- 图、表、公式 ---------------------------------------------------------

    @staticmethod
    def _collect_mentions(doc: PaperDoc) -> list[_Mention]:
        raw = NumberingCheck._raw_mentions(doc)
        known = {"figure": {canonical_label(f.label) for f in doc.figures},
                 "table": {canonical_label(t.label) for t in doc.tables},
                 "equation": {canonical_label(e.label) for e in doc.equations}}
        mentions: list[_Mention] = []
        for m in raw:
            m.label = canonical_label(m.label)
            mentions += _expand_range(m, known[m.kind])
        return mentions

    @staticmethod
    def _raw_mentions(doc: PaperDoc) -> list[_Mention]:
        mentions: list[_Mention] = []
        for s in doc.sentences:
            for m in FIGURE_RE.finditer(s.text):
                mentions.append(_Mention("figure", m.group(1),
                                         [m.group(2)] if m.group(2) else [], m.group(0), s))
            for m in CN_FIGURE_RE.finditer(s.text):
                mentions.append(_Mention("figure", m.group(1),
                                         [m.group(2)] if m.group(2) else [], m.group(0), s))
            for m in TABLE_RE.finditer(s.text):
                mentions.append(_Mention("table", m.group(1), [], m.group(0), s))
            for m in CN_TABLE_RE.finditer(s.text):
                mentions.append(_Mention("table", m.group(1), [], m.group(0), s))
            for m in EQUATION_RE.finditer(s.text):
                mentions.append(_Mention("equation", m.group(1), [], m.group(0), s))
            for m in CN_EQUATION_RE.finditer(s.text):
                mentions.append(_Mention("equation", m.group(1), [], m.group(0), s))
        return mentions

    def _check_figures(self, doc: PaperDoc, mentions: list[_Mention]) -> list[Finding]:
        figures = {canonical_label(f.label): f for f in doc.figures}
        if not figures:
            return []        # 一个图注都没解析出来时跳过，避免把所有提及都报成“不存在”
        findings: list[Finding] = []
        reported_missing: set[str] = set()
        reported_sub: set[tuple[str, str]] = set()
        for m in (x for x in mentions if x.kind == "figure"):
            if m.label not in figures:
                if m.label in reported_missing:
                    continue
                reported_missing.add(m.label)
                findings.append(self.finding(
                    Status.CONFIRMED, "figure_number_missing", f"正文提到的图 {m.label} 不存在",
                    severity=Severity.MAJOR, message=f"论文中只有{_label_text('图', [f.label for f in figures.values()])}。",
                    location=self._locate(doc, m)))
                continue
            fig = figures[m.label]
            for letter in m.subfigures:
                if fig.subfigures and letter not in fig.subfigures and (m.label, letter) not in reported_sub:
                    reported_sub.add((m.label, letter))
                    findings.append(self.finding(
                        Status.CONFIRMED, "subfigure_missing", f"图 {fig.label} 没有子图 {letter}",
                        severity=Severity.MINOR,
                        message=f"图注中列出的子图为 {fig.subfigures[0]}–{fig.subfigures[-1]}。",
                        location=self._locate(doc, m)))

        mentioned = {m.label for m in mentions if m.kind == "figure" and m.label in figures}
        for label, fig in figures.items():
            if label not in mentioned:
                findings.append(self.finding(
                    Status.ADVISORY, "figure_not_mentioned", f"图 {fig.label} 在正文中没有被提及",
                    severity=Severity.MINOR, location=fig.location))
        return findings

    def _check_tables(self, doc: PaperDoc, mentions: list[_Mention]) -> list[Finding]:
        tables = {canonical_label(t.label): t for t in doc.tables}
        if not tables:
            return []
        findings: list[Finding] = []
        reported_missing: set[str] = set()
        for m in (x for x in mentions if x.kind == "table"):
            if m.label not in tables:
                if m.label in reported_missing:
                    continue
                reported_missing.add(m.label)
                findings.append(self.finding(
                    Status.CONFIRMED, "table_number_missing", f"正文提到的表 {m.label} 不存在",
                    severity=Severity.MAJOR, message=f"论文中只有{_label_text('表', [t.label for t in tables.values()])}。",
                    location=self._locate(doc, m)))

        mentioned = {m.label for m in mentions if m.kind == "table" and m.label in tables}
        for label, table in tables.items():
            if label not in mentioned:
                findings.append(self.finding(
                    Status.ADVISORY, "table_not_mentioned", f"表 {table.label} 在正文中没有被提及",
                    severity=Severity.MINOR, location=table.location))
        return findings

    def _check_equations(self, doc: PaperDoc, mentions: list[_Mention]) -> list[Finding]:
        equations = {canonical_label(e.label): e for e in doc.equations}
        if not equations:
            return []
        findings: list[Finding] = []
        reported: set[str] = set()
        for m in (x for x in mentions if x.kind == "equation"):
            if m.label not in equations and m.label not in reported:
                reported.add(m.label)
                findings.append(self.finding(
                    Status.CONFIRMED, "equation_number_missing", f"正文提到的公式 ({m.label}) 不存在",
                    severity=Severity.MINOR,
                    message=f"识别到的公式编号：{'、'.join(_ordered_labels([e.label for e in equations.values()]))}。",
                    location=self._locate(doc, m)))
        return findings

    @staticmethod
    def _locate(doc: PaperDoc, mention: _Mention):
        return locate_text(doc, mention.raw, page=mention.sentence.location.page) or mention.sentence.location


def _expand_range(m: _Mention, known: set[str]) -> list[_Mention]:
    """“Figs. 2-4” 在按章编号的论文里是图 2-4，在普通论文里是图 2 到图 4。

    编号本身存在、或论文用的就是按章编号（有带“-”的编号）时，按一个编号处理；否则按区间展开。
    """
    if "-" not in m.label or m.label in known or any("-" in k for k in known):
        return [m]
    a, b = m.label.split("-", 1)
    if not (a.isdigit() and b.isdigit()) or not 0 < int(b) - int(a) <= 20:
        return [m]
    return [_Mention(m.kind, str(n), [], m.raw, m.sentence) for n in range(int(a), int(b) + 1)]


def _label_key(label: str) -> tuple:
    return tuple(int(part) if part.isdigit() else 10 ** 6 for part in re.split(r"[.\-]", label.lstrip("S")))


def _ordered_labels(labels) -> list[str]:
    return sorted(labels, key=lambda x: (x.startswith("S"), _label_key(x), x))


def _label_text(prefix: str, labels) -> str:
    return "、".join(f"{prefix} {label}" for label in _ordered_labels(labels))
