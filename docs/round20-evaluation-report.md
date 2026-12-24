# 第 20 轮评测报告：第 19 轮五项 P0 修复回归与 article_status 新增

> 日期：2026-12-21
> 基线：`15d35c7`（第 19 轮 P0-1/2/3/4/7 修复与备份）
> 本轮新增：P0-5 `article_status`（论文自身撤稿/更正状态检查）、前端撤稿提示、作者连字符名缩写修复
> 评测环境：`PA_LLM_REVIEW=0`（全程未开大模型复核）、`PARSER_VERSION=66`
> Python：`D:\python\python.exe`；分支：`fix/round11-cqvip-web-search`

## 1. 结论摘要

1. **验证通过**：全量 `pytest` **529 passed**；前端 `npm run build`（tsc + vite）通过；离线 7 个集合共 1000 篇 `errors=0`；在线 100 篇 `citation_metadata` + 100 篇 `reference_existence/article_status` `errors=0`。
2. **P0-1 编号误报显著收敛**：泛化 general 的 `numbering` 从 60 confirmed / 40 suspected 降到 **41 confirmed / 59 suspected**；已有针对性集编号召回保持（`10-1007-s11999-016-4739-x.pdf` 图 3/4 不存在仍 confirmed）。
3. **P0-2 宽表/数值误报基本清除**：泛化 general 的 `numeric_accuracy` 从 36 confirmed 降到 **3 confirmed**；针对性 `numeric_accuracy` 从 9 confirmed 降到 **1 confirmed**；剩余 confirmed 集中在 `ratio_mismatch` 的舍入/上下文边界。
4. **P0-3 在线引用信息误报下降**：`citation_metadata` suspected 从 194 降到 **132**，confirmed 保持 0；作者人数 139 → 82；第一作者 30 → 25（本轮补修 `Su X-D` 类连字符名缩写后由 30 降为 25）。
5. **P0-4 文献真实性稳定性改善**：`reference_existence` 的 `source_error` 从 432 降到 **0**；not_assessable 599 → 172；DOI 错配 suspected 34 → 25、confirmed 3 → 2。
6. **P0-5 新检查有效**：在 100 篇真实撤稿论文上，`article_status` 在线命中 **79/100**（68 confirmed + 11 suspected；离线再补 0 篇，与在线并集 79）；离线在 `known_issue` 100 篇中直接识别 46 篇首页 `RETRACTED` 标记。21 篇漏报主要是 Crossref 未挂撤稿关系（PLOS ONE 16 篇等）。
7. **仍需继续修**：泛化 general 的编号 confirmed 仍多为图注/表注漏解析导致的假阳性（尤其是大图号、罗马表号、公式编号）；在线引用信息作者人数/第一作者仍占 suspected 的 81%；针对性集对“更正通知类错误”的召回仍低。

## 2. 本轮修改清单

| 编号 | 修改 | 关键文件 |
|---|---|---|
| P0-1 | 编号引用上下文、粘连上标、罗马表号、公式范围/子编号、引用覆盖异常降级 | `paper_audit/checks/numbering.py`、`paper_audit/parser/sentences.py` |
| P0-2 | 宽表/多级表头/脚注混行拒绝、显式指标列校验、越界/占比降噪 | `paper_audit/checks/numeric_accuracy.py` |
| P0-3 | 作者拆分去年份/et al.、连字符名缩写不再当姓氏、期刊缩写与页码归一、题名 HTML 清理 | `paper_audit/parser/references.py`、`paper_audit/checks/citation_metadata.py` |
| P0-4 | 容器题名保护、参考文献相邻条目粘连拆分、details 增加 `not_assessable_total` | `paper_audit/checks/reference_existence.py`、`paper_audit/checks/_crossref.py`、`paper_audit/parser/references.py` |
| P0-5 | 新增 `article_status` 检查：离线首页 `RETRACTED/EXPRESSION OF CONCERN` 标记识别；在线 Crossref DOI/标题查询 `updated-by/relation/retracted` 状态；MAJOR confirmed/suspected，更正为 advisory | `paper_audit/checks/article_status.py`、`config/checks.yaml` |
| UI | 审查页在状态筛选条前显著展示论文撤稿/关注提示 | `frontend/src/pages/ReviewPage.tsx`、`frontend/src/styles.css` |
| 测试 | 新增 article_status 回归 6 条、P0-1~4 回归 5 条；核查项注册数 6→7 | `tests/test_round20_article_status.py`、`tests/test_round20_fixes.py`、`tests/test_checks.py`、`tests/test_api.py` |
| 解析版本 | `PARSER_VERSION` 65→66（作者缩写修复） | `paper_audit/parser/__init__.py` |

