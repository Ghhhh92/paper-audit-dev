# 第 19 轮评测报告：500 篇泛化集 + 5×100 针对性集

> 日期：2026-12-20
> 基线版本：`d9a3da7`（第 18 轮修复已推送）
> 评测环境变量：`PA_LLM_REVIEW=0`（全程未开启大模型复核）、`PARSER_VERSION=63`
> Python：`D:\python\python.exe`；分支：`fix/round11-cqvip-web-search`

## 1. 结论摘要

1. **本轮语料已全部采齐并跑完**：500 篇泛化论文（400 general + 100 known_issue）和 5×100 篇针对性论文全部完成离线评测，100 篇针对性 `citation_metadata` + 100 篇针对性 `reference_existence` 完成在线评测，全部集合 `errors=0`。
2. **在第 18 轮小样本上有效的修复，放到 500 篇泛化语料后暴露出严重误报**：
   - 泛化 general 的 `numbering` 出现 **60 条 confirmed（29 篇）**、`numeric_accuracy` 出现 **36 条 confirmed（5 篇）**；抽检显示绝大多数是解析/上下文误判，而非论文真错。
   - 典型根因：`figures93` 被当成 “图 93”、晶向 `[001]/[110]` 被当成文献编号、表格单元格数字被当表号、宽表/补充表列切分错位、罗马数字表号未识别、公式范围 `(1-4)`/子编号 `(3-2)` 误判。
3. **针对性集的召回偏低**：在外部更正通知指向的 100 篇中，`numbering` 仅 1 篇 confirmed/2 条、`numeric_accuracy` 5 篇 confirmed/9 条、`result_consistency` 1 篇 confirmed/1 条；抽查带明确更正描述的 10 篇，系统一条对应命中都没有。
4. **在线核验能跑完但精度/稳定性不足**：
   - `citation_metadata`（100 篇、6298 条参考文献）：0 confirmed、194 suspected、481 advisory；其中 **139 条 suspected 是“作者人数不一致”**，根因之一是 Elsevier 式 `Afonso, J.S.` 把名缩写 `S` 当成了独立作者。50/100 篇带 suspected。
   - `reference_existence`（100 篇、6288 条参考文献）：3 confirmed、34 suspected（均为 DOI 错配）、68 条“被引文献已撤稿”提示；另有 **432 条查询失败（source_error）**、743 条待核实（not_found 407 / weak_match 295 / doi_not_found 41）、167 条无法自动核验。
   - 在线耗时继续偏长：citation 单篇最长 689.27s、100 篇耗时求和 14022.1s；reference 单篇最长 722.5s、求和 14848.5s；10 个分片并行约 1 小时完成。
5. **结论**：第 18 轮修复不能在泛化语料上视为“稳定通过”。当前最优先问题不是“再多找论文”，而是先修复编号/数值规则误报、宽表切列、作者解析、参考文献题名提取、在线查询失败五类基础问题。

## 2. 语料构成与预检

逐篇预检汇总见 [`corpus/r18-eval/precheck_summary.md`](../corpus/r18-eval/precheck_summary.md)。

| 集合 | 篇数 | 采集/预检方式 | 主要局限 |
|---|---:|---|---|
| broad/general | 400 | OpenAlex 多学科（20 个学科）、多类型检索；正文可提取 400/400、有 References 标题 324/400、OpenAlex 撤稿标记 0/400 | 实际语言全为 `en`，未实现多语言配额；结构初筛不能确认内容错误，需系统报出后逐条核对 |
| broad/known_issue | 100 | Europe PMC 撤稿通知关联；标签：image-duplication 64、concerns 28、data-fabrication 8；含 40 篇旧 r16 种子 + 60 篇新采 | 通知多只说明“图片重复/关注/撤稿”，不含可定位的正文错误；未标注 notice_type |
| targeted/numbering | 100 | Europe PMC 更正通知；100 篇 Correction（旧 40 + 新 60） | 仅 9 篇通知正文 >80 字符；多数通知只给 DOI |
| targeted/numeric_accuracy | 100 | Europe PMC 更正通知；100 篇 Correction（旧 40 + 新 60） | 仅 15 篇通知正文 >80 字符；很多是图片数值或复杂统计更正，非表内可算错误 |
| targeted/result_consistency | 100 | Europe PMC 更正通知；100 篇 Correction（旧 40 + 新 60） | 仅 29 篇通知正文 >80 字符，且多为模板化 “amendment has been published” |
| targeted/citation_metadata | 100 | Europe PMC 更正通知；100 篇 Correction（旧 40 + 新 60） | 仅 20 篇通知正文 >80 字符 |
| targeted/reference_existence | 100 | Europe PMC 撤稿通知；100 篇 Retraction（旧 40 + 新 60） | 这是“论文本身被撤稿”，并非“参考文献不存在”金标；只能说明系统没有“论文自身撤稿”检查 |

