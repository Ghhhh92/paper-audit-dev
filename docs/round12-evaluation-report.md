# 第 12 轮真实论文批量评测与问题报告

日期：2026-12-17  
环境：Windows 本地环境，`D:\program111\论文审查`；全程 `PA_LLM_REVIEW=0`（未开启大模型复核）。本轮未修改项目源码、未提交代码。

## 一、评测范围与运行状态

- 泛化集：100 篇（`corpus/r12-broad/pdfs/`，含既有/桌面样本 93 篇 + OpenAlex 新下载多语种 OA 论文 7 篇），离线评测，报告在 `corpus/r12-broad/report-offline/`。
- 针对性集：5 个核查项各 20 篇，共 100 篇（`corpus/r12-targeted/<核查项>/`），五个目录按 SHA256 核对互不重复；报告在 `corpus/r12-targeted/report-<核查项>-{offline,online}/`。
  - `numbering`、`numeric_accuracy`、`result_consistency`：20 篇，离线评测完成。
  - `reference_existence`：20 篇，在线评测完成；其中 `10-1007-s00134-024-07752-6.pdf` 实际是 1 页官方撤稿声明（原文全文在补充材料里，本文件 0 条参考文献），有效全文为 19 篇。
  - `citation_metadata`：20 篇，在线评测完成（0 error，累计 2126.6 秒，平均 106 秒/篇）。
- 说明：泛化集 100 篇仅跑了离线；文献存在性和引用信息两项在泛化集为离线不可评估，在线能力只在针对性文献集中评测。

### 有针对性的 20 篇结果总览

| 测试集 | 模式 | 该核查项输出 |
| --- | --- | --- |
| numbering | 离线 | confirmed 11、advisory 53、not_assessable 88；另有 numeric_accuracy suspected 3 |
| numeric_accuracy | 离线 | numeric_accuracy suspected 1、confirmed 0；numbering confirmed 63（其中 subfigure_missing 58） |
| result_consistency | 离线 | result_consistency suspected 12、confirmed 0；numbering confirmed 13 |
| reference_existence | 在线 | reference_existence confirmed 3、suspected 31、to_verify 509、not_assessable 193、advisory 2；同一批 citation_metadata suspected 251、advisory 41（供排查参考） |
| citation_metadata | 在线 | citation_metadata suspected 123、advisory 135（16 篇有输出，258 条全为 metadata_mismatch）；同批 reference_existence suspected 119、confirmed 2、to_verify 271、not_assessable 87 |

### 泛化集 100 篇离线结果总览

| 核查项 | confirmed | suspected | advisory | not_assessable |
| --- | ---: | ---: | ---: | ---: |
| ai_image | 0 | 0 | 0 | 100 |
| reference_existence | 0 | 0 | 0 | 89 |
| citation_metadata | 0 | 0 | 0 | 89 |
| numbering | 12 | 0 | 52 | 11 |
| numeric_accuracy | 2 | 2 | 0 | 0 |
| result_consistency | 0 | 4 | 0 | 0 |

（合计 361 条 findings；11 篇未识别到参考文献，未生成对应 finding。）

## 二、必须优先解决的问题（P0：高置信误报或核心能力失效）

### 1. numbering：子图/图题解析缺陷产生大量 confirmed 误报

- 在 `numeric_accuracy` 针对性 20 篇中，numbering 给出 **63 条 confirmed**，其中 **58 条是 `subfigure_missing`**，主要集中在两篇 Nature Communications 论文：`10-1038-s41467-025-62050-z.pdf` 29 条、`10-1038-s41467-025-58467-1.pdf` 20 条；另外两篇也有 3、6 条。
- 已人工核对到多处明确误报：
  - `10-1007-s00261-025-05281-4.pdf`：原文图 3 图注为 `a–c Confusion matrices`，解析出的 `subfigures` 只有 `['a']`，系统报 confirmed“图 3 没有子图 c”，提示语还写成“图注中列出的子图为 a–a”。
  - `10-1093-sysbio-syac007.pdf`：原文第 18 页有 `324 Figure 4. Principal component analysis...`，行号 `324` 粘在图题前导致图题未识别，系统 confirmed 报“图 4 不存在”（`doc.figures` 只有 1、2、3、5、6、7、8）。
  - `10-3389-fbioe-2022-945149.pdf`：原文图 7 图注有 `(C and D)`，解析子图只有 `['a','b']`，误报“图 7 没有子图 c”。
  - `10-1038-s41467-025-58467-1.pdf`：图 1 图注实际写到 `From a–h...`，解析只得到 `a–f`，随后把正文里出现的 g、h 等大量子图判成 confirmed 缺失。
