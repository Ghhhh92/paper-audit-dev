# 中文样例论文中预埋的错误

| 文件 | 格式 | 用途 |
|---|---|---|
| `zh_sample.pdf` | 期刊论文，xelatex 双栏，GB/T 7714 参考文献 | 含预埋错误 |
| `zh_clean.pdf` | 同上 | 改正了全部错误，检查误报 |
| `zh_thesis_sample.pdf` | 学位论文，Word 导出（LibreOffice），按章编号（图2-1、表3-1、式(2-1)），上标引用，三线表 | 含预埋错误 |
| `zh_thesis_clean.pdf` | 同上 | 改正了全部错误，检查误报 |
| `zh_thesis_full.pdf` | 完整学位论文结构：封面、中英文摘要、带引导点的目录和图表目录、每章不同的页眉、页脚页码、跨页段落 | 内容没有错误，检查论文结构引起的误报 |
| `zh_thesis_sample.docx` | `zh_thesis_sample.pdf` 的 Word 原文件 | 任务 T13（上传 Word）使用 |
| `zh_radar.pdf` | 仿《雷达学报》排版（内容虚构）：页眉、首页著录信息和引用格式行、中英双语图注表注、带中文坐标轴文字的矢量图、中英双语参考文献、文末作者简介和责任编辑 | 复现真实论文上报告的误报，测试见 `tests/test_real_papers.py` |

生成脚本在 `src/`，需要在该目录中运行（需要 xelatex、Noto Serif CJK SC 字体、LibreOffice、python-docx）。测试直接使用提交的 PDF，不需要这些工具。

“状态”一列：**已实现** 表示当前代码能正确报告；**T9**–**T11** 表示由第二阶段对应任务完成后才能报告（或才能消除误报），见 `TRAE_GUIDE.md`。

## zh_sample.pdf

| # | 原文 | 错在哪里 | 核查项 | 原因代码 | 结论 | 状态 |
|---|---|---|---|---|---|---|
| 1 | 近期综述[5,7] | 参考文献只有 6 条 | numbering | citation_number_missing | 确认问题 | 已实现 |
| 2 | 参考文献 [6] | 正文从未引用 | numbering | reference_not_cited | 提示 | 已实现 |
| 3 | 学生30人（26.0%） | 分母 120，应为 25.0% | numeric_accuracy | ratio_mismatch | 确认问题 | T10 |
| 4 | 由82.1%提升至87.6%，相对提高了5.5% | 5.5 是百分点差，相对提高应为 6.70% | numeric_accuracy | relative_vs_pp_mixup | 确认问题 | T10 |
| 5 | 共收集200张图像，其中120张用于训练，70张用于测试 | 120 + 70 ≠ 200 | numeric_accuracy | sum_mismatch | 疑似问题 | T10 |
| 6 | 训练曲线见图3 | 只有图 1、图 2 | numbering | figure_number_missing | 确认问题 | 已实现 |
| 7 | 图2(e)给出了混淆矩阵 | 图 2 只有 (a)–(d) | numbering | subfigure_missing | 确认问题 | 已实现 |
| 8 | 损失函数见式(1)和式(2) | 只有公式 (1) | numbering | equation_number_missing | 确认问题 | 已实现 |
| 9 | 表 2 | 正文从未提及 | numbering | table_not_mentioned | 提示 | 已实现 |
| 10 | 表 2 合计行“异常”列 85 | 50 + 30 = 80 | numeric_accuracy | table_total_mismatch | 确认问题 | 已实现 |
| 11 | 参考文献 [5] | 虚构文献，DOI 10.9999/fake.2022.001 在 doi.org 也不存在 | reference_existence | doi_not_found | 待核实 | 已实现 |
| 12 | 参考文献 [3] | （模拟 Crossref 记录把 Bengio 列为第一作者） | citation_metadata | metadata_mismatch | 疑似问题 | 已实现 |
| 13 | 图 1 显微照片 | （模拟接口返回 0.95） | ai_image | ai_generated_suspected | 疑似问题 | 已实现 |
| 14 | 摘要、结论：准确率达到85.3% | 表 1 中 本文方法 / CellBench 为 84.27 | result_consistency | text_table_mismatch | 疑似问题 | 已实现 |
| 15 | 在所有数据集上均优于对比方法 | BloodCell 上 ViT 92.0 > 91.2 | result_consistency | superlative_contradicted | 疑似问题 | 已实现 |
| 16 | 参考文献 [6] 周志华《机器学习》 | 中文图书，Crossref 没有收录 | reference_existence | cjk_not_supported | 无法判断 | 已实现 |

不应报告的写法（检查误报）：

