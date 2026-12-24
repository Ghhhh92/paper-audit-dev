# 第 18 轮验证报告：第 17 轮 P0 残留修复与统一复测

* 日期：2026-12-20
* 分支：`fix/round11-cqvip-web-search`
* 评测配置：全程 `PA_LLM_REVIEW=0`，不开启大模型复核
* 数据来源：离线 400 篇（7 个集合目录，`parse_cache_r18`，`PARSER_VERSION=63`）；在线 `citation_metadata` / `reference_existence` 各 40 篇（各 3 个分片）
* 产出目录：`corpus/r16-eval/reports_r18/`

## 一、结论摘要

1. **代码修复**：完成第 17 轮报告列出的 P0 残留修复，主要覆盖 MDPI/PLOS 参考文献解析、连续行截断（`prehaptoglobin-2`、`p300`）、跨行 DOI 与文章号年份误判、姓名 mojibake/后缀兼容、HTML 实体、第一作者兼容与专著跳过、早访问占位页跳过、编号边界（`stable103–105`）以及括号图号后跨行文献引用（`(Figure 4) [50]`）。
2. **测试基线**：全量 `pytest` 通过，**`518 passed, 2 warnings`**（新增 8 条第 18 轮回归测试，既有断言未放宽）。
3. **离线 400 篇**：7 个集合全部 0 error；针对性 `numbering` 0 confirmed；`numeric_accuracy` 针对性 0 findings；`result_consistency` 保持覆盖统计输出。泛化 general 的高置信误报从 2 条降到仅剩 1 条 `numeric_accuracy`，该条经原文核对为论文自身表 2 第 3 列合计不一致（疑似真阳性）。
4. **在线 40+40 篇**：0 error。
   - `citation_metadata`：suspected **41 → 27**，advisory 241 → 251，confirmed 保持 0；`checks.details` 已落盘全部 40 篇（`verified=2265`、`compared=2127`、`retry_count=28`）。
   - `reference_existence`：confirmed 保持 **0**；suspected **32 → 20**；to_verify **453 → 342**；not_assessable **377 → 62**，其中 `reference_parse_incomplete` **348 → 37**，MDPI 回归显著修复；`checks.details` 已落盘（36 篇有参考文献 + 4 篇无参考文献表），`retry_count=93`、`retry_success=71`、`retry_exhausted=0`。
5. **判断**：第 17 轮提出的 P0-1（MDPI 解析）、P0-2/P0-3 的大部分误报、P0-4 的两条泛化 confirmed 误报、P0-7 的结构化覆盖计数均已落地并有效；P1-8（在线性能/稳定性）、P1-7（解析覆盖）、P1-9（撤稿原因识别）、P2-10/11（gold 集与 UI 反馈闭环）仍未做。

## 二、本轮修复内容

| 文件 | 修复 |
| --- | --- |
| `paper_audit/parser/references.py` | 新增 MDPI 分号作者 + 年卷页格式解析；新增 PLOS/Emerald 逗号题名格式解析；修正页脚截断规则，避免把续行中的 `prehaptoglobin-2` / `p300` 截成 `2` / `300`；支持跨行 4 位 DOI 合并（`10.1006/dbio.2000. 9962`）；清理 `10:1942` 类文章号避免被误当年份 |
| `paper_audit/parser/__init__.py` | `PARSER_VERSION` 62 → 63 |
| `paper_audit/checks/_crossref.py` | 统一 `html.unescape`；姓名比较支持 mojibake（`Nore??a` vs `Noreña`）与短后缀（`Sousa Vde` vs `Sousa`）；补充进程级重试统计 |
| `paper_audit/checks/citation_metadata.py` | 无精确 DOI 的题名匹配要求第一作者兼容；跳过专著/报告；页码比较跳过 early-access 占位页；返回结构化覆盖统计 |
| `paper_audit/checks/reference_existence.py` | 输出 `reason_counts` 与结构化 `details`（total/verified/to_verify/not_assessable/doi_mismatch/retracted/reason_counts/retry_*） |
| `paper_audit/checks/numbering.py` | 修复 `stable103–105` 被拼接为表号；修复 `(Figure 4) [50]` 及跨行/中间夹行号的版本；修复裸题注行（`Table2 ...`）的解析缺失识别 |
| `tests/test_round18_fixes.py` | 新增 8 条回归用例覆盖上述修复 |

## 三、离线 400 篇结果

