# 学术论文可信性审查系统（最小可运行版）

上传 PDF 或 Word（.docx/.doc）论文，系统解析全文，逐项核查，并在原文页面上标出每个问题的位置。
提供经典静态页（`/`）和 React 工作台（`/workbench/`），支持后台任务进度、参考文献总览、人工复核和报告导出；
工作台可以一次选择多篇论文批量提交，结果页随时可以点击“新建审查”回到上传入口。

当前状态：框架、PDF 解析、网页、命令行和七项核查均已完成；任务卡 T1–T19 已全部实现并通过测试。
第三阶段：在真实中英文论文上批量测试并修复了一批误报（见 `tests/test_real_papers.py`）；评测工具 T15–T17 已完成。
第四阶段：在一篇真实《雷达学报》论文（`tests/fixtures/real/`，CC BY 4.0）和另外 87 篇中英文论文上逐篇排查，
修复参考文献丢失、解析过慢（PyMuPDF 2.x 表格检测的版面模型）、表格漏识别等问题（见 `tests/test_real_radar_paper.py`、
`tests/test_round4_rules.py`）；下一步任务 T18–T19 见 `TRAE_GUIDE.md` 第 4.4 节。
第二阶段：支持中文期刊论文和学位论文（Word 或 LaTeX 导出的 PDF，GB/T 7714 参考文献、按章编号、目录和页眉页脚）；中文规则补充等任务见 `TRAE_GUIDE.md` 第 4.2 节。

技术方案见 [docs/technical-proposal-v1.docx](docs/technical-proposal-v1.docx)（[Markdown 版](docs/technical-proposal-v1.md)）。

| 核查项 | 状态 |
|---|---|
| 论文自身状态 | 已实现（撤稿、撤回、发布关注声明、更正/勘误；在线查 Crossref、Europe PMC，可选 OpenAlex） |
| 文中编号对应 | 已实现：文献编号、图号、表号、子图号、公式号 |
| 数值计算准确性 | 已实现：占比、百分点/相对变化、合计、表格合计 |
| 参考文献真实性 | 已实现（Crossref + DataCite + doi.org，arXiv 编号优先；可选 OpenAlex、Semantic Scholar、DBLP、豆瓣读书等）；检查 DOI 是否指向另一篇；参考文献自带链接时直接抓取原文比对题名；中文文献和图书、学位论文等收录很少的类型标为“无法判断” |
| 引用信息准确性 | 已实现（核对题名、第一作者、作者人数、年份、来源、页码、DOI） |
| 图片是否疑似 AI 生成 | 已实现（接口未配置时返回无法评估） |
| 实验结果前后一致性 | 已实现 |

解析完成后会给图、表、参考文献、公式标注 `parse_status` 和 `confidence`。依赖低置信对象的“确认问题”会自动降为“疑似”，避免把解析问题当成论文问题；统计结果写入审查结果的 `environment.parse_quality`。

## 运行

需要 Python 3.10 及以上。

```bash
pip install -r requirements.txt

# 测试：应显示 560 passed
pytest

# 网页版：浏览器打开 http://127.0.0.1:8000（经典页）或 /workbench/（React 工作台）
python -m paper_audit

# 构建 React 工作台（可选；需要 Node 20+）
cd frontend && npm ci && npm run build && cd ..

# 命令行
python -m paper_audit.cli tests/fixtures/sample_paper.pdf --offline

# 查看解析结果（调试用）
python -m paper_audit.parser tests/fixtures/sample_paper.pdf

# 批量评测（默认离线）
python -m paper_audit.evaluate 论文文件夹 --out 报告目录 --workers 4 --cache corpus/cache --slow 30
```

批量评测会输出 `summary.csv`、`findings.csv` 和 `anomalies.md`；默认不访问网络，加 `--online` 才会查 Crossref 和图像接口。`--cache` 缓存解析结果，反复评测同一批论文时省时间；解析器版本变化后缓存自动失效。`--slow` 是耗时提示阈值（秒，默认 30），`anomalies.md` 会同时列出表格未解析出内容、处理耗时过长等异常。

语料目录里常有同一篇论文的历史副本（`round5/`、`round6/` 等子目录），内容完全相同却会让篇数和各项计数翻倍。批量评测与回归快照都按文件内容 sha256 去重，默认只保留首次出现的那份；加 `--keep-duplicates` 可以不去重。

