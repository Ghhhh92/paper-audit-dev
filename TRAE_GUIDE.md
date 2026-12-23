# 开发说明书（给 Trae）

本项目是“学术论文可信性审查系统”的最小可运行版本。框架、解析、网页和六项核查已经完成；T1–T8 任务卡均已实现并通过测试。
第二阶段（中文论文支持）：解析器已重写，中文期刊和学位论文可以正确解析；规则补充和工具类工作是任务卡 T9–T14（第 4.2 节），已完成。
第三阶段（真实论文评测）：真实论文上发现的问题已修复；评测工具是任务卡 T15–T17（第 4.3 节）。

- **第 0 节写给人**：怎么用 Trae 一张张完成任务卡。
- **第 1–3 节写给 Trae**：项目结构、开发规则、结论类型的选择原则。每个任务开始前都要读。
- **第 4 节是任务卡**：每张卡最后有一段“提示词”，整段复制给 Trae 即可。第一阶段 T1–T8 已完成，第二阶段 T9–T14 在 4.2 节。

---

## 0. 使用方法（给人看）

### 准备

1. 安装 Python 3.10 及以上，在项目目录执行：
   ```bash
   pip install -r requirements.txt
   pytest                       # 应显示 286 passed
   python -m paper_audit        # 浏览器打开 http://127.0.0.1:8000，上传 tests/fixtures/sample_paper.pdf 试试
   ```
2. 用 Trae 打开项目文件夹。`.trae/rules/project_rules.md` 是项目规则，Trae 会自动遵守；可以在 Trae 的“设置 → 规则”中确认它已生效。
3. 建议先 `git init` 并提交一次，之后每完成一张任务卡提交一次，出问题时能回退。

### 每张任务卡的流程

1. 新开一个 Trae 对话（每张卡一个对话，避免上下文混乱），使用智能体模式（Builder / SOLO 等能改文件、能运行命令的模式）。第二阶段的任务卡在第 4.2 节，测试在 `tests/test_tasks_zh.py`。
2. 复制任务卡最后的“提示词”整段发给 Trae。
3. Trae 改完后，自己在终端运行 `pytest`：
   - **全部通过**（只剩后面任务的测试显示 skipped）→ 确认第 6 节进度表已打勾（Trae 会更新），`git commit`。
   - **有失败** → 把 pytest 的错误输出原样贴给 Trae，说“请修复，不要修改测试”。
   - **连续三轮修不好** → `git checkout .` 回退，新开对话重做；或者先让 Trae 只做任务卡中的第一步。
4. 检查 Trae 有没有改测试：`git diff tests/` 中只应看到删掉的 `@TODO_Tn` 那一行。如果改了别的，让它恢复。第二阶段还要检查 `git diff paper_audit/parser/` 为空（解析器不交给 Trae 改）。
5. 再用网页上传样例论文看一眼，新功能找出的问题应该出现在列表里，点击能在页面上看到高亮框。

### 顺序

按 T1 → T8 做。依赖关系：T4、T7 依赖 T3（需要图表对象），T8 依赖 T4（需要表格内容），T6 依赖 T5（复用核验结果）。
第一阶段 T1–T8 已全部完成。第二阶段 T9–T14 的顺序和依赖见第 4.2 节。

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
  parser/            PDF 解析（不要修改，见第 4.2 节）。python -m paper_audit.parser 论文.pdf 打印解析结果
    layout.py        视觉行（合并上标、拆开的行）、页眉页脚、阅读顺序与分栏、段落
    regions.py       区域：题名作者、摘要、目录、章节标题、正文、图表注、参考文献
    objects.py       图、表、公式对象；表格检测（有线、三线表、无线表）
    sentences.py     句子与文献引用
    references.py    参考文献条目（GB/T 7714、IEEE、APA），作者姓氏 author_surname()
    text.py          字符规范化、中文判断、句子切分、canonical_label() 编号比较
    pipeline.py      parse_pdf()、locate_text()
  checks/
    base.py          核查项基类 Check、CheckContext、Services、@register
    _numbers.py      数值工具：to_decimal、decimals_of、within_rounding、fmt
    numbering.py         ✅ 文中编号对应（按章编号 2-1 已支持；中文复合词和并列写法是 T9）
    numeric_accuracy.py  ✅ 数值计算准确性（中文写法补充是 T10）
    reference_existence.py  ✅ 参考文献真实性（中文文献、Crossref 覆盖不到的类型标为“无法判断”）
    citation_metadata.py    ✅ 引用信息准确性
    ai_image.py             ✅ 图片是否疑似 AI 生成
    result_consistency.py   ✅ 实验结果前后一致性（中文语序、方法归属；“最优”说法补充是 T11）
  review.py          依次运行核查项；default_services() 准备外部能力
  api.py             Web 接口；static/index.html 网页
  cli.py             命令行
  config.py          配置（环境变量、各核查项参数）
tests/
  test_parser.py / test_checks.py / test_api.py   已实现部分的测试
  test_tasks.py      第一阶段任务验收测试（T1–T8，已全部启用）
  test_zh.py         中文支持的测试（必须一直通过）
  test_tasks_zh.py   第二阶段任务验收测试（T9–T14，已全部启用）
  test_real_papers.py  真实论文上发现的问题的回归测试（必须一直通过）
  test_tasks_p3.py   第三阶段任务验收测试（T15–T17，先 skip，完成任务时删掉 @TODO_Tn）
  fake_crossref.py   模拟的 Crossref 和 doi.org 接口
  fixtures/          样例论文、干净论文、EXPECTED.md（预埋错误清单）
  fixtures/zh/       中文样例（期刊、学位论文、完整学位论文结构、仿《雷达学报》排版）、EXPECTED_zh.md、生成脚本 src/
