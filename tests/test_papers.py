"""论文去重、复用解析和按核查项重跑的测试。"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from paper_audit import api

from .conftest import SAMPLE_PDF


@pytest.fixture
def client(tmp_path, monkeypatch):
    from paper_audit import config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "OFFLINE", True)
    return TestClient(api.app)


def _wait(review_id: str, timeout: float = 90.0) -> list[dict]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        events = api.jobs.events_since(review_id, 0, 0.5)
        if any(event["type"] in ("done", "failed") for event in events):
            return events
    raise AssertionError("审查任务没有在限定时间内结束")


def _upload(client: TestClient) -> dict:
    with SAMPLE_PDF.open("rb") as f:
        response = client.post("/api/papers", files={"file": ("sample_paper.pdf", f, "application/pdf")})
    assert response.status_code == 200
    return response.json()


def test_same_file_gets_same_paper_and_parse_is_reused(client, tmp_path):
    first = _upload(client)
    second = _upload(client)
    assert first["paper_id"] == second["paper_id"]
    paper_id = first["paper_id"]
    assert len(list((tmp_path / "papers").iterdir())) == 1

    response = client.post(f"/api/papers/{paper_id}/reviews", json={"checks": ["numbering"]})
    assert response.status_code == 200
    review_id = response.json()["review_id"]
    _wait(review_id)
    detail = client.get(f"/api/reviews/{review_id}").json()
    assert detail["paper_id"] == paper_id
    assert [check["check_id"] for check in detail["checks"]] == ["numbering"]

    # 论文实体模式下审查目录没有 paper.pdf：文件与页面接口要从 papers/<id>/ 取
    pdf = client.get(f"/api/reviews/{review_id}/file")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert client.get(f"/api/reviews/{review_id}/pages/1.png").status_code == 200

    paperdoc = tmp_path / "papers" / paper_id / "paperdoc.json"
    assert paperdoc.exists()
    mtime = paperdoc.stat().st_mtime_ns

    response = client.post(f"/api/papers/{paper_id}/reviews", json={"checks": ["numeric_accuracy"]})
    second_id = response.json()["review_id"]
    _wait(second_id)
    detail = client.get(f"/api/reviews/{second_id}").json()
    assert [check["check_id"] for check in detail["checks"]] == ["numeric_accuracy"]
    assert detail["environment"]["reused_parse"] is True
    assert paperdoc.stat().st_mtime_ns == mtime      # 第二次没有重新解析


def test_unknown_check_is_rejected(client):
    paper = _upload(client)
    response = client.post(f"/api/papers/{paper['paper_id']}/reviews", json={"checks": ["not_a_check"]})
    assert response.status_code == 400
    assert "not_a_check" in response.json()["detail"]
