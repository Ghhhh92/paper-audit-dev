"""实验结果前后一致性：摘要、正文、结论中的结果数值是否与表格一致。

数值与单元格的对应规则（结论最多到“疑似”）：
- 方法（行）：数值前面最近提到的方法，可以是本文方法（“本文方法”“our method”等），
  也可以是表格里的某个对比方法（“ResNet”）；
- 数据集或指标（列）：按分句找。中文 “在 CellBench 上的准确率为 84.27%” 列名在数值前，
  英文 “84.27% on CellBench” 列名在数值后；分句里没有时，看前面不含数值的分句（“在 CellBench 上，……”）；
  “分别为 x% 和 y%” / “respectively” 按顺序配对；
- 提升量、差值（“提高了 5.5%”“by 3.9%”“from 82.1%”）不是表格里的结果，跳过。
只有方法和列都唯一对应到一个单元格时才比较。
同时检查“在所有数据集上最优”“在某个数据集上最高”这类表述是否与表格中的其他方法矛盾。

已实现：
- 列名/行名模糊匹配（空白、短横线、斜杠空格），列名支持去掉括号单位与 “MACE at 30 Days”→“30-day” 别名；
- 单元格支持 “47 (27.98%)” 这类百分比（n;%）、表头带 % 的 “47 (27.98)” 以及 “1.39(0.18)” 这类系数（SE）；
- 回归/关联表列名为 Coefficient/Beta/Estimate 等时，正文 “β = 1.39” 可按系数列比较；
- 带符号小数（如回归系数 β = –0.223）按正负号比较；相对提升/增量/区间/诊断特异度等不会拿去和表格绝对值比较；
- 同一行名在表里出现多次且值不同（如两行 CLIP）时放弃比较，避免误报；
- 未被解析器识别的表格碎片行（数字很多、几乎没有逗号）不当作正文结果句；
- 统计检验量（χ²值、t/F/Z/r 值、P 值、显著性水平、DOI/URL 等）不拿去和表格结果比较；正文百分比与“人数”类整数单元格不比较；
- 正文没点名列名时，只对唯一的 Frequency/Percentage/Percentage (%) 类比例列做保守隐式匹配，且排除 One/Two 等级行、Yes/No 真假行、范围/极值句、交互项/亚组/近似值句；
- “57.2% of the total effect” 这类分母说法不把 “Total effect” 当方法行；“compared with B” 里的 B 不归属前面的数值，“X% in B” 则归属 B；
- 句子内提到图（Fig/Figure）时即使上一句提过表格也不比对；解析合并进来的脚注/下一句按句界切开，不把脚注里的方法名套到前一句的数值上；
- 无论有没有表格，都从摘要、结果、结论、正文中抽取带明确指标（含缩略词/指标短语）的百分比与小数，按指标、分组、时间点对齐做跨章节比较；统计量、差值、区间、近似值、表格/非结果条件跳过并分类计数；
- 覆盖统计写入 summary 与 details（抽取声明数、对齐组数、比较对数、各章节声明数、跳过原因分布、来源），没有可比对数值时也明确输出原因，不再按“没有识别到结果表格”静默跳过。
"""

from __future__ import annotations

import re
from decimal import Decimal
from difflib import SequenceMatcher

from ..models import Evidence, Location, Severity, Status
from ..parser import locate_text
from .. import config
from ..parser.text import canonical_label
from ._numbers import to_decimal, within_rounding
from ._result_claims import compare_text_claims
from ._vocab import load_vocabulary
from .base import Check, CheckContext, CheckOutcome, register

PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
# 指代本文方法的说法。单独的 “we”“我们” 不算：“我们比较了 ResNet（80.4%）” 里的数值不是本文方法的
OURS_RE = re.compile(
    r"\b(?:our\s+(?:method|model|approach|network|framework|system)s?|ours|"
    r"the\s+proposed\s+(?:method|model|approach|network|framework)|proposed\s+(?:method|model|approach))\b|"
    r"本文(?:提出的|所提的?)?(?:方法|模型|网络|算法|框架)|本文|所提(?:出的)?(?:方法|模型|网络|算法)|本方法|"
    r"我们(?:提出)?的(?:方法|模型|网络|算法)",
    re.I,
)
# 全面最优：“在所有/各/两个数据集上 + 均/都/全面 + 最优/最好/最佳/优于”
FULL_SUPERLATIVE_RE = re.compile(
    r"(?:在所有|在各|在两个|在全部|在每一个|在每个)[^，。；]*?(?:均|都|全面|全部)[^，。；]*?"
    r"(?:最优|最好|最佳|优于|领先|超过)"
    r"|(?:均|都|全面)(?:优于|超过|领先)"
    r"|(?:outperform\w*|superior\s+to|better\s+than)\s+(?:all|every|each)"
    r"|(?:best\s+performance\s+on|state-of-the-art\s+on|best\s+on)\s+(?:all|every|each)",
    re.I,
)
# 不带“所有”的最优说法：只点名某个数据集时，需要检查该列
BEST_SUPERLATIVE_RE = re.compile(
    r"最优|最好|最佳|最高|最低|最大|最小|最少|(?:高于|低于|优于|超过|好于)(?:其他|其它|所有|其余)|"
    r"\bbest\b|\bhighest\b|\blowest\b|\b(?:higher|lower|better)\s+than\s+(?:all|any)\b", re.I)
# 说法本身带方向：“最高/高于其他” 查最大值，“最低/低于其他” 查最小值；“最优/优于” 看指标方向
MAX_WORDS_RE = re.compile(r"最高|最大|最多|(?:高于|超过)(?:其他|其它|所有|其余)|highest|largest|higher\s+than", re.I)
MIN_WORDS_RE = re.compile(r"最低|最小|最少|低于(?:其他|其它|所有|其余)|lowest|smallest|lower\s+than", re.I)
# 越小越好的指标（虚警率、错误率、误差、损失、时间、参数量……）；表头带 ↓ 也算
LOWER_BETTER_RE = re.compile(
    r"↓|虚警|误检|漏检|错误|误差|损失|偏差|时间|耗时|延迟|时延|参数量|计算量|内存|显存|能耗|功耗|"
    r"\b(?:loss|error|err|far|fpr|fnr|eer|wer|cer|ter|mse|rmse|mae|mape|perplexity|ppl|latency|time|runtime|"
    r"params?|parameters|flops|macs|memory|fid|kid|lpips|bpd|nll|miss\s+rate|false\s+alarm)\b", re.I)
# 提出本文方法时的说法，用来认出本文方法的名字（“所提MFF检测器”“提出一种……（MFF）”“we propose TableFormer”）
PROPOSE_BEFORE_RE = re.compile(
    r"(?:所提(?:出)?的?|本文(?:提出的|所提的?)?|提出(?:了)?(?:一种|一个)?[^，。；]{0,24}?[（(]?|"
    r"we\s+(?:propose|present|introduce)[^.]{0,40}?|the\s+proposed|\bour|named|called|dubbed|termed)\s*$", re.I)
# 指标名：表格的列是数据集或条件（如 HH/HV/VV/VH 四种极化）、指标只写在表注里时，靠它把说法对应到表格
METRIC_TERM_RE = re.compile(
    r"检测概率|虚警率|虚警概率|准确率|正确率|识别率|精度|精确率|召回率|查全率|查准率|错误率|误差|误检率|漏检率|"
    r"成功率|损失|耗时|运行时间|"
    r"\b(?:accuracy|precision|recall|f1(?:-score)?|error\s+rate|error|auc|map|miou|iou|bleu|rouge|psnr|ssim|"
    r"detection\s+probability|false\s+alarm\s+rate|latency|runtime)\b", re.I)
