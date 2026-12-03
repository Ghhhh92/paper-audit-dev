# 开发说明书（给 Trae）

本项目是“学术论文可信性审查系统”的最小可运行版本。框架、解析、网页和两个示例核查项已经写好并通过测试；其余功能拆成了 8 张任务卡（T1–T8），每张卡都配有写好的验收测试。

- **第 0 节写给人**：怎么用 Trae 一张张完成任务卡。
- **第 1–3 节写给 Trae**：项目结构、开发规则、结论类型的选择原则。每个任务开始前都要读。
- **第 4 节是任务卡**：每张卡最后有一段“提示词”，整段复制给 Trae 即可。

---

## 0. 使用方法（给人看）

### 准备

1. 安装 Python 3.10 及以上，在项目目录执行：
   ```bash
   pip install -r requirements.txt
   pytest                       # 应显示 17 passed, 15 skipped
   python -m paper_audit        # 浏览器打开 http://127.0.0.1:8000，上传 tests/fixtures/sample_paper.pdf 试试
   ```
2. 用 Trae 打开项目文件夹。`.trae/rules/project_rules.md` 是项目规则，Trae 会自动遵守；可以在 Trae 的“设置 → 规则”中确认它已生效。
3. 建议先 `git init` 并提交一次，之后每完成一张任务卡提交一次，出问题时能回退。

### 每张任务卡的流程

1. 新开一个 Trae 对话（每张卡一个对话，避免上下文混乱），使用智能体模式（Builder / SOLO 等能改文件、能运行命令的模式）。
2. 复制任务卡最后的“提示词”整段发给 Trae。
3. Trae 改完后，自己在终端运行 `pytest`：
   - **全部通过**（只剩后面任务的测试显示 skipped）→ 确认第 6 节进度表已打勾（Trae 会更新），`git commit`。
   - **有失败** → 把 pytest 的错误输出原样贴给 Trae，说“请修复，不要修改测试”。
   - **连续三轮修不好** → `git checkout .` 回退，新开对话重做；或者先让 Trae 只做任务卡中的第一步。
4. 检查 Trae 有没有改测试：`git diff tests/` 中只应看到删掉的 `@TODO_Tn` 那一行。如果改了别的，让它恢复。
5. 再用网页上传样例论文看一眼，新功能找出的问题应该出现在列表里，点击能在页面上看到高亮框。

### 顺序

按 T1 → T8 做。依赖关系：T4、T7 依赖 T3（需要图表对象），T8 依赖 T4（需要表格内容），T6 依赖 T5（复用核验结果）。

| 任务 | 内容 | 难度 | 依赖 |
|---|---|---|---|
| T1 | 百分点与相对变化 | 易 | — |
| T2 | 各部分之和与总数 | 易 | — |
| T3 | 图、表、公式编号 | 中 | — |
| T4 | 表格内容与表格合计 | 中 | T3 |
| T5 | 参考文献真实性（Crossref） | 中 | — |
| T6 | 引用信息准确性 | 中 | T5 |
| T7 | 图片是否疑似 AI 生成 | 中 | T3 |
| T8 | 实验结果前后一致性 | 难 | T4 |

### 关于完整版代码

如果手头有完整版项目（`paper-audit` 文件夹），可以放在本项目旁边。每张卡的“参考实现”一栏写了完整版中对应的文件，可以在提示词末尾加一句“可参考 ../paper-audit/backend/… 的思路，但要按本项目的接口实现”。只借鉴思路，不要整文件复制，两个项目的数据模型不同。

---

## 1. 项目速览（给 Trae）

### 处理流程

```
PDF ──parser.parse_pdf()──► PaperDoc ──review.run_checks()──► 每个核查项 run(ctx) ──► Finding 列表 ──► 网页 / 命令行
```

### 目录

```
paper_audit/
  models.py          数据模型：PaperDoc（解析结果）、Finding（发现项）等。只能加字段，不能删改已有字段
  parser.py          PDF 解析：文本行、区域、句子、引用、参考文献；locate_text() 原文定位
  checks/
    base.py          核查项基类 Check、CheckContext、Services、@register
    _numbers.py      数值工具：to_decimal、decimals_of、within_rounding、fmt
    numbering.py         ✅ 文中编号对应（文献编号已实现，图表公式是 T3）
    numeric_accuracy.py  ✅ 数值计算准确性（占比已实现，T1/T2/T4 往这里加）
    reference_existence.py  ⬜ T5
    citation_metadata.py    ⬜ T6
    ai_image.py             ⬜ T7
    result_consistency.py   ⬜ T8
  review.py          依次运行核查项；default_services() 准备外部能力
  api.py             Web 接口；static/index.html 网页
  cli.py             命令行
  config.py          配置（环境变量、各核查项参数）
tests/
  test_parser.py / test_checks.py / test_api.py   已实现部分的测试
  test_tasks.py      任务验收测试（先 skip，完成任务时删掉 @TODO_Tn）
  fake_crossref.py   模拟的 Crossref 接口（T5、T6 用）
  fixtures/          样例论文、干净论文、EXPECTED.md（预埋错误清单）
```

### 数据模型要点（paper_audit/models.py）

| 对象 | 主要字段 |
|---|---|
| `PaperDoc` | `pages`、`sentences`、`references`、`citations`、`figures`、`tables`、`equations`；`doc.lines(kind)` 取某区域的全部文本行；`doc.sentence(id)` |
| `Line` | `text`、`page`、`bbox`、`block`（文本块编号）、`kind`（front / abstract / heading / body / caption / references）、`section` |
| `Sentence` | `id`、`text`、`kind`（abstract / body）、`section`（如 "4 Conclusion"）、`location` |
| `Reference` | `label`、`raw`、`authors`、`title`、`venue`、`year`、`doi`、`arxiv_id`、`location` |
| `Citation` | `raw`（"[5, 7]"）、`labels`（["5", "7"]）、`sentence_id`、`location` |
| `Figure` / `Table` / `Equation` | 已定义好字段，但解析器还没有填充（T3、T4） |
| `Location` | `page`（从 1 开始）、`bboxes`（PDF 坐标，单位为点，左上角为原点）、`quote` |
| `Finding` | `status`、`severity`、`reason_code`、`title`、`message`、`location`、`evidence`、`computation` |