```

### 数据模型要点（paper_audit/models.py）

| 对象 | 主要字段 |
|---|---|
| `PaperDoc` | `pages`、`sentences`、`references`、`citations`、`figures`、`tables`、`equations`；`doc.lines(kind)` 取某区域的全部文本行；`doc.sentence(id)` |
| `Line` | `text`、`page`、`bbox`、`block`（文本块编号）、`kind`（front / abstract / heading / body / caption / table / figure 图内文字 / references / back 文末作者简介等）、`section`、`size`（字号）、`bold` |
| `Sentence` | `id`、`text`、`kind`（abstract / body）、`section`（如 "4 Conclusion"）、`location` |
| `Reference` | `label`、`raw`、`authors`、`title`、`venue`、`year`、`doi`、`arxiv_id`、`volume`、`issue`、`pages`、`doc_type`（GB/T 7714 类型：J/C/M/D…）、`numbered`（是否顺序编码制；著者-出版年制为 False）、`location` |
| `Citation` | `raw`（"[5, 7]"）、`labels`（["5", "7"]）、`sentence_id`、`location` |
| `Figure` / `Table` / `Equation` | `label` 是原文编号（“2”“2-1”“S1”）；比较编号时用 `canonical_label()`，“2.1”与“2-1”视为同一个 |
| `Location` | `page`（从 1 开始）、`bboxes`（PDF 坐标，单位为点，左上角为原点）、`quote` |
| `Finding` | `status`、`severity`、`reason_code`、`title`、`message`、`location`、`evidence`、`computation` |

注意：检测到的表格区域内的文字行 `kind` 是 `table`；公式行的 `kind` 是 `body`，但不构成句子；`doc.sentences` 里只有正文段落和摘要的句子。图注、表注的 `kind` 是 `caption`，也不在句子里。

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

1. **不要修改测试来让它通过。** 完成任务时只删除 `tests/test_tasks.py` 或 `tests/test_tasks_zh.py` 中对应的 `@TODO_Tn` 标记行。如果认为测试有误，停下来说明理由。
2. **误报测试必须一直通过**：`tests/test_checks.py::test_no_false_positives_on_clean_paper`（英文干净论文）和 `tests/test_zh.py::test_full_thesis_no_false_positives`（完整学位论文）。失败说明新规则有误报，要收紧规则。
3. **数值计算一律用 `Decimal`**（`_numbers.py` 的工具），不要用 `float`；比较时用 `within_rounding`，按原文的小数位判断。
4. **每条“确认问题”和“疑似问题”都必须有 `location`**，而且 `bboxes` 不能为空。优先用 `locate_text` 精确到出错的文字，找不到时用句子、图注或参考文献条目的位置。
5. **数据模型只加不改**：可以给 `models.py` 中的类加新字段（必须有默认值），不能删除或改名已有字段。
6. **一个核查项一个文件**，放在 `paper_audit/checks/`。共用的工具函数放在以下划线开头的文件里（如 `_crossref.py`），不会被当成核查项。
7. **外部请求只能通过 `ctx.services.http`**，不要自己 `import requests` 或新建 `httpx.Client`；`http` 为 `None` 时返回“无法评估”。
8. **用户能看到的文字都用中文**：标题、说明、计算过程、摘要。`reason_code` 用英文小写加下划线，与任务卡一致，不要自己改名。
9. **新增依赖要写进 `requirements.txt`**，并说明理由。能用标准库或已有依赖（pymupdf、httpx）解决的就不要加。
10. **改完要运行 `pytest`**，全部通过才算完成；同时更新被修改的核查项文件顶部文档说明中的“已实现”列表。
11. 只做当前任务卡要求的事，不要顺手重构其他文件。
12. **不要修改 `paper_audit/parser/`**。解析结果不对时停下来说明（附上 `python -m paper_audit.parser` 的输出），不要在核查项里绕过。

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

## 4.2 第二阶段任务卡：中文论文（T9–T14）

第二阶段之前，解析器已经重写为 `paper_audit/parser/` 包，支持中文期刊、Word 导出的学位论文和完整的学位论文结构；参考文献核验、结果一致性、按章编号也已改好（测试见 `tests/test_zh.py`）。剩下的是规则补充和工具类工作，验收测试在 `tests/test_tasks_zh.py`，中文样例中预埋的错误见 `tests/fixtures/zh/EXPECTED_zh.md`。

**第二阶段的额外规则**（同时写进了 `.trae/rules/project_rules.md`）：

- 不要修改 `paper_audit/parser/` 下的文件。解析结果不对时，把论文和 `python -m paper_audit.parser 论文.pdf` 的输出记下来交给负责解析器的人，不要在核查项里绕过解析问题。
- `tests/test_zh.py` 必须一直通过，特别是 `test_full_thesis_no_false_positives`（完整学位论文上不能有误报）。
- 中文规则的写法：正则里的汉字直接写，不用 `\u` 转义；解析器已经去掉了中文和数字之间的空格（“120 名” 会变成 “120名”），规则里不必考虑这种空格。

| 任务 | 内容 | 难度 | 依赖 |
|---|---|---|---|
| T9 | 中文图表编号提及：复合词误报、并列写法 | 易 | — |
| T10 | 中文数值写法：量词、总数说法、“由……提升至……”、年份 | 易 | — |
| T11 | “最优”类表述：更多说法、只点名某个数据集 | 易 | — |
| T12 | Crossref 并发与重试 | 中 | — |
| T13 | 上传 Word 文档 | 中 | — |
| T14 | 批量评测脚本（需要大量真实论文和计算时间） | 中 | T13 可选 |

T9–T11 互不依赖，可以按任意顺序做。T14 做完后请按卡中“交付”一节在真实论文上运行，把报告发回来，用来决定下一轮解析器的改进。

### T9 中文图表编号提及

**背景**：中文样例里 “该数据集**代表3**种细胞” 被当成 “表3”，“选取**视图4**作为参照” 被当成 “图4”，学位论文里 “**发表2**篇论文” 被当成 “表2”，都误报为“不存在”。另外 “Figs. 2 and 3”“图2、3”“表1和2” 只认出了第一个编号，“图1(a)和(b)” 只认出了子图 a。

**要改的文件**：`paper_audit/checks/numbering.py`

**实现要点**：

1. 新增模块级函数 `extract_mentions(text: str) -> list[tuple[str, str, list[str]]]`，返回句子中的图表公式提及：`(类型, 编号, 子图列表)`，类型为 `figure` / `table` / `equation`，编号经过 `canonical_label`（“3.2” → “3-2”），按在文中出现的顺序排列。`NumberingCheck._raw_mentions` 改为使用它（`_Mention.raw` 仍然是匹配到的原文片段，用于 `locate_text` 定位，可以写一个内部函数同时返回 raw，`extract_mentions` 去掉 raw）。
2. 复合词：中文 “图”“表”“式” 和前一个字组成词时不算提及。词表写成模块级常量，至少包括：视图 地图 试图 意图 企图 构图 草图 蓝图 截图 制图 绘图 版图 拼图；代表 发表 列表 外表 仪表 报表 年表 课表 图表；方式 模式 形式 格式 样式 范式 仪式 程式 正式。“公式”“等式” 后面的编号是公式提及，要保留。“示意图3” 仍然算图 3（“意图” 前面是 “示” 时不排除）。
3. 并列编号：英文 “Figs. 2 and 3”“Figures 2, 3 and 5”“Tables 1 and 2”，中文 “图2、3”“表1和2”“图2、3和5”。后面的编号与前一个同类型。中文并列编号后面紧跟量词（个 种 类 项 篇 张 例 人 名 年 月 日 次 组 倍）时不算，例如 “如图2和3种方法” 中的 3 不是图号。
4. 子图并列：“图1(a)和(b)”“图1（a）、（b）” 的子图为 a、b。
5. 区间（“Figs. 2-4”）保持原样返回 “2-4”，检查时由已有的 `_expand_range` 按论文的编号方式处理，不要在 `extract_mentions` 里展开。

**输出约定**：不新增原因代码；已有的 `figure_number_missing` 等标题格式不变。

**验收**：删除 `tests/test_tasks_zh.py` 中 T9 的两个 `@TODO_T9`，`pytest` 全部通过。

**提示词**：

```
请完成 TRAE_GUIDE.md 第 4.2 节的任务 T9（中文图表编号提及）。
1. 先读 TRAE_GUIDE.md 第 1–3 节、第 4.2 节开头的额外规则和任务卡 T9，再读 paper_audit/checks/numbering.py 和 tests/test_tasks_zh.py 中 T9 的测试。
2. 在 numbering.py 中新增 extract_mentions(text)，按任务卡第 2–5 步处理复合词、并列编号和子图并列，并让 _raw_mentions 使用它。词表写成模块级常量。
3. 删除 tests/test_tasks_zh.py 中 T9 两个测试上方的 @TODO_T9，不要修改测试内容，不要修改 paper_audit/parser/ 下的文件。运行 pytest 直到全部通过。
4. 更新 numbering.py 顶部文档，并在 TRAE_GUIDE.md 第 6 节把 T9 标为 ✅。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

### T10 中文数值写法

**背景**：中文样例里的三处数值错误目前都漏报了：

- “在参与标注的120名人员中，专家45人（37.5%），学生30人（26.0%）”：数值和括号之间有量词 “人”，总数的说法是 “在……120名人员中”
- “共收集200张图像，其中120张用于训练，70张用于测试”：“共” 后面先是动词，再是数字
- “准确率由82.1%提升至87.6%，相对提高了5.5%”：变化的说法是 “由……提升至……”

另外英文 “from 2019 to 2021, an increase of 3%” 被当成数值变化，误报 `change_mismatch`。

**要改的文件**：`paper_audit/checks/numeric_accuracy.py`（主要是模块顶部的正则常量和 `_find_total`）

**实现要点**：

1. `COUNT_PERCENT_RE`：数字和括号之间允许一个量词：例 人 名 个 张 份 只 篇 所 家 次 项 位。
2. `TOTAL_PATTERNS` 增加中文总数说法（拿测试中的句子逐条验证）：
   - “在参与标注的120名人员中”：`在` + 不含逗号句号的若干字 + 数字 + 量词 + 若干字 + `中`
   - “本研究共纳入受试者120例”“共收集200张”：`共` + 可选的动词和名词（不超过 6 个汉字）+ 数字 + 量词
   - “120例患者中”：数字 + 例/名/位 + 不超过 6 个汉字 + `中`
   - “n=120”“N = 120”
   总数的数值要和比例中的部分数区分开：“其中男性45例（37.5%）” 里的 45 不是总数。
3. `SUM_TOTAL_PATTERNS` 增加 “共收集200张图像”“共采集图像200张” 这类说法（`共` 后面先有动词或名词）。部分数值只取 “其中” 之后、与总数**单位相同**的数（总数是 “200张” 时只取 “120张”“70张”）；总数后面没有单位时保持现在的做法。
4. `CHANGE_RE` 增加 “由……提升至/提高至/增加至/增至/上升至/降低至/下降至/减少至/降至……”。
5. 年份不是变化：变化前后两个数都不带 % 且其中一个是 1900–2100 之间的整数时，不核算。不带 % 的普通数值（“from 82.1 to 87.6”）仍然核算。
6. 只改规则，不改判定逻辑和输出格式；`ratio_mismatch` 的“确认/疑似”判断沿用现有做法（同句另有一处比例用同一分母算对了才是确认问题）。

**输出约定**：不新增原因代码，计算过程格式不变：`30 / 120 × 100 = 25.0%，文中为 26.0%`、`120 + 70 = 190，文中总数为 200`。

**验收**：删除 T10 的全部 `@TODO_T10`，`pytest` 全部通过（包括 `tests/test_checks.py` 和 `tests/test_zh.py` 中的误报测试）。

**提示词**：