- 根因集中在：
  - `paper_audit/parser/objects.py` 的 `SUBFIGURE_RANGE_RE` 要求范围两端都有括号（如 `(a)–(c)`），无法匹配 `a–c` 这类常见写法；
  - `SUBFIGURE_GROUP_RE` 只支持逗号分隔，不支持 `C and D`；图注跨块/截断时后续子图说明未合并进 caption；
  - 图题识别未去掉行首页码/行号（`324 Figure 4...`）；
  - `paper_audit/checks/numbering.py` 的 `_missing_status` 在解析不到图/子图时直接给 confirmed，缺少“图题解析置信度低/子图大量缺失 ⇒ 无法评估”的保护（已有“大量编号不存在”异常只做提示，没有压低结论）。
- 建议：先修子图正则与图题行号清洗；子图缺失/图不存在的 confirmed 必须以“图题本身已完整解析”为前提；解析不到就降级为 not_assessable 并提示可能解析遗漏；用上述 Nature Communications 两篇和 `10-1007-s00261-025-05281-4`、`10-1093-sysbio-syac007` 做成回归用例。

### 2. result_consistency：`text_table_mismatch` 把无关统计量强行配对，针对性集 12 条疑似全部是误报

- `result_consistency` 针对性 20 篇（取自“结果错误/数字更正”类更正声明）只产出 12 条 `text_table_mismatch`（3 篇论文），逐条核对均为错误配对：
  - `10-3389-fpubh-2023-1168745.pdf`：正文中的 `p < 0.05`、`95% CI`、`35%` 被拿去跟表 2 相关系数矩阵对角线上的 `1.000` 比较（3 条）。
  - `10-3389-frai-2026-1891537.pdf`：正文皮尔逊相关 `r = -0.22`、`p = 0.05/0.23/0.48...` 被拿去跟表 4 调节效应模型的 `β(interaction) = -0.07`、`R² = 0.27` 等比较（8 条）。
  - `10-1186-s12966-024-01649-9.pdf`：正文“3 个月孤独感变化 `-0.24 (95% CI -0.34, -0.13)`”被拿去跟表 5 中“Months = 0”的单元格 `0` 比较（1 条）。
- 同时 20 篇更正声明论文中 17 篇完全没有 result_consistency 发现，说明不是“少报一点”，而是既缺语义匹配又几乎抓不到真实更正问题。泛化集里 `existing-real-cureus-retracted-mace.pdf` 的 4 条摘要 vs 表 6 不一致看起来较可信（如 58.6% 对 27.98%），但这只是少数样本。
- 根因：当前只按“正文数字是否在表格某行/列出现”做机械匹配，没有比较量纲/统计量类型（p、CI、r、β、R²、百分比、均值、时间点）、分组/结局/时间条件，也缺少表头层级和跨行表头语义。
- 建议：先加“统计量类型 + 上下文短语 + 单位”匹配过滤；只对明确可绑定的量（同一指标、同一组、同一时间点）做比对；证据不足时不要标疑似；补充表头多行/转置表/相关矩阵的测试，避免把 `p < 0.05` 配到 `1.000` 这种明显错误。

### 3. numeric_accuracy：规则误报和召回不足同时存在

- **已确认误报：**
  - PLOS bullying（`existing-r8-plos-bullying.pdf`）：原文 `A total of 19,888 ... including 5,066 ..., 8,284 ..., 6,538 ...`，系统报 `5 + 066 + 8 + 284 + 6 + 538 ≠ 19`。`SUM_TOTAL_PATTERNS` 与 `_detect_sum` 的整数正则不支持千位逗号，把 `19,888` 拆成 `19` 和 `888`，把 `5,066` 拆成 `5` 和 `066`。
  - Mamba（`existing-en-mamba.pdf`）：表 13 的表头/长度组行 `['', '', '210', '212', '214', ...]` 被当成数据行，触发 accuracy `210` 越界（confirmed）；`_check_table_bounds` 没有跳过前两列为空的分组表头/续行。
  - Cureus（`existing-real-cureus-retracted-mace.pdf`）：`149 (17.24%)` 与总数 864，实算 17.24537%，系统 confirmed 判比例不符；四舍五入/截断边界容差过严。
  - 针对性 numeric 20 篇中唯一一条 suspected 是 `10-1371-journal-pone-0348496.pdf` 的 `20 + 0348496 ≠ 195`：PLOS 页眉 `PLoS One 21(5): e0348496` 混入句子，数字解析把文章编号 `e0348496` 当成计数。