注意：表格的文字行（如 “Ours 84.27 91.2”）和公式行的 `kind` 也是 `body`，但它们不构成句子；`doc.sentences` 里只有正文段落和摘要的句子。图注、表注的 `kind` 是 `caption`，也不在句子里。

### 已有的工具，直接用

| 工具 | 用途 |
|---|---|
| `self.finding(status, reason_code, title, severity=, message=, location=, evidence=, computation=)` | 生成发现项，id 自动编号 |
| `self.not_assessable(reason_code, title, message)` | 条件不满足时直接返回“无法评估” |
| `locate_text(doc, text, page=)`（parser.py） | 在原文中找一小段文字（不跨行），返回 `Location`；找不到返回 `None`，此时退回整句的 `sentence.location` |
| `to_decimal("1,234.5%")` → `Decimal("1234.5")` | 文字转数值 |
| `decimals_of("26.0")` → `1` | 原文写了几位小数 |
| `within_rounding(Decimal("84.27"), "84.3")` → `True` | 按原文小数位判断是否一致（差不超过半个末位单位） |
| `fmt(Decimal("6.6991"), 2)` → `"6.70"` | 四舍五入后展示 |
| `ctx.services.http` | `httpx.Client`，访问外部接口一律用它（测试时会换成模拟接口）；离线时为 `None` |
| `ctx.services.forensics` | AI 图像识别客户端，`detect(png_bytes) -> float`；未配置时为 `None` |
| `ctx.services.pdf_path` | 原始 PDF 路径，需要取图片时用 |
| `ctx.cfg("key")` | 读本核查项的配置（`default_config` 与 `config.CHECK_CONFIG` 合并） |

调试解析结果：`python -m paper_audit.parser tests/fixtures/sample_paper.pdf`，会打印每一行的区域、句子切分和参考文献解析结果。

---

## 2. 开发规则（给 Trae，必须遵守）

1. **不要修改测试来让它通过。** 完成任务时只删除 `tests/test_tasks.py` 中对应的 `@TODO_Tn` 标记行。如果认为测试有误，停下来说明理由。
2. **`tests/test_checks.py::test_no_false_positives_on_clean_paper` 必须一直通过。** 它在改正了全部错误的论文上运行所有核查项，要求没有任何问题。失败说明新规则有误报，要收紧规则。
3. **数值计算一律用 `Decimal`**（`_numbers.py` 的工具），不要用 `float`；比较时用 `within_rounding`，按原文的小数位判断。
4. **每条“确认问题”和“疑似问题”都必须有 `location`**，而且 `bboxes` 不能为空。优先用 `locate_text` 精确到出错的文字，找不到时用句子、图注或参考文献条目的位置。
5. **数据模型只加不改**：可以给 `models.py` 中的类加新字段（必须有默认值），不能删除或改名已有字段。
6. **一个核查项一个文件**，放在 `paper_audit/checks/`。共用的工具函数放在以下划线开头的文件里（如 `_crossref.py`），不会被当成核查项。
7. **外部请求只能通过 `ctx.services.http`**，不要自己 `import requests` 或新建 `httpx.Client`；`http` 为 `None` 时返回“无法评估”。
8. **用户能看到的文字都用中文**：标题、说明、计算过程、摘要。`reason_code` 用英文小写加下划线，与任务卡一致，不要自己改名。
9. **新增依赖要写进 `requirements.txt`**，并说明理由。能用标准库或已有依赖（pymupdf、httpx）解决的就不要加。
10. **改完要运行 `pytest`**，全部通过才算完成；同时更新被修改的核查项文件顶部文档说明中的“已实现”列表。
11. 只做当前任务卡要求的事，不要顺手重构其他文件。

---

## 3. 结论类型怎么选（给 Trae）

| 结论 | `Status` | 什么时候用 |
|---|---|---|
| 确认问题 | `CONFIRMED` | 证据完整、判断确定，第三方看了证据就能认同。例如编号不存在、算术不成立 |
| 疑似问题 | `SUSPECTED` | 判断依赖推断：分母或对应关系是从上下文猜的、列举可能不完整、图像识别分数 |
| 待核实 | `TO_VERIFY` | 外部数据库查不到可靠记录。说明中必须写“未在数据库中找到可靠记录，不等于文献不存在” |
| 提示 | `ADVISORY` | 不一定是错误，建议作者核对（写法不规范、从未被引用） |
| 无法评估 | `NOT_ASSESSABLE` | 条件不满足（离线、接口未配置、解析不出需要的对象） |

原则：**拿不准就降一级**，宁可漏报，不要误报。解析不出某类对象时（例如一个图注都没识别出来），不要把所有提及都报成“不存在”，应跳过这部分检查。

严重程度 `Severity`：`MAJOR`（重要，影响结论可信度）、`MINOR`（一般）、`INFO`（信息）。

---

## 4. 任务卡

每张卡的格式：背景 → 要改的文件 → 实现要点 → 输出约定 → 验收 → 提示词 → 参考实现。
“输出约定”中的 `reason_code`、结论、标题格式是验收测试检查的内容，必须照写。

---

### T1 百分点与相对变化

**背景**：样例摘要写 “Accuracy improves from 82.1% to 87.6%, a relative improvement of 5.5%”。87.6 − 82.1 = 5.5 是**百分点差**，相对提高应为 5.5 / 82.1 = 6.70%。作者把两者混淆了。

**要改的文件**：`paper_audit/checks/numeric_accuracy.py`

**实现要点**：

