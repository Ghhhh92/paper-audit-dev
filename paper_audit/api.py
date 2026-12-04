"""Web 接口。启动：python -m paper_audit，然后浏览器打开 http://127.0.0.1:8000

    GET  /                                   网页（static/index.html）
    GET  /api/checks                         核查项列表
    POST /api/reviews                        上传 PDF 并审查（同步执行，返回结果）
    GET  /api/reviews                        历史审查
    GET  /api/reviews/{review_id}            审查结果
    GET  /api/reviews/{review_id}/pages/{n}.png   第 n 页的图片（用于在页面上画高亮框）

数据保存在 config.DATA_DIR/reviews/<review_id>/ 下：paper.pdf、result.json、pages/*.png。
接口文档：启动后访问 /docs
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from pathlib import Path

import pymupdf
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from . import config, convert
from .checks import load_checks
from .review import review_pdf

STATIC_DIR = Path(__file__).parent / "static"
PAGE_ZOOM = 2          # 页面图片的放大倍数：图片像素 = PDF 坐标 × PAGE_ZOOM
MAX_UPLOAD_MB = 80

app = FastAPI(title="学术论文可信性审查（demo）")


def review_dir(review_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12}", review_id):
        raise HTTPException(404, "审查不存在")
    path = config.DATA_DIR / "reviews" / review_id
    if not path.exists():
        raise HTTPException(404, "审查不存在")
    return path


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/checks")
def list_checks() -> list[dict]:
    return [{"id": c.id, "name": c.name, "description": c.description} for c in load_checks()]


@app.post("/api/reviews")
async def create_review(file: UploadFile = File(...)) -> dict:
    content = await file.read()
    if not content:
        raise HTTPException(400, "文件为空")
    if len(content) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"文件超过 {MAX_UPLOAD_MB} MB")

    name = file.filename or "paper.pdf"
    suffix = Path(name).suffix.lower()
    if suffix not in {".pdf", ".docx", ".doc"}:
        raise HTTPException(400, "目前只支持 PDF 和 Word（.docx/.doc）文件")
    magic = {".pdf": b"%PDF", ".docx": b"PK\x03\x04", ".doc": b"\xD0\xCF\x11\xE0"}[suffix]
    if not content.startswith(magic):
        raise HTTPException(400, "文件内容与扩展名不符")

    tmp = config.DATA_DIR / "uploads"
    tmp.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    upload = tmp / f"{token}{suffix}"     # 每次上传用不同的临时文件名，避免同时上传时互相覆盖
    upload.write_bytes(content)

    if suffix in {".docx", ".doc"}:
        out_dir = tmp / f"{token}_pdf"
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            pdf_path = await asyncio.to_thread(convert.to_pdf, upload, out_dir)
        except convert.ConversionError as exc:
            raise HTTPException(400, str(exc)) from exc
    else:
        pdf_path = upload

    # 审查要访问外部数据库，可能持续几十秒；放到线程里执行，避免阻塞其他请求
    result, _doc = await asyncio.to_thread(review_pdf, pdf_path, filename=name)
    folder = config.DATA_DIR / "reviews" / result.review_id
    folder.mkdir(parents=True)
    pdf_path.replace(folder / "paper.pdf")
    (folder / "result.json").write_text(result.model_dump_json(indent=1), encoding="utf-8")
    return _with_counts(result.model_dump(mode="json"))


@app.get("/api/reviews")
def list_reviews() -> list[dict]:
    root = config.DATA_DIR / "reviews"
    if not root.exists():
        return []
    items = []
    for path in sorted(root.glob("*/result.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:50]:
        data = json.loads(path.read_text(encoding="utf-8"))
        items.append({"review_id": data["review_id"], "filename": data["filename"],
                      "created_at": data["created_at"], "counts": _with_counts(data)["counts"]})
    return items


@app.get("/api/reviews/{review_id}")
def get_review(review_id: str) -> dict:
    data = json.loads((review_dir(review_id) / "result.json").read_text(encoding="utf-8"))
    return _with_counts(data)


@app.get("/api/reviews/{review_id}/pages/{page}.png")
def page_image(review_id: str, page: int) -> FileResponse:
    folder = review_dir(review_id)
    cached = folder / "pages" / f"{page}.png"
    if not cached.exists():
        with pymupdf.open(folder / "paper.pdf") as pdf:
            if not 1 <= page <= pdf.page_count:
                raise HTTPException(404, "页码超出范围")
            cached.parent.mkdir(exist_ok=True)
            pdf[page - 1].get_pixmap(matrix=pymupdf.Matrix(PAGE_ZOOM, PAGE_ZOOM)).save(cached)
    return FileResponse(cached, media_type="image/png")


def _with_counts(data: dict) -> dict:
    counts: dict[str, int] = {}
    for f in data.get("findings", []):
        counts[f["status"]] = counts.get(f["status"], 0) + 1
    return {**data, "counts": counts, "page_zoom": PAGE_ZOOM}
