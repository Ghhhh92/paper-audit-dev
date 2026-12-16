# 疑似编造参考文献：小评测集与风险分层

日期：2026-12-16
标注数据：`corpus/labels/hallucination-refs.json`（28 条有公开证据可核对的条目）
本地样本（不入库）：`corpus/pdfs/ai-halluc-ref-hk-fertility.pdf`、`corpus/pdfs/ai-halluc-ref-plosone-0298220.pdf`、`corpus/pdfs/ai-halluc-ref-pnas-2520203122.xml`

## 做了什么

1. **解析器修复（PARSER_VERSION 20）**
   - 去掉零宽字符（U+200B/U+200C/U+200D/U+2060/U+FEFF）。港大撤稿论文有 16 条文献的 DOI 被 Word 超链接的零宽字符拆碎，修复后完整解析出 21 个 DOI（与明报统计的 21 条带 DOI 一致），新增识别出 `[3] [9] [48]` 等不存在 DOI。
   - DOI 断行拼接补充 `10.1073/pnas .1420441111`、`10.1016/j.heliyon. 2022.e12657` 两种 PDF 折行写法。
   - 新增 PNAS 风格参考文献解析：`Smith A., Gupta R., Title. J. Neuroimmunol. 350, 577–591 (2023).`，支持末尾括号年份、带缩写点的期刊名（`Nat. Rev. Immunol.`、`Proc. Natl. Acad. Sci. U.S.A.`）、e 编号（`eabj0647`）和末尾粘连 PMID。
2. **`_same_work` 容差**：同一篇文献的 DOI 记录带副标题、数据库收录年份差 2 年（Lutz 2006 被 Crossref 记为 2008）不再误报“DOI 指向另一篇文献”。
3. **Crossref 限流与检索稳定性**
   - 429/5xx 最多重试 4 次，按 `Retry-After` 等待（上限 30 秒），同一 HTTP 客户端共享冷却时间，避免并发线程继续撞限流。
   - Crossref 的 DOI 查询、doi.org 查询和题名检索结果写入 `data/sources.sqlite`，重跑同一篇论文基本不再重复请求。
   - Crossref 题名检索返回条数从 5 扩到 10（缓存键升级为 `v2`）：热门论文前排常被 Commentary / Faculty Opinions 推荐记录占满，原文可能排在第 6–10 条（PNAS 第 9 条 Louveau 2015 Nature 即如此）。
4. **待核实风险分层**：仍保持“待核实”结论，不写成“确认不存在”，只增加 `details.fabrication_risk`（high / medium / low）、提示语和工作台“疑似编造·重点核对”标记。
   - high：DOI 在 Crossref、DataCite、doi.org 都查不到；原文残留大模型对话文字（如 `Regenerate response`）；或英文期刊格式的文献在 Crossref 题名检索最高相似度 < 0.7。
   - medium：英文期刊论文只匹配到 0.7–0.85 的弱记录。
   - low：图书、报告、政府文件、中文文献等 Crossref 覆盖本来就少的类型，不提示编造。

## 小评测集结果

| 类别 | 条目 | 系统输出 |
| --- | --- | --- |
| 已证实编造/张冠李戴 | 港大 [3] | DOI 不存在，待核实 high |
| 已证实编造/张冠李戴 | 港大 [33] [37] | DOI 指向另一篇文献（suspected）＋待核实 high |
| 已证实编造/张冠李戴 | PLOS [62] | 原文含 `Regenerate response`，待核实 high |
| DOI 不存在 | 港大 [9] [48] [49] | DOI 不存在，待核实 high |
| 撤稿论文中无法核实的引用 | PNAS [1]–[8]、[10]–[13]（12 条） | 均待核实 high：Crossref 按题名检索没有相近记录；其中 [10] [11] 题名与已知真实论文不符 |
| 真实文献负例 | 港大 [2] [18] [41] [46] [59]、PLOS [7] [12] | 均未标 high：真实文献已核实或低风险；[46] 仅提示“DOI 无法解析”（文献本身已核实） |
| 真实文献负例 | PNAS [9] [14] | 均已核实（题名相似度 1.0） |

- 19 条编造/不可核实/DOI 异常条目全部被挑出（high 或 DOI 指向另一篇）；9 条真实文献负例无一被标 high。
- 港大整篇（62 条，含 1 条 Publishers' Note）：已核实 19，待核实 42（其中 high 20、low 20；另有 2 条为“文献已核实但 DOI 无法解析”），DOI 指向另一篇 2，无法自动核验 1，Crossref 查询失败 2。
- PLOS 整篇（76 条）：已核实 41，待核实 35（high 23、low 12），无查询失败（429 重试与缓存生效后比上一轮少 2 条失败）。PLOS [7] 图书章节保持 low。
- PNAS 整篇（14 条）：已核实 2（[9] [14]），待核实 12（全部 high）。

## 局限

- 负例样本只有 9 条，不能据此保证任意论文上的精确率；high 只是人工核对优先级。
- DOI 不存在可能是排印错误（如港大 [46] 文献本身真实但 DOI 写错），所以不升级为“确认编造”。
- 外部数据库偶尔超时仍可能让个别条目变成“查询失败”，重跑或命中缓存后结果可能变化。
- PNAS 格式解析覆盖的是该篇撤稿论文的常见写法（作者. 题名. 期刊缩写 卷, 页码 (年份).），其他变体仍需按真实论文补充解析规则。