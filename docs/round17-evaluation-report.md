# 第 17 轮验证报告：第 16 轮 P0 修复收口验收



* 日期：2026-12-20

* 分支：`fix/round11-cqvip-web-search`（HEAD `1f060aa`，已推送）

* 评测配置：全程 `PA_LLM_REVIEW=0`，不开启大模型复核

* 数据来源：离线 400 篇（7 个集合目录，统一使用 `parse_cache_r17`，PARSER\_VERSION=62）；在线 `citation_metadata` / `reference_existence` 各 40 篇（6 个分片）

* 产出目录：`corpus/r16-eval/reports_r17/`

## 一、结论摘要



1. **测试基线**：全量 `pytest` 通过，`510 passed, 2 warnings`（耗时 89.67s）。

2. **离线 400 篇**：7 个集合全部 0 error，0 解析 / 评测级异常；针对性集合的三个核心目标全部达到第 16 轮方案完成定义（`numbering` 0 confirmed、`numeric_accuracy` 0 finding、`result_consistency` 40/40 输出覆盖统计）。

3. **在线 40+40 篇**：0 error，旧的高置信误报已消除（`reference_existence` confirmed 从 1 降到 0；`citation_metadata` suspected 从 67 降到 41，advisory 从 830 降到 241）。但 **第 16 轮完成定义第 4 条未完全达成**：

* `citation_metadata` 旧 67 条误报中仍有 **29 条** 在新结果中原样复现（同一文件、同一引用号、同一题名），另有 12 条新出现；

* `reference_existence` 的 suspected DOI 不符仍有 32 条（其中 27 条为旧误报复现），且 4 篇 MDPI 论文参考文献题名解析回归，导致 `reference_parse_incomplete` 从 82 升到 348（`not_assessable` 从 180 升到 377）；

* 在线 `checks.details` 仍为 `{}`，覆盖计数只在 summary 文本中可见，未结构化落盘；重试次数未单独统计。

1. **整体判断**：第 16 轮 P0 修复中，`numbering`、`numeric_accuracy`、`result_consistency` 三个离线条目可以验收；`citation_metadata`、`reference_existence` 在线条目和 P0-2 参考文献解析仍有回归 / 残留，**暂不进入 P1-8**，应先收口本轮遗留的 P0 问题。

## 二、第 16 轮完成定义（DoD）对照



| # | 完成定义                                                                                                                                                  | 状态   | 证据 / 未达点                                                                                                                                  |
| - | ----------------------------------------------------------------------------------------------------------------------------------------------------- | ---- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| 1 | 新增 / 更新测试全部通过，未放宽既有断言                                                                                                                                 | 通过   | `510 passed, 2 warnings`；`tests/test_round16_p0_3_result_claims.py` 等已包含在基线中                                                              |
| 2 | 回归用例不再误报，合成正例仍检出                                                                                                                                      | 通过   | 本轮未改源码，沿用已提交回归测试；全量测试通过                                                                                                                   |
| 3 | 400 篇离线复测：`numbering` 针对性 0 confirmed、`numeric_accuracy` 针对性 0 finding、`result_consistency` 40 篇有覆盖统计、`broad general` confirmed 抽检无题注截断 / 首行合计 / 范围误报 | 部分通过 | 前三项达成；`broad general` 仍有 2 条 `numbering` confirmed 为解析缺失型误报，1 条 `numeric_accuracy` confirmed 疑似论文真实表格合计不一致                                |
| 4 | 在线 40 篇复测：`reference_existence` 无 `cureus.848 86` confirmed；`citation_metadata` 已知 67 条误报全部消除；输出四类覆盖计数；`source_error` 重试与统计可见                         | 未通过  | 旧 confirmed 已消除；但 67 条旧误报仅消除 38 条、29 条复现，另有 12 条新出现；`reference_parse_incomplete` 回归到 348 条；覆盖计数仅有 summary 文本，`checks.details` 为空，重试次数未见统计 |
| 5 | 审查界面 / 报告显示解析警告和能力边界；误报反馈可写入并导出为回归用例                                                                                                                  | 未开始  | 本轮未改 UI / 反馈闭环                                                                                                                            |
| 6 | 更新或新增评测报告，记录修复前后数字与未解决项                                                                                                                               | 已满足  | 本报告                                                                                                                                       |