- **召回缺口：** numeric_accuracy 针对性 20 篇均来自“calculation error / miscalculated”等更正声明，系统产出 **0 confirmed、仅 1 suspected（且该 1 条是上面的误报）**；19/20 篇没有任何数值发现。现有检测器只覆盖少数文本表达式（显式比例、计数百分比、增减百分比、简单合计、表格合计/范围/格式），对更正声明里真实的表格统计、实验数值、百分比、复杂合计基本无覆盖。
- 另：泛化集 100 篇里 `value_out_of_bounds` confirmed 1 条（Mamba 上述误报）、`ratio_mismatch` confirmed 1 条（Cureus 边界误报）、`sum_mismatch` suspected 1 条（PLOS 逗号误报）、`ratio_mismatch` suspected 1 条（retracted-food 的 1896/2402 vs 88%，看起来可能是真问题）；整体上“能查到的多为模板化误报，真正数值错误覆盖很低”。

### 4. reference_existence：在线核验大部分落为“待核实/无法自动核验”，针对性撤稿论文几乎抓不到

- `reference_existence` 针对性 20 篇在线结果：738 条 reference_existence findings 中：
  - confirmed 3（0.4%）、suspected 31（4.2%）、advisory 2；
  - **to_verify 509（69%）**：`not_found` 377、`weak_match` 87、`doi_not_found` 45；
  - **not_assessable 193（26%）**：`reference_parse_incomplete` 111、`source_error` 44、`type_not_supported` 38。
- 这些论文均来自官方撤稿/更正声明明确涉及“不存在/编造/错误参考文献”的论文（港大 fertility、PLOS ONE 0298220、AJRA/Springer/MDPI 等），但：
  - 有效 19 篇中 12 篇没有出现任何 confirmed 或 suspected；
  - 全部 3 条 confirmed 和多数 suspected 集中在 1 篇 `10-1007-s11306-025-02229-z.pdf`（DOI 指向另一篇文献，如 [39]、[115]、[150]、[165] 等，属于真阳性线索）；
  - 其余论文的编造/错误参考文献大量落在“待核实（高风险）”或“无法自动核验”，产品默认结论没有把它们升级成“疑似问题”，用户在前端看到的仍是海量无法确认或待核实条目，实际可用性差。
- 其他问题：
  - `source_error` 44 条（约 6%）说明在线查询仍有稳定性问题（限流/超时后未恢复为确定结论）；`reference_parse_incomplete` 111 条说明解析器仍丢题名/作者/DOI 等关键字段，导致根本无法核验；`type_not_supported` 38 条说明图书/报告/非期刊类型覆盖不足。
  - 性能：20 篇在线评测在 workers=2 下累计 2949 秒（均 147 秒/篇，最大 348 秒），墙钟约 25 分钟；`data/sources.sqlite` 从约 174MB 增长到 500MB 以上。在线核验当前不适合交互式逐篇等待，也不适合直接堆到 100 篇批量。
- 建议：把 `fabrication_risk=high` 的待核实提升为“疑似编造·重点核对”可操作分组/可升级 suspected 的规则（至少针对撤稿论文、引言/参考文献特征），并批量导出；补全引用解析和 source_error 重试/缓存策略；把在线校验拆成快速/深度两档，避免单篇审查被 100+ 条文献的网络查询拖到 2–6 分钟。

### 5. citation_metadata：作者字段计数和团体作者/标题切分造成大面积误报

