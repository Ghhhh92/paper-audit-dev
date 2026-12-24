# 第16轮评测遗留问题针对性解决方案

依据：`docs/round16-evaluation-report.md`（400 篇评测，全程 `PA_LLM_REVIEW=0`）。
目标：先把会破坏可信度的高置信误报压住，再补解析基础设施和失效的核查能力；所有验收都以可复现的回归样本和离线评测指标为准，不依赖大模型复核。

## 一、范围与总原则

**本轮要解决的问题**

1. P0：`numbering`、`numeric_accuracy`、`result_consistency`、`citation_metadata`、`reference_existence` 的高置信误报、失效与误判。
2. P1：解析覆盖率、在线核验性能与稳定性、已知撤稿类型的能力边界。
3. P2：评测语料可信度、解析质量闸门与误报反馈闭环。

**明确不在本轮承诺内**

- 不承诺自动检出“图片重复、数据捏造、论文工厂、AI 生成图片”等 P1-9 能力；本轮只做边界明示，不用其他核查项的噪音结果替代。
- 没有人工 gold label 前，不宣称“召回率提升到多少”；报告中的针对性语料只能作为压力测试和误报回归集。

**通用原则**

- 先证据、后结论：解析不完整或语义不确定时最高给 `suspected` / `to_verify` / `not_assessable`，不给 `confirmed`。
- 解析与核查分离：`parser` 输出解析警告和置信度，`checks` 读取警告做闸门，避免每个核查项各自猜。
- 修改 `paper_audit/models.py` 时只新增可选字段，不改不删既有字段；修改 `parser` 后递增 `PARSER_VERSION` 并清解析缓存。
- 回归优先：每修一个误报，把对应论文、引用号和期望结论固化为测试。

## 二、问题与修复总表

| 编号 | 级别 | 根因摘要 | 主要改动文件 | 验收口径 |
| --- | --- | --- | --- | --- |
| P0-1 | 高 | 题注识别对空白、范围、章节号、补充材料不鲁棒；解析不全仍直接 confirmed | `parser/regions.py`、`checks/numbering.py` | 针对性 5 篇误报样本不再出现 confirmed；范围/子图/补充图回归通过 |
| P0-2 | 高 | 参考文献编号无空格不识别；页眉页脚混入；跨行 DOI 截断；题名按标点猜 | `parser/references.py`、`parser/regions.py`、`parser/pipeline.py` | `10.Marks` 样本解析出完整 47 条；JMB 样本 27 条；`cureus.848 86` 完整识别 |
| P0-3 | 高 | 只在识别到高置信表格时运行，且只做正文数字对表格单元格 | `checks/result_consistency.py`、新增 `checks/_result_claims.py` | 无表格论文也能提取文本结果对；输出覆盖对数；4 个舍入/错配误报不再出现 |
| P0-4 | 高 | 数词上下文、分母、表头、合计行、年份列绑定错误 | `checks/numeric_accuracy.py`、`parser/table_structure.py` | 针对性 5 篇 0 finding；表 1 LSS/LNS 不再误报；合成错误合计仍能 confirmed |
| P0-5 | 高 | 作者切分、页码/刊名/Unicode 归一化、弱记录匹配大量误报 | `parser/references.py`、`checks/citation_metadata.py`、`checks/_crossref.py` | 67 条 suspected 中的已知误报样例全部消除；正确引用不报 suspected |
| P0-6 | 高 | DOI 断行、本文 DOI 串入参考文献、标题不可靠仍做 DOI 冲突判定 | `parser/references.py`、`checks/reference_existence.py` | 唯一 confirmed 误报消失；35 条 DOI suspected 的抽检误报清零 |
| P1-7 | 中高 | refs/figs/tables 解析覆盖不足；`reference_not_cited` 噪音 | `parser/*`、`checks/numbering.py` | 泛化集 refs=0、figs=0、tables=0 比例下降；0 值单独显示为解析警告 |
| P1-8 | 中高 | 在线核验同步、耗时、并发下 `source_error` 多 | `jobs.py`、`api.py`、`checks/reference_existence.py`、`checks/citation_metadata.py` | 后台任务可持续查看进度；40 篇 3 分片墙钟显著下降，单篇 p95 可控 |
| P1-9 | 中高 | 撤稿论文的核心问题类型没有对应检查；离线 `ai_image` 不可用 | UI / 报告层、`checks/ai_image.py` | UI 明示能力边界；不再把“无法评估”包装成“通过” |
| P2-10 | 中 | 语料通知类型/证据缺失，无法计算真实召回 | `corpus/r16-eval/*`、新增小型 gold 集 | 每个 gold 样本带错误类型、定位、期望状态、证据片段 |
| P2-11 | 中 | 高置信结论无质量闸门，误报无反馈闭环 | 公共闸门、`report.py` / 前端、反馈存储 | 每个 finding 带解析覆盖信息；误报可一键沉淀为回归用例 |

## 三、P0 逐项方案

### P0-1 `numbering` 题注与编号解析