## 三、离线 400 篇结果

### 1. 各集合汇总（新结果，括号内为第 16 轮旧基线）



| 集合                            | n   | error | 目标核查项结果                                                                                                                                                                             | 非目标核查项补充发现                                                                                                                                                                   | 解析覆盖                                                 |
| ----------------------------- | --- | ----- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------- |
| broad/general                 | 140 | 0     | `numbering`: confirmed 2 /suspected 8 /advisory 291 / NA 27（旧 16 / 0 / 290 / 27）；`numeric_accuracy`: confirmed 1（旧 2）；`result_consistency`: 0 findings（旧 0 confirmed + 4 suspected） | `citation_metadata`、`reference_existence` 离线 NA 110；`ai_image` NA 140                                                                                                        | refs=0 30，figs=0 55，tables=0 68（旧 69），citations=0 52 |
| broad/known\_issue            | 60  | 0     | `numbering`: confirmed 0 /suspected 1 /advisory 37 / NA 0（旧 28 / 15 / 20 / 25）；其余检查项 0 findings                                                                                     | `citation_metadata` / `reference_existence` 离线 NA 51；`ai_image` NA 60；无撤稿原因对应检出                                                                                              | —                                                    |
| targeted/numbering            | 40  | 0     | `numbering`: confirmed 0 /suspected 0 /advisory 37 / NA 41（旧 21 confirmed）——**DoD 达成**                                                                                              | `numeric_accuracy`: suspected 2；`result_consistency`: suspected 2                                                                                                            | —                                                    |
| targeted/numeric\_accuracy    | 40  | 0     | `numeric_accuracy`: **0 findings**（旧 5 confirmed + 5 suspected）——**DoD 达成**                                                                                                         | `numbering`: confirmed 3 / suspected 6 / advisory 137 / NA 18；`result_consistency`: suspected 4                                                                              | —                                                    |
| targeted/result\_consistency  | 40  | 0     | `result_consistency`: **0 findings**；40/40 summary 含 “抽取结果声明 / 比较 / 跳过 / 来源：文本” 覆盖统计且无 “没有识别到结果表格” 占位；29/40 抽到声明、2/40 形成可比对配对 ——**DoD 达成**                                          | `numbering`: confirmed 1 / suspected 2 / advisory 55 / NA 4                                                                                                                  | —                                                    |
| targeted/citation\_metadata   | 40  | 0     | 离线 `citation_metadata` 不可评估（40）                                                                                                                                                     | `numbering`: confirmed 1 / suspected 4 / advisory 154 / NA 33；`numeric_accuracy`: confirmed 5；`result_consistency`: confirmed 4（均来自 `10-1186-s13012-023-01286-z` 的真实文本结果不一致） | —                                                    |
| targeted/reference\_existence | 40  | 0     | 离线 `reference_existence` 不可评估（40）                                                                                                                                                   | `numbering`: confirmed 2 / suspected 7 / advisory 56 / NA 91；`result_consistency`: suspected 18；`numeric_accuracy`: suspected 1                                              | —                                                    |

离线总耗时（含缓存命中）：各集合 144.8s–382.0s，全部 0 error。

### 2. 离线残留确认项



