# 第 22 轮评测报告：金标口径复核扩容到 100 篇、article_status 证据分级与 OCR 豁免、补充材料图号与 Vancouver 作者/页码修复

> 日期：2026-12-21
> 基线：`e7e7abf`（第 21 轮完成，541 passed）
> 本轮核心：复核 60 篇人工金标在当前 PDF 中是否仍保留错误并修订 `scope_applicable`、扩充到 100 篇；`article_status` 增加匹配依据/身份置信度与分段耗时，DOI+题名强匹配豁免扫描件 OCR 降级；修复补充材料（ESI）主文图号误报、Vancouver `年: 卷; 页码` 解析、逗号拆开的温哥华作者与损坏作者区人数误报
> 评测环境：`PA_LLM_REVIEW=0`（全程未开启大模型复核）、`PARSER_VERSION=70`、解析缓存按版本重建；`data/sources.sqlite` 外部查询缓存沿用已有数据
> Python：`D:\python\python.exe`；分支：`fix/round11-cqvip-web-search`

## 1. 结论摘要

1. **验证通过**：全量 `pytest` **546 passed**（74.39s，较第 21 轮 +5 条回归）；离线 7 集合共 1000 篇 `errors=0`，墙钟 **1776.0s**；在线 `citation_metadata` 100 篇 + `reference_existence/article_status` 100 篇 `errors=0`，墙钟 **1629.4s**。
2. **article_status 证据分级生效，27 条 suspected 收敛为 1 条**：100 篇真实撤稿论文保持 **100/100 命中**，其中 **99 confirmed + 1 suspected**（第 21 轮 73 + 27）。第 21 轮 27 条 suspected 中，26 条是 Crossref DOI+题名强匹配但被扫描页 OCR 整篇降级；本轮新增 `match_basis/identity_confidence/ocr_downgrade_exempt` 后，72 条外部强匹配（48 `doi_text_title` + 24 `doi_filename_title`）全部保留 confirmed，仅剩 `10-3390-nano11112952.pdf`（PDF 首页 `RETRACTED:` OCR 标记）为 suspected，证据等级与实际依赖保持一致。
3. **article_status 耗时可拆分**：72 篇触发外部查询的论文，Crossref 阶段合计 3.51s（平均 0.05s/篇、最长 0.54s），Europe PMC 等补查阶段合计 0.37s（平均 0.01s/篇、最长 0.20s）。**注意**：本轮沿用 `data/sources.sqlite` 持久缓存，该数字是缓存辅助下的耗时，不能当作首次冷网络耗时；但可确认 Europe PMC 补查不是耗时主体。
4. **离线残余 confirmed 修复**：`10-1039-c7cs00566k.pdf`（Chemical Society Reviews 的 Electronic Supplementary Material/ESI）6 条 `figure_number_missing` 确认误报清零，泛化 general numbering 从 **14 confirmed → 8 confirmed**（涉及篇数 8 → 7），其余集合计数不变。`10-1186-s12944-019-1078-4.pdf` 的 ref 15/17/19 三条 suspected 全部消失（5 条 finding → 仅 2 条 advisory）。
5. **citation_metadata 继续小幅收敛**：总引文 6455、verified **5528（85.64%）**、suspected **118 → 114**、advisory 224 持平、带 suspected 论文 **48 → 47**；作者人数 72 → 69、页码 17 → 16，其余类别持平。仍剩 114 条 suspected，其中作者人数 69 + 第一作者 20 = 89 条（78.1%）还是主要噪声源。
6. **reference_existence 稳定微升**：verified **5365 → 5366（85.27%）**、to_verify **790 → 789**（not_found 438 → 437），not_assessable 172、DOI 错配 27（2 confirmed + 25 suspected）、被引退稿 advisory 72、source_error 0 均持平。
7. **100 篇人工金标口径修正并扩容**：核对当前 PDF 后，原 60 篇中 8 篇适用条目因“出版社已更新 PDF / 单点旧值无跨章节冲突”从 `scope_applicable` 移出；扩充 40 篇至 **100 篇**（5 集各 20）。结果：**scope 适用 29 篇，适用内 flagged 29/29（100%），confirmed 22/29（75.86%）**；其中 `reference_existence` 20/20 confirmed，`numeric_accuracy` 1/1 confirmed，`result_consistency` 1/1 confirmed，`citation_metadata` 7/7 flagged（均为 suspected、confirmed 0）。范围外仍有 6 条 flagged，不计入召回。
8. **仍需继续修**：`citation_metadata` 剩余 114 条 suspected 的作者人数/第一作者误报；`result_consistency` 可定位正例仍太少；离线泛化 numbering 还剩 8 条 confirmed 未逐篇人工确认；`reference_existence` 172 条 not_assessable 未动；`article_status` 缺正常论文负样本与首次冷网络耗时。