1. 新增方法 `_detect_change(self, doc, s)`，返回 `(发现项列表, 核算了几处)`，并把 `"_detect_change"` 加到 `SENTENCE_DETECTORS`。
2. 在句子中找变化：`(?:from|从)\s*(?P<a>数)\s*%?\s*(?:to|提高到|提升到|增加到|上升到|降低到|下降到|到|至)\s*(?P<b>数)\s*%?`
3. 在变化之后的同一句里找作者给出的幅度，三种说法：
   - 相对：`relative (?:improvement|increase|gain|reduction|decrease) of (?P<y>数)%`、`相对(?:提高|提升|增加|降低|下降)了?\s*(?P<y>数)%`
   - 百分点：`(?P<y>数)\s*(?:percentage points?|pp\b|个百分点)`
   - 笼统：`(?:improvement|increase|gain|reduction|decrease) of (?P<y>数)%`、`(?:提高|提升|增加|降低|下降)了?\s*(?P<y>数)%`（前面没有“相对”/“relative”）
4. 计算：`pp = b − a`，`rel = (b − a) / a × 100`（a 为 0 时跳过）。“吻合”指 `within_rounding(值, y 的原文)`。
5. 判定表：

   | 作者的说法 | 与 pp 吻合 | 与 rel 吻合 | 结果 |
   |---|---|---|---|
   | 相对 y% | — | 是 | 不报 |
   | 相对 y% | 是 | 否 | `relative_vs_pp_mixup`，确认问题，重要 |
   | 相对 y% | 否 | 否 | `change_mismatch`，确认问题，重要 |
   | y 个百分点 | 是 | — | 不报 |
   | y 个百分点 | 否 | 是 | `relative_vs_pp_mixup`，确认问题，重要 |
   | y 个百分点 | 否 | 否 | `change_mismatch`，确认问题，重要 |
   | 笼统 y% | — | 是 | 不报 |
   | 笼统 y% | 是 | 否 | `pp_written_as_percent`，提示，一般 |
   | 笼统 y% | 否 | 否 | `change_mismatch`，疑似问题，一般 |

**输出约定**：

- 标题：`relative_vs_pp_mixup` 写 `把百分点差写成了相对变化：5.5%`（作者说的是百分点时写 `把相对变化写成了百分点：y 个百分点`）；`change_mismatch` 写 `变化幅度计算不符：…`；`pp_written_as_percent` 写 `“提高 y%”实为百分点差`。
- `computation` 固定格式（pp 保留 a、b 中较多的小数位，rel 保留 2 位）：
  `87.6 − 82.1 = 5.5 个百分点；相对变化 = (87.6 − 82.1) / 82.1 × 100 = 6.70%；文中为 5.5%`
- `location`：`locate_text(doc, 作者说法那一段原文, page=s.location.page)`，找不到用 `s.location`。

**验收**：删除 `tests/test_tasks.py` 中 T1 的两个 `@TODO_T1`，`pytest` 全部通过。

**提示词**：

```
请完成 TRAE_GUIDE.md 的任务 T1（百分点与相对变化）。
1. 先读 TRAE_GUIDE.md 第 1–3 节和任务卡 T1，再读 paper_audit/checks/numeric_accuracy.py 和 paper_audit/checks/_numbers.py，照着已有的 _detect_count_percent 的写法实现。
2. 在 numeric_accuracy.py 中新增 _detect_change 方法并加入 SENTENCE_DETECTORS，严格按任务卡的判定表和输出约定（reason_code、标题、computation 格式）生成发现项。
3. 删除 tests/test_tasks.py 中 T1 两个测试上方的 @TODO_T1 这一行，不要修改测试内容。
4. 运行 pytest，直到全部通过（只允许其他任务的测试显示 skipped）。
5. 更新 numeric_accuracy.py 顶部文档中“已实现”的列表。
完成后简要告诉我：改了哪些文件、pytest 的结果。
```

**参考实现**：完整版 `backend/paper_audit/checks/numeric_accuracy.py` 中的 `_detect_change`。

---

### T2 各部分之和与总数

**背景**：样例写 “A total of 200 images were collected, of which 120 were used for training and 70 for testing.” 120 + 70 = 190 ≠ 200。

**要改的文件**：`paper_audit/checks/numeric_accuracy.py`

**实现要点**：

1. 新增 `_detect_sum(self, doc, s)` 并加入 `SENTENCE_DETECTORS`。
2. 总数：`(?:a total of|in total of|total of)\s+(?P<N>\d+)`、`(?P<N>\d+)\s+in total`、`(?:共|总计|合计)\s*(?P<N>\d+)`。
3. 部分：总数之后出现 `of which|including|among (?:them|which)|其中|包括` 时，取它之后的所有**整数**作为各部分。排除：带 % 的数、小数、1900–2099 之间的年份、与总数相同的数。少于 2 个部分时不判断。
4. 各部分之和 ≠ 总数 → 报告（列举可能不完整，所以只到“疑似”）。

**输出约定**：

- `reason_code`：`sum_mismatch`；结论：疑似问题；严重程度：一般
- 标题：`各部分之和与总数不符：120 + 70 ≠ 200`
- `computation`：`120 + 70 = 190，文中总数为 200`
- `message`：`列举的部分可能不完整，请核对各部分数量与总数。`
- `location`：整句 `s.location`

**验收**：删除 T2 的 `@TODO_T2`，`pytest` 全部通过（干净论文中 “of which 120 … and 80” 合计为 200，不能报）。

**提示词**：