改动解析器之前和之后各生成一次快照，再比较两次快照，可以看清每篇论文的发现项是增加还是消除：

```bash
python -m paper_audit.regress snapshot corpus/pdfs --out corpus/snapshots/基线.json --cache corpus/cache
# 修改解析规则后
python -m paper_audit.regress snapshot corpus/pdfs --out corpus/snapshots/新.json --cache corpus/cache
python -m paper_audit.regress compare corpus/snapshots/基线.json corpus/snapshots/新.json --out corpus/diff.md
```

快照和对比报告放在 `corpus/snapshots/`、`corpus/diff*.md`，已在 `.gitignore` 中排除。

### Docker

```bash
docker build -t paper-audit .
docker run --rm -p 8000:8000 -v "$PWD/data:/app/data" paper-audit
```

镜像会构建 React 工作台并挂载到 `/workbench/`；上传的论文和审查结果保存在挂载的 `data/` 目录。

接口说明见 [docs/api.md](docs/api.md)，启动后也可访问 `/docs`。

## 公开论文语料

```bash
cp corpus/sources.example.csv corpus/sources.csv
# 按需修改 sources.csv，补到 50–100 篇公开论文
python -m paper_audit.corpus corpus/sources.csv --out corpus/pdfs
```

只下载公开、可免费获取的论文；未公开稿件不要放进来。`corpus/pdfs/`、`corpus/reports*/`、`corpus/cache/` 已在 `.gitignore` 中排除。

## 人工标注与准确率

```bash
# 1. 从批量评测结果生成标注模板
python -m paper_audit.benchmark template 报告/findings.csv --out corpus/labels

# 2. 人工打开 corpus/labels/*.labels.json，把 verdict 填成 true / false；
#    系统漏掉的问题写进 missed
# 3. 汇总准确率和召回率
python -m paper_audit.benchmark score corpus/labels --out corpus/benchmark.md
```

上传 Word 文件需要安装 LibreOffice（Ubuntu：`apt install libreoffice-writer fonts-noto-cjk`；中文字体不装会乱码或排版错位）。没有 LibreOffice 时，网页会提示“请上传 PDF”。

样例论文中预埋的错误及各自由哪个任务负责，见 [tests/fixtures/EXPECTED.md](tests/fixtures/EXPECTED.md)；中文样例见 [tests/fixtures/zh/EXPECTED_zh.md](tests/fixtures/zh/EXPECTED_zh.md)。

## 结论类型

| 结论 | 含义 |
|---|---|
| 确认问题 | 有明确证据，例如引用了不存在的编号 [7]、30/120 写成了 26.0% |
| 疑似问题 | 依赖推断，需要人工复核 |
| 待核实 | 外部数据库中没有找到可靠记录，不等于文献不存在 |
| 提示 | 不一定是错误，建议核对 |
| 无法评估 | 条件不满足，例如离线、未配置图像识别接口 |

## 目录

```
paper_audit/
  models.py      数据模型（PaperDoc 解析结果、Finding 发现项）
  parser/        PDF 解析（版面、区域、图表公式、句子、参考文献）
  checks/        核查项，一个文件一项；新增判定依据就是在这里加文件
  review.py      运行全部核查项
  api.py         Web 接口；static/index.html 是网页
  cli.py         命令行
  config.py      配置
  corpus.py      公开论文语料下载
  benchmark.py   人工标注与准确率统计
  cache.py       解析结果缓存
  regress.py     回归快照与两次快照对比
corpus/          论文清单示例；下载的 PDF、报告、缓存不提交
tests/           测试；test_tasks*.py 是任务卡验收测试，test_zh.py、test_real_*.py、test_round4_rules.py 是中文与真实论文回归测试
TRAE_GUIDE.md    开发说明书（任务卡）
.trae/rules/     Trae 的项目规则
```

## 配置

在项目根目录建 `.env` 文件（不要提交到仓库），按需填写：