## 2. 本轮修改清单

| 编号 | 修改 | 关键文件 |
|---|---|---|
| ① | 对 60 篇人工金标逐篇回看当前下载 PDF，修订 `scope_applicable` 与新增 `error_in_current_pdf`（true/false/null）；把出版社已更正版本（RES-01/02/05/12、CIT-01/02/08）标为 scope 外并写明原因；新增 40 篇（含 2 条当前 PDF 人工确认正例、4 条当前 PDF 仍保留错误条目的引文正例）；ID 改为 `FIG/NUM/RES/CIT/REF-01..20` 避免 numbering 与 numeric 均用 `NUM` 的冲突 | `corpus/r22-eval/build_gold_r22.py`、`gold_labels.json`、`gold_eval.py`（评测产物不入库） |
| ② | `article_status`：`_collect_records`/`_collect_extra_records` 保留匹配依据 `_pa_match_basis`；新增 `_match_identity` 输出 `match_basis/identity_confidence/ocr_downgrade_exempt`；finding 与 `CheckOutcome.details` 写入 `timings`（Crossref 阶段 / 额外来源阶段分开计时） | `paper_audit/checks/article_status.py` |
| ② | 扫描件 OCR 降级豁免：`quality.downgrade_low_confidence` 与 `review.py` 的整篇扫描件降级都跳过 `details.ocr_downgrade_exempt=True` 的 finding；`pdf_marker` 等依赖 OCR 文本的结论仍按原规则降级 | `paper_audit/quality.py`、`paper_audit/review.py` |
| ③ | 补充材料识别：`numbering` 检测首页/前两页 `Electronic Supplementary Material / ESI / Supporting Information` 标记，对非 `S` 编号的主文图/表提及跳过缺失判断，并跳过补充材料的“未提及”统计 | `paper_audit/checks/numbering.py` |
| ③ | 参考文献解析：新增 `年: 卷; 页码` Vancouver 正则（`AJR Am J Roentgenol 2013: 200;518–530`），`_clean_venue` 清掉残留的年卷页；`split_authors` 合并被逗号拆开的“姓, 单字母缩写”（`Thompson, A` → `Thompson A`）；`citation_metadata._compare_authors` 增加作者区损坏字符守卫（弯引号/替换符）跳过人数比对 | `paper_audit/parser/references.py`、`paper_audit/checks/citation_metadata.py` |
| 版本/测试 | `PARSER_VERSION` 69 → **70**；新增 5 条第 22 轮回归测试 | `paper_audit/parser/__init__.py`、`tests/test_round22_fixes.py` |

## 3. 离线评测结果（7 集合，1000 篇，PARSER_VERSION=70）

运行方式：`corpus/r22-eval/run_offline_all.py`，`PA_LLM_REVIEW=0`，7 集合分片并行；解析缓存为 v70 冷缓存，与在线评测并发运行；墙钟 **1776.0s（29.6 分钟）**，各集合 `errors=0`。各集合耗时求和从 r21 的 31170.8s 降到 18412.2s（最长单篇 436.2s → 226.9s）；运行条件/机器负载不同，耗时只作记录，不与上轮直接对比结论。

### 3.1 与第 21 轮对比（confirmed / suspected，括号为涉及篇数）