**根因（已核对代码）**

- `parser/regions.py` 的 `EN_CAPTION_RE` / `PLOS_CAPTION_RE` / `CN_CAPTION_RE` 不能稳定覆盖窄空格（`Fig.\u202f5`）、章节编号（`Figure 4.1`）、中文图注和补充图 `S1–S5`；BMC 部分图注被分成 `body` 或 `footnote`。
- `checks/numbering.py` 的 `SEPARATOR_RE` 没有范围连接符，`Table 1, 29` 这类写法会被误拼成 `Table 29`；`_check_figures` 的 `subfigure_missing` 在无完整字幕证据时也会给 `confirmed`；`_missing_status` 对补充材料仍可能给 `confirmed`。

**改动设计**

1. **题注识别（`parser/regions.py`）**
   - 对匹配用文本新增 `_normalize_caption_space()`：把 NBSP、thin space、en/em space、全角空格等统一成普通空格；保留原文偏移用于定位。
   - 扩展 `EN_CAPTION_RE`/`PLOS_CAPTION_RE`/`CN_CAPTION_RE`：
     - 允许 `Fig.`/`Figure`/`Table`/`Tab.`/`图`/`表` 后可选空白；
     - 支持章号 `Figure 4.1`、补充编号 `Fig. S1` / `Supplementary Fig. S1`；
     - 允许题注后无句点、冒号或破折号。
   - 在区域分类完成后增加 `_promote_caption_like_blocks()`：紧邻图表对象、以题注前缀开头的块若被归为 `body`/`footnote`，提升为 `caption`；检查 `_is_footnote()` 不要把“Fig. ... + 后续说明”整块吞进脚注。
2. **编号提及解析（`checks/numbering.py`）**
   - `SEPARATOR_RE` 增加范围连接符 `– — − ~ ～ 至`；`_expand_range()` 展开 `Figs 1–3`、`Tables 1-2`。
   - 重写 `_scan_mentions()` 的合并规则：
     - 只有重复前缀（`Tables 1, 2`）或明确范围连接符/并列连词时才把后续数字并入同一提及；
     - `Table 1, 29` 中 29 没有前缀、没有连接词，不能生成 `Table 29`；
     - 子图后缀只在题注/正文匹配到 `(a)`、`a)`、`a–c` 等格式时解析，范围同样展开。
   - 补充图（`S` 前缀）统一走补充材料分支：默认 `advisory` 或 `not_assessable`，不产生 `confirmed`。
3. **置信闸门**
   - `_check_figures()` 的 `subfigure_missing`：只有“图对象存在且题注被完整解析（有终止标点、子图序列完整、无截断）”才 `confirmed`；题注有子图标签但不完整时给 `suspected`；题注缺失/被截断时 `not_assessable`。
   - `_missing_status()`：`Figure N` 只在“题注解析自检通过”时给 `confirmed`。自检至少包括：全文文本里不存在该编号的题注样式行；已识别图注编号无缺口；解析警告为空或该页无 OCR/多栏警告。任一条件不满足则 `not_assessable` 或 `suspected`。
   - `_check_citations()` 的 `citation_number_missing`：当 `refs` 解析不完整（见 P0-2 的 `parse_warnings`）时降级为 `not_assessable`，绝不能凭截断文献表报 16 条 confirmed。

**回归用例**

| 样本 | 期望 |
| --- | --- |
| `10-1371-journal-pone-0180755` | `Table 1, Figs 1–3` 正确展开，无 confirmed |
| `10-1186-s13046-019-1243-7` | Fig.1/2/3/5/6/7/8 图注全部进入 caption，0 confirmed |
| `10-1186-s13046-019-1342-5` | S1/S2/S3/S5 不再 confirmed |
| `10-1186-s13046-019-1208-x` | `Table 1, 29` 不生成 Table 29；Fig.6 子图 i–p 不误报 |
| `10-1007-s00415-020-09707-5` | `Fig.\u202f5` 图注可识别，不误报 |
| `10-1371-journal-pone-0046720`、`10-1038-s41467-017-00508-5` | 扫描 OCR / 子图截断样本不出 confirmed |
| 新增单测 | 范围展开、表格列表、章节号、中文题注、补充图、子图完整/不完整各一组 |

### P0-2 参考文献区切分、页眉页脚清理与题名抽取

**根因（已核对代码）**

- `parser/references.py:22` 的 `REF_START_RE` 和 `parser/regions.py:108` 的副本都要求编号后必须有 `\s+`，`10.Marks...` 无法切分，导致 47 条只解析 9 条。
- `parse_reference()` 只处理了部分 DOI 内空格模式，`10.7759/cureus.848 86` 跨行时仍被 `DOI_RE` 截成 `...848`。
- 参考文献区域进入 parser 前未剔除页眉页脚、版权行、`Cite this article as` 及其本文 DOI，页脚 DOI 会被拼到某条文献上。
- `_parse_other()` / `_parse_vancouver_*()` 用标点猜题名，容易把期刊名、`et al`、`Belt and Road` 当题名。