## 3. 离线评测结果（7 集合，PARSER_VERSION=66）

运行方式：`corpus/r20-eval/run_offline_all.py`，`PA_LLM_REVIEW=0`，7 集合分片并行（general 4 分片，其余各 2 分片）。首次冷缓存墙钟 **1657.1s**；解析缓存命中后复跑 **134.0s**。所有集合 `errors=0`。结果目录：`corpus/r20-eval/reports/offline/`。

### 3.1 与第 19 轮对比（confirmed / suspected，括号为涉及篇数）

| 集合 | 核查项 | 第19轮 | 第20轮 | 变化 |
|---|---|---:|---:|---|
| broad/general (400) | numbering | 60 / 40（29 / 19） | **41 / 59（25 / 26）** | confirmed −19 |
| | numeric_accuracy | 36 / 3（5 / 3） | **3 / 3（2 / 3）** | confirmed −33 |
| | result_consistency | 0 / 23（0 / 8） | 0 / 23（0 / 8） | 持平 |
| | article_status | — | 400 NA（离线无标记） | 新检查 |
| broad/known_issue (100) | numbering | 1 / 2（1 / 2） | 1 / 7（1 / 7） | suspected +5 |
| | numeric_accuracy | 1 / 0（1 / 0） | 0 / 0 | confirmed −1 |
| | result_consistency | 0 / 1（0 / 1） | 0 / 1（0 / 1） | 持平 |
| | article_status | — | **46 confirmed（46 篇）** | 新检查 |
| targeted/numbering (100) | numbering | 2 / 3（1 / 3） | 2 / 3（1 / 3） | 持平 |
| | numeric_accuracy | 5 / 3（1 / 3） | 5 / 3（1 / 3） | 持平 |
| | result_consistency | 0 / 7（0 / 4） | 0 / 7（0 / 4） | 持平 |
| targeted/numeric_accuracy (100) | numeric_accuracy | 9 / 2（5 / 2） | **1 / 2（1 / 2）** | confirmed −8 |
| | numbering | 3 / 2（2 / 2） | 3 / 9（2 / 5） | suspected +7 |
| | result_consistency | 0 / 16（0 / 6） | 0 / 16（0 / 6） | 持平 |
| targeted/result_consistency (100) | result_consistency | 1 / 5（1 / 2） | 1 / 5（1 / 2） | 持平 |
| | numeric_accuracy | 15 / 2（3 / 2） | 13 / 2（3 / 2） | confirmed −2 |
| | numbering | 0 / 4（0 / 4） | 0 / 8（0 / 7） | suspected +4 |
| targeted/citation_metadata (100) | citation_metadata | 99 NA | 99 NA | 离线模式 |
| | numeric_accuracy | 11 / 1（5 / 1） | **3 / 1（3 / 1）** | confirmed −8 |
| | numbering | 1 / 1（1 / 1） | 1 / 1（1 / 1） | 持平 |
| | result_consistency | 4 / 1（1 / 1） | 4 / 1（1 / 1） | 持平 |
| targeted/reference_existence (100) | reference_existence | 97 NA | 97 NA | 离线模式 |
| | numbering | 13 / 10（5 / 5） | 11 / 17（3 / 10） | confirmed −2 |
| | numeric_accuracy | 7 / 3（2 / 3） | 6 / 3（1 / 3） | confirmed −1 |
| | result_consistency | 0 / 22（0 / 4） | 0 / 22（0 / 4） | 持平 |
| | article_status | — | **27 confirmed + 1 suspected** | 新检查 |

