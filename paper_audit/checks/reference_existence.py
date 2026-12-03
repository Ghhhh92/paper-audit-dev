"""参考文献真实性：按 DOI 或题名、作者到 Crossref 核实文献是否存在。

有 DOI 时先查 Crossref；DOI 查不到或题名不相符时，再按题名检索并打分。
查不到可靠记录的标为“待核实”，不判定为编造。核验逻辑与缓存放在 _crossref.py，供 T6 复用。
"""

from __future__ import annotations

from ..models import Evidence, Severity, Status
from ._crossref import resolve
from .base import Check, CheckContext, CheckOutcome, register


@register
class ReferenceExistenceCheck(Check):
    id = "reference_existence"
    name = "参考文献真实性"
    description = "按 DOI 或题名、作者核实文献是否存在，查不到可靠记录的标为“待核实”。"
    order = 10

    def run(self, ctx: CheckContext) -> CheckOutcome:
        refs = ctx.doc.references
        if not refs:
            return self.not_applicable("论文没有参考文献表")
        if ctx.services.http is None:
            return self.not_assessable("offline", "离线模式，未核验参考文献")

        findings = []
        verified = to_verify = errors = 0
        for ref in refs:
            result = resolve(ctx.services.http, ref)
            if result.status == "verified":
                verified += 1
                continue
            if result.status == "error":
                errors += 1
                findings.append(self.finding(
                    Status.NOT_ASSESSABLE, "source_error", f"参考文献 [{ref.label}] 查询失败",
                    severity=Severity.INFO, location=ref.location,
                    message=result.error or "查询外部数据库失败，请稍后重试。"))
                continue

            to_verify += 1
            if result.doi_not_found:
                reason = "doi_not_found"
            elif result.status == "weak_match":
                reason = "weak_match"
            else:
                reason = "not_found"
            severity = Severity.MAJOR if reason in ("doi_not_found", "not_found") else Severity.MINOR
            message = "未在 Crossref 中找到可靠记录，不等于文献不存在，请人工核对。"
            if result.doi_not_found and ref.doi:
                message += f" DOI {ref.doi} 无法解析。"
            evidence = []
            if result.candidates:
                best_score, best = result.candidates[0]
                evidence.append(Evidence(
                    label="最相近的记录",
                    text=_record_title(best),
                    url=best.get("URL") or (f"https://doi.org/{best.get('DOI')}" if best.get("DOI") else ""),
                ))
            findings.append(self.finding(
                Status.TO_VERIFY, reason, f"参考文献 [{ref.label}] 待核实",
                severity=severity, message=message, location=ref.location, evidence=evidence,
            ))

        summary = (f"核验了 {len(refs)} 条参考文献：已核实 {verified} 条，待核实 {to_verify} 条"
                   + (f"，查询失败 {errors} 条" if errors else "") + "。")
        return CheckOutcome(findings=findings, summary=summary)


def _record_title(record: dict) -> str:
    titles = record.get("title") or [""]
    return str(titles[0]) if titles else ""
