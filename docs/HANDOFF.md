# 项目交接文档（HANDOFF）

> 读者：接手本项目的 AI 编程助手（豆包工作版）以及项目负责人
> 更新时间：2026-12-16
> 当前基线：`fix/round11-cqvip-web-search` 分支（PR #44，含第 11–23 轮），最新提交 `80efc67 第23轮评测修复`；该分支尚未合并进 `main`
> 测试基线：`python -m pytest -q` → **560 passed**（全离线、模拟外部接口）
> 仓库：`https://github.com/Ghhhh92/paper-audit-dev.git`（本地目录：`d:\program111\论文审查`）

---

## 0. 先看这里：一分钟接手路线

1. **先读三份规则文件**（按顺序）：
   - `TRAE_GUIDE.md` 第 1–3 节（项目结构、开发规则、结论类型）
   - `.trae/rules/project_rules.md`（硬规则，优先级最高）
   - `CLAUDE.md`、`AGENTS.md`（简短补充）
2. **确认工作区不是真的脏**：本项目在 Windows 上开了 `core.autocrlf=true`，`git status` 经常显示几十个 `M` 文件，其实只是换行符差异。用
   `git diff --ignore-cr-at-eol --stat` 确认内容无差异；**不要把这些 CRLF 噪声提交进仓库**。
3. **跑测试确认基线**：
   ```powershell
   python -m pytest -q
   # 期望：560 passed
   ```
4. **启动服务**（如 8000 端口没有监听）：
   ```powershell
   python -m paper_audit --host 127.0.0.1 --port 8000
   ```
   - 经典页：`http://127.0.0.1:8000/`
   - React 工作台：`http://127.0.0.1:8000/workbench/`
   - 工作台构建产物 `frontend/dist` **被 `.gitignore` 忽略**；新机器必须先构建：
     ```powershell
     cd frontend
     npm.cmd run build   # tsc --noEmit && vite build
     cd ..
     ```
5. **打开最新真实论文审查结果**（本机 `data/` 里有）：
   `http://127.0.0.1:8000/workbench/#/review/63fd88222342`
   （第 13 篇论文《13_历史学_湘中驿道.pdf》，paper_id `da3b56bff2aeec95`，仅重跑了 `reference_existence` 核查项）
6. **开始新任务**：从 `main` 建分支 → 改代码/补测试 → `pytest` 全通过 → 前端改了要重新 `npm.cmd run build` → commit → push → `gh pr create` → `gh pr checks` → `gh pr merge --squash --delete-branch` → `git checkout main; git pull --ff-only`。**不要直接向 `main` 推送。**
7. 有任何规则疑问，先看本文件第 8、9 节和 `TRAE_GUIDE.md` 第 7 节“常见问题”。

---

## 1. 项目是什么

**学术论文可信性审查系统（最小可运行版 / demo）**：上传 PDF 或 Word（`.docx`/`.doc`）论文，系统解析全文、逐项核查，在原文页面上高亮每个问题的位置，并给出 HTML/JSON/PDF 报告。

用户完整流程：

1. 首页上传论文（可多选批量提交；按文件内容 sha256 去重，复用已解析结果）。
2. 后端后台任务解析 PDF/Word，并发运行 6 个核查项，通过 SSE 推送进度。
3. React 工作台查看发现项列表（按结论类型、核查项筛选）、原文 PDF 高亮、图表图片墙、参考文献总览。
4. 对任意发现项可以添加“人工复核”记录（追加式、带版本号乐观锁）。
5. 导出 HTML 报告 / JSON / PDF（PDF 需要可选依赖 `weasyprint`，浏览器打印 HTML 也可）。

核心设计原则（贯穿整个项目）：

- **宁可漏报，不可误报**：拿不准就降一级结论；解析不出某类对象时跳过该类检查。
- **不把“查不到”说成“不存在”**：外部数据库没查到只标“待核实”，并附人工核验链接，文案明确写“不等于文献不存在”。
- **所有“确认问题/疑似问题”必须有 `location` 且 `bboxes` 非空**，前端才能高亮。
- **数值计算一律用 `Decimal`**，按原文小数位比较（`within_rounding`），不用 `float`。
- **外部请求只走 `ctx.services.http`**（测试会替换为 `MockTransport`），离线时为 `None`，核查项返回“无法评估”。
- **不为单篇论文写特判**，规则要通用；真实论文问题固化为回归测试。

---

## 2. 技术栈与运行方式

### 后端（Python 3.10+，本机 `D:\python`）

- `fastapi` + `uvicorn`：Web 接口与静态页挂载
- `pymupdf`（`fitz`）≥ 2.1：PDF 解析、页面渲染、表格检测
- `httpx`：访问 Crossref / DataCite / doi.org / 其它文献源 / LLM / 图像识别接口
- `pydantic`：数据模型
- `pyyaml`：`config/*.yaml` 配置
- 标准库：`sqlite3`（文献源响应缓存）、`json`、`re`、`difflib`、`concurrent.futures` 等
- 可选：`weasyprint`（PDF 报告）；Tesseract + `chi_sim`/`eng`（扫描页 OCR，默认开启但仅条件触发）；LibreOffice（Word 转 PDF）；GROBID / MinerU / 大模型 / AI 图像识别接口（均由环境变量配置，未配置时对应功能“无法评估”或跳过）

依赖见 `requirements.txt`（注意其中 `opentelemetry-api<1.46` 的固定版本原因注释）。没有新增依赖。

### 前端（`frontend/`）

- React 19 + TypeScript ~5.9 + Vite 7
- `pdfjs-dist`：连续 PDF 阅读器 + 发现项高亮叠层
- 构建：`cd frontend; npm.cmd run build`（Windows PowerShell 下用 `npm.cmd`）
- 构建输出 `frontend/dist/` 被 gitignore；`paper_audit/api.py` 启动时若目录存在，就把它挂到 `/workbench`（见 `api.py` 末尾 `WORKBENCH_DIST`）。
- 另有一套**经典单页** `paper_audit/static/index.html` 挂在 `/`，功能较少但同步保留（改动人工复核按钮/状态时要两边同步改，之前 PR #35 已这样做）。

### 数据目录与持久化（均在 `.gitignore` 中，不提交）

```
data/
  papers/<paper_id>/            # 按文件 sha256 去重后的论文实体
    paper.pdf
    paperdoc.json               # 解析缓存（带解析器版本，版本变化自动失效）
    meta.json                   # filename 等
  reviews/<review_id>/          # 每次审查一份（review_id 为 12 位小写十六进制）
    paper.pdf
    result.json                 # 完整审查结果（含 findings、verdicts、verdict_revision、environment）
    summary.json                # 首页历史列表用的轻量摘要
    paperdoc.json               # 解析结果
    pages/<page>.png            # 按需生成的页面图（PAGE_ZOOM=2）
    figures/<i>.png             # 按图注位置裁剪的图
  uploads/                      # 临时上传
  sources.sqlite                # 外部文献接口持久缓存（默认 30 天，PA_SOURCE_CACHE=0 可关）
  llm_review_cache.json         # 大模型复核缓存
```

