"""参考文献真实性：按 DOI 或题名、作者到 Crossref 核实文献是否存在。

有 DOI 时先查 Crossref，Crossref 没有时再查 DataCite；DOI 查不到或题名不相符时，再按题名检索并打分。
Crossref 题名检索没有可靠匹配时，可按 PA_EXTRA_SOURCES 查询 OpenAlex、Semantic Scholar、arXiv、DBLP
（默认关闭）。查不到可靠记录的标为“待核实”，不判定为编造。核验逻辑与缓存放在 _crossref.py，供 T6 复用。

Crossref 覆盖不到的文献不标“待核实”，而是“无法判断”，并说明原因：
- 中文文献（多数中文期刊、学位论文、图书不在 Crossref 登记）；
- 专著、学位论文、标准、专利、报告、报纸、网页等 Crossref 收录很少的类型（GB/T 7714 类型标识）；
- DOI 存在但不是 Crossref 登记的（拿不到题名，无法比对）。
DOI 在 doi.org 也查不到时，无论中英文都标“待核实”：这是可以确定的异常。
"""

from __future__ import annotations

from urllib.parse import quote

from ..models import Evidence, Severity, Status
from ._crossref import _has_cjk, resolve, resolve_all

# Crossref 主要收录期刊论文、会议论文和部分图书；以下 GB/T 7714 类型查不到很正常
UNCOVERED_TYPES = {"M": "专著", "D": "学位论文", "R": "报告", "S": "标准", "P": "专利", "N": "报纸",
                   "G": "汇编", "Z": "其他文献", "EB": "网络资源", "DB": "数据库", "CP": "计算机程序"}
from .base import Check, CheckContext, CheckOutcome, register


@register
class ReferenceExistenceCheck(Check):
    id = "reference_existence"
    name = "参考文献真实性"
    description = "按 DOI 或题名、作者核实文献是否存在，查不到可靠记录的标为“待核实”。"
    order = 10
    default_config = {"workers": 4}

    def run(self, ctx: CheckContext) -> CheckOutcome:
        refs = ctx.doc.references
        if not refs:
            return self.not_applicable("论文没有参考文献表")
        if ctx.services.http is None:
            return self.not_assessable("offline", "离线模式，未核验参考文献")
        adjudicator = getattr(ctx.services.llm, "adjudicate_reference", None)
        resolvable = [ref for ref in refs if _can_resolve(ref)]
        resolve_all(ctx.services.http, resolvable, workers=ctx.cfg("workers", 4), adjudicator=adjudicator)

        findings = []
        verified = to_verify = errors = uncovered = 0
        for ref in refs:
            if not _can_resolve(ref):
                uncovered += 1
                findings.append(self.finding(
                    Status.NOT_ASSESSABLE, "reference_parse_incomplete",
                    f"参考文献 [{ref.label}] 解析不完整，无法自动核验",
                    severity=Severity.INFO, location=ref.location,
                    message="这条文献的题名、作者等字段没有解析出来，系统无法检索；请对照原文人工核对。",
                    evidence=[Evidence(label="原文", text=ref.raw[:200])], ref_label=ref.label))
                continue
            result = resolve(ctx.services.http, ref, adjudicator=adjudicator)
            if result.status == "verified":
                verified += 1
                continue
            if result.status == "doi_registered":
                uncovered += 1
                findings.append(self.finding(
                    Status.NOT_ASSESSABLE, "doi_not_in_crossref", f"参考文献 [{ref.label}] 的 DOI 有效，但无法自动比对",
                    severity=Severity.INFO, location=ref.location,
                    message="该 DOI 已在 doi.org 登记，但不是 Crossref 登记的（中文期刊常见），"
                            "系统拿不到它的题名和作者，请打开链接核对是否为同一篇文献。",
                    evidence=[Evidence(label="DOI 链接", text=ref.doi, url=f"https://doi.org/{ref.doi}")],
                    ref_label=ref.label))
                continue
            if not result.doi_not_found and result.status != "error" and _uncovered_reason(ref):
                uncovered += 1
                findings.append(self.finding(
                    Status.NOT_ASSESSABLE, _uncovered_reason(ref)[0], f"参考文献 [{ref.label}] 无法自动核验",
                    severity=Severity.INFO, location=ref.location, message=_uncovered_reason(ref)[1],
                    evidence=[Evidence(label="在百度学术中检索", text=ref.title or ref.raw[:80],
                                       url="https://xueshu.baidu.com/s?wd=" + quote(ref.title or ref.raw[:80]))],
                    ref_label=ref.label))
                continue
            if result.status == "error":
                errors += 1
                findings.append(self.finding(
                    Status.NOT_ASSESSABLE, "source_error", f"参考文献 [{ref.label}] 查询失败",
                    severity=Severity.INFO, location=ref.location,
                    message=result.error or "查询外部数据库失败，请稍后重试。", ref_label=ref.label))
                continue

            to_verify += 1
            if result.doi_not_found:
                reason = "doi_not_found"
            elif result.status == "weak_match":
                reason = "weak_match"
            else:
                reason = "not_found"
            severity = Severity.MAJOR if reason in ("doi_not_found", "not_found") else Severity.MINOR
            message = "未在 Crossref 等外部数据库中找到可靠记录，不等于文献不存在，请人工核对。"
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
                ref_label=ref.label,
            ))

        summary = (f"核验了 {len(refs)} 条参考文献：已核实 {verified} 条，待核实 {to_verify} 条"
                   + (f"，无法自动核验 {uncovered} 条" if uncovered else "")
                   + (f"，查询失败 {errors} 条" if errors else "") + "。")
        return CheckOutcome(findings=findings, summary=summary)


def _can_resolve(ref) -> bool:
    """题名或标识符至少有一个，且解析置信度不是“基本没解析出来”。"""
    if (ref.doi or ref.arxiv_id) and ref.confidence >= 0.5:
        return True
    return ref.confidence >= 0.5 and bool((ref.title or "").strip())


def _uncovered_reason(ref) -> tuple[str, str] | None:
    """Crossref 覆盖不到这条文献的原因：(原因代码, 说明)；能覆盖时返回 None。"""
    if _has_cjk(ref.title) or any(_has_cjk(a) for a in ref.authors[:1]):
        return ("cjk_not_supported", "中文文献大多没有在 Crossref 登记，系统暂时无法自动核验。"
                "这不代表文献有问题，请在中国知网、万方等数据库核对。")
    if ref.doc_type in UNCOVERED_TYPES:
        kind = UNCOVERED_TYPES[ref.doc_type]
        return ("type_not_supported", f"该文献是{kind}，Crossref 对这类文献收录很少，系统无法自动核验，请人工核对。")
    return None


def _record_title(record: dict) -> str:
    titles = record.get("title") or [""]
    return str(titles[0]) if titles else ""
