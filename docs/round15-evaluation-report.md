# 第 15 轮真实论文评测报告

- 评测时间：2026-12-17
- 评测配置：全程 `PA_LLM_REVIEW=0`（不开大模型复核）
- 代码版本：提交 `a86665d`，`PARSER_VERSION = 53`
- 语料根目录：`corpus/r15-eval/`

## 一、语料构成

### 1. 泛化集（100 篇）

目录：`corpus/r15-eval/broad100/pdfs/`，清单：`corpus/r15-eval/broad100_manifest.json`。

- 100 篇，按 30+ 主题从 OpenAlex 检索下载，并补充法语、俄语、韩语论文；排除此前 `corpus` 中已有 PDF 的 SHA256 与 DOI。
- 语种：en 69、zh 8、es 5、pt 4、de 3、it 3、fr 3、ru 2、ko 2、ja 1。
- 覆盖 33 个主题/学科类别；页数至少 2 页，包含少量 2–3 页短文。

### 2. 针对性集（5 类 × 20 篇）

目录：`corpus/r15-eval/targeted/<核查项>/`，每类 20 篇，共 100 篇，类别间无重复。

| 核查项 | 数量 | 选文依据 |
|---|---:|---|
| numbering（文中编号对应） | 20 | Europe PMC 的 correction/retraction 记录关联原论文 |
| numeric_accuracy（数值计算准确性） | 20 | 同上 |
| result_consistency（实验结果前后一致性） | 20 | 同上 |
| citation_metadata（引用信息准确性） | 20 | 同上；替换过 1 篇 Correction 短文为原论文 |
| reference_existence（参考文献真实性） | 20 | Crossref Retraction Watch 数据库，Reason 含 paper mill / referencing / attribution 等，筛选开放获取原论文；16 篇含 paper mill，4 篇含 referencing |

说明：针对性集是“与 correction/retraction 相关、可能含问题的论文”，不是“经人工确认一定存在对应核查项错误”的 ground truth。撤稿原因可能是数据造假、图像问题等，未必能由对应自动核查项发现。

## 二、评测结果总览

| 集合 | 模式 | 篇数/完成 | 耗时 | 主要命中 |
|---|---|---:|---:|---|
| 泛化 100 篇 | 离线 | 100/100 | 71.7s | confirmed 11 / suspected 9（涉及 9 篇） |
| numbering | 离线 | 20/20 | 39.6s | numbering confirmed 158；5/20 有编号类确认或疑似；145 条来自同一篇表格区间误报 |
| numeric_accuracy | 离线 | 20/20 | 32.5s | numeric_accuracy 本身 0 confirmed / 11 suspected（2/20） |
| result_consistency | 离线 | 20/20 | 37.2s | result_consistency 本身 0 confirmed / 8 suspected（5/20） |
| citation_metadata | 在线 | 20/20 | 537.1s（二次运行） | citation_metadata 0 confirmed / 80 suspected（9/20）、advisory 319；4 篇参考文献解析为 0 |
| reference_existence | 在线 | 20/20 | 314.3s（二次运行） | 1 confirmed + 7 suspected（8/20）；to_verify 131；not_assessable 82；source_error 1（首轮 180） |

全部 200 篇处理结束均无 fatal error；离线评测速度稳定，在线评测受网络与并发影响很大。

## 三、泛化集 100 篇（离线）

- 总览：0 fatal error；解析出 4217 条参考文献、2281 条正文引用、222 个图、172 个表、21666 个句子。
- findings 共 944 条：confirmed 11、suspected 9、to_verify 0、advisory 445、not_assessable 479。
- 仅 9/100 篇有 confirmed 或 suspected；且 confirmed 主要集中在 5 篇，多数可复核为解析问题导致的误报，而不是论文本身错误。

确认/疑似涉及的文件：

