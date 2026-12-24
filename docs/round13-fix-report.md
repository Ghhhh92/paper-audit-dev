# 第 13 轮误报修复与复验记录

修复目标对应 `docs/round12-evaluation-report.md` 中的高置信误报与解析缺陷；所有评测均显式关闭大模型复核（`PA_LLM_REVIEW=0`）。

## 修复内容

### 解析器（`PARSER_VERSION = "41"`）

- 图注/表注前缀支持装饰符号与校样行号，如 `◂Fig. 1 …`、`324 Figure 4. …`。
- 图注续行容忍 PyMuPDF 行框紧密重叠（同一块/新块续行），修复图注在多行处被截断、子图标签丢失的问题。
- 双栏长图注续行按“同页、同排高度、不同栏”几何关系接回真正所属的图注组，避免接到下一张图注或相邻图注。
- 子图标签补充大写句首写法（`C. …`/`D. …`）、丢左括号且后接数字的标签（`C) 8305C`）、`and`/`&` 分组与无括号区间。
- 参考文献标题补充西语、葡语、法语、德语、希腊语、芬兰语、俄语、中文繁体等写法；作者拆分优先按分号切分，修复 MDPI `Kaim, U.; Labus, K.` 作者人数翻倍。
- 加密或 0 页 PDF 不再静默返回空结果，改为抛出明确 `RuntimeError`，在评测汇总中计入 `error`。

### 核查规则

- `numeric_accuracy`：合计识别支持千分位；忽略合成词/文章号（如 `e0348496`）；百分比允许向零截断到原文小数位；表格越界检查跳过空首列的分组/表头续行。
- `numbering`：单数 `Table 14-25` 不再展开为 11 个表号；子图缺失提示按实际标签生成；跳过 `Fig. 8(c) in ref. 23` 这类被引文献图表和与图内坐标数字粘连的残句。
- `result_consistency`：统计量识别补充 `κ/kappa`、`p-value`、Unicode 负号、`95% limits of agreement`/`LoA`；差值识别补充区间写法和基线变化表述；跳过交互效应表、时间索引列、相关矩阵对角线。
- `citation_metadata`：补充团体作者识别（EFSA/COPE/委员会等）；原文 raw 完整题名可覆盖解析副标题截断；网页/在线指南文献跳过来源、年份、页码比对；团体第一作者和机构作者不报第一作者/作者人数差异。

> 说明：本轮根因多处位于 `paper_audit/parser/`，按用户本轮“修吧”授权修改了 parser，并多次递增 `PARSER_VERSION` 使旧缓存失效；这与之前项目规则中“不要修改 parser”的约定不同，后续维护时需知悉。

## 复验结果（不开启大模型复核）

| 数据集 | 指标 | 修复前 | 修复后 |
| --- | --- | ---: | ---: |
| 针对性 `numbering` 20 篇 | 全部 findings | 213 | 208 |
|  | confirmed + suspected | 14 | 9 |
| 针对性 `numeric_accuracy` 20 篇 | 全部 findings | 307 | 240 |
|  | confirmed + suspected | 64 | 1 |
| 针对性 `result_consistency` 20 篇 | 全部 findings | 186 | 164 |
|  | confirmed + suspected | 27 | 5 |
|  | `text_table_mismatch` | 12 | 0 |
| 针对性 `citation_metadata` 在线 20 篇 | 全部 findings | 914 | 747 |
|  | suspected `metadata_mismatch` | 123 | 34 |
|  | advisory `metadata_mismatch` | 135 | 87 |
|  | confirmed + suspected 总数 | 247 | 160 |
| 泛化集原始 100 篇离线 | confirmed + suspected | 20 | 7 |

其他验证：

- 全量 pytest：`456 passed, 2 warnings`（修复后 parser v41 最终版本；本轮新增回归测试文件共 `22 passed`）。
- 0 页 PDF `desktop-16_体育学_校园足球.pdf` 在泛化集评测 summary 中已由空 `error` 变为明确 `RuntimeError: PDF 没有可读取的页面（页数为 0）`。
- 泛化集 191 篇重跑结果位于 `corpus/r12-broad/report-offline-r13/`（其中包含新增 91 篇）；原始 100 篇对比使用相同文件名过滤。
- 针对性复验报告目录：`corpus/r12-targeted/report-numbering-offline-r13/`、`report-numeric_accuracy-offline-r13/`、`report-result_consistency-offline-r13/`、`report-citation_metadata-online-r13/`。

## 仍未消除但暂不继续硬压的现象

- `numeric_accuracy` 剩余 1 条坏发现：`10-1371-journal-pone-0348496.pdf` 正文提到“Table 3”，但 PDF 中只解析出表 1、表 2；从原文看更像论文自身笔误/缺失，不宜用规则强行吞掉。
- `numbering` 剩余 9 条 confirmed/suspected，集中在 `10-1002-alz-71061.pdf` 的表格编号（表 1/2/3/5）、`10-1007-s11695-023-06554-x.pdf` 的图 17/文献 [10]、`10-1186-s12995-026-00515-7.pdf` 的占比舍入、`10-3390-cells13121068.pdf` 的图 4 子图 e；其中部分需人工确认是论文问题还是解析边界。
- `result_consistency` 剩余 5 条坏发现：MDPI 论文正文提到图 3–5 但文中只有图 1–2（3 条）、一条公式 (28) 与一条合计不符；本轮未再改动。
- `citation_metadata` 的 `doi_mismatch` 仍较多（约 123 条，含 2 条 confirmed），主要集中在 `10-7759-cureus-58443.pdf` 等 Cureus 文献，独立于本轮作者/题名/网页文献修复，后续需单独核验数据源匹配策略。
- 泛化集原始 100 篇剩余 7 条坏发现：4 条 `text_table_mismatch`、2 条 `table_number_missing`、1 条 `ratio_mismatch`，待逐条判断真伪。