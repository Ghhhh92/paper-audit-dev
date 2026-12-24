# 第 21 轮评测报告：编号覆盖率降级、占比容错、60 篇人工金标、Europe PMC 撤稿补源与作者解析收敛

> 日期：2026-12-21
> 基线：`c56ea8a`（第 20 轮完成 `article_status` 首版、前端撤稿提示与 529 passed）
> 本轮核心：修复编号覆盖率不足时的过度确认、占比舍入误报，建立 60 篇人工金标，`article_status` 增补 Europe PMC/OpenAlex，压缩 `citation_metadata` 作者与来源噪声
> 评测环境：`PA_LLM_REVIEW=0`（全程未开启大模型复核）、`PARSER_VERSION=69`、冷缓存重解析
> Python：`D:\python\python.exe`；分支：`fix/round11-cqvip-web-search`

## 1. 结论摘要

1. **验证通过**：全量 `pytest` **541 passed**（95.59s）；前端 `npm run build` 通过；离线 7 集合共 1000 篇 `errors=0`；在线 `citation_metadata` 100 篇与 `reference_existence/article_status` 100 篇全部 `errors=0`。v68 曾遗留的 `10-1007-s40617-023-00905-x.pdf` citation 检查 `IndexError` 已修复，v69 该篇 157 条引文恢复纳入统计，citation 检查 100/100 完成。
2. **编号过度确认显著收敛**：泛化 general 的 `numbering` 从第 20 轮 **41 confirmed / 59 suspected（25 / 26 篇）** 降到 **14 confirmed / 86 suspected（8 / 38 篇）**；针对性 `numbering` 集与 `known_issue` 的 numbering confirmed 均清零（`2 → 0`、`1 → 0`）；针对性 `numeric_accuracy` 集的 numbering confirmed 从 `3 → 0`；针对性 `citation_metadata` 集的 numbering confirmed 从 `1 → 0`。降级效果符合预期，未把已确认的真实缺图/缺表全部抹掉。
3. **占比舍入容错生效但仍有残余**：泛化 general 的 `numeric_accuracy` 保持 **3 confirmed / 3 suspected**，针对性 numeric 集保持 **1 / 2**；残余 confirmed 集中在 `table_total_mismatch`、非四舍五入的 `ratio_mismatch`（如 `10-3390-jpm15090435.pdf` 的 `2/11 (2.0%)`）。
4. **人工金标重评完成，停止用“更正通知数量”当召回分母**：60 篇（5 集×12 篇）均有出版社更正/撤稿证据，但人工判定 **仅 23 篇属于当前核查项适用范围内**（`scope_applicable=true`），其中被标记 **15/23（65.22%）**、confirmed **2/23（8.70%）**；按照“适用范围”口径，`reference_existence` 12/12 命中，`citation_metadata` 3/6 命中，`result_consistency` 5 篇全漏，`numbering`/`numeric_accuracy` 12 篇均 scope=false。
5. **`article_status` 补源后召回 100%**：同一批 100 篇真实撤稿论文从第 20 轮的 **79/100（68 confirmed + 11 suspected）** 提升到 **100/100（73 confirmed + 27 suspected）**，漏报 0；来源为 Crossref 71、PDF 首页标记 28、Crossref+Europe PMC 1。前端本地页面已截图验证顶部红色“本文已被撤稿”提示（`docs/round21/retraction-alert.png`）。
6. **`citation_metadata` 作者解析噪声继续下降**：总引文 6455 条（v68 因 1 篇 citation 检查崩溃少统计 157 条，v69 恢复为 6455；resolvable 6455）、verified **5528（85.64%）**、compared 5255、suspected **118**（第 20 轮 132）、advisory **224**（第 20 轮 545）；suspected 中作者人数 **82 → 72**、第一作者 **25 → 20**、发表来源 **7 → 3**；advisory 中发表来源 **454 → 129**。
7. **`reference_existence` 稳定**：总引文 6293，verified **5365（85.25%）**，to_verify 790（not_found 438 / weak_match 306 / doi_not_found 46），not_assessable 172，DOI 错配 27（confirmed 2 + suspected 25），被引文献已撤稿 advisory 72，source_error 0。
8. **仍需继续修**：`result_consistency` 人工金标范围内 5 篇全漏；`citation_metadata` 人工金标仅 3/6；`reference_existence` 12 篇金标虽全部被 `article_status` 命中，但 10 篇仍为 suspected；在线耗时随 Europe PMC 补源明显上升。