| 集合 / 文件                                                 | 检查项                            | 结果                                                                            | 判定                                  |
| ------------------------------------------------------- | ------------------------------ | ----------------------------------------------------------------------------- | ----------------------------------- |
| broad/general `10-1016-j-mib-2019-10-008.pdf`           | `numbering` confirmed          | 正文（摘要）提到 `Figure 4`，系统只解析出图 1/2，报 “图 4 不存在”                                   | 解析缺失 / 转引语境误报：高置信误报仍存在              |
| broad/general `10-61892-agg202401r.pdf`                 | `numbering` confirmed          | Results 写结果在 Table 2，系统只解析出 Table 1，报 “表 2 不存在”                               | 表格解析缺失型误报：高置信误报仍存在                  |
| broad/general `10-23937-2378-3648-1410055.pdf`          | `numeric_accuracy` confirmed   | Table 2 第 3 列 `5+7+7+4+4=27`，表中合计为 25                                         | 疑似论文自身表格算术不一致（潜在真阳性），需人工核对原文，不是解析误报 |
| citation\_metadata 集 `10-1038-s41598-021-90804-4.pdf`   | `numbering` confirmed          | 报 “表 103-105 不存在”，原文是上标 `stable103–105 ... Table 10`                          | 引用编号范围 / 表号抽取误报（非目标项残留）             |
| citation\_metadata 集 `10-1093-gigascience-gix083.pdf` 等 | `numeric_accuracy` confirmed   | 5 条 confirmed（如准确率取值越界 138/113 等）                                             | 非目标项残留，需后续按 P0-4 继续收窄               |
| citation\_metadata 集 `10-1186-s13012-023-01286-z.pdf`   | `result_consistency` confirmed | 4 条文本结果不一致（摘要 / 结果 4 处数字冲突）                                                   | 已在前序人工核对为真实问题，属于有效检出                |
| reference\_existence 集                                  | `result_consistency` suspected | 18 条 `text_table_mismatch`（如 `10-1371-journal-pone-0287401.pdf` 2.34 vs 0.06） | 旧表格比较噪音残留，仍需按 P0-3/P0-4 收口          |

## 四、在线 40+40 篇结果

### 1. citation\_metadata（40 篇、2610 条参考文献）



| 指标            | 第 16 轮旧结果                        | 第 17 轮新结果                        | 变化     |
| ------------- | -------------------------------- | -------------------------------- | ------ |
| 总 findings    | 897（advisory 830 + suspected 67） | 282（advisory 241 + suspected 41） | -68.6% |
| suspected     | 67 条 / 23 篇                      | 41 条 / 20 篇                      | -38.8% |
| confirmed     | 0                                | 0                                | 持平     |
| advisory      | 830                              | 241                              | -71.0% |
| 单篇最长耗时        | 656.94s                          | 461.78s                          | -29.7% |
| 总单篇耗时（40 篇求和） | 6511.9s                          | 2240.5s                          | -65.6% |

旧 67 条 suspected 与 41 条新 suspected 按 `(文件, 引用号)` + 题名前缀比对：



* **29 条原样复现**（同一文件、同一引用号、题名前 40 字符一致）；

* **38 条已消除**；

* **12 条新出现**（含 `10-1038-s41598-021-90804-4.pdf` \[82]\[83]、`10-1038-s41598-024-51766-5.pdf` \[14]、`10-3389-fncel-2014-00393.pdf` \[45]\[74] 等）。

残留误报根因（由新结果 `computation` 字段归纳）：



1. `et al.`**&#x20;省略作者 vs 外部全作者记录**：`10-1038-s41598-024-51766-5.pdf` \[14] 文中 5 人、记录 16 人；`10-1186-s40478-019-0748-9.pdf` \[28] 文中 6 人、记录 37 人；`10-1186-s40779-019-0206-9.pdf` \[38] 文中 6 人、记录 9 人。仍按作者人数直接判不一致。

2. **作者解析错误**：`10-11124-JBISRIR-2017-003382.pdf` \[45] 文中 `Favela`、记录 `Garcia-Peña`；`10-3389-fnagi-2017-00044.pdf` \[39] `Helson` vs `Parducci`；`10-3389-fphar-2015-00190.pdf` \[72] 把 `Valdes, J., 3rd, Diaz, L.` 拆错；`10-3389-fncel-2014-00393.pdf` \[65] `Sousa Vde` vs `Sousa`。

