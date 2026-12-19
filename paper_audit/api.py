"""Web 接口。启动：python -m paper_audit，然后浏览器打开 http://127.0.0.1:8000

    GET  /                                   网页（static/index.html）
    GET  /api/checks                         核查项列表
    POST /api/papers                         上传论文并按 sha256 去重，返回 paper_id
    POST /api/papers/{id}/reviews            在同一篇论文上发起审查（可只跑指定核查项）
    POST /api/reviews                        上传 PDF 并审查（同步执行，返回结果）
    GET  /api/reviews                        历史审查
    DELETE /api/reviews                      清除历史审查记录（进行中的任务保留）
    POST /api/reviews/async                  上传 PDF 后立即返回，审查在后台执行
    GET  /api/reviews/{review_id}            审查结果（进行中也可查询）
    GET  /api/reviews/{review_id}/events     SSE 实时进度
    GET  /api/reviews/{review_id}/references 参考文献总览
    GET  /api/reviews/{review_id}/report     导出报告（html / json / pdf）
    POST /api/reviews/{review_id}/findings/{finding_id}/verdicts   人工复核
    GET  /api/reviews/{review_id}/file       原始 PDF（前端连续阅读器）
    GET  /api/reviews/{review_id}/pages/{n}.png   第 n 页的图片（用于在页面上画高亮框）
    GET  /api/reviews/{review_id}/figures/{i}.png 第 i 张图的裁剪图（图片墙）

数据保存在 config.DATA_DIR/reviews/<review_id>/ 下：paper.pdf、result.json、paperdoc.json、pages/*.png。
接口文档：启动后访问 /docs
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
import re
import shutil
import uuid
from pathlib import Path
from typing import Literal, Optional

from .pdf_lock import PYMUPDF_LOCK
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
import pymupdf
from pydantic import BaseModel, Field

from . import config, convert, storage
from .checks import load_checks
from .jobs import JobManager
from .models import now_iso
from .report import render_html, render_pdf
from .review import review_pdf

STATIC_DIR = Path(__file__).parent / "static"
PAGE_ZOOM = 2          # 页面图片的放大倍数：图片像素 = PDF 坐标 × PAGE_ZOOM
MAX_UPLOAD_MB = 80

# 部分 Windows 环境的 mimetypes 不认识 .mjs，会按 text/plain 返回；
# 浏览器拒绝把 text/plain 当 ES module 加载，pdfjs 的 worker 会启动失败。
mimetypes.add_type("text/javascript", ".mjs")

app = FastAPI(title="学术论文可信性审查（demo）")
jobs = JobManager()


class VerdictRequest(BaseModel):
    decision: Literal["confirmed", "rejected", "uncertain", "exists", "missing"]
    reason: str = Field(min_length=1, max_length=1000)
    reviewer: str = Field(min_length=1, max_length=64)
    expected_revision: int


class PaperReviewRequest(BaseModel):
    checks: list[str] = Field(default_factory=list)   # 为空表示运行全部核查项


def review_dir(review_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12}", review_id):
        raise HTTPException(404, "审查不存在")
    path = config.DATA_DIR / "reviews" / review_id
    if not path.exists():
        raise HTTPException(404, "审查不存在")
    return path


def paper_dir(paper_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{16}", paper_id):
        raise HTTPException(404, "论文不存在")
    path = config.DATA_DIR / "papers" / paper_id
    if not (path / "paper.pdf").exists():
        raise HTTPException(404, "论文不存在")
    return path


def _review_pdf(folder: Path) -> Path:
    """审查对应的原始 PDF：旧审查在审查目录里，论文实体模式在 papers/<id>/ 下。"""
    pdf = folder / "paper.pdf"
    if pdf.exists():
        return pdf
    try:
        paper_id = storage.read_json(folder / "result.json").get("paper_id") or ""
    except (OSError, ValueError):
        paper_id = ""
    if re.fullmatch(r"[0-9a-f]{16}", paper_id):
        candidate = config.DATA_DIR / "papers" / paper_id / "paper.pdf"
        if candidate.exists():
            return candidate
    raise HTTPException(404, "论文原文件不存在")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


_CHECKS_CACHE: Optional[list[dict]] = None


@app.get("/api/checks")
def list_checks() -> list[dict]:
    global _CHECKS_CACHE
    if _CHECKS_CACHE is None:
        # 核查项是静态注册表：首次导入后缓存，避免首页每次请求都重新扫描 checks/ 目录
        _CHECKS_CACHE = [{"id": c.id, "name": c.name, "description": c.description} for c in load_checks()]
    return _CHECKS_CACHE


async def _prepare_upload(file: UploadFile) -> tuple[Path, str, str]:
    """校验上传文件并转换成 PDF，返回 (PDF 路径, 原始文件名, 文件内容 sha256)。"""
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
    digest = hashlib.sha256(content).hexdigest()

    if suffix in {".docx", ".doc"}:
        out_dir = tmp / f"{token}_pdf"
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            return await asyncio.to_thread(convert.to_pdf, upload, out_dir), name, digest
        except convert.ConversionError as exc:
            raise HTTPException(400, str(exc)) from exc
    return upload, name, digest


def _remove_temp_upload(pdf_path: Path) -> None:
    """去重命中时删掉本次上传的临时文件（Word 转换会把 PDF 放在单独的临时目录里）。"""
    if pdf_path.parent.name.endswith("_pdf"):
        shutil.rmtree(pdf_path.parent, ignore_errors=True)
    else:
        pdf_path.unlink(missing_ok=True)


@app.post("/api/papers")
async def create_paper(file: UploadFile = File(...)) -> dict:
    """上传论文并按文件内容去重；同一文件重复上传返回同一个 paper_id。"""
    pdf_path, name, digest = await _prepare_upload(file)
    paper_id = digest[:16]
    folder = config.DATA_DIR / "papers" / paper_id
    meta_path = folder / "meta.json"
    if meta_path.exists():
        _remove_temp_upload(pdf_path)
        return storage.read_json(meta_path)
    folder.mkdir(parents=True, exist_ok=True)
    pdf_path.replace(folder / "paper.pdf")
    meta = {"paper_id": paper_id, "filename": name, "sha256": digest, "created_at": now_iso()}
    storage.write_json(meta_path, meta)
    return meta


@app.post("/api/papers/{paper_id}/reviews")
def create_paper_review(paper_id: str, body: Optional[PaperReviewRequest] = None) -> dict:
    """在同一篇论文上重新发起审查；可只运行指定的核查项，复用已解析的文档。"""
    folder = paper_dir(paper_id)
    meta_path = folder / "meta.json"
    if not meta_path.exists():
        raise HTTPException(404, "论文不存在")
    meta = storage.read_json(meta_path)
    requested = list(dict.fromkeys(body.checks)) if body and body.checks else []
    known = {check.id for check in load_checks()}
    unknown = [check for check in requested if check not in known]
    if unknown:
        raise HTTPException(400, f"未知核查项：{', '.join(unknown)}")
    review_id = uuid.uuid4().hex[:12]
    review_folder = config.DATA_DIR / "reviews" / review_id
    review_folder.mkdir(parents=True)
    jobs.submit(review_id, folder / "paper.pdf", review_folder, meta.get("filename", "paper.pdf"),
                requested or None, paper_id=paper_id, paperdoc_path=folder / "paperdoc.json")
    return {"review_id": review_id, "paper_id": paper_id, "status": "parsing"}


@app.post("/api/reviews")
async def create_review(file: UploadFile = File(...)) -> dict:
    """同步审查：上传后等待全部核查完成再返回（命令行和旧前端使用）。"""
    pdf_path, name, _ = await _prepare_upload(file)

    # 审查要访问外部数据库，可能持续几十秒；放到线程里执行，避免阻塞其他请求
    result, doc = await asyncio.to_thread(review_pdf, pdf_path, filename=name)
    folder = config.DATA_DIR / "reviews" / result.review_id
    folder.mkdir(parents=True)
    pdf_path.replace(folder / "paper.pdf")
    result.status = "done"
    data = result.model_dump(mode="json")
    storage.write_json(folder / "result.json", data)
    storage.write_json(folder / "summary.json", storage.review_summary(data))
    storage.write_json(folder / "paperdoc.json", doc.model_dump(mode="json"))
    return _with_counts(data)


@app.post("/api/reviews/async")
async def create_review_async(file: UploadFile = File(...)) -> dict:
    """异步审查：立即返回 review_id，进度通过 /events 的 SSE 推送。"""
    pdf_path, name, _ = await _prepare_upload(file)
    review_id = uuid.uuid4().hex[:12]
    folder = config.DATA_DIR / "reviews" / review_id
    folder.mkdir(parents=True)
    pdf_path.replace(folder / "paper.pdf")
    jobs.submit(review_id, folder / "paper.pdf", folder, name)
    return {"review_id": review_id, "status": "parsing"}


@app.get("/api/reviews")
def list_reviews() -> list[dict]:
    root = config.DATA_DIR / "reviews"
    if not root.exists():
        return []
    files = []
    for path in root.glob("*/result.json"):
        try:
            files.append((path.stat().st_mtime, path))
        except OSError:
            continue
    items = []
    for mtime, path in sorted(files, key=lambda pair: pair[0], reverse=True)[:50]:
        summary_path = path.parent / "summary.json"
        try:
            if summary_path.exists() and summary_path.stat().st_mtime >= mtime:
                items.append(storage.read_json(summary_path))
                continue
        except OSError:
            pass          # 摘要不可用：退回读 result.json
        try:
            data = storage.read_json(path)
        except (OSError, ValueError):
            continue      # 结果正在写入或被清理：跳过这一条，不影响其他记录
        item = storage.review_summary(data)
        try:
            storage.write_json(summary_path, item)   # 旧结果首次列出时补写摘要，后续加载更快
        except OSError:
            pass
        items.append(item)
    return items


@app.delete("/api/reviews")
def clear_reviews() -> dict:
    """清除历史记录：删除已结束（含服务重启后残留）的审查目录，进行中的任务跳过。"""
    root = config.DATA_DIR / "reviews"
    if not root.exists():
        return {"deleted": 0, "skipped": 0}
    active = jobs.active_ids()
    deleted_ids: list[str] = []
    skipped = 0
    for path in list(root.iterdir()):
        if not path.is_dir() or path.is_symlink() or not re.fullmatch(r"[0-9a-f]{12}", path.name):
            continue
        if path.name in active:
            skipped += 1
            continue
        try:
            shutil.rmtree(path)
        except OSError:
            skipped += 1
            continue
        deleted_ids.append(path.name)
    jobs.forget(deleted_ids)
    return {"deleted": len(deleted_ids), "skipped": skipped}


@app.get("/api/reviews/{review_id}")
def get_review(review_id: str) -> dict:
    data = _with_counts(storage.read_json(review_dir(review_id) / "result.json"))
    if jobs.known(review_id):
        # 当前已产生的事件数：前端从该位置继续订阅 SSE，刷新页面时不会重放旧进度
        data["events_seq"] = jobs.event_cursor(review_id)
    return data


@app.get("/api/reviews/{review_id}/events")
def review_events(review_id: str, since: int = 0) -> StreamingResponse:
    """SSE 进度：progress、status、parsed、check_start、check_done、check_failed、stage、done、failed。"""
    folder = review_dir(review_id)
    data = storage.read_json(folder / "result.json")

    async def stream():
        if not jobs.known(review_id):
            # 服务重启后任务已不在内存：已完成的告知结果，进行中的告知中断
            status = data.get("status", "done")
            if status in ("parsing", "checking"):
                yield _sse("failed", {"error": "服务重启，审查已中断，请重新上传。"})
                return
            yield _sse("status", {"status": status, "message": _status_message(status)})
            yield _sse(status, {"counts": _with_counts(data)["counts"], "error": data.get("error", "")})
            return
        seq = since
        while True:
            events = await asyncio.to_thread(jobs.events_since, review_id, seq, 15.0)
            if not events:
                yield ": keep-alive\n\n"
                continue
            for event in events:
                seq = event["seq"] + 1
                yield _sse(event["type"], event)
                if event["type"] in ("done", "failed"):
                    return

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/reviews/{review_id}/doc")
def review_doc(review_id: str) -> dict:
    """解析结果的精简版：题名、页数、参考文献、图、表；不返回逐行文本。"""
    folder = review_dir(review_id)
    path = folder / "paperdoc.json"
    if not path.exists():
        raise HTTPException(404, "解析结果尚未生成，请等待审查开始")
    data = storage.read_json(path)
    return {"filename": data.get("filename", ""), "title": data.get("title", ""),
            "page_count": data.get("page_count", 0), "references": data.get("references", []),
            "figures": [{"label": f.get("label"), "caption": f.get("caption"),
                         "page": (f.get("location") or {}).get("page"),
                         "bboxes": (f.get("location") or {}).get("bboxes") or [],
                         "image_bboxes": f.get("image_bboxes") or []}
                        for f in data.get("figures", [])],
            "tables": [{"label": t.get("label"), "caption": t.get("caption"), "page": t.get("page")}
                       for t in data.get("tables", [])]}


@app.get("/api/reviews/{review_id}/references")
def review_references(review_id: str) -> dict:
    """参考文献总览：每条文献 + 两个参考文献核查项的结果。"""
    folder = review_dir(review_id)
    data = storage.read_json(folder / "result.json")
    doc_path = folder / "paperdoc.json"
    refs = storage.read_json(doc_path).get("references", []) if doc_path.exists() else []
    related: dict[str, list[dict]] = {}
    for finding in data.get("findings", []):
        label = finding.get("ref_label") or ""
        if label and finding.get("check_id") in ("reference_existence", "citation_metadata"):
            related.setdefault(label, []).append(finding)

    existence = next((c for c in data.get("checks", []) if c.get("check_id") == "reference_existence"), None)
    verdicts_by_finding: dict[str, list[dict]] = {}
    for verdict in data.get("verdicts", []):
        verdicts_by_finding.setdefault(verdict.get("finding_id", ""), []).append(verdict)
    rows = []
    for ref in refs:
        findings = related.get(str(ref.get("label", "")), [])
        if findings:
            status = findings[0].get("status", "")
        elif existence and existence.get("status") == "done":
            status = "verified"
        else:
            status = "unknown"
        latest = _latest_reference_verdict(findings, verdicts_by_finding)
        if latest.get("decision") in ("exists", "missing"):
            # 只有文献存在性结论覆盖总览；原有“确认/误报”仅显示在详情与报告中
            status = "manual_exists" if latest["decision"] == "exists" else "manual_missing"
        rows.append({"reference": ref, "status": status, "findings": findings,
                     "latest_verdict": latest})
    return {"references": rows, "note": "" if doc_path.exists() else "这篇论文还没有保存解析结果，请重新审查。"}


def _latest_reference_verdict(findings: list[dict], verdicts_by_finding: dict[str, list[dict]]) -> dict:
    """同一文献可能有多条发现：返回版本号最大的人工结论，供参考文献总览展示。"""
    verdicts = [verdict for finding in findings
                for verdict in verdicts_by_finding.get(finding.get("id", ""), [])]
    return max(verdicts, key=lambda item: item.get("revision", 0), default={})


@app.get("/api/reviews/{review_id}/report")
def review_report(review_id: str, format: Literal["html", "json", "pdf"] = "html") -> Response:
    data = storage.read_json(review_dir(review_id) / "result.json")
    if format == "json":
        return Response(json.dumps(data, ensure_ascii=False, indent=2), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="review_{review_id}.json"'})
    html = render_html(data)
    if format == "pdf":
        try:
            pdf = render_pdf(html)
        except RuntimeError as exc:
            raise HTTPException(501, str(exc)) from exc
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="review_{review_id}.pdf"'})
    return HTMLResponse(html)


@app.post("/api/reviews/{review_id}/findings/{finding_id}/verdicts")
def add_verdict(review_id: str, finding_id: str, body: VerdictRequest) -> dict:
    """追加人工复核意见；expected_revision 与当前版本不一致时拒绝，防止多人同时修改互相覆盖。"""
    folder = review_dir(review_id)
    data = storage.read_json(folder / "result.json")
    if body.expected_revision != data.get("verdict_revision", 0):
        raise HTTPException(409, "结果已有新的复核记录，请刷新后重试")
    if not any(f.get("id") == finding_id for f in data.get("findings", [])):
        raise HTTPException(404, f"发现项不存在：{finding_id}")
    revision = data.get("verdict_revision", 0) + 1
    verdict = {"finding_id": finding_id, "decision": body.decision, "reason": body.reason.strip(),
               "reviewer": body.reviewer.strip(), "created_at": now_iso(), "revision": revision}
    data["verdict_revision"] = revision
    data.setdefault("verdicts", []).append(verdict)
    storage.write_json(folder / "result.json", data)
    return {"verdict_revision": revision, "verdicts": data["verdicts"]}


@app.get("/api/reviews/{review_id}/file")
def review_file(review_id: str) -> FileResponse:
    """原始 PDF，供前端连续阅读器加载。"""
    return FileResponse(_review_pdf(review_dir(review_id)), media_type="application/pdf")


def _figure_caption(figure: dict) -> Optional[pymupdf.Rect]:
    """图注区域。兼容 PaperDoc 的嵌套 location.bboxes 和 /doc 接口的扁平 bboxes。"""
    boxes = figure.get("bboxes") or (figure.get("location") or {}).get("bboxes") or []
    rect: Optional[pymupdf.Rect] = None
    for box in boxes:
        rect = pymupdf.Rect(box) if rect is None else rect | pymupdf.Rect(box)
    return rect


def _figure_rect(pdf_page: pymupdf.Page, figure: dict,
                 boundary_bottom: float = 0.0) -> Optional[pymupdf.Rect]:
    """图的显示区域：优先用解析出的图片区域，其次图注上方的嵌入图片，最后矢量图形聚类。

    boundary_bottom：同一页上一张图注的底边。矢量图聚类只取这条线以下的图形，
    避免把上一张图（或正文里的分隔线）裁进来。
    """
    rect: Optional[pymupdf.Rect] = None
    for box in figure.get("image_bboxes") or []:
        rect = pymupdf.Rect(box) if rect is None else rect | pymupdf.Rect(box)
    if rect is not None:
        return rect & pdf_page.rect
    caption = _figure_caption(figure)
    if caption is None:
        return None

    images = []
    for info in pdf_page.get_image_info():
        box = pymupdf.Rect(info["bbox"])
        if box.y1 > caption.y0 + 2 or box.x0 > caption.x1 or box.x1 < caption.x0:
            continue          # 只找图注上方、横向有重叠的图片
        if box.y0 < boundary_bottom - 1:
            continue          # 上一张图（或正文）里的图片
        images.append(box)
    if images:
        return _chain_regions(images) & pdf_page.rect

    # 矢量图（结构图、曲线图）没有嵌入图片：把相邻的线条/填充/文字聚成区域再裁剪
    try:
        clusters = pdf_page.cluster_drawings()
    except Exception:
        clusters = []
    regions = []
    for box in clusters:
        region = pymupdf.Rect(box) & pdf_page.rect
        if region.is_empty or region.y1 > caption.y0 + 2 or region.y0 < boundary_bottom - 1:
            continue
        if min(region.x1, caption.x1) - max(region.x0, caption.x0) <= 2:
            continue          # 横向不与图注重叠：不是这张图的组成部分
        if region.width < 12 or region.height < 12:
            continue          # 分隔线、页眉装饰
        regions.append(region)
    if not regions:
        return None
    box = _chain_regions(regions)
    # 坐标轴刻度、轴标题是文字，不在矢量聚类里：左右各留一点，底部延伸到图注上方
    bottom = min(caption.y0 - 2, box.y1 + 100)
    box = pymupdf.Rect(box.x0 - 30, box.y0 - 4, box.x1 + 30, bottom)
    return box & pdf_page.rect


def _chain_regions(regions: list[pymupdf.Rect], max_gap: float = 80.0) -> pymupdf.Rect:
    """从离图注最近的区域开始向上合并；间隔超过 max_gap 就停，避免把页眉图片或上一张图裁进来。"""
    ordered = sorted(regions, key=lambda r: r.y1, reverse=True)
    box = ordered[0]
    for region in ordered[1:]:
        if region.y1 < box.y0 - max_gap:
            break
        box |= region
    return box


def _figure_boundary(figures: list[dict], index: int, page_no: int) -> float:
    """同一页上一张图注的底边；用于把矢量图裁剪限制在当前图的区域内。"""
    current = _figure_caption(figures[index])
    if current is None:
        return 0.0
    bottom = 0.0
    for i, other in enumerate(figures):
        if i == index or (other.get("location") or {}).get("page") != page_no:
            continue
        caption = _figure_caption(other)
        if caption is not None and caption.y1 <= current.y0 + 1:
            bottom = max(bottom, caption.y1)
    return bottom


@app.get("/api/reviews/{review_id}/figures/{index}.png")
def figure_image(review_id: str, index: int) -> FileResponse:
    """按图序号裁剪图片，供前端图片墙展示。"""
    folder = review_dir(review_id)
    cached = folder / "figures" / f"{index}.png"
    if not cached.exists():
        doc_path = folder / "paperdoc.json"
        if not doc_path.exists():
            raise HTTPException(404, "解析结果尚未生成")
        figures = storage.read_json(doc_path).get("figures", [])
        if not 0 <= index < len(figures):
            raise HTTPException(404, "图片序号超出范围")
        page_no = (figures[index].get("location") or {}).get("page")
        if not page_no:
            raise HTTPException(404, "这张图没有页码")
        with PYMUPDF_LOCK:
            with pymupdf.open(_review_pdf(folder)) as pdf:
                if not 1 <= page_no <= pdf.page_count:
                    raise HTTPException(404, "页码超出范围")
                page = pdf[page_no - 1]
                rect = _figure_rect(page, figures[index],
                                    _figure_boundary(figures, index, page_no))
                if rect is None or rect.is_empty:
                    raise HTTPException(404, "没有找到这张图的图片区域")
                cached.parent.mkdir(exist_ok=True)
                page.get_pixmap(matrix=pymupdf.Matrix(PAGE_ZOOM, PAGE_ZOOM), clip=rect).save(cached)
    return FileResponse(cached, media_type="image/png")


@app.get("/api/reviews/{review_id}/pages/{page}.png")
def page_image(review_id: str, page: int) -> FileResponse:
    folder = review_dir(review_id)
    cached = folder / "pages" / f"{page}.png"
    if not cached.exists():
            with PYMUPDF_LOCK:
                with pymupdf.open(_review_pdf(folder)) as pdf:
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


def _status_message(status: str) -> str:
    return {"parsing": "正在解析文档", "checking": "正在运行核查项",
            "done": "审查完成", "failed": "审查失败"}.get(status, status)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


# React 工作台构建产物（frontend/dist）。没有构建时继续使用静态页。
WORKBENCH_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if WORKBENCH_DIST.exists():
    app.mount("/workbench", StaticFiles(directory=WORKBENCH_DIST, html=True), name="workbench")