## 2. 本轮修改清单

| 编号 | 修改 | 关键文件 |
|---|---|---|
| ① | 编号覆盖率不足降级：`_missing_status` 增加 `sparse_known`（已知编号极少且缺失过多）与 `far_beyond`（缺失号远超已知最大号）条件，缺失降为 `suspected`；公式覆盖不足同步降级 | `paper_audit/checks/numbering.py` |
| ① | 占比舍入容忍：`_ratio_consistent` 对显式比例/百分比计数允许小于 1 个百分点的舍入误差 | `paper_audit/checks/numeric_accuracy.py` |
| ② | 60 篇人工金标（numbering/numeric/result/citation/reference 各 12 篇，23 篇 scope_applicable）；`gold_eval.py` 按离线/在线报告重评；`analyze_r21.py` 汇总第 20/21 轮指标 | `corpus/r21-eval/build_gold.py`、`gold_labels.json`、`gold_eval.py`、`analyze_r21.py`（评测产物不入库） |
| ③ | `article_status` 增补 Europe PMC（默认开启）与 OpenAlex（默认关闭）；多来源合并为一条最严重 finding；`_filename_dois` 支持 PLOS `journal.pone.*` 与多段连字符 DOI；`_title_matches` 支持期刊容器名匹配及 PDF 标题为记录题名连续子串（覆盖 ≥50%）；`_epmc_record` 写 `container-title` | `paper_audit/checks/article_status.py`、`config/checks.yaml` |
| ③ | 前端审查页在状态筛选条前展示论文撤稿/关注提示；本地 8123 上传 PLOS 撤稿样本并截图验证 | `frontend/src/pages/ReviewPage.tsx`、`frontend/src/styles.css`、`docs/round21/retraction-alert.png` |
| ④ | 参考文献作者解析：APA 粒子/变音符/连字符首字母/多组首字母、混排全名作者、温哥华作者尾部过滤、`Cite this article:` 前缀、断词/复姓/`3rd` 后缀/`. . .` 省略号、`(Eds.).` 编著者标记、`and <全名> <姓>, <缩写>` 前缀合并；`author_surname` 防空串崩溃；`_drop_trailing_title_pieces` 使用宽容温哥华作者判定 | `paper_audit/parser/references.py` |
| ④ | 交叉核验姓氏兼容 `_SPECIAL_FOLD` 与姓氏前缀匹配；`citation_metadata` 来源缩写兼容重写并扩展 `ABBREVIATED_RE` 覆盖 APA `. . .` 省略号 | `paper_audit/checks/_crossref.py`、`paper_audit/checks/citation_metadata.py` |
| 版本/测试 | `PARSER_VERSION` 67 → 68 → **69**；新增 11 条第 21 轮回归测试 | `paper_audit/parser/__init__.py`、`tests/test_round21_fixes.py` |

> 说明：v68 的中间评测曾暴露作者人数 suspected 从 r20 的 82 反增到 101，并定位到 31 条新增误报（尾部题名过滤误删断词/复姓作者、`(Eds.).` 解析、省略号产生 `. .` 作者等）。v69 已修复这些问题并重跑全部评测，本报告所有数字均以 **PARSER_VERSION=69** 为准。

## 3. 离线评测结果（7 集合，1000 篇，PARSER_VERSION=69）

运行方式：`corpus/r21-eval/run_offline_all.py`，`PA_LLM_REVIEW=0`，7 集合分片并行（general 4 分片，其余各 2 分片）。解析缓存按版本自动重建，本次为 v69 冷缓存，并与在线评测并发运行；墙钟 **2876.2s（47.9 分钟）**，各集合 `errors=0`。第 20 轮冷缓存墙钟为 1657.1s，两者运行条件不同（本轮并发+全量冷解析），不直接比较耗时。结果目录：`corpus/r21-eval/reports/offline/`。