```
请完成 TRAE_GUIDE.md 第 4.2 节的任务 T10（中文数值写法）。
1. 先读 TRAE_GUIDE.md 第 1–3 节、第 4.2 节开头的额外规则和任务卡 T10，再读 paper_audit/checks/numeric_accuracy.py 和 tests/test_tasks_zh.py 中 T10 的测试。
2. 按任务卡第 1–5 步修改 numeric_accuracy.py 顶部的正则常量和 _find_total、_detect_sum、_detect_change 中必要的部分。每加一条规则，就用测试中的句子验证一次，注意不要让 “其中男性45例” 被当成总数。
3. 删除 tests/test_tasks_zh.py 中 T10 测试上方的 @TODO_T10，不要修改测试内容，不要修改 paper_audit/parser/ 下的文件。运行 pytest 直到全部通过，特别注意误报测试。
4. 更新 numeric_accuracy.py 顶部文档，并在 TRAE_GUIDE.md 第 6 节把 T10 标为 ✅。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

### T11 “最优”类表述

**背景**：结果一致性只认得 “在所有……最优”“均优于”“outperform all” 等少数说法，“均取得了最优结果”“全面优于”“best performance on all datasets” 都漏掉了。另外 “本文方法在 BloodCell 上取得了最高的准确率” 这种只点名一个数据集的说法也可以核对，而 “本文方法在 CellBench 上取得了最优结果” 不应因为 BloodCell 列而报错。

**要改的文件**：`paper_audit/checks/result_consistency.py`（`SUPERLATIVE_RE` 和 `_superlatives`）

**实现要点**：

1. 把 “最优”类说法分成两种，写成两个模块级正则：
   - 全面最优：在所有/各/两个……上 + 均/都/全面 + 最优/最好/最佳/优于；best/superior/outperform + all/every/each 等
   - 最优（不带“所有”）：最优 最好 最佳 最高 最低（错误率类）、best、highest
2. 句子必须提到本文方法（用已有的 `OURS_RE`），而且 “最优” 说的是本文方法：句中本文方法之前没有其他方法名作主语（例如 “ViT在BloodCell上取得了最优结果” 不报）。可以用已有的 `_method_names` 和 `_mentions` 判断最近的主语。
3. 要检查的列：句中点名了列名（数据集）时，只检查这些列；没有点名、但是全面最优说法时，检查所有列；没有点名、也不是全面最优说法时，不检查。
4. 标题：全面最优沿用现有标题；只点名某个数据集时写 `“在 BloodCell 上最优”与表 1 不符：BloodCell 上 ViT（92.0）高于本文方法（91.2）`。计算过程格式不变。

**输出约定**：原因代码仍为 `superlative_contradicted`，结论“疑似问题”，严重程度“重要”，`computation`：`表 1 中 BloodCell：ViT = 92.0，本文方法 = 91.2`。

**验收**：删除 T11 的两个 `@TODO_T11`，`pytest` 全部通过。

**提示词**：

```
请完成 TRAE_GUIDE.md 第 4.2 节的任务 T11（“最优”类表述）。
1. 先读 TRAE_GUIDE.md 第 1–3 节、第 4.2 节开头的额外规则和任务卡 T11，再读 paper_audit/checks/result_consistency.py（特别是 OURS_RE、_method_names、_mentions、_superlatives）和 tests/test_tasks_zh.py 中 T11 的测试。
2. 按任务卡第 1–4 步修改 SUPERLATIVE_RE 和 _superlatives，不要改动 _text_vs_table 及其辅助函数。
3. 删除 tests/test_tasks_zh.py 中 T11 测试上方的 @TODO_T11，不要修改测试内容，不要修改 paper_audit/parser/ 下的文件。运行 pytest 直到全部通过。
4. 在 TRAE_GUIDE.md 第 6 节把 T11 标为 ✅。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

### T12 Crossref 并发与重试

**背景**：参考文献是一条一条按顺序查的，一篇 60 条参考文献的论文要请求一两百次，要等一两分钟；Crossref 繁忙时返回 429（请求过多）或 5xx，目前直接算作“查询失败”。

**要改的文件**：`paper_audit/checks/_crossref.py`、`reference_existence.py`、`citation_metadata.py`

**实现要点**：

1. `_crossref.py` 中所有请求（`_lookup_doi`、`_doi_registered`、`_search`）都经过一个新函数 `_get(http, url, params=None)`：遇到 429、500、502、503、504 时最多重试 3 次，等待时间优先用响应头 `Retry-After`（秒），没有时依次等 1、2、4 秒；等待用 `time.sleep`（模块顶部 `import time`，测试会替换它）。重试用完仍失败时抛出异常，异常信息中包含状态码（如 “HTTP 429”），由 `resolve` 记为 `status="error"`。
2. 新增 `resolve_all(http, refs, workers: int = 4) -> dict[str, Resolution]`：用 `concurrent.futures.ThreadPoolExecutor` 并发调用 `resolve`，返回以 `ref.label` 为键的结果。`resolve` 已有按客户端的缓存，`resolve_all` 之后再调用 `resolve` 会直接命中缓存。
3. `reference_existence.py` 和 `citation_metadata.py` 的 `run()` 开头先调用 `resolve_all(ctx.services.http, refs, workers=ctx.cfg("workers"))` 预取结果，`default_config` 中加 `"workers": 4`。后面的逻辑不变。
4. 并发数不要超过 8：Crossref 对没有填联系邮箱的请求限制更严。`config.py` 中的 `PA_CROSSREF_MAILTO` 已经会加到 User-Agent 里，在 README 中提醒填写。

**输出约定**：不新增原因代码。

**验收**：删除 T12 的三个 `@TODO_T12`，`pytest` 全部通过。

**提示词**：

```
请完成 TRAE_GUIDE.md 第 4.2 节的任务 T12（Crossref 并发与重试）。
1. 先读 TRAE_GUIDE.md 第 1–3 节、第 4.2 节开头的额外规则和任务卡 T12，再读 paper_audit/checks/_crossref.py、reference_existence.py、citation_metadata.py 和 tests/test_tasks_zh.py 中 T12 的测试。
2. 按任务卡第 1–3 步实现 _get（重试）和 resolve_all（并发），并在两个核查项中预取。不要改变核验和打分逻辑。
3. 删除 tests/test_tasks_zh.py 中 T12 测试上方的 @TODO_T12，不要修改测试内容。运行 pytest 直到全部通过。
4. 在 README 中提醒填写 PA_CROSSREF_MAILTO，在 TRAE_GUIDE.md 第 6 节把 T12 标为 ✅。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

### T13 上传 Word 文档

**背景**：学位论文大多是 Word 文件，目前网页只能上传 PDF。

**要改的文件**：新建 `paper_audit/convert.py`；修改 `paper_audit/api.py`、`paper_audit/cli.py`、`static/index.html`（文件选择框允许 .docx/.doc）

**实现要点**：

1. `convert.py`：
   - `class ConversionError(Exception)`，异常信息是给用户看的中文。
   - `to_pdf(src: Path, out_dir: Path) -> Path`：用 LibreOffice 无界面模式转换：`soffice --headless --convert-to pdf --outdir <out_dir> <src>`，超时 120 秒。用 `shutil.which("soffice") or shutil.which("libreoffice")` 找程序，找不到时抛出 `ConversionError("服务器未安装 LibreOffice，无法处理 Word 文件，请上传 PDF")`。转换失败或超时也抛出 `ConversionError`。
   - 同时转换多个文件时 LibreOffice 会互相冲突：每次转换用单独的配置目录，加参数 `-env:UserInstallation=file:///<临时目录>`（临时目录用 `tempfile.mkdtemp()`，用完删除）。
2. `api.py` 的上传接口：
   - 按扩展名判断类型：`.pdf`、`.docx`、`.doc`，其他扩展名返回 400 “目前只支持 PDF 和 Word（.docx/.doc）文件”。
   - 检查文件头与扩展名一致：PDF 以 `%PDF` 开头，.docx 以 `PK\x03\x04` 开头，.doc 以 `\xD0\xCF\x11\xE0` 开头；不一致返回 400 “文件内容与扩展名不符”。
   - Word 文件先保存到临时目录，调用 `convert.to_pdf(...)` 转成 PDF（**通过 `convert.to_pdf` 调用，不要 `from .convert import to_pdf`**，测试会替换它），`ConversionError` 返回 400 和异常信息。转换放进 `asyncio.to_thread`。
   - 审查结果中的 `filename` 是用户上传的原文件名；保存的 `paper.pdf` 是转换后的 PDF（网页高亮用）。
3. `cli.py` 同样支持 Word 文件。
4. `requirements.txt` 不需要新增依赖；README 写明需要安装 LibreOffice（Ubuntu：`apt install libreoffice-writer fonts-noto-cjk`，中文字体不装会乱码或排版错位）。