- `r15-10-1017-s1742170513000318.pdf`：1 条 confirmed；异常清单同时提示“表 2、表 4 未解析出内容、大量编号不存在”，疑似表格解析缺失引发。
- `r15-10-1086-303817.pdf`：4 条 confirmed（图表编号）；正文存在 Table 6A、Figure 1 等，但解析 tables 标签为 `1–5、7`、figures 为 `2、3`；同时 refs=111、citations=1（作者-年份引用基本未识别）。
- `r15-10-1186-s12981-020-00307-x.pdf`：3 条 confirmed；其中 1 条 table 2 缺失（解析 tables 仅 `1、3`，正文有 Table 2），另 2 条 ratio_mismatch（299/455 显示 64.9% vs 实际 65.7%；78/455 显示 17.4% vs 实际 17.1%）需要人工确认是原文错误还是抽取误差。
- `r15-10-13276-j-issn-2097-1656-2024-07-014.pdf`：2 条 confirmed；同篇 references=0（citations=39），明显漏解析。
- `r15-10-5937-jmma1901067t.pdf`：1 条 confirmed；同篇 references=0（citations=180），明显漏解析。

泛化集暴露的其它明显解析异常：

- references=0 的共 16 篇；其中多篇长文明显存在参考文献区或大量正文引用：`s12955-014-0172-6`（9 页，citations=51）、`s1214-24-sts923`（26 页，citations=434）、`13276-...`（8 页，citations=39）、`jmma1901067t`（13 页，citations=180），以及至少 6 篇明明检测到 References 标题但未抽出条目（如 `revmodphys-95-045005`、`1149-1-1462037` 等）。
- 法文 22 页综述 `10-1186-1750-1172-4-3.pdf` 有 293 条参考文献，只解析出 10 条，导致 209 条 citation_number_missing、212 条 not_assessable。
- 作者-年份引用未识别：`10-1086-303817.pdf` 有 111 条 refs、citations=1；全泛化集 `reference_not_cited` 类 advisory 共 441 条，分布在 32 篇，大部分属于这类系统性噪音。
- 俄语 `10-18334-et-12-12-124416.pdf`、`10-18334-et-13-3-124789.pdf` 首页可提取 3901/2463 字符俄语文本，但解析 sentences=0、headings=0、references=0。

## 四、针对性集逐项结果

### 1. numbering（20 篇，离线）

- numbering 核查项：confirmed 158、advisory 23，无 suspected；5/20 篇有 confirmed，其余 15/20 篇没有编号类命中。
- confirmed 中 145 条来自同一篇 `10-1186-s13054-020-03311-9.pdf`：该文 refs=6，但解析出 43 条 citation（labels 最大到 870），上下文是表格心率/血压范围（如 `72 [64–95] 76 [59–97]`），被当成文献引用区间展开，全部报 `citation_number_missing`。
- 根因确定在 `paper_audit/parser/sentences.py`：
  - 第 53 行把 `table` 块也纳入引用扫描；
  - `CITATION_RE` 接受 `[a–b]`/`[a-b]`；
  - `drop_numeric_intervals` 只过滤“两个编号、逗号/分号分隔、且都大于最大文献编号 1.5 倍”的区间，无法过滤表格中 `[64–95]` 这类 ≤ 参考文献上限的范围；
  - `_citation_labels` 最多允许 60 个 label，大区间展开后仍保留前 60 个。
- 次要命中：figure_number_missing / table_number_missing / subfigure_missing 也属编号类 confirmed，但同样混有图表标题抽取遗漏的问题。
- 同时在 numbering 集里还产生 9 条 result_consistency 疑似、4 条 numeric 疑似，属于跨项噪音。

### 2. numeric_accuracy（20 篇，离线）

- numeric_accuracy 核查项本身：0 confirmed、11 suspected，仅 2/20 篇命中。
  - `10-1007-s40620-019-00656-5.pdf`：10 条 ratio_mismatch（疑似把表格不同列/不同分母的数字错配）。
  - `10-1007-s40120-022-00326-y.pdf`：1 条 sum_mismatch（4+2+6+3≠12）。
- 其余 18/20 篇没有 numeric_accuracy 类 finding。
- 该报告的 67 条 confirmed 全部来自 numbering 核查项（citation_number_missing 65 等），不是数值计算命中。
- 同批还产生 16 条 result_consistency 疑似，跨项噪音明显。
- 结论：数值核查的覆盖率和定位能力都偏弱；另外该集合按撤稿/更正记录选文，未必都含可自动检测的算术错误。

### 3. result_consistency（20 篇，离线）

- result_consistency 核查项本身：0 confirmed、8 suspected，仅 5/20 篇命中；15/20 未给出相关 finding。
- 典型问题（疑似）：
  - `10-3389-fnrgo-2022-1082901.pdf`：4 条，把正文均值 8.21 与表格 SD 1.67 这类不同统计量比较，或把正文百分比与计数 0/127 直接比较。
  - 其余 4 篇各 1 条。