```
请完成 TRAE_GUIDE.md 的任务 T2（各部分之和与总数）。
1. 先读 TRAE_GUIDE.md 第 1–3 节和任务卡 T2，再读 paper_audit/checks/numeric_accuracy.py。
2. 新增 _detect_sum 方法并加入 SENTENCE_DETECTORS，严格按任务卡的输出约定生成发现项，数值一律用 Decimal。
3. 删除 tests/test_tasks.py 中 T2 测试上方的 @TODO_T2 这一行，不要修改测试内容。
4. 运行 pytest 直到全部通过，并更新 numeric_accuracy.py 顶部文档中“已实现”的列表。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

**参考实现**：完整版 `numeric_accuracy.py` 中的 `_detect_sum`。

---

### T3 图、表、公式编号

**背景**：样例正文提到了不存在的图 3、子图 2e（图 2 只有 a–d）、公式 (2)（只有公式 (1)）；表 2 在正文中从未被提及。

**要改的文件**：`paper_audit/parser.py`（生成图、表、公式对象）、`paper_audit/checks/numbering.py`（检查）

**实现要点（解析器）**：

1. 在 `parser.py` 中新增 `_build_objects(lines) -> (figures, tables, equations)`，在 `parse_pdf` 中调用并填入 `PaperDoc`。
2. 图和表：遍历 `kind == "caption"` 的行，按 `block` 分组（同一块是同一个图注）。第一行用 `CAPTION_RE` 匹配：以 Fig/Figure/图 开头的是图，以 Table/表 开头的是表；编号取 `group(1) or group(2)`。
   - `caption`：该块所有行拼接；`location`：`Location(page=…, bboxes=[各行 bbox])`
   - 子图 `subfigures`：在图注中找 `\(([a-z])\)`，只保留从 a 开始连续的字母（a、b、c…）
   - 表的 `page` 设为图注所在页（T4 要用）
3. 公式：`kind == "body"` 的行中，行末是 `\((\d{1,3})\)\s*$`，并且该行所在文本块不是正文段落（用已有的 `_looks_like_prose` 判断该块所有行拼起来的文字，返回 False 才算），就是一个带编号的公式。`location` 用这一行的 bbox。

**实现要点（核查）**：

1. 在 `numbering.py` 中新增提及抽取（在 `doc.sentences` 中找，图注不是句子，不会误算）：
   - 图：`(?:Figs?\.|Figures?)\s*(\d+)([a-z])?`，以及 “Fig. 2a–c”“Figs. 2 and 3” 这类写法尽量支持；中文 `图\s*(\d+)\s*(?:[(（]([a-z])[)）])?`
   - 表：`(?:Tables?|Tab\.)\s*(\d+)`；中文 `表\s*(\d+)`
   - 公式：`(?:Eqs?\.|Equations?)\s*\((\d+)\)`；中文 `(?:式|公式)\s*[（(](\d+)[)）]`
2. 新增 `_check_figures`、`_check_tables`、`_check_equations`，在 `run()` 中调用。
3. **某类对象一个都没解析出来时（如 `doc.figures` 为空），跳过这一类的检查**，避免把所有提及都报成不存在。同理，图注中没有子图标签（`subfigures` 为空）的图，不检查子图。
4. 同一个不存在的编号只报一次，位置取第一次出现处：`locate_text(doc, 提及原文, page=…)`，找不到用句子位置。

**输出约定**：

| reason_code | 结论 | 严重程度 | 标题 |
|---|---|---|---|
| `figure_number_missing` | 确认问题 | 重要 | `正文提到的图 3 不存在` |
| `subfigure_missing` | 确认问题 | 一般 | `图 2 没有子图 e` |
| `table_number_missing` | 确认问题 | 重要 | `正文提到的表 3 不存在` |
| `equation_number_missing` | 确认问题 | 一般 | `正文提到的公式 (2) 不存在` |
| `figure_not_mentioned` | 提示 | 一般 | `图 2 在正文中没有被提及`（位置用图注） |
| `table_not_mentioned` | 提示 | 一般 | `表 2 在正文中没有被提及`（位置用表注） |

`message` 写明论文中实际有哪些编号，如 `论文中只有图 1、图 2。`

**验收**：删除 T3 的两个 `@TODO_T3`，`pytest` 全部通过。

**提示词**：

```
请完成 TRAE_GUIDE.md 的任务 T3（图、表、公式编号）。
1. 先读 TRAE_GUIDE.md 第 1–3 节和任务卡 T3，再读 paper_audit/parser.py、paper_audit/models.py（Figure/Table/Equation 已定义）、paper_audit/checks/numbering.py。
2. 运行 python -m paper_audit.parser tests/fixtures/sample_paper.pdf 看清楚图注、表格、公式行的 kind 和 block。
3. 分两步做：先在 parser.py 中实现 _build_objects 并在 parse_pdf 中填充 figures/tables/equations，删除 test_t3_parser_objects 上的 @TODO_T3 并让它通过；再在 numbering.py 中实现提及抽取和三类检查，删除 test_t3_numbering_objects 上的 @TODO_T3 并让它通过。
4. 严格按任务卡的输出约定（reason_code、结论、标题格式）。某类对象一个都没解析出来时要跳过该类检查。
5. 运行 pytest 直到全部通过（包括 test_no_false_positives_on_clean_paper），更新 numbering.py 顶部文档中“已实现”的列表。
不要修改测试内容。完成后简要告诉我改了哪些文件和 pytest 结果。
```

**参考实现**：完整版 `backend/paper_audit/parsing/objects.py`（图表对象）、`parsing/structure.py`（`mark_equations`）、`parsing/mentions.py`（提及抽取，含 `parse_figure_spec`）、`checks/numbering.py`。

---

### T4 表格内容与表格合计

**背景**：样例表 2 中 Abnormal 列 50 + 30 = 80，但 Total 行写的是 85。要检查它，先得把表格内容解析出来（T8 也要用）。

**要改的文件**：`paper_audit/parser.py`（填充 `Table.rows`、`Table.cell_bboxes`）、`paper_audit/checks/numeric_accuracy.py`（合计检查）

**实现要点（解析器）**：

1. 新增 `_fill_tables(pdf, tables)`，在 `parse_pdf` 中（`pdf` 还打开时）调用。
2. 方法一（优先）：对表注所在页调用 `page.find_tables()`，把每个检测到的表格分给距离最近的表注（同一栏、垂直距离最小，通常表格紧贴在表注下方）。用 `table.extract()` 取单元格文字，`table.rows[i].cells` 取单元格 bbox。
   - **注意**：只有表头线和外框线的三线表，PyMuPDF 会把多行数据合并成一行，每个格子里是用 `\n` 连接的多行文字（样例中就是这样：`['ResNet\nViT\nOurs', '80.4\n82.1\n84.27', …]`）。要把这样的行拆开：同一行中所有非空格子按 `\n` 拆分后行数相同时，拆成多行，bbox 按行数纵向等分。
   - 丢弃所有格子都为空的表格（PyMuPDF 有时会多检测出一个空表）。
   - 单元格文字去掉首尾空白，`None` 换成空字符串。
3. 方法二（方法一没结果时）：取表注所在块之后、同一页上连续的非正文文本块（`kind == "body"` 且 `_looks_like_prose` 为 False）的各行，每行按空白切分成一行单元格；bbox 用该行的 bbox。
4. 验收要求样例的两个表解析为（表头在第 0 行）：
   - 表 1：`[["Method","CellBench","BloodCell"],["ResNet","80.4","88.9"],["ViT","82.1","92.0"],["Ours","84.27","91.2"]]`
   - 表 2：`[["Split","Normal","Abnormal"],["Train","70","50"],["Test","40","30"],["Total","110","85"]]`

**实现要点（核查）**：

1. 在 `numeric_accuracy.py` 中新增 `_check_table_totals(doc)`，在 `run()` 中调用（它不是逐句的）。
2. 找第一格是 `total|sum|overall|合计|总计|总数`（不区分大小写）的行作为合计行。
3. 对每一列：除表头行和合计行外，其余行都是整数（去掉千分位逗号后全是数字）时，求和并与合计行比较。只核对整数列，小数列（如准确率）跳过。
4. 不符就报告；`location` 用合计单元格的 bbox，没有时用表注位置。

**输出约定**：

- `reason_code`：`table_total_mismatch`；结论：确认问题；严重程度：重要
- 标题：`表 2 “Abnormal”列合计不符`
- `computation`：`50 + 30 = 80，表中合计为 85`

**验收**：删除 T4 的两个 `@TODO_T4`，`pytest` 全部通过。

**提示词**：

```
请完成 TRAE_GUIDE.md 的任务 T4（表格内容与表格合计）。T3 已完成，doc.tables 已有表注信息。
1. 先读 TRAE_GUIDE.md 第 1–3 节和任务卡 T4，特别注意“多行合并成一格”的拆分说明。
2. 先在 parser.py 中实现 _fill_tables（先用 page.find_tables()，没有结果再用文字行切分），删除 test_t4_table_rows 上的 @TODO_T4 并让它通过。可以先写个小脚本打印 page.find_tables() 的原始结果看清楚再写。
3. 再在 numeric_accuracy.py 中实现 _check_table_totals 并在 run() 中调用，删除 test_t4_table_total 上的 @TODO_T4 并让它通过。
4. 严格按输出约定，数值用 Decimal，只核对整数列。
5. 运行 pytest 直到全部通过，更新相关文件顶部文档中“已实现”的列表。
不要修改测试内容。完成后简要告诉我改了哪些文件和 pytest 结果。
```

**参考实现**：完整版 `backend/paper_audit/parsing/pdf_native.py`（`extract_tables`、`_expand_multiline_rows`）、`parsing/objects.py`（`build_tables`）、`checks/numeric_accuracy.py`（`_detect_table_totals`）。

---

### T5 参考文献真实性

**背景**：样例参考文献 [5] 是虚构的，DOI `10.9999/fake.2022.001` 不存在。其余 5 条都是真实文献。

**要改的文件**：新建 `paper_audit/checks/_crossref.py`（核验逻辑，T6 复用）；实现 `paper_audit/checks/reference_existence.py`

**实现要点**：

1. `_crossref.py` 中写 `resolve(http, ref) -> Resolution`，`Resolution` 用 dataclass，至少包含：`status`（`"verified"` / `"weak_match"` / `"not_found"` / `"error"`）、`record`（匹配到的 Crossref 记录 dict，可为 None）、`score`、`doi_not_found`（bool）、`candidates`（前几个候选）、`error`。
2. 有 DOI：`GET https://api.crossref.org/works/{doi}`。
   - 200：取 `message` 为记录。题名相似度 ≥ 0.9 → `verified`（DOI 能唯一确定文献，作者等差异留给 T6 报告）；相似度不够时继续按题名检索（DOI 可能写错了）。
   - 404：记 `doi_not_found = True`，继续按题名检索。