### 本地 `.env`（**绝不提交、绝不输出密钥**）

本机 `.env` 当前配置（密钥已隐去）：

```
PA_LLM_BASE_URL=https://api.deepseek.com
PA_LLM_MODEL=deepseek-flash
PA_LLM_API_KEY=<已配置，不要打印或提交>
PA_LLM_REVIEW=1
PA_EXTRA_SOURCES=douban
```

含义：
- `PA_LLM_REVIEW=1`：在线大模型复核开启（只把“确认问题 + 模型判可能误报”降为疑似，疑似只加备注，不删除、不升级、模型不可用保持规则结论）。
- `PA_EXTRA_SOURCES=douban`：启用豆瓣读书可选图书源（上一任新增，见第 6 节）。换机器部署时按需重新写 `.env` 或设置同名环境变量。

其它常见环境变量见 `paper_audit/config.py` 顶部注释和 `README.md`“配置”一节（`PA_OFFLINE`、`PA_CROSSREF_MAILTO`、`PA_SERPAPI_KEY`、`PA_OPENALEX_API_KEY`、`PA_SEMANTIC_SCHOLAR_API_KEY`、`PA_FORENSICS_URL/TOKEN`、`PA_GROBID_URL`、`PA_MINERU_CMD`、`PA_OCR`、`PA_TESSDATA`、`PA_SOURCE_CACHE*`、`PA_CONFIG_DIR`）。

> 测试环境下 `tests/conftest.py` 用 `os.environ.setdefault` 把 `PA_LLM_*`、`PA_EXTRA_SOURCES`、`PA_SERPAPI_KEY` 清空，并设 `PA_SOURCE_CACHE=0`，保证单元测试完全离线、不读本机 `.env` 的真实配置（本机 `.env` 的豆瓣开关不会影响测试）。

---

## 3. 目录与代码地图

```
paper_audit/
  models.py              数据模型：PaperDoc、Line、Sentence、Reference、Citation、Figure/Table/Equation、
                         Location、Finding、Evidence、Status、Severity、VerdictDecision、Verdict、ReviewResult、CheckRun
                         （规则：只能加带默认值的新字段，不能删除或改名已有字段）
  review.py              default_services() / parse_document() / run_checks()
                         run_checks 里统一做：低置信度降级、扫描件降级、可选大模型复核、按结论排序
  quality.py             解析质量契约：assess_parse_quality()、downgrade_low_confidence()
                         低置信对象的“确认问题”降为“疑似”，统计写入 environment.parse_quality
  config.py              环境变量 + CHECK_CONFIG（合并 config/*.yaml）
  api.py                 FastAPI 路由、SSE、页面/图片/报告/人工复核接口；挂载 /workbench
  jobs.py                后台审查任务管理器 + SSE 事件缓冲
  storage.py             原子读写 JSON（临时文件 + os.replace + 线程锁，兼容 Windows 并发读写）
  report.py              HTML 报告渲染（自包含、转义）；render_pdf() 可选 weasyprint
  cli.py                 命令行审查入口
  convert.py             Word(.docx/.doc) → PDF（依赖 LibreOffice），供上传 Word 时用
  enrich.py              解析后增强：GROBID（参考文献字段）、MinerU（补表格单元格），不修改 parser 规则
  forensics.py           AI 图像识别客户端（接口地址/字段映射来自 config/forensics.yaml；未配置时 None）
  llm.py                 OpenAI 兼容大模型客户端；LlmClient.adjudicate_reference() 用于弱匹配候选裁决
  llm_review.py          大模型复核：离线批量评测 + 在线复核 + 缓存（不删除/不升级，只降级或备注）
  cache.py               解析结果缓存（按解析器版本失效）
  evaluate.py            批量评测（summary.csv / findings.csv / anomalies.md，默认离线，--online 才联网）
  regress.py             回归快照与快照对比（corpus/snapshots、diff*.md，均 gitignore）
  benchmark.py           人工标注模板与准确率统计
  corpus.py              公开论文语料下载（corpus/sources.csv，只下载公开论文）
  parse_bench.py         解析准确率基准
  parser/                PDF 解析（layout/regions/objects/table_structure/sentences/references/text/pipeline）
                         ⚠ 项目规则第 11 条：任务卡工作中不要修改 parser/；解析不对时运行
                           `python -m paper_audit.parser 论文.pdf` 并附输出说明问题。
                           历史上解析器改进走单独分支/PR（如 PR #30 table_structure），需配回归测试与快照对比。
  checks/                核查项（一个文件一项，@register 注册；下划线开头是共用工具）
    base.py              Check、CheckContext、Services、@register、finding()/not_assessable()/not_applicable()
    _numbers.py          to_decimal/decimals_of/within_rounding/fmt（Decimal 工具）
    _crossref.py         文献核验共用逻辑：resolve/resolve_all、打分、同题多版本保护、DOI 异常、豆瓣图书补查辅助
    evidence.py          原文证据复核（如“未被提及”找到反证时改判）与扫描件判断
    _vocab.py            指标词表/方向（配合 config/metrics.yaml）
    numbering.py         ✅ 文中编号对应（文献编号、图/表/公式编号、按章编号 2-1、中文复合词）
    numeric_accuracy.py  ✅ 数值计算准确性（占比、百分点/相对变化、合计、表格合计、中文数值写法）
    reference_existence.py ✅ 参考文献真实性（DOI/题名/多源核验、DOI 张冠李戴、撤稿提示、中文/图书覆盖不足说明）
    citation_metadata.py ✅ 引用信息准确性（题名、第一作者、作者人数、年份、来源、页码、DOI）
    ai_image.py          ✅ 图片是否疑似 AI 生成（接口未配置时“无法评估”）
    result_consistency.py ✅ 实验结果前后一致性（正文/摘要 vs 表格、中文语序、方法归属、“最优”表述）
  sources/               外部文献源适配（独立的 HTTP 包装、限速、SQLite 缓存）
    base.py              BibRecord、Cache、RateLimiter、HttpClient、DEFAULT_RATES、SourceError
    providers.py         DataCite、OpenAlex、SemanticScholar、SerpApiScholar、DoubanBooks、Arxiv、Dblp
    resolver.py          来源注册/调度：enabled_source_names()、search_extra()、search_books()、bib_to_crossref()
  static/index.html      经典网页（挂 /）；与 React 工作台功能同步的部分要两处都改
frontend/                React 工作台源码；npm run build 输出到 frontend/dist（gitignore）
config/
  checks.yaml            各核查项阈值/并发（合并进 config.CHECK_CONFIG）
  metrics.yaml           指标方向与取值范围
  forensics.yaml         AI 图像识别接口请求/响应字段映射
tests/                   560 个测试；见第 4.6 节
docs/                    设计/诊断文档（api.md、technical-proposal-v1.md、bug-*.md、parser-*.md 等）
corpus/                  语料清单示例、少量 labels（未跟踪）、PDF/报告/缓存均 gitignore
TRAE_GUIDE.md            开发说明书 + 任务卡 + 进度表（第 6 节）
.trae/rules/project_rules.md  项目硬规则
CLAUDE.md / AGENTS.md    给 AI 的简短说明
```