### 3.1 与第 20 轮对比（confirmed / suspected，括号为涉及篇数）

| 集合 | 核查项 | 第20轮 | 第21轮（v69） | 变化 |
|---|---|---:|---:|---|
| broad/general (400) | numbering | 41 / 59（25 / 26） | **14 / 86（8 / 38）** | confirmed −27 |
| | numeric_accuracy | 3 / 3（2 / 3） | 3 / 3（2 / 3） | 持平 |
| | result_consistency | 0 / 23（0 / 8） | 0 / 23（0 / 8） | 持平 |
| | article_status | 400 NA | 400 NA | 持平 |
| broad/known_issue (100) | numbering | 1 / 7（1 / 7） | **0 / 8（0 / 8）** | confirmed −1 |
| | numeric_accuracy | 0 / 0 | 0 / 0 | 持平 |
| | result_consistency | 0 / 1（0 / 1） | 0 / 1（0 / 1） | 持平 |
| | article_status | 46 confirmed（46 篇） | 46 confirmed（46 篇） | 持平 |
| targeted/numbering (100) | numbering | 2 / 3（1 / 3） | **0 / 5（0 / 3）** | confirmed −2 |
| | numeric_accuracy | 5 / 3（1 / 3） | 5 / 3（1 / 3） | 持平 |
| | result_consistency | 0 / 7（0 / 4） | 0 / 7（0 / 4） | 持平 |
| targeted/numeric_accuracy (100) | numeric_accuracy | 1 / 2（1 / 2） | 1 / 2（1 / 2） | 持平 |
| | numbering | 3 / 9（2 / 5） | **0 / 12（0 / 7）** | confirmed −3，suspected +3 |
| | result_consistency | 0 / 16（0 / 6） | 0 / 16（0 / 6） | 持平 |
| targeted/result_consistency (100) | result_consistency | 1 / 5（1 / 2） | 1 / 5（1 / 2） | 持平 |
| | numeric_accuracy | 13 / 2（3 / 2） | 13 / 2（3 / 2） | 持平 |
| | numbering | 0 / 8（0 / 7） | 0 / 8（0 / 7） | 持平 |
| targeted/citation_metadata (100) | numeric_accuracy | 3 / 1（3 / 1） | **1 / 1（1 / 1）** | confirmed −2 |
| | numbering | 1 / 1（1 / 1） | **0 / 2（0 / 2）** | confirmed −1 |
| | result_consistency | 4 / 1（1 / 1） | 4 / 1（1 / 1） | 持平 |
| targeted/reference_existence (100) | numbering | 11 / 17（3 / 10） | 9 / 19（1 / 11） | confirmed −2，suspected +2 |
| | numeric_accuracy | 6 / 3（1 / 3） | 6 / 3（1 / 3） | 持平 |
| | result_consistency | 0 / 22（0 / 4） | 0 / 22（0 / 4） | 持平 |
| | article_status | 27 confirmed + 1 suspected | 27 confirmed + 1 suspected | 持平 |

所有集合 `errors=0`；7 个集合的 `article_status` 分布与第 20 轮一致（`known_issue` 46 confirmed；`targeted/reference_existence` 27 confirmed + 1 suspected；其余集合为 NA/advisory）。

### 3.2 残余 confirmed 抽样

- **general numbering**：14 confirmed 中 `10-1039-c7cs00566k.pdf` 占 6 条、`10-14283-jpad-2022-30.pdf` 占 2 条，其余 6 篇各 1 条；说明降级后仍有少量集中型误报，优先人工抽检该两类论文的图/表/公式标注解析。
- **general numeric_accuracy**：`10-48550-arxiv-2307-09288.pdf` 2 条 `table_total_mismatch`，`10-7326-m14-0698.pdf` 1 条 `ratio_mismatch`。
- **targeted/numeric_accuracy**：仅 `10-3390-jpm15090435.pdf` 1 条 `ratio_mismatch`（`2/11 (2.0%)`，不是舍入误差，而是原文上下文配对问题）。
- **targeted/result_consistency**：`10-3389-fpsyg-2025-1587472.pdf` 4 条、`10-1371-journal-ppat-1008421.pdf` 1 条、`10-1007-s00586-010-1661-x.pdf` 1 条 `text_claim_mismatch`。
- **targeted/citation_metadata**：`10-1186-s13012-023-01286-z.pdf` 4 条 `text_claim_mismatch`。
- **targeted/reference_existence**：numbering 9 confirmed 仅来自 1 篇（图/表/引文编号），与上一轮集中于少数论文的表现一致。

