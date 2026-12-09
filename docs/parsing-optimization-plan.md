# 解析层优化修改方案

本文把 MiniMax 的解析层建议和当前代码核对结果合并成一份可执行方案。
目标不是“再修一篇论文”，而是按**版式类别**修解析器，并用基准集防止过拟合。

相关文档：[parser-improvement-options.md](parser-improvement-options.md)（更早的解析器选型清单）。

## 1. 结论摘要

1. **最高收益是表格结构重建**：现在表格内容来自 `find_tables().extract()` 的纯文本矩阵，
   字号、上标、合并单元格信息已经丢失；`2.3 · 10^19` 被拆成 `2.3`、`·`、`1019`，
   两级表头也丢失，导致 BLEU 越界误报。
2. **先做不改变解析结果的观测和清理**：分阶段计时、`words` 复用、`get_image_info` 合并。
   这些改动不应改变任何发现项。
3. **必须新增解析准确性基准**：`regress.py` 只能比较“发现项增删”，
   不能判断表头/单元格是否解析正确；没有基准就会继续逐篇过拟合。
4. **暂时不做**：队列/数据库重写、进程池、阶段级缓存、GROBID/MinerU 强制依赖。
   这些要么与本地单用户场景不匹配，要么需要先有测量数据。
5. **模型重解析只做最后兜底**：纯文本模型看不到合并表头，必须输入页面图像或带坐标的
   span，并用原文数字校验，不能让模型改写原文。

## 2. 当前根因

### 2.1 表格：拿到的是字符串，不是带样式的单元格

- [objects.py](../paper_audit/parser/objects.py) 的 `detect_tables` 调用 PyMuPDF `find_tables()`，
  单元格文本来自 `Table.extract()`；字号、粗体、baseline、span bbox 全部丢失。
- 因此无法区分：
  - `2.3 · 10^19` 中的上标 `19` 和普通数字 `1019`；
  - 跨列标题 `BLEU`、`Training Cost (FLOPs)` 与子列 `EN-DE / EN-FR`；
  - 被拆开的 token：`EN`、`-`、`DE`。
- 检查项只能根据表注兜底，把 BLEU 范围套到训练开销列上；
  当前的规则修复（多列表格不用表注指标）能消误报，但会让整张多列表格不再检查。

### 2.2 版面层和表格层是两条路径

- [layout.py](../paper_audit/parser/layout.py) 把 span 合并成视觉行，保留坐标和字号；
- 表格层却走 `find_tables()` 的纯文本结果；
- 两条路径的信息不一致，表格单元格无法复用版面层的样式。

### 2.3 缺少解析准确性基准

- `regress.py` 比较的是审查发现项，适合防止“误报回退”；
- 但表头修好了、某个数值列恢复检查了，只要没有新增/删除发现项，regress 看不出来；
- 需要单独的表格/参考文献 gold 标注和合成 PDF 用例。

## 3. 对 MiniMax 建议的逐条裁定