**输出约定**：见上面的错误信息文字（测试检查其中的 “PDF”“Word”“扩展名”“LibreOffice”）。

**验收**：删除 T13 的四个 `@TODO_T13`，`pytest` 全部通过（本机没装 LibreOffice 时 `test_t13_real_conversion` 显示 skipped，这是正常的）。

**提示词**：

```
请完成 TRAE_GUIDE.md 第 4.2 节的任务 T13（上传 Word 文档）。
1. 先读 TRAE_GUIDE.md 第 1–3 节、第 4.2 节开头的额外规则和任务卡 T13，再读 paper_audit/api.py、paper_audit/cli.py、tests/test_api.py 和 tests/test_tasks_zh.py 中 T13 的测试。
2. 新建 paper_audit/convert.py，按任务卡实现 to_pdf 和 ConversionError；修改上传接口支持 .docx/.doc，注意通过 convert.to_pdf 调用；命令行同样支持；网页文件选择框允许 Word 文件。
3. 删除 tests/test_tasks_zh.py 中 T13 测试上方的 @TODO_T13，不要修改测试内容。运行 pytest 直到全部通过。
4. README 写明需要安装 LibreOffice 和中文字体；在 TRAE_GUIDE.md 第 6 节把 T13 标为 ✅。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

### T14 批量评测脚本

**背景**：样例论文只覆盖了典型写法。要知道系统在真实论文上的效果，需要一次处理几十上百篇论文，统计解析结果和发现项，自动找出“看起来解析失败”的论文。这一步计算量大、耗时长，但规则简单。

**要改的文件**：新建 `paper_audit/evaluate.py`

**实现要点**：

1. `evaluate_paths(paths: list[Path], online: bool = False, workers: int = 1) -> list[dict]`：每个文件一行，按文件名排序。每行的键：
   `file`（文件名）、`pages`、`seconds`（float，解析加核查用时）、`sentences`、`abstract_sentences`、`headings`、`references`、`citations`、`max_citation_label`（正文引用的最大编号，没有为 0）、`figures`、`tables`、`equations`、`confirmed`、`suspected`、`to_verify`、`advisory`、`not_assessable`（各结论的发现项数）、`error`（出错信息，没出错为空字符串）、`anomalies`（异常提示列表）、`findings`（发现项列表，每项是 `{"check_id", "status", "reason_code", "title", "page"}`）。
2. 默认离线：`online=False` 时用 `Services(http=None, forensics=None, pdf_path=...)`，**不访问任何网络**；`online=True` 时用 `review.default_services()`。
3. 一个文件出错（打不开、解析异常）不影响其他文件：捕获异常，`error` 写异常信息，`anomalies` 包含 “处理失败”，其余数值为 0。
4. `workers > 1` 时用 `concurrent.futures.ProcessPoolExecutor` 并行处理；结果与 `workers=1` 相同（除了 `seconds`）。
5. 异常提示（文字必须照写）：
   - `未识别到参考文献`：references 为 0
   - `未识别到正文句子`：sentences 为 0
   - `未识别到章节标题`：headings 为 0
   - `引用编号超出参考文献数量`：max_citation_label 大于 references（references 大于 0 时）
   - `大量编号不存在（可能是解析问题）`：figure/table/equation_number_missing 合计不少于 3 条
   - `存在超长句子（可能混入了表格或页眉）`：有句子超过 300 个字符
6. `write_report(rows, out_dir: Path)`：写出三个文件（UTF-8 带 BOM，Excel 打开不乱码）：
   - `summary.csv`：每篇一行，列为第 1 步中除 `findings` 外的键，`anomalies` 用 “；” 连接；
   - `findings.csv`：每个发现项一行，列为 `file, check_id, status, reason_code, title, page`；
   - `anomalies.md`：只列出有异常提示的论文和提示内容，最后统计各原因代码出现的次数。
7. 命令行：`python -m paper_audit.evaluate 论文文件夹 --out 报告目录 [--online] [--workers 4]`，递归查找文件夹中的 PDF，处理时打印进度（第几篇 / 共几篇、文件名、用时）。

**交付（人来做，在真实论文上运行）**：

1. 收集 30–100 篇**中文** PDF：实验室往届学位论文、已公开发表的中文期刊论文（知网、万方下载的），尽量覆盖不同学校模板、不同期刊、Word 和 LaTeX 两种来源。**未公开的稿件不要放进来**。
2. 运行 `python -m paper_audit.evaluate 论文文件夹 --out 报告 --workers 4`（离线，不访问网络）。
3. 把 `报告/summary.csv`、`报告/anomalies.md` 发回来；对 `anomalies.md` 里列出的论文，再各运行一次 `python -m paper_audit.parser 论文.pdf > 论文名.txt`，连同 PDF（只限已公开的论文）一起发回来。这些是下一轮改进解析器的依据。
4. 有时间的话，挑 10 篇论文人工看一遍 `findings.csv`，在最后加一列“属实 / 误报”，这是估算准确率的依据。

**验收**：删除 T14 的四个 `@TODO_T14`，`pytest` 全部通过。

**提示词**：

```
请完成 TRAE_GUIDE.md 第 4.2 节的任务 T14（批量评测脚本）。
1. 先读 TRAE_GUIDE.md 第 1–3 节、第 4.2 节开头的额外规则和任务卡 T14，再读 paper_audit/review.py、paper_audit/cli.py 和 tests/test_tasks_zh.py 中 T14 的测试。
2. 新建 paper_audit/evaluate.py，按任务卡第 1–7 步实现 evaluate_paths、write_report 和命令行入口。默认离线，不访问任何网络；一个文件出错不影响其他文件；异常提示的文字照抄任务卡。
3. 删除 tests/test_tasks_zh.py 中 T14 测试上方的 @TODO_T14，不要修改测试内容，不要修改 paper_audit/parser/ 下的文件。运行 pytest 直到全部通过。
4. 在 README 中加一段批量评测的用法，在 TRAE_GUIDE.md 第 6 节把 T14 标为 ✅。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

---

## 4.3 第三阶段任务卡：真实论文评测（T15–T17）

第二阶段完成后，用真实论文测试发现了一批问题（作者简介被当成参考文献、图注与图内文字粘连导致“图 8 不存在”、
补充材料被当成参考文献、著者-出版年制论文大量误报“从未被引用”等），已经修复，测试见 `tests/test_real_papers.py`。
这类问题只有在大量真实论文上运行才能发现，所以第三阶段的任务是把“收集论文 → 批量运行 → 人工判断 → 统计准确率”
这条流程做成工具。验收测试在 `tests/test_tasks_p3.py`。

**第三阶段的额外规则**（第 4.2 节的规则继续有效）：

- 仍然不要修改 `paper_audit/parser/`。
- `tests/test_real_papers.py` 必须一直通过。
- 下载的论文 PDF、评测报告不要提交到仓库（已在 `.gitignore` 中排除 `corpus/pdfs/`、`corpus/reports/`）。
  只下载公开发表、可以免费获取的论文；**未公开的稿件不要放进来**。

| 任务 | 内容 | 难度 | 依赖 |
|---|---|---|---|
| T15 | 公开论文语料下载脚本，以及一份起步用的论文清单 | 易 | — |
| T16 | 人工标注模板与准确率统计 | 易 | T14 |
| T17 | 解析结果缓存（批量评测反复运行时省时间） | 易 | T14 |

三张卡都完成后，请按本节最后的“交付”一节在 50–100 篇真实论文上运行，把结果发回来，用于下一轮改进。

### T15 公开论文语料下载

**背景**：批量评测需要大量真实论文。手动一篇篇下载费时，也容易混进需要登录的网页。

**要改的文件**：新建 `paper_audit/corpus.py`、`corpus/sources.example.csv`；`.gitignore` 加入 `corpus/pdfs/`、`corpus/reports/`

**实现要点**：

1. 清单格式（CSV，UTF-8 带 BOM，Excel 可编辑）：`id, url, lang, venue, note`。`id` 用作文件名（`<id>.pdf`），`lang` 为 `zh` 或 `en`。
2. `download_corpus(manifest: Path, out_dir: Path, http: httpx.Client | None = None, max_mb: float = 50) -> list[dict]`：
   - 逐行下载，每行返回 `{"id", "url", "lang", "venue", "status", "sha256", "bytes"}`；
   - `status`：`ok`（下载成功）、`skipped`（`out_dir/manifest.json` 中已有这一条且文件存在，不再请求）、
     `not_pdf`（内容不是以 `%PDF` 开头，常见于需要登录的网页）、`too_large`（超过 `max_mb`）、
     `error: HTTP 404` / `error: <异常类型>: <信息>`（其他错误，信息中要有状态码）；
   - 只有 `ok` 的才保存为 `out_dir/<id>.pdf`；
   - 全部处理完后把结果写入 `out_dir/manifest.json`（列表，`ensure_ascii=False`），之前已有的条目保留；
   - `http` 为 `None` 时自己建 `httpx.Client(follow_redirects=True, timeout=60)`，User-Agent 写明项目名（与 config.py 中的一致）；
   - 每次请求之间停 1 秒（`time.sleep`），不要给对方网站造成压力。