| 原文 | 说明 | 状态 |
|---|---|---|
| 专家45人（37.5%） | 45/120 = 37.5%，正确 | 已实现（不报） |
| 本文方法在CellBench上的准确率为84.27%，在BloodCell上为91.2% | 与表 1 一致；中文语序是列名在数值前面 | 已实现（不报） |
| 该数据集代表3种常见细胞类型 | “代表” 不是 “表3” | T9（目前误报 “表 3 不存在”） |
| 选取视图4作为参照 | “视图” 不是 “图4” | T9（目前误报 “图 4 不存在”） |
| 参考文献 [1]–[4]（GB/T 格式的英文文献） | 作者 “HE K” 姓在前，应能核实 | 已实现（不报） |

## zh_thesis_sample.pdf

与 zh_sample 相同的错误类型，写法换成学位论文常见的说法：

| # | 原文 | 核查项 | 原因代码 | 状态 |
|---|---|---|---|---|
| 1 | 近期综述[5,7]（上标） | numbering | citation_number_missing | 已实现 |
| 2 | 本研究共纳入受试者120例，其中男性45例（37.5%），女性30例（26.0%） | numeric_accuracy | ratio_mismatch | T10 |
| 3 | 共采集图像200张，其中训练集120张，测试集70张 | numeric_accuracy | sum_mismatch | T10 |
| 4 | 准确率由82.1%提升至87.6%，相对提升了5.5% | numeric_accuracy | relative_vs_pp_mixup | T10 |
| 5 | 各类别准确率如图3-2所示 | numbering | figure_number_missing（图 3-2） | 已实现 |
| 6 | 表3-2 合计行“异常”列 85 | numeric_accuracy | table_total_mismatch | 已实现 |
| 7 | 表3-2 | numbering | table_not_mentioned | 已实现 |
| 8 | 摘要、结论 85.3% | result_consistency | text_table_mismatch | 已实现 |
| 9 | 在所有数据集上均取得最优结果 | result_consistency | superlative_contradicted | 已实现 |
| 10 | 参考文献 [5] 虚构 DOI | reference_existence | doi_not_found | 已实现 |

不应报告：`式(2-1)`（公式编号 2-1 存在）、`发表2篇论文`、`代表4类细胞`（后两条 T9 之前会误报 “表 2/表 4 不存在”）。

## zh_thesis_clean.pdf、zh_clean.pdf

除模拟数据本身带来的两项（[3] 第一作者、图片 AI 检测分数）和中文图书 [6] 的“无法自动核验”外，不应报告任何问题。
T9 完成前，zh_clean 上会误报 “图 4”“表 3” 不存在，zh_thesis_clean 上会误报 “表 2”“表 4” 不存在。

## zh_thesis_full.pdf

内容没有错误。用于检查：封面上的“本科毕业论文”不被当成题名；目录、图表目录中的条目不被当成章节标题和图注；
页眉（“第1章 绪论”等）不被当成章节标题、不切断跨页的句子；页脚页码被去掉。
`tests/test_zh.py::test_full_thesis_no_false_positives` 要求除 [3] 第一作者（模拟数据）外没有任何发现项。

## zh_radar.pdf

复现用户在真实《雷达学报》论文上遇到的两个误报：文末“作者简介”被当成参考文献（报“参考文献 [35]–[39] 没有被引用”），
图 8 明明存在却报“不存在”（图注与图内坐标轴文字分在同一块）。内容为虚构，排版要素与原刊一致。

| # | 原文 | 应有结果 | 核查项 | 原因代码 |
|---|---|---|---|---|
| 1 | 表 1 “三特征”行 VH 列 “08630”（原刊真实存在的排印错误的写法） | 疑似问题：疑似应为 0.8630 | numeric_accuracy | table_number_malformed |
| 2 | 文末 “作 者 简 介” 及 4 段作者简介、“（责任编辑：某某）” | 不是参考文献（kind="back"），参考文献只有 [1]–[15] | — | — |
| 3 | 图 2 浮动到参考文献所在的栏，图注上方是坐标轴文字 | 图 2 存在，不报“不存在”；坐标轴文字不混入参考文献 [4] | numbering | — |
| 4 | 首页 “引用格式：…[J]. 雷达学报…”、页脚 “收稿日期…基金项目…” | 不进入句子，不当参考文献 | — | — |
| 5 | “所提MFF检测器的检测概率为0.9870 …；实际虚警率为0.0004，在所有检测器中最低” | 不报：MFF 认作本文方法（表中没有 “本文方法” 行），虚警率越小越好 | result_consistency | — |
| 6 | 中文参考文献后接不编号的英文译文 | 归入上一条，不单独成条 | — | — |

除第 1 条外不应报告任何问题（`test_radar_paper_findings`）。

## 关于 zh_thesis_clean.pdf 的一处说明

“共纳入受试者120例，其中男性45例（37.5%），女性30例（25.0%）” 中两个占比各自都算对了，但 45 + 30 ≠ 120，
所以任务 T10 完成后这里会报一条 sum_mismatch（疑似问题）。这是样例本身的不一致，不是误报。

