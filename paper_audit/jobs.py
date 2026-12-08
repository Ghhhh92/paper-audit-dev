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
from .checks import Services
from .models import CheckRun, Finding, ReviewResult, now_iso
from .review import STATUS_ORDER, default_services, parse_document, run_checks

log = logging.getLogger(__name__)


class JobManager:
    def __init__(self, max_workers: int = 2,
                 services_factory: Callable[[Optional[Path]], Services] = default_services):
        self.pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="review")
        self.services_factory = services_factory
        self._events: dict[str, list[dict[str, Any]]] = {}
        self._cond = threading.Condition()

    # ---- 提交 -------------------------------------------------------------

    def submit(self, review_id: str, pdf_path: Path, folder: Path, filename: str,
               check_ids: Optional[list[str]] = None) -> ReviewResult:
        result = ReviewResult(review_id=review_id, filename=filename, page_count=0, status="parsing")
        storage.write_json(folder / "result.json", result.model_dump(mode="json"))
        with self._cond:
            self._events[review_id] = []
        self.pool.submit(self._run, result, pdf_path, folder, check_ids)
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

    # ---- 执行 -------------------------------------------------------------

    def _run(self, result: ReviewResult, pdf_path: Path, folder: Path,
             check_ids: Optional[list[str]]) -> None:
        review_id = result.review_id
        lock = threading.Lock()

        def save() -> None:
            with lock:
                storage.write_json(folder / "result.json", result.model_dump(mode="json"))

        try:
            self.emit(review_id, "status", {"status": "parsing", "message": "正在解析文档"})
            services = self.services_factory(pdf_path)
            try:
                doc, notes = parse_document(pdf_path, result.filename, services.http)
                storage.write_json(folder / "paperdoc.json", doc.model_dump(mode="json"))
                result.page_count = doc.page_count
                result.environment.update({"pages": doc.page_count, "references": len(doc.references),
                                           "figures": len(doc.figures), "tables": len(doc.tables), **notes})
                save()
                self.emit(review_id, "parsed", {"pages": doc.page_count, "references": len(doc.references),
                                                "figures": len(doc.figures), "tables": len(doc.tables)})

                result.status = "checking"
                save()
                self.emit(review_id, "status", {"status": "checking", "message": "正在运行核查项"})

                def on_event(kind: str, payload: dict[str, Any]) -> None:
                    if kind in ("check_done", "check_failed"):
                        run = CheckRun.model_validate(payload["check"])
                        with lock:
                            result.checks = [c for c in result.checks if c.check_id != run.check_id] + [run]
                            result.findings = sorted(
                                result.findings + [Finding.model_validate(f) for f in payload.get("findings", [])],
                                key=lambda f: (STATUS_ORDER.index(f.status.value),
                                               f.location.page if f.location else 999))
                        save()
                    self.emit(review_id, kind, payload)

                runs, findings = run_checks(doc, services, check_ids=check_ids, on_event=on_event)
            finally:
                if services.http is not None:
                    services.http.close()
            with lock:
                result.checks, result.findings = runs, findings
                result.status = "done"
            save()
            self.emit(review_id, "done", {"counts": result.counts(), "finished_at": now_iso()})
        except Exception as exc:
            log.exception("审查 %s 失败", review_id)
            with lock:
                result.status, result.error = "failed", f"{type(exc).__name__}: {exc}"
            save()
            self.emit(review_id, "failed", {"error": result.error})