## 4. 在线评测结果（100 篇 × 2 组，PARSER_VERSION=69）

运行方式：`corpus/r21-eval/run_online_all.py`，`PA_LLM_REVIEW=0`，10 分片并行，冷缓存且与离线评测并发；墙钟 **2537.7s（42.3 分钟）**，两组均 `errors=0`。结果目录：`corpus/r21-eval/reports/online/`。第 20 轮报告数字为缓存复跑（citation 1639.0s / reference 1009.5s 墙钟），本轮为冷缓存并发，耗时不可直接对比。

### 4.1 citation_metadata（100 篇）

| 指标 | 第20轮 | 第21轮（v69） |
|---|---:|---:|
| 论文数 / errors | 100 / 0 | 100 / 0 |
| total_references / resolvable | 6298 / 6298 | **6455 / 6455** |
| verified | 5404（85.80%） | **5528（85.64%）** |
| compared | 5139 | 5255 |
| confirmed / suspected / advisory | 0 / 132 / 545 | **0 / 118 / 224** |
| 带 confirmed/suspected 的论文 | 50 / 100 | 48 / 100 |
| retry_count | 1 | 0 |
| 总耗时求和 / 单篇最长 | 3717.4s / 171.02s（缓存复跑） | 11008.0s / 492.3s（冷缓存并发） |

> **总数变化说明**：v68 的 `10-1007-s40617-023-00905-x.pdf` 因 `author_surname(". .")` 崩溃导致 citation 检查失败，其 157 条引文未被计入；v69 修复后该篇恢复，total_references 从 6298 变为 6455。因此对比重点看计数变化与占比：verified 5528/6455=85.64%，suspected 在总量增加 157 条的情况下从 132 降到 118，advisory 从 545 降到 224。

suspected 118 条原因分类：

| 计算项 | 第20轮 | 第21轮（v69） | 说明 |
|---|---:|---:|---|
| 作者人数不一致 | 82 | **72** | 仍为最大噪声源；v69 修复断词/复姓/`(Eds.).`/省略号后下降 |
| 第一作者不一致 | 25 | **20** | 名/姓顺序、复合姓仍有个别误判 |
| 页码不一致 | 13 | 17 | 部分来自页码字段解析/版本差异 |
| 年份不一致 | 1 | 2 | 基线条数少 |
| DOI 不一致 | 2 | 2 | 保持低位 |
| 发表来源不一致 | 7 | **3** | 来源缩写兼容与 advisory 收敛生效 |
| 题名不一致 | 2 | 2 | 保持低位 |

advisory 224 条：发表来源 **129**（第 20 轮 454）、年份 **35**（34）、页码 **60**（57）。作者人数+第一作者合计 92 条，占 suspected 的 **78.0%**，仍是下一轮首要压缩对象。已确认修复的典型：`10-1007-s40617-023-00905-x.pdf` [57]/[79] 的 `(Eds.).` 三人解析由 6/4 恢复为 3 人；`10-1093-plphys-kiab453.pdf` [55] 的括号年份作者人数恢复为 15 人；`Keenan... . . . & Gallagher` 不再产生 `. .` 作者。已知残余：`10-1186-s12944-019-1078-4.pdf` [15]/[17]/[19] 仍为 suspected，其中 [17] 的 PDF 原文作者串提取损坏（`Daly CP, Jaeger B, essay SDS“P`）是规则难以恢复的原文层问题。

### 4.2 reference_existence（100 篇）

