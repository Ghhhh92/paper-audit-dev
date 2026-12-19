"""第十二轮：审查进度、解析动作与清除历史记录。"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient

from paper_audit import config, storage
from paper_audit.api import app, jobs as api_jobs
from paper_audit.checks import Services
from paper_audit.jobs import JobManager
from paper_audit.parser import parse_pdf

from .conftest import SAMPLE_PDF


def _wait(jobs: JobManager, review_id: str, timeout: float = 60.0) -> list[dict]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        events = jobs.events_since(review_id, 0, 0.5)
        if any(event["type"] in ("done", "failed") for event in events):
            return events
    raise AssertionError("审查任务没有在限定时间内结束")


def test_job_emits_progress_actions_and_persists_them(tmp_path):
    folder = tmp_path / "review"
    folder.mkdir()
    pdf = folder / "paper.pdf"
    shutil.copyfile(SAMPLE_PDF, pdf)
    jobs = JobManager(max_workers=1, services_factory=lambda path: Services(pdf_path=path))
    review_id = "d" * 12
    try:
        jobs.submit(review_id, pdf, folder, "sample_paper.pdf")
        events = _wait(jobs, review_id)
    finally:
        jobs.pool.shutdown(wait=True)

    progress_events = [event for event in events if event["type"] == "progress"]
    assert progress_events
    values = [event["progress"] for event in progress_events]
    assert values == sorted(values)                 # 进度只增不减
    assert values[-1] == 100
    messages = [event.get("message", "") for event in progress_events]
    assert any("PyMuPDF" in message for message in messages)
    assert any(event["type"] == "check_start" for event in events)
    starts = [event for event in events if event["type"] == "check_start"]
    assert starts and all(event["total"] == len(starts) for event in starts)
    assert [event["completed"] for event in starts] == list(range(len(starts)))

    data = storage.read_json(folder / "result.json")
    assert data["status"] == "done"
    assert data["progress"] == 100
    assert data["progress_message"] == "审查完成"
    assert data["stage"] == "done"
    assert data["total_checks"] == len(starts)
    assert data["completed_checks"] == len(starts)
    summary = storage.read_json(folder / "summary.json")
    assert summary["progress"] == 100
    assert summary["total_checks"] == len(starts)
    assert summary["completed_checks"] == len(starts)


def test_parse_progress_reports_pymupdf_and_ocr_only_when_invoked(tmp_path):
    native_messages: list[str] = []
    parse_pdf(SAMPLE_PDF, ocr=False, progress=lambda stage, message, fraction: native_messages.append(message))
    assert any("PyMuPDF" in message for message in native_messages)
    assert not any("OCR" in message for message in native_messages)

    scan_path = tmp_path / "scan.pdf"
    with pymupdf.open() as src:
        page = src.new_page(width=595, height=842)
        page.insert_text((72, 200), "HELLO OCR TEST 123", fontsize=48)
        pix = page.get_pixmap(dpi=150)
        with pymupdf.open() as dst:
            scan = dst.new_page(width=595, height=842)
            scan.insert_image(scan.rect, pixmap=pix)
            dst.save(scan_path)
    ocr_messages: list[str] = []
    parse_pdf(scan_path, ocr=True, tessdata=config.OCR_TESSDATA,
              progress=lambda stage, message, fraction: ocr_messages.append(message))
    assert any("OCR 调用中（第 1/1 页）" in message for message in ocr_messages)


def test_clear_history_deletes_finished_and_keeps_active(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    for review_id in ("a" * 12, "b" * 12):
        folder = tmp_path / "reviews" / review_id
        folder.mkdir(parents=True)
        storage.write_json(folder / "result.json", {"review_id": review_id, "status": "done"})
    monkeypatch.setattr(api_jobs, "active_ids", lambda: {"b" * 12})
    client = TestClient(app)
    response = client.delete("/api/reviews")
    assert response.status_code == 200
    assert response.json() == {"deleted": 1, "skipped": 1}
    assert not (tmp_path / "reviews" / ("a" * 12)).exists()
    assert (tmp_path / "reviews" / ("b" * 12)).exists()
    assert client.get("/api/reviews").json()[0]["review_id"] == "b" * 12