3. 命令行：`python -m paper_audit.corpus corpus/sources.csv --out corpus/pdfs [--max-mb 50]`，打印每篇的结果和汇总。
4. `corpus/sources.example.csv`：至少 10 条，中英文都有，`id` 不重复，`url` 都是 https。英文可以用 arXiv
   （如 `https://arxiv.org/pdf/1706.03762`）；中文选开放获取的期刊（例如《雷达学报》网站提供 PDF 免费下载，
   地址形如 `https://radars.ac.cn/cn/article/pdf/preview/10.12000/JR22228.pdf`）。每条链接都先在浏览器中打开确认能下载 PDF，
   不要编造链接。

**验收**：删除 T15 的三个 `@TODO_T15`，`pytest` 全部通过。

**提示词**：

```
请完成 TRAE_GUIDE.md 第 4.3 节的任务 T15（公开论文语料下载）。
1. 先读 TRAE_GUIDE.md 第 1–3 节、第 4.2 节和第 4.3 节开头的额外规则、任务卡 T15，再读 tests/test_tasks_p3.py 中 T15 的测试。
2. 新建 paper_audit/corpus.py，按任务卡实现 download_corpus 和命令行入口；.gitignore 加入 corpus/pdfs/、corpus/reports/。
3. 新建 corpus/sources.example.csv，至少 10 条中英文公开论文，每条链接都要实际确认能下载到 PDF，不要编造。
4. 删除 tests/test_tasks_p3.py 中 T15 测试上方的 @TODO_T15，不要修改测试内容，不要修改 paper_audit/parser/。运行 pytest 直到全部通过。
5. 在 TRAE_GUIDE.md 第 6 节把 T15 标为 ✅。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

### T16 人工标注与准确率统计

**背景**：要知道系统报告的问题有多少是真的（准确率），漏了多少（召回率），需要人看过每条发现项并判断。
这一步的工具很简单，但没有它，改进就只能凭感觉。

**要改的文件**：新建 `paper_audit/benchmark.py`

**实现要点**：

1. `make_label_templates(findings_csv: Path, out_dir: Path)`：读 T14 生成的 `findings.csv`，每篇论文生成一个
   `<论文名去掉 .pdf>.labels.json`：
   `{"file": "a.pdf", "findings": [{"check_id", "status", "reason_code", "title", "page", "verdict": "", "note": ""}, …], "missed": []}`。
   `status` 为 `not_assessable` 的发现项不放进去；一篇论文没有剩下的发现项就不生成文件。已存在的标注文件不覆盖（人可能已经标了一半）。
2. 人来填写：`verdict` 填 `"true"`（属实）或 `"false"`（误报）；系统漏掉的问题写进 `missed`：`{"reason_code", "page", "note"}`。
3. `score(labels_dir: Path) -> dict`：汇总所有标注文件，返回
   `{"overall": {...}, "by_reason": {原因代码: {...}}}`，每组的键为 `true`、`false`、`unlabeled`（verdict 为空）、`missed`、
   `precision`（true /(true + false)，分母为 0 时为 None）、`recall`（true /(true + missed)，分母为 0 时为 None）。
4. `write_benchmark(result, path: Path)`：写一个 Markdown 表格，每个原因代码一行，准确率、召回率写成百分数（保留一位小数，如 `33.3%`），最后一行是总计。
5. 命令行：`python -m paper_audit.benchmark template 报告/findings.csv --out corpus/labels`、
   `python -m paper_audit.benchmark score corpus/labels --out corpus/benchmark.md`。

**验收**：删除 T16 的三个 `@TODO_T16`，`pytest` 全部通过。

**提示词**：

```
请完成 TRAE_GUIDE.md 第 4.3 节的任务 T16（人工标注与准确率统计）。
1. 先读 TRAE_GUIDE.md 第 4.3 节开头的额外规则和任务卡 T16，再读 paper_audit/evaluate.py（findings.csv 的格式）和 tests/test_tasks_p3.py 中 T16 的测试。
2. 新建 paper_audit/benchmark.py，按任务卡实现 make_label_templates、score、write_benchmark 和命令行入口。
3. 删除 tests/test_tasks_p3.py 中 T16 测试上方的 @TODO_T16，不要修改测试内容。运行 pytest 直到全部通过。
4. 在 README 中加一段“如何标注、如何统计准确率”，在 TRAE_GUIDE.md 第 6 节把 T16 标为 ✅。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

### T17 解析结果缓存

**背景**：在上百篇论文上反复运行批量评测时，大部分时间花在解析 PDF 上，而解析结果只在解析器改动后才会变。

**要改的文件**：新建 `paper_audit/cache.py`；修改 `paper_audit/evaluate.py`

**实现要点**：

1. `cache.py`：模块顶部 `from .parser import PARSER_VERSION, parse_pdf`（测试会替换这两个名字，所以函数里要通过模块内的这两个名字调用，不要在函数里重新 import）。
2. `parse_cached(path: Path, cache_dir: Path) -> PaperDoc`：缓存键 = 文件内容的 sha256 + `PARSER_VERSION`；
   命中时从 `cache_dir/<键>.json` 读出（`PaperDoc.model_validate_json`），否则调用 `parse_pdf` 并写入（`doc.model_dump_json()`）。
   `filename` 字段按本次的文件名设置（同一内容可能换了文件名）。
3. `evaluate_paths(paths, online=False, workers=1, cache_dir=None)`：`cache_dir` 不为 None 时用 `parse_cached` 代替 `parse_pdf`；命令行加 `--cache 目录`。
4. 解析器改动后由负责解析器的人把 `PARSER_VERSION` 加一，旧缓存自然失效；不要手动删缓存。

**验收**：删除 T17 的两个 `@TODO_T17`，`pytest` 全部通过。

**提示词**：

