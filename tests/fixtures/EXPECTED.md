# 样例论文中预埋的错误

`sample_paper.pdf` 是一篇两页的双栏论文，专门埋入了下列错误。`clean_paper.pdf` 内容相同但改正了全部错误，任何核查项都不应在它上面报告问题。

| # | 原文 | 错在哪里 | 核查项 | 原因代码 | 结论 | 状态 |
|---|---|---|---|---|---|---|
| 1 | Recent surveys [5, 7] | 参考文献只有 6 条，没有 [7] | numbering | citation_number_missing | 确认问题 | 已实现 |
| 2 | 参考文献 [6] | 正文从未引用 | numbering | reference_not_cited | 提示 | 已实现 |
| 3 | 30 (26.0%) were students | 分母是 120，30/120 = 25.0% | numeric_accuracy | ratio_mismatch | 确认问题 | 已实现 |
| 4 | from 82.1% to 87.6%, a relative improvement of 5.5% | 5.5 是百分点差，相对提高应为 6.70% | numeric_accuracy | relative_vs_pp_mixup | 确认问题 | 已实现 |
| 5 | A total of 200 images …, of which 120 … and 70 … | 120 + 70 = 190 ≠ 200 | numeric_accuracy | sum_mismatch | 疑似问题 | 已实现 |
| 6 | Training curves are given in Fig. 3 | 论文只有图 1、图 2 | numbering | figure_number_missing | 确认问题 | 已实现 |
| 7 | Fig. 2e shows the confusion matrix | 图 2 只有子图 (a)–(d) | numbering | subfigure_missing | 提示 | 已实现 |
| 8 | The loss follows Eq. (1) and Eq. (2) | 只有公式 (1) | numbering | equation_number_missing | 确认问题 | 已实现 |
| 9 | 表 2 | 正文从未提及 | numbering | table_not_mentioned | 提示 | 已实现 |
| 10 | 表 2 Total 行 Abnormal 列 85 | 50 + 30 = 80 | numeric_accuracy | table_total_mismatch | 确认问题 | 已实现 |
| 11 | 参考文献 [5] | 虚构文献，DOI 10.9999/fake.2022.001 不存在 | reference_existence | doi_not_found | 待核实 | 已实现 |
| 12 | 参考文献 [3] | （测试中的模拟 Crossref 记录把 Bengio 列为第一作者） | citation_metadata | metadata_mismatch | 疑似问题 | 已实现 |
| 13 | 图 1 显微照片 | 适用 AI 生成检测（测试中模拟接口返回 0.95） | ai_image | ai_generated_suspected | 疑似问题 | 已实现 |
| 14 | 摘要、结论：accuracy of 85.3% on CellBench | 表 1 中 Ours / CellBench 为 84.27 | result_consistency | text_table_mismatch | 疑似问题 | 已实现 |
| 15 | outperforming all baselines on every dataset | BloodCell 上 ViT 92.0 > Ours 91.2 | result_consistency | superlative_contradicted | 疑似问题 | 已实现 |

第 7 条判为“提示”而非“确认问题”：子图标签常常只印在子图图像上、没被文字层识别，
按“宁可漏报、不可误报”的原则降级，由人工核对原图（见 `checks/numbering.py` 中 `subfigure_missing` 的判定）。

不应报告的正确写法（用来检查误报）：

- `45 (37.5%) were experts`：45/120 = 37.5%，正确
- 表 2 Normal 列：70 + 40 = 110，正确
- `Our method obtains 84.27% accuracy on CellBench and 91.2% on BloodCell`：与表 1 一致
- 图 2 柱状图：统计图表，不适用 AI 生成检测