**预检结论**：泛化 general 的预检只证明“PDF 可读、元数据有记录”，不能把 400 篇当作“400 篇正确论文”；known_issue 与 targeted 的外部通知多数也不足以作为精确位置金标。因此下文把“系统报出”分成 confirmed/suspected，但对真伪做抽检说明。

## 3. 离线评测结果（全量 500 + 5×100）

运行环境：`PA_LLM_REVIEW=0`，`PARSER_VERSION=63`，共享解析缓存 `corpus/r18-eval/parse_cache`。所有集合 `errors=0`。

### 3.1 泛化集

| 集合 | 目标项 confirmed / suspected（篇数） | 其他项 highlights | 耗时（求和） |
|---|---|---|---:|
| broad/general（400） | `numbering` 60 / 40（29 / 19 篇）；`numeric_accuracy` 36 / 3（5 / 3 篇）；`result_consistency` 0 / 23（0 / 8 篇） | citation_metadata 326 NA、reference_existence 326 NA（离线模式）；ai_image 400 NA | 2866.7s |
| broad/known_issue（100） | `numbering` 1 / 2（1 / 2 篇）；`numeric_accuracy` 1 / 0（1 / 0 篇）；`result_consistency` 0 / 1（0 / 1 篇） | citation/reference 95 NA、ai_image 100 NA | 532.1s |

泛化 general 解析覆盖（400 篇）：reference 为 0 的 74 篇、figure 为 0 的 71 篇、table 为 0 的 137 篇、citation 为 0 的 187 篇、equation 为 0 的 313 篇；中位数分别为 49.5 条 refs、4 个 figs、1 个 table、5 条 citations、0 个 equations。`citation=0` 占 46.8%，说明编号类检查在大量论文上根本没有输入。

### 3.2 针对性集（离线）

| 集合 | 目标项 confirmed / suspected（篇数） | 非目标项 confirmed / suspected | 耗时（求和） |
|---|---|---|---:|
| targeted/numbering（100） | `numbering` 2 / 3（1 / 3 篇） | numeric_accuracy 5 / 3；result_consistency 0 / 7；citation_metadata 97 NA；reference_existence 97 NA | 643.3s |
| targeted/numeric_accuracy（100） | `numeric_accuracy` 9 / 2（5 / 2 篇） | numbering 3 / 2；result_consistency 0 / 16；citation_metadata 92 NA；reference_existence 92 NA | 721.0s |
| targeted/result_consistency（100） | `result_consistency` 1 / 5（1 / 2 篇） | numbering 0 / 4；numeric_accuracy 15 / 2；citation_metadata 96 NA；reference_existence 96 NA | 754.0s |
| targeted/citation_metadata（100） | `citation_metadata` 99 NA（离线模式） | numbering 1 / 1；numeric_accuracy 11 / 1；result_consistency 4 / 1 | 614.4s |
| targeted/reference_existence（100） | `reference_existence` 97 NA（离线模式） | numbering 13 / 10（5 / 5 篇）；numeric_accuracy 7 / 3（2 / 3 篇）；result_consistency 0 / 22（0 / 4 篇） | 988.3s |

## 4. 在线评测结果（针对性集 100 篇各）

> 在线评测只对 `citation_metadata` 和 `reference_existence` 两个需外部数据的检查项执行；其余四项离线即可。以下数字来自合并后的 100 篇目录，每个分片 20 篇、5 分片并行。

### 4.1 citation_metadata（100 篇）

