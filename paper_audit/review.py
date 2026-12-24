"""审查流程：解析 PDF → 依次运行所有核查项 → 汇总结果。"""

from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

import httpx

from . import config
from .checks import CheckContext, Services, evidence, load_checks
from .enrich import enrich_document
from .forensics import build_forensics_client
from .llm import LlmClient
from .llm_review import ReviewCache, apply_llm_review
from .models import CheckRun, Finding, PaperDoc, ReviewResult, Status
from .parser import parse_pdf
from .quality import assess_parse_quality, downgrade_low_confidence

log = logging.getLogger(__name__)

STATUS_ORDER = ["confirmed", "suspected", "to_verify", "advisory", "not_assessable"]


def default_services(pdf_path: Optional[Path] = None) -> Services:
    """按配置准备外部能力：联网时提供 HTTP 客户端；配置了接口地址时接入图像识别客户端。"""
    http = None
    if not config.OFFLINE:
        agent = "paper-audit-demo/0.1" + (f" (mailto:{config.CROSSREF_MAILTO})" if config.CROSSREF_MAILTO else "")
        http = httpx.Client(timeout=20, headers={"User-Agent": agent}, follow_redirects=True)
    forensics = build_forensics_client(config, http)
    llm = LlmClient.from_config(config, http)
    return Services(http=http, forensics=forensics, pdf_path=pdf_path, llm=llm)


def parse_document(pdf_path: Path, filename: Optional[str] = None,
                   http: Optional[httpx.Client] = None,
                   on_progress: Optional[Callable[[str, str, float], None]] = None
                   ) -> tuple[PaperDoc, dict]:
    """解析 PDF，并在配置了 GROBID / MinerU 时做后处理增强；返回 (文档, 增强说明)。"""
    doc = parse_pdf(pdf_path, filename, ocr=config.OCR_ENABLED, tessdata=config.OCR_TESSDATA,
                    progress=on_progress)
    if on_progress:
        on_progress("enrich", "正在整理解析结果", 0.97)

    def enrich_progress(message: str) -> None:
        if on_progress:
            on_progress("enrich", message, 0.98)

    notes = enrich_document(doc, pdf_path, http, on_progress=enrich_progress if on_progress else None)
    if on_progress:
        on_progress("quality", "正在评估解析质量", 1.0)
    notes["parse_quality"] = assess_parse_quality(doc)
    return doc, notes


def run_checks(doc: PaperDoc, services: Services, check_ids: Optional[list[str]] = None,
               on_event: Optional[Callable[[str, dict[str, Any]], None]] = None
               ) -> tuple[list[CheckRun], list[Finding]]:
    runs: list[CheckRun] = []
    findings: list[Finding] = []
    check_classes = [cls for cls in load_checks() if not check_ids or cls.id in check_ids]
    total = len(check_classes)
    for index, cls in enumerate(check_classes):
        if on_event:
            on_event("check_start", {"check": {"check_id": cls.id, "name": cls.name},
                                     "completed": index, "total": total})
        cfg = {**cls.default_config, **config.CHECK_CONFIG.get(cls.id, {})}
        run = CheckRun(check_id=cls.id, name=cls.name, status="done")
        outcome = None
        try:
            outcome = cls().run(CheckContext(doc=doc, services=services, config=cfg))
            run.summary = outcome.summary
            run.details = outcome.details
            findings.extend(outcome.findings)
        except NotImplementedError as exc:
            run.status, run.summary = "not_implemented", str(exc) or "尚未实现"
        except Exception as exc:  # 单项出错不影响其他核查项
            log.exception("核查项 %s 出错", cls.id)
            run.status, run.error = "failed", f"{type(exc).__name__}: {exc}"
        runs.append(run)
        if on_event:
            kind = "check_failed" if run.status == "failed" else "check_done"
            on_event(kind, {"check": run.model_dump(),
                            "findings": [f.model_dump(mode="json") for f in (outcome.findings if outcome else [])],
                            "completed": index + 1, "total": total})
    # 解析置信度低的图/表/文献不支撑“确认问题”：统一降为疑似，避免把解析问题当成论文问题
    downgrade_low_confidence(doc, findings)
    if evidence.is_scanned(doc):
        # 扫描件：文字层由 OCR 生成，数字、编号可能识别错，“找不到”也可能是漏识别，确认问题一律降为疑似；
        # 例外：article_status 通过外部 DOI+题名强匹配得到的撤稿状态不依赖 OCR 文字，保留确认结论
        for f in findings:
            exempt = bool((f.details or {}).get("ocr_downgrade_exempt"))
            if f.status == Status.CONFIRMED and not exempt:
                f.status = Status.SUSPECTED
                f.message = f"{f.message}{evidence.SCANNED_NOTE}" if f.message else evidence.SCANNED_NOTE
    if config.LLM_REVIEW_ENABLED and services.llm is not None:
        # 可选复核：只把“确认问题 + 可能误报”降为疑似，疑似问题只加备注，失败时保持规则结论
        if on_event:
            on_event("stage", {"stage": "llm_review", "message": "大模型复核中"})
        reviewed = False
        try:
            cache = ReviewCache(config.DATA_DIR / "llm_review_cache.json")
            changed = apply_llm_review(doc, findings, services.llm, cache,
                                       max_findings=config.LLM_REVIEW_MAX,
                                       batch_size=config.LLM_REVIEW_BATCH)
            reviewed = True
            if changed:
                log.info("大模型复核将 %d 条确认问题降为疑似", changed)
        except Exception:
            log.exception("大模型复核失败，保留规则结论")
        finally:
            if on_event:
                on_event("stage", {"stage": "llm_review_done",
                                   "message": "大模型复核完成" if reviewed else "大模型复核结束，保留规则结论"})
    findings.sort(key=lambda f: (STATUS_ORDER.index(f.status.value), f.location.page if f.location else 999))
    return runs, findings


def review_pdf(pdf_path: Path, filename: Optional[str] = None, services: Optional[Services] = None,
               check_ids: Optional[list[str]] = None,
               on_event: Optional[Callable[[str, dict[str, Any]], None]] = None
               ) -> tuple[ReviewResult, PaperDoc]:
    own_services = services is None
    services = services or default_services(pdf_path)
    try:
        doc, notes = parse_document(pdf_path, filename, services.http)
        runs, findings = run_checks(doc, services, check_ids, on_event=on_event)
    finally:
        if own_services and services.http is not None:
            services.http.close()      # 自己创建的 HTTP 客户端用完关闭
    result = ReviewResult(review_id=uuid.uuid4().hex[:12], filename=doc.filename, page_count=doc.page_count,
                          checks=runs, findings=findings, environment=notes, status="done", progress=100,
                          progress_message="审查完成", stage="done", completed_checks=len(runs),
                          total_checks=len(runs))
    return result, doc