### 主要 HTTP 接口（`paper_audit/api.py`）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 经典网页 |
| GET | `/api/checks` | 已注册核查项列表 |
| POST | `/api/papers` | 上传/登记论文实体（去重） |
| POST | `/api/papers/{paper_id}/reviews` | 重新审查某论文；body `{"checks": [...]}` 可只跑部分核查项，异步任务，返回新 `review_id` |
| POST | `/api/reviews` | 同步上传并审查（旧前端/命令行用） |
| POST | `/api/reviews/async` | 异步上传并审查，返回 `review_id`，进度走 SSE |
| GET | `/api/reviews` | 审查历史列表（读 `summary.json`） |
| GET | `/api/reviews/{id}` | 审查结果（带 `counts`、`page_zoom`） |
| GET | `/api/reviews/{id}/events` | SSE 进度事件 |
| GET | `/api/reviews/{id}/doc` | 解析文档摘要（题名、参考文献、图表） |
| GET | `/api/reviews/{id}/references` | 参考文献总览（每行带 `status`、`findings`、`latest_verdict`） |
| GET | `/api/reviews/{id}/report?format=html\|json\|pdf` | 报告导出 |
| POST | `/api/reviews/{id}/findings/{finding_id}/verdicts` | 追加人工复核；body `decision`（confirmed/rejected/uncertain/exists/missing）+ `reason` + `reviewer` + `expected_revision`；版本冲突返回 409 |
| GET | `/api/reviews/{id}/file` | 原始 PDF（连续阅读器用） |
| GET | `/api/reviews/{id}/figures/{index}.png` | 裁剪后的图 |
| GET | `/api/reviews/{id}/pages/{page}.png` | 页面图片（PAGE_ZOOM=2） |
| GET | `/workbench/` | React 工作台（`frontend/dist` 存在时） |

---

## 4. 核心概念（接手前必读）

### 4.1 处理流程

```
上传 → parser 解析 PaperDoc（pages/lines/sections/sentences/figures/tables/equations/references/citations）
     → enrich（可选 GROBID/MinerU）
     → assess_parse_quality（给对象标 parse_status/confidence）
     → run_checks 依次运行 6 个核查项，每个返回 CheckOutcome(findings, summary)
     → downgrade_low_confidence：依赖低置信对象的“确认问题”降为“疑似”
     → 扫描件（OCR 页）所有“确认问题”降为“疑似”
     → 可选 LLM 复核（PA_LLM_REVIEW=1）
     → 写入 result.json + summary.json + paperdoc.json，SSE 通知前端
     → 工作台/报告展示；人工复核结果追加到 result.json 的 verdicts
```

### 4.2 结论体系

| 结论 | `Status` | 使用场景 |
|---|---|---|
| 确认问题 | `confirmed` | 证据完整、第三方看证据就能认同 |
| 疑似问题 | `suspected` | 依赖推断（分母猜的、对应关系不确定、图像识别分数等） |
| 待核实 | `to_verify` | 外部数据库查不到可靠记录，**不等于不存在** |
| 提示 | `advisory` | 不一定是错误，建议作者核对 |
| 无法评估 | `not_assessable` | 条件不满足（离线、接口未配置、解析不出、外部覆盖不到） |

严重程度 `Severity`：`major`（重要）/ `minor`（一般）/ `info`（信息）。

`Finding` 主要字段：`id`（如 `reference_existence-1`，自动编号）、`check_id`、`status`、`severity`、`reason_code`（稳定英文代码）、`title`、`message`、`location`（`page` 从 1 开始 + `bboxes` + `quote`）、`evidence`（`label`/`text`/`url`/`location`）、`computation`、`ref_label`（关联参考文献编号，供参考文献总览用）、`details`（结构化补充）。

### 4.3 人工复核闭环（PR #35 刚扩展过）

- 追加式保存在 `result.json` 的 `verdicts: []`，`verdict_revision` 做乐观锁；每次追加 `revision` 递增，不覆盖历史。
- `VerdictDecision` 取值：
  - `confirmed`：人工确认问题成立
  - `rejected`：人工判断为误报
  - `uncertain`：人工暂无法判断
  - `exists`：**人工核实存在**（本次新增，用于文献类无法核验/待核实项）
  - `missing`：**人工检索未找到**（本次新增；文案明确不等于证明不存在）
- **按钮显示规则**：
  - React `VerdictForm.tsx`：`finding.ref_label` 存在且 `finding.status` 为 `not_assessable` 或 `to_verify` → 显示 `exists / missing / uncertain`；其他情况仍显示 `confirmed / rejected / uncertain`。
  - 经典页 `static/index.html` 的 `verdictBox()` 用同样条件切换 `REFERENCE_DECISIONS` / `DECISION`。
- **不改变自动结论与计数**：`finding.status` 与 `counts` 保持自动核查结果；人工结论只用于：
  - `GET /api/reviews/{id}/references` 每行的 `status`：若该文献所有相关发现项的最新人工结论为 `exists`/`missing`，返回 `manual_exists` / `manual_missing`（原有 `confirmed/rejected/uncertain` 不覆盖总览状态，保持旧测试行为）；同时返回 `latest_verdict`。
  - 前端 `ReviewPage.tsx` 发现项列表里的“人工核实存在/人工检索未找到/…”徽标（`manual-badge`）；`ReferencesTable.tsx` 优先显示人工状态标签。
  - 报告 `report.py`：顶部在自动计数下方增加“人工已处理 N 项：核实存在 X 项，检索未找到 Y 项，其他结论 Z 项。人工结论单独追加保存，不改变上方自动核查计数。”；每条发现项下追加人工复核历史；`DECISION_LABELS` 含新标签。

### 4.4 七项核查项

| check_id | 名称 | 主要逻辑 |
|---|---|---|
| `article_status` | 论文自身状态 | 查正在审查的这篇论文本身是否被撤稿、撤回、发布关注声明或更正/勘误；在线查 Crossref（`updated-by`/`relation`/`retracted`）、Europe PMC、可选 OpenAlex；离线只认首页明示标记。外部 DOI+题名强匹配的结论不受扫描件 OCR 降级影响 |
| `reference_existence` | 参考文献真实性 | 有 DOI 先 Crossref → DataCite；再 doi.org 判断 DOI 是否登记；题名检索 Crossref 打分；不足则多源；参考文献自带 URL 时直接抓取原文页面/PDF 比对题名；中文/类型覆盖不足标 `not_assessable` + 说明 + 人工链接；DOI 指向别的文献（张冠李戴）独立判断；撤稿提示；新增可选豆瓣图书补查 |
| `citation_metadata` | 引用信息准确性 | 仅对 `verified` 且非歧义版本的记录逐字段比对题名/第一作者/作者人数/年份/来源/页码/DOI；`_metadata_available is False`（豆瓣/SerpAPI 网页记录）跳过比对且**不计入 compared** |
| `numbering` | 文中编号对应 | 引用编号 [n]、图/表/公式编号（含按章编号 `2-1`）、子图、中文复合词；某类对象一个都解析不出时跳过；图/表未提及只给低噪提示（PR #34） |
| `numeric_accuracy` | 数值计算准确性 | 占比、百分点/相对变化（识别混用）、各部分之和、表格合计、中文数值写法；全用 Decimal |
| `ai_image` | 图片是否疑似 AI 生成 | 调 `ctx.services.forensics`；未配置/无 PDF 返回无法评估；可疑则疑似问题 |
| `result_consistency` | 实验结果前后一致性 | 正文/摘要数值 vs 表格；“最优/均优于”类表述与表格矛盾；变异测试见 `tests/test_result_consistency_mutation.py` |

