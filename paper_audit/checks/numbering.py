"""文中编号对应：正文提到的编号是否真的存在，存在的对象是否被提到过。

已实现（可作为写法示例）：
    reason_code               结论      严重程度   含义
    citation_number_missing   确认问题  重要       正文引用了参考文献表中不存在的编号
    reference_not_cited       提示      一般       参考文献从未在正文中被引用

待实现（任务 T3，见 TRAE_GUIDE.md）：
    figure_number_missing     确认问题  重要       正文提到的图不存在
    subfigure_missing         确认问题  一般       正文提到的子图（如 2e）在图注中不存在
    table_number_missing      确认问题  重要       正文提到的表不存在
    equation_number_missing   确认问题  一般       正文提到的公式编号不存在
    figure_not_mentioned      提示      一般       图在正文中没有被提及
    table_not_mentioned       提示      一般       表在正文中没有被提及
"""

from __future__ import annotations

from ..models import Evidence, Finding, PaperDoc, Severity, Status
from .base import Check, CheckContext, CheckOutcome, register


@register
class NumberingCheck(Check):
    id = "numbering"
    name = "文中编号对应"
    description = "正文中的文献编号、图号、表号、子图号、公式号是否存在，有没有从未被引用的文献和图表。"
    order = 30

    def run(self, ctx: CheckContext) -> CheckOutcome:
        doc = ctx.doc
        findings = self._check_citations(doc)
        # 任务 T3：在这里依次加上图、表、公式的检查，例如
        # findings += self._check_figures(doc)
        problems = sum(1 for f in findings if f.status == Status.CONFIRMED)
        summary = (f"检查了 {len(doc.citations)} 处文献引用、{len(doc.references)} 条参考文献，"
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
