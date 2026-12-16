"""图片是否疑似 AI 生成：把适用的图片送到课题组的 AI 图像识别接口。

只负责“找图、判断是否适用、送检、保存证据”；结论最强只到“疑似”，必须人工复核。
"""

from __future__ import annotations

import pymupdf

from ..models import Location, Severity, Status
from ..pdf_lock import PYMUPDF_LOCK
from .base import Check, CheckContext, CheckOutcome, register


@register
class AiImageCheck(Check):
    id = "ai_image"
    name = "图片是否疑似 AI 生成"
    description = "判断哪些图片适合检测，调用 AI 图像识别接口，标出疑似项并保留图号和分数供复核。"
    order = 40
    default_config = {"suspect_threshold": 0.7}

    def run(self, ctx: CheckContext) -> CheckOutcome:
        client = ctx.services.forensics
        if client is None:
            return self.not_assessable("forensics_not_configured", "未配置 AI 图像识别接口")

        figures = [f for f in ctx.doc.figures if f.location.bboxes]
        if not figures:
            return self.not_applicable("论文中没有可检测的图片")
        if not ctx.services.pdf_path:
            return self.not_assessable("pdf_not_found", "缺少原始 PDF，无法取图")

        threshold = float(ctx.cfg("suspect_threshold", 0.7))
        findings = []
        applicable = sent = suspected = 0
        prepared = []
        with PYMUPDF_LOCK:
            with pymupdf.open(ctx.services.pdf_path) as pdf:
                for fig in figures:
                    page = pdf[fig.location.page - 1]
                    caption_box = _union_bboxes(fig.location.bboxes)
                    image_box = _image_above(page, caption_box)
                    if image_box is None:
                        continue
                    if not _applicable(page, image_box):
                        continue
                    applicable += 1
                    png = page.get_pixmap(clip=image_box, dpi=150).tobytes("png")
                    prepared.append((fig, image_box, png))
        # 网络请求不放在 PDF 锁里，避免一次图像检测阻塞其他论文解析/翻页
        for fig, image_box, png in prepared:
            try:
                result = client.analyze(png) if hasattr(client, "analyze") else None
                score = float(result.score) if result is not None else float(client.detect(png))
            except Exception as exc:  # 单张图失败不影响其他图
                findings.append(self.finding(
                    Status.NOT_ASSESSABLE, "forensics_error", f"图 {fig.label} 检测失败",
                    severity=Severity.INFO,
                    message=f"{type(exc).__name__}: {exc}",
                    location=Location(page=fig.location.page, bboxes=[image_box], quote=fig.caption[:200]),
                ))
                continue
            sent += 1
            details = {"score": round(score, 4), "threshold": threshold}
            if result is not None:
                details.update({k: v for k, v in {
                    "label": result.label, "model_version": result.model_version,
                    "heatmap_png": result.heatmap_png,
                }.items() if v})
            if score >= threshold:
                suspected += 1
                findings.append(self.finding(
                    Status.SUSPECTED, "ai_generated_suspected", f"图 {fig.label} 疑似 AI 生成",
                    severity=Severity.MAJOR,
                    message="检测分数只表示可能性，请结合原始数据人工复核。",
                    location=Location(page=fig.location.page, bboxes=[image_box], quote=fig.caption[:200]),
                    computation=f"检测分数 {score:.2f}（阈值 {threshold:.2f}）",
                    details={"forensics": details},
                ))

        summary = f"共 {len(figures)} 个图，适用检测 {applicable} 个，疑似 {suspected} 个。"
        return CheckOutcome(findings=findings, summary=summary)


def _union_bboxes(bboxes):
    return (min(b[0] for b in bboxes), min(b[1] for b in bboxes),
            max(b[2] for b in bboxes), max(b[3] for b in bboxes))


def _image_above(page, caption_box):
    """在图注上方找横向有重叠、垂直距离最近的图片。"""
    best = None
    for info in page.get_image_info():
        box = tuple(info["bbox"])
        if box[3] > caption_box[1] + 2:
            continue
        overlap = min(box[2], caption_box[2]) - max(box[0], caption_box[0])
        if overlap <= 0:
            continue
        gap = caption_box[1] - box[3]
        if best is None or gap < best[0]:
            best = (gap, box)
    return best[1] if best else None


def _applicable(page, box) -> bool:
    """白色占比高且颜色少，视为统计图表，不送检。"""
    width = max(box[2] - box[0], 1.0)
    zoom = 64.0 / width
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=box, alpha=False)
    samples = pix.samples
    channels = pix.n
    total = max(pix.width * pix.height, 1)
    white = 0
    colors = set()
    for i in range(0, len(samples), channels):
        r, g, b = samples[i], samples[i + 1], samples[i + 2]
        if r >= 240 and g >= 240 and b >= 240:
            white += 1
        colors.add(((r >> 3) << 10) | ((g >> 3) << 5) | (b >> 3))
    return not (white / total > 0.45 and len(colors) < 120)
