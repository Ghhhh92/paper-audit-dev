"""后台任务、人工复核、参考文献总览和报告导出的测试。"""

from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from paper_audit import config, storage
from paper_audit.api import app
from paper_audit.checks import Services
from paper_audit.jobs import JobManager
from paper_audit.models import (CheckRun, Finding, Location, PaperDoc, Reference, ReviewResult, Severity, Status)

from .conftest import SAMPLE_PDF


def _wait(jobs: JobManager, review_id: str, timeout: float = 60.0) -> list[dict]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        events = jobs.events_since(review_id, 0, 0.5)
        if any(event["type"] in ("done", "failed") for event in events):
            return events
    raise AssertionError("审查任务没有在限定时间内结束")


def test_storage_writes_relative_path(tmp_path, monkeypatch):
    """Windows 下 mkstemp 是绝对路径，目标也必须是绝对路径，否则 os.replace 会拒绝访问。"""
    monkeypatch.chdir(tmp_path)
    storage.write_json(Path("data") / "reviews" / "x" / "result.json", {"ok": True})
    assert storage.read_json(tmp_path / "data" / "reviews" / "x" / "result.json") == {"ok": True}


def test_storage_concurrent_read_write(tmp_path):
    """后台写入 result.json 时，SSE/API 同时读取不能触发 Windows 文件占用错误。"""
    path = tmp_path / "result.json"
    storage.write_json(path, {"n": -1})
    errors: list[Exception] = []

    def writer() -> None:
        for index in range(30):
            try:
                storage.write_json(path, {"n": index})
            except Exception as exc:  # pragma: no cover - 失败时给断言提供原因
                errors.append(exc)

    def reader() -> None:
        for _ in range(30):
            try:
                storage.read_json(path)
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

    threads = [threading.Thread(target=writer), threading.Thread(target=reader)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    assert storage.read_json(path) == {"n": 29}


def test_async_job_writes_result_and_events(tmp_path):
    folder = tmp_path / "review"
    folder.mkdir()
    pdf = folder / "paper.pdf"
    shutil.copyfile(SAMPLE_PDF, pdf)
    jobs = JobManager(max_workers=1, services_factory=lambda path: Services(pdf_path=path))
    try:
        jobs.submit("a" * 12, pdf, folder, "sample_paper.pdf")
        events = _wait(jobs, "a" * 12)
    finally:
        jobs.pool.shutdown(wait=True)

    assert "parsed" in {event["type"] for event in events}
    assert any(event["type"] == "check_done" for event in events)
    data = storage.read_json(folder / "result.json")
    assert data["status"] == "done" and data["page_count"] > 0
    assert (folder / "paperdoc.json").exists()
    summary = storage.read_json(folder / "summary.json")
    assert summary["review_id"] == "a" * 12 and summary["status"] == "done"
    assert sum(summary["counts"].values()) == len(data["findings"])


def test_review_list_reads_summary_instead_of_full_result(tmp_path, monkeypatch):
    """首页历史列表：summary.json 比 result.json 新时直接读摘要，不再解析全文。"""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    review_id = "c" * 12
    folder = tmp_path / "reviews" / review_id
    folder.mkdir(parents=True)
    data = {"review_id": review_id, "filename": "demo.pdf", "created_at": "2026-01-01T00:00:00+00:00",
            "status": "done", "findings": [{"status": "confirmed"}, {"status": "suspected"}]}
    storage.write_json(folder / "result.json", data)
    storage.write_json(folder / "summary.json", storage.review_summary(data))

    from paper_audit import api
    original = storage.read_json

    def fail_on_full_result(path: Path):
        if Path(path).name == "result.json":
            raise AssertionError("不应读取 result.json 全文")
        return original(path)

    monkeypatch.setattr(storage, "read_json", fail_on_full_result)
    items = api.list_reviews()
    assert items == [{"review_id": review_id, "filename": "demo.pdf",
                      "created_at": "2026-01-01T00:00:00+00:00", "status": "done",
                      "counts": {"confirmed": 1, "suspected": 1}}]


def _fake_review(tmp_path, monkeypatch) -> tuple[str, Finding]:
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    review_id = "b" * 12
    folder = tmp_path / "reviews" / review_id
    folder.mkdir(parents=True)
    location = Location(page=1, bboxes=[(10, 10, 100, 20)])
    finding = Finding(id="reference_existence-1", check_id="reference_existence", status=Status.TO_VERIFY,
                      severity=Severity.MAJOR, reason_code="not_found", title="参考文献 [1] 待核实",
                      message="未找到可靠记录。", location=location, ref_label="1")
    result = ReviewResult(
        review_id=review_id, filename="demo.pdf", page_count=1,
        checks=[CheckRun(check_id="reference_existence", name="参考文献真实性", status="done", summary="核验了 1 条")],
        findings=[finding],
    )
    storage.write_json(folder / "result.json", result.model_dump(mode="json"))
    doc = PaperDoc(filename="demo.pdf", page_count=1, references=[
        Reference(label="1", raw="[1] A paper.", title="A paper", authors=["Zhang, San"], year="2024",
                  location=location)])
    storage.write_json(folder / "paperdoc.json", doc.model_dump(mode="json"))
    return review_id, finding


def test_verdict_report_and_references(tmp_path, monkeypatch):
    review_id, finding = _fake_review(tmp_path, monkeypatch)
    client = TestClient(app)

    verdict = client.post(f"/api/reviews/{review_id}/findings/{finding.id}/verdicts", json={
        "decision": "confirmed", "reason": "人工核对后确认", "reviewer": "审核员", "expected_revision": 0,
    })
    assert verdict.status_code == 200
    assert verdict.json()["verdict_revision"] == 1

    conflict = client.post(f"/api/reviews/{review_id}/findings/{finding.id}/verdicts", json={
        "decision": "rejected", "reason": "重复提交", "reviewer": "审核员", "expected_revision": 0,
    })
    assert conflict.status_code == 409

    report = client.get(f"/api/reviews/{review_id}/report")
    assert report.status_code == 200 and "学术论文可信性审查报告" in report.text
    assert finding.title in report.text and "人工核对后确认" in report.text

    refs = client.get(f"/api/reviews/{review_id}/references").json()
    assert refs["references"][0]["reference"]["label"] == "1"
    assert refs["references"][0]["status"] == "to_verify"
    assert refs["references"][0]["findings"][0]["id"] == finding.id


def test_reference_manual_existence_verdict(tmp_path, monkeypatch):
    """“人工核实存在”单独保存并影响文献总览/报告，不篡改自动状态与计数。"""
    review_id, finding = _fake_review(tmp_path, monkeypatch)
    client = TestClient(app)

    saved = client.post(f"/api/reviews/{review_id}/findings/{finding.id}/verdicts", json={
        "decision": "exists", "reason": "已在出版社官网和国家图书馆查到同一本书",
        "reviewer": "审核员", "expected_revision": 0,
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["verdicts"][0]["decision"] == "exists"

    review = client.get(f"/api/reviews/{review_id}").json()
    assert review["findings"][0]["status"] == "to_verify"
    assert review["counts"] == {"to_verify": 1}

    refs = client.get(f"/api/reviews/{review_id}/references").json()["references"][0]
    assert refs["status"] == "manual_exists"
    assert refs["latest_verdict"]["reason"].startswith("已在出版社官网")

    report = client.get(f"/api/reviews/{review_id}/report").text
    assert "人工核实存在" in report and "人工已处理 1 项" in report

    # 后续可改判“检索未找到”，历史仍保留，总览取最新结论
    changed = client.post(f"/api/reviews/{review_id}/findings/{finding.id}/verdicts", json={
        "decision": "missing", "reason": "再次检索仍无可靠记录，需作者提供出处",
        "reviewer": "审核员", "expected_revision": 1,
    })
    assert changed.status_code == 200
    refs = client.get(f"/api/reviews/{review_id}/references").json()["references"][0]
    assert refs["status"] == "manual_missing"
    assert len(changed.json()["verdicts"]) == 2
