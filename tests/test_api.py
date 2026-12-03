"""Web 接口（离线）。"""

import pytest
from fastapi.testclient import TestClient

from .conftest import SAMPLE_PDF


@pytest.fixture
def client(tmp_path, monkeypatch):
    from paper_audit import api, config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "OFFLINE", True)
    return TestClient(api.app)


def test_upload_review_and_page_image(client):
    assert len(client.get("/api/checks").json()) == 6
    with SAMPLE_PDF.open("rb") as f:
        resp = client.post("/api/reviews", files={"file": ("sample_paper.pdf", f, "application/pdf")})
    assert resp.status_code == 200
    data = resp.json()
    assert data["counts"]["confirmed"] >= 2
    assert {c["check_id"] for c in data["checks"]} >= {"numbering", "numeric_accuracy"}

    rid = data["review_id"]
    assert client.get(f"/api/reviews/{rid}").json()["review_id"] == rid
    page = client.get(f"/api/reviews/{rid}/pages/1.png")
    assert page.status_code == 200 and page.headers["content-type"] == "image/png"
    assert client.get(f"/api/reviews/{rid}/pages/9.png").status_code == 404
    assert client.get("/api/reviews").json()[0]["review_id"] == rid
    assert "论文可信性审查" in client.get("/").text


def test_rejects_bad_input(client):
    assert client.post("/api/reviews", files={"file": ("a.txt", b"hello", "text/plain")}).status_code == 400
    assert client.get("/api/reviews/../../etc").status_code == 404
    assert client.get("/api/reviews/0123456789ab").status_code == 404