**改动设计**

1. **统一编号正则**
   - 把编号正则抽成共享常量（如 `parser/patterns.py` 的 `REF_START_RE`），`references.py` 与 `regions.py` 引用同一份，避免再次漂移。
   - 改为 `^(\d{1,3})\.(?!\d)\s*(?=[A-Za-z\u4e00-\u9fff\[（(“"'])`：允许点后无空格；负向前瞻防止把 `10.1186/...` 中小数点后的数字当编号。
   - `_split_entries()` 同时按行列几何判断新条目起点，编号模式必须通过后续标签连续性校验。
2. **参考文献区去噪（`parser/references.py` + `parser/pipeline.py`）**
   - 新增 `_strip_reference_furniture(lines, article_doi)`：在 `parse_references()` 前删除或截断页眉页脚、重复运行行、版权行、下载水印、`Cite this article as`、`Please cite this article as` 等；利用 `Line.page` 与 y 坐标识别页顶/页底重复文本。
   - 在 `parser/pipeline.py` 中把首页提取出的本文 DOI/题名传给文献解析；凡参考文献条目尾部 DOI 与本文 DOI 相同则剔除该 DOI 片段，不参与 `reference_existence`。
3. **跨行 DOI 修复**
   - `parse_reference()` 在 `DOI_RE` 前增加跨行合并：对 `10.\d{4,9}/` 后的 token，若下一 token 是 1–3 位纯数字且后接句点/逗号/分号/行尾，则先尝试去除中间空白；仅当合并后的候选符合 DOI 形态时采用。
   - `reference_existence` 中加兜底：DOI 查得记录与题名不符时，若把原文 DOI 候选去空白后得到另一个合法 DOI，再查一次；若该记录题名与文中题名相似度 ≥ 0.85，则视为同一篇，不报 `doi_mismatch`。
4. **编号完整性**
   - `parse_references()` 生成 `PaperDoc.parse_warnings`（新增可选 list 字段，只加不改）：编号文献若出现编号缺口、条目数明显少于最大编号、或末条未闭合，记录 `reference_parse_incomplete`。
   - 首次切分缺口较大时做第二遍逐行正则扫描（处理 `10.Marks`、`[10]Marks`、双栏错序）；仍不完整则只标记警告，不伪装完整。
   - 所有依赖完整文献表的检查读取该警告：`numbering` 的引用缺失、`citation_metadata`/`reference_existence` 的低置信条目均降级。
5. **题名抽取置信度**
   - 重新梳理 `_parse_other()` 及 Vancouver/PNAS/GB/T 分支：先识别作者前缀（含 `et al.`、`等`）与年份/出处边界，再取中间字段为题名；不能用标点切分后“取看起来最长的片段”。
   - 新增 `_title_plausible(title, venue)`：排除题名等于/包含期刊名、以 `et al` 开头、只有年份、明显不是标题的片段；不通过时清空 `title` 并把 `parse_status` 标为 `partial`，同步降低 `confidence`。
   - 保留 `raw` 原文，供 `_raw_supports_title` 在题名抽取失败时做包含比对。

**回归用例**

- `10-3762-bjoc-15-245.pdf`：`10.Marks` 条目全部切出；参考文献条数与原文一致；不再报 16 条 `citation_number_missing` confirmed。
- `10-4014-jmb-1308-08059.pdf`：解析出 27 条（1–27），而不是 2 条。
- `10-1007-s11912-026-01787-2` [17]：DOI 解析为 `10.7759/cureus.84886`，不报 `doi_mismatch` confirmed。
- `10-1186-2251-6581-11-7` [21]、`10-1186-1477-7819-11-311` [21]、`10-1038-s41598-023-41314-y` [19]：页眉页脚 DOI 不进入参考文献 DOI。
- PLOS 样本题名不再抽取成期刊名 / `et al` / `Belt and Road`。
- 新增单测：`10.Marks...`、`[10]...`、`10.7759/cureus.848 86.`、`Cite this article as`、双栏页面脚。

### P0-3 `result_consistency` 重做

**根因（已核对代码）**

- `checks/result_consistency.py:166-176`：只在 `tables` 中 `rows >= 2 且 confidence >= 0.6` 时运行，否则直接返回 `not_applicable("没有识别到结果表格")`。针对性 40 篇中 21 篇无表格、19 篇比对 0 个正文数值。
- 现有逻辑只做“正文数字 vs 表格单元格”的机械匹配，不做摘要 / 结果正文 / 结论之间的结果比对，也不理解指标、分组、时间点、统计量类型。

**改动设计**

1. **新增结果声明抽取 `checks/_result_claims.py`**
   - 数据结构 `ResultClaim`：`metric`（指标名/同义词组）、`value`（Decimal）、`unit`（%、分、ms、OR/HR、r、β、R²、p 等）、`stat_kind`（mean/proportion/p_value/CI/correlation/effect/rank）、`group`（实验组/亚组/时间点/条件）、`sample_n`、`section`（abstract/results/conclusion/table/figure_note）、`sentence`、`location`。
   - 抽取来源：摘要、含结果关键词的正文段落、结论、表格（按表头 + 行标签）、图注/脚注。
   - 指标归一化：同义词表 + 单位词干（如 `accuracy/acc/准确率`），不确定的指标不进入比较。