```
请完成 TRAE_GUIDE.md 第 4.3 节的任务 T17（解析结果缓存）。
1. 先读 TRAE_GUIDE.md 第 4.3 节开头的额外规则和任务卡 T17，再读 paper_audit/evaluate.py、paper_audit/models.py 中的 PaperDoc，以及 tests/test_tasks_p3.py 中 T17 的测试。
2. 新建 paper_audit/cache.py，实现 parse_cached；evaluate_paths 增加 cache_dir 参数，命令行增加 --cache。注意按任务卡第 1 条的方式引用 parse_pdf 和 PARSER_VERSION。
3. 删除 tests/test_tasks_p3.py 中 T17 测试上方的 @TODO_T17，不要修改测试内容，不要修改 paper_audit/parser/。运行 pytest 直到全部通过。
4. 在 TRAE_GUIDE.md 第 6 节把 T17 标为 ✅。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

### 交付（人来做，T15–T17 完成后）

这一步要花几个小时的计算和人工，但正是它决定下一轮改什么：

1. 准备清单：复制 `corpus/sources.example.csv` 为 `corpus/sources.csv`，补到 50–100 篇：中文期刊至少 30 篇
   （尽量覆盖不同期刊：通信、计算机、医学、管理类各几篇）、英文 20 篇以上，再加几篇已公开的往届学位论文。
2. 下载：`python -m paper_audit.corpus corpus/sources.csv --out corpus/pdfs`。
3. 离线评测：`python -m paper_audit.evaluate corpus/pdfs --out corpus/reports --workers 4 --cache corpus/cache`；
   再在线运行一次（核验参考文献，速度较慢）：加 `--online`，输出到 `corpus/reports_online`。
4. 标注：`python -m paper_audit.benchmark template corpus/reports/findings.csv --out corpus/labels`，
   挑 10–20 篇，打开论文逐条判断，填写 `verdict`；看论文时发现系统漏掉的问题写进 `missed`。
5. 统计：`python -m paper_audit.benchmark score corpus/labels --out corpus/benchmark.md`。
6. 发回：`corpus/reports/summary.csv`、`corpus/reports/anomalies.md`、`corpus/benchmark.md`、标注文件，
   以及 `anomalies.md` 中列出的论文和误报最多的几篇论文（只限已公开的）的 PDF 和
   `python -m paper_audit.parser 论文.pdf` 的输出。

---

## 4.4 第四阶段任务卡：回归对比与异常提示（T18–T19）

第三阶段之后，在一篇真实《雷达学报》论文和另外 87 篇论文（arXiv、ACL、BMC、Elsevier、AI Magazine，
以及十几所高校学位论文模板和几种中文期刊的参考文献格式示例）上逐篇排查，修复了一批解析问题：

- 第 11 页“作 者 简 介”排在右栏参考文献之前，参考文献 [22]–[28] 丢失（误报 7 条“文献编号不存在”）；
- 解析一篇要 100 秒：PyMuPDF 2.x 的表格检测默认启用一个版面模型，在几万个矢量散点的页面上极慢；
  关掉后速度快 2–10 倍，但有些表格原来靠这个模型才找到，于是补上了三线表、双语多行表注、同页多表等检测；
- 双行页眉截断参考文献表、脚注里的引用没算、附录图表报“未被提及”、arXiv 编号和页码被当成年份等。

测试见 `tests/test_real_radar_paper.py`（真实论文，CC BY 4.0，见 `tests/fixtures/real/README.md`）
和 `tests/test_round4_rules.py`。在两版代码都运行过的 39 篇真实论文上，“确认问题”从 110 条降到 2 条（都属实）。

这一轮的经验是：**每改一处解析规则，都要在全部论文上重新运行，逐篇对比改动前后的结果**，
否则修好一篇、改坏另一篇很难发现。这一轮是手工做的，T18 把它做成工具。验收测试在 `tests/test_tasks_p4.py`。

**第四阶段的额外规则**（前面各阶段的规则继续有效）：

- 仍然不要修改 `paper_audit/parser/`。
- `tests/test_real_papers.py`、`tests/test_real_radar_paper.py`、`tests/test_round4_rules.py` 必须一直通过。
- 快照、对比报告和论文 PDF 一样不提交（放在 `corpus/` 下已排除的目录中）。

| 任务 | 内容 | 难度 | 依赖 |
|---|---|---|---|
| T18 | 回归对比工具：对一批论文生成结果快照，比较两次快照 | 易 | T14 |
| T19 | 评测报告中增加“表格未解析出内容”“处理耗时过长”两种异常提示 | 易 | T14 |

### T18 回归对比工具

**背景**：改动解析规则后，要知道它影响了哪些论文、增加或消除了哪些发现项。

**要改的文件**：新建 `paper_audit/regress.py`；`.gitignore` 加入 `corpus/snapshots/`

**实现要点**：

1. `snapshot(paths: list[Path], cache_dir: Path | None = None) -> dict`：每篇论文一项，键为文件名，值为
   `{"seconds", "references": [编号…], "figures": [编号…], "tables": [[编号, 行数]…], "citations": 引用处数,
   "findings": [排序后的 "状态|原因代码|标题"…]}`。`findings` 不含 `not_assessable`。处理失败的论文值为
   `{"error": "<异常类型>: <信息>"}`，不影响其他论文。离线运行（`Services(pdf_path=…)`，不访问网络）；
   `cache_dir` 不为 None 时用 T17 的 `parse_cached`。
2. `compare(old: dict, new: dict) -> list[dict]`：只列有变化的论文，按文件名排序。每项
   `{"file", "added": [新快照才有的发现项], "removed": [旧快照才有的], "changes": {字段: [旧, 新]}}`；
   `changes` 中参考文献只比条数（`"references": [2, 3]`），`figures`、`tables`、`citations` 不同时列出原值；
   耗时变化不算变化。只在一边出现的论文：`{"file", "only_in": "old"}` 或 `"new"`。
3. `write_diff(old, new, path)`：Markdown，开头一个汇总表 `| 结论类型 | 之前 | 之后 |`，每行一种状态
   （confirmed、suspected、to_verify、advisory），最后一行 `| 总耗时（秒） | 9.0 | 2.0 |`（一位小数）；
   然后每篇有变化的论文一节 `## 文件名`，新增的发现项以 `+ ` 开头，消除的以 `- ` 开头，`changes` 也写出来。
4. 命令行：`python -m paper_audit.regress snapshot corpus/pdfs --out corpus/snapshots/<日期>.json [--cache 目录]`
   （参数可以是目录或多个文件）、`python -m paper_audit.regress compare 旧.json 新.json --out corpus/diff.md`。
5. README 中加一段“改解析器之前和之后各生成一次快照，再比较”。

**验收**：删除 T18 的三个 `@TODO_T18`，`pytest` 全部通过。

**提示词**：

