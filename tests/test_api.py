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

    pdf = client.get(f"/api/reviews/{rid}/file")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")

    doc = client.get(f"/api/reviews/{rid}/doc").json()
    assert all("image_bboxes" in figure and "bboxes" in figure for figure in doc["figures"])
    assert client.get(f"/api/reviews/{rid}/figures/999.png").status_code == 404

    report = client.get(f"/api/reviews/{rid}/report?format=pdf")
    assert report.status_code in (200, 501)
    if report.status_code == 200:
        assert report.content.startswith(b"%PDF")
    else:
        assert "weasyprint" in report.json()["detail"]


def test_figure_rect_finds_image_above_caption(tmp_path):
    """图片墙裁剪：优先用图片区域，没有时找图注上方的嵌入图片。"""
    import pymupdf

    from paper_audit.api import _figure_rect

    path = tmp_path / "figure.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=595, height=842)
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 100, 100), 0)
        pix.clear_with(200)
        page.insert_image(pymupdf.Rect(50, 50, 300, 200), pixmap=pix, keep_proportion=False)
        page.insert_text((50, 230), "Figure 1: test")
        pdf.save(path)

    with pymupdf.open(path) as pdf:
        page = pdf[0]
        caption = [tuple(box) for box in page.search_for("Figure 1: test")]
        rect = _figure_rect(page, {"image_bboxes": [], "bboxes": caption})
        assert rect is not None
        assert round(rect.width) == 250 and round(rect.height) == 150
        # PaperDoc 里的图注在 location.bboxes 下；图片墙接口读的是这种结构
        nested = _figure_rect(page, {"image_bboxes": [], "location": {"bboxes": caption}})
        assert nested is not None and round(nested.width) == 250
        assert _figure_rect(page, {"image_bboxes": [], "bboxes": []}) is None


def test_figure_rect_falls_back_to_vector_drawing(tmp_path):
    """没有嵌入图片的结构图：用矢量图形聚类生成预览。"""
    import pymupdf

    from paper_audit.api import _figure_rect

    path = tmp_path / "vector.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=595, height=842)
        page.draw_rect(pymupdf.Rect(80, 80, 500, 280), color=(0, 0, 0), width=1)
        page.insert_text((200, 310), "Figure 1: vector diagram")
        pdf.save(path)

    with pymupdf.open(path) as pdf:
        page = pdf[0]
        caption = [tuple(box) for box in page.search_for("Figure 1: vector diagram")]
        rect = _figure_rect(page, {"image_bboxes": [], "location": {"bboxes": caption}})
        assert rect is not None
        assert rect.width >= 420 and rect.height >= 200


def test_mjs_is_served_as_javascript():
    """pdfjs 的 worker 是 .mjs，必须以 JavaScript MIME 提供，否则浏览器拒绝加载。"""
    import mimetypes

    from paper_audit import api  # noqa: F401  （导入时注册 MIME 类型）

    assert mimetypes.guess_type("pdf.worker.min.mjs")[0] == "text/javascript"


def test_rejects_bad_input(client):
    assert client.post("/api/reviews", files={"file": ("a.txt", b"hello", "text/plain")}).status_code == 400
    assert client.get("/api/reviews/../../etc").status_code == 404
    assert client.get("/api/reviews/0123456789ab").status_code == 404