补充：`targeted/numbering` 仍有 1 篇编号 confirmed（`10-1007-s11999-016-4739-x.pdf` 图 3/4 不存在）；`targeted/result_consistency` 仍有 1 篇 confirmed（`10-1007-s00586-010-1661-x.pdf` 摘要 58.7% vs 结果 58.9%），与第 19 轮一致。

### 3.2 article_status 离线验证

- `known_issue` 100 篇：46 篇首页/前两页出现 `RETRACTED` 等标记并 confirmed（`article_retracted`），其余 54 篇为 `article_status_offline`（NA）。
- `targeted/reference_existence` 100 篇真实撤稿论文：27 confirmed + 1 suspected；其余 72 篇 NA（PDF 本身未带撤稿水印，PDF 不是撤稿通知页）。
- 更正类：`numbering/numeric_accuracy/citation_metadata` 各 1 篇、`result_consistency` 5 篇命中 `article_corrected`（advisory）。

## 4. 在线评测结果（针对性集 100 篇各）

> 数据来自作者缩写修复后的最终重跑（`PARSER_VERSION=66`）。第二次运行使用 Crossref 持久缓存，`retry_count=1`；首次冷运行墙钟 1656.3s，最终缓存命中重跑墙钟 1009.5s。结果目录：`corpus/r20-eval/reports/online/`。

### 4.1 citation_metadata（100 篇）

| 指标 | 第19轮 | 第20轮 |
|---|---:|---:|
| 论文数 / errors | 100 / 0 | 100 / 0 |
| total_references / resolvable | 6298 / 6298 | 6298 / 6298 |
| verified | 5111（81.2%） | **5404（85.8%）** |
| compared | 4844 | 5139 |
| confirmed / suspected / advisory | 0 / 194 / 481 | **0 / 132 / 545** |
| 带 confirmed/suspected 的论文 | 50 / 100 | 50 / 100 |
| 总耗时求和 / 单篇最长 | 14022.1s / 689.27s | 3717.4s / 171.02s（缓存复跑） |

suspected 132 条原因分类：

| 计算项 | 条数（第19轮） | 条数（第20轮） | 典型样本 |
|---|---:|---:|---|
| 作者人数不一致 | 139 | **82** | `10-1007-s00253-024-13287-z.pdf` [33]：`Garcia-Riaño` 被拆成两位作者，文中 3 人、记录 4 人 |
| 第一作者不一致 | 30 | **25** | `10-1016-j-prevetmed-2022-105617.pdf` [79]：`Huntington` vs `BERNARDO`；`10-3389-fnut-2024-1470834.pdf` [5]：`Brittany` vs `Graf`（名/姓顺序误判） |
| 页码不一致 | 10 | 13 | `10-1017-S2045796025000058.pdf` [19]：264-269 vs 889-896 |
| 发表来源不一致 | 9 | 7 | `10-17085-apm-24142.pdf` [10]：来源字段粘连 |
| DOI 不一致 | 2 | 2 | `10-1186-s13063-022-06255-3.pdf` [83] |
| 题名不一致 | 3 | 2 | `10-3389-fchem-2018-00092.pdf` [94] |
| 年份不一致 | 1 | 1 | `10-3389-fnut-2021-718356.pdf` [285] |

advisory 545 条：发表来源 454、页码 57、年份 34。连字符名缩写修复已消除部分 `X-D`/`S-J`/`Vg` 类第一作者误报，但名/姓顺序和复合姓仍是主要噪声源。

### 4.2 reference_existence（100 篇）

| 指标 | 第19轮 | 第20轮 |
|---|---:|---:|
| 论文数 / errors | 100 / 0 | 100 / 0 |
| total_references | 6288 | 6293 |
| verified | 4976（79.1%） | **5359（85.2%）** |
| to_verify | 743（not_found 407 / weak_match 295 / doi_not_found 41） | 796（not_found 438 / weak_match 312 / doi_not_found 46） |
| not_assessable findings | 599（source_error 432、parse_incomplete 122、type_not_supported 44、doi_not_in_crossref 1） | **172（parse_incomplete 122、type_not_supported 49、doi_not_in_crossref 1、source_error 0）** |
| DOI 错配 findings | confirmed 3 + suspected 34 | **confirmed 2 + suspected 25** |
| 被引文献已撤稿 advisory | 68 | 72 |
| 带 confirmed/suspected 的论文 | 17 / 100 | 16 / 100 |
| 总耗时求和 / 单篇最长 | 14848.5s / 722.5s | 4138.8s / 321.75s（缓存复跑） |

