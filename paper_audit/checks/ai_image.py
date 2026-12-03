"""图片是否疑似 AI 生成：把适用的图片送到课题组的 AI 图像识别接口。【任务 T7，尚未实现】

要求（详见 TRAE_GUIDE.md 任务 T7，依赖任务 T3 生成的 doc.figures）：
- 从 ctx.services.pdf_path 打开 PDF，取出每个图（doc.figures）对应的图片：
  在图注所在页、图注上方找图片区域（page.get_image_info()），用 page.get_pixmap(clip=区域, dpi=150) 渲染成 PNG。
  找到的区域写回 figure.image_bboxes 不是必须的。
- 判断是否适用：照片、显微图等拍摄类适用；统计图表、流程图不适用。
  简单规则：把图片区域渲染成宽约 64 像素的小图（get_pixmap(matrix=缩放, clip=区域, alpha=False)），
  白色像素（三个通道都 ≥ 240）占比 > 0.45 且颜色数（每通道只取高 5 位后去重）< 120，视为图表，不送检。
  样例论文中：图 1 显微图 白色 0.02、颜色 126 → 送检；图 2 柱状图 白色 0.58、颜色 42 → 不适用。
- 适用的图片调用 ctx.services.forensics.detect(png_bytes)，返回 0–1 的分数（越大越像 AI 生成）。
- 分数 ≥ 阈值（default_config["suspect_threshold"]，默认 0.7）判为疑似。最强结论只到“疑似”，不能“确认”。
- 在 paper_audit/forensics.py 中实现真实的 HTTP 客户端（读取 config.FORENSICS_URL / FORENSICS_TOKEN），
  并在 review.default_services() 中接入。课题组接口的请求和返回格式以实际文档为准。

输出：
    reason_code                结论      严重程度  标题示例
    ai_generated_suspected     疑似问题  重要      图 1 疑似 AI 生成
    forensics_not_configured   无法评估  信息      未配置 AI 图像识别接口
    computation 写 “检测分数 0.95（阈值 0.70）”。
"""

from __future__ import annotations

from .base import Check, CheckContext, CheckOutcome, register


@register
class AiImageCheck(Check):
    id = "ai_image"
    name = "图片是否疑似 AI 生成"
    description = "判断哪些图片适合检测，调用 AI 图像识别接口，标出疑似项并保留图号和分数供复核。"
    order = 40
    default_config = {"suspect_threshold": 0.7}

    def run(self, ctx: CheckContext) -> CheckOutcome:
        raise NotImplementedError("尚未实现，见 TRAE_GUIDE.md 任务 T7")