| 集合 | 核查项 | 第21轮（v69） | 第22轮（v70） | 变化 |
|---|---|---:|---:|---|
| broad/general (400) | numbering | 14 / 86（8 / 38） | **8 / 86（7 / 38）** | confirmed −6（ESI 误报清零） |
| | numeric_accuracy | 3 / 3（2 / 3） | 3 / 3（2 / 3） | 持平 |
| | result_consistency | 0 / 23（0 / 8） | 0 / 23（0 / 8） | 持平 |
| | article_status | 400 NA | 400 NA | 持平 |
| broad/known_issue (100) | numbering | 0 / 8（0 / 8） | 0 / 8（0 / 8） | 持平 |
| | result_consistency | 0 / 1（0 / 1） | 0 / 1（0 / 1） | 持平 |
| | article_status | 46 confirmed（46 篇） | 46 confirmed（46 篇） | 持平 |
| targeted/numbering (100) | numbering | 0 / 5（0 / 3） | 0 / 5（0 / 3） | 持平 |
| | numeric_accuracy | 5 / 3（1 / 3） | 5 / 3（1 / 3） | 持平 |
| | result_consistency | 0 / 7（0 / 4） | 0 / 7（0 / 4） | 持平 |
| targeted/numeric_accuracy (100) | numeric_accuracy | 1 / 2（1 / 2） | 1 / 2（1 / 2） | 持平 |
| | numbering | 0 / 12（0 / 7） | 0 / 12（0 / 7） | 持平 |
| | result_consistency | 0 / 16（0 / 6） | 0 / 16（0 / 6） | 持平 |
| targeted/result_consistency (100) | result_consistency | 1 / 5（1 / 2） | 1 / 5（1 / 2） | 持平 |
| | numeric_accuracy | 13 / 2（3 / 2） | 13 / 2（3 / 2） | 持平 |
| | numbering | 0 / 8（0 / 7） | 0 / 8（0 / 7） | 持平 |
| targeted/citation_metadata (100) | numeric_accuracy | 1 / 1（1 / 1） | 1 / 1（1 / 1） | 持平 |
| | numbering | 0 / 2（0 / 2） | 0 / 2（0 / 2） | 持平 |
| | result_consistency | 4 / 1（1 / 1） | 4 / 1（1 / 1） | 持平 |
| targeted/reference_existence (100) | numbering | 9 / 19（1 / 11） | 9 / 19（1 / 11） | 持平 |
| | numeric_accuracy | 6 / 3（1 / 3） | 6 / 3（1 / 3） | 持平 |
| | result_consistency | 0 / 22（0 / 4） | 0 / 22（0 / 4） | 持平 |
| | article_status | 27 confirmed + 1 suspected | 27 confirmed + 1 suspected | 离线同篇同结论 |

### 3.2 残余 confirmed 抽样

- **general numbering**：`10-1039-c7cs00566k.pdf` 的 6 条 ESI 误报已清零。当前剩余 8 confirmed 分布在 7 篇：`10-14283-jpad-2022-30.pdf` 2 条，`10-1016-s1473-3099-20-30243-7.pdf`、`10-1038-s41586-018-0575-3.pdf`、`10-48550-arxiv-1503-02531.pdf`、`10-1056-nejmoa2002032.pdf`、`10-1109-tnsre-2022-3230250.pdf`、`10-1136-bmj-2024-082505.pdf` 各 1 条；其中多条仍为“论文中只有图 1、图 2/表 1、表 2”或引文末号 [N+1] 类，下一轮需逐篇确认是否为主文/补充材料或参考文献表截断导致的边界误报。
- **targeted/numeric_accuracy**：`10-3390-jpm15090435.pdf` 1 条 `ratio_mismatch`（`2/11 × 100 = 18.2%，文中为 2.0%`）经人工核对原文 p1/Table 1 确认是原文分母笔误，保留 confirmed。
- **targeted/result_consistency**：`10-1007-s00586-010-1661-x.pdf` 1 条 `text_claim_mismatch`（摘要 58.7% vs 结果/表格 58.9%，同 95% CI）确认真实不一致，保留 confirmed；`10-3389-fpsyg-2025-1587472.pdf` 4 条与 `10-1371-journal-ppat-1008421.pdf` 1 条 suspected 抽查为表格候选对齐误报（人工核对原文数值属不同行/不同对象），保持 suspected。
- **targeted/citation_metadata**：`10-1186-s13012-023-01286-z.pdf` 4 条 `text_claim_mismatch` confirmed 经人工核对原文属真实跨章节不一致，保留；`10-1186-s12944-019-1078-4.pdf` 原 ref 15（页码）、ref 17（作者人数 2 vs 3）、ref 19（作者人数 5 vs 4）三条 suspected 已全部消失，仅剩 ref 9/11 两条 `advisory`（页码 303 vs 303e-313e、665 vs 665e-673e）。

