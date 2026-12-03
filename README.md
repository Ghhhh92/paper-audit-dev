# 学术论文可信性审查系统（最小可运行版）

上传一篇 PDF 论文，系统解析全文，逐项核查，并在原文页面上标出每个问题的位置。

当前状态：框架、PDF 解析、网页、命令行已完成；六个核查项中两个已实现，四个待实现。剩余工作已拆成任务卡，见 [TRAE_GUIDE.md](TRAE_GUIDE.md)。

技术方案见 [docs/technical-proposal-v1.docx](docs/technical-proposal-v1.docx)（[Markdown 版](docs/technical-proposal-v1.md)）。

| 核查项 | 状态 |
|---|---|
| 文中编号对应 | 文献编号已实现；图号、表号、子图号、公式号待实现（T3） |
| 数值计算准确性 | 占比已实现；百分点与相对变化（T1）、合计（T2）、表格合计（T4）待实现 |
| 参考文献真实性 | 待实现（T5） |
| 引用信息准确性 | 待实现（T6） |
| 图片是否疑似 AI 生成 | 待实现（T7） |
| 实验结果前后一致性 | 待实现（T8） |

## 运行

需要 Python 3.10 及以上。

```bash
pip install -r requirements.txt

# 测试：应显示 17 passed, 15 skipped（skipped 是还没做的任务卡的验收测试）
pytest

# 网页版：浏览器打开 http://127.0.0.1:8000，上传 tests/fixtures/sample_paper.pdf 试试
python -m paper_audit

# 命令行
python -m paper_audit.cli tests/fixtures/sample_paper.pdf --offline

# 查看解析结果（调试用）
python -m paper_audit.parser tests/fixtures/sample_paper.pdf
```

样例论文中预埋的错误及各自由哪个任务负责，见 [tests/fixtures/EXPECTED.md](tests/fixtures/EXPECTED.md)。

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
  parser.py      PDF 解析
  checks/        核查项，一个文件一项；新增判定依据就是在这里加文件
  review.py      运行全部核查项
  api.py         Web 接口；static/index.html 是网页
  cli.py         命令行
  config.py      配置
tests/           测试；test_tasks.py 是任务卡的验收测试
TRAE_GUIDE.md    开发说明书（任务卡）
.trae/rules/     Trae 的项目规则
```

## 配置

在项目根目录建 `.env` 文件（不要提交到仓库），按需填写：

```
PA_DATA_DIR=data                  # 上传文件和结果的存放目录
PA_OFFLINE=0                      # 1 表示不访问外部文献数据库
PA_CROSSREF_MAILTO=you@example.com   # 填写后 Crossref 限流更宽松（T5 起使用）
PA_FORENSICS_URL=                 # AI 图像识别接口地址（T7 起使用）
PA_FORENSICS_TOKEN=
```

论文全文只在本机处理；查询外部数据库时只发送参考文献的题名、作者、DOI。

## 许可证

待定。