3. 题名检索：`GET https://api.crossref.org/works`，参数 `query.bibliographic` = 题名 + 第一作者姓氏 + 年份，`rows=5`。对每个候选打分：
   `score = 0.6 × 题名相似度 + 0.25 × (第一作者姓氏一致 ? 1 : 0) + 0.15 × (年份一致 ? 1 : 0)`
   - 题名相似度：小写、去掉标点后用 `difflib.SequenceMatcher(None, a, b).ratio()`
   - 第一作者姓氏：文中 `"K. He"` 取最后一个词 `He`；记录取 `author[0]["family"]`
   - 年份：记录取 `issued["date-parts"][0][0]`
   - 最高分 ≥ 0.85 → `verified`；0.6–0.85 → `weak_match`；< 0.6 → `not_found`
4. 请求出错（`httpx.HTTPError`、5xx）→ `status="error"`，不要让整个核查项失败。
5. 同一次审查中 T5、T6 都要用核验结果：在 `_crossref.py` 里用一个以 `(id(http), doi 或题名)` 为键的模块级字典缓存结果，同一条文献只请求一次。
6. `reference_existence.py`：`ctx.services.http` 为 `None` → `self.not_assessable("offline", "离线模式，未核验参考文献")`；否则逐条核验并生成发现项。

**输出约定**：

| 情况 | reason_code | 结论 | 严重程度 | 标题 |
|---|---|---|---|---|
| DOI 查不到，题名也没匹配上 | `doi_not_found` | 待核实 | 重要 | `参考文献 [5] 待核实` |
| 没有 DOI，题名没匹配上 | `not_found` | 待核实 | 重要 | 同上 |
| 只找到相似文献 | `weak_match` | 待核实 | 一般 | 同上 |
| 查询出错 | `source_error` | 无法评估 | 信息 | `参考文献 [5] 查询失败` |
| 离线 | `offline` | 无法评估 | 信息 | `离线模式，未核验参考文献` |

