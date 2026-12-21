"""解析质量契约：给图、表、文献、公式标注解析完整度，并据此降低结论强度。

解析器只负责“尽量解析”，这里负责回答“这个对象到底解析得怎么样”：
    parsed   字段/内容完整，可以参与强结论
    partial  能定位但字段不全，只能参与弱结论
    missing 基本没解析出来，相关核查项不应给出“确认问题”

页面级信号（read_status、scanned）用于混合文档：只有问题所在页的文字层不完整时，
才把这一页的“确认问题”降为疑似，不影响其他页。

置信度是规则给出的保守估计，不是统计概率；阈值集中在这里，方便按评测结果调整。
"""

from __future__ import annotations

from typing import Any

from .models import Figure, PaperDoc, Reference, Status, Table

# 断言“某对象不存在”的结论依赖该类对象解析完整；整类对象都没有高置信结果时降级
ABSENCE_REASONS = {
    "figure_number_missing": "figure",
    "subfigure_missing": "figure",
    "table_number_missing": "table",
    "equation_number_missing": "equation",
}
CONFIDENT = 0.6          # 达到这个置信度才允许支撑“确认问题”
LOW = 0.5                # 低于这个置信度视为基本不可用


def assess_parse_quality(doc: PaperDoc) -> dict[str, Any]:
    """就地标注每个对象的 parse_status/confidence，并在 doc.parse_quality 中汇总。"""
    timings = doc.parse_quality.get("timings") if isinstance(doc.parse_quality, dict) else None
    for ref in doc.references:
        _assess_reference(ref)
    for figure in doc.figures:
        _assess_figure(figure)
    for table in doc.tables:
        _assess_table(table)
    for equation in doc.equations:
        _assess_equation(equation)
    doc.parse_quality = {
        "references": _summary(doc.references),
        "figures": _summary(doc.figures),
        "tables": _summary(doc.tables),
        "equations": _summary(doc.equations),
        "pages": _page_summary(doc.pages),
    }
    if timings:
        doc.parse_quality["timings"] = timings      # 保留 pipeline 的阶段耗时，便于定位瓶颈
    return doc.parse_quality


def downgrade_low_confidence(doc: PaperDoc, findings: list) -> int:
    """把依赖低置信解析结果的“确认问题”降为“疑似问题”，返回降级条数。"""
    confident = {
        "figure": sum(1 for f in doc.figures if f.confidence >= CONFIDENT),
        "table": sum(1 for t in doc.tables if t.confidence >= CONFIDENT),
        "equation": sum(1 for e in doc.equations if e.confidence >= CONFIDENT),
    }
    refs = {ref.label: ref for ref in doc.references}
    pages = {page.number: page for page in doc.pages}
    downgraded = 0
    for finding in findings:
        if finding.status != Status.CONFIRMED:
            continue
        if (finding.details or {}).get("ocr_downgrade_exempt"):
            continue          # 外部 DOI+题名强匹配的状态结论不依赖扫描页 OCR 文本
        reason = ABSENCE_REASONS.get(finding.reason_code)
        note = ""
        if reason and confident[reason] == 0:
            note = f"{_label(reason)}整体解析置信度低，相关结论已降为疑似"
        elif finding.ref_label and finding.ref_label in refs:
            ref = refs[finding.ref_label]
            if ref.confidence < LOW:
                note = f"参考文献 [{ref.label}] 解析置信度低，相关结论已降为疑似"
        elif finding.location and finding.location.page in pages:
            # 只有这一页文字层不完整时，只降级落在这一页的问题，而不是整篇降级
            note = _page_note(pages[finding.location.page])
        if note:
            finding.status = Status.SUSPECTED
            finding.details = {**finding.details, "parse_downgrade": note}
            finding.message = f"{finding.message}（{note}）" if finding.message else note
            downgraded += 1
    return downgraded


def _assess_reference(ref: Reference) -> None:
    raw = (ref.raw or "").strip()
    has_title = bool((ref.title or "").strip())
    has_identifier = bool((ref.doi or "").strip() or (ref.arxiv_id or "").strip())
    if not raw and not has_title and not has_identifier:
        _set(ref, "missing", 0.1)
        return
    if not has_title and not has_identifier:
        _set(ref, "missing", 0.2)
        return
    if not has_title:
        _set(ref, "partial", 0.55)      # 有 DOI/arXiv 号，仍可按标识符核验
        return
    extras = sum(bool(value) for value in (ref.authors, ref.year, ref.venue))
    if has_identifier and extras >= 2:
        _set(ref, "parsed", 0.95)
    elif extras >= 2:
        _set(ref, "parsed", 0.85)
    elif extras == 1:
        _set(ref, "partial", 0.6)
    else:
        _set(ref, "partial", 0.5)


def _assess_figure(figure: Figure) -> None:
    if (figure.caption or "").strip() and figure.location.bboxes:
        _set(figure, "parsed", 0.9)
    elif (figure.caption or "").strip():
        _set(figure, "partial", 0.5)
    elif figure.label:
        _set(figure, "partial", 0.35)
    else:
        _set(figure, "missing", 0.2)


def _assess_table(table: Table) -> None:
    if not table.rows:
        _set(table, "missing", 0.2)
        return
    header = table.rows[0] if table.rows else []
    if len(table.rows) >= 2 and any(cell.strip() for cell in header):
        _set(table, "parsed", 0.9 if (table.caption or "").strip() else 0.7)
    else:
        _set(table, "partial", 0.5)


def _assess_equation(equation) -> None:
    if equation.location.bboxes:
        _set(equation, "parsed", 0.9)
    else:
        _set(equation, "partial", 0.4)


def _set(obj, status: str, confidence: float) -> None:
    obj.parse_status = status
    obj.confidence = confidence


def _summary(objects: list) -> dict[str, Any]:
    counts = {"parsed": 0, "partial": 0, "missing": 0}
    for obj in objects:
        counts[obj.parse_status] = counts.get(obj.parse_status, 0) + 1
    return {"total": len(objects), **counts,
            "min_confidence": round(min((obj.confidence for obj in objects), default=1.0), 2)}


def _label(kind: str) -> str:
    return {"figure": "图", "table": "表", "equation": "公式"}.get(kind, kind)


def _page_summary(pages: list) -> dict[str, Any]:
    counts = {"native": 0, "ocr": 0, "partial": 0, "failed": 0}
    for page in pages:
        counts[page.read_status] = counts.get(page.read_status, 0) + 1
    return {"total": len(pages), **counts, "scanned": sum(1 for page in pages if page.scanned)}


def _page_note(page) -> str:
    """这一页的文字来源是否可靠；不可靠时给“确认问题”的降级说明。"""
    if page.read_status == "failed":
        return f"第 {page.number} 页无法读出文字，相关结论已降为疑似"
    if page.read_status == "partial":
        return f"第 {page.number} 页文字层不完整，相关结论已降为疑似"
    if page.read_status == "ocr" or page.scanned:
        return f"第 {page.number} 页为扫描件，文字由 OCR 识别，可能有缺字、错字或漏行，相关结论已降为疑似"
    return ""