2. **对齐与比较**
   - 对齐键：`(metric_normalized, group_normalized, stat_kind)`；`timepoint` 不同的不视为矛盾，标为不同时间点。
   - 做三类比较：摘要 vs 结果正文、结果正文 vs 表格、结论 vs 结果正文；同一对齐键优先选最接近的两个来源。
   - 容差按原文小数位数决定：报出 `81.19` 与 `81.2` 视为舍入一致；百分比与百分点不互相换算；`p=0.557` 不与相关系数 `r=0.855` 比；`-0.165` 方向、量纲不同不硬比。
   - 只有“同一指标、同一分组、同一统计量”且两边证据完整时才输出 finding；否则跳过并计入覆盖统计。
3. **运行入口与覆盖输出**
   - `run()` 不再用表格存在与否决定是否运行；改为先抽取文本结果，再尝试对齐表格。
   - `not_applicable` 仅在“四类来源都抽不到可比较结果声明”时返回，理由写“未抽到可比对的结果数值”，不能用“没有识别到结果表格”。
   - `summary` 固定包含：抽取结果声明数、对齐对数、跳过原因分布、使用的来源（文本/表格）；`details` 记录 `declared_claims` / `comparable_pairs` 计数，让评测脚本可统计覆盖率。
4. **保留与替换**
   - 保留 `_text_vs_table()` 但改为返回 `ResultClaim` 对再统一比较；`_superlatives()` 仍在 174 附近调用，但必须先有对应数值证据，不允许无证据 confirmed。

**回归用例**

- 4 条泛化集 suspected 全部不再报：`81.19% vs 81.2`（舍入）、`24.19 vs 21.50`（上下文/指标不同）、`80% vs 相关 -0.165`、`0.855 vs P=0.557`。
- 人工挑 10 篇有摘要/结果/结论数值的论文做小样本回归：至少 8 篇能产出可比对结果对，且人工复核 0 误报（若达不到先修抽取，不放宽阈值）。
- 针对性 40 篇评测输出中，不允许出现 `not_applicable("没有识别到结果表格")`；每篇必须有抽取/覆盖计数。
- 新增合成正例：摘要 85.0%、结果 72.0% 同一指标同一分组 → confirmed；不同指标或不同时间点 → 不报。

### P0-4 `numeric_accuracy` 上下文绑定与表格合计

**根因（已核对代码与原始证据）**

- `_find_total()` 按 `TOTAL_PATTERNS` 顺序取句中第一个总数，不区分全队列与亚组、不要求与当前 `n (p%)` 在同一从句；`8 (40%)` 被绑到全队列 121，`20 (8.4%)` 被绑到 36，`40 (5.0%)` 被绑到 88。
- `_detect_count_percent()` 只要有一致对就把其余都升级 `confirmed`，没有检查分母是否真的属于该比例。
- `_detect_sum()` 从 `including/其中` 后面抓所有整数；`including 33 ... stage 3 AKI` 把分级数字 `3` 当成部分计数（`33 + 3`），不是百分比解析问题。
- `_check_table_totals()` 从表格第 1 行一路加到合计行前，不跳表头、分组行、首行说明或非数据行，且任何列都求和：`Year` 列、LSS 列多加了首行 67、LNS 列多加了首行 23。

**改动设计**

1. **分母候选与绑定（`checks/numeric_accuracy.py`）**
   - 用 `_candidate_denominators(sentence, match)` 替代 `_find_total()`：只收同一从句/分句内、位于 `n (p%)` 之前、带总数语义（`of N`、`N patients`、`共 N 例`、`n=N`）的候选；按距离和“total 词是否紧跟比例短语”排序。
   - 若句中出现多个候选，计算每个候选与所有 `n (p%)` 的隐含分母 `n / (p/100)` 的接近程度，选能解释最多且全部比例误差在舍入范围内的候选。
   - 若没有候选能解释任何一对，不报 finding（不把论文硬套到错误总数）。
   - `_detect_count_percent()`：只有“显式 `n/N (p%)`”或“局部候选能同时解释句中所有比例对”才允许 `confirmed`；仅解释一部分或依赖远距离总数时最多 `suspected`，证据不足直接跳过。
2. **合计列举（`_detect_sum()`）**
   - 仅接受 `including/其中` 后明确列举的计数项：数字后必须跟允许的单位/名词或并列连接符（如 `A, B, and C`），不能是裸数字紧跟另一个普通名词。
   - 排除前一个词是 `stage|grade|type|class|phase|category|group|table|fig|figure|section|version|chapter` 的数字（修掉 `stage 3`）；继续排除年份、小数、百分比、前导零编号。
   - 总数带单位时，部分数字也必须带同单位；无法确认时返回 0 检查而不是 suspected。