| 编号 | 建议 | 裁定 | 说明 |
|---|---|---|---|
| A1 | 同页文字只抽一次 | **采纳（修正）** | `detect_tables` 已取 `words`，`_ruled_table` 已接收；只有 `_borderless_table` 仍自行调用 `get_text("words")`。把 `words` 传进去即可。 |
| A2 | 图片信息合并 | **采纳** | `_image_area_ratio` 和 `_is_scanned` 都调用 `get_image_info`，合并成一次并复用。 |
| A3 | 矢量图形按需读取 | **部分采纳，需验证** | 每页 `get_drawings()` 确实浪费；但“密集页”要靠图形数量判断，存在循环依赖。先按“有图注/表注的页 + 有明显图片块的页”做闸门，跑基准确认不丢表。 |
| A4 | 表注裁剪再检测 | **已完成** | 现有 `detect_tables` 已按全文投票决定表格在表注上/下方，只对未分配的表注重试，且先试多数方向。 |
| A5 | 阶段计时 | **采纳（优先）** | 在 `pipeline` 七个阶段加计时，写入 `parse_quality["timings"]`；注意 `assess_parse_quality` 目前会覆盖 `doc.parse_quality`，需要合并而不是覆盖。 |
| A6 | 解析进程独立 | **暂缓** | 解析在 `ThreadPoolExecutor` 中确实与 Web 线程共享 GIL，但 PyMuPDF 多数操作会释放 GIL；先用 A5 量出瓶颈。进程池有序列化、Windows spawn、任务生命周期成本，不属于零风险。 |
| B1 | 表格列重建 | **采纳（最高优先级）** | 科学计数法拆列 + 跨列表头丢失正是 BLEU 误报根因。实现必须把 cell bbox 映射回 `get_text("dict")` 的 span，按字号/baseline 识别上标，并重建表头层级；只按“相邻格合并”会误合并正常相邻列。 |
| B2 | 低置信定向重解析 | **修正后采纳** | `enrich_document` 确实是配置了就整篇跑；但 GROBID/MinerU 都是整篇 PDF 级工具，不能按单个 partial 表格调用。可做“整篇没有低置信对象就跳过”，以及只合并缺失字段。 |
| B3 | MinerU 表格对齐 | **采纳（低优先级）** | `fill_tables` 确实按页码顺序 `zip`，容易错配；改成按 bbox/文本重叠匹配。MinerU 本地未启用，先放着。 |
| B4 | GROBID 合并 | **采纳（低优先级）** | `merge_tei_references` 现在是 O(n×m)，数量相等时按顺序 `zip`，而且会用 GROBID 值覆盖规则值；应先按 DOI/标签精确匹配，再按相似度，且只补空字段。GROBID 本地未启用。 |
| B5 | 页级质量信号 | **部分采纳** | `parse_quality` 目前只有对象级 good/partial/missing；可加栏数、表格线、OCR 页标记，用于降级。但 `page.scanned` 已参与扫描件降级，不是最急的事。 |
| C1 | 阶段版本缓存 | **暂缓** | 当前缓存存的是最终 `PaperDoc`，只拆阶段版本号仍然会整篇重跑；只有持久化中间阶段产物才有意义，属于更大改造。 |
| C2 | regress 快照门禁 | **采纳，但不够** | 继续用 `regress.py` 防误报回退；另外必须加表格/参考文献 gold 标注和合成 PDF，否则发现不了“表头解析错了但没有检查项依赖它”的问题。 |

## 4. 修改方案

### 阶段 0：基线、计时和零行为改动

**目标**：先看清耗时和现状，不改变任何解析结果。

- A5：在 `pipeline.parse_pdf` 的 layout / regions / tables / sentences / references /
  objects / total 七个阶段加计时；`review.parse_document` 里保留 `timings`，
  不要被 `assess_parse_quality` 覆盖。
- A1：`detect_tables` 把 `words` 传给 `_borderless_table`，删除重复的
  `page.get_text("words")`。
- A2：一次 `get_image_info` 同时计算图片覆盖率和整页扫描标记。
- 建立基线：用 `python -m paper_audit.regress snapshot --tag before-parse` 记录当前发现项；
  用 `python -m paper_audit.evaluate` 记录当前评测结果。
- 建立 gold 标注骨架：`corpus/parse_gold/*.json`，只提交标注，不提交 PDF。

**验收**：
- 所有测试通过；
- regress 发现项与改动前完全一致；
- `parse_quality["timings"]` 能在结果里看到；
- 不改任何检查规则。

**涉及文件**：`paper_audit/parser/pipeline.py`、`layout.py`、`objects.py`、
`paper_audit/review.py`、`paper_audit/quality.py`。

### 阶段 1：表格结构重建（B1）

**目标**：把表格从“字符串矩阵”升级为“带样式和列层级的单元格”。

新增 `paper_audit/parser/table_structure.py`（或先在 `objects.py` 内实现，稳定后再拆）：

1. **cell bbox → span**
   - 用表格 cell 的 bbox 找到 `page.get_text("dict")` 中的 span；
   - 保留 `text`、`size`、`bold`、`baseline`、`bbox`。