```
PA_DATA_DIR=data                  # 上传文件和结果的存放目录
PA_OFFLINE=0                      # 1 表示不访问外部文献数据库
PA_CROSSREF_MAILTO=you@example.com   # 填写后 Crossref 限流更宽松（T5 起使用）
PA_EXTRA_SOURCES=                 # Crossref 之外的来源，逗号分隔：openalex,semantic_scholar,arxiv,dblp,douban,web_search
PA_OPENALEX_API_KEY=              # OpenAlex 的 API key（2026 年 2 月起必需）
PA_SEMANTIC_SCHOLAR_API_KEY=      # 可选，提高 Semantic Scholar 的限速
PA_FORENSICS_URL=                 # AI 图像识别接口地址（T7 起使用）
PA_FORENSICS_TOKEN=
PA_CONFIG_DIR=config              # YAML 配置目录
PA_GROBID_URL=                    # 可选：GROBID 服务地址，用于增强参考文献字段
PA_MINERU_CMD=                    # 可选：MinerU 命令，用于补全没有单元格的表格
PA_LLM_BASE_URL=                  # 可选：OpenAI 兼容接口地址
PA_LLM_API_KEY=
PA_LLM_MODEL=                     # 配置后启用大模型兜底
PA_LLM_MAX_CALLS=200
PA_LLM_REVIEW=0                   # 设为 1 开启在线复核（只降级确认问题，默认关闭）
PA_LLM_REVIEW_MAX=40              # 单篇最多复核多少条确认/疑似问题
PA_LLM_REVIEW_BATCH=5             # 每次请求包含多少条发现项
PA_OCR=1                          # 设为 0 关闭扫描页 OCR
PA_TESSDATA=                      # Tesseract 语言包目录；默认用 %LOCALAPPDATA%\pa_tessdata
PA_SOURCE_CACHE=1                 # 设为 0 关闭外部文献接口的持久缓存
PA_SOURCE_CACHE_DAYS=30           # 缓存有效期（天）
PA_SOURCE_CACHE_PATH=data/sources.sqlite   # 缓存文件位置
```

`config/checks.yaml` 配置核查项阈值和并发数；`config/metrics.yaml` 配置指标方向与取值范围；`config/forensics.yaml` 配置图像识别接口的请求/响应字段映射。
GROBID/MinerU 在解析完成后做增强，不修改 `paper_audit/parser/` 的解析规则。

扫描页 OCR：只有当页面原生文字少于 200 字符、且图片覆盖超过一半页面时才调用 Tesseract（需要安装
Tesseract 及 `chi_sim`、`eng` 语言包），普通有文字层的论文不会触发。OCR 页面的 `read_status` 为 `ocr`，
仍按扫描件处理（确认问题降为疑似）；OCR 失败时保留原有文字并标记为 `partial`。

工作台的“原文 PDF”标签使用 pdfjs 连续阅读全文并叠加全部发现项高亮；“图表”标签展示按图注位置裁剪的
图片墙。报告页面的“PDF 报告”需要可选依赖：`pip install weasyprint`（不安装时仍可用浏览器打印 HTML）。

上传按文件内容 sha256 去重：同一篇论文只保存一份，第二次审查直接复用已解析的 `paperdoc.json`；
结果页的“重新审查”可以只勾选需要重跑的核查项。

## 大模型复核离线评测（可选）

先在 `.env` 配置 OpenAI 兼容接口（`PA_LLM_BASE_URL`、`PA_LLM_MODEL`，需要时加 `PA_LLM_API_KEY`），然后：

```bash
python -m paper_audit.llm_review data/reviews --out corpus/llm-review --checks numeric_accuracy,result_consistency
```

工具只读取已有的 `result.json` + `paperdoc.json`，不修改线上审查结果。大模型逐条判断“这条发现是否可能是规则误报”，
输出 `llm_review.md` / `llm_review.json`：复核前后确认问题数、建议降级清单、与 `corpus/labels` 人工标注的冲突项。
结果按“模型 + 提示词版本 + 发现内容”缓存，重复运行不会重复调用；未配置模型时命令直接退出并提示。

在线复核默认关闭，配置模型后设 `PA_LLM_REVIEW=1` 开启。审查结束前会对确认/疑似问题做一次复核：
确认问题被判“可能误报”时降为疑似并注明理由；疑似问题只加备注，不改变结论；模型不可用时保持规则结果。
不删除任何发现项、不升级结论，单篇最多复核 `PA_LLM_REVIEW_MAX` 条。

论文全文只在本机处理；查询外部数据库时只发送参考文献的题名、作者、DOI。

## 许可证

待定。