### 4.5 外部文献源

- 主流程：`paper_audit/checks/_crossref.py` 的 `resolve(http, ref, adjudicator)` / `resolve_all(...)`，结果在同一次审查内按 `(doi, 规范化题名|年份)` 缓存（弱引用挂在 http 客户端上）。
- 额外部署开关 `PA_EXTRA_SOURCES`（默认空，全部关闭）：`openalex`（需 `PA_OPENALEX_API_KEY`）、`semantic_scholar`、`arxiv`、`dblp`、`douban`（**只在图书专用路径生效**，不参与通用题名检索）。
- `PA_SERPAPI_KEY` 配置后额外启用 `google_scholar`（SerpAPI 代查 Google Scholar），对中文文献有效；结果 `metadata_available=False`，只证明存在。
- 所有外部请求都经过 `sources/base.py` 的 `HttpClient`（基于传入的 `httpx.Client`，不新建客户端）：统一 404 处理、按 host 限速 `DEFAULT_RATES`、429/5xx 重试、SQLite 持久缓存（默认 30 天，`PA_SOURCE_CACHE=0` 关闭）。
- 各来源失败只抛 `SourceError`，调度层捕获后跳过，不影响其他文献和其他来源；`resolve` 外层兜底 `except Exception` 记为 `status="error"`（对应用户看到“自动查询失败”）。
- 知网/万方/百度学术/Google Scholar 直连实测不可用（验证码、403/412、SPA、超时），因此只作为**人工链接**，没有做自动抓取。

### 4.6 测试体系（关键不变式）

- 共 560 个测试，全部离线；`tests/conftest.py` 统一清理环境变量并关闭缓存；外部接口用 `httpx.MockTransport` 模拟（`tests/fake_crossref.py`、各测试内 handler）。
- 必须一直通过的误报/回归测试（规则第 2 条）：
  - `tests/test_checks.py::test_no_false_positives_on_clean_paper`
  - `tests/test_zh.py::test_full_thesis_no_false_positives` 以及整个 `tests/test_zh.py`
  - `tests/test_real_papers.py`、`tests/test_real_radar_paper.py`、`tests/test_round4_rules.py`
- 其它重要测试文件：`test_parser.py`、`test_table_structure.py`、`test_parse_bench.py`、`test_quality.py`、`test_ocr.py`、`test_g1_g2_doi_authors.py`、`test_retraction.py`、`test_metrics_vocab.py`、`test_phase3.py`、`test_workbench.py`、`test_papers.py`、`test_api.py`、`test_sources.py`、`test_round5_parser.py`、`test_round5_rules.py`、`test_llm_review.py`、`test_result_consistency_mutation.py`、`test_tasks*.py`（任务卡验收）。
- 规则第 1 条：**不要修改测试来让它通过**；完成任务卡时只删除对应 `@TODO_Tn` 行。认为测试有误时，停下来说明理由。

---

## 5. 本机当前状态与数据（交接时）

- 工作目录：`d:\program111\论文审查`，Windows / PowerShell 5；当前分支 `fix/round11-cqvip-web-search` @ `80efc67`（PR #44，含第 11–23 轮，尚未合并进 `main`）。第 24 轮及其后的工作在这个分支之上继续，见第 6 节。
- `git status` 会看到大量 `M`（CRLF 换行差异，`git diff --ignore-cr-at-eol --numstat` 为 0 行）。**不是真实改动，不要提交。**
- 未跟踪文件（不在 git 中，交接时仍留在磁盘）：
  - `corpus/labels/`：7 个标注 JSON（en-attention / en-bert / en-ddpm / en-resnet / en-vit / zh-radar-jr21011 / zh-radar-jr22228）和一个 `.lnk`。规则 13 不提交下载 PDF/评测报告/缓存；标注是否提交请向项目负责人确认。
  - `docs/architecture-review.md`、`docs/bug-zh-radar-reference-order.md`、`docs/llm-integration-plan.md`：历史诊断/评估文档（未跟踪，先读再决定是否纳入仓库）。
  - `paper-audit-corpus-pdfs.zip`：语料压缩包，不要提交。
- 已删除的临时调查脚本：`tmp_baidu3.py`、`tmp_books.py`、`tmp_douban.py`、`tmp_douban2.py`、`tmp_sources_cn.py`、`tmp_unverified.py`（已清理）。
- 本地 `.env` 已加入 `PA_EXTRA_SOURCES=douban`（未提交，见第 2 节）。
- 真实论文数据（都在本机 `data/` 中，gitignore）：
  - paper_id `da3b56bff2aeec95` = `13_历史学_湘中驿道.pdf`（75 页，28 条参考文献，9 图，12 表）。
  - 最新审查 `63fd88222342`：只重跑了 `reference_existence`，结果：核验 28 条，已核实 5，待核实 2，无法自动核验 21（`cjk_not_supported` 21、`doi_not_found` 1、`not_found` 1；每条无法核验项 5 个检索链接）。
  - 旧完整审查 `026753fc11fc`；诊断文档 `docs/bug-paper13-false-positives.md`（记录修复前确认 1 / 疑似 5 / 提示 13 / 无法评估 27）。
  - 后端当前有进程监听 127.0.0.1:8000（交接时 pid 10360，不确定是否是旧代码，接手的第一个动作建议重启一次：停掉旧进程后重新运行 `python -m paper_audit --host 127.0.0.1 --port 8000`）。
- 远端还残留已合并分支的引用（`remotes/origin/feat/reference-verification-loop` 等）；可运行 `git fetch --prune` 清理，不影响代码。
- `.reference/paper-audit-full/`（gitignore）存在完整版参考实现，只借鉴思路，不要整文件复制（数据模型不同）。

---

## 6. 上一任 AI 做了哪些工作

### 6.0 第 11–24 轮（在 PR #44 与其后的 PR 中）

本节 6.1 描述的是第 11 轮的工作。其后的进展见下，评测报告在 `docs/` 下按轮次命名
（`round12` / `round13` / `round15` / `round16` / `round17` / `round18` … `round23`，第 14 轮没有单独的报告）：

| 轮次 | 主要内容 | 报告 |
|---|---|---|
| 12–15 | 补充材料编号、Vancouver 作者/页码解析、扫描件 OCR 降级豁免、`article_status` 证据分级 | round12–round15 报告 |
| 16–19 | 外部文献源扩展、结果一致性文本抽取重做、解析器边界修复 | round16–round19 报告 |
| 20–22 | 新增撤稿状态检查并接入 `article_status`、金标口径复核扩容到 100 篇 | round20–round22 报告 |
| 23 | 1000 篇泛化 + 五类各 200 篇针对性评测；泛化集 confirmed 从 121 降到 20（-83.5%） | `docs/round23-evaluation-report.md` |
| 24 | 参考文献直链核验、证据卡报告、发现项详情组件拆分 | PR #45 |

