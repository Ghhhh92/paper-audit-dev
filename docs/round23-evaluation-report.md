# 第 23 轮评测报告：1000 篇泛化论文 + 五类各 200 篇针对性论文

## 1. 结论

- 语料已按要求收齐：泛化集 1000 篇，numbering / numeric_accuracy / result_consistency / citation_metadata / reference_existence 五类针对性集各 200 篇；全程 `PA_LLM_REVIEW=0`，未开启大模型复核。
- 泛化集离线评测修复后 **confirmed 从 121 降到 20（减少 101 条，-83.5%）**，confirmed+suspected 从 358 降到 273（-23.7%）。confirmed 下降来自消除引文方括号、表格合计、表格错位和跨表文字误配等假阳性；suspected 253 条高于修复前 237 条，是因为部分原先的 confirmed 假阳性按保守原则降级为 suspected（例如短参考文献表的引文缺失 93→4 条 confirmed、67 条 suspected），并非新增错误。
- 针对性集离线结果：numbering confirmed 19→12、numeric_accuracy 9→3、result_consistency 25→17、citation_metadata 5→5、reference_existence 86→85；噪声主要下降在 suspected 和其他审查项的误命中上。
- 本轮共修 5 个代码文件，解析器版本从 70 升到 71；`pytest -q tests` 全量 **546 passed**（82.77s）。
- **重要限制**：五类针对性集来自公开更正/撤稿通知，不是逐篇人工金标；尤其 `reference_existence` 200 篇全部是 Retraction 通知（检测的是撤稿状态，不是“参考文献不存在”）。因此不能拿这些数字宣称“真实召回率”。在线评测受外部接口耗时限制，只完成了 `article_status` 45 篇、`citation_metadata` 17 篇的抽样，未完成 200 篇全量。

## 2. 评测口径

- 运行方式：离线模式使用 `Services(pdf_path=path)`，不调用在线文献服务；因此 `citation_metadata`、`reference_existence` 的在线核验在离线模式下必然为 `not_assessable`（仅能从 PDF 文本/本地规则判断的内容会被检查）。
- 状态含义：`confirmed` 为高置信度发现；`suspected` 为疑似、需人工核对；`not_assessable` 为缺少所需能力或在线服务。
- 独立预检与判定边界：泛化集按元数据和文本结构初筛，未做逐篇全文人工审读；针对性集按 Europe PMC 更正/撤稿通知收集，通知可能已与当前 PDF 版本脱节，或只给 DOI、不给具体错误位置。

## 3. 语料与独立预检

### 3.1 泛化集（1000 篇）

- 来源分桶：English/field 534、arXiv 41、Crossref-OA-public 425；覆盖 23 个学科字段（前 12：PLOS 182、BMC 155、Nature 88、Mathematics 60、Economics/Econometrics and Finance 49、arXiv 41、Biochemistry/Genetics and Molecular Biology 34、Earth and Planetary Sciences 34、Arts and Humanities 31、Computer Science 29、Energy 29、Materials Science 29）。
- 类型：article 465、review 11、conference-paper 4、book-chapter 15、study-registration 1、preprint 55、conference-abstract 19、report 2、editorial 1、reference-entry 1、other 1、journal-article 425；语言 en 1000。
- 独立初筛：文本可提取 1000/1000；检测到 References 标题 716/1000；疑似撤稿/更正字样 0/1000。未检测到字样不等于绝无问题；初筛是结构检查，不是金标。

### 3.2 五类针对性集（每类 200 篇）

| 类别 | 来源 r23_new / r18_existing / 额外 | 有通知正文证据 | 有明确更正措辞 | 通知类型 | 预检性质 |
|---|---:|---:|---:|---|---|
| numbering | 145 / 55 / 0 | 122/200 | 25/200 | Correction 200 | 外部已登记更正线索，不是逐篇问题定位 |
| numeric_accuracy | 95 / 100 / 5 | 110/200 | 17/200 | Correction 195、?5 | 同上 |
| result_consistency | 100 / 100 / 0 | 112/200 | 16/200 | Correction 200 | 同上 |
| citation_metadata | 110 / 90 / 0 | 128/200 | 22/200 | Correction 200 | 同上 |
| reference_existence | 122 / 78 / 0 | 112/200 | 不适用 | Retraction 200 | **全部是撤稿通知，不能用于测“参考文献不存在”** |