**重点变化**：`source_error` 从 432 清零；`not_assessable` 从 599 降至 172；DOI 错配从 37 条降至 27 条；剩余 confirmed 2 条仍需人工复核（可能是预印本/版本差异或标题解析粘连）。

### 4.3 article_status 在线验证（同一批 100 篇真实撤稿论文）

| 指标 | 数值 |
|---|---:|
| 论文数 / errors | 100 / 0 |
| confirmed / suspected | **68 / 11** |
| 命中率（confirmed+suspected） | **79 / 100** |
| 离线命中并集 | 79 / 100（离线 27 confirmed +1 suspected，均被在线覆盖或在线另有命中） |
| 漏报 | 21 篇（PLOS ONE 16 篇、JCI Insight 2 篇、BMC 1 篇、IJN 1 篇、KJPP 1 篇） |
| 典型命中 | `10-1002-ctm2-707.pdf`（撤稿声明 DOI 10.1002/ctm2.70025）、`10-1007-s10142-023-01027-x.pdf`、`10-1038-s41598-017-12056-5.pdf`（PDF 首页 RETRACTED ARTICLE） |
| details | 54 条带 `checked_records`（Crossref 记录流水），79 条 finding 均带 location/bbox |

漏报的 21 篇在 Crossref 记录中未挂 `updated-by` 撤稿关系，且 PDF 首页没有撤稿水印；后续需接入 Europe PMC / OpenAlex / Retraction Watch 作为补充源。

## 5. 剩余问题清单（第 21 轮候选）

### P0（影响可用性/结论可信度）

1. **编号检查仍受图注/表注/公式解析覆盖不足影响（R20-P0-1）**
   - 泛化 general 仍有 41 confirmed（25 篇）/ 59 suspected（26 篇）。
   - 抽检多为假阳性：`10-1126-science-aaa0472.pdf` 只解析到图 1，但正文引图 2–4；`10-1029-2021jb023120.pdf` 只解析到图 2–10，正文引图 1/12–15；`10-1017-9781009157926-001.pdf` 只解析表 9，正文引表 2/3/5/6/8/10–12/17；`10-1111-jofi-12505.pdf` 罗马表号只识别 Table V，Table II/III/IV/VI 仍未识别；`10-1257-aer-20130456.pdf`、`10-1093-restud-rdae007.pdf` 公式编号为 0 但正文引用公式。
   - 建议：当图/表/公式识别数量极少（≤2）或缺失号超过已知最大号+2 时统一降级为 suspected/NA；补强多栏图注与罗马数字表注解析；公式编号解析补充。
2. **数值检查剩余 confirmed 存在舍入/上下文配对误报（R20-P0-2）**
   - `10-3390-jpm15090435.pdf` 第 1 页 `2/11 (2.0%)` 被按 2/11 计算；`10-1007-s00066-017-1229-3.pdf` 51/65 (79%) 因四舍五入被报；`10-1038-s41540-019-0097-0.pdf` 15/319 (4.8%) 0.1 个百分点差异。
   - 建议：百分比校验允许 ±1 个百分点（或按原文分母/上下文配对），避免把正常四舍五入和并列分组当错误。
3. **citation_metadata 作者人数/姓名解析仍是主要误报源（R20-P0-3）**
   - 132 条 suspected 中作者人数 82、第一作者 25；复合姓（`Garcia-Riaño`）、名姓顺序（`Daniel Walton` 被取 Daniel）、`et al.` 截断、`Tın Ö` 等仍是典型。
   - 建议：按“姓, 名”与“名 姓”格式识别、合并连字符/空格复合姓；作者人数差异区分“文中截断（et al.）”与真实人数不符，必要时降 advisory。