ALL_WORD_RE = re.compile(r"均|都|全部|一致|all\b|every\b|each\b|consistently", re.I)
DECIMAL_RE = re.compile(r"(?<![\d.])(\d+\.\d{2,})(?![\d.%])")
OURS_ROW_RE = re.compile(
    r"^(?:ours|our\s+method|our\s+model|proposed(?:\s+method|\s+model)?|本文方法|本文模型|本文|本方法|"
    r"所提方法|我们的方法)$|[(（]\s*(?:ours|本文|本文方法)\s*[)）]",
    re.I,
)
CLAUSE_SPLIT_RE = re.compile(r"[,;，；]|(?<=[.!?。！？])\s+")
RESPECTIVELY_RE = re.compile(r"分别|respectively", re.I)
# 数值前后出现这些词时，它是提升量、差值或变化前的数值，不是表格中的结果
DELTA_BEFORE_RE = re.compile(
    r"(?:\bby|\bfrom|improvement\s+of|gain\s+of|increase\s+of|decrease\s+of|margin\s+of|"
    r"\b(?:less|more|greater|fewer|higher|lower|larger|smaller)\s+than|"
    r"\b(?:at\s+least|at\s+most|up\s+to|no\s+more\s+than|no\s+less\s+than)\b|"
    r"提高了?|提升了?|增加了?|增长了?|降低了?|下降了?|减少了?|高出|低于|高于|领先|超出|超过|相差|差距为?|由|从)\s*$",
    re.I,
)
DELTA_AFTER_RE = re.compile(r"^\s*(?:%\s*)?(?:higher|lower|more|less|better|worse|improvement|gain|个百分点|百分点)", re.I)
# BERT：“obtaining 4.5% and 7.0% respective average accuracy improvement over the prior state of the art”
# 数值 4.5% 是相对提升量，不是表里的 82.1 分；同一分句后面出现 improvement/gain 等且带对比对象时跳过。
IMPROVEMENT_AFTER_RE = re.compile(r"\b(?:improvement|gain|increase|decrease|reduction)\b", re.I)
COMPARISON_AFTER_RE = re.compile(r"\b(?:over|compared|relative|respective|respectively|than|from)\b", re.I)
# 诊断试验指标：正文写 “specificity of 79.35% for 30-day MACE” 时，数值是特异度，
# 不能和 “MACE at 30 Days (n;%)” 列的发病率/例数相比；列名本身含这个指标词时除外。
DIAGNOSTIC_METRIC_RE = re.compile(
    r"\b(?:sensitivity|specificity|positive\s+predictive\s+value|negative\s+predictive\s+value|"
    r"ppv|npv|odds\s+ratio|hazard\s+ratio|relative\s+risk|likelihood\s+ratio)\b|"
    r"敏感度|灵敏度|特异度|阳性预测值|阴性预测值",
    re.I,
)
# 带符号的正负值、“2-3%”这类区间、以及 “adds 3%” 这类增量，不是表格里的结果
SIGN_BEFORE_RE = re.compile(r"[+＋±]\s*$")
RANGE_BEFORE_RE = re.compile(r"\d\s*[-–—]\s*$")
RANGE_AFTER_RE = re.compile(r"^\s*[-–—~～]\s*\d")
CHANGE_FROM_BASELINE_RE = re.compile(
    r"\b(?:decreased|increased|improved|reduced|declined|changed?|change)\b[^.;]{0,100}"
    r"\b(?:from\s+baseline|baseline\s+to)\b[^.;]{0,100}$", re.I)
INTERACTION_HEADER_RE = re.compile(r"\binteraction(?:\s+term)?s?\b|交互(?:作用|项)?", re.I)
TIME_INDEX_HEADER_RE = re.compile(
    r"^(?:months?|weeks?|years?|time(?:\s*point)?|visit|follow[- ]?up|duration|"
    r"id|no\.?|number|n|序号|时间|月份|周|年|随访|时间点)$", re.I)
INCREMENT_BEFORE_RE = re.compile(
    r"\b(?:adds?|added|contribut(?:es|ed)|boosts?|boosting|gains?|yields?)\s*$", re.I)
# 表头像是百分比/比率指标时才允许与整数单元格（如 Accuracy 列写 “85”）比较
PERCENT_HEADER_RE = re.compile(
    r"%|％|率|比|占比|成分|percent|percentage|rate|ratio|proportion|share|fraction|"
    r"accuracy|precision|recall|score|f1|auc|sensitivity|specificity", re.I)
# 回归/关联分析表里的系数列：正文通常写 “β = 1.39”，表头写 “Adjusted Coefficient (SE)”
COEFFICIENT_HEADER_RE = re.compile(
    r"\b(?:coefficients?|coef\.?|beta|estimates?|effect)\b|系数|β", re.I)
COEFFICIENT_WORDS = {"β", "beta", "coefficient", "coefficients", "coef", "系数"}
# “(95% UI)/(95% CI)”里的百分号是区间说明，不代表该列本身是百分比
CI_NOTE_RE = re.compile(r"\s*[（(]\s*95\s*%\s*(?:UI|CI|confidence\s+interval)[^）)]*[）)]", re.I)
# 仅用于“正文没点名列名”时的保守推断：只认 n (%)/Frequency (%)/Percentage 这种明显的比例列
GENERIC_PERCENT_HEADER_RE = re.compile(r"frequency|percentage|percent|proportion|share|占比|频率|百分比", re.I)
GENERIC_LEVEL_ROW_RE = re.compile(
    r"^(?:one|two|three|four|five|six|seven|eight|nine|ten|first|second|third|fourth|fifth|none|nil)"
    r"(?:\s+or\s+more)?$", re.I)


def _is_percent_header(name: str) -> bool:
    return bool(PERCENT_HEADER_RE.search(CI_NOTE_RE.sub("", name or "")))
# 交互项、亚组/分层分析和近似值不是主表里的主效应单元格，跳过避免拿主效应行硬比
INTERACTION_CLAIM_RE = re.compile(
    r"\b(?:interactions?|interaction\s+terms?|subgroups?|stratified|moderat(?:or|ion)|"
    r"approximately|roughly|about|around|"
    r"for\s+(?:unmarried|married|males?|females?)|"
    r"across\s+(?:all\s+)?(?:groups|subgroups)|among\s+(?:unmarried|married|males?|females?|boys?|girls?|adolescents?))\b|"
    r"交互(?:作用|项)|亚组|分层|约|大约|左右|≈|∼|~", re.I)
# 正文没点名列名、要靠“隐式列匹配”时，范围/极值类句子（常来自图或跨列比较）不参与，
# 例如 “ranging from 9.08% in Mozambique to 61.49% in Comoros” 里的百分比是各国患病率，不是表格里的样本占比
IMPLICIT_SKIP_RE = re.compile(
    r"\b(?:ranging|ranged|ranges)\s+from\b|\bfrom\s+\d[^.;]{0,80}?\bto\s+\d|"
    r"\b(?:highest|lowest|greatest|smallest|maximum|minimum)\b|"
    r"最高|最低|最大|最小|范围|从.{0,30}?到", re.I)
GENERIC_BOOLEAN_ROW_RE = re.compile(r"^(?:yes|no)$", re.I)
DENOMINATOR_BEFORE_RE = re.compile(r"\b(?:of|out\s+of)\s+(?:the\s+)?$", re.I)