| 指标 | 第20轮 | 第21轮（v69） |
|---|---:|---:|
| 论文数 / errors | 100 / 0 | 100 / 0 |
| total_references | 6293 | 6293 |
| verified | 5359（85.16%） | **5365（85.25%）** |
| to_verify | 796（not_found 438 / weak_match 312 / doi_not_found 46） | **790（not_found 438 / weak_match 306 / doi_not_found 46）** |
| not_assessable findings | 172（source_error 0、parse_incomplete 122、type_not_supported 49、doi_not_in_crossref 1） | **172（source_error 0、parse_incomplete 122、type_not_supported 49、doi_not_in_crossref 1）** |
| DOI 错配 findings | confirmed 2 + suspected 25 | **confirmed 2 + suspected 25** |
| 被引文献已撤稿 advisory | 72 | 72 |
| 带 confirmed/suspected 的论文 | 16 / 100 | 16 / 100 |
| 总耗时求和 / 单篇最长 | 4138.8s / 321.75s（缓存复跑） | **12025.9s / 440.9s（冷缓存并发，含 Europe PMC 查询）** |

`source_error` 仍为 0，not_assessable 稳定为 172；本轮主要变化是 weak_match 减少 6 条、verified 增加 6 条。耗时上升与同一轮新增 Europe PMC 查询及冷缓存并发有关，下一轮需拆分耗时并加缓存/超时控制。

### 4.3 article_status 在线验证（同一批 100 篇真实撤稿论文）

| 指标 | 第20轮 | 第21轮（v69） |
|---|---:|---:|
| 论文数 / errors | 100 / 0 | 100 / 0 |
| confirmed / suspected | 68 / 11 | **73 / 27** |
| 命中率（confirmed+suspected） | 79 / 100 | **100 / 100** |
| 漏报 | 21 篇（PLOS ONE 16 等） | **0** |
| 来源分布 | Crossref 51、pdf_marker 28 | **Crossref 71、pdf_marker 28、Crossref+Europe PMC 1** |
| details_count | 79 | **100** |

- 新增 Europe PMC 默认开启，覆盖了第 20 轮漏报的 PLOS ONE / JCI Insight / BMC 等出版社论文；OpenAlex 已接入但配置默认关闭（`check_openalex: false`），保留后续开关验证。
- 前端验证：本地服务上传 PLOS 撤稿样本，审查页顶部显示红色“本文已被撤稿”横幅与撤稿声明 DOI，截图保存于 `docs/round21/retraction-alert.png`；`npm run build` 通过。
- 仍需注意：100 篇命中中 27 篇为 suspected（包含 10 篇 PLOS ONE 金标样本）；`article_status` 将多来源合并成一条最严重 finding，详情保留各来源记录，但“仅 Europe PMC 命中”与“PDF 标记命中”的确认级别仍需进一步拉开。

## 5. 60 篇人工金标重评（PARSER_VERSION=69）

金标构建：`corpus/r21-eval/build_gold.py` 生成 `gold_labels.json`，共 60 篇（numbering / numeric_accuracy / result_consistency / citation_metadata / reference_existence 各 12 篇），每篇均有出版社更正或撤稿证据；人工逐篇判定是否属于当前核查项可判定范围（`scope_applicable`），不再把“有更正通知”直接等同于当前规则一定能发现的错误。结果：`corpus/r21-eval/gold_eval_summary.json`。

| 集合 | 总数 | scope 适用 | 适用内 flagged | 适用内 confirmed | 全部 flagged（含范围外） | 范围外 flagged |
|---|---:|---:|---:|---:|---:|---:|
| numbering | 12 | 0 | 0 | 0 | 0 | 0 |
| numeric_accuracy | 12 | 0 | 0 | 0 | 1（scope 外 sum_mismatch） | 1 |
| result_consistency | 12 | 5 | **0** | 0 | 0 | 0 |
| citation_metadata | 12 | 6 | **3**（CIT-03/04/05） | 0 | 6 | 3（CIT-06/09/11） |
| reference_existence | 12 | 12 | **12**（全部经 article_status） | **2**（REF-11/12） | 12 | 0 |
| **合计** | **60** | **23** | **15（65.22%）** | **2（8.70%）** | **19** | **4** |

关键读数：