- 该报告 12 条 confirmed 来自 numbering（10 条）和 numeric_accuracy（2 条 ratio_mismatch），不是结果一致性命中。
- 根因：当前文本-表格匹配主要靠数字和局部词语匹配，缺少列头、单位、统计量类型（计数/百分比/均值/SD）绑定，容易把不同列、不同统计量错配；反过来真正需要语义/单位判断的错误又检不出。

### 4. citation_metadata（20 篇，在线）

- 首轮（与 reference_existence 并行、共 8 workers）：20/20 完成，1425.2s；citation_metadata 0 confirmed、71 suspected（metadata_mismatch），248 条 advisory；同批 reference_existence 出现 293 条 source_error；单篇最慢 1183s（约 20 分钟）。
- 首轮 4 篇完全没有解析出参考文献（refs=0），但均有 26–39 条引用：`s12870-018-1514-z`（12 页）、`s13104-023-06642-2`（7 页）、`s40560-019-0389-x`（6 页）、`s40734-019-0077-y`（8 页）。
- 抽查这 4 篇 BMC PDF：页尾有完整编号参考文献，但解析结果 headings 为空、references=0，参考文献被切成一一行短句（如作者、刊名、年份分成多条句子）。属于参考文献区标题识别失败 + 行级碎片切分问题，不是论文没有参考文献。
- 二次运行（暖 SQLite 缓存、workers=2）：20/20 完成，537.1s；source_error 293 → 22；citation_metadata 0 confirmed、80 suspected（分布在 9/20 篇）、319 条 advisory；另有 4/20 篇只有 advisory，4/20 篇 refs=0 无法评估引用信息，3/20 篇解析出参考文献但未产生 citation_metadata finding。二次运行总 findings 813 条：confirmed 13（均来自其它核查项）、suspected 86、to_verify 163、advisory 350、not_assessable 201。
- 80 条 suspected（metadata_mismatch）高度集中：`10-1038-s41598-024-60340-y.pdf` 42 条、`10-1007-s12223-022-01030-y.pdf` 18 条、`10-1007-978-3-031-35139-6-9.pdf` 11 条，其余 9 条分布在 6 篇；同时 319 条 advisory 中 252 条来自 `10-1186-s12959-019-0194-8.pdf` 一篇。单篇上百条 advisory 更需要人工抽查是否属于参考文献条目解析偏差或外部元数据匹配口径问题，不能直接视为大量真实引用错误。
- 其余观察：慢请求仍明显（单篇 212.7s、197.8s、145.1s），22 条 source_error 仍未消除。

### 5. reference_existence（20 篇，在线）

- 首轮（与 citation 并行、8 workers）：20/20 完成，817.7s；reference_existence 1 confirmed（doi_mismatch，`10-3389-fenvs-2022-959563.pdf` 参考文献[34]）、4 suspected doi_mismatch；to_verify 74；not_assessable 259（其中 source_error 180、reference_parse_incomplete 72、type_not_supported 7）；advisory cited_work_retracted 14。
- 二次重跑（暖 SQLite 缓存、workers=2、其他条件不变）：20/20，314.3s；source_error 180 → 1；to_verify 64 → 131；suspected doi_mismatch 4 → 7；confirmed 保持 1；not_assessable 259 → 82（其中 reference_parse_incomplete 72、type_not_supported 8、doi_not_in_crossref 1、source_error 1）；advisory cited_work_retracted 14 → 20。
- 二次运行后 reference_existence 结果：confirmed 1、suspected 7、to_verify 131、advisory 20、not_assessable 82；8/20 篇有 confirmed 或 suspected，19/20 篇有 to_verify 或以上；1 篇无任何 reference_existence finding。
- 该项本身 241 条 findings 的 reason 分布：not_found 103、reference_parse_incomplete 72、cited_work_retracted 20、weak_match 17、doi_not_found 11、doi_mismatch 8、type_not_supported 8、doi_not_in_crossref 1、source_error 1。
- `not_found` 103 集中在多篇 Frontiers 论文（`fenvs-839994` 16、`fenvs-959563` 16、`fenvs-912479` 9、`fpsyg-999111` 9 等）。抽查发现两类解析污染：
  - 参考文献区末尾把 `Publisher's Note`、`Copyright © ...` 当成 3 条参考文献（`fenvs-959563` 的第 68–70 条），自然查不到；
  - 双栏版式中正文列内容被拼进参考文献（`fenvs-839994` 的第 5、6 条是正文句子），导致标题/作者错误、无法匹配。
  - 同时，该集合 20 篇有 19 篇 citations=0（Frontiers 使用作者-年份引用 `(Efremova et al., 2017)`，引擎只认 `[n]`），说明这批论文的引用抽取、引用对应类核查基本失效。