- 已核实的文献不产生发现项。
- 待核实的 `message` 必须包含：`未在 Crossref 中找到可靠记录，不等于文献不存在，请人工核对。`（DOI 查不到时加一句 `DOI 10.9999/… 无法解析。`）
- `location` 用参考文献条目的 `ref.location`；有候选时把最佳候选放进 `evidence`（`label="最相近的记录"`，`text`=题名，`url`=`https://doi.org/{DOI}`）。
- 摘要：`核验了 6 条参考文献：已核实 5 条，待核实 1 条。`

**验收**：删除 T5 的两个 `@TODO_T5`，`pytest` 全部通过。测试使用 `tests/fake_crossref.py` 模拟接口，不会访问真实网络；真实使用时需要联网，并建议在 `.env` 中设置 `PA_CROSSREF_MAILTO=你的邮箱`。

**提示词**：

```
请完成 TRAE_GUIDE.md 的任务 T5（参考文献真实性）。
1. 先读 TRAE_GUIDE.md 第 1–3 节和任务卡 T5，再读 paper_audit/checks/base.py、paper_audit/checks/reference_existence.py 的文档说明、tests/fake_crossref.py（模拟接口的行为）。
2. 新建 paper_audit/checks/_crossref.py 实现核验逻辑（DOI 查询、题名检索、打分、缓存），所有请求都用传入的 http（即 ctx.services.http），不要新建客户端。
3. 实现 reference_existence.py 的 run()，严格按任务卡的输出约定（reason_code、标题、message 中“不等于文献不存在”的说明）。
4. 删除 tests/test_tasks.py 中 T5 两个测试上方的 @TODO_T5，不要修改测试内容。运行 pytest 直到全部通过。
5. 更新 reference_existence.py 顶部文档，去掉“尚未实现”。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

**参考实现**：完整版 `backend/paper_audit/sources/resolver.py`（打分与匹配流程）、`sources/providers.py`（Crossref 返回字段的解析）、`checks/reference_existence.py`。完整版还查询了 DataCite、arXiv、Semantic Scholar 等，本任务只需要 Crossref。

---

### T6 引用信息准确性

**背景**：测试中的模拟 Crossref 记录把 [3] 的第一作者列为 Bengio，而文中写的是 LeCun，应报告作者不一致。

**要改的文件**：实现 `paper_audit/checks/citation_metadata.py`；可能需要在 `parser.py` 的 `parse_reference` 中补充解析页码（`pages`）。

**实现要点**：

1. 复用 T5 的 `_crossref.resolve()`（有缓存，不会重复请求），只比对 `status == "verified"` 的文献。
2. 逐字段比较（先统一小写、去标点、把 – — 统一成 -）：
   | 字段 | 文中 | 记录 | 规则 |
   |---|---|---|---|
   | 题名 | `ref.title` | `title[0]` | 相似度 < 0.85 → 重要 |
   | 第一作者 | `ref.authors[0]` 的姓氏 | `author[0]["family"]` | 不同 → 重要 |
   | 年份 | `ref.year` | `issued["date-parts"][0][0]` | 相差 1 年 → 一般；相差更多 → 重要 |
   | 发表来源 | `ref.venue` | `container-title[0]` | 相似度 < 0.6 → 一般（缩写很常见，不算重要） |
   | 页码 | 从 `ref.raw` 中解析，如 `pages 770–778`、`436–444` | `page` | 两边都有才比较；起始页相差 ≥ 5 → 重要，其他不同 → 一般 |
   任一边为空的字段不比较。
3. 每条文献最多一条发现项，把所有不一致的字段写进 `computation`，每个字段一行，格式 `字段：文中 X，记录 Y`。
4. `ctx.services.http` 为 `None` → `self.not_assessable("offline", "离线模式，未核对引用信息")`。

**输出约定**：

- `reason_code`：`metadata_mismatch`
- 有重要差异：结论“疑似问题”，严重程度“重要”；只有一般差异：结论“提示”，严重程度“一般”
- 标题：`参考文献 [3] 的引用信息与 Crossref 记录不一致`
- `computation` 示例：`第一作者：文中 LeCun，记录 Bengio`
- `location`：`ref.location`；`evidence`：Crossref 记录（`url`=`https://doi.org/{DOI}`）

**验收**：删除 T6 的两个 `@TODO_T6`，`pytest` 全部通过。

**提示词**：