@register
class ResultConsistencyCheck(Check):
    id = "result_consistency"
    name = "实验结果前后一致性"
    description = "对比摘要、正文、结论与表格中同一方法、同一数据集、同一指标的数值。"
    order = 50

    def run(self, ctx: CheckContext) -> CheckOutcome:
        doc = ctx.doc
        tables = [t for t in doc.tables if t.rows and len(t.rows) >= 2 and t.confidence >= 0.6]
        text_pairs, cov = compare_text_claims(doc.sentences)
        text_findings = self._text_claim_findings(doc, text_pairs)
        sources = ["文本"] + (["表格"] if tables else [])
        details = {
            "declared_claims": cov.declared,
            "aligned_groups": cov.groups,
            "comparable_pairs": cov.pairs,
            "by_bucket": dict(cov.by_bucket),
            "skip_reasons": dict(cov.skipped),
            "sources": sources,
            "text_findings": len(text_findings),
        }
        if not tables:
            if cov.declared == 0:
                details["table_claims"] = 0
                return CheckOutcome(
                    findings=[],
                    summary=f"未抽到可比对的结果数值；{cov.summary()}来源：文本。",
                    details=details,
                )
            details["table_claims"] = 0
            summary = f"{cov.summary()}发现 {len(text_findings)} 处文本结果不一致；来源：文本。"
            return CheckOutcome(findings=text_findings, summary=summary, details=details)

        self.proposed = _proposed_names(doc, tables)
        table_findings, claims = self._text_vs_table(doc, tables)
        table_findings += self._superlatives(doc, tables)
        details["table_claims"] = claims
        findings = table_findings + text_findings
        summary = (f"比对 {claims} 个正文结果数值，发现 {len(table_findings)} 处疑似不一致；"
                   f"{cov.summary()}发现 {len(text_findings)} 处文本结果不一致；来源：文本+表格。")
        return CheckOutcome(findings=findings, summary=summary, details=details)

    @staticmethod
    def _strong_text_mismatch(a, b) -> bool:
        """同指标同分组且数值差异超过舍入误差，或两句表述高度相似仅数值不同：可升级为 confirmed。"""
        if a.kind != b.kind:
            return False
        try:
            av, bv = float(a.value), float(b.value)
        except Exception:
            return False
        if max(abs(av), abs(bv)) == 0:
            return False
        rel = abs(av - bv) / max(abs(av), abs(bv))
        if rel < 0.02 and abs(av - bv) < 0.05:
            return False
        if a.kind == "percent" and a.metric == b.metric and a.group and b.group \
                and a.group == b.group and a.time == b.time:
            return True
        norm = lambda s: re.sub(r"\d+(?:\.\d+)?", "#", (s or "").lower())
        similarity = SequenceMatcher(None, norm(a.sentence.text), norm(b.sentence.text)).ratio()
        return a.kind == "percent" and similarity >= 0.55

    def _text_claim_findings(self, doc, pairs) -> list:
        findings = []
        labels = {"abstract": "摘要", "body": "正文", "results": "结果", "conclusion": "结论"}
        for a, b in pairs:
            la, lb = labels.get(a.bucket, a.bucket), labels.get(b.bucket, b.bucket)
            strong = self._strong_text_mismatch(a, b)
            unit = "%" if a.kind == "percent" else ""
            title = (f"{la}中的 {a.metric_label} {a.quote} 与{lb}中的 {b.quote} 不一致")
            group_note = f"；分组：{a.group_label or a.group}" if (a.group or b.group) else ""
            time_note = f"；时间点：{a.time}" if (a.time or b.time) else ""
            findings.append(self.finding(
                Status.CONFIRMED if strong else Status.SUSPECTED, "text_claim_mismatch", title,
                severity=Severity.MAJOR,
                message=("同一指标在摘要/结果/结论中的表述高度相似或同指标同分组但数值不同，已超出舍入误差，请核对是否修改了数值未同步。"
                         if strong else
                         "同一指标在摘要/结果/结论中的数值不同；数值由规则自动抽取，请人工核对是否为不同数据集、不同分析口径或四舍五入。"),
                location=(locate_text(doc, a.quote, page=a.sentence.location.page)
                          or a.sentence.location),
                evidence=[Evidence(label=f"{lb}（{b.sentence.section or lb}）",
                                   text=b.sentence.text[:180], location=b.sentence.location)],
                computation=(f"{a.metric_label}：{la} = {a.raw}{unit}，{lb} = {b.raw}{unit}"
                             f"{group_note}{time_note}"),
                details={"metric": a.metric, "metric_label": a.metric_label,
                         "left_bucket": a.bucket, "right_bucket": b.bucket,
                         "left_value": float(a.value), "right_value": float(b.value),
                         "group": a.group or b.group, "time": a.time or b.time},
            ))
        return findings

    # ------------------------------------------------------------------

    def _text_vs_table(self, doc, tables) -> tuple[list, int]:
        findings = []
        claims = 0
        proposed = self.proposed
        columns = _column_names(tables)
        claim_columns, alias_map = _claim_columns(tables, columns)
        methods = _method_names(tables, proposed)
        for index, s in enumerate(doc.sentences):
            if _looks_like_table_text(s.text):
                continue                  # 没识别出来的表格内容被拼成了“句子”，不是正文表述
            if INTERACTION_CLAIM_RE.search(s.text):
                continue                  # 交互项/亚组/分层系数和主效应不是同一个单元格
            if FIGURE_MENTION_RE.search(s.text):
                continue                  # 句子本身说的是图里的数，即使上一句提过某张表也不拿来比
            named = _referenced_tables(doc.sentences, index, tables)
            if not named and _refers_to_figure(doc.sentences, index):
                continue                  # 说的是图里的数（“In Figure 2, we plot … (0.15 vs 0.35 …)”），不与表格比
            scope = named or tables       # 句子（或上一句）点名了表格时只查那几张
            raw_claims = list(_claims(s.text, claim_columns, methods, proposed))
            claim_method_counts = {}
            for _, method0, _, _ in raw_claims:
                claim_method_counts[method0] = claim_method_counts.get(method0, 0) + 1
            for m, method, column, raw in raw_claims:
                shown = raw + ("%" if m.group(0).rstrip().endswith("%") else "")
                percent = shown.endswith("%")
                column = alias_map.get(column.lower(), column) if column else None
                context_before = s.text[max(0, m.start() - 160):m.start()]
                if column is None:
                    # 正文没点名列名但方法只出现一次：若该方法在表里只对应一个百分比/系数列，
                    # 允许按“唯一匹配”的方式比对（如 “Males represented 75.6%” ↔ 表 “Frequency (%)”）
                    if claim_method_counts.get(method) != 1 or IMPLICIT_SKIP_RE.search(s.text):
                        continue
                    matches = _implicit_matching_cells(scope, method, percent, proposed,
                                                       context_before, s.text)
                else:
                    matches = _matching_cells(scope, method, column, proposed, percent=percent,
                                              context_before=context_before)
                if len(matches) != 1:
                    continue
                table, row, col_index, cell, cell_value = matches[0]
                # 大型表格的行名常是普通词/人口学分类（Cigarette、Higher、Male…），正文同词碰撞
                # 极易配到不同实验设置；只有行名像模型/方法名时才做正文-表格比对。
                # 小表（≤4 行）保留描述性百分比/系数核对（如 Male/Female、β 系数回归用例）。
                if method != "ours" and not _looks_like_model_label(method) and len(table.rows) > 4:
                    continue
                claims += 1
                if _same_value(cell_value, raw, percent=percent):
                    continue
                row_label = table.rows[row][0].strip()
                name = f"表 {table.label}" if table.label else "表格"
                where = _where(s)
                bbox = None
                if row < len(table.cell_bboxes) and col_index < len(table.cell_bboxes[row]):
                    bbox = table.cell_bboxes[row][col_index]
                cell_location = Location(
                    page=table.page or 1,
                    bboxes=[bbox] if bbox else table.location.bboxes,
                    quote=cell,
                )
                findings.append(self.finding(
                    Status.SUSPECTED, "text_table_mismatch",
                    f"{where}中的 {shown} 与{name} “{row_label} / {table.rows[0][col_index].strip()}” 的 {cell} 不一致",
                    severity=Severity.MAJOR,
                    message="数值与表格单元格的对应关系由规则推断，请人工确认是否为同一实验设置。",
                    location=locate_text(doc, m.group(0), page=s.location.page) or s.location,
                    evidence=[Evidence(label=f"{name}单元格", text=cell, location=cell_location)],
                    computation=f"{name} 中 {row_label} / {table.rows[0][col_index].strip()} = {cell}，文中为 {shown}",
                ))
        return findings, claims

    def _superlatives(self, doc, tables) -> list:
        """“最优”类表述与表格是否矛盾。

        每个说法只检查它所在分句点名的列（没有点名时看前面最近的分句）；“在所有数据集上均优于”检查全部列。
        方向：“最高/高于其他” 查最大值，“最低/低于其他” 查最小值，“最优/优于” 按指标方向
        （config/metrics.yaml 优先；词表未收录的指标退回“虚警率、错误率、损失、时间等越小越好”）。
        """
        findings = []
        proposed = self.proposed
        methods = _method_names(tables, proposed)
        columns = _column_names(tables)
        for index, s in enumerate(doc.sentences):
            text = s.text
            if not _ours_spans(text, proposed):
                continue
            scope = _referenced_tables(doc.sentences, index, tables) or tables   # 句子（或上一句）点名了表格时只查那几张
            mentioned = _mentions(text, columns)
            clauses = _clauses(text)
            claims = []                     # (说法, 要查的列名或 None 表示全部列, 是否全面最优)
            full = FULL_SUPERLATIVE_RE.search(text)
            if full and not _subject_is_other(text, full.start(), methods, proposed):
                claims.append((full, [name for _, _, name in mentioned] or None, True))
            elif not full:
                for best in BEST_SUPERLATIVE_RE.finditer(text):
                    if _subject_is_other(text, best.start(), methods, proposed):
                        continue
                    wanted = _columns_near(best.start(), mentioned, clauses)
                    if wanted:
                        claims.append((best, wanted, False))
                        continue
                    # 分句没点名列，但点名了表注中的指标并说“均……最高”：查该表的全部列
                    a, b = clauses[_clause_index(best.start(), clauses)]
                    metric = METRIC_TERM_RE.search(text, a, b)
                    if metric and ALL_WORD_RE.search(text, a, b):
                        claims.append((best, ("metric", metric.group(0)), True))
            violation = None
            for word, wanted, is_full in claims:
                if isinstance(wanted, tuple):
                    subset = [t for t in scope if wanted[1].lower() in (t.caption or "").lower()]
                    if len(subset) != 1:
                        continue          # 指标对应不到唯一的表，不判断
                    violation = self._find_violation(subset, word.group(0), None, True, proposed, metric=wanted[1])
                else:
                    violation = self._find_violation(scope, word.group(0), wanted, is_full, proposed)
                if violation:
                    break
            if not violation:
                continue

            table, row, col, ours_value, value, is_full, lower = violation
            column = table.rows[0][col].strip() or f"第 {col + 1} 列"
            other = table.rows[row][0].strip() or f"第 {row + 1} 行"
            ours = table.rows[_ours_row(table, proposed)][0].strip()
            bbox = None
            if row < len(table.cell_bboxes) and col < len(table.cell_bboxes[row]):
                bbox = table.cell_bboxes[row][col]
            evidence_location = Location(
                page=table.page or 1,
                bboxes=[bbox] if bbox else table.location.bboxes,
                quote=table.rows[row][col],
            )
            name = f"表 {table.label}" if table.label else "表格"
            if isinstance(is_full, str):
                prefix = f"{is_full}均为最{'低' if lower else '高'}"
            else:
                prefix = "在所有数据集上最优" if is_full else f"在 {column} 上最优"
            relation = "低于" if lower else "高于"
            findings.append(self.finding(
                Status.SUSPECTED, "superlative_contradicted",
                f"“{prefix}”与{name}不符：{column} 上 {other}（{value}）{relation}本文方法（{ours_value}）",
                severity=Severity.MAJOR,
                message="表述可能指其他表格或其他设置，请人工确认。"
                        + ("该列按“越小越好”判断。" if lower else ""),
                location=locate_text(doc, s.text[:80], page=s.location.page) or s.location,
                evidence=[Evidence(label=f"{name}单元格", text=table.rows[row][col],
                                   location=evidence_location)],
                computation=f"{name} 中 {column}：{other} = {value}，{ours} = {ours_value}",
            ))
        return findings

    @staticmethod
    def _find_violation(tables, word: str, wanted, is_full: bool, proposed, metric: str = ""):
        """找第一个反例：(表, 行, 列, 本文值, 反例值, 是否全面最优, 是否越小越好)。metric：表注中的指标名，决定方向。"""
        for table in tables:
            ours_row = _ours_row(table, proposed)
            if ours_row is None or not table.rows:
                continue
            header = table.rows[0]
            if is_full and wanted and not any(h.strip() in wanted for h in header[1:]):
                continue
            for col in range(1, len(header)):
                if not is_full and header[col].strip() not in wanted:
                    continue
                if not metric and re.fullmatch(r"[-+]?\d+(?:\.\d+)?%?", header[col].strip()):
                    continue      # 表头没解析出来（第一行就是数据）：不知道这一列是什么指标、越大越好还是越小越好
                if MAX_WORDS_RE.search(word):
                    lower = False
                elif MIN_WORDS_RE.search(word):
                    lower = True
                else:
                    # 优先用 config/metrics.yaml 的指标方向；词表里没有时退回内置的“越小越好”正则
                    known = load_vocabulary(config.CONFIG_DIR).metric_in(metric or header[col])
                    lower = (not known.higher_is_better) if known else bool(LOWER_BETTER_RE.search(metric or header[col]))
                ours_value = _cell_number(table, ours_row, col)
                if ours_value is None:
                    continue
                for row in range(1, len(table.rows)):
                    if row == ours_row:
                        continue
                    value = _cell_number(table, row, col)
                    if value is not None and (value < ours_value if lower else value > ours_value):
                        return table, row, col, ours_value, value, (metric or is_full), lower
        return None


