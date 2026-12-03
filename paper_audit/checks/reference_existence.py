"""参考文献真实性：按 DOI 或题名、作者到外部数据库核实文献是否存在。【任务 T5，尚未实现】

要求（详见 TRAE_GUIDE.md 任务 T5）：
- 有 DOI：GET https://api.crossref.org/works/{doi}；查到且题名相符即为已核实。
- 没有 DOI 或 DOI 查不到：GET https://api.crossref.org/works?query.bibliographic=<题名 第一作者 年份>&rows=5，
  对候选打分：0.6 × 题名相似度 + 0.25 × 第一作者姓氏一致 + 0.15 × 年份一致。
  ≥ 0.85 已核实；0.6–0.85 待核实（weak_match）；< 0.6 待核实（not_found，DOI 查不到时为 doi_not_found）。
- 所有请求都用 ctx.services.http（测试时会换成模拟接口）；它为 None 时返回“无法评估”（offline）。
- 核验结果放进共用工具 checks/_crossref.py，供任务 T6 复用，同一条文献不要重复请求。

输出：
    reason_code      结论      严重程度  标题示例
    doi_not_found    待核实    重要      参考文献 [5] 待核实
    not_found        待核实    重要      参考文献 [5] 待核实
    weak_match       待核实    一般      参考文献 [5] 待核实
    source_error     无法评估  信息      参考文献 [5] 查询失败
    offline          无法评估  信息      离线模式，未核验参考文献
已核实的文献不产生发现项。“待核实”的说明中要写明“未在数据库中找到可靠记录，不等于文献不存在”。
"""

from __future__ import annotations

from .base import Check, CheckContext, CheckOutcome, register


@register
class ReferenceExistenceCheck(Check):
    id = "reference_existence"
    name = "参考文献真实性"
    description = "按 DOI 或题名、作者核实文献是否存在，查不到可靠记录的标为“待核实”。"
    order = 10

    def run(self, ctx: CheckContext) -> CheckOutcome:
        raise NotImplementedError("尚未实现，见 TRAE_GUIDE.md 任务 T5")