- `reference_parse_incomplete` 72 条集中在 `10-1007-s11082-023-05923-1.pdf`（20）、`s11082-024-06310-0.pdf`（16）、`s11082-022-03867-6.pdf`（13）等：解析出的参考文献字段不完整（无 DOI、无作者等），说明参考文献条目切分/字段抽取仍不稳。
- `cited_work_retracted` 20 条 advisory 是引用了已撤稿文献的提示，与撤稿集合背景一致，属于有意义的提示而非错误。

## 五、项目仍存在的主要问题（按影响排序）

1. **参考文献区解析在多种常见版式上失效（高优先级）**
   - BMC 版式：4 篇 citation 针对性论文 + 泛化集多篇（`s12955`、`s1214`、`s13063`、`s12935` 等）references=0，而正文 citations 达 20–434；解析结果无 headings，参考文献被切成一行行碎片。
   - Frontiers 双栏版式：参考文献区串入正文列，且把 Publisher's Note / Copyright 纳入参考文献；`reference_parse_incomplete` 高发。
   - 其它：检测到 References 标题但抽不出条目（泛化集至少 6 篇）；法文综述 293 条只抽出 10 条。
   - 影响：参考文献真实性、引用信息准确性、编号对应、reference_not_cited 全部连带失真。

2. **作者-年份引用完全未识别（高优先级）**
   - `sentences.py` 的 `CITATION_RE` 只匹配 `[n]` / `[n,m]`；Frontiers 等作者-年份格式（`(Wang et al., 2008)`）全部漏掉。
   - 直接后果：reference_existence 目标集 19/20 篇 citations=0；泛化集 `10-1086-303817` citations=1（refs=111）；泛化集 `reference_not_cited` advisory 441 条覆盖 32 篇，绝大多数是噪音。

3. **表格数值区间被误当成文献引用区间（高优先级）**
   - `build_sentences` 第 53 行显式扫描 `table` 块；`CITATION_RE` 支持 `[64–95]` 这类区间；`drop_numeric_intervals` 只处理逗号/分号且只过滤超出最大文献编号 1.5 倍的区间。
   - 直接后果：单篇 `s13054-020-03311-9.pdf` 产生 145 条 confirmed `citation_number_missing`，把编号对应核查的 confirmed 精度拉垮；numeric 集合中同类 65 条。
   - 修复方向：表格块不要按正文引用解析；区间引用过滤同时支持 `-`/`–`/`—`/`~`，并结合参考文献最大编号、上下文（表格行/数字量纲）过滤，而不是固定 1.5 倍阈值。

4. **图/表编号与图表标题抽取不完整（高优先级）**
   - `10-1086-303817` 存在 Table 6A 但 tables 标签为 `1–5、7`，Figure 1 未入 figures；`s12981-020-00307-x` 有 Table 2 但解析 tables 仅 `1、3`；泛化集多条 confirmed `figure_number_missing`/`table_number_missing` 多属此类误报。
   - 疑似没有把 `6A` 之类子编号归并到基础编号 6，也未从正文/表题兜底确认编号存在。
   - 影响：编号对应核查误报为主，且用户无法区分“真缺编号”与“解析漏了”。

5. **数值与结果一致性核查缺少表格结构上下文（中高优先级）**
   - numeric_accuracy 仅 2/20 命中，result_consistency 仅 5/20 命中，且 0 confirmed；同时出现把正文百分比与表中计数比、均值与 SD 比、不同列/分母错配的问题（10 条 ratio_mismatch 集中一篇、4 条 text_table 疑似错的 `fnrgo-2022-1082901`）。
   - 需要把比较绑定到表头列名、单位、统计量类型（count/percent/mean/SD）和分母；当类型不兼容时不要报疑似，改为 not_assessable；同时补强数值计算场景（如和校验）。