## 4. 在线评测结果（100 篇 × 2 组，PARSER_VERSION=70）

运行方式：`corpus/r22-eval/run_online_all.py`，`PA_LLM_REVIEW=0`，10 分片并行；解析缓存 v70 冷缓存，外部请求缓存 `data/sources.sqlite` 沿用；墙钟 **1629.4s（27.2 分钟）**，两组 `errors=0`。

### 4.1 citation_metadata（100 篇）

| 指标 | 第21轮（v69） | 第22轮（v70） |
|---|---:|---:|
| 论文数 / errors | 100 / 0 | 100 / 0 |
| total_references / resolvable | 6455 / 6455 | 6455 / 6455 |
| verified | 5528（85.64%） | 5528（85.64%） |
| compared | 5255 | 5255 |
| confirmed / suspected / advisory | 0 / 118 / 224 | **0 / 114 / 224** |
| 带 confirmed/suspected 的论文 | 48 / 100 | **47 / 100** |
| retry_count | 0 | 0 |
| 总耗时求和 / 单篇最长 | 11008.0s / 492.3s | 7266.6s / 309.0s |

suspected 原因分类：

| 计算项 | 第21轮 | 第22轮（v70） | 说明 |
|---|---:|---:|---|
| 作者人数不一致 | 72 | **69** | 仍为最大噪声源；s12944 ref17/19 两条消失 |
| 第一作者不一致 | 20 | 20 | 持平 |
| 页码不一致 | 17 | **16** | s12944 ref15 页码解析修复后消失 |
| 年份不一致 | 2 | 2 | 持平 |
| DOI 不一致 | 2 | 2 | 持平 |
| 发表来源不一致 | 3 | 3 | 持平 |
| 题名不一致 | 2 | 2 | 持平 |

作者人数 + 第一作者合计 89/114 = **78.1%**，仍是下一轮优先压缩对象。总耗时下降与外部查询缓存命中、网络波动都有关，不能单独归因于代码改动。

### 4.2 reference_existence（100 篇）

| 指标 | 第21轮（v69） | 第22轮（v70） |
|---|---:|---:|
| 论文数 / errors | 100 / 0 | 100 / 0 |
| total_references | 6293 | 6293 |
| verified | 5365（85.25%） | **5366（85.27%）** |
| to_verify | 790（not_found 438 / weak_match 306 / doi_not_found 46） | **789（not_found 437 / weak_match 306 / doi_not_found 46）** |
| not_assessable findings | 172（source_error 0、parse_incomplete 122、type_not_supported 49、doi_not_in_crossref 1） | 172（source_error 0、parse_incomplete 122、type_not_supported 49、doi_not_in_crossref 1） |
| DOI 错配 findings | confirmed 2 + suspected 25 | confirmed 2 + suspected 25 |
| 被引文献已撤稿 advisory | 72 | 72 |
| 带 confirmed/suspected 的论文 | 16 / 100 | 16 / 100 |
| 总耗时求和 / 单篇最长 | 12025.9s / 440.9s | 7933.5s / 354.1s |

`source_error` 0；verified +1、not_found −1，其余稳定。外部查询缓存 + 网络波动使耗时下降；仍需冷缓存重测确认。

### 4.3 article_status 在线验证（同一批 100 篇真实撤稿论文）

| 指标 | 第21轮（v69） | 第22轮（v70） |
|---|---:|---:|
| 论文数 / errors | 100 / 0 | 100 / 0 |
| confirmed / suspected | 73 / 27 | **99 / 1** |
| 命中率（confirmed+suspected） | 100 / 100 | **100 / 100** |
| 漏报 | 0 | 0 |
| 来源分布 | Crossref 71、pdf_marker 28、Crossref+Europe PMC 1 | 持平 |
| details_count | 100 | 100 |

第 22 轮证据字段复核：

