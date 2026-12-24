"""后台审查任务：上传后立即返回，前端通过 SSE 接收解析和逐项核查进度。

任务在进程内线程池执行，结果随时写入 result.json。服务重启后进行中的任务会丢失，
但已写入的结果仍可读取；需要多进程部署时可把 JobManager 换成任务队列，_run() 不用改。
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Optional

from . import storage
from .checks import Services, load_checks
from .models import CheckRun, Finding, PaperDoc, ReviewResult, now_iso
from .parser import PARSER_VERSION
from .review import STATUS_ORDER, default_services, parse_document, run_checks

log = logging.getLogger(__name__)


def _load_paperdoc(path: Optional[Path]) -> Optional[PaperDoc]:
    """读取论文级解析结果；文件不存在、损坏或解析器版本不一致时返回 None。"""
    if path is None or not path.exists():
        return None
    try:
        if storage.read_json(path.with_suffix(".version")) != PARSER_VERSION:
            return None
        return PaperDoc.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class JobManager:
    def __init__(self, max_workers: int = 2,
                 services_factory: Callable[[Optional[Path]], Services] = default_services):
        self.pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="review")
        self.services_factory = services_factory
        self._events: dict[str, list[dict[str, Any]]] = {}
        self._active: set[str] = set()
        self._cond = threading.Condition()

    # ---- 提交 -------------------------------------------------------------

    def submit(self, review_id: str, pdf_path: Path, folder: Path, filename: str,
               check_ids: Optional[list[str]] = None, *, paper_id: str = "",
               paperdoc_path: Optional[Path] = None) -> ReviewResult:
        total_checks = len([cls for cls in load_checks()
                            if not check_ids or cls.id in check_ids])
        result = ReviewResult(review_id=review_id, filename=filename, page_count=0, status="parsing",
                              progress=0, progress_message="准备解析文档", stage="parsing",
                              completed_checks=0, total_checks=total_checks, paper_id=paper_id)
        data = result.model_dump(mode="json")
        storage.write_json(folder / "result.json", data)
        storage.write_json(folder / "summary.json", storage.review_summary(data))
        with self._cond:
            self._events[review_id] = []
            self._active.add(review_id)
        self.pool.submit(self._run, result, pdf_path, folder, check_ids, paperdoc_path)
        return result

    # ---- 事件 -------------------------------------------------------------

    def emit(self, review_id: str, kind: str, payload: dict[str, Any]) -> None:
        with self._cond:
            events = self._events.setdefault(review_id, [])
            events.append({"seq": len(events), "type": kind, "at": now_iso(), **payload})
            self._cond.notify_all()

    def events_since(self, review_id: str, seq: int, timeout: float = 15.0) -> list[dict[str, Any]]:
        """返回 seq 之后的事件；没有新事件时最多等待 timeout 秒。"""
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                events = self._events.get(review_id, [])
                if len(events) > seq:
                    return events[seq:]
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return []
                self._cond.wait(remaining)

    def known(self, review_id: str) -> bool:
        with self._cond:
            return review_id in self._events

    def event_cursor(self, review_id: str) -> int:
        """下一条新事件的位置：前端刷新后从该位置订阅 SSE，避免重放旧进度导致进度条倒退。"""
        with self._cond:
            return len(self._events.get(review_id, []))

    def active_ids(self) -> set[str]:
        """当前进程中仍在线程池里运行的审查编号。"""
        with self._cond:
            return set(self._active)

    def forget(self, review_ids: list[str] | set[str]) -> None:
        """历史记录被清除后，释放已完成任务在内存中的事件列表。"""
        with self._cond:
            for review_id in review_ids:
                if review_id not in self._active:
                    self._events.pop(review_id, None)

    # ---- 执行 -------------------------------------------------------------

    def _run(self, result: ReviewResult, pdf_path: Path, folder: Path,
             check_ids: Optional[list[str]], paperdoc_path: Optional[Path] = None) -> None:
        review_id = result.review_id
        lock = threading.RLock()

        def snapshot() -> dict[str, Any]:
            with lock:
                return result.model_dump(mode="json")

        def save() -> None:
            data = snapshot()
            storage.write_json(folder / "result.json", data)
            storage.write_json(folder / "summary.json", storage.review_summary(data))

        def set_progress(value: int, message: str, stage: str, *,
                         status: Optional[str] = None, persist: bool = True,
                         emit_event: bool = True, completed: Optional[int] = None,
                         total: Optional[int] = None) -> dict[str, Any]:
            nonlocal result
            with lock:
                if status is not None:
                    result.status = status
                # 同一任务内进度只增不减，避免解析后处理阶段让进度条倒退
                clipped = max(0, min(100, int(value)))
                result.progress = max(result.progress, clipped)
                result.progress_message = message
                result.stage = stage
                if completed is not None:
                    result.completed_checks = completed
                if total is not None:
                    result.total_checks = total
                payload = {"status": result.status, "progress": result.progress,
                           "message": result.progress_message, "stage": result.stage,
                           "completed_checks": result.completed_checks,
                           "total_checks": result.total_checks}
            if persist:
                save()
            if emit_event:
                self.emit(review_id, "progress", payload)
            return payload

        try:
            try:
                set_progress(2, "正在解析文档", "parsing", status="parsing", emit_event=False)
                self.emit(review_id, "status", {"status": "parsing", "message": "正在解析文档",
                                                "progress": result.progress})
                services = self.services_factory(pdf_path)
                try:
                    # 同一篇论文已解析过时直接复用（解析器版本不一致才重新解析）
                    doc = _load_paperdoc(paperdoc_path) if paperdoc_path else None
                    if doc is not None:
                        notes = {"reused_parse": True, "parse_quality": doc.parse_quality}
                        set_progress(24, "已复用解析结果，准备核查", "parsing")
                    else:
                        def parse_progress(stage: str, message: str, fraction: float) -> None:
                            # 解析阶段占总进度 2%–24%，具体动作来自解析器实际执行到的步骤
                            pct = 2 + int(round(max(0.0, min(1.0, fraction)) * 22))
                            set_progress(pct, message, stage)

                        doc, notes = parse_document(pdf_path, result.filename, services.http,
                                                    on_progress=parse_progress)
                        set_progress(25, "文档解析完成", "parsing")
                        if paperdoc_path is not None:
                            storage.write_json(paperdoc_path, doc.model_dump(mode="json"))
                            storage.write_json(paperdoc_path.with_suffix(".version"), PARSER_VERSION)
                    storage.write_json(folder / "paperdoc.json", doc.model_dump(mode="json"))
                    with lock:
                        result.page_count = doc.page_count
                        result.environment.update({"pages": doc.page_count, "references": len(doc.references),
                                                   "figures": len(doc.figures), "tables": len(doc.tables),
                                                   **notes})
                    save()
                    self.emit(review_id, "parsed", {"pages": doc.page_count, "references": len(doc.references),
                                                    "figures": len(doc.figures), "tables": len(doc.tables)})

                    set_progress(25, "正在运行核查项", "checking", status="checking", emit_event=False)
                    self.emit(review_id, "status", {"status": "checking", "message": "正在运行核查项",
                                                    "progress": result.progress})

                    def on_event(kind: str, payload: dict[str, Any]) -> None:
                        if kind == "check_start":
                            check = payload.get("check") or {}
                            name = str(check.get("name") or check.get("check_id") or "")
                            completed = int(payload.get("completed", result.completed_checks))
                            total = int(payload.get("total", result.total_checks) or 0)
                            pct = 25 + int(65 * completed / total) if total else 25
                            progress = set_progress(pct, f"正在核查：{name}", "checking",
                                                    emit_event=False, completed=completed, total=total)
                            self.emit(review_id, "progress", {**progress, "check": check})
                            self.emit(review_id, kind, {**payload, **progress})
                            return

                        if kind in ("check_done", "check_failed"):
                            run = CheckRun.model_validate(payload["check"])
                            completed = int(payload.get("completed", result.completed_checks + 1))
                            total = int(payload.get("total", result.total_checks) or 0)
                            with lock:
                                result.checks = [c for c in result.checks
                                                 if c.check_id != run.check_id] + [run]
                                result.findings = sorted(
                                    result.findings + [Finding.model_validate(f)
                                                       for f in payload.get("findings", [])],
                                    key=lambda f: (STATUS_ORDER.index(f.status.value),
                                                   f.location.page if f.location else 999))
                            pct = 25 + int(65 * completed / total) if total else 25
                            if kind == "check_failed":
                                message = f"核查项出错（{completed}/{total}）：{run.name}"
                            else:
                                message = f"已完成 {completed}/{total} 个核查项：{run.name}"
                            progress = set_progress(pct, message, "checking", persist=False,
                                                    emit_event=False, completed=completed, total=total)
                            save()
                            self.emit(review_id, "progress", {**progress, "check_id": run.check_id})
                            self.emit(review_id, kind, {**payload, **progress})
                            return

                        if kind == "stage":
                            stage = str(payload.get("stage") or "")
                            message = str(payload.get("message") or "")
                            if stage == "llm_review":
                                progress = set_progress(92, message or "大模型复核中", "llm_review",
                                                        emit_event=False)
                            elif stage == "llm_review_done":
                                progress = set_progress(99, message or "大模型复核完成", "llm_review",
                                                        emit_event=False)
                            else:
                                progress = {"status": result.status, "progress": result.progress,
                                            "message": message or result.progress_message,
                                            "stage": stage or result.stage,
                                            "completed_checks": result.completed_checks,
                                            "total_checks": result.total_checks}
                            self.emit(review_id, "progress", {**progress, **payload})
                            self.emit(review_id, kind, {**payload, **progress})
                            return

                        self.emit(review_id, kind, payload)

                    runs, findings = run_checks(doc, services, check_ids=check_ids, on_event=on_event)
                finally:
                    if services.http is not None:
                        services.http.close()
                with lock:
                    result.checks, result.findings = runs, findings
                    result.completed_checks = len(runs)
                    result.total_checks = result.total_checks or len(runs)
                set_progress(100, "审查完成", "done", status="done", persist=False)
                save()
                self.emit(review_id, "done", {"counts": result.counts(), "finished_at": now_iso(),
                                              "progress": result.progress,
                                              "progress_message": result.progress_message})
            except Exception as exc:
                log.exception("审查 %s 失败", review_id)
                with lock:
                    result.status, result.error = "failed", f"{type(exc).__name__}: {exc}"
                    result.stage = "failed"
                    result.progress_message = f"审查失败：{result.error}"
                save()
                self.emit(review_id, "progress", {"status": result.status, "progress": result.progress,
                                                  "message": result.progress_message, "stage": result.stage,
                                                  "completed_checks": result.completed_checks,
                                                  "total_checks": result.total_checks})
                self.emit(review_id, "failed", {"error": result.error,
                                                "progress": result.progress,
                                                "progress_message": result.progress_message})
        finally:
            with self._cond:
                self._active.discard(review_id)
                self._cond.notify_all()