3. **表格行/列角色（`parser/table_structure.py` + `_check_table_totals()`）**
   - 在表格结构解析中给行打角色：`header`（多行表头合并为 header_rows）、`group_header`（非数值分组行）、`data`、`subtotal`、`total`；给列打类型：`numeric`、`year`、`text`。
   - `_check_table_totals()` 只比较顶层 `total` 行与属于它的 `data` 行；跳过表头、分组行、说明行；`subtotal` 行单独与所属分组的数据行比较。
   - 跳过表头含 `year/年份/时间/date/period` 的列，以及任何非纯数值列；若首行是非数据说明行且去掉首行后恰好等于合计，记录 `table_parse_warning` 而不产出 finding。
   - 表头多行时用合并后的列名做消息与列判断，不再只看 `table.rows[0]`。

**回归用例**

- 针对性 5 篇关联样本：`10-1136-jitc-2021-003467`、`10-1186-s12963-016-0073-5`、`10-1186-s12992-020-00559-2`、`10-24095-hpcdp-42-1-06`、`10-3324-haematol-2018-209015` 均 0 finding。
- 泛化集 `10-23937-2572-4215-1510031` 表 1 的 LSS/LNS 列不再报合计不符。
- 单测：合成“`n=20, 8 (40%)` 与前文 121 不同组”不报；合成“真实 8/120=6.7% 写成 40%”仍报 confirmed（显式分母缺失但局部候选可解释时至少 suspected，显式 `8/120 (40%)` 必须 confirmed）；合成表格带多行表头/分组行/年份列/正确合计不误报；故意改错合计仍 confirmed。

### P0-5 `citation_metadata` 作者、页码、刊名与外部记录匹配

**根因（已核对代码）**

- `parser/references.py` 的 `split_authors()` 只按逗号/分号简单切分，遇到 APA/Vancouver 的 `Klein, J., Lorke, M. & Holleitner, A. W.` 会把姓和首字母拆成独立作者；`&` 前后处理还会漏作者。
- `author_surname()` 会把 `Y-L`、`BN`、`ML` 这类纯首字母、`3rd` 后缀和 `Sousa Vde` 当姓氏；`et al.` 缩写后仍走到人数比较。
- `_normalize_pages()` 不展开 `781-93` 这类简写，也不处理文章号与页码语义差异（`733` vs `1-16`）；`_venue_compatible()` 只做字符串相似度，期刊缩写 vs 全称会被判不一致。
- `_crossref.resolve` 可能选中弱相关的外部记录（Tan 论文选到 Klein 记录），随后 `_compare` 直接按错误记录逐字段报 `metadata_mismatch`。
- 题名比较未处理 HTML 实体、Unicode `β`、重音、重复/截断；大量 `minor` 页码差异形成 830 条 advisory 噪音。

**改动设计**

1. **重写 `split_authors()` 为有状态的作者切分**
   - 先检测作者列表格式：
     - 分号格式：按 `;` 切，每段 `姓, 首字母` 保持一个作者；
     - APA/Vancouver 逗号格式：用正则扫描 `姓, 首字母` 对（如 `([A-Z][A-Za-z'’\-]+(?:\s+[A-Z][A-Za-z'’\-]+)?),\s*((?:[A-Z]\.?\s*(?:-|&)?\s*)+)`），配对成功后返回；`&`/`and` 只作为作者间分隔，不拆姓与首字母；
     - GB/T 格式仍走全大写姓 + 首字母分支。
   - `et al.` / `等` / 省略号：任何位置出现都标记 `authors_complete=False`（新增可选字段或解析状态），不进入人数比较；只比较第一作者且需第一作者可解析。
   - `author_surname()`：去掉 `Jr/Sr/II/III/IV/2nd/3rd/4th`；纯首字母 token（`BN`、`Y-L`、`ML`）返回空串；首作者为空时不报“第一作者不同”；处理姓后带小写缩写/前置词的写法并加单测。
   - `_compare_authors()`：作者人数只在 `authors_complete` 都为真、`parse_status=="parsed"` 且 `confidence >= AUTHOR_CONFIDENCE_MIN` 时比较；否则只比第一作者姓氏；两边语言不一致仍跳过。
2. **字段归一化**
   - 新增 `_normalize_text()` 统一处理：`html.unescape`、Unicode NFKC、去掉重音组合字符、`β→beta`、希腊字母/连字/智能引号、合并重复题名、压缩空白。`_normalize` 在 `_crossref.py` 中同样升级，供题名/作者/刊名共用。
   - 题名比较：相似度用 token 集合 + 顺序相似度；原文 `ref.raw` 中能按归一化后子串找到记录题名时视为题名一致（扩展 `_raw_supports_title`，允许题名跨标点差异）。
   - 页码：`_normalize_pages()` 展开简写（`781-93 → 781-793`，当尾页位数少于起始页且起始页前缀匹配时）；统一去空格和破折号。新增文章号判断：若一侧是单段数字/`e...` 且另一侧是 `1-N` 首页为 1 的区间，检查 Crossref 的 `article-number` 字段；两套编号体系不可比时跳过页码比较，不报 major。
   - 刊名：同时与记录的 `container-title` 和 `short-container-title` 比较；新增缩写兼容规则（引用刊名每个 token 是记录全称对应 token 的前缀，如 `J Dev Behav Pediatr` vs `Journal of Developmental & Behavioral Pediatrics`）；仅刊名不同且其余强一致时最多给 `advisory`。