- 27 条原 suspected 的构成已查明：**26 条 Crossref + 扫描件 OCR 整篇降级**（26 篇 PLOS/BMC 扫描件，DOI 从 OCR 文本提取且标题与记录匹配）+ **1 条 `10-3390-nano11112952.pdf` pdf_marker + 扫描件 OCR**（details 仅 `status/source`，message 带 OCR 提示）。
- 本轮 72 篇外部匹配详情：`match_basis` 为 `doi_text_title` 48 篇、`doi_filename_title` 24 篇；`identity_confidence=high` 72 篇；`ocr_downgrade_exempt=true` 72 篇。即 72 篇外部记录均具备 DOI+题名双对齐，不依赖 OCR 文本，26 条原 Crossref suspected 全部转 confirmed。
- 唯一剩余 suspected 为 `10-3390-nano11112952.pdf`：PDF 首页 OCR 识别到 `RETRACTED: Phase Transformations from Nanocrystalline to`，依赖 OCR 文字，保留 suspected 合理。
- 来源耗时（仅 72 篇外部查询，`data/sources.sqlite` 缓存辅助）：Crossref 阶段合计 3.51s（平均 0.05s/篇、最长 0.54s）；额外来源（Europe PMC 等）合计 0.37s（平均 0.01s/篇、最长 0.20s）。Europe PMC 补查不是在线耗时主体。

## 5. 100 篇人工金标重评（PARSER_VERSION=70）

金标构建：`corpus/r22-eval/build_gold_r22.py` 生成 `corpus/r22-eval/gold_labels.json`，5 个针对性集各 20 篇，共 **100 篇**；`gold_eval.py` 重评，结果：`corpus/r22-eval/gold_eval_summary.json`。

### 5.1 适用口径修订说明（重要）

第 21 轮 60 篇中 23 篇 `scope_applicable=true`，本轮逐篇回看当前下载 PDF 后修订：**8 篇移出适用范围**，原 60 篇保留适用 **15 篇**，再新增 14 篇适用，合计 **29 篇**。

| 原条目 | 修订后 | 原因 |
|---|---|---|
| RES-01/02/05 | scope=false，`error_in_current_pdf=false` | 当前下载 PDF 已是更正后版本（141/45/50 占比、Ka≈1×10^5 M−1 / n≈2.5 / 16°、99±25 Ma 文内一致），无可检出错误，**不能算算法漏报** |
| RES-06 | scope=false，`error_in_current_pdf=true` | 当前 PDF Results 仍写 Twelve patients (1 + 6…)，但全文仅此单处旧值，无摘要/其他章节冲突，不属于结果一致性规则的跨章节数值不一致 |
| RES-12 | scope=false，`error_in_current_pdf=true` | 当前 PDF 摘要与正文均为 DDR_high/TM_low，文内彼此一致；与外部真值的差异属于单点语义/事实错误，结果一致性规则无法检出 |
| CIT-01/02/08 | scope=false，`error_in_current_pdf=false` | 当前下载 PDF 的 ref 67/34/8、ref 2 已更新为更正后内容，无错 |
| CIT-03/04/05 | 保留 scope=true，`error_in_current_pdf=true` | 当前 PDF 仍含错误条目，且被 citation_metadata 标记 |

新增 40 篇中适用 14 篇：`NUM-13` `10-3390-jpm15090435.pdf`（当前 PDF `2/11 = 18.2%` 写成 `2.0%`）、`RES-13` `10-1007-s00586-010-1661-x.pdf`（摘要 58.7% vs 结果/表格 58.9%）、4 篇引文（CIT-13/14/15/16 当前 PDF 仍保留错误条目）、8 篇撤稿论文（REF-13..20）。`error_in_current_pdf` 字段同时写入每条金标：true 表示当前 PDF 仍保留错误，false 表示已更新/更正，null 表示未逐篇复核（仅按通知类型判为超范围）。

### 5.2 适用范围内 / 范围外指标

| 集合 | 总数 | scope 适用 | 适用内 flagged | 适用内 confirmed | 全部 flagged（含范围外） | 范围外 flagged |
|---|---:|---:|---:|---:|---:|---:|
| numbering | 20 | 0 | 0 | 0 | 0 | 0 |
| numeric_accuracy | 20 | 1 | **1/1**（NUM-13 confirmed） | **1** | 2 | 1 |
| result_consistency | 20 | 1 | **1/1**（RES-13 confirmed） | **1** | 2 | 1 |
| citation_metadata | 20 | 7 | **7/7**（CIT-03/04/05/13/14/15/16 均 suspected） | **0** | 11 | 4 |
| reference_existence | 20 | 20 | **20/20**（全部 article_status confirmed） | **20** | 20 | 0 |
| **合计** | **100** | **29** | **29（100%）** | **22（75.86%）** | **35** | **6** |