def _looks_like_table_text(text: str) -> bool:
    """一“句”里有 8 个以上数值、却几乎没有逗号分号：多半是没识别出来的表格行拼成的。

    例：“Papers w/ PDF 28.9M (35.6%) Papers w/ bibliographies 27.6M (34.1%) Papers w/ GROBID …”
    但医学论文的结果句也会在一句话里连续列不同时间点/分组的百分比（“30-day: 58.6%; 45-day: 63.8%”），
    带句末标点且有不少英文/中文实词的不是表格碎片，不能跳过。
    """
    numbers = len(re.findall(r"(?<![\w.])\.?\d+(?:\.\d+)?[%kKMB]?", text))
    commas = len(re.findall(r"[,，;；、]", text))
    # 表格行碎片：方法名后紧跟两列分数（“RNNencdec-30 13.93 24.19 … RNNsearch-30 21.50 31.44”）
    if numbers >= 3 and commas <= 1:
        glued = re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}\s+\d+(?:\.\d+)?", text)
        if len(glued) >= 2:
            return True
    if numbers < 8 or commas >= numbers / 3:
        return False
    words = len(re.findall(r"[A-Za-z]{2,}|[\u4e00-\u9fff]{2,}", text))
    return not (words >= 8 and re.search(r"[.!?。！？]\s*$", text.strip()))


TABLE_MENTION_RE = re.compile(r"(?:表|Table|Tab\.)\s*([A-Z]?\d+(?:[.\-–]\d+)?|[IVX]+\b)")


def _referenced_tables(sentences, index: int, tables) -> list:
    """句子点名的表格（“从表5可以看到……”）；句子没点名时看同一段的上一句（“……结果如表5所示。”）。"""
    by_label = {canonical_label(t.label): t for t in tables if t.label}
    for k in (index, index - 1):
        if k < 0:
            break
        if k < index and (sentences[k].location.page != sentences[index].location.page
                          or sentences[k].section != sentences[index].section):
            break
        found = [by_label[label] for label in dict.fromkeys(canonical_label(m.group(1))
                                                              for m in TABLE_MENTION_RE.finditer(sentences[k].text))
                 if label in by_label]
        if found:
            return found
    return []