```
请完成 TRAE_GUIDE.md 的任务 T6（引用信息准确性）。T5 已完成，paper_audit/checks/_crossref.py 中有核验逻辑和缓存。
1. 先读 TRAE_GUIDE.md 第 1–3 节和任务卡 T6，再读 _crossref.py、citation_metadata.py 的文档说明、tests/fake_crossref.py。
2. 实现 citation_metadata.py 的 run()：复用 _crossref.resolve()，只比对已核实的文献，按任务卡的字段规则比较，每条文献最多一条发现项。
3. 需要时在 parser.py 的 parse_reference 中补充页码解析（给 Reference 加字段时要有默认值）。
4. 删除 tests/test_tasks.py 中 T6 两个测试上方的 @TODO_T6，不要修改测试内容。运行 pytest 直到全部通过。
5. 更新 citation_metadata.py 顶部文档，去掉“尚未实现”。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

**参考实现**：完整版 `backend/paper_audit/checks/citation_metadata.py`（字段分级比较）。

---

### T7 图片是否疑似 AI 生成

**背景**：样例图 1 是显微照片（适用检测），图 2 是柱状图（不适用）。课题组已有 AI 图像识别接口，这里要完成“取图 → 判断是否适用 → 调用接口 → 报告”的流程。

**要改的文件**：实现 `paper_audit/checks/ai_image.py`；新建 `paper_audit/forensics.py`（真实接口客户端）；在 `paper_audit/review.py` 的 `default_services()` 中接入。

**实现要点**：

1. `ctx.services.forensics` 为 `None` → `self.not_assessable("forensics_not_configured", "未配置 AI 图像识别接口")`。这一判断放在最前面，不需要打开 PDF。
2. 用 `pymupdf.open(ctx.services.pdf_path)` 打开 PDF。对每个图（`doc.figures`，T3 已生成）：在图注所在页用 `page.get_image_info()` 找图片，取**在图注上方、与图注横向有重叠、垂直距离最近**的图片区域（样例中图片紧贴在图注上方）。
3. 判断是否适用：把图片区域渲染成宽约 64 像素的小图 `page.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=区域, alpha=False)`，其中 `z = 64 / 区域宽度`；统计：
   - 白色占比：三个通道都 ≥ 240 的像素比例
   - 颜色数：每个通道只取高 5 位（`v >> 3`）后，不同颜色的个数
   - 白色占比 > 0.45 且颜色数 < 120 → 图表，不送检。
   - 样例实测：图 1 白色 0.02、颜色 126 → 送检；图 2 白色 0.58、颜色 42 → 不送检。
4. 适用的图片按 150 dpi 渲染为 PNG：`page.get_pixmap(clip=区域, dpi=150).tobytes("png")`，调用 `ctx.services.forensics.detect(png)`。调用出错时该图记为“无法评估”，不要让整个核查项失败。
5. 分数 ≥ `ctx.cfg("suspect_threshold")`（默认 0.7）→ 疑似。**最强只到“疑似”**，检测分数只是概率。
6. `forensics.py`：写 `HttpForensicsClient(url, token)`，`detect()` 以 multipart 上传图片（字段名 `file`），从返回 JSON 中读取分数。**课题组接口的实际请求和返回格式以接口文档为准**，字段名做成构造参数，方便对接时修改。在 `default_services()` 中：`config.FORENSICS_URL` 有值时创建客户端。

**输出约定**：

- `reason_code`：`ai_generated_suspected`；结论：疑似问题；严重程度：重要
- 标题：`图 1 疑似 AI 生成`
- `computation`：`检测分数 0.95（阈值 0.70）`
- `message`：`检测分数只表示可能性，请结合原始数据人工复核。`
- `location`：图片区域（`Location(page=图注所在页, bboxes=[图片 bbox])`）
- 摘要：`共 2 个图，适用检测 1 个，疑似 1 个。`

**验收**：删除 T7 的两个 `@TODO_T7`，`pytest` 全部通过。测试用模拟客户端（`FakeForensics`），不需要真实接口。

**提示词**：

```
请完成 TRAE_GUIDE.md 的任务 T7（图片是否疑似 AI 生成）。T3 已完成，doc.figures 中有图注和子图信息。
1. 先读 TRAE_GUIDE.md 第 1–3 节和任务卡 T7，再读 paper_audit/checks/ai_image.py 的文档说明、paper_audit/checks/base.py（ForensicsClient、Services）、tests/test_tasks.py 中 T7 的测试和 FakeForensics。
2. 实现 ai_image.py 的 run()：未配置接口时直接返回无法评估；否则取图、按任务卡给出的白色占比和颜色数规则判断是否适用、调用 ctx.services.forensics.detect()、按阈值报告。只用 pymupdf，不要新增依赖。
3. 新建 paper_audit/forensics.py 实现 HttpForensicsClient，并在 review.py 的 default_services() 中按 config.FORENSICS_URL 接入。
4. 删除 tests/test_tasks.py 中 T7 两个测试上方的 @TODO_T7，不要修改测试内容。运行 pytest 直到全部通过。
5. 更新 ai_image.py 顶部文档，去掉“尚未实现”。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

**参考实现**：完整版 `backend/paper_audit/checks/ai_image.py`、`forensics/images.py`（适用性判断、子图切分）、`forensics/client.py`（按配置文件做字段映射的 HTTP 客户端，对接真实接口时很有用）。

---

### T8 实验结果前后一致性

**背景**：样例摘要和结论写 “accuracy of 85.3%” on CellBench，但表 1 中 Ours / CellBench 是 84.27；摘要还说 “outperforming all baselines on every dataset”，但 BloodCell 上 ViT（92.0）高于本文方法（91.2）。

**要改的文件**：实现 `paper_audit/checks/result_consistency.py`

**实现要点**：

1. 准备表格事实：对每个有内容的表（T4 生成的 `rows`），第 0 行是表头（列名），每行第 0 格是行名（方法名）。本文方法所在行：行名（小写）为 `ours`、`our method`、`proposed`、`本文方法`、`本文` 之一。
2. 找结果表述：遍历 `doc.sentences`，只看提到本文方法的句子（含 `our method|ours|we|proposed|本文`，不区分大小写）。找出句中的百分数 `(\d+(?:\.\d+)?)\s*%`。
3. 为每个百分数确定列：**取它之后最近出现的列名；之后没有就取之前最近的**。列名就是表头中的名字（如 `CellBench`、`BloodCell`），在句子中直接查找。句子中没有任何列名的数值跳过（如 “from 82.1% to 87.6%”）。
   - 例：“Our method obtains 84.27% accuracy on CellBench and 91.2% on BloodCell” → 84.27 对 CellBench、91.2 对 BloodCell
   - 例：“On the CellBench dataset our method reaches an accuracy of 85.3%, …” → 85.3 之后没有列名，取之前的 CellBench
4. 在表中找“本文方法行 × 该列”的单元格，只有**唯一**对应一个单元格时才比较（多个表都有这一列时跳过，不要猜）。用 `within_rounding(单元格值, 文中数值)` 判断，不一致就报告。
5. “全面最优”表述：句子含 `outperform\w* all|best (?:on|across) (?:all|every)|state-of-the-art on all|在所有.*(?:最优|最好)|均优于` 时，对涉及的表逐列比较：其他行的数值高于本文方法（准确率类指标越大越好）就报告第一个反例，每句话最多一条。涉及的表：句中出现了其列名的表；一个列名都没出现时，用所有含本文方法行的表。只比较能转成数字的单元格。
6. 对应关系是规则推断的，结论最多到“疑似”。