当前基线：`python -m pytest -q` → **560 passed**；前端 `npm.cmd run build` 通过。

### 6.1 第 11 轮：无法自动核验文献的补查与人工闭环（PR #35，`11fd81f`）

**背景问题**：第 13 篇历史学论文 28 条参考文献中 22 条是“无法自动核验”——古籍/方志解析字段错位（如 `[1]乾隆《长沙府志》卷22《驿传》. 吕肃高修, 张雄图纂, 1747.` 被解析成 `title="吕肃高修, 张雄图纂, 1747"`、`authors=["乾隆《长沙府志》卷22《驿传》"]`）、中文专著/学位论文 Crossref 不收录；知网/万方/百度学术/Google Scholar 直连不可用；原有“人工复核”只有确认/误报/暂无法判断，无法表达“人工已查到这篇文献”。

**做了三层处理（不把“查不到”当“不存在”）**：

1. **可选中文图书自动补查：豆瓣读书源**
   - `paper_audit/sources/providers.py` 新增 `DoubanBooks`：
     - 请求 `https://book.douban.com/subject_search?search_text=<题名 作者>`；从页面 `window.__DATA__ = {...}` 中用 `json.JSONDecoder().raw_decode()` 解析（后面还有其它脚本内容，不能 `json.loads`）。
     - 命中条目转 `BibRecord(source="douban_books", type="book", metadata_available=False)`；`abstract` 形如 `作者 / 出版社 / 年份 / 价格`，取第 1 段作者、第 2 段出版社、最后一个 4 位年份；详情页 URL 放入 `url`。
     - **关键降级**：页面没有 `__DATA__`、JSON 解析失败、或 `data["error_info"]` 非空（实测会出现“搜索访问太频繁。”，此时 `items` 是空数组）→ 抛 `SourceError`，调度层当作来源不可用跳过；**绝不把空结果当成“图书不存在”**。
   - `paper_audit/sources/resolver.py`：`SOURCE_ALIASES` 增加 `douban`/`douban_books` → `douban_books`；`enabled_source_names(*, include_books=False)` 默认不返回豆瓣，只有 `include_books=True` 才返回（防止豆瓣进入通用题名检索、被通用评分绕过同名保护）；新增 `search_books(client, ref, scorer, accept_score)` 仅当 `PA_EXTRA_SOURCES` 含 `douban` 时可用；`search_extra(..., names=None)` 支持显式指定来源列表（显式列表不自动追加 SerpAPI Google Scholar）。
   - `paper_audit/sources/base.py`：`DEFAULT_RATES["book.douban.com"] = 0.5`（保守限速）。
   - `paper_audit/checks/_crossref.py`：
     - `_is_chinese_book(ref)`：仅中文图书/方志走豆瓣。规则：`raw+title` 含中文；排除 `J/C/D/N/P/EB/DB/CP/R/S`；`M/G/Z` 纳入；无 `doc_type` 时要求 `raw` 有《》且（`ANCIENT_BOOK_RE` 命中或作者字段里出现《》（解析错位迹象））。`ANCIENT_BOOK_RE` 包含 `卷N`、乾隆/光绪/嘉靖/同治/万历/康熙/雍正/顺治/民国、刊本/刻本/抄本/钞本。
     - `_book_base_title(raw)`：取第一个《…》，按 `·`/`•`/`・` 切取主书名（《浏阳市志·交通运输》→`浏阳市志`）。
     - `_book_query_ref(ref)`：构造**只用于检索的视图**（`model_copy`，不修改解析器结果、不写回 paperdoc）：若主书名存在且不在已解析 title 中，则 title=主书名、authors=[]；否则保留原 ref。
     - `_is_ancient_book(ref)`：仅无 GB/T 类型且命中 `ANCIENT_BOOK_RE`（现代 `[M]` 书名含“民国”等词不能跳过作者/年份保护）。
     - `_score_book(ref, record)`：书名相似度 <0.9 → 低分；古籍要求**主书名完全一致**（相似度 ≥0.999 才给 1.0，否则低分，避免“长沙府志/长沙县志”混淆）；现代图书需作者姓氏或年份至少一项吻合（0.9+0.1×相似度），否则最高 0.75（低于 0.85 接收阈值，不自动确认）。
     - `_resolve()`：中文图书先用 `search_books`；达到 `ACCEPT_SCORE=0.85` 直接返回 `verified`（带 `candidates`）；若 `book_ref is not ref`（解析题名错位）且未命中，直接返回 `not_found`（带 `doi_record` 供 DOI 判断），不再拿错位题名去 Crossref 检索或让弱匹配裁决升级；否则继续原 Crossref 流程。
   - `paper_audit/checks/reference_existence.py`：
     - `_can_resolve(ref)`：置信度 <0.5 → False；有 DOI/arXiv → True；中文图书且有《》主书名 → True；否则要有题名。
     - `_title_usable(ref)`：有显式《…》时主书名≥2 字，否则标题≥4 字；不能纯 4 位年份；要有中文/字母。
     - `_uncovered_reason(ref)`：用 `_book_base_title(raw) or title` 判断是否中文（修复错位标题的归类）；中文 → `cjk_not_supported`；`UNCOVERED_TYPES`（M/D/R/S/P/N/G/Z/EB/DB/CP）→ `type_not_supported`。
     - `_manual_query(ref)`：优先取《》主书名（按 `·` 切主书名）；否则题名；否则原文去掉 `[n]` 前缀。
     - `_search_links(ref)`：知网、万方、Google Scholar、百度学术，**新增豆瓣读书**（`https://book.douban.com/subject_search?search_text=...`）。
     - `run()`：
       - `verified` 且记录来源 `douban_books` → 追加 **提示** 发现项 `reason_code="book_record_found"`，标题“参考文献 [n] 找到书目记录”，明确说明“仅说明该书可能存在；搜索页不能确认本条引用的具体版本、卷次、页码或观点，请结合版权页与原文核对”，`details={"existence_verified": True, "metadata_available": False}`；DOI/撤稿逻辑仍照常执行。
       - 无法核验分支：若 `result.candidates` 里有豆瓣记录但未达阈值，在原因说明后追加“豆瓣读书未返回同时满足书名与作者/年份条件的可靠匹配，这不代表文献不存在。”
       - `source_error` 分支：标题改为“自动查询失败”，文案改为“外部数据库暂时不可用或请求过于频繁，本次未能完成自动核验；这不代表文献不存在。请稍后重试，或用下方链接人工核对。（技术信息：…）”，并附 `_search_links(ref)`（之前只有一句 `HTTP 429` 没有入口）。
     - 顶部模块文档“已实现”列表加入 `book_record_found`，并说明豆瓣限制。
   - `paper_audit/checks/citation_metadata.py`：`result.record.get("_metadata_available") is False` 时直接 `continue`，不增加 `compared` 计数（豆瓣/网页记录只证明存在，不计入“已比对字段”数量）。