4. **reference_existence 仍有 27 条 DOI 错配与 796 条 to_verify（R20-P0-4 余量）**
   - 2 条 confirmed 仍可能来自版本差异/解析粘连；`not_assessable` 172 条中 122 条是 reference_parse_incomplete。
   - 建议：在 confirmed 前增加“按题名+作者相似度二次确认”，无法确认降 suspected；继续补解析覆盖率。
5. **article_status 召回 79%，漏报集中在 Crossref 无撤稿关系的出版社（R20-P0-5 余量）**
   - 21 篇漏报：PLOS ONE 16、JCI Insight 2、BMC 1、IJN 1、KJPP 1。
   - 建议：增加 Europe PMC / OpenAlex / Retraction Watch 交叉查询；UI 已加显著提示但未做浏览器端到端验证。
6. **针对性集对新检查仍是低召回（R20-P0-6）**
   - `targeted/numbering` 1 篇 confirmed、`targeted/numeric_accuracy` 1 篇 confirmed、`targeted/result_consistency` 1 篇 confirmed；更正通知正文多数只有 DOI 或模板文字，无法定位具体错误。
   - 建议：建立 50–100 篇人工金标（含错误位置/正确值），区分“算法漏报”与“语料无细节”。

### P1（体验与评测可信度）

7. **在线耗时仍偏高**：缓存复跑 citation 3717.4s、reference 4138.8s，单篇最长 321.75s，10 分片并行墙钟 1009.5s；冷启动首轮 1656.3s。缓存只缓存在 `data/sources.sqlite`，首次或缓存过期仍会慢。
8. **泛化语料与金标局限（R19-P1-9 未变）**：general 400 篇仍全英文；targeted 通知正文多数只有 DOI；缺少多语言与人工标签。
9. **UI/解析覆盖提示**：离线 `article_status` NA 400 篇在页面上只作为普通 NA 计数出现，未说明“无 DOI/未联网”；其他检查的 parse_incomplete 也没有显著展示。
10. **正文/参考文献跨库一致性**：citation_metadata 的 advisory 发表来源 454 条仍多（期刊缩写 vs 全称/来源字段粘连），会淹没真正的问题。

## 6. 产物与复现

- 第 20 轮离线报告：`corpus/r20-eval/reports/offline/{general,known_issue,numbering,numeric_accuracy,result_consistency,citation_metadata,reference_existence}/`
- 第 20 轮在线报告：`corpus/r20-eval/reports/online/{citation_metadata,reference_existence}/`（reference_existence 包含 article_status findings）
- 汇总文件：`corpus/r20-eval/online_summary_citation.txt`、`online_summary_reference.txt`、`online_summary_article_status.txt`、`offline_issue_samples.txt`
- 评测脚本：`corpus/r20-eval/run_offline_all.py`、`run_online_all.py`；`corpus/r16-eval/run_eval_r16.py` 的 `ALL_CHECKS` 已加入 `article_status`
- 回归测试：`tests/test_round20_article_status.py`、`tests/test_round20_fixes.py`

复现核心命令（PowerShell，`PA_LLM_REVIEW=0`）：

```powershell
$env:PYTHONPATH='D:\program111\论文审查'
$env:PA_LLM_REVIEW='0'
$env:PYTHONIOENCODING='utf-8'
& 'D:\python\python.exe' -m pytest -q
& 'D:\python\python.exe' 'corpus\r20-eval\run_offline_all.py'
& 'D:\python\python.exe' 'corpus\r20-eval\run_online_all.py'
```

## 7. 下一步建议

1. 先修 R20-P0-1（覆盖率不足时统一降级）与 R20-P0-2（占比舍入容忍），这两项决定泛化语料上 confirmed 是否可交付。
2. 用人工金标（50–100 篇）重评针对性集，停止把更正通知数量当作召回金标。
3. 给 article_status 增加 Europe PMC/OpenAlex 状态查询，并补前端 e2e 截图验证撤稿提示。
4. 继续压缩 citation_metadata 作者解析与 advisory 噪声后再扩大语料。