预检汇总文件：`corpus/r23-eval/precheck_summary.md`。

## 4. 问题清单（基线发现 → 处理状态）

| # | 问题 | 基线证据 | 根因与处理 | 状态 |
|---|---|---|---|---|
| 1 | 数学/区间方括号被当引文 | 泛化集 `numbering.citation_number_missing` confirmed 93 条；含 `[5]`、`[1]`、`[20,44]`、`[63,5 – 437,75]` 等 | `paper_audit/parser/sentences.py` 增加数学/区间方括号过滤与小数逗号端点区间识别；修复后 4 confirmed + 67 suspected | 已修复 |
| 2 | 短参考文献表/极少数已识别编号直接报 confirmed 引文缺失 | appslett-2026-0014 等 refs 只解析到 1–10，却引用 [11]–[30]；泛化 `citation_number_missing` 93 条中不少属此类 | `paper_audit/checks/numbering.py` 对短表高缺失比例、多页论文极少已知编号降级 suspected，保留稀疏已知编号的原有语义 | 已修复（降级仍保留人工提示） |
| 3 | 表格合计误报：空表头、多面板重复累加、父子层级行、括号数字断列、前导零/编号列 | 泛化 `table_total_mismatch` confirmed 10；针对性 numeric 7、numbering 13、result 10 | `paper_audit/checks/numeric_accuracy.py` 重写合计核算：识别无表头首行、遇合计行清零、层级折叠、括号计数、跳过前导零/超长编号；修复后泛化 7、numeric 1、numbering 6、result 7 | 已修复（剩余为人工核对项，含已复核的真实错误如 iaos 表 2、pone-0312802 274 vs 276） |
| 4 | 表格错位文本被当句子，产生 ratio_mismatch | 泛化 confirmed 5 | `numeric_accuracy.py` 新增 `_looks_like_table_sentence`，高数字密度/多组 n/N+% 的表格误拼文本跳过句子检测；泛化 5→1 | 已修复 |
| 5 | `result_consistency.text_table_mismatch` 把大表普通词/人口学分类当模型名与正文误配 | 泛化 suspected 94 条（34 篇）；针对性 numeric 27、numbering 12、citation 20、reference 67 | `paper_audit/checks/result_consistency.py` 增加 `_looks_like_model_label`，仅模型/方法样式行名或 ≤4 行小表参与正文-表格比对；修复后泛化 94→38、numeric 27→8、numbering 12→7、citation 20→4、reference 67→56 | 已修复（剩余 38 条保留 suspected） |
| 6 | 针对性语料本身的信息量不足 | 通知正文覆盖 110–128/200，明确更正措辞仅 16–25/200；reference_existence 全为撤稿通知 | 属语料设计与外部数据可得性限制，不是代码 bug；本轮未伪造金标、未据此宣称召回率 | 未改代码；报告透明披露 |
| 7 | 在线审查项全量评测耗时过高 | 单篇 citation_metadata 约 45s、article_status 约 12s；4 并发下 article_status 45/200 用了约 13.5 分钟，200 篇全量需小时级 | 本轮只做抽样并在报告标注样本量；未改造在线核验缓存/并发策略 | 未修复（留作性能限制） |
| 8 | 残余疑似噪声 | 泛化 `text_claim_mismatch` suspected 24 条不变（如 overweight、year year、coache rated resolve same 等非规范指标）；figure/table/equation_number_missing suspected 77/34/8 条；`value_out_of_bounds` 2 条待核 | 未在本轮收紧 `_result_consistency` 通用指标短语，也未扩大图注解析；全部保留为 suspected 或人工核对提示 | 未修复（残余风险） |
| 9 | 残余 confirmed 项 | 泛化剩余 20 条 confirmed；包括 citation_number_missing 4 条、equation_number_missing 2 条、figure_number_missing 2 条、table_total_mismatch 7 条、ratio_mismatch 1 条、value_out_of_bounds 2 条、text_claim_mismatch 1 条、expression_of_concern 1 条 | 抽样复核显示部分为原文真实问题（如 iaos 合计不一致、pone-0312802 合计差 2），部分仍需人工核对原文，未强行清零 | 未强行改判定 |