2. **上标/科学计数法归一化**
   - 判定：字号 ≤ 主字号 0.8，且 baseline 比主文字高 ≥ 0.15 × 字号；
   - 把 `10` + 上标 `19` 还原为 `10^19`，再解析为 `Decimal("2.3E19")`；
   - 同时保留 `raw_text`，检查项优先用归一化数值。
3. **表头层级**
   - 表头行：字号更大、粗体、水平居中、位于表格顶部；
   - 跨列标题按 x 覆盖范围传播到子列：第一行重复父标题
     （`BLEU` 覆盖 EN-DE/EN-FR 两列），第二行保留子列名；
   - 合并被拆开的 token：`EN` + `-` + `DE` → `EN-DE`。
4. **列聚类**
   - 按 cell 中心 x 聚类列边界，而不是按单元格出现顺序；
   - 行宽不一致时降低 `Table.confidence`，并记录 `parse_status`。
5. **检查项接入**
   - 父标题传播后，`numeric_accuracy._check_table_bounds` 继续用 `rows[0]` 作列名即可，
     不需要新增 `column_path` 字段；
   - 表注指标只在单值列兜底；多列表格由列名决定，不再整表跳过；
   - 这样既消除 `1019` 误报，又恢复对 `24.6/39.92` 的 BLEU 检查。

**验收**：
- Attention 表 2：列路径正确；`1019/1020/1021` 不再被当成 BLEU；
- 同一张表的 BLEU 列（24.6、39.92）仍然被检查；
- clean/zh/radar 误报测试全过；
- gold 表格的表头识别率和数值单元格准确率达到阶段 2 设定的门槛。

**风险控制**：
- 合并科学计数法必须有“上标证据 + 同列边界”，不能只按相邻格；
- 不确定时保留原文并降低置信度，不输出确认问题。

### 阶段 2：解析基准与 CI 门禁（C2 扩展）

**目标**：让“解析是否正确”可量化，防止逐篇过拟合。

1. **Gold 标注**
   - 10–15 篇公开论文，覆盖 arXiv、IEEE/ACM、Springer、中文期刊、学位论文；
   - 每篇标注 1–3 个关键表格：表注、表头行、列路径、3 行数值；
   - 标注参考文献条数和前 5 条的作者/年份/DOI；
   - 只提交 JSON 标注，PDF 放本地 `corpus/pdfs`，不进仓库。
2. **合成 PDF 用例**
   - 用 PyMuPDF/ReportLab 生成：上标、两级表头、合并单元格、三线表、无线表、
     双栏、中文标点、跨页表；
   - 每个“版式类别”一个 fixture，测试里动态生成，不提交二进制。
3. **指标**
   - 表头识别率、列路径准确率、数值单元格准确率、科学计数法准确率；
   - 参考文献条数准确率、前 5 条字段准确率；
   - clean paper 的确认误报数必须为 0。
4. **门禁**
   - `pytest` 跑合成用例；
   - 本地/可选 CI 跑 gold 集；
   - `regress.py` 继续作为发现项回退门禁；
   - 任何解析改动必须同时报告 gold 指标变化。

**新增文件**：
- `corpus/parse_gold/*.json`（标注）
- `tests/synthetic_pdf.py`（生成器）
- `tests/test_table_structure.py`
- `paper_audit/parse_bench.py`（运行 gold 集并输出指标）

### 阶段 3：可选增强的定向化（B2/B3/B4/B5）

**目标**：只在启用 GROBID/MinerU 时生效，不改变默认路径。

- B2：`enrich_document` 先看对象置信度；整篇没有低置信表格/文献时跳过；
  低置信时仍整篇调用，但只合并缺失字段。
- B3：`fill_tables` 改为按 bbox/文本重叠匹配，不再按页码顺序 `zip`。
- B4：`merge_tei_references` 先按 DOI/arXiv/标签精确匹配，再按题名相似度；
  只补空字段，不覆盖规则解析值。
- B5：`parse_quality` 增加页级信号（`read_status` 统计、扫描页标记）；
  `downgrade_low_confidence` 只在“问题所在页”文字层不完整时降级，
  混合文档不会因为少数扫描页而整篇降级。