3. **外部记录匹配闸门（`_crossref.py` + `citation_metadata._compare()`）**
   - `resolve()` 返回匹配质量：`doi_exact`、`title_strong`、`weak`、`ambiguous`。`title_strong` 至少满足题名相似度 ≥ 0.85 且（第一作者一致或年份一致）；候选分差过小标 `ambiguous`。
   - 只有 `doi_exact` 或 `title_strong` 才做逐字段比对；弱匹配/歧义记录直接跳过并写原因，不再产出 `metadata_mismatch`。
   - 保留 `_ambiguous_version()` 的版本歧义保护；记录与 DOI 冲突时由 `reference_existence` 统一负责，不在 `citation_metadata` 重复报。
   - advisory 降噪：`minor` 差异（年份差 ≤2、刊名缩写、页码简写）默认不产出 advisory，除非人工复核模式；advisory 只保留对用户有行动价值的确定性差异。

**回归用例**

- 针对 67 条 suspected 中的代表样本建立 `tests/test_r16_citation_metadata.py`：
  - `Klein, J.`、`& Zaitsev`、`et al.` 不再被拆/不再比人数；
  - 首作者 `Y-L`/`BN`/`ML`/`3rd`/`Sousa Vde` 不再作为有效姓氏报错；
  - `781-93` vs `781-793` 一致；`733` vs `1-16` 跳过；期刊缩写 vs 全称一致；
  - Tan 的 [55] 不再选 Klein 记录；[57] 重复题名/β/HTML 实体能匹配；
  - 830 条页码简写 advisory 在回归集中消失。
- 真错误正例保留：作者缺失（`10-1186-s12870-020-02660-5` [13][27] 这类）仍在人工确认后命中；年份、第一作者明显不符且记录强匹配时继续报 suspected。
- 在线评测：40 篇 citation_metadata `suspected` 数量相对本轮 67 条明显下降，且抽检 precision 提升；不设无法验证的固定召回数。

### P0-6 `reference_existence` DOI 判断与待核实

**根因（已核对代码）**

- `_doi_mismatch()` 只要求 `ref.title` 非空，不看题名解析置信度，也不看 `ref.raw` 是否支持 DOI 记录题名；题名解析错就报 DOI 串号。
- 页眉页脚/本文 DOI 串入参考文献；跨行 DOI 截断为 `cureus.848` 导致查成另一篇。
- `confirmed` 条件是“题名检索到另一条记录 + 第一作者不同”，没有校验原文是否完整支持题名和 DOI、也没有排除“DOI 记录有轻微题名写法差异”。
- `to_verify` 483 条和 `not_assessable` 180 条中，一部分是 `source_error` 与解析失败混在一起，没有显式区分和重试。

**改动设计**

1. **DOI 文本质量**
   - 复用 P0-2 的去噪与跨行 DOI 修复；`parse_reference()` 输出 `doi_recovered`、`raw_doi_text` 供证据追踪。
   - `reference_existence.run()` 调用外部前，过滤掉与本文 DOI 相同的 DOI 字符串；过滤页眉/页脚行残留。
2. **`_doi_mismatch()` 闸门**
   - 新增前置条件：`ref.title` 必须通过 `_title_usable(ref)`（非期刊名、非 `et al`、长度合理、不是作者/年份）；`ref.confidence >= 0.6` 且 `ref.parse_status == "parsed"`；否则返回 None。
   - 标题比对不只用 `ref.title`，同时计算 `ref.raw` 与 DOI 记录题名的 token 覆盖率；若原文本身包含 DOI 记录题名（归一化后覆盖 ≥ 0.85），视为解析题名错误，不报 DOI 错。
   - 只有当 `located_elsewhere`、第一作者不同、且 `ref.raw` 与 DOI 记录题名也不匹配时才能 `confirmed`；任一证据不充分时降为 `suspected`。所有 `doi_mismatch` 附原始 DOI 文本与去空白候选作为证据。
3. **外部记录冲突处理**
   - DOI 记录与题名检索记录冲突时，优先保留与 `ref.raw` 题名/作者/年份一致的那条；若两者都强匹配不同论文，降级为 `suspected` 并同时列出两条记录证据，不直接 confirmed。
   - 修复后的 DOI（去换行空白）若在 Crossref/DataCite 匹配题名，直接视为已验证，清掉原截断 DOI 导致的 `doi_mismatch`。