关键读数：

1. **口径先讲清**：71/100 篇 `scope_applicable=false`，其中包含 8 篇“出版社已更新当前 PDF，当前版本无错”的原适用条目；这些不应当作算法漏报。`100%` 是 29 篇适用样本的适用内 flagged 率，`75.86%` 是适用内 confirmed 率，不能外推成“100 篇更正论文召回率”。
2. **reference_existence 集 20/20 confirmed**：原 10 篇 PLOS 扫描件 + 新增 2 篇 PLOS 扫描件在 DOI+题名强匹配豁免 OCR 降级后全部 confirmed；跨出版社（MDPI/BMC/Springer/Wiley/JCI Insight）样本也全部命中。
3. **citation_metadata 适用 7/7 全部 flagged 但 0 confirmed**：7 篇均为 `metadata_mismatch` suspected，尚未有适用金标 confirmed；下一轮需把“作者人数/第一作者”误报压缩到能提升等级，或对明确可核对的条目给出 confirmed 规则边界。
4. **可定位错误对仍偏少**：适用内除 reference 20 篇外，真正可定位的 numeric/result 正例各 1 条、citation 7 条；`numbering` 适用 0。金标虽扩到 100，但适用分母仅 29，仍需继续积累“当前 PDF 真实错误 + 可定位位置/正确值”的样本。

## 6. 产物与复现

- 第 22 轮离线报告：`corpus/r22-eval/reports/offline/{general,known_issue,numbering,numeric_accuracy,result_consistency,citation_metadata,reference_existence}/`
- 第 22 轮在线报告：`corpus/r22-eval/reports/online/{citation_metadata,reference_existence}/`
- 汇总：`corpus/r22-eval/summary_metrics.json`（r21/r22 对比）、`corpus/r22-eval/gold_eval_summary.json`（100 篇金标）、金标 `corpus/r22-eval/gold_labels.json`
- 日志：`corpus/r22-eval/logs/pytest_final_v70.txt`、`run_offline_all_v70.log`、`run_online_all_v70.log`、`gold_eval_v70.txt`、`analyze_v70.txt`
- 评测脚本：`corpus/r22-eval/run_offline_all.py`、`run_online_all.py`、`build_gold_r22.py`、`gold_eval.py`、`analyze_r22.py`
- 回归测试：`tests/test_round22_fixes.py`（5 条，覆盖补充材料图号、Vancouver 年卷页、逗号拆开作者、损坏作者区、article_status OCR 豁免与证据字段）
- 源码改动：`paper_audit/checks/numbering.py`、`article_status.py`、`citation_metadata.py`、`paper_audit/quality.py`、`paper_audit/review.py`、`paper_audit/parser/references.py`、`paper_audit/parser/__init__.py`

复现核心命令（PowerShell，`PA_LLM_REVIEW=0`）：

```powershell
$env:PYTHONPATH='D:\program111\论文审查'
$env:PA_LLM_REVIEW='0'
$env:PYTHONIOENCODING='utf-8'
& 'D:\python\python.exe' -m pytest -q
& 'D:\python\python.exe' 'corpus\r22-eval\run_offline_all.py'
& 'D:\python\python.exe' 'corpus\r22-eval\run_online_all.py'
& 'D:\python\python.exe' 'corpus\r22-eval\gold_eval.py'
& 'D:\python\python.exe' 'corpus\r22-eval\analyze_r22.py'
```

## 7. 剩余问题清单（第 23 轮候选）

### P0（影响结论可信度/可用性）

