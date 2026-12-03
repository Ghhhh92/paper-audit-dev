"""实验结果前后一致性：摘要、正文、结论中的结果数值是否与表格一致。【任务 T8，尚未实现】

要求（详见 TRAE_GUIDE.md 任务 T8，依赖任务 T4 生成的 doc.tables[i].rows）：
- 在摘要和结论（以及正文）的句子中找带指标的百分数，如 “accuracy of 85.3%”。
- 判断它说的是表格中的哪个单元格：
    行 = 本文方法所在行（行名为 Ours / Our method / Proposed / 本文方法）
    列 = 句子中出现的列名（如数据集名 CellBench）
  只有唯一对应到一个单元格时才比较；对应不上就跳过，不要猜。
- 用 checks/_numbers.py 的 within_rounding 按文中的小数位比较（84.27 与 84.3 视为一致）。
- 检查 “outperforming all baselines on every dataset”“在所有数据集上均最优” 这类表述：
  逐列比较本文方法与其他方法（准确率类指标越大越好），有别的方法更高就报告。
- 对应关系是规则推断的，结论最多到“疑似”。

输出：
    reason_code                 结论      严重程度  标题示例
    text_table_mismatch         疑似问题  重要      摘要中的 85.3% 与表 1 “Ours / CellBench” 的 84.27 不一致
    superlative_contradicted    疑似问题  重要      “在所有数据集上最优”与表 1 不符：BloodCell 上 ViT（92.0）高于本文方法（91.2）
"""

from __future__ import annotations

from .base import Check, CheckContext, CheckOutcome, register


@register
class ResultConsistencyCheck(Check):
    id = "result_consistency"
    name = "实验结果前后一致性"
    description = "对比摘要、正文、结论与表格中同一方法、同一数据集、同一指标的数值。"
    order = 50

    def run(self, ctx: CheckContext) -> CheckOutcome:
        raise NotImplementedError("尚未实现，见 TRAE_GUIDE.md 任务 T8")