4. **`to_verify` / `source_error` 可运维**
   - 明确区分原因码：`reference_parse_incomplete`、`source_error`、`not_found`、`weak_match`、`doi_not_found`、`type_not_supported`；`source_error` 加一次延迟重试并统计到任务进度；重试后仍失败保持 `not_assessable`，不伪装成待核实。
   - 汇总输出“已核验 / 待核实 / 无法评估 / 解析不完整”四类覆盖计数，供报告和 UI 展示。

**回归用例**

- `10-1007-s11912-026-01787-2` [17]：DOI 为 `10.7759/cureus.84886`，题名匹配，无 confirmed、无 doi_mismatch。
- `10-1186-2251-6581-11-7` [21]、`10-1186-1477-7819-11-311` [21]、`10-1038-s41598-023-41314-y` [19]：不报 `doi_mismatch`。
- 抽检疑似真实串号的 `10-1186-s12913-026-14160-7` [8] 仍应进入待人工确认（suspected 或 to_verify），不能被闸门吞掉。
- 单测：断行 DOI 两种写法、页脚 DOI 过滤、低置信题名不触发 doi_mismatch、原文包含 DOI 记录题名时不报、真实 DOI 串号（合成）仍 suspected。

## 四、P1 方案

### P1-7 文档解析覆盖率

- 建立按文档类型的解析回归清单：英文期刊（双栏/单栏）、中文期刊、学位论文、会议论文、扫描/OCR 论文；每种记录 refs/figs/tables 是否应为 0 以及期望最低数量。
- `parser/pipeline.py` 产出统一 `parse_warnings`：`references_empty`、`references_incomplete`、`figures_empty`、`tables_empty`、`caption_parse_low`、`layout_rotated_or_ocr`；UI 与报告单独展示解析警告，不把“0 条”渲染成“通过审查”。
- 对题注和参考文献的漏识别做定向修复：Unicode 空格、章节号、中文题注、双栏错序、扫描页 OCR 子图；OCR 能力缺失时在配置中显式声明 `ocr_unavailable`，对应检查 `not_assessable`。
- `numbering._check_citations` 的 `reference_not_cited` advisory 只在“参考文献解析完整 + 正文引用编号抽取完整”时输出，否则降级或跳过。

### P1-8 在线核验性能与稳定性

- **后台任务**：沿用 `paper_audit/jobs.py` 的 `JobManager`；在线核查（`citation_metadata`、`reference_existence`）按篇或分片异步执行，通过 `emit()` 推送阶段进度（解析→参考文献解析→批量查 Crossref→汇总），前端断线可续看；单篇设置总时限，超时输出已完成结果 + `source_error` 计数，不卡住整篇。
- **批量与缓存**：对同一篇/同批次的参考文献去重（归一化 DOI、DOI 小写、题名归一化哈希）；`sources/resolver.py` 和 `data/sources.sqlite` 缓存按归一化 key 复用，保留 WAL；对失败请求做指数退避和一次重试，并按源统计超时/限流。
- **并发控制**：默认单篇外部请求 workers=2；评测 3 分片同时跑时通过共享缓存但限制总并发，避免互相触发限流；配置项集中在 `config.py`/check `default_config`，不在代码里写死。
- **覆盖率**：任务结果返回 `verified / to_verify / not_assessable / source_error / parse_incomplete` 计数与耗时，评测脚本直接汇总。
- **验收目标**（以本轮 40 篇、3 分片为基线重新测量）：单篇 p95 核验耗时 ≤ 180 秒、最长 ≤ 300 秒；40 篇 3 分片墙钟不超过 20 分钟；`source_error` 占比降到 5% 以下；任务中断后可从已完成条目续跑。

### P1-9 能力边界

- 在审查页与报告中对 `ai_image`、图片重复、数据伪造/篡改、论文工厂等**明确标注“当前版本未覆盖”**；离线模式下 `ai_image` 固定 `not_assessable`，理由写明“离线未启用图像检测”，不再显示为可评估。
- 不把 `numbering`/`numeric_accuracy` 的疑似结果包装成这些问题的替代结论；已知撤稿论文如果只命中解析误报，修完 P0-1/P0-2 后应为 0 finding，而不是继续制造噪音。
- 后续接入排期单独评估：AI 图像检测/图像重复检测（需外部模型或图像指纹）、撤稿/更正关联提醒（可先用现有撤稿源字段做 UI 提示）、文本异常模式（仅作不确定性提示，不自动定性）。本轮不承诺实现。

## 五、P2 方案

### P2-10 评测语料与 gold 集

- 扩展现有 manifest schema（`collect_targeted.py` / `collect_broad_fast.py` / `enrich_notices.py` 输出）：

  ```json
  {
    "doi": "...",
    "check": "numbering",
    "expected_status": "suspected|confirmed|advisory|not_assessable",
    "issue_type": "figure_missing|reference_title_error|...",
    "location": {"page": 3, "ref_label": "17", "quote": "..."},
    "evidence_url": "...",
    "notice_text": "...",
    "gold_verified": true
  }
  ```