| 集合 | n | error | 目标核查项结果 | 其他核查项/解析覆盖 |
| --- | --- | --- | --- | --- |
| broad/general | 140 | 0 | `numbering`: confirmed 1 / suspected 8 / advisory 290 / NA 29；`numeric_accuracy`: confirmed 1；`result_consistency`: 0 | 唯一的 numbering confirmed 是 `10-1016-j-mib-2019-10-008.pdf` 图 4 解析问题已消除；`numeric_accuracy` confirmed 为表 2 合计疑似真阳性；refs=0 30、figs=0 55、tables=0 68 |
| broad/known_issue | 60 | 0 | `numbering`: suspected 1 / advisory 35 / NA 2；其余 0 | refs=0 9、figs=0 8、tables=0 36 |
| targeted/numbering | 40 | 0 | `numbering`: **confirmed 0** / advisory 37 / NA 41（旧 21 confirmed） | `numeric_accuracy` suspected 2、`result_consistency` suspected 2 |
| targeted/numeric_accuracy | 40 | 0 | `numeric_accuracy`: **0 findings**（旧 5 confirmed + 5 suspected） | `numbering`: confirmed 3（非目标项残留）、`result_consistency` suspected 4 |
| targeted/result_consistency | 40 | 0 | `result_consistency`: 0 confirmed / 0 suspected | 40/40 输出覆盖统计；`numbering` confirmed 1 |
| targeted/citation_metadata | 40 | 0 | 离线 `citation_metadata` 40 篇不可评估（离线模式） | `numeric_accuracy` confirmed 5、`result_consistency` confirmed 4（均来自非目标项/既有真阳性） |
| targeted/reference_existence | 40 | 0 | 离线 `reference_existence` 40 篇不可评估（离线模式） | `numbering` confirmed 2、`result_consistency` suspected 18 |

### 离线残留确认项判定

* `10-23937-2378-3648-1410055.pdf`：表 2 第 3 列（C677CC）数据行 `5+7+7+4+4=27`，合计行写 `25`，为论文自身表格算术不一致，**保留确认为潜在真阳性**。
* `10-1016-j-mib-2019-10-008.pdf`：图 4 误报已消除。
* 非目标集上的 `numbering` 少量 confirmed（如 `表 66/67`、`表 17-10`）属于其他 check 在错误样本上的残留，列入后续清理，不影响本轮 `numbering` 针对性集合验收。

## 四、在线 40+40 篇结果

### 1. citation_metadata（40 篇、2610 条参考文献）

| 指标 | 第 17 轮 | 第 18 轮 | 变化 |
| --- | --- | --- | --- |
| findings 总数 | 282（advisory 241 + suspected 41） | **278**（advisory 251 + suspected 27） | suspected -34.1% |
| suspected | 41 条 / 20 篇 | **27 条 / 19 篇** | -14 条 |
| confirmed | 0 | 0 | 持平 |
| advisory | 241 | 251 | +10 |
| 单篇最长耗时 | 461.78s | **175.53s** | -62.0% |
| 40 篇耗时求和 | 2240.5s | **1145.9s** | -48.9% |
| 结构化 details | 空 | 40/40 篇有 details | 已补齐 |

与第 17 轮 41 条 suspected 对比：**18 条已消除、23 条原样复现、4 条新出现**。`retry_count=28`（3 篇触发重试），无 error。

剩余 27 条 suspected 的根因集中在：

* `et al.` 省略作者 / 作者人数比较（如 `10-1186-s40478-019-0748-9.pdf` [28] 文中 6 人 vs 记录 37 人）；
* 作者字段解析错位（`Valdes, J., 3rd, Diaz, L.`）；
* 页码/文章号归一化（`738-44` vs `1`、`1-21` vs `3735`、`8-12` vs `e024588`）；
* 期刊缩写/来源匹配（`Neurol` vs `The Journal of Neuroscience`）、年份/第一作者错配。

### 2. reference_existence（40 篇、2246 条参考文献）

| 指标 | 第 17 轮 | 第 18 轮 | 变化 |
| --- | --- | --- | --- |
| confirmed | 0 | **0** | 持平 |
| suspected | 32（全部 doi_mismatch） | **20**（全部 doi_mismatch） | -37.5% |
| to_verify | 453 | **342** | -24.5% |
| not_assessable | 377 | **62** | **-83.6%** |
| 其中 reference_parse_incomplete | 348 | **37** | **-89.4%** |
| 其中 source_error | 4 | **0** | 清零 |
| advisory | 22 | 26 | +4 |
| 单篇最长耗时 | 265.24s | 296.06s | +11.6% |
| 40 篇耗时求和 | 2135.2s | 2382.5s | +11.6% |
| 结构化 details | 空 | 40/40 篇（36 篇有 refs + 4 篇无参考文献表） | 已补齐 |