- `citation_metadata` 针对性 20 篇（取自“错误引用/错误参考文献”更正声明论文）在线结果：**suspected 123 + advisory 135 = 258 条 metadata_mismatch**，16/20 篇有输出；其中 `10-3390-cells9102277.pdf` 43 条 suspected、`10-3390-ijms27041848.pdf` 44 条 suspected。20 篇共解析出 847 条参考文献，但其中 6 篇参考文献数 ≤1（3 篇为 0），尤其 `10-1186-s12879-024-10271-w.pdf`（21 页仅 1 条）、`10-1186-s40359-025-03166-1.pdf`（12 页 0 条）、`10-3389-fmicb-2025-1682456.pdf`（15 页 1 条）、`10-3389-fnhum-2025-1613084.pdf`（20 页 1 条），明显是参考文献解析失败，这些论文的参考文献根本没有进入比对。
- 在另一批 `reference_existence` 在线 20 篇上，citation_metadata 也产生 **251 suspected + 41 advisory**（17 篇有输出）。两批结果中大量误报来自同一组根因：
  - `10-3390-foods14162810.pdf` 参考文献 [6] 原文只有两位作者 `Kaim, U.; Labus, K.`，但 `ref.authors` 被存成 `['Kaim','U.','Labus','K.']`（名和姓拆成独立元素），系统比较“文中 4 人 vs 记录 2 人”后报 suspected；[2] 的 6 位作者被计成 12 人。
  - 针对性集 `10-3390-cells9102277.pdf` [8] 7 位作者被计成 14 人（`文中 14 人 vs 记录 7 人`）；[12] 4 位作者计成 8 人；[15] 2 位作者计成 4 人。[13] 还把期刊名 `Trends Neurosci` 当作题名，导致题名不一致。`10-3390-ijms27041848.pdf` 的 [1]、[11]、[12]、[18] 等也都是作者数翻倍（7→14、9→19、7→14、6→12）；[9] 则把 2022 年原论文匹配到 2025 年“plain language summary”版本，同时报题名/年份/来源不一致；[2] 的短题名 `Breast cancer` 匹配到另一本书章节。
  - 同篇 `10-3390-foods14162810.pdf` [3] 原文题名完整为 `A review of the state of sweeteners science: ... Stevia rebaudiana and Siraitia grosvenorii into the spotlight`，解析出的 `ref.title` 只有冒号后的 `Stevia rebaudiana and ... spotlight`，与外部完整题名比对报题名不一致。
  - [12]、[16]、[19]、[25] 是 EFSA 团体作者（`EFSA Panel on ...`），被拆成 2–3 个人名，与 Crossref 记录里的个人作者/另一份 EFSA 意见比较后报第一作者、作者人数、题名不一致；[25] 外部记录还匹配到了另一份 erythritol 意见，属于检索记录选错。
  - `10-1007-s40199-025-00580-z.pdf` 的 [14]、[16] 是 COPE 网页指南/论坛，文中 2017/2018，外部记录 2013，系统只按记录年份报 suspected；这种网页/委员会文件应跳过严格年份比对。
- 结论：当前 citation_metadata 的输出规模（单个集 123–251 条 suspected）并不代表发现了同等数量的引用错误，主要来自作者表示方式（surname/given 拆分计数）、团体作者、副标题/题名切分、错误版本/记录匹配和网页记录年份差异；需要先修数据模型和比对边界，否则前端会被“疑似问题”淹没。
- 建议：`Reference.authors` 改为保存完整姓名/显式人数（或提供 `author_count()` 正确计数）；作者比较优先使用完整字符串与姓氏归一化，不把名/姓 token 当人数；识别团体作者（Panel/Committee/Organization/EFSA 等）后跳过或特殊比对；题名解析保留完整题名，匹配时允许副标题差异；只在天/年份等版本字段明确时不比年份，网页/标准/委员会记录跳过严格年份和作者人数比对。

### 6. PDF 解析与版面：扫描/空页静默通过、多语种盲区、页眉页脚污染