FIGURE_MENTION_RE = re.compile(r"(?:\bFig(?:ure)?s?\.?|图)\s*\d")


def _refers_to_figure(sentences, index: int) -> bool:
    """句子或同一段的上一句提到了图（没有提到表时，句中数值多半是从图中读出的）。"""
    for k in (index, index - 1):
        if k < 0 or (k < index and (sentences[k].location.page != sentences[index].location.page
                                    or sentences[k].section != sentences[index].section)):
            break
        if FIGURE_MENTION_RE.search(sentences[k].text):
            return True
    return False


def _ours_row(table, proposed=()) -> int | None:
    """本文方法所在行：行名是 “Ours/本文方法” 一类，或者是正文中认出的本文方法名（如 “MFF”）。"""
    names = {p.lower() for p in proposed}
    rows = [row for row in range(1, len(table.rows))
            if table.rows[row] and (OURS_ROW_RE.search(_row_label(table.rows[row][0]))
                                    or _row_label(table.rows[row][0]).lower() in names)]
    return rows[0] if len(rows) == 1 else None      # 本文方法占多行（按数据集分组的表）时不确定比哪一行，不比


def _ours_spans(text: str, proposed=()) -> list[tuple[int, int, str]]:
    """句子中指代本文方法的位置：“本文方法”“our method” 等说法，以及本文方法的名字。"""
    spans = [(m.start(), m.end(), "ours") for m in OURS_RE.finditer(text)]
    spans += [(a, b, "ours") for a, b, _ in _mentions(text, list(proposed))]
    return sorted(spans)


def _proposed_names(doc, tables) -> tuple[str, ...]:
    """从正文中认出本文方法的名字：表格行名在 “所提/本文/提出一种……（X）/we propose/our X/X (ours)” 后面出现。"""
    labels = set()
    for t in tables:
        for row in t.rows[1:]:
            label = _row_label(row[0]) if row else ""
            if len(label) >= 2 and not NUMBER_RE.fullmatch(label) and not OURS_ROW_RE.search(label):
                labels.add(label)
    found = []
    texts = [s.text for s in doc.sentences]
    for label in sorted(labels, key=len, reverse=True):
        pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(label)}(?![A-Za-z0-9])", re.I)
        for t in texts:
            if any(PROPOSE_BEFORE_RE.search(t[max(0, m.start() - 60):m.start()])
                   or re.match(r"\s*[(（]\s*(?:ours|本文)", t[m.end():m.end() + 12], re.I)
                   for m in pattern.finditer(t)):
                found.append(label)
                break
    return tuple(found)


def _columns_near(position: int, mentioned, clauses) -> list[str]:
    """说法所在分句点名的列；没有时取前面最近一个点名了列的分句。"""
    ci = _clause_index(position, clauses)
    for j in range(ci, -1, -1):
        a, b = clauses[j]
        names = [name for s0, e0, name in mentioned if a <= s0 and e0 <= b]
        if names:
            return names
    return []


def _same_value(cell: str, raw: str, percent: bool) -> bool:
    """单元格与文中数值是否一致（按原文小数位）；允许一边写 0.987、一边写 98.7(%)。"""
    value = to_decimal(cell)
    if within_rounding(value, raw):
        return True
    # 表格只保留一位小数（81.2）、正文写两位（81.19）：按表格的小数位再看一次舍入
    try:
        raw_dec = to_decimal(raw)
        if within_rounding(raw_dec, cell):
            return True
    except Exception:
        pass
    return within_rounding(value * 100, raw) or within_rounding(value / 100, raw + "%")


def _row_label(text: str) -> str:
    """行名去掉文献引用和多余空白：“ResNet [3]” → “ResNet”。"""
    return re.sub(r"\s*\[[\d,\s\-–]+\]\s*$", "", " ".join((text or "").split()))


def _column_names(tables) -> list[str]:
    """表头中的列名。纯数字的“列名”（表格第一行其实是数据）不算。"""
    return sorted({name.strip() for t in tables if t.rows for name in t.rows[0][1:]
                   if name.strip() and not re.fullmatch(r"[\d.,%±<>≤≥\s\-–]+", name.strip())},
                  key=len, reverse=True)


# 汇总行（“Average”“Total”“平均”“合计”）不是对比方法；它们又是常用词，正文里的 “average uncertainty” 不是在说这一行
AGGREGATE_ROW_RE = re.compile(r"^(?:average|avg\.?|mean|total|overall|all|sum|平均(?:值)?|均值|合计|总计|总体|全部)$", re.I)


def _method_names(tables, proposed=()) -> list[str]:
    """表格中对比方法的行名（不含本文方法行），用于判断数值说的是哪个方法。"""
    names = set()
    for t in tables:
        ours = _ours_row(t, proposed)
        for row in range(1, len(t.rows)):
            label = _row_label(t.rows[row][0]) if t.rows[row] else ""
            if row != ours and len(label) >= 2 and not NUMBER_RE.fullmatch(label) \
                    and not AGGREGATE_ROW_RE.match(label) and not GENERIC_LEVEL_ROW_RE.match(label) \
                    and not GENERIC_BOOLEAN_ROW_RE.match(label):
                names.add(label)
    return sorted(names, key=len, reverse=True)


def _looks_like_model_label(label: str) -> bool:
    """表格行名是否像模型/方法名（GPT-4、ResNet-50、MB-pol、I/E、Random Forest 等）。

    普通英文词或人口学/分组标签（Higher、Cigarette、Male、No glass nearby）与正文同词碰撞时
    几乎必然误配到不同实验设置，不作为正文-表格数值比对对象。
    """
    label = (label or "").strip()
    if len(label) < 2:
        return False
    if re.search(r"\d", label) or re.search(r"[a-z][A-Z]", label):
        return True
    if label.replace(" ", "").isupper() and len(label.replace(" ", "")) >= 2:
        return True          # CLIP / BERT / MACE 等全大写缩写
    if label.lower() in {"ours", "our method", "proposed", "proposed method", "this study", "本文方法"}:
        return True
    if re.search(r"[-_/]", label) and re.search(r"[A-Za-z]", label):
        return True
    tokens = [t for t in re.split(r"\s+", label) if t]
    return len(tokens) >= 2 and sum(1 for t in tokens if t[:1].isupper()) >= 2


def _name_pattern(name: str) -> str:
    """名称的模糊匹配：空白可有可无，短横线兼容 – —，斜杠两侧可有空格（“> 52 ng/L” ↔ “>52 ng/L”）。"""
    normalized = name.strip().replace("–", "-").replace("—", "-")
    if re.fullmatch(r"[A-Za-z]{4,}", normalized) and not normalized.lower().endswith("s"):
        return re.escape(normalized) + r"s?"      # 行名/列名单复数：Male ↔ males, Female ↔ females
    parts = []
    for piece in re.split(r"(\s+|-|/)", normalized):
        if not piece:
            continue
        if piece.isspace():
            parts.append(r"\s*")
        elif piece == "-":
            parts.append(r"[-–—]")
        elif piece == "/":
            parts.append(r"\s*/\s*")
        else:
            parts.append(re.escape(piece))
    return "".join(parts)


def _mentions(text: str, names: list[str]) -> list[tuple[int, int, str]]:
    """文中出现的名称 (起, 止, 名称)，长名称优先，互不重叠。"""
    found: list[tuple[int, int, str]] = []
    for name in names:
        pattern = _name_pattern(name)
        if not pattern:
            continue
        for m in re.finditer(rf"(?<![A-Za-z0-9]){pattern}(?![A-Za-z0-9])", text, re.I):
            if all(m.end() <= a or m.start() >= b for a, b, _ in found):
                found.append((m.start(), m.end(), name))
    return sorted(found)