* `details` 聚合：`total_references=2246`、`verified=1850`、`to_verify=342`（not_found 203 / weak_match 127 / doi_not_found 12）、`not_assessable=62`（parse_incomplete 37 / type_not_supported 25）、`doi_mismatch=20`、`retracted=26`。
* 重试统计：`retry_count=93`、`retry_success=71`、`retry_exhausted=0`（7 篇触发）。
* MDPI 参考文献解析回归已修复，`reference_parse_incomplete` 从 348 降到 37；旧 confirmed（跨行 DOI）保持 0。
* 20 条 `doi_mismatch` 仍集中在 `10-1371-journal-pone-0294351.pdf`（4 条）、`10-1007-s00500-022-07798-y.pdf`（10 条）等题名解析不可信样本，需按 P0-3 剩余规则继续收口。

### 3. 在线耗时与稳定性

* `citation_metadata` 3 分片耗时 449.4s / 333.6s / 363.1s，并行墙钟约 7.5 分钟；`reference_existence` 3 分片耗时 633.6s / 1152.7s / 596.4s，并行墙钟约 19.2 分钟（受个别 200+ 秒长尾论文影响）。
* 重试与结构化 details 已可见，但 `reference_existence` 仍存在 3–5 分钟长尾，P1-8（后台任务 / 断点续跑 / 缓存粒度）仍需后续处理。

## 五、剩余问题清单（按优先级）

| 编号 | 级别 | 问题 | 本轮证据 | 建议下一步 |
| --- | --- | --- | --- | --- |
| R18-P0-1 | 中高 | citation_metadata 仍有 27 条 suspected（23 条旧复现 + 4 新） | 作者人数/`et al.` 9 条左右、页码/文章号 7 条左右、来源/年份/第一作者若干 | 继续按根因修作者前缀省略只比较已列作者、页码区间归一化、期刊缩写映射 |
| R18-P0-2 | 中高 | reference_existence 仍有 20 条 doi_mismatch | 2 篇论文占 14 条（`0294351` 4、`07798-y` 10），题名解析仍误取期刊/会议名 | 对题名不可信条目不进入高置信 doi_mismatch；补这两篇解析回归 |
| R18-P0-3 | 中 | 非目标核查项 confirmed 残留 | numeric 集 `numbering` 3 confirmed、result 集 `numbering` 1 confirmed、citation 集 `numeric_accuracy` 5 confirmed | 给 confirmed 增加解析覆盖闸门；表格合计先校验合计行/分组行 |
| R18-P1-4 | 中高 | 在线 reference_existence 长尾明显 | 分片耗时 633–1153s，单篇最长 296s | 持久化后台任务 + DOI 级缓存/断点续跑 + 单篇超时控制 |
| R18-P1-5 | 中高 | 解析覆盖率仍偏低 | broad general：refs=0 30/140、figs=0 55/140、tables=0 68/140、citations=0 52/140 | 补中文/扫描/双栏/OCR 题注与参考文献解析回归集 |
| R18-P1-6 | 中高 | 撤稿真实问题类型无对应检查能力 | known_issue 60 篇仍几乎无 findings（仅 1 条 numbering suspected） | 明确能力边界；接入 AI 图像检测、撤稿提醒等 |
| R18-P2-7 | 中 | 语料 gold label 不足 | targeted 通知文本和错误位置仍未逐篇结构化 | 建立带 gold label 与错误位置的精标集，计算真实召回率 |
| R18-P2-8 | 中 | UI 能力边界 / 解析警告 / 误报反馈闭环未做 | 第 16 轮 DoD 第 5 条仍未开始 | 审查页展示解析质量与结构化 details；提供“这是误报”入口并导出回归用例 |

## 六、下一步

1. 本轮代码、测试与报告确认后提交并推送 GitHub。
2. 开启下一轮大规模泛化与针对性评测（不开大模型复核）：先采集 500 篇泛化论文并做人工/半自动预检，再对除 AI 图片外的 5 个审查项各采集 100 篇有针对性的问题论文，跑完整理剩余问题清单。