## 5. 本轮代码修复

修改文件与规模（相对 `172c03c`，共 5 个文件，+212/-57）：

1. `paper_audit/parser/sentences.py`
   - 新增 `_math_or_interval_bracket`：过滤 `= [5]`、`functor [1]`、`subsets of [4]`、`interval is [20,44]`、`lies in [..]` 等数学/区间方括号；区间关键词只匹配近邻 34 字符，避免误伤中文正文 `[5,7]`。
   - `drop_numeric_intervals` 支持小数逗号+连接号区间 `[63,5 – 437,75]`；纯整数列表仅当两端超过最大编号时剔除，保留 `[5,7]` 等正常引文。
2. `paper_audit/parser/__init__.py`
   - `PARSER_VERSION` 70→71，自动失效旧解析缓存。
3. `paper_audit/checks/numbering.py`
   - `coverage_suspect`：`known<20` 且缺失数 ≥ `max(3, known//2)`，或 `max_missing > 1.5 * max_known` 时降级 suspected。
   - `_missing_status`：新增 `few_known_pdf`（多页论文页数≥5、已知编号≤2、max≤2、缺失≥max+1）降级 suspected；不改变既有 sparse_known 测试语义。
4. `paper_audit/checks/numeric_accuracy.py`
   - 新增 `_looks_like_table_sentence` 跳过表格误拼文本的句子检测。
   - 重写 `_check_table_totals`：按行累计并在合计行清零，识别空表头，支持括号拆分数、跳过前导零/超长编号，新增 `_collapse_hierarchical_rows` 折叠父子层级行。
5. `paper_audit/checks/result_consistency.py`
   - 新增 `_looks_like_model_label`；`_text_vs_table` 仅对模型/方法样式行名（含数字、camelCase、全大写缩写、`-`/`_`/`/`、多词≥2 大写、ours/proposed 等）或 ≤4 行小表进行比对，保留 Male/Female、β 系数等小表回归场景。

验证：`D:\python\python.exe -m pytest -q tests` → **546 passed, 2 warnings in 82.77s**。
单篇抽检：fms `10-1017-fms-2026-10341`、intf `10-1016-j-intf-2025-100349` 的引文误报清零；s12879 表 2、s40249、s41598 合计误报清零；jefa 图 3 由 confirmed 降为 suspected；pone-0312802 保留 274 vs 276 真实差额；iaos 表 2/4/5 保留真实或待核差额；`4/40 (35%)` 真误算保留。

## 6. 修复前后离线评测对比

### 6.1 总体

| 集合 | 篇数 | 修复前 confirmed / suspected | 修复后 confirmed / suspected | 修复后 not_assessable |
|---|---:|---:|---:|---:|
| 泛化 general | 1000 | 121 / 237 | **20 / 253** | 3816 |
| numbering 针对性 | 200 | 19 / 57 | 12 / 52 | 927 |
| numeric_accuracy 针对性 | 200 | 9 / 51 | 3 / 31 | 828 |
| result_consistency 针对性 | 200 | 25 / 32 | 17 / 29 | 859 |
| citation_metadata 针对性（离线） | 200 | 5 / 30 | 5 / 14 | 966 |
| reference_existence 针对性（离线） | 200 | 86 / 92 | 85 / 81 | 842 |