- `desktop-16_体育学_校园足球.pdf`（684KB）PyMuPDF 打开为 0 页，评测结果 `pages=0` 但 `error` 为空，系统按正常结束处理，并输出“未识别到参考文献/正文句子/章节标题”等普通异常；用户可能误以为已审查完。应在 `parse_pdf` 层对 0 页/不可渲染 PDF 抛出明确错误并让 UI 显示“解析失败”。
- 泛化集 100 篇：11 篇未识别参考文献、5 篇未识别章节标题、21 篇表格数为 0、34 篇出现“存在超长句子（可能混入表格或页眉）”、9 篇次出现“表 X 未解析出内容”；29 篇 references>0 但 citations=0（部分是作者-年份制正常现象，但需逐类确认解析覆盖）。
- 多语种盲区：OpenAlex 新下载 7 篇 OA 中 6 篇 `references=0`，5 篇中 3 篇 `headings=0`；例如 81 页希腊语论文 `openalex-oa-10-26257-heal-duth-10615.pdf` 只切出 25 句、refs=0；西语/葡语/希腊语/日语/芬兰语等论文无法识别 `Referencias`、`Referências`、`Βιβλιογραφία`、`Lähteet` 等标题。`parser/regions.py` 的 `REFERENCES_RE` 和章节标题正则目前只覆盖英文/中文。
- 范围类提及被放大成大量 confirmed：`existing-en-instructgpt.pdf` 正文一处 `Table 14-25` 被 `_expand_range` 展开为 11 条 `table_number_missing` confirmed（表 15–25），同一篇 `anomalies` 已提示“大量编号不存在（可能是解析问题）”，但未降低结论/合并输出；`existing-en-gpt3.pdf` 的 `Table 3.16` 实际是论文自身把 Figure 3.16 写错，属于真阳性，需与范围误报区分处理。
- 建议：0 页失败显式报错；解析前去除行号/页眉页脚；扩展多语种章节/参考文献标题词典；范围提及 `Table 14-25` 合并为 1 条并先检查是否大范围缺表，再决定 confirmed/不可评估；表格解析空表/置信度低时不要基于它做 confirmed 结论。

## 三、通用与产品层面问题（P1/P2）

1. **在线文献核验性能与缓存**：两批在线 40 篇总耗时约 43 分钟（workers=2）：reference_existence 批 20 篇累计 2949 秒（平均 147 秒/篇，最大 348 秒，墙钟约 25 分钟）；citation_metadata 批 20 篇累计 2127 秒（平均 106 秒/篇，最大 464 秒，墙钟约 18 分钟）。`sources.sqlite` 已超过 600MB；缓存未分片且并发进程同时写同一 SQLite，存在锁竞争风险。建议按论文/来源分库或 WAL + 批量预取，查询结果分层缓存，前端展示队列进度。
2. **ai_image 功能在评测中完全未启用**：泛化集 100 篇和针对性集离线结果全部 `not_assessable`（`forensics_not_configured`），本次无法评估其准确率；若作为正式六项核查之一，需要在无外部 forensic 服务时明确显示“未配置”而不是混在正常评分里。
3. **reference_not_cited 等 advisory 噪声**：泛化集 `reference_not_cited` 49 条集中在 `existing-ai-halluc-ref-hk-fertility.pdf` 27 条、`existing-en-vit.pdf` 3 条等；作者名解析/作者-年份引用识别不足时容易把真实引用判成“未被引用”。建议只对编号制参考文献表开启该提示，或先提升作者名/年份匹配。
4. **评测集/可重复性限制**：
   - `reference_existence` 20 篇里 1 篇实际为 1 页撤稿声明（原论文在补充材料），有效全文 19 篇；后续应替换为完整 PDF 或把该 PDF 替换为原文补充材料。
   - `numeric_accuracy`、`result_consistency`、`citation_metadata` 的 manifest 中部分 `orig_doi` 由 OpenAlex 标题匹配补出，存在匹配到其他论文的情况（如 `10-3390-plants12051045` 被写成其他 DOI），后续引用证据时应优先使用文件名/标题并修复 manifest。
   - 泛化集 100 篇本轮只跑离线，文献存在性/引用信息/图像核查未在泛化集做在线评测；因此上述在线问题来自 20 篇针对性文献集，泛化在线精度尚未量化。

## 四、建议修复顺序

1. 先修 **numbering 子图/图题误报**（影响 confirmed 数量最大，且已有明确正则根因）。
2. 修 **numeric_accuracy 千位逗号、页眉编号、表头行、四舍五入边界**，并补真实数值错误测试；同时改 **result_consistency 统计量语义匹配**，先消除 12 条明显误配。
3. 修 **citation_metadata 作者人数/团体作者/完整题名**，否则 251 条疑似大部分是噪声。
4. 调整 **reference_existence 风险分层/待核实升级策略**，补解析与在线稳定性，再做性能优化。
5. 最后处理 PDF 0 页报错、多语种标题、页眉页脚清洗、范围提及合并与评测集修订。