| 指标 | 数值 |
|---|---:|
| 论文数 / errors | 100 / 0 |
| 总耗时求和 / 单篇最长 | 14022.1s / 689.27s |
| 分片墙钟 | s0 2748.8s、s1 3635.9s、s2 2583.0s、s3 2822.5s、s4 2232.6s |
| total_references / resolvable | 6298 / 6298 |
| verified | 5111（81.2%） |
| compared | 4844 |
| suspected / advisory / confirmed | 194 / 481 / 0 |
| 带 confirmed/suspected 的论文 | 50 / 100 |
| retry_count / retry 论文数 | 4581 / 64 |

suspected 原因分类（共 194 条）：

| 计算项 | 条数 | 典型样本 |
|---|---:|---|
| 作者人数不一致 | 139 | `10-1016-j-prevetmed-2022-105617.pdf` [36]：`Afonso, J.S., Bruce, M., ...` 被解析成 15 人（把 `S/M/K` 等缩写当独立作者），记录 7 人；单篇 65 条 suspected 中 64 条是作者人数 |
| 第一作者不一致 | 30 | `10-1007-s00066-017-1229-3.pdf` [12]：文中 `X-D` vs 记录 `Su`（姓名拆分错误） |
| 页码不一致 | 10 | `10-1017-S2045796025000058.pdf` [19]：264-269 vs 889-896 |
| 发表来源不一致 | 9 | `10-17085-apm-24142.pdf` [10]：`Reg Anesth Pain Med 2018; 43: 738-44` 被解析成来源+页码异常 |
| 题名不一致 | 3 | `10-1007-s00253-024-13287-z.pdf` [109]：连字符/副标题+期刊信息粘连、HTML `<i>` 未归一化 |
| DOI 不一致 | 2 | `10-1186-s13063-022-06255-3.pdf` [83]：文中 `10.2307/2335942` vs 记录 `10.1093/biomet/70.1.41` |
| 年份不一致 | 1 | `10-3389-fnut-2021-718356.pdf` [285]：1983 vs 2009 |

### 4.2 reference_existence（100 篇）

| 指标 | 数值 |
|---|---:|
| 论文数 / errors | 100 / 0 |
| 总耗时求和 / 单篇最长 | 14848.5s / 722.5s |
| 分片墙钟 | s0 2697.8s、s1 3055.7s、s2 2829.8s、s3 3578.2s、s4 2687.6s |
| total_references | 6288 |
| verified | 4976（79.1%） |
| to_verify | 743（not_found 407 / weak_match 295 / doi_not_found 41） |
| not_assessable findings | 599（其中 source_error 432、reference_parse_incomplete 122、type_not_supported 44、doi_not_in_crossref 1） |
| DOI 错配 findings | 37（confirmed 3 + suspected 34） |
| 被引文献已撤稿 advisory | 68 |
| 带 confirmed/suspected 的论文 | 17 / 100 |
| retry_count / retry_success / retry_exhausted / retry 论文数 | 4901 / 1724 / 435 / 61 |

重点：
- `source_error=432` 是外部查询失败，不是论文问题；有 3 篇无参考文献（`references=0`），8 篇问题集中（最多的 `10-3390-ijms232113657.pdf` 30 条查询失败），说明在线稳定性仍不足。
- `confirmed doi_mismatch` 3 条约在抽检中仅 1 条像论文自身 DOI 写错（`10-1007-s11356-022-20024-4.pdf` [103]：文中 2015 年 Environ Technol Innov 文章配了 2021 年 J Mater Sci 的 DOI），另外 2 条分别是参考条目标题解析粘连和外部 DOI 记录本身异常，不能直接判为论文错。
- suspected 的 34 条大量来自“把出版社/会议论文集/期刊名当成题名”（如 `10-1007-s00500-022-07798-y.pdf` 的 10 条），属于参考文献解析层问题，不是 DOI 指向错误。

## 5. 真伪分型与问题清单

### P0（必须先修，直接影响可用性）