3. **题名截断 / 数字误删**：`10-3389-fncel-2014-00393.pdf` \[45] 题名 `...STAT3-Smad1 300`（丢失 `p300` 前缀）、\[74] `...fetal 3`；`10-3389-fnut-2021-718356.pdf` \[138] `...modulator 2`、\[139] `...release 3`。题名比较实际比较的是被截断文本。

4. **页码 / 文章号 / 期刊缩写归一化不足**：`10-17085-apm-24142.pdf` \[10] `738-44` vs `1`（记录页码解析问题）；`10-3389-fnut-2021-718356.pdf` \[141] `1-21` vs `3735`、\[157] `143-54` vs `108-116`、\[188] `1-14` vs `6402`；`10-1186-s12870-020-02660-5.pdf` \[3] `1-16` vs `733`；`10-1093-gigascience-gix083.pdf` \[1] `1-11` vs `14`；`10-1186-s40694-019-0071-z.pdf` \[40] `2340-4` vs `2380-2384`；`10-3389-fgene-2020-566469.pdf` \[26]\[44] 期刊缩写 `Biol` / `Front Agric Sci` 与全称或记录不符。

5. **编码 / Unicode 与 HTML 实体**：`10-3389-fnagi-2017-00044.pdf` \[73] `Noreña` vs `Nore??a`；`10-3389-fgene-2020-566469.pdf` \[26] `Martínez` vs `Martnez`；`10-3389-fgene-2020-566469.pdf` \[44] 题名含 `$lt;sup$gt;` HTML 残留；`10-3389-fncel-2014-00393.pdf` \[45] 题名 `300` 与 `p300`。

6. **DOI 截断**：`10-3389-fncel-2014-00393.pdf` \[26] 文中 `10.1006/dbio.2000` vs 记录 `10.1006/dbio.2000.9962`，仍把截断 DOI 判为不一致。

7. **年份 / 来源 / 第一作者错配**：`10-3389-fnut-2021-718356.pdf` \[212] 1942 vs 2019、\[285] 1983 vs 2009；`10-3389-fphar-2015-00190.pdf` \[1] `Endocrinology 129` vs `Journal of Neurochemistry`、`959-964` vs `87-93`；`10-3389-fpsyg-2023-1176067.pdf` \[150] `14-93` vs `19-43`、\[167] `1-8` vs `100061`。

结论：`citation_metadata` 的误报数量明显下降，但第 16 轮列出的 67 条已知误报并未 “全部消除”，且主要残留仍集中在 P0-5 要解决的三类：作者归一化、页码 / 文章号归一化、外部记录匹配与题名解析。

### 2. reference\_existence（40 篇、2246 条参考文献）



| 指标              | 第 16 轮旧结果                                                                         | 第 17 轮新结果                                                                         | 变化              |
| --------------- | --------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- | --------------- |
| confirmed       | 1（`10-1007-s11912-026-01787-2.pdf` \[17] 跨行 DOI 误报）                               | 0                                                                                 | 旧 confirmed 已消除 |
| suspected       | 35（旧 DOI 不符误报为主）                                                                  | 32（全部 `doi_mismatch`）                                                             | -8.6%           |
| to\_verify      | 483（not\_found 370 / weak\_match 92 / doi\_not\_found 21）                         | 453（not\_found 297 / weak\_match 143 / doi\_not\_found 13）                        | -6.2%           |
| not\_assessable | 180（reference\_parse\_incomplete 82 / source\_error 80 / type\_not\_supported 18） | 377（reference\_parse\_incomplete 348 / type\_not\_supported 25 / source\_error 4） | **+109.4%**     |
| advisory        | 23（cited\_work\_retracted）                                                        | 22                                                                                | 持平              |
| error           | 0                                                                                 | 0                                                                                 | —               |
| 单篇最长耗时          | 642.18s                                                                           | 265.24s                                                                           | -58.7%          |
| 总单篇耗时（40 篇求和）   | 6853.6s                                                                           | 2135.2s                                                                           | -68.8%          |