2. **人工核实闭环（前后端 + 报告）**
   - `paper_audit/models.py`：`VerdictDecision` 新增 `EXISTS = "exists"`、`MISSING = "missing"`（带中文注释）。
   - `paper_audit/api.py`：`VerdictRequest.decision` 的 `Literal` 扩展为 `confirmed/rejected/uncertain/exists/missing`；`/references` 接口新增 `verdicts_by_finding`、`_latest_reference_verdict()`（取该文献所有相关发现项中 revision 最大的人工结论），只有当最新结论是 `exists`/`missing` 时才把行状态改为 `manual_exists`/`manual_missing`（其他历史结论不改变总览，保持既有测试）；每行新增 `latest_verdict` 字段。
   - `paper_audit/report.py`：`DECISION_LABELS` 新增 `exists` / `missing`；顶部新增 `_verdict_summary_html()`（人工已处理/核实存在/检索未找到/其他结论计数，并注明不影响自动核查计数）。
   - 前端：
     - `frontend/src/types.ts`：`Decision` 加 `exists | missing`；`ReferenceRow` 加 `latest_verdict?`。
     - `frontend/src/lib/status.ts`：`DECISION_LABEL` 加两个新标签；新增 `MANUAL_STATUS_LABEL`（manual_exists/manual_missing/manual_rejected/manual_confirmed/manual_uncertain）。
     - `frontend/src/components/VerdictForm.tsx`：按 `finding.ref_label && status in (not_assessable, to_verify)` 切换按钮组，并显示提示文案“核实存在表示您已打开可靠书目或原文记录；检索未找到不等于证明文献不存在”。
     - `frontend/src/pages/ReviewPage.tsx`：计算 `latestVerdicts`，列表标题旁显示人工复核徽标。
     - `frontend/src/components/ReferencesTable.tsx`：只对 `exists`/`missing` 用人工标签覆盖显示。
     - `frontend/src/styles.css`：`.verdict-hint`、`.manual-badge`。
     - `paper_audit/static/index.html`（经典页）：同步 `DECISION` / `REFERENCE_DECISIONS`、按钮切换逻辑、参考文献总览 `manual_*` 标签。
3. **测试与文档**
   - `tests/test_sources.py` 新增 7 个用例：豆瓣命中中文专著（含 `citation_metadata` 不比对）、端到端 `book_record_found`、同名但作者年份都不符不确认、豆瓣页面不可解析时降级到 Crossref 且不报错、古籍按《》主书名检索（《浏阳市志·交通运输》→检索“浏阳市志”）、古籍必须主书名完全一致（《长沙府志》不匹配《长沙县志》）、期刊/学位论文不请求豆瓣。
   - `tests/test_workbench.py` 新增 1 个用例：`exists` 保存后总览 `manual_exists`、报告含“人工核实存在/人工已处理 1 项”、自动 `counts` 不变；再改判 `missing` 后总览变 `manual_missing`、历史 2 条保留。
   - 文档：`README.md` 的 `PA_EXTRA_SOURCES` 注释加入 `douban`；`TRAE_GUIDE.md` 第 6 节进度表新增“无法自动核验文献的补查与人工闭环 ✅ 2026-12-11”行；`paper_audit/config.py`、`sources/providers.py`、`checks/reference_existence.py` 顶部说明更新。

**改动文件清单（PR #35，21 个文件，+533/-46）**：
`README.md`、`TRAE_GUIDE.md`、`frontend/src/{types.ts,lib/status.ts,components/ReferencesTable.tsx,components/VerdictForm.tsx,pages/ReviewPage.tsx,styles.css}`、`paper_audit/{api.py,config.py,models.py,report.py,static/index.html}`、`paper_audit/checks/{_crossref.py,citation_metadata.py,reference_existence.py}`、`paper_audit/sources/{base.py,providers.py,resolver.py}`、`tests/{test_sources.py,test_workbench.py}`。

### 6.2 之前几轮（已合并，按时间倒序）

- **PR #34 `be027e4`**：减少“图/表未在正文提及”类提示噪音。
- **PR #33 `6b8596b`**：参考文献多源核验增强（DataCite / arXiv ID / 可选 OpenAlex、Semantic Scholar、DBLP / SerpAPI Google Scholar）+ 抄知网/万方/Google Scholar/百度学术人工链接 + 实验结果一致性变异测试（`tests/test_result_consistency_mutation.py`）。
- **第 13 篇论文误报修复**（见 `docs/bug-paper13-false-positives.md`）：确认 1→0、DOI 疑似 5→0、提示 14→1。
- **更早历史**（详见 `TRAE_GUIDE.md` 第 6 节进度表）：T1–T19 全部完成；多轮真实论文评测与修复；解析器重写与中文支持；表格结构重建（PR #30）；解析基准（PR #29）；OCR 条件触发；解析质量契约；React 工作台、pdfjs 连续阅读器、图表图片墙、报告 PDF；论文去重与按核查项重跑；大模型离线/在线复核；哈希缓存与回退等。

### 6.3 本轮验证结果与已知限制（诚实记录，接手后不要夸大）

- `python -m pytest -q`：**349 passed**（在 `11fd81f` 上验证；当前基线已是 560 passed，见 6.0）；`cd frontend; npm.cmd run build`（`tsc --noEmit && vite build`）通过。
- 第 13 篇论文复用解析结果重跑 `reference_existence`：28 条 → 已核实 5、待核实 2、无法自动核验 21；原来的 `[2][3][5][6]` 等因“题名是年份”被标“解析不完整”的条目，现在能按《》主书名进入 `cjk_not_supported` 说明并附检索链接；`[7]《明会典》` 三字书名也可用；每条无法核验项有 5 个链接。
- API + 浏览器冒烟验证：工作台对文献类无法核验项显示“人工核实存在 / 人工检索未找到 / 暂无法判断”按钮；保存后列表徽标、参考文献总览（`manual_exists`）、报告（人工已处理 1 项）均正确，自动 `counts` 不变；临时测试审查 `abcdef012345` 已删除，未污染真实数据。
- **重要限制**：豆瓣读书网页搜索在连续请求后会返回“搜索访问太频繁。”（`error_info`），自动补查实际不稳定。本轮真实重跑**没有**靠豆瓣自动命中任何条目；真实收益是主书名检索补救、5 个检索入口、查询失败文案和人工核实闭环。豆瓣只作为 `PA_EXTRA_SOURCES=douban` 的可选增强；如需更好中文覆盖，优先考虑已经支持的 `PA_SERPAPI_KEY`（SerpAPI Google Scholar），而不是硬抓知网/万方。
- 已知解析器遗留问题（未修，遵守规则不在本轮改 `parser/`）：
  - 古籍/方志字段错位：`[1]乾隆《长沙府志》卷22《驿传》. 吕肃高修, 张雄图纂, 1747.` → title=`吕肃高修, 张雄图纂, 1747`、authors=`['乾隆《长沙府志》卷22《驿传》']`、year 空；
  - `[20]《宁乡历史地名志》. 宁乡市地方志编纂委员会, 2018.` → title=`宁乡市地方志编纂委员会, 2018`、authors=`['《宁乡历史地名志》']`；
  - 目前靠核查层 `_book_base_title` 从原文补救，未修改 `paperdoc.json`。