6. **在线核查并发稳定性与耗时（中高优先级）**
   - 同一 reference_existence 集合：8 workers 并发首轮 source_error 180；暖缓存 + 2 workers 重跑 source_error 1，且耗时从 817.7s 降到 314.3s。
   - 说明网络失败/限流重试不足，且高并发会自伤；citation_metadata 首轮也出现 293 条 source_error，单篇最慢 1183s（约 20 分钟），20 篇总耗时 1425.2s；二次降到 workers=2 并利用缓存后耗时 537.1s、source_error 降到 22，但仍有个别请求耗时 200s 以上。
   - 建议：在线步骤加指数退避重试与单请求超时、失败原因分类、默认并发降到 2、把成功响应缓存；避免用户等待过久或把网络错误显示成“无法评估”。

7. **非拉丁/多语言解析覆盖不足（中优先级）**
   - 2 篇俄语 PDF 有可提取文本但 sentences/headings/references 全为 0；法文综述参考文献只抽出 10/293。
   - 需要确认语种过滤、字体/连字规范化与短行合并逻辑。

8. **低置信命中大量进入待核实/提示，缺少优先级聚合（中优先级）**
   - 泛化集 advisory 445 + not_assessable 479，占总 findings 的 97.9%；reference_existence 待核实 131 条中 103 条 not_found，包含非 DOI 中文文献/书籍/网页、解析污染条目与可能真实问题，当前未做区分。
   - 建议把“条目解析不完整/正文污染/非 DOI 类型/真正查不到”分开，前端只优先展示有定位意义的结果。

## 六、结论

- 本轮按要求完成 100 篇泛化论文 + 5 个核查项各 20 篇针对性论文的真实评测，全程未开大模型复核，所有运行均完成且无 fatal error。
- 当前最主要的短板不是漏报某一类论文错误，而是**解析层**：参考文献区切分（BMC/Frontiers/法文）、作者-年份引用、表格区间误当引用、图表标题编号抽取，这四类问题同时造成大面积“无法评估”和 confirmed 误报，是下一轮修复的最高优先级。
- 数值计算、结果一致性两项的规则匹配还缺少表格列头/单位/统计量语义绑定；在线核查需降低并发并补重试。
- 本轮未修改源码、未提交 git；评测 PDF、缓存与报告均位于 `corpus/r15-eval/` 下（不纳入版本库）。

## 七、修复与复测（第 15 轮后续）

修复后将 `PARSER_VERSION` 从 53 递增到 56，离线复测报告位于 `corpus/r15-eval/fix-check2/report-*-offline/`（全程 `PA_LLM_REVIEW=0`）。

### 已修复

1. **参考文献区标题与边界**（`parser/regions.py`）：
   - 参考文献标题判断提前到脚注判断之前，修复 BMC 等小字号页底 References 被当脚注吞掉的问题；
   - 支持 `【参考文献】`、`References.`、`6. Reference list:`、`References and Notes` 等标题变体，并允许位于版面图区域内的独立 References 标题行；
   - 参考文献区字号小于正文时，遇到同字号正文行退出并回到正文区；新增 `Publisher's Note`、`Copyright ©`、`Creative Commons`、`Conflict of Interest`、`Competing Interests`、`Data Availability`、`Author Contributions`、`Consent for Publication` 等文末声明边界。
2. **图表子编号**（`parser/regions.py`、`checks/numbering.py`）：
   - 图/表题注支持字母后缀（`FIG. 1a`、`TABLE 6A/6B/6C`）；
   - 正文“图 1”“表 6”按基础编号匹配 `1a/1b`、`6A/6B/6C`，同时保留精确匹配优先。
3. **表格数值区间误当引用**（`parser/sentences.py`）：
   - 表格块中纯数值区间直接跳过；
   - `drop_numeric_intervals` 支持 `,`/`，`/`;`/`；`/`-`/`–`/`—`/`~` 分隔的区间，只要两个端点都大于参考文献最大编号就丢弃，不再使用固定 1.5 倍阈值。
4. **紧邻长行误合并**（`parser/layout.py`）：两行都较长且垂直中心错开时不再并成一行，恢复 `10-1086-303817.pdf` 页顶 FIG. 4 图注。
5. **在线核验稳定性**（`checks/_crossref.py`、`checks/citation_metadata.py`、`checks/reference_existence.py`、`config/checks.yaml`）：
   - 连接重置、超时、代理/SSL 等瞬时网络异常最多重试 4 次，指数退避 1→2→4→8 秒（上限 30 秒）；
   - 在线文献核验默认并发和 `config/checks.yaml` 中的并发均降到 2，`resolve_all` 上限降到 4。