1. **适用范围口径必须先讲清**：37/60 篇 `scope_applicable=false`，其中 numbering/numeric 各 12 篇全部为 0 适用（更正内容不属于当前规则可检查对象，或表格百分比不逐格重算）；4 条范围外 flagged 不计入召回分母。`65.22%` 是“适用范围内被标记率”，不是“60 篇更正论文召回率”。
2. **result_consistency 是当前最大缺口**：5 篇适用样本全部漏报（0/5），说明“更正通知能证明结论有不一致，但当前正文/表格/摘要抽取与跨章节对齐无法定位到具体数值对”，需要新增金标错误位置或增强表格/正文单位对齐能力。
3. **citation_metadata 命中 3/6**：CIT-03/04/05 命中；CIT-01 仅 advisory、CIT-02/08 无 finding。此前临时金标中 CIT-01 的命中来自 ref79 作者解析误报，v69 修复后不再算命中，不能沿用 5/6 的口径。
4. **reference_existence 12/12 被 article_status 命中，但只有 2 篇 confirmed**：REF-11 `10-1172-jci-insight-125172.pdf`、REF-12 `10-1186-1477-7827-1-125.pdf` 为 confirmed，其余 10 篇 PLOS ONE 为 suspected；这些命中主要来自“论文自身撤稿状态”，不是参考文献条目的元数据错误，应在报告/UI 中区分“论文撤稿”和“引文不存在/错配”。
5. **数字口径修正**：v68 中间金标为 scope_applicable=23、flagged=15、flagged_all 含 5 条范围外；v69 修复 CIT-01 的作者解析误报后，范围外 flagged 变为 4，适用内数字不变。后续报告一律以 v69 数字为准。

## 6. 产物与复现

- 第 21 轮离线报告：`corpus/r21-eval/reports/offline/{general,known_issue,numbering,numeric_accuracy,result_consistency,citation_metadata,reference_existence}/`
- 第 21 轮在线报告：`corpus/r21-eval/reports/online/{citation_metadata,reference_existence}/`（reference_existence 报告包含 article_status findings）
- 汇总：`corpus/r21-eval/summary_metrics.json`（r20/r21 对比）、`corpus/r21-eval/gold_eval_summary.json`（金标重评）；日志 `corpus/r21-eval/logs/pytest_final_v69.txt`、`run_offline_all_v69.log`、`run_online_all_v69.log`、`gold_eval_v69.txt`、`analyze_v69.txt`
- 评测脚本：`corpus/r21-eval/run_offline_all.py`、`run_online_all.py`、`build_gold.py`、`gold_eval.py`、`analyze_r21.py`
- 回归测试：`tests/test_round21_fixes.py`（11 条，覆盖编号降级、占比容错、APA/温哥华作者、省略号/编著者、PLOS/多段 DOI、期刊容器/子串标题、article_status mock）
- 前端截图：`docs/round21/retraction-alert.png`

复现核心命令（PowerShell，`PA_LLM_REVIEW=0`）：

```powershell
$env:PYTHONPATH='D:\program111\论文审查'
$env:PA_LLM_REVIEW='0'
$env:PYTHONIOENCODING='utf-8'
& 'D:\python\python.exe' -m pytest -q
& 'D:\python\python.exe' 'corpus\r21-eval\run_offline_all.py'
& 'D:\python\python.exe' 'corpus\r21-eval\run_online_all.py'
& 'D:\python\python.exe' 'corpus\r21-eval\gold_eval.py'
& 'D:\python\python.exe' 'corpus\r21-eval\analyze_r21.py'
```

## 7. 剩余问题清单（第 22 轮候选）

### P0（影响结论可信度/可用性）