def _subject_is_other(text: str, position: int, methods: list[str], proposed=()) -> bool:
    """“ViT在BloodCell上最优”说的是对比方法，不能拿来核对本文方法。"""
    spans = _mentions(text, methods) + _ours_spans(text, proposed)
    spans.sort()
    before = [span for span in spans if span[1] <= position]
    return bool(before) and before[-1][2] != "ours"


def _is_denominator_span(text: str, span: tuple[int, int, str]) -> bool:
    """“57.2% of the total effect” 里的 “total effect” 是分母说法，不是该数值对应的方法行。"""
    a, _, name = span
    label = name.strip().lower()
    return (label.startswith(("total", "overall", "net"))
            and bool(DENOMINATOR_BEFORE_RE.search(text[max(0, a - 16):a])))


def _claims(text: str, columns: list[str], methods: list[str], proposed=()):
    """找出句子中可以与表格比较的结果数值：[(数值的匹配, 方法, 列名)]，方法为 "ours" 或对比方法的行名。

    数值是百分数，或至少两位小数的数（“检测概率为0.9870”）。
    """
    col_spans = _mentions(text, columns)
    method_spans = [span for span in _mentions(text, methods) + _ours_spans(text, proposed)
                    if not _is_denominator_span(text, span)]
    method_spans.sort()
    taken = [(a, b) for a, b, _ in col_spans + method_spans]

    def outside(m) -> bool:          # 列名、方法名里的数字（CIFAR-10、ResNet-50）不算数值
        return all(m.end() <= a or m.start() >= b for a, b in taken)

    numbers = [m for m in NUMBER_RE.finditer(text) if outside(m)]
    percents = [m for m in PERCENT_RE.finditer(text) if outside(m)]
    decimals = [m for m in DECIMAL_RE.finditer(text) if outside(m)]
    clauses = _clauses(text)
    cjk = bool(re.search(r"[\u4e00-\u9fff]", text))
    out = []
    values = sorted(percents + decimals, key=lambda x: x.start())
    for m in values:
        around = text[max(0, m.start() - 12):m.end() + 12]
        if re.search(r"doi\.org|https?://|10\.\d{4,}/|journal\.", around, re.I):
            continue                  # DOI/URL 里的 “10.1371” 不是实验结果
        if _is_delta(text, m) or _is_statistic(text, m):
            continue
        raw = m.group(1)
        if not m.group(0).rstrip().endswith("%"):
            raw = _signed_decimal(text, m)
        method = _method_for(m, method_spans, clauses, text)
        if method is None:
            continue
        column = _column_for(m, text, col_spans, numbers, values, clauses, cjk)
        before = text[max(0, m.start() - 48):m.start()]
        metric = DIAGNOSTIC_METRIC_RE.search(before)
        if metric and (column is None or metric.group(0).lower() not in column.lower()):
            continue
        out.append((m, method, column, raw))
    return out


def _signed_decimal(text: str, m) -> str:
    """小数前的负号（-、−、–、—）要保留：回归系数、相关系数的正负号本身是结果的一部分。

    “0.05-0.10” 里的短横线是区间，不是第二个数的负号。
    """
    i = m.start() - 1
    while i >= 0 and text[i].isspace():
        i -= 1
    if i < 0 or text[i] not in "-−–—":
        return m.group(1)
    j = i - 1
    while j >= 0 and text[j].isspace():
        j -= 1
    if j >= 0 and re.match(r"[\d.]", text[j]):
        return m.group(1)
    return "-" + m.group(1)


# 统计检验量/统计量写法：χ²=241.00、χ²值为151.033、t = 3.21、P<0.01、OR = 1.5、κ = 0.05 等不是实验结果表中的数值
STATISTIC_BEFORE_RE = re.compile(
    r"(?:χ\s*[²2]|卡方|chi(?:-|\s*)?squared?|κ|kappa)\s*(?:值|统计量)?\s*(?:[=＝<>≤≥]|为|小于|大于)\s*$"
    r"|\b(?:t|F|Z|r|OR|HR|RR|SE)\s*(?:值)?\s*[=＝]\s*[-−–—]?\s*$"
    r"|\b[pP](?:[-\s]?values?)?\s*(?:值)?\s*(?:[=＝<>≤≥]|小于|大于|为|of|是|:|：)\s*$"
)


def _is_statistic(text: str, m) -> bool:
    """统计学写法里的数，不是实验结果：“95% confidence”“95% CI”“p < 0.05”“χ²=241.00”。"""
    after, before = text[m.end():m.end() + 32], text[max(0, m.start() - 48):m.start()]
    return bool(re.match(r"\s*(?:confidence|CI\b|credible|limits?\s+of\s+agreement|LoA\b|置信|可信)", after, re.I)
                or re.match(r"\s*(?:significance\s+)?level\b|^\s*significance\b", after, re.I)
                or re.search(r"\b(?:p|P)(?:[-\s]?values?)?\s*(?:[<>=≤≥]|of)\s*$", before)
                or re.search(r"(?:power\s+of\s+the\s+study|统计效能|检验效能|样本量.*?95%)", before, re.I)
                or STATISTIC_BEFORE_RE.search(before))


def _clauses(text: str) -> list[tuple[int, int]]:
    bounds, start = [], 0
    for m in CLAUSE_SPLIT_RE.finditer(text):
        bounds.append((start, m.start()))
        start = m.end()
    bounds.append((start, len(text)))
    return bounds


def _clause_index(pos: int, clauses: list[tuple[int, int]]) -> int:
    return next((i for i, (a, b) in enumerate(clauses) if a <= pos <= b), len(clauses) - 1)


def _is_delta(text: str, m) -> bool:
    before = text[max(0, m.start() - 16):m.start()]
    long_before = text[max(0, m.start() - 160):m.start()]
    if (DELTA_BEFORE_RE.search(before) or DELTA_AFTER_RE.match(text[m.end():m.end() + 12])
            or SIGN_BEFORE_RE.search(before) or RANGE_BEFORE_RE.search(before)
            or RANGE_AFTER_RE.match(text[m.end():m.end() + 12])
            or CHANGE_FROM_BASELINE_RE.search(long_before)
            or INCREMENT_BEFORE_RE.search(before)):
        return True
    # “4.5% and 7.0% respective average accuracy improvement over …”：
    # 同一分句剩下的部分（不含逗号/分号/句号）含 improvement/gain 且有 over/compared 等对比词
    clause_tail = re.split(r"[,;，；。!?！？]|\.(?:\s|$)", text[m.end():], maxsplit=1)[0]
    return bool(IMPROVEMENT_AFTER_RE.search(clause_tail) and COMPARISON_AFTER_RE.search(clause_tail))


COMPARISON_BEFORE_METHOD_RE = re.compile(
    r"(?:compared\s+(?:with|to)|versus|\bvs\.?|\bthan|relative\s+to|against|"
    r"与|相较于|相比(?:于)?|对比)[^.;，。；]{0,24}$", re.I)
LABEL_PREPOSITION_RE = re.compile(r"\b(?:in|for|among|of)\s+$", re.I)