---

## 7. 后续计划与待办（按优先级）

> 原则：先保持基线绿（560 tests + 前端构建），每个任务单独分支 + PR；不要为单篇论文加特判；诚实记录效果，不把 mock 通过说成真实可用。

### P0 · 接手后马上做
1. 重启后端（确保跑的是 `main` 最新代码），确认 `/api/checks` 200、`/workbench/` 可打开。
2. 确认 `git diff --ignore-cr-at-eol --stat` 为空；不要提交 CRLF 噪声。
3. 读 `docs/bug-paper13-false-positives.md`、`docs/parser-improvement-options.md`、`docs/parsing-optimization-plan.md`、`docs/bug-round5-corpus.md` 等未完成/待办线索（其中部分文档未跟踪，先判断是否还需要）。

### P1 · 高价值改进
1. **修解析器：古籍/方志参考文献格式**（需要单独分支，且应先与项目负责人确认是否允许改 `parser/`）
   - 目标格式：`[1]乾隆《长沙府志》卷22《驿传》. 吕肃高修, 张雄图纂, 1747.`、`[2]《钦定古今图书集成·方舆汇编·职方典》卷1212. 1700.`、`[20]《宁乡历史地名志》. 宁乡市地方志编纂委员会, 2018.`。
   - 建议位置：`paper_audit/parser/references.py` 的 `parse_reference()` 在 `_parse_gbt` / `_parse_other` 之前识别“《书名》 + 卷次/篇名 + . 编者/年份”模式，把书名放入 `title`、编者/机构与年份拆到 `authors`/`year`（注意现有 `tests/test_zh.py::test_ancient_reference_manual_links_use_book_title` 等测试和 `_clean_venue` 逻辑）。
   - 验收：新增 parser 单元测试；运行 `python -m pytest -q`；用 `python -m paper_audit.regress snapshot/compare` 对 `corpus/pdfs` 做前后快照对比，确保不引入回归；修复后核查层 `_book_query_ref` 仍可保留兜底，不必删除。
2. **提升中文文献真实覆盖**
   - 优先方案：让项目负责人提供 `PA_SERPAPI_KEY`（现有代码已支持 SerpAPI Google Scholar，配置即可用，无需改代码）；验证真实中文期刊/专著命中率与 `metadata_available=False` 处理。
   - 可评估：是否有可稳定访问的开放中文书目接口（如机构 OPAC/国家图书馆，需实测连通性、稳定性、是否允许访问）；不要再接入已知不可用的直连爬虫（知网验证码、百度学术 403、维普 412、万方 SPA、Google Scholar 超时）。
   - 若继续用豆瓣：注意限流，保持“失败降级、绝不把空结果当不存在”，研究是否需要更保守的串行/缓存策略（当前已复用 `sources.sqlite` 30 天缓存与 0.5 次/秒限速）。
3. **真实论文评测与人工标注**（`TRAE_GUIDE.md` 进度表唯一未完成项 ⬜“在 50–100 篇真实论文上评测并标注”）
   - `corpus/labels/` 已有 7 个未跟踪标注文件可先看；用 `python -m paper_audit.benchmark score corpus/labels --out corpus/benchmark.md` 统计准确率/召回率；按 `benchmark.py template` 补更多公开论文标注（注意规则 13 不提交下载 PDF 和评测报告、缓存）。

### P2 · 可选优化
1. **工作台人工复核体验**：如增加“只看未人工处理/只看人工核实存在”筛选、人工处理计数展示（目前报告顶部有统计，列表只有每项徽标）。改动要同步 React 和经典页，并补 `tests/test_workbench.py` / 前端构建。
2. **报告**：若安装 `weasyprint`，验证 `GET /api/reviews/{id}/report?format=pdf` 与中文渲染；否则保持 HTML 打印方案。
3. **文档与仓库整理**：决定是否把 `docs/architecture-review.md`、`docs/bug-zh-radar-reference-order.md`、`docs/llm-integration-plan.md`、`corpus/labels/` 纳入仓库（询问项目负责人）；清理已合并的远端分支引用 `git fetch --prune`。
4. **Docker**：验证 `docker build` 与镜像内前端构建、LibreOffice/字体是否正常（`Dockerfile`、`docker-compose` 已有）。

### P3 · 长期 backlog（来自历史文档/评测）
- 复杂表格、三栏排版、上标数字引用的解析改进（属于解析器能力，需专门评测与回归）。
- `docs/parser-improvement-options.md`、`docs/parsing-optimization-plan.md`、`docs/bug-round5-corpus.md`、`docs/bug-zh-radar-reference-order.md` 中列出的解析/误报项，按优先级逐项做成小任务并配回归测试。
- 继续完善 README/使用说明（README 的测试数与核查项数已在 PR #46 对齐到当前基线）。

---

## 8. 硬规则（接活前必看，违反会被验收测试/CI 打回）

来自 `.trae/rules/project_rules.md` 与 `CLAUDE.md`：

1. **不要修改测试来让它通过**。只有完成任务卡时才能删除 `tests/test_tasks.py`、`tests/test_tasks_zh.py`、`tests/test_tasks_p3.py`、`tests/test_tasks_p4.py` 中对应 `@TODO_Tn` 标记行。认为测试有误时，停下来说明理由。
2. **误报测试必须一直通过**：`tests/test_checks.py::test_no_false_positives_on_clean_paper`、`tests/test_zh.py::test_full_thesis_no_false_positives`；并且 `tests/test_zh.py`、`tests/test_real_papers.py`、`tests/test_real_radar_paper.py`、`tests/test_round4_rules.py` 整个文件都必须通过。失败说明新规则有误报，要收紧规则。
3. **数值计算一律用 `Decimal`**（`checks/_numbers.py`），比较用 `within_rounding`。
4. 每条“确认问题”和“疑似问题”必须有 `location`，且 `bboxes` 不为空。
5. `paper_audit/models.py` 数据模型只能加带默认值的字段，不能删除或改名已有字段。
6. 一个核查项一个文件放 `paper_audit/checks/` 并用 `@register`；共用工具放以下划线开头的文件。
7. 外部请求只能通过 `ctx.services.http`（为 `None` 时返回“无法评估”），不要自己新建 HTTP 客户端。
8. 用户可见文字（标题、说明、计算过程、摘要）用中文；`reason_code` 用任务卡/现有英文名，不随意改名。
9. 新增依赖写进 `requirements.txt` 并说明理由；能用标准库 / pymupdf / httpx 解决的不加（本轮未加依赖）。
10. 结论拿不准降一级，宁可漏报不要误报；某类对象一个都没解析出来时跳过该类检查。
11. 只做当前任务要求的事，不顺手重构其他文件；**不要修改 `paper_audit/parser/`**（解析不对时停下，附 `python -m paper_audit.parser 论文.pdf` 输出说明；历史解析器改进走单独 PR，并须先与负责人确认）。
12. 改完运行 `pytest` 全部通过才算完成；更新被修改核查项文件顶部“已实现”列表，并在 `TRAE_GUIDE.md` 第 6 节进度表记录。
13. 下载的论文 PDF、评测报告、解析缓存不要提交到仓库；只处理公开发表的论文，未公开稿件不要放进语料。
14. 文档和代码中不要用个人姓名/称谓指代需求来源、参考实现或协作者（`CLAUDE.md`）。
15. 不提交 `.env`、`data/`、`frontend/dist`、`corpus/pdfs/`、`corpus/reports*`、`corpus/cache/`、`corpus/snapshots/`、`corpus/diff*.md`、`.reference/`（均已在 `.gitignore`）。
16. **Git 流程**：不直接推 `main`；每个任务建分支 → commit → push → `gh pr create` → `gh pr checks` → `gh pr merge --squash --delete-branch` → `git checkout main; git pull --ff-only`。
17. 完成后简要说明：改了哪些文件、pytest 结果、还有什么未完成。