```
请完成 TRAE_GUIDE.md 第 4.4 节的任务 T18（回归对比工具）。
1. 先读 TRAE_GUIDE.md 第 4.4 节开头的说明和额外规则、任务卡 T18，再读 paper_audit/evaluate.py、paper_audit/cache.py 和 tests/test_tasks_p4.py 中 T18 的测试。
2. 新建 paper_audit/regress.py，按任务卡实现 snapshot、compare、write_diff 和命令行；.gitignore 加入 corpus/snapshots/。
3. 删除 tests/test_tasks_p4.py 中 T18 测试上方的 @TODO_T18，不要修改测试内容，不要修改 paper_audit/parser/。运行 pytest 直到全部通过。
4. 在 README 中加一段用法说明，在 TRAE_GUIDE.md 第 6 节把 T18 标为 ✅。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

### T19 评测报告中的表格与耗时异常

**背景**：这一轮的两个大问题——表格没识别出来（表格内容被当成正文，派生出数值比对误报）、
个别论文解析要 100 秒——在批量评测报告里都没有提示。

**要改的文件**：`paper_audit/evaluate.py`

**实现要点**：

1. `_anomalies(row, findings, doc, slow: float = 30.0)` 增加两种提示（加在列表最前面或最后面都可以）：
   - 有表注、但没解析出任何行的表格：`表 1、表 3 未解析出内容`（编号用“、”连接，每个前面写“表 ”）；
   - `row["seconds"]` 超过 `slow`：`处理耗时 96 秒（超过 30 秒）`（秒数四舍五入为整数）。
2. `_evaluate_one` 中要先算出耗时再调用 `_anomalies`；命令行增加 `--slow 秒数`（默认 30）。

**验收**：删除 T19 的两个 `@TODO_T19`，`pytest` 全部通过。

**提示词**：

```
请完成 TRAE_GUIDE.md 第 4.4 节的任务 T19（评测报告中的表格与耗时异常）。
1. 先读 TRAE_GUIDE.md 第 4.4 节和任务卡 T19，再读 paper_audit/evaluate.py 和 tests/test_tasks_p4.py 中 T19 的测试。
2. 按任务卡修改 paper_audit/evaluate.py 的 _anomalies 和 _evaluate_one，命令行增加 --slow。
3. 删除 tests/test_tasks_p4.py 中 T19 测试上方的 @TODO_T19，不要修改测试内容，不要修改 paper_audit/parser/。运行 pytest 直到全部通过。
4. 在 TRAE_GUIDE.md 第 6 节把 T19 标为 ✅。
完成后简要告诉我改了哪些文件和 pytest 结果。
```

### 交付（人来做，T18–T19 完成后）

第 4.3 节的“交付”仍然是最重要的一步，这一轮加上回归对比：

1. 中文论文多找开放获取（CC BY 等许可）的期刊，例如《雷达学报》；**每条链接都在浏览器中确认能下载 PDF**，
   写进 `corpus/sources.csv`。至少 30 篇中文期刊论文、几篇已公开的学位论文、20 篇以上英文论文。
2. 下载、评测（同第 4.3 节）；评测时加 `--slow 30`。
3. 生成一次快照：`python -m paper_audit.regress snapshot corpus/pdfs --out corpus/snapshots/基线.json --cache corpus/cache`。
4. 标注 10–20 篇、统计准确率（同第 4.3 节）。
5. 发回：`summary.csv`、`anomalies.md`、`benchmark.md`、标注文件、基线快照，以及误报最多的几篇（只限已公开的）PDF。
   之后每一轮修改解析器，都会在这批论文上生成新快照并与基线比较。

---

## 5. 后续可选任务（没有验收测试，按需要做）

完成这些任务时同样遵守第 2 节规则，并**自己补测试**（至少一个“该报的报了”、一个“不该报的没报”）。

| 任务 | 内容 | 要点 | 参考实现（完整版） |
|---|---|---|---|
| 可选 A | 扫描版 PDF | 扫描页用 PyMuPDF 的 OCR（需要安装 tesseract 和中文语言包）；OCR 文字没有字号、粗体信息，解析效果会差一些 | `parsing/pdf_native.py` 中的 `_try_ocr` |
| 可选 B | 大模型辅助判断 | 用 OpenAI 兼容接口（如 vLLM 部署的 Qwen）辅助配对、裁决候选文献。大模型只能把“疑似”升级为“确认”或否决，不能单独产生“确认”；计算一律由程序完成 | `llm/` 目录 |
| 可选 C | 网页改进 | 人工复核（属实 / 误报 / 待讨论 + 理由）、导出 HTML 报告、审查进度显示 | `frontend/`、`report/` |
| 可选 D | 部署 | Dockerfile、docker-compose（镜像中装好 LibreOffice 和中文字体） | `deploy/` |

（Word 文档支持已改为第二阶段任务 T13。）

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
| T8 实验结果前后一致性 | ✅ | 2026-12-03 | |
| 解析器重写、中文参考文献核验、结果一致性中文语序、按章编号 | ✅ | 2026-12-03 | 第二阶段的基础，测试见 tests/test_zh.py |
| T9 中文图表编号提及 | ✅ | 2026-12-04 | |
| T10 中文数值写法 | ✅ | 2026-12-04 | |
| T11 “最优”类表述 | ✅ | 2026-12-04 | |
| T12 Crossref 并发与重试 | ✅ | 2026-12-04 | |
| T13 上传 Word 文档 | ✅ | 2026-12-04 | |
| T14 批量评测脚本 | ✅ | 2026-12-04 | 完成后在真实论文上运行，报告发回 |
| 真实论文测试与修复（作者简介、图内文字、参考文献切分、著者-出版年制、指标方向等） | ✅ | 2026-12-04 | 测试见 tests/test_real_papers.py |
| T15 公开论文语料下载 | ✅ | 2026-12-04 | |
| T16 人工标注与准确率统计 | ✅ | 2026-12-04 | |
| T17 解析结果缓存 | ✅ | 2026-12-04 | |
| 第四轮真实论文修复（雷达学报 [22]–[28] 丢失、解析 100 秒、表格漏识别、双行页眉、脚注引用、附录图表等） | ✅ | 2026-12-04 | 测试见 tests/test_real_radar_paper.py、tests/test_round4_rules.py |
| T18 回归对比工具 | ✅ | 2026-12-06 | |
| T19 评测报告中的表格与耗时异常 | ✅ | 2026-12-06 | |
| 多源文献核验（DataCite、arXiv 编号、OpenAlex/S2/DBLP 可选） | ✅ | 2026-12-08 | 新增 paper_audit/sources/；测试见 tests/test_sources.py |
| Web 工作台增强（后台任务、SSE 进度、参考文献总览、人工复核、HTML 报告） | ✅ | 2026-12-08 | 新增 jobs.py、storage.py、report.py；测试见 tests/test_workbench.py |
| YAML 配置、可选 LLM、图像识别字段映射、GROBID/MinerU 后处理 | ✅ | 2026-12-08 | 新增 config/、llm.py、enrich.py；不改 parser/；测试见 tests/test_phase3.py |
| React 工作台（上传、进度、发现项、原文高亮、参考文献、人工复核、报告） | ✅ | 2026-12-08 | frontend/，构建后挂载 /workbench/ |
| CI、Docker、pyproject、API 文档、评测适配 | ✅ | 2026-12-08 | .github/workflows/ci.yml、Dockerfile、pyproject.toml、docs/api.md |
| 解析质量契约（parse_status/confidence，低置信不出确认问题） | ✅ | 2026-12-08 | 新增 quality.py；测试见 tests/test_quality.py |
| React 工作台多文件批量导入与“新建审查”入口 | ✅ | 2026-12-08 | 首页多选上传，结果页固定入口；批量任务在后台独立审查 |
| G1/G2 文献 DOI 异常与作者人数比对 | ✅ | 2026-12-08 | DOI 张冠李戴/无法解析、作者缺人；测试见 tests/test_g1_g2_doi_authors.py |
| 扫描页条件触发 OCR（可选 A，PARSER_VERSION 16） | ✅ | 2026-12-08 | 原生文字 <200 且图片覆盖 >50% 才调用 Tesseract；OCR 页仍按扫描件降级；测试见 tests/test_ocr.py |
| 核验增强：撤稿提示、外部接口 SQLite 缓存、指标词表与取值越界 | ✅ | 2026-12-08 | 新增 config/metrics.yaml、checks/_vocab.py、sources Cache；测试见 tests/test_retraction.py、tests/test_metrics_vocab.py |
| 工作台：连续 PDF 阅读器、图片墙、报告 PDF 导出 | ✅ | 2026-12-08 | 引入 pdfjs-dist；新增 /file、/figures/{i}.png；PDF 报告为可选 weasyprint |
| 论文去重、复用解析与按核查项重跑 | ✅ | 2026-12-09 | 新增 /api/papers；paperdoc 按解析器版本缓存；结果页可勾选核查项重跑；测试见 tests/test_papers.py |
| 大模型复核离线评测 | ✅ | 2026-12-09 | 新增 paper_audit/llm_review.py；只读已有结果，模型只判断“是否可能误报”，输出降级建议与标注冲突；测试见 tests/test_llm_review.py |
| 在线可选复核（PA_LLM_REVIEW） | ✅ | 2026-12-09 | 确认+可能误报才降为疑似；疑似只加备注；不删除、不升级；默认关闭；实测 14 条已知误报全部降级、0 条真确认问题被降级 |
| 第五轮真实论文评测（18 篇）与核查规则误报修复 | ✅ | 2026-12-06 | 测试见 tests/test_round5_rules.py；解析器待修问题见 docs/bug-round5-corpus.md |
| 第五轮解析器改进（A1–A5、原文证据复核、审稿版行号等，PARSER_VERSION 5） | ✅ | 2026-12-06 | 分支 round5-parser；说明与评测结果见 docs/parser-round5-report.md；测试见 tests/test_round5_parser.py |
| 第五轮后续修复（空表补全、竖线图注、参考文献作者、附录提示，PARSER_VERSION 15） | ✅ | 2026-12-07 | 29 篇：确认 24→1、提示 67→35；新论文 12 篇复评；测试 254 条 |
| 无法自动核验文献的补查与人工闭环 | ✅ | 2026-12-11 | 可选豆瓣读书图书源（`PA_EXTRA_SOURCES=douban`，只确认书目存在）；古籍按《》主书名检索；查询失败补人工链接；新增 `exists/missing` 人工结论、总览状态和报告统计；测试见 tests/test_sources.py、tests/test_workbench.py |
| 中文 DOI 落地页元数据核验 | ✅ | 2026-12-16 | Crossref/DataCite 查不到的中文期刊 DOI 改为从落地页取元数据（Highwire `citation_*` 标签、chndoi 多重解析页）；新增 `paper_audit/sources/landing.py`；测试见 tests/test_doi_landing.py |
| 疑似编造参考文献风险分层与解析器零宽字符/DOI 空格修复（PARSER_VERSION 19） | ✅ | 2026-12-16 | 待核实 finding 增加 `details.fabrication_risk`（high/medium/low）与工作台提示，不改“待核实”结论；修复零宽字符隐藏 DOI、“pnas .1420441111”等断行 DOI、副标题/收录年份差 2 年的 DOI 误报；评测见 docs/hallucination-benchmark.md，测试见 tests/test_hallucination_triage.py |
| Crossref 限流/缓存与 PNAS 参考文献解析（PARSER_VERSION 20） | ✅ | 2026-12-16 | 429 重试 4 次 + Retry-After/共享冷却；Crossref DOI/题名查询写 SQLite 缓存；题名检索 rows 5→10 避开 Commentary/Faculty Opinions 占位；支持 PNAS“作者. 题名. 期刊缩写 卷, 页码 (年份)”解析；评测集扩到 28 条（三篇撤稿论文），PNAS 12 条 high、2 条真实已核实；测试见 tests/test_crossref_resilience.py、tests/test_hallucination_triage.py |
| 真实撤稿论文驱动的结果一致性改进与 PyMuPDF 并发解析锁（PARSER_VERSION 21） | ✅ | 2026-12-16 | Cureus 撤稿论文（10.7759/cureus.r215）摘要 58.6%/63.8%/1.7%/1.9% 与 Table 6 的 47 (27.98%)/60 (35.71%)/3 (1.06%)/5 (1.76%) 不一致，现可报出 4 处；修复 PLOS mlearning Table 4 被分组标签行切块导致的漏解析；`result_consistency` 支持列名别名、百分比单元格、带符号回归系数、重复行标签歧义，排除相对提升与诊断特异度误报；修复并发解析导致 PyMuPDF 表格/句子的结果漂移（解析、页面截图、AI 取图共用进程内锁）；测试见 tests/test_round6_result_consistency.py |
| 第七轮跨学科扩面语料误报修复（PARSER_VERSION 24） | ✅ | 2026-12-17 | 新增 9 篇 arXiv、11 篇 PLOS ONE、1 篇自动化学报和 8 篇中文跨学科论文离线评测（不调用 LLM/外部 API）：修复 PLOS“N \| References / 参考文献:”标题、PLOS“S1 Fig/S1 Table”补充材料图注与“Table 3 (S1 Table)”别名、图注跨块/跨页续行与分组子图“(G, H)”；修复带定位说明的引用“[22, Section 5.1]”、数学公式行误判脚注/散文块、混合双栏页面阅读顺序、首页编者按引用未计入；`numeric_accuracy` 支持千分位计数、修正“rate of N (x%)”把分子当分母及“Semantic-Map-to-Image”误命中指标 mAP；`result_consistency` 排除统计检验量及百分比与人数整数对比，并按性别/组别列匹配分组续行；29 篇新语料确认/疑似 0（提示仅剩真实未引用/补充材料 S9 等）；原有 35 篇语料回归后仅剩已核对真实问题与历史提示，无新增误报；测试见 tests/test_round7_corpus.py（394 passed） |
| 第八轮结果一致性扩面与撤稿论文误报修复（PARSER_VERSION 24） | ✅ | 2026-12-17 | 新增 15 篇公开 PLOS/BMC 与撤稿论文离线评测（不调用 LLM/外部 API）：`result_consistency` 支持系数列 β ↔ “Adjusted Coefficient (SE)” 的 “1.39(0.18)”、描述性表 “177 (75.6%) were male” ↔ “Frequency (%)” 的 “177 (75.6)” 及 Male/Female 复数匹配；在 10 篇 PLOS 撤稿论文上发现并修复 4 类误报——“57.2% of the total effect” 把 Total effect 当方法行、范围/极值句隐式套到国家样本占比表、“less than 10%”阈值句被 No 行匹配、解析合并脚注里的 Controlled 套到前一句数值，并补充句内 Fig 引用跳过与句界切分；复测全部公开语料仅剩 Cureus 撤稿论文 4 处真实不一致与既有 fixture 变异，其他论文无新增误报；测试见 tests/test_round8_result_consistency.py（403 passed） |
| 第九轮关闭大模型复核误报修复（PARSER_VERSION 29） | ✅ | 2026-12-17 | 修复 ACL/IEEE/APA/GB-T 参考文献解析（年份独立段、引号内嵌引号、成对与全名作者、复姓/姓氏前缀/变音符、卷期页码、机构与学位论文类型、中文 DOI 空格、CoRR/abs 的 arXiv 编号）；引用信息比对支持多日期年份、会议/期刊缩写与预印本出处、主标题/副标题、合作组与机构作者、页码范围与文章号；arXiv API 限流时抓摘要页兜底；20 篇桌面样本（关闭 LLM/云 API）发现项 860→512，引用信息不一致 203→36，解析不完整 138→0，a2ef 审查页对应论文 53→22（剩余主要是中文/学位论文/图书“无法自动核验”及 Crossref 未收录的待核实）；新增回归测试 tests/test_round9_reference_false_positives.py（424 passed） |
| 第十轮中文文献人工检索入口修复 | ✅ | 2026-12-17 | 修复中文 APA 参考文献“标题.期刊名”无空格时期刊名粘进检索词导致知网/万方/网页搜不到的问题（清理点号后的粘连期刊名，心理学样本 7 条受影响）；人工核验链接改为万方优先、增加必应精确题名网页搜索（实测可命中样本文献），知网链接提示可能需安全验证；新增 tests/test_round10_reference_search_links.py（428 passed） |
| 第十一轮中文文献维普检索网页自动补查 | ✅ | 2026-12-17 | 新增 `PA_EXTRA_SOURCES=web_search` 的维普检索页兜底（`CqvipWeb`），解析 `window.__NUXT__` 的 Nuxt 文献记录，按题名相似度+数字一致性+作者/期刊+年份核对文献存在；题名允许“近10年/近10年来”轻微差异，改年份或相近标题不误判，仅确认存在不参与卷期页码比对；修复中文“标题.期刊名”无空格切分和题名内中文引号被误当 IEEE 引号题名的问题（PARSER_VERSION 32）；对覆盖不到的非期刊文献按学位论文/图书/会议/新闻分流提示（`details.reference_kind`）；心理学样本 112 条中文文献已自动核实 95 条，210 条结果：已核实 186、无法自动核验 20（9 条维普未命中期刊 + 11 条学位论文/图书/会议/新闻）、待核实 4；新增 tests/test_round11_web_search.py（全量 435 passed） |
| 第十二轮 Web 工作台交互增强（清除历史、实时进度与实际动作、追加文件） | ✅ | 2026-12-17 | 新增 `DELETE /api/reviews` 清除历史（进行中任务保留）；`ReviewResult` 与摘要增加 `progress/progress_message/stage/completed_checks/total_checks`；解析器只增加可选进度回调，按实际步骤报告 PyMuPDF 读取、OCR 调用（仅扫描页真正调用时）、表格/参考文献/图表提取等动作；核查逐项报告完成数与百分比，配置 LLM 复核时报告“大模型复核中”；前端支持清空历史、拖拽/选择追加文件不覆盖、审查页与历史列表显示 0–100% 进度和当前动作；新增 tests/test_round12_progress.py（全量 438 passed） |
| 第 20–21 轮评测与修复（article_status 撤稿补源 Europe PMC、前端撤稿提示、编号覆盖率降级、占比容错、60 篇人工金标、作者解析收敛，PARSER_VERSION 69） | ✅ | 2026-12-21 | 全量 pytest 541 passed；离线 7 集合 1000 篇 errors=0；在线 citation 100 篇 suspected 118/advisory 224，reference 100 篇 verified 5365，article_status 100/100 命中；金标 scope 23 篇 flagged 15；报告见 docs/round20-evaluation-report.md、docs/round21-evaluation-report.md，测试见 tests/test_round21_fixes.py |
| 第 22 轮评测与修复（100 篇金标口径复核、article_status 证据分级与 OCR 豁免、ESI 补充材料图号、Vancouver 作者/页码，PARSER_VERSION 70） | ✅ | 2026-12-21 | 全量 pytest 546 passed；离线 7 集合 1000 篇 errors=0（墙钟 1776.0s）；在线 citation 100 篇 suspected 114/advisory 224，reference 100 篇 verified 5366，article_status 100/100 命中（99 confirmed+1 suspected）；100 篇金标 scope 适用 29 篇、适用内 flagged 29/29、confirmed 22/29；报告见 docs/round22-evaluation-report.md，测试见 tests/test_round22_fixes.py |
| 第 23 轮评测与修复（1000 篇泛化 + 五类各 200 篇针对性评测、引文区间方括号过滤、表格合计重写、正文-表格模型名过滤，PARSER_VERSION 71） | ✅ | 2026-12-22 | 全量 pytest 546 passed；泛化集离线 confirmed 121→20、confirmed+suspected 358→273；针对性集数据质量与在线抽样限制见 docs/round23-evaluation-report.md |
| 在 50–100 篇真实论文上评测并标注（人来做） | ⬜ | | 见第 4.3、4.4 节“交付” |

---

## 7. 常见问题

**Trae 说测试写错了，要改测试。**
先对照 `tests/fixtures/EXPECTED.md` 看样例论文里到底是什么。绝大多数情况是实现没按任务卡的输出约定写（例如标题格式、`reason_code` 拼写不一致）。确实是测试的问题时，由人来改，并在提交说明中写清楚原因。

**误报测试 `test_no_false_positives_on_clean_paper` 失败了。**
看失败信息中列出的发现项，说明新规则在正确的写法上也报了问题。把输出贴给 Trae，要求“收紧规则，不要修改测试”。

**解析结果不对（句子切错、区域标错）。**
运行 `python -m paper_audit.parser 论文.pdf` 看每一行的区域和句子。解析器的改动会影响所有核查项，第二阶段起不交给 Trae 修改：把论文（只限已公开的）和这份输出一起交给负责解析器的人。

**真实论文上效果和样例不一样。**
样例论文只覆盖了最典型的写法。遇到漏报或误报的真实论文时：把相关的那句话做成一个小测试（构造 `PaperDoc` 或在样例 `.tex` 中加入后重新编译），先让测试失败，再让 Trae 修改规则让它通过。

**想新增一条判定依据（任务卡以外的）。**
在 `paper_audit/checks/` 新建一个文件，照着 `numbering.py` 的结构写一个类，加上 `@register`；或者在已有核查项中加一个 `_detect_xxx` 方法并加入 `SENTENCE_DETECTORS`。同时在 `tests/` 中加测试。给 Trae 的提示词可以参照任务卡的格式写：背景（哪句话错在哪）、要改的文件、实现要点、输出约定、验收方式。

**哪些排版目前处理不好？**
三栏的杂志排版（同一高度三栏的文字会被并成一行）、单元格内容折行很多的复杂表格（能找到表格区域，但单元格切分不准）、
上标数字形式的引用（¹²³，目前只识别方括号引用）。遇到这类论文时，报告中的“提示”可能偏多；“确认问题”和“疑似问题”
的规则都有“对象没解析出来就跳过”的保护。这些属于解析器问题，不交给 Trae，把论文和 `python -m paper_audit.parser` 的输出发回即可。