1. **result_consistency 召回不足（R21-P0-1）**：人工金标 scope 内 0/5，targeted 集仅 1 confirmed + 5 suspected，general 23 suspected；更正通知与当前正文/表格对齐规则之间缺少可定位的错误对。建议：为金标补充“正确值/错误值/位置”，增强摘要-结果-表格三方数值对齐与单位换算，对无法对齐的保持 suspected 而非硬报。
2. **citation_metadata 仍有 118 条 suspected（R21-P0-2）**：作者人数 72 + 第一作者 20 占 78%，主要来自复合姓、名/姓顺序、PDF 原文断行/损坏（如 `10-1186-s12944-019-1078-4.pdf` [15]/[17]/[19]）；金标 6 篇适用仅命中 3 篇（CIT-02/08 漏，CIT-01 仅 advisory）。建议：继续按论文抽检作者格式；对原文提取损坏的作者串标记 parse_incomplete 而非 metadata_mismatch；补 CIT-02/08 的人工错误点说明。
3. **article_status 的 confirmed 级别与耗时问题（R21-P0-3）**：100/100 命中但 27 篇为 suspected，10 篇 PLOS ONE 金标仍未 confirmed；同时在线 reference 报告总耗时 12025.9s、单篇最长 440.9s（r20 为 4138.8s/321.75s，缓存条件不同），Europe PMC 补源后需拆解耗时并加超时/缓存/批量查询；OpenAlex 默认关闭，尚未在真实路径验证。
4. **reference_existence 仍有 172 条 not_assessable 与 27 条 DOI 错配（R21-P0-4）**：其中 122 条为 `reference_parse_incomplete`；DOI 错配 confirmed 2 仍可能是版本/题名解析问题；被引文献撤稿 advisory 72 条未分级。建议：优先降低 parse_incomplete，给 DOI mismatch confirmed 增加“题名+作者相似度二次确认”。
5. **离线 confirmed 仍有残留（R21-P0-5）**：泛化 general numbering 14 confirmed（8 篇，`10-1039-c7cs00566k.pdf` 占 6）；targeted numeric 1 confirmed（`10-3390-jpm15090435.pdf` 的 `2/11 (2.0%)`）；targeted result 1 confirmed（`10-1007-s00586-010-1661-x.pdf`）；reference 集 numbering 9 confirmed（1 篇）。需逐条人工确认是真实错误还是规则边界误报，尤其检查 `table_total_mismatch` 与化学/物理类期刊的图表编号规则。

### P1（评测可信度与工程性能）

6. **人工金标规模与适用范围（R21-P1-6）**：60 篇中仅 23 篇 scope_applicable；numbering/numeric 金标全为范围外，citation 仅 6 篇；下一轮应扩展到至少 100 篇并记录“原文错误类型、位置、正确值”，同时单独标注“仅撤稿/仅更正但规则不可判定”，避免把范围外计入召回。
7. **版本间指标口径（R21-P1-7）**：v69 恢复崩溃论文后 citation total_references 6298→6455，跨版本比较高 suspected 时须同时注明分母；评测脚本应在汇总中固定输出“每篇解析引文数、失败检查数”，避免单篇崩溃导致总数漂移。
8. **评测耗时与缓存（R21-P1-8）**：本轮离线冷缓存并发墙钟 2876.2s、在线 2537.7s；解析缓存按版本重建导致全量冷跑成本高；建议增加按论文/检查分层的增量重跑与在线查询缓存命中率统计。
9. **前端端到端覆盖（R21-P1-9）**：撤稿横幅已有本地截图验证，但尚无自动化浏览器回归；article_status 为离线 NA 时页面未明确提示“未联网/无 DOI”，可能被误读为“未发现问题”。

## 8. 下一步建议

1. 先针对 **result_consistency 金标 0/5** 与 **citation_metadata 金标 CIT-02/08** 补人工错误点，修一类“可定位的错误对”而非继续盲目扩大语料。
2. 复核 **article_status 27 篇 suspected** 的置信度来源（Europe PMC vs PDF 标记 vs Crossref），把“仅 Europe PMC”与“PDF 明示声明”的证据等级分清，并拆分 Europe PMC 查询耗时。
3. 逐条抽检离线残余 confirmed（尤其 `10-1039-c7cs00566k.pdf` 6 条、`10-3390-jpm15090435.pdf` 1 条、`10-1007-s00586-010-1661-x.pdf` 1 条），确认后修规则或降级；同时修复 `10-1186-s12944-019-1078-4.pdf` 这类原文作者串损坏导致的 author mismatch 误报。
4. 将金标扩到 100 篇并固化“适用范围 / 适用范围外”两套指标；全量 pytest、离线 7 集合、在线 100+100 全部重跑后再提交推送并检查 GitHub Actions CI。