6. **新增回归测试**：`tests/test_round15_false_positive_fixes.py` 6 项、`tests/test_crossref_resilience.py` 增加瞬时网络错误重试 1 项。

### 离线复测对比

| 集合 | 参考文献数（旧→新） | refs=0 篇数（旧→新） | confirmed 总数（旧→新） | suspected 总数（旧→新） |
|---|---:|---:|---:|---:|
| 泛化 100 篇 | 4217 → 4803 | 16 → 9 | 11 → 8 | 9 → 9 |
| numbering | 1095 → 1192 | 2 → 0 | 158 → 17 | 13 → 13 |
| numeric_accuracy | 633 → 752 | 5 → 2 | 67 → 2 | 27 → 27 |
| result_consistency | 805 → 950 | 3 → 0 | 12 → 12 | 8 → 8 |
| citation_metadata | 1187 → 1299 | 4 → 0 | —（离线无法核验） | — |
| reference_existence | 735 → 766 | 0 → 0 | —（离线无法核验） | — |

补充说明：

- 泛化集 `not_assessable` 479 → 402；`advisory` 445 → 468，增量主要来自解析出更多参考文献后产生的“文献未被引用”提示（作者-年份引用仍未写入 `citations`，见未解决项）。
- `10-1086-303817.pdf` confirmed 4 → 1：Figure 1、Table 6、Figure 4 误报消失，仅剩 Figure 5（PDF 原文中不存在 `FIG. 5` 图注）。`10-1186-s12981-020-00307-x.pdf` 的 3 条 confirmed 仍保留；`10-1186-s13054-020-03311-9.pdf` confirmed 145 → 4。
- `10-3389-fenvs-2022-839994.pdf` 参考文献 38 条，`Publisher's Note`/`Copyright`/`Conflict of Interest` 等 0 条污染。
- 泛化集剩余 9 篇 refs=0 中，7 篇为 2 页短文或无正文引用（`citations=0`），2 篇为 3 页俄语短文；无引用的 `1017-elo-2023-7`（27 页）和 `36104-amc-2020-1649`（6 页）仍未解析出参考文献区，需后续排查。
- 在线冒烟复测：`10-3389-fenvs-2022-959563.pdf`（`reference_existence` 针对性集）在 workers=2、新版重试逻辑下 40.3 秒完成，references=66（修复前把文末 3 条声明算入共 70 条），`source_error` 0，原有 `[34] DOI 指向另一篇文献` confirmed 仍保留。
- 全量测试：修复后原 472 项全部通过；加入 7 项新回归测试后全量 479 项通过。

### 仍未解决（明确保留）

- 作者-年份引用仍未写入 `doc.citations`（Frontiers 目标集 18/20 篇 citations=0），导致引用统计和部分引用对应提示仍不可靠。
- 数值准确性与结果一致性核查缺少表格列头/单位/统计量类型绑定，本次未改。
- 法文综述 293 条只抽 10 条、俄语论文 0 句子/未被识别、`5937-jmma1901067t.pdf` 的双栏参考文献行粘连导致漏掉 `[10]` 等问题仍属解析层遗留。
- 针对性集的 `citation_metadata` / `reference_existence` 全量在线复测未重跑；仅完成上述单篇在线冒烟，以及模拟瞬时网络异常的单元测试。

## 八、后续修复与复测（第二轮，PARSER_VERSION 61）

在上一轮基础上继续修复剩余可修的解析问题，`PARSER_VERSION` 从 56 递增到 61。离线复测报告位于 `corpus/r15-eval/fix-check4/report-*-offline/`（全程 `PA_LLM_REVIEW=0`、无 fatal error）。

### 本轮修复

1. **作者-年份引用写入 `doc.citations`**（`parser/sentences.py`、`parser/pipeline.py`）：
   - 新增 `extract_author_year_citations`，仅在整张参考文献表为著者-出版年制（`numbered=False`）时运行；
   - 按第一作者姓氏 + 年份匹配 `(Smith et al., 2020)`、`Tang and Bundhoo (2017)` 等写法，定位沿用所在句子；
   - 泛化集 `citations` 从 1963 增加到 4692，Frontiers 目标样本从 0 恢复到 80 处。