关键问题：



1. **旧 confirmed 消除**：`10-1007-s11912-026-01787-2.pdf` \[17] 不再报 confirmed（新结果为 0 confirmed）。

2. **旧 suspected 仍有 27/35 复现**，另新增 5 条；32 条 `doi_mismatch` 中：

* `10-1371-journal-pone-0294351.pdf` 14 条：参考文献解析把 `Frontiers in Psychology, 2022`、`Environmental Science and Pollution Research, 2023` 等当成题名（应为文章题名），DOI 记录题名与原文实际文章题名一致，属于解析误报；

* `10-1007-s00500-022-07798-y.pdf` 10 条：把会议名 / 年份或 `pp. 1-5` 当题名，DOI 记录题名对不上；

* 其余 8 条分布在 `10-1186-s40359-023-01398-7.pdf`、`10-1371-journal-pone-0292179.pdf`、`10-1371-journal-pone-0164378.pdf`、`10-1371-journal-pone-0219732.pdf`、`10-1186-s12913-026-14160-7.pdf`；其中 `10-1186-s12913-026-14160-7.pdf` \[8] 经前序核查疑似真实 DOI 串号，需人工核对。

1. **MDPI 参考文献解析回归（本轮最明显退化）**：`reference_parse_incomplete` 从 82 升到 348，其中 317 条集中在 4 篇 MDPI 论文：

   抽检 `10-3390-nano15171329.pdf` 的参考文献可见新解析器把 `title` 置空或填成期刊名 / 年份，把题名字段放到 `venue`，作者列表截断或把题名拼进作者，例如：

   这导致 `_title_usable` 失败，整批 317 条被标为无法自动核验；同时解析器提取到的参考文献总数仍为 2246 条（与旧一致），说明不是源文缺文献，而是字段切分回归。

* `10-3390-nano15171329.pdf`：112 条；

* `10-3390-cancers13143396.pdf`：98 条；

* `10-3390-molecules27123828.pdf`：95 条；

* `10-3390-ijms26146958.pdf`：12 条。

* `ref.title=''`，`venue='Low-temperature preparation of novel stabilized aluminum tit...'`；

* 另一条 `title='Gels 2025, 11, 657'`（应为期刊 / 年卷页，不是题名）；

* 另一条 `authors` 中出现 `'Graça, M.P. Sol–Gel-Synthesized Metal Oxide Nanostructures...'`（题名被并入作者）。

1. **覆盖计数**：summary 文本可见 “已核实 / 待核实 / DOI 指向其他文献 / 已撤稿 / 无法自动核验 / 查询失败”，但 `checks[].details` 仍为 `{}`，未输出结构化四类覆盖计数；`source_error` 从 80 降到 4，但重试次数没有单独统计字段。

### 3. 在线耗时与稳定性



* `citation_metadata` 3 个分片分别耗时 895.3s、632.9s、712.6s（并行墙钟约 14.9 分钟）；`reference_existence` 3 个分片分别耗时 786.3s、851.1s、498.3s（并行墙钟约 14.2 分钟）。

* 相比第 16 轮旧基线（citation 约 42 分钟、reference 约 50 分钟），本轮墙钟约缩短至 1/3；单篇最长耗时也从 657s/642s 降到 462s/265s。

* 但单篇最长仍超过 7 分钟，且本轮 3 分片并行对同一 `data/sources.sqlite` 做在线查询，尚无持久化后台任务、断点续跑、按 DOI 查询粒度缓存复用与显式重试统计，P1-8 仍需要做。

## 五、剩余问题清单（按优先级）