def _method_for(m, method_spans, clauses, text: str = "") -> str | None:
    """数值对应的方法名。

    优先看同一分句：数值前最近的方法；若前面那个方法其实紧跟在另一个数值后面
    （“177 (75.6%) were male and 57 (24.4%) female”里的 male 属于前一个数），
    而同一分句数值后面还有方法名，则取后面的（female）。
    同一分句没有方法时，再退回前面分句最近的方法。
    “compared with B” 里 B 只修饰后面的数值，不能拿来归属前面的数值；
    “X% in B” 则明确由 B 修饰 X%。
    """
    a, b = clauses[_clause_index(m.start(), clauses)]
    before_in = [span for span in method_spans if a <= span[0] and span[1] <= m.start()]
    after_in = [span for span in method_spans if m.end() <= span[0] <= b
                and not COMPARISON_BEFORE_METHOD_RE.search(text[max(0, span[0] - 40):span[0]])]
    if after_in and LABEL_PREPOSITION_RE.search(text[max(0, after_in[0][0] - 16):after_in[0][0]]):
        return after_in[0][2]
    if before_in:
        if after_in and re.search(r"\d", text[before_in[-1][1]:m.start()]):
            return after_in[0][2]
        return before_in[-1][2]
    if after_in:
        return after_in[0][2]
    before = [name for _, e, name in method_spans if e <= m.start()]
    return before[-1] if before else None


def _column_for(m, text, col_spans, numbers, percents, clauses, cjk) -> str | None:
    ci = _clause_index(m.start(), clauses)
    a, b = clauses[ci]
    in_clause = [(s, e, name) for s, e, name in col_spans if a <= s and e <= b]

    # “在 A 和 B 上分别为 x% 和 y%” / “x% and y% on A and B, respectively”：按顺序配对
    tail = text[a:clauses[ci + 1][1]] if ci + 1 < len(clauses) else text[a:b]
    if RESPECTIVELY_RE.search(tail):
        clause_percents = [p for p in percents if a <= p.start() <= b and not _is_delta(text, p)]
        if len(in_clause) == len(clause_percents) >= 2:
            return in_clause[[p.start() for p in clause_percents].index(m.start())][2]

    prev_num = max((n.end() for n in numbers if a <= n.end() <= m.start()), default=a)
    next_num = min((n.start() for n in numbers if m.end() <= n.start() <= b), default=b)
    before = [(s, e, name) for s, e, name in in_clause if prev_num <= s and e <= m.start()]
    after = [(s, e, name) for s, e, name in in_clause if m.end() <= s and e <= next_num]
    if cjk:
        chosen = before[-1:] or after[:1]
    elif before and after:
        # 同一分句里数值前后都出现了列名（如 “30-day: 58.6%; 45-day: 63.8%”），取距离更近的一个
        b, a = before[-1], after[0]
        chosen = [b] if (m.start() - b[1]) <= (a[0] - m.end()) else [a]
    else:
        chosen = after[:1] or before[-1:]
    if chosen:
        return chosen[0][2]

    # 分句里没有列名：往前找不含数值的分句（“在 CellBench 数据集上，本文方法的准确率达到 85.3%”）
    for j in range(ci - 1, -1, -1):
        pa, pb = clauses[j]
        if any(pa <= n.start() < pb for n in numbers):
            break
        names = [name for s, e, name in col_spans if pa <= s and e <= pb]
        if names:
            return names[-1]
    return None


def _column_key(name: str) -> str:
    """列名的归一化形式：去掉括号里的单位/说明，统一空白、大小写和短横线。"""
    text = re.sub(r"\s*[（(][^）)]*[）)]", "", name or "")
    text = text.replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", text).strip().lower()


def _claim_columns(tables, columns: list[str]) -> tuple[list[str], dict[str, str]]:
    """正文里可能用来指代表格列的别名：去掉单位的表头、以及 “MACE at 30 Days” 的 “30-day” 写法。"""
    alias_map: dict[str, str] = {}
    keys: dict[str, str] = {}

    def add(alias: str, display: str) -> None:
        alias = " ".join(alias.split())
        low = alias.lower()
        if len(alias) < 2 or any(low == c.lower() for c in columns):
            return
        key = _column_key(display)
        if keys.get(low) == "__conflict__":
            return
        if low in alias_map and keys[low] != key:
            alias_map.pop(low, None)
            keys[low] = "__conflict__"
            return
        alias_map[low] = display
        keys[low] = key

    for table in tables:
        if not table.rows:
            continue
        for name in table.rows[0][1:]:
            display = name.strip()
            if not display or re.fullmatch(r"[\d.,%±<>≤≥\s\-–]+", display):
                continue
            core = re.sub(r"\s*[（(][^）)]*[）)]", "", display).strip()
            if core and core.lower() != display.lower():
                # 单词别名只给准确率、误差这类指标名（“Accuracy (%)” → “Accuracy”）；
                # “Patients (n, %)”“MACE (n=82)” 去掉括号后成了常见词，会在正文里乱抢列对应。
                metric_word = bool(METRIC_TERM_RE.search(core))
                if (len(core.split()) >= 2 or metric_word or COEFFICIENT_HEADER_RE.search(core)) \
                        and not re.search(r"[<>≤≥]", core):
                    add(core, display)
            m = re.match(r"(.+?)\s+at\s+(\d+)\s*(days?|months?|years?)$", core, re.I)
            if m:
                unit = m.group(3).lower()
                if unit.endswith("s"):
                    unit = unit[:-1]
                add(f"{m.group(2)}-{unit}", display)
    if any(table.rows and any(COEFFICIENT_HEADER_RE.search(re.sub(r"\s*[（(][^）)]*[）)]", "", h))
                                 for h in table.rows[0][1:])
           for table in tables):
        existing = {c.lower() for c in columns}
        for alias in ("β", "beta", "coefficient", "coef", "系数"):
            if alias not in existing:
                alias_map.setdefault(alias, alias)
    claim_columns = list(columns) + sorted(alias_map, key=len, reverse=True)
    return claim_columns, alias_map


def _is_coefficient_column(name: str) -> bool:
    core = re.sub(r"\s*[（(][^）)]*[）)]", "", name or "").strip()
    return bool(COEFFICIENT_HEADER_RE.search(core))


