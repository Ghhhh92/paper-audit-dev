"""引用信息准确性：核对题名、作者、年份、发表来源、页码是否与权威记录一致。【任务 T6，尚未实现】

要求（详见 TRAE_GUIDE.md 任务 T6）：
- 复用任务 T5 在 checks/_crossref.py 中的核验结果，只比对“已核实”的文献。
- 逐字段比对（比较前统一大小写、去掉标点、统一连字符）：
    题名      相似度 < 0.85                      重要
    第一作者  姓氏不同                           重要
    年份      相差 1 年为一般，相差更多为重要
    发表来源  相似度 < 0.6                        一般（缩写很常见，不算重要）
    页码      两边都有时比较；起始页相差 ≥ 5 为重要，其余不同为一般
- 每条文献最多一条发现项，把所有不一致的字段写进 computation，每个字段一行：
    “第一作者：文中 LeCun，记录 Bengio”
- ctx.services.http 为 None 时返回“无法评估”（offline）。

输出：
    reason_code         结论      严重程度        标题示例
    metadata_mismatch   疑似问题  重要（有重要差异） 参考文献 [3] 的引用信息与 Crossref 记录不一致
    metadata_mismatch   提示      一般（只有一般差异） 同上
    offline             无法评估  信息            离线模式，未核对引用信息
"""

from __future__ import annotations

from .base import Check, CheckContext, CheckOutcome, register


@register
class CitationMetadataCheck(Check):
    id = "citation_metadata"
    name = "引用信息准确性"
    description = "核对题名、作者、年份、发表来源和页码是否与权威记录一致。"
    order = 20

    def run(self, ctx: CheckContext) -> CheckOutcome:
        raise NotImplementedError("尚未实现，见 TRAE_GUIDE.md 任务 T6")