**验收**：
- 未配置 GROBID/MinerU 时输出与阶段 2 完全一致；
- 用假 TEI/MinerU 数据测试对齐和“不覆盖”；
- 低置信页面的确认问题能正确降为疑似。

### 阶段 4：性能与缓存（A3/A6/C1，按测量结果决定）

**目标**：只有阶段 0 的 timings 证明值得做时才做。

- A3：按需读取 `get_drawings()`；先用“有图注/表注”做闸门，
  再评估是否需要更便宜的密集页代理。
- A6：如果解析确实阻塞 Web，改为独立进程；需要可序列化的结果和任务生命周期管理。
- C1：只有决定持久化中间阶段产物时，才拆阶段版本；否则保持整篇版本失效。

**验收**：
- 解析结果与阶段 3 一致；
- p50/p95 解析耗时下降；
- 不引入新的并发/存储问题。

### 阶段 5：参考文献与引用解析

**目标**：解决参考文献区切分、跨行、多栏、中文标点等通用问题。

- 用版面信号定位参考文献区：字号、悬挂缩进、编号模式、栏位；
- 处理跨行和连字符；未编号文献按条目切分；
- 解析不出的条目输出 `to_verify`，不猜；
- 可选：用 GROBID 做对照评测，不作为唯一路径；
- 引用再检索：标题规范化、DOI/arXiv 二次查询，放在解析稳定之后。

## 5. PR 拆分

| PR | 内容 | 是否改变输出 | 验收 |
|---|---|---|---|
| PR-1 | 阶段计时 + A1/A2 | 否 | regress 完全一致；timings 可见 |
| PR-2 | 合成 PDF 生成器 + gold 标注骨架 + parse_bench | 否 | 合成用例可跑；gold 可加载 |
| PR-3 | 表格结构重建（B1）+ 检查项接入 | 是 | Attention 表 2 正确；clean/zh 无误报；gold 指标提升 |
| PR-4 | 页级质量信号 + 降级接入（B5） | 是（仅低置信） | 低置信确认问题降级；高置信不变 |
| PR-5 | GROBID/MinerU 定向化（B2/B3/B4） | 是（仅启用时） | 假数据对齐；不覆盖规则值 |
| PR-6 | 性能与缓存（A3/A6/C1） | 可能 | timings 证明收益；结果一致 |
| PR-7 | 参考文献与引用解析 | 是 | gold 参考文献指标提升；无误报 |

## 6. 反过拟合约束

1. **禁止论文特判**：`paper_audit/parser/` 和 `paper_audit/checks/` 中不得出现论文文件名、
   标题、表号、页码的特判；修复必须描述版式特征。
2. **一个 bug 类别一个合成用例**：上标、两级表头、合并单元格、三线表、双栏、中文标点等。
3. **Gold 集分 dev/test**：调参只看 dev，验收只看 test；定期轮换论文。
4. **改动必须报告指标**：表头准确率、数值准确率、误报数、解析耗时，不能只说“这篇好了”。
5. **宁可漏报，不可误报**：不确定的解析结果降为疑似或“无法评估”，不支撑确认问题。
6. **LLM 只做兜底**：输入页面图像或带坐标 span，输出结构化 JSON，并用原文数字校验；
   校验失败就放弃，不改写原文。

## 7. 成功指标

- clean paper / zh clean / radar 的确认误报数保持 0；
- Attention 表 2：`1019` 类误报为 0，BLEU 列恢复检查；
- gold 表格：表头识别率 ≥ 90%，数值单元格准确率 ≥ 95%，科学计数法 100%；
- gold 参考文献：条数准确率 ≥ 95%，前 5 条字段准确率 ≥ 90%；
- 解析 p95 耗时不超过改动前的 120%；
- 全量 `pytest` 通过，CI 全绿。

## 8. 不做清单

- 不重写队列/存储层；当前本地单用户场景 JSON + 线程池足够。
- 不在没有 timings 的情况下上进程池。
- 不做“只改版本号”的阶段缓存；没有中间产物缓存就没有收益。
- 不把 GROBID/MinerU 变成必需依赖。
- 不让纯文本模型直接重解析表格。
- 不为单篇论文加特判。