1. **编号检查在泛化语料上严重误报（R19-P0-1）**
   - 泛化 general：`numbering` 60 confirmed / 40 suspected（29 / 19 篇），抽检确认级基本不是真错。
   - 证据/根因：
     - `10-1038-s41586-022-04448-z.pdf`：正文 `historical figures93`（人物 + 引用上标）被解析为“图 93”。
     - `10-1038-ncomms9485.pdf`：晶向 `[001]`、`[110]` 被当作不存在的文献编号 `[001]`、`[110]`。
     - `10-1038-s41529-022-00277-7.pdf`：多栏表格里的 `77/79/120-124/5141-144` 等单元格被当作表号；`5141-144` 还暴露了行内数字拼接。
     - `10-1039-c9cs00607a.pdf`：`(1-4)` 是范围，系统按缺失编号 `(1-4)` 报；`10-48550-arxiv-1704-01212.pdf` 的 `(3-2)` 是子编号，被当成 `3-2` 范围。
     - `10-7326-m14-0698.pdf` 正文引 `[494]`，但参考文献只解析出 282 条，导致误报；属于 refs 覆盖不足，不是引用错误。
     - `10-1111-jofi-12505.pdf` 使用罗马数字表号（Table I/II/...），当前只识别 Table V 或漏识别，进而报 Table 2/3/4/6 不存在。
   - 建议：编号匹配要求前面是明确的 `Figure/Fig./Table/Table S` 边界且后面不得紧跟字母/数字/引用上标；排除方括号后面非引用语境（晶向、化学式）；对表格行内数据不要扫描编号引用；支持罗马数字与 `S` 编号；公式范围/子编号归一化；当 refs/figures/tables 解析覆盖低时把结论降级为 advisory/NA，而不是 confirmed。

2. **数值与宽表解析误报（R19-P0-2）**
   - 泛化 general：`numeric_accuracy` 36 confirmed（5 篇），其中 `10-1016-j-gloenvcha-2014-04-002.pdf` 表 S1 一篇产生 21 条 confirmed，列名切成 `6 ha) (e`、`Regulatio`、`n`、`第 5 列` 等碎片，属于宽表/合并单元格切列错位。
   - 针对性 numeric_accuracy 100 篇：11 条 confirmed 中包括 `10-1186-s13065-025-01613-z.pdf` 报 “准确率 102/101 越界”、`10-1371-journal-pone-0152082.pdf` 报 “错误率 5714/1430 越界”，实际是表头与数据列错配（把 sample size 列当错误率）。
   - `10-1186-s12889-023-15749-x.pdf` 的 3 条列合计不符与 `10-1007-s00586-010-1661-x.pdf` 的 58.7% vs 58.9% 属于较像真阳性的样本，但 recall 仍低。
   - 建议：表格解析先识别跨页/多栏/合并表头，列切片失败时禁止进入数值检查；列名必须来自同一列头且非碎片；越界检查只对确认为百分比/率且列头明确的列生效；合计校验需排除多级表头、小计行和 footnotes。

3. **citation_metadata 作者解析错误造成大量误报（R19-P0-3）**
   - 194 条 suspected 中 139 条是作者人数、30 条是第一作者；典型 `Afonso, J.S., Bruce, M.` 被拆成 15 人（记录 7 人），以及 `X-D` 被当第一作者。
   - 另外页码/来源/题名/DOI/年份共 25 条，包含页码范围解析（`738-44`）、期刊缩写/来源字段错位、`<i>` 未归一化、预印本/正式版差异。
   - 建议：作者解析区分“姓, 名缩写”与多个作者；过滤 `et al.`、编辑/团体作者；作者人数以解析出的完整姓名数而不是逗号段数计算；作者数差异先按“截断引用（et al.）/记录 extra authors”降级 advisory；题名比较去除 HTML/副标题/期刊信息；来源/年份差异先按预印本规则归类。

4. **reference_existence 题名/DOI 提取错误与在线查询失败（R19-P0-4）**
   - 37 条 doi_mismatch 中大量是解析器把书名/会议名/期刊缩写当作题名（`Big data analytics ... (Springer)`、`2020 IEEE 10th international conference...`、`Sci Total Environ 763:144115`），或把相邻两条文献粘成一条（`10-1007-s12652-021-03612-z.pdf` [86] 两个作者/题名/DOI 串在一起）。
   - `source_error=432`、`retry_exhausted=435`，说明在线核验在 100 篇规模下失败面仍很大。
   - `confirmed doi_mismatch=3` 中至少 1 条为解析/外部记录问题，确认级仍需二次校验。
   - 建议：参考文献分段优先按编号和年份切分；题名提取跳过 book/chapter/journal/proceedings 容器字段；DOI 归属必须在同一文献块内；对 source_error 不计入论文问题，输出“未完成”而非“无法核验/疑似”；对 confirmed 增加“按题名检索结果一致”作为第二证据。