| 编号        | 级别 | 问题                                            | 本轮证据                                                                                                                                                                            | 影响                                                                   | 建议下一步                                                                                                                                  |
| --------- | -- | --------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| R17-P0-1  | 高  | 参考文献字段切分回归（MDPI 格式）                           | `reference_parse_incomplete` 348 条，较旧 82 增加 266；317 条集中在 4 篇 MDPI 论文；`title` 为空 / 为期刊名、题名被并入 `venue`/`authors`                                                                  | 3.4 成参考文献无法在线核验；`reference_existence` 和 `citation_metadata` 的可用性显著下降 | 先修复 `references.py` 中 MDPI 的 “作者列表 — 题名 — 期刊 / 年卷页” 字段切分，补 4 篇样本回归测试；递增 `PARSER_VERSION` 后复跑 `reference_existence`、`citation_metadata` |
| R17-P0-2  | 高  | `citation_metadata` 已知误报仍有 29/67 复现，另有 12 条新增 | 41 suspected / 20 篇；29 条与旧 67 条同文件同引用号同题名；根因含 `et al.` 作者人数、作者解析、题名截断、页码 / 文章号 / 期刊缩写、编码与 DOI 截断                                                                                | P0-5 “67 条误报全部消除” 的 DoD 未达成；用户仍会看到大量疑似                               | 按根因逐项修：作者人数只做 “原文列出的作者” 与 “记录作者子集” 比较；题名保留 `p300`/`-2` 等后缀；页码 `738-44` 归一化；忽略 `et al.` 导致的记录多作者；统一 Unicode/HTML 实体；DOI 跨行拼接            |
| R17-P0-3  | 高  | `reference_existence` DOI 不符仍为解析误报            | 32 条 `doi_mismatch` 中 27 条旧疑似复现；`0294351` 14 条、`07798-y` 10 条均为题名解析成期刊 / 会议名                                                                                                    | 误报集中在少数论文但条数多，且 `doi_mismatch` 属于重要结论                                | 与 R17-P0-1/P0-2 同源处理：题名不可信时不进入 `doi_mismatch` 高置信比较，改为 `reference_parse_incomplete`/ 低置信提示；修字段切分后复测                                    |
| R17-P0-4  | 高  | `numbering` 高置信解析缺失型误报残留                      | broad general 2 条 confirmed：`10-1016-j-mib-2019-10-008.pdf` 图 4、`10-61892-agg202401r.pdf` 表 2；另有非目标集 `表 103-105`、表 66/67、图 45 等 confirmed/suspected                             | 虽然针对性 40 篇已达到 0 confirmed，但泛化集仍有高置信误报，影响 “不再把正常论文判成确定问题” 的目标         | 对 `confirmed` 增加图表题注解析完整性闸门：题注数明显不足 / 正文出现未解析图表号时降级为 `suspected` 或不报；修正上标引用范围（`stable103–105`）不要拼成表号                                   |
| R17-P0-5  | 中高 | 非目标核查项在其它集合上的 confirmed/suspected 噪音          | citation 集 `numeric_accuracy` 5 confirmed、`numbering` 1 confirmed + 4 suspected；reference 集 `result_consistency` 18 suspected；numeric 集 `numbering` 3 confirmed + 6 suspected 等 | 全项运行时会把非目标集的错误混入总结果，干扰评测和用户判断                                        | 把各 check 的 confirmed 闸门统一接 `ctx.parse_warnings`/ 覆盖率；表格合计差异先核对合计行 / 分组行；`result_consistency` 的表格对照降级为 suspected 前先校验表格主题 / 指标是否同一      |
| R17-P0-6  | 中高 | `result_consistency` 文本声明的有效配对覆盖仍低            | 40 篇针对性论文中 29 篇抽到声明、仅 2 篇形成可比对配对；0 findings                                                                                                                                     | 覆盖统计有了，但真正的跨章节结果一致性覆盖仍远不足                                            | 扩充声明对齐的同义指标 / 单位转换 / 分组匹配；增加 “同篇同一数值在 Abstract/Results/Conclusion 出现但上下文指标不同” 的回归样本                                                    |
| R17-P0-7  | 中高 | 在线覆盖计数未结构化，重试统计不完整                            | 在线 `checks[].details` 均为 `{}`；`reference_existence` summary 为文本；`source_error` 4 条可见，但无重试次数 / 退避次数统计                                                                            | 不满足第 16 轮 DoD 第 4 条的 “输出四类覆盖计数、source\_error 重试与统计可见”                | 在 `CheckOutcome.details` 写入 `verified/to_verify/not_assessable/suspected/confirmed/source_error/retry_count`；UI / 报告读取结构化字段            |
| R17-P1-8  | 中高 | 在线核验性能与稳定性仍未专门治理                              | 40 篇 ×2 项并行仍约 14–15 分钟；单篇最长 461.8s；3 分片并发共享 SQLite 缓存且无断点续跑                                                                                                                     | 网页同步等待不可接受，超时 / 重试不可观测                                               | 持久化后台任务 + 进度条；按 DOI / 查询粒度复用缓存；单篇超时上限、退避与重试计数；大参考文献表分批                                                                                 |
| R17-P1-7  | 中高 | 离线解析覆盖率仍偏低                                    | broad general：refs=0 30/140、figs=0 55/140、tables=0 68/140（仅比旧 69 改善 1）、citations=0 52/140；中文 / 扫描 / 双栏题注仍缺                                                                      | 后续检查输入不足，正确论文大量 NA 或提示噪音                                             | 按文档类型建解析回归集；补中英文 / 章节编号 / 双栏 / OCR 题注；把零覆盖作为独立警告展示                                                                                     |
| R17-P1-9  | 中高 | 撤稿真实问题类型无对应检查能力                               | known\_issue 60 篇除 numbering 1 suspected 外 0 findings；ai\_image 离线 140/140 NA                                                                                                   | 对图片重复、数据伪造、论文工厂等真实撤稿原因仍 “看不见”                                        | 明确 UI 能力边界；优先接 AI 图像检测、图像重复、撤稿提醒等；不要用其他项噪音代替                                                                                           |
| R17-P2-10 | 中  | 评测语料与 gold label 仍不足                          | targeted 通知类型 / 错误位置不完整，citation/reference 集无法计算真实召回率                                                                                                                           | 容易把漏报 / 误报归因错                                                        | 建带 gold label 与错误位置的精标集；分别统计解析失败 / 证据不足 / 疑似 / 确认                                                                                      |
| R17-P2-11 | 中  | UI 能力边界、解析警告与误报反馈闭环未做                         | 第 16 轮 DoD 第 5 条未开始；`Finding` 尚无 `parse_quality`/`parse_warnings` 落地（仅在方案中）                                                                                                     | 用户无法区分 “论文问题” 与 “系统没解析好”，也没有误报回归池                                    | 在审查页加证据 / 解析质量摘要、“这是误报” 入口、导出到 `tests/fixtures/r16_regressions/` 的脚本                                                                   |

## 六、下一步建议



1. **先修 R17-P0-1（MDPI 参考文献字段切分）**：这是本轮唯一造成覆盖度明显退化的回归，修复后增量复跑 `reference_existence` 与 `citation_metadata` 在线 40 篇，验证 `reference_parse_incomplete` 从 348 降回接近旧基线（或更低）。

2. **再修 R17-P0-2 / P0-3**：按抽样根因把 `citation_metadata` 29 条复现与 `reference_existence` 27 条复现逐条做成回归测试；目标是 citation 已知 67 条全部消除、reference `doi_mismatch` 的 24 条题名解析误报消失。

3. **收口 R17-P0-4 / P0-5 / P0-6**：给 `numbering` confirmed 加图表解析完整性闸门；给 `result_consistency` 表格对照加主题 / 上下文校验；完成后再复跑 400 篇离线和 40+40 在线。

4. 上述 P0 收口后，再进入 P1-8（在线后台任务 / 缓存 / 超时 / 重试统计）、P1-7（解析覆盖）、P1-9（能力边界）和 P2-10/P2-11（gold 集与 UI 误报反馈）。

5. 所有修复后统一跑：全量 `pytest`、400 篇离线（7 集合）、在线 40+40，并把数字写入下一轮报告。