2. **双栏参考文献行内粘连**（`parser/references.py`）：新增 `_split_inline_reference_lines`，把一行中 `…acidic[10] Chen, G.…` 拆成两条，`5937-jmma1901067t.pdf` 参考文献 82 → 83 条，`[10]` 恢复。
3. **图表题注与表注识别**（`parser/regions.py`、`parser/objects.py`）：
   - `图3在训练队列中…` 这类以“在”开头的图注不再一律按正文处理；同块上一行以句末标点结束时允许识别为新题注（`_follows_sentence_end`）；
   - 支持 `Table 2 shows …` 这种句子式表注，并要求字号比正文小至少 0.5；
   - `match_caption(..., allow_sentence=True)` 让 `objects.py` 能根据已判定的 caption 行生成表对象；
   - 支持 `Таble 3` 这类西里尔/拉丁同形字题注。
   - 结果：`13276` 图 4 → 8；`s12981` 表 2 → 3，其原先被误判为公式的 29 条记录消失；`5937` 表 3 恢复。
4. **法文综述参考文献被误判标题**（`parser/regions.py`）：`_leaves_references` 遇到参考文献编号行（如加粗的 `11. Worms PM: …`）时不再离开参考文献区，`10-1186-1750-1172-4-3.pdf` 参考文献 10 → 293 条。
5. **俄语文本断句与正文判断**（`parser/text.py`）：
   - `looks_like_prose` 改用 Unicode 字母小写词判断（支持西里尔文）；
   - `_SENTENCE_END_RE` 支持西里尔大写字母开头断句；
   - 两篇 3 页俄语短文句子数分别从 0 → 34、0 → 25（这两篇本来没有参考文献，`refs=0` 合理）。
6. **标题不再把下一行长参考文献当上标合并**（`parser/layout.py`）：`_belongs_to` 的上标/下标分支限制为短碎片，`36104-amc-2020-1649.pdf` 的 `Referencias` 标题与首条文献分离，参考文献 0 → 33 条。
7. **回归测试**：新增 `tests/test_round15_parser_fixes.py` 9 项；全量 pytest **488 passed**。

### 离线复测对比（相对上一轮 fix-check2）

| 集合 | 参考文献数 | refs=0 篇数 | citations 数 | confirmed 数 | suspected 数 |
|---|---:|---:|---:|---:|---:|
| 泛化 100 篇 | 4803 → 5120 | 9 → 8 | 1963 → 4692 | 8 → 3 | 9 → 9 |
| numbering | 1192 → 1192 | 0 → 0 | 1017 → 1017 | 17 → 17 | 13 → 13 |
| numeric_accuracy | 752 → 752 | 2 → 2 | 795 → 898 | 2 → 2 | 27 → 27 |
| result_consistency | 950 → 950 | 0 → 0 | 293 → 466 | 12 → 12 | 8 → 8 |
| citation_metadata | 1299 → 1315 | 0 → 0 | 865 → 1328 | 14 → 14 | 0 → 0 |
| reference_existence | 766 → 766 | 0 → 0 | 5 → 736 | 1 → 1 | 7 → 7 |

泛化集 `not_assessable` 402 → 284（减少 118，主要来自法文综述引用编号恢复），`advisory` 468 → 468，`figures` 228 → 232，`tables` 176 → 178。

### 复测后仍未解决

- 泛化集剩余 3 条 confirmed：
  - `303817` 的 Figure 5：PDF 原文中就没有 `FIG. 5` 图注，属论文自身问题/不可恢复；
  - `s12981` 的 2 条 `ratio_mismatch`（299/455 应为约 65.7% 而写 64.9%；78/455 应为约 17.1% 而写 17.4%），属于论文文字中的算术不一致，不是解析问题。
- 泛化集剩余 8 篇 refs=0 中，`1017-elo-2023-7.pdf` 是法学评论脚注引用体例、没有独立参考文献表，`refs=0` 属合理；其余多为 2 页短文、无正文引用或本来无参考文献的俄语短文。
- `numeric_accuracy` 针对性集仍有 2 篇 `refs=0`（`10-1098-rsta-2016-0161.pdf`、`10-3390-genes8050146.pdf`），未继续排查。
- 数值/结果一致性核查的表格列头、单位、统计量语义绑定仍未实现（能力增强项）；低置信提示聚合未实现；`citation_metadata` / `reference_existence` 全量在线复测未重跑。