5. **缺少“论文自身撤稿/更正状态”检查与针对性语料标签错位（R19-P0-5）**
   - targeted/reference_existence 100 篇全部是外部 Retraction 通知，但系统 `reference_existence` 检查的是“参考文献是否真实存在/DOI 是否对得上”，无法对“论文本身已撤稿”给出结论；本轮只有 0 条“本文已撤稿”结论。
   - 泛化 known_issue 100 篇（64 篇图片重复、28 篇 concerns、8 篇数据编造）也没有对应检查项，只有 5 条零散命中。
   - 建议：新增独立的 `article_status`（撤稿/更正/关注声明）检查，或在 UI 显著展示外部撤稿标记；重新设计 targeted/reference_existence 语料为“参考文献不存在/DOI 错/引用撤稿文献”的可核验样本，而不是用 Retraction 通知代替。

6. **针对性集召回低，复杂更正无法定位（R19-P0-6）**
   - targeted/numbering：100 篇仅 1 篇 confirmed（`10-1007-s11999-016-4739-x.pdf` 图 3/4 不存在）。
   - targeted/numeric_accuracy：5 篇 confirmed；抽查 5 篇带具体数值更正文本的样本全部 0 命中：
     - `10-24095-hpcdp-42-1-06.pdf` 通知说第 37/41 页计算错误；
     - `10-1007-s00125-019-05078-3.pdf` 通知说 Table 1 中 `last HbA1c measurement` 的 SD 算错；
     - `10-1038-bjc-2017-317.pdf` 通知说 Figure 6A 肿瘤体积计算错；
     - `10-1007-s00429-017-1600-2.pdf` 通知说婴儿脑体积分析错误。
   - targeted/result_consistency：1 篇 confirmed（`10-1007-s00586-010-1661-x.pdf` 摘要 58.7% vs 结果 58.9%）；抽查 5 篇更正通知 0 命中。
   - 建议：把“更正通知文本”作为检索线索而非金标；下一轮 gold label 需要人工标注错误位置/正确值；对常见可计算错误（SD/SE、百分比、分组均值、样本量、图表数值）补充规则；对图片/图表修订类错误不要纳入纯文本规则评测。

7. **解析覆盖率不足，导致后续检查无输入或误判（R19-P0-7）**
   - general 400 篇：references=0 74 篇（18.5%）、citations=0 187 篇（46.8%）、figures=0 71 篇、tables=0 137 篇、equations=0 313 篇（78.3%）。
   - 这既降低召回，也会让“引用编号越界”类规则在 refs 漏解析时产生误报（如 `10-7326-m14-0698.pdf`）。

### P1（影响体验和评测可信度，P0 后处理）

8. **在线性能与并发稳定性（R19-P1-8）**
   - `citation_metadata` 5 分片墙钟 2232.6–3635.9s；`reference_existence` 2687.6–3578.2s；单篇最长 722.5s。
   - `retry_count` 分别为 4581 / 4901，`reference_existence` 有 432 条 source_error、435 次重试耗尽。
   - 建议：限制并发分片数或引入每源令牌桶；增加超时分级（快速失败+异步补跑）；查询失败与“无法核验”分开统计；缓存按 DOI/题名查询结果复用。

9. **语料与金标局限（R19-P1-9）**
   - general 400 篇实际全部为英文，未达到多语言目标；review/article 占比高；无人工逐篇正确性标签。
   - known_issue 通知类型字段缺失（100 篇 `notice_type` 未标注），且以图片重复/撤稿关注为主，不适合作为文本规则真值。
   - targeted 每项为旧 40 + 新 60；通知正文 >80 字符的比例低（numbering 9、numeric 15、result 29、citation 20、reference 27）。
   - 建议：下一轮增加中文/日文/德文/西班牙文等真实多语言论文；人工标注 50–100 篇可定位错误的 gold label；targeted 采集时把通知正文/更正段落作为筛选条件。