1. **citation_metadata 仍有 114 条 suspected（R22-P0-1）**：作者人数 69 + 第一作者 20 占 78.1%；适用金标 7 篇全部只到 suspected、confirmed 0。建议按“作者人数”与“第一作者”继续抽检剩余 47 篇，优先处理复合姓/名姓顺序/Crossref 机构作者；同时明确 metadata_mismatch 的 confirmed 升级条件，避免全停在 suspected。
2. **result_consistency 召回证据仍薄（R22-P0-2）**：适用金标只有 RES-13 1 篇（confirmed 1/1），泛化 general 仍 23 suspected、0 confirmed；`10-3389-fpsyg-2025-1587472.pdf` 与 `10-1371-journal-ppat-1008421.pdf` 的疑似 table mismatch 已抽查为行列对齐误报，说明 text_table 对齐仍需收紧。建议补更多当前 PDF 可定位错误对（含 `10-1186-s13012-023-01286-z.pdf` 4 条已人工确认的跨章节不一致），并优化表格行列对齐。
3. **article_status 缺冷网络耗时与正常论文负样本（R22-P0-3）**：本轮 Europe PMC/Crossref 计时在 `data/sources.sqlite` 缓存辅助下测得（0.37s 总/0.01s 平均），不能代表首次冷查询；OpenAlex 仍默认关闭未在真实路径验证；100 篇真实撤稿集只测召回，未测正常论文是否误报撤稿/更正。建议清空/旁路外部缓存做一次冷测，并抽 100 篇正常论文做误报对照。
4. **离线残余 confirmed 未逐篇确认（R22-P0-4）**：general numbering 剩 8 条（7 篇）可能仍有主文/补充材料/参考文献表截断误报；`targeted/citation_metadata` 集 `10-1186-s13012-023-01286-z.pdf` 4 条 confirmed 已确认是真实文内不一致但未纳入新一轮金标；reference_existence 集 numbering 9 confirmed 集中在 1 篇未复核。建议逐条人工判定并写入金标或降级。
5. **reference_existence 结构性问题未动（R22-P0-5）**：172 条 not_assessable 中 122 条为 `reference_parse_incomplete`，27 条 DOI 错配中仍有 25 条 suspected，72 条被引已撤稿 advisory 未分级；建议下一轮优先降低 parse_incomplete（作者/刊名截断），并给 DOI mismatch confirmed 增加题名+作者二次确认。

### P1（评测可信度与工程性能）

6. **金标适用分母仍小（R22-P1-6）**：100 篇中 scope 适用 29 篇（numbering 0、numeric 1、result 1、citation 7、reference 20）；下一轮应补 numbering/numeric/result 的当前 PDF 真实错误对，并把 `scope_applicable` 与 `error_in_current_pdf` 分开报告的口径固定进脚本。
7. **在线耗时口径受缓存影响（R22-P1-7）**：本轮离线 1776.0s、在线 1629.4s，均受解析缓存版本、外部查询缓存与并发负载影响；建议评测报告固定记录“解析缓存是否冷、sources.sqlite 是否命中”，并输出 cache hit 统计。
8. **评测脚本小问题（R22-P1-8）**：`analyze_r22.py` 的 `re.split(..., 1)` 触发 Python 3.13 DeprecationWarning（建议改 `maxsplit=1`）；`build_gold_r22.py` 等评测脚本不入库，需靠文档记录生成口径。
9. **前端/工作台未回归（R22-P1-9）**：本轮只改后端规则与解析器，未改前端；article_status 新增 `identity_confidence/match_basis` 尚未在审查页展示，后续可把“外部 DOI+题名强匹配”作为撤稿提示的置信度说明。

## 8. 下一步建议

1. 先做 **citation_metadata 114 条 suspected 的逐篇抽检**（按 47 篇/作者人数 69 条分组），修复合姓/名姓顺序/机构作者等剩余模式；给适用金标 7 篇补“为何仍只是 suspected”的确认依据。
2. 给 **result_consistency** 增加可定位错误对（把 `10-1186-s13012-023-01286-z.pdf` 4 条当前 PDF 人工确认不一致纳入金标），并继续收紧 text_table 行列对齐，减少 fpsyg/ppat 这类表格错配误报。
3. 对 **article_status** 做一次旁路外部缓存的冷测记录（分 Crossref/Europe PMC 耗时），并用 100 篇正常论文做误报对照；评估 OpenAlex 开启的真实收益。
4. 抽检剩余离线 confirmed（general numbering 8 条 + reference 集 numbering 9 条），确认后修规则或降级；随后再决定是否继续扩金标与提交推送。