- 语料分两层：
  - `stress/`：400 篇继续用于压力测试，只统计分布、解析失败率、误报样例；不计算召回率。
  - `gold/`：每项检查 10–20 篇人工确认过错误位置和错误类型的论文，只在这里计算 recall/precision；`reference_existence` 必须确认是假文献/DOI 错误，不能再用“搜索命中 references”充数。
- 评测报告固定输出四类计数：解析失败、证据不足、疑似、确认；同时输出每个 check 的解析覆盖率和比对覆盖对数。

### P2-11 解析质量闸门与误报反馈闭环

- 公共闸门：在核查基类/`CheckContext` 提供 `ctx.parse_warnings`、`ctx.parse_coverage`；各 check 的 confirmed 必须满足：
  - 依赖的原文对象已解析且置信度过阈值；
  - 证据可回查到原文（quote 位于原文/坐标存在）；
  - 没有触发 `references_incomplete`、`caption_parse_low`、`table_confidence_low` 等警告；
  - 满足该 reason_code 的语义闸门（如显式 `n/N`、DOI 记录题名与原文匹配）。
- UI 中 `confirmed` 与 `suspected` 都展示“证据/解析质量”摘要；如果 finding 依赖降级闸门，明确写“因解析不完整降为待核实”。
- 误报反馈：审查页对每条 finding 提供“这是误报”操作，记录 `review_id / check / reason_code / quote / 用户理由` 到本地或服务端存储；提供导出/转测试脚本，把确认误报转成 `tests/fixtures/r16_regressions/` 的回归条目。用户反馈不得直接修改评测结果，只能进入回归候选池经人工确认。
- 修改 `models.py` 时新增可选字段（如 `Finding.parse_quality: dict | None = None`、`PaperDoc.parse_warnings: list[str] = field(default_factory=list)`），保持向后兼容。

## 六、实施顺序与工作量估计

| 步骤 | 内容 | 依赖 | 估计 |
| --- | --- | --- | --- |
| 0 | 建回归测试骨架与样本快照：把本文列出的论文/引用号写进测试，固定当前误报输出 | 无 | 0.5–1 天 |
| 1 | P0-2 参考文献切分/去噪/DOI 修复 + P0-1 题注与编号闸门 | 步骤 0 | 2–3 天 |
| 2 | P0-4 数值上下文绑定与表格行/列角色 | P0-2 的表格/引用解析改动不冲突 | 1.5–2 天 |
| 3 | P0-5 作者/字段归一化与外部记录闸门 + P0-6 DOI 判定闸门 | P0-2 | 2–3 天 |
| 4 | P0-3 结果声明抽取与文本间比对 v1 | 步骤 0 | 3–5 天 |
| 5 | P1-8 在线任务/缓存/并发；P1-7 解析覆盖率和警告 | 步骤 1–3 | 2–4 天 |
| 6 | P2-10 gold 集、P2-11 反馈闭环与 UI 文案；P1-9 能力边界 | 步骤 1–5 | 1–2 天 |

关键顺序原则：先修解析与闸门（步骤 1–3）止损误报，再做结果一致性重做（步骤 4）；不要先调低阈值让数量好看。

## 七、验证流程与完成定义

**本地验证命令（PowerShell）**

```powershell
Set-Location 'D:\program111\论文审查'
$env:PA_LLM_REVIEW='0'
$env:PYTHONIOENCODING='utf-8'
$env:PYTHONPATH='D:\program111\论文审查'
& 'D:\python\python.exe' -m pytest
```

修改 parser 后先递增 `PARSER_VERSION`，清空 `corpus/r16-eval/parse_cache` 再跑评测，避免旧解析缓存掩盖修复。离线复跑命令沿用：

```powershell
& 'D:\python\python.exe' corpus/r16-eval/run_eval_r16.py <folder> --manifest <manifest> --out <out_dir> --mode offline --checks <check>
```

在线核验按 shard 复跑 `citation_metadata`、`reference_existence`，但必须等本地回归和离线四项先通过。

**完成定义（Definition of Done）**

1. 新增/更新测试全部通过，且没有为了让测试通过而放宽既有断言（项目规则 1）。
2. 本文“回归用例”中的具体论文/引用号在对应 check 下不再产生原误报；合成正例仍能检出。
3. 400 篇离线评测重跑后：`numbering` 针对性 5 篇 0 confirmed，`numeric_accuracy` 针对性 5 篇 0 finding，`result_consistency` 40 篇均有覆盖计数且无“没有识别到结果表格”占位，`broad general` 的 confirmed 抽检不再出现题注截断/首行合计/范围误报。
4. 在线 40 篇复测：`reference_existence` 无 `cureus.848 86` confirmed，`citation_metadata` 的已知 67 条误报样例全部消除；输出四类覆盖计数，`source_error` 重试与统计可见。
5. 审查界面/报告明确显示解析警告和能力边界；误报反馈可写入并导出为回归用例。
6. 更新 `docs/round16-evaluation-report.md` 或新增下一轮报告，记录修复前后数字与仍未解决项，不以旧报告数字冒充复测结果。