def _cell_claim_value(cell: str, percent: bool, header: str = "") -> str | None:
    """从表格单元格取可与正文比较的数值：纯数字、“47 (27.98%)”的比例、“1.39 (0.18)”的系数。"""
    text = cell.strip()

    def signed(raw: str) -> str:
        value = raw.replace("−", "-")
        if value.startswith(("–", "—")):
            value = "-" + value[1:]
        return value

    if re.fullmatch(r"[-−–—]?\d+(?:\.\d+)?", text):
        return signed(text)
    if percent:
        m = re.search(r"(?<![\d.])(\d+(?:\.\d+)?)\s*%", text)
        if m:
            return m.group(1)
        # “n (%)”表里的单元格常只写 “47 (27.98)”（百分号在表头里）
        m = re.match(r"^\s*\d[\d,]*\s*[（(]\s*(\d+(?:\.\d+)?)\s*[)）]", text)
        if m:
            return m.group(1)
        # “Prevalence, % (95% UI)”这类列，单元格是 “0.31 (0.19–0.45)”，取括号前的估计值
        if header and _is_percent_header(header):
            m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(?:[（(]|$)", text)
            if m:
                return m.group(1)
        return None
    # 系数/均值常写成 “1.39(0.18)” 或 “1.39 (0.18)”（括号里是标准误/标准差）
    m = re.match(r"^([-−–—]?\d+(?:\.\d+)?)\s*[（(]\s*[-−–—]?\d", text)
    if m:
        return signed(m.group(1))
    return None


SUBGROUP_HEADER_RE = re.compile(
    r"\b(?:gender|sex|group|cohort|subgroup|category|arm)\b|性别|组别|分组", re.I)


def _method_rows(table, method: str, proposed=()) -> list[int]:
    """方法名对应的所有行；首列留空的分组续行（如 Environment 下的 Male/Female）归入上一行名。"""
    if method == "ours":
        ours = _ours_row(table, proposed)
        return [ours] if ours is not None else []
    rows = []
    current = ""
    for r in range(1, len(table.rows)):
        if not table.rows[r]:
            continue
        label = table.rows[r][0].strip()
        if label:
            current = _row_label(label).lower()
        if current == method.lower():
            rows.append(r)
    return rows


def _filter_by_subgroup(table, rows: list[int], context_before: str) -> list[int]:
    """正文写了性别/组别等限定词时，只保留表格对应分组列匹配的行。

    例：“female students … (Mean = 3.4515)”应比对 Gender=Female 行，而不是同组第一条
    Environment/Male 行；找不到对应分组时返回空列表，宁可跳过也不跨组比较。
    """
    if not context_before or not table.rows:
        return rows
    header = table.rows[0]
    ctx = context_before.lower()
    best = None       # (出现位置, 列号, 单元格小写)
    for col in range(1, len(header)):
        if not SUBGROUP_HEADER_RE.search(header[col] or ""):
            continue
        for r in range(1, len(table.rows)):
            if col >= len(table.rows[r]):
                continue
            cell = table.rows[r][col].strip()
            if not cell:
                continue
            if re.search(r"[\u4e00-\u9fff]", cell):
                matches = [m.start() for m in re.finditer(re.escape(cell.lower()), ctx)]
            else:
                matches = [m.start() for m in re.finditer(
                    rf"(?<![a-z]){re.escape(cell.lower())}(?![a-z])", ctx, re.I)]
            if matches and (best is None or matches[-1] > best[0]):
                best = (matches[-1], col, cell.lower())
    if best is None:
        return rows
    _, col, wanted = best
    kept = [r for r in rows
            if col < len(table.rows[r]) and table.rows[r][col].strip().lower() == wanted]
    return kept


STAT_COLUMN_RE = re.compile(
    r"^\s*(?:p\s*[- ]?values?|correlation\s+coefficient|pearson|spearman|odds\s+ratio|hazard\s+ratio|"
    r"relative\s+risk|95\s*%\s*ci|confidence\s+interval)\b", re.I)


def _matching_cells(tables, method: str, column: str, proposed=(), percent: bool = False,
                    context_before: str = ""):
    """方法所在行与列名对应的单元格；method 为 "ours" 时取本文方法行。

    同一行名在表里出现多次（分组表、合并单元格）时保留所有候选，调用方发现不唯一就不会比较。
    """
    matches = []
    target = _column_key(column)
    for table in tables:
        if not table.rows:
            continue
        headers = [h or "" for h in table.rows[0]]
        # 交互/调节效应表只放交互项和模型统计量，不能拿正文里的主效应 β/R² 来比
        if any(INTERACTION_HEADER_RE.search(h) for h in headers[1:]) and not any(
                _is_coefficient_column(h) and not INTERACTION_HEADER_RE.search(h) for h in headers[1:]):
            continue
        rows = _method_rows(table, method, proposed)
        if not rows:
            continue
        rows = _filter_by_subgroup(table, rows, context_before)
        if not rows:
            continue
        for col, name in enumerate(table.rows[0]):
            if col == 0:
                continue
            if TIME_INDEX_HEADER_RE.match((name or "").strip()):
                continue
            if STAT_COLUMN_RE.match((name or "").strip()):
                continue  # 相关系数 / P 值 / OR / CI 列不能与百分比或普通小数混比
            if _column_key(name) != target and not (
                    target in COEFFICIENT_WORDS and _is_coefficient_column(name)):
                continue
            for row in rows:
                cell = table.rows[row][col] if col < len(table.rows[row]) else ""
                # 相关矩阵对角线（行名和列名相同且值为 1.000）不是两个变量之间的结果
                row_label = table.rows[row][0].strip() if table.rows[row] else ""
                if row_label and _column_key(row_label) == _column_key(name) and re.fullmatch(
                        r"[-−–—]?(?:1|1\.0+|1\.0*1)", cell.strip()):
                    continue
                # 正文写的是百分比，而表头/单元格是人数这类整数（如 “男性 1750”）：不是同一类量，不比较
                if percent and re.fullmatch(r"[-−–—]?\d+", cell.strip()) \
                        and not _is_percent_header(name or ""):
                    continue
                value = _cell_claim_value(cell, percent, name or "")
                if value is not None:
                    matches.append((table, row, col, cell.strip(), value))
    return matches


HEADER_STOPWORDS = {
    "total", "mean", "median", "average", "rate", "rates", "per", "age", "ages", "year", "years",
    "and", "the", "for", "with", "from", "value", "values", "score", "scores", "index", "ratio",
    "percent", "percentage", "proportion", "frequency", "number", "count", "counts", "cases", "case",
    "sum", "time", "follow", "followup", "group", "groups", "level", "levels", "baseline", "change",
    "study", "model", "data", "results", "result", "outcome", "outcomes", "variable", "variables",
    "factor", "factors", "test", "tests", "category", "categories", "subgroup", "within", "between",
    "over", "all", "any", "non", "more", "than", "less", "other", "others", "ci", "ui", "sd", "se",
    "min", "max", "range", "iqi", "iqr", "pct", "n", "no", "of", "in", "on", "to", "by", "is", "are",
}


def _implicit_matching_cells(tables, method: str, percent: bool, proposed=(), context_before: str = "",
                             sentence_text: str = ""):
    """正文没点名表格列名时的保守推断：只处理明确写 Frequency/Percentage 的比例列，且只对该方法唯一命中。"""
    if not percent:
        return []
    all_matches = []
    for table in tables:
        if not table.rows:
            continue
        headers = [h or "" for h in table.rows[0]]
        if any(INTERACTION_HEADER_RE.search(h) for h in headers[1:]) and not any(
                _is_coefficient_column(h) and not INTERACTION_HEADER_RE.search(h) for h in headers[1:]):
            continue
        rows = _method_rows(table, method, proposed)
        if not rows:
            continue
        rows = _filter_by_subgroup(table, rows, context_before)
        if not rows or len(rows) != 1:
            continue
        for col, name in enumerate(table.rows[0]):
            if col == 0:
                continue
            core = CI_NOTE_RE.sub("", name or "")
            if not re.search(r"[A-Za-z\u4e00-\u9fff]", core) \
                    or not _is_percent_header(core) or not GENERIC_PERCENT_HEADER_RE.search(core):
                continue
            # 表头如果带具体的限定词（如 “Percentage of smokers”），正文得说到对应词
            tokens = {w for w in re.findall(r"[a-z]{3,}|[\u4e00-\u9fff]{2,}", core.lower())
                      if w not in HEADER_STOPWORDS and w not in ("frequency", "percentage", "percent")}
            if tokens and sentence_text and not (tokens & set(
                    re.findall(r"[a-z]{3,}|[\u4e00-\u9fff]{2,}", sentence_text.lower()))):
                continue
            for row in rows:
                cell = table.rows[row][col] if col < len(table.rows[row]) else ""
                value = _cell_claim_value(cell, True, name or "")
                if value is not None:
                    all_matches.append((table, row, col, cell.strip(), value))
    return all_matches


def _columns_in_text(table, text: str) -> bool:
    if not table.rows:
        return False
    return any(name.strip() and re.search(rf"(?<![A-Za-z0-9]){re.escape(name.strip())}(?![A-Za-z0-9])",
                                          text, re.I)
               for name in table.rows[0][1:])


def _cell_number(table, row: int, col: int) -> Decimal | None:
    if row >= len(table.rows) or col >= len(table.rows[row]):
        return None
    text = table.rows[row][col].strip()
    # “08630” 这类以 0 开头的多位整数是漏写小数点的排印错误（numeric_accuracy 会单独报告），
    # 不能当成 8630 参与比较，否则会派生出 “某方法高于本文方法” 的误报
    if not re.fullmatch(r"\d+(?:\.\d+)?", text) or re.fullmatch(r"0\d+", text):
        return None
    return to_decimal(text)


def _where(sentence) -> str:
    section = (sentence.section or "").lower()
    if sentence.kind == "abstract":
        return "摘要"
    if "conclusion" in section or any(word in sentence.section for word in ("结论", "总结", "结束语")):
        return "结论"
    return "正文"