---

## 9. 常见坑与排障

| 现象 | 原因/处理 |
|---|---|
| `git status` 大量 `M`，但没改这么多文件 | Windows `core.autocrlf=true` 的 CRLF 差异。用 `git diff --ignore-cr-at-eol --stat` 确认为空；不要 `git add -A` 提交换行变化 |
| `/workbench/` 404 或旧页面 | `frontend/dist` 被 gitignore，未构建或旧产物。`cd frontend; npm.cmd run build` 后重启/刷新；改前端后必须重新构建才生效 |
| Python 测试报环境/网络错误 | 确认在项目根目录运行；测试默认离线，`tests/conftest.py` 会清空 LLM/额外源；不要依赖真实网络写测试 |
| PowerShell 5 下 `&&` 报错 | PowerShell 5 不支持 `&&`，用 `;` 或分开执行；npm 用 `npm.cmd` |
| `gh pr create` 标题含空格报未知参数 | 标题用单引号包裹（PowerShell）或按 CLI 语法传参 |
| `gh pr checks` exit 8（pending） | 等待 30–40 秒重查；CI 在 `.github/workflows/ci.yml`（python + frontend） |
| 审查结果里 `HTTP 429` | 外部接口限流；已有重试（Crossref 3 次）与 `source_error` 降级；现在会附 5 个检索链接和友好文案 |
| 豆瓣抓取返回空 | 看是不是 `error_info="搜索访问太频繁。"`（已转成 `SourceError` 降级）；不代表文献不存在 |
| `reference_existence` 对中文文献全标无法核验 | 预期行为：Crossref 不覆盖中文期刊/专著/学位论文；可选 `PA_SERPAPI_KEY` 或 `PA_EXTRA_SOURCES=douban` 补查；其余给人工链接 + `exists/missing` 人工闭环 |
| 人工复核接口报 409 | `expected_revision` 与当前 `verdict_revision` 不一致（其他人先保存了），刷新结果后重试 |
| 上传 Word 失败/乱码 | 需要 LibreOffice（Word→PDF）和系统中文字体；未安装时按 README 提示改用 PDF |
| 想调试解析结果 | `python -m paper_audit.parser 论文.pdf`；改动解析器前后用 `python -m paper_audit.regress snapshot/compare` 对比 |
| 数据库/缓存导致的怪结果 | `data/sources.sqlite` 默认缓存 30 天；`PA_SOURCE_CACHE=0` 禁用，或删 `data/sources.sqlite`；解析缓存失效与 `PARSER_VERSION` 相关 |
| 服务端口被占用 | Windows：`Get-NetTCPConnection -LocalPort 8000 -State Listen` 找 pid → `Stop-Process -Id <pid>`，再 `python -m paper_audit --host 127.0.0.1 --port 8000` |

---

## 10. 常用命令速查

```powershell
# 测试（必须在项目根目录）
python -m pytest -q                      # 期望 560 passed
python -m pytest tests/test_sources.py tests/test_workbench.py -q

# 启动后端（经典页 /，工作台 /workbench/）
python -m paper_audit --host 127.0.0.1 --port 8000

# 构建前端（typecheck + vite build，输出 frontend/dist）
cd frontend
npm.cmd run build
cd ..

# 命令行审查 / 查看解析结果
python -m paper_audit.cli tests/fixtures/sample_paper.pdf --offline
python -m paper_audit.parser tests/fixtures/sample_paper.pdf

# 批量评测（默认离线；加 --online 才联网）
python -m paper_audit.evaluate 论文文件夹 --out 报告目录 --workers 4 --cache corpus/cache --slow 30

# 回归快照
python -m paper_audit.regress snapshot corpus/pdfs --out corpus/snapshots/基线.json --cache corpus/cache
python -m paper_audit.regress snapshot corpus/pdfs --out corpus/snapshots/新.json --cache corpus/cache
python -m paper_audit.regress compare corpus/snapshots/基线.json corpus/snapshots/新.json --out corpus/diff.md

# 人工标注与准确率
python -m paper_audit.benchmark template 报告/findings.csv --out corpus/labels
python -m paper_audit.benchmark score corpus/labels --out corpus/benchmark.md

# 离线大模型复核评测
python -m paper_audit.llm_review data/reviews --out corpus/llm-review

# 对某篇论文重跑指定核查项（后端运行中；异步，返回 review_id 后用 GET /api/reviews/{id} 轮询）
# PowerShell:
$body = @{ checks = @('reference_existence') } | ConvertTo-Json
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/papers/da3b56bff2aeec95/reviews' `
  -Method Post -ContentType 'application/json; charset=utf-8' `
  -Body ([Text.Encoding]::UTF8.GetBytes($body))

# Git 流程
git switch -c <branch>
git add <files>
git commit -m "..."
git push -u origin <branch>
gh pr create --title '...' --body '...'
gh pr checks <n>
gh pr merge <n> --squash --delete-branch
git checkout main; git pull --ff-only
```

---

## 11. 交接检查清单（接手后逐项打勾）

- [ ] 已读 `TRAE_GUIDE.md` 第 1–3 节、`.trae/rules/project_rules.md`、`CLAUDE.md`
- [ ] 已确认 `git status` 的 `M` 只是 CRLF 噪声（`git diff --ignore-cr-at-eol --stat` 为空）
- [ ] `python -m pytest -q` 通过（560 passed）
- [ ] `frontend/dist/index.html` 存在；如不存在的执行 `npm.cmd run build`
- [ ] 后端在 `127.0.0.1:8000` 运行；`GET /api/checks` 200；`/workbench/#/review/63fd88222342` 能打开
- [ ] 已阅读 `docs/bug-paper13-false-positives.md` 与第 6、7 节，知道当前限制（豆瓣限流、古籍解析错位）
- [ ] 已确认 `.env` 存在且包含本机 LLM/可选源配置（不要把密钥写进任何文件或提交）
- [ ] 选定下一项任务，建分支开始；完成后按第 8 节规则提交 PR 并同步 `main`

---

*本文件为交接说明，不修改任何业务代码；如与 `.trae/rules/project_rules.md` 或测试冲突，以规则文件和测试为准。*