数据来自 `reports/offline_baseline/`（修复前备份）与 `reports/offline/`（修复后重跑）；分析汇总在 `analysis_r23_baseline.json` 与 `analysis_r23.json`。

### 6.2 关键原因变化（泛化集 1000 篇，confirmed / suspected）

| 原因 | 修复前 | 修复后 |
|---|---:|---:|
| numbering.citation_number_missing | 93 / — | 4 / 67 |
| numbering.figure_number_missing | 5 / 74 | 2 / 77 |
| numbering.table_number_missing | 2 / 32 | 0 / 34 |
| numbering.equation_number_missing | 2 / 8 | 2 / 8 |
| numeric_accuracy.table_total_mismatch | 10 / — | 7 / — |
| numeric_accuracy.ratio_mismatch | 5 / — | 1 / — |
| numeric_accuracy.value_out_of_bounds | 2 / — | 2 / — |
| result_consistency.text_table_mismatch | — / 94 | — / 38 |
| result_consistency.text_claim_mismatch | 1 / 24 | 1 / 24 |

### 6.3 针对性集对“本次目标审查项”的命中（修复后）

| 集合 | 目标项 confirmed 篇数 | 目标项 suspected 篇数 | 目标项仅其他结果/无命中 | 说明 |
|---|---:|---:|---:|---|
| numbering | 2 | 16 | 64 other_only / 118 none | 与基线一致；语料为更正通知，无法判断漏报 |
| numeric_accuracy | 2 | 3 | 195 none | 离线可评估但有明显漏检风险，且金标不精确 |
| result_consistency | 1 | 6 | 193 none | 同上 |
| citation_metadata | — | — | 196 other_only / 4 none | 离线 citation_metadata 196/200 `not_assessable` |
| reference_existence | — | — | 198 other_only / 2 none | 离线 reference_existence 198/200 `not_assessable`；离线 article_status 可评估 86/200（85 confirmed 撤稿、1 suspected），其余 114 篇 not_assessable |

## 7. 在线评测完成情况（样本限制）

- `article_status`（reference_existence_200 集合）：4 分片并发跑到 45/200 篇时因外部查询耗时过高（并发下每篇约 30–80 秒）主动停止；已完成部分合并为 `reports/online/article_status_spotcheck`，**45/45 篇 confirmed article_retracted，0 错误、0 not_assessable**。这部分证明在线撤稿核验链路可用，但不代表 200 篇全量完成。
- `citation_metadata`（citation_metadata_200 集合）：按原顺序每 12 篇取 1 篇，共 17 篇在线完整跑完，耗时 296.6s；结果为 **25 条 suspected metadata_mismatch，分布在 14/17 篇，0 confirmed，0 错误，17/17 可评估**。示例：10-3389-fpsyg-2022-940445 的参考文献 6 出现期刊/DOI 不一致，参考文献 9 出现第一作者不一致（也存在作者姓名格式导致的疑似误配，仍需人工核对）。由于 targeted 通知只说明“参考文献有误”而不给具体条目，无法据此计算精确率/召回率。
- `reference_existence` 在线核验：200 篇全量未完成；且该集合 200 篇全部为 Retraction 通知，本身不是“坏参考文献”样本，不能用于评价该审查项对虚假/错误参考文献的发现能力。
- 在线全量评测未完成属于评测时间与外部数据源约束；`run_online_slim.py`、`citation_metadata_manifest_50.json`、`citation_metadata_manifest_17.json`、`analysis_r23.json` 均保留在 `corpus/r23-eval/` 供复核。

## 8. 复现命令

```powershell
$env:PYTHONPATH='D:\program111\论文审查'
$env:PA_LLM_REVIEW='0'
$env:PYTHONIOENCODING='utf-8'
D:\python\python.exe -m pytest -q tests
D:\python\python.exe -u corpus\r23-eval\run_offline_all.py
D:\python\python.exe corpus\r23-eval\analyze_r23.py
# 在线抽样（按需）：
D:\python\python.exe -u corpus\r23-eval\run_online_slim.py cite17
```