10. **UI/产品能力遗留（R19-P1-10）**
    - 第 18 轮列出的 UI 能力边界、解析警告、误报反馈闭环、能力说明未在本轮改动；本轮新增的 confirmed 误报更需要“解析覆盖率低时降级/隐藏结论”或显著提示“未完整解析”。

## 6. 产物与复现

- 离线结果：`corpus/r18-eval/reports/offline/`
  - `broad/general`（4 个分片合并后的 400 篇）
  - `broad/known_issue`（100 篇）
  - `targeted/{numbering,numeric_accuracy,result_consistency,citation_metadata,reference_existence}`
- 在线结果：`corpus/r18-eval/reports/online/`（10 个原始分片 + 2 个合并后的 100 篇目录）；合并副本 `corpus/r18-eval/reports/online_combined/`
- 汇总文件：
  - `corpus/r18-eval/reports_summary_targeted.txt`
  - `corpus/r18-eval/reports_summary_broad.txt`
  - `corpus/r18-eval/online_summary_citation.txt`
  - `corpus/r18-eval/online_summary_reference.txt`
  - `corpus/r18-eval/precheck_summary.md`
- 辅助脚本：`corpus/r18-eval/merge_shards.py`、`corpus/r18-eval/summarize_precheck.py`、`corpus/r18-eval/check_notice_hits.py`

复现核心命令（PowerShell，`PA_LLM_REVIEW=0`）：

```powershell
$env:PYTHONPATH='D:\program111\论文审查'
$env:PA_LLM_REVIEW='0'
$env:PYTHONIOENCODING='utf-8'

# 离线 targeted（每集合 100 篇，--shards 可按需拆）
& 'D:\python\python.exe' 'corpus\r16-eval\run_eval_r16.py' 'corpus\r18-eval\targeted\numbering' `
  --manifest 'corpus\r18-eval\targeted\numbering_manifest.json' `
  --out 'corpus\r18-eval\reports\offline\targeted\numbering' `
  --mode offline --cache 'corpus\r18-eval\parse_cache'

# 在线 citation_metadata（5 分片示例，s=0..4）
& 'D:\python\python.exe' 'corpus\r16-eval\run_eval_r16.py' 'corpus\r18-eval\targeted\citation_metadata' `
  --manifest 'corpus\r18-eval\targeted\citation_metadata_manifest.json' `
  --out 'corpus\r18-eval\reports\online\citation_metadata-s0' `
  --mode online --checks citation_metadata --cache 'corpus\r18-eval\parse_cache' `
  --shards 5 --shard 0

# 汇总
& 'D:\python\python.exe' 'corpus\r16-eval\summarize_round.py' 'corpus\r18-eval\reports\offline\targeted' numbering numeric_accuracy result_consistency citation_metadata reference_existence
& 'D:\python\python.exe' 'corpus\r16-eval\analyze_online_r18.py' 'corpus\r18-eval\reports\online_combined' citation_metadata citation_metadata
& 'D:\python\python.exe' 'corpus\r16-eval\analyze_online_r18.py' 'corpus\r18-eval\reports\online_combined' reference_existence reference_existence
```

## 7. 下一步建议（按顺序）

1. 先修 R19-P0-1/2/3/4（编号上下文、宽表切列、作者解析、参考文献题名/DOI 归属），并对本轮抽出的误报样本补回归测试；修完先在泛化 general 400 篇与 targeted 各 100 篇上复测，要求 confirmed 误报率降到可接受范围，再谈召回。
2. 把 `source_error`、解析覆盖率低作为“无法评估”显式展示，禁止伪造 confirmed；同时新增 article_status 撤稿/更正检查（R19-P0-5）。
3. 建 50–100 篇人工 gold label（含明确错误位置/正确值），区分“算法漏报”和“语料通知无细节”（R19-P0-6）。
4. 上述稳定后，再扩大语料到真正多语言与多样化类型，并优化在线并发/重试（R19-P1-8/9/10）。