**输出约定**：

| reason_code | 结论 | 严重程度 | 标题 |
|---|---|---|---|
| `text_table_mismatch` | 疑似问题 | 重要 | `摘要中的 85.3% 与表 1 “Ours / CellBench” 的 84.27 不一致` |
| `superlative_contradicted` | 疑似问题 | 重要 | `“在所有数据集上最优”与表 1 不符：BloodCell 上 ViT（92.0）高于本文方法（91.2）` |

- 标题中的位置名：句子 `kind == "abstract"` 写“摘要”；`section` 含 conclusion/结论 写“结论”；否则写“正文”。
- `location`：`locate_text(doc, "85.3%", page=…)`，找不到用句子位置；`evidence`：表格单元格（`label="表 1 单元格"`，`location` 用单元格 bbox）。
- `computation`：`表 1 中 Ours / CellBench = 84.27，文中为 85.3%`

**验收**：删除 T8 的两个 `@TODO_T8`，`pytest` 全部通过（干净论文中摘要写 84.3%，与 84.27 按一位小数一致，不能报）。

**提示词**：

```
请完成 TRAE_GUIDE.md 的任务 T8（实验结果前后一致性）。T4 已完成，doc.tables 中有表格内容 rows 和 cell_bboxes。
1. 先读 TRAE_GUIDE.md 第 1–3 节和任务卡 T8，再读 result_consistency.py 的文档说明、paper_audit/checks/_numbers.py，并打印样例论文的 doc.tables 和 doc.sentences 看清楚数据。
2. 实现 result_consistency.py 的 run()，严格按任务卡第 3 步“数值取之后最近的列名，没有再取之前的”的规则配对，只在唯一对应时比较，结论只到“疑似”。
3. 删除 tests/test_tasks.py 中 T8 两个测试上方的 @TODO_T8，不要修改测试内容。运行 pytest 直到全部通过（包括误报测试）。
4. 更新 result_consistency.py 顶部文档，去掉“尚未实现”。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

**参考实现**：完整版 `backend/paper_audit/checks/result_consistency.py`、`config/metrics.yaml`（指标词表）。

---

## 5. 后续可选任务（没有验收测试，按需要做）

完成这些任务时同样遵守第 2 节规则，并**自己补测试**（至少一个“该报的报了”、一个“不该报的没报”）。

| 任务 | 内容 | 要点 | 参考实现（完整版） |
|---|---|---|---|
| T9 | 支持 Word 和扫描版 PDF | 用 LibreOffice 把 DOCX 转为 PDF 后再解析；扫描页用 PyMuPDF 的 OCR（需要安装 tesseract） | `parsing/docx.py`、`parsing/pdf_native.py` 中的 `_try_ocr` |
| T10 | 大模型辅助判断 | 用 OpenAI 兼容接口（如 vLLM 部署的 Qwen）辅助配对、裁决候选文献。大模型只能把“疑似”升级为“确认”或否决，不能单独产生“确认”；计算一律由程序完成 | `llm/` 目录 |
| T11 | 网页改进 | 人工复核（属实 / 误报 / 待讨论 + 理由）、导出 HTML 报告、审查进度显示 | `frontend/`、`report/` |
| T12 | 部署 | Dockerfile、docker-compose | `deploy/` |

---

## 6. 进度

| 任务 | 状态 | 完成日期 | 备注 |
|---|---|---|---|
| 框架、解析、网页 | ✅ | | |
| 文献编号对应（示例） | ✅ | | |
| 占比计算（示例） | ✅ | | |
| T1 百分点与相对变化 | ✅ | 2026-12-03 | |
| T2 各部分之和与总数 | ✅ | 2026-12-03 | |
| T3 图、表、公式编号 | ✅ | 2026-12-03 | |
| T4 表格内容与合计 | ✅ | 2026-12-03 | |
| T5 参考文献真实性 | ✅ | 2026-12-03 | |
| T6 引用信息准确性 | ✅ | 2026-12-03 | |
| T7 图片是否疑似 AI 生成 | ✅ | 2026-12-03 | |
| T8 实验结果前后一致性 | ⬜ | | |

---

## 7. 常见问题

**Trae 说测试写错了，要改测试。**
先对照 `tests/fixtures/EXPECTED.md` 看样例论文里到底是什么。绝大多数情况是实现没按任务卡的输出约定写（例如标题格式、`reason_code` 拼写不一致）。确实是测试的问题时，由人来改，并在提交说明中写清楚原因。

**误报测试 `test_no_false_positives_on_clean_paper` 失败了。**
看失败信息中列出的发现项，说明新规则在正确的写法上也报了问题。把输出贴给 Trae，要求“收紧规则，不要修改测试”。

**解析结果不对（句子切错、区域标错）。**
运行 `python -m paper_audit.parser 论文.pdf` 看每一行的区域和句子。修改解析器后必须重新运行全部测试，解析器的改动会影响所有核查项。

**真实论文上效果和样例不一样。**
样例论文只覆盖了最典型的写法。遇到漏报或误报的真实论文时：把相关的那句话做成一个小测试（构造 `PaperDoc` 或在样例 `.tex` 中加入后重新编译），先让测试失败，再让 Trae 修改规则让它通过。

**想新增一条判定依据（任务卡以外的）。**
在 `paper_audit/checks/` 新建一个文件，照着 `numbering.py` 的结构写一个类，加上 `@register`；或者在已有核查项中加一个 `_detect_xxx` 方法并加入 `SENTENCE_DETECTORS`。同时在 `tests/` 中加测试。给 Trae 的提示词可以参照任务卡的格式写：背景（哪句话错在哪）、要改的文件、实现要点、输出约定、验收方式。
