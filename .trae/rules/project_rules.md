# 项目规则：学术论文可信性审查系统（demo）

开始任何任务前，先阅读项目根目录的 `TRAE_GUIDE.md` 第 1–3 节；做任务卡时严格按卡中的“输出约定”实现。

## 必须遵守

1. 不要修改测试来让它通过。完成任务卡时只删除 `tests/test_tasks.py`、`tests/test_tasks_zh.py`、`tests/test_tasks_p3.py` 或 `tests/test_tasks_p4.py` 中对应的 `@TODO_Tn` 标记行。认为测试有误时，停下来说明理由。
2. 误报测试必须一直通过：`tests/test_checks.py::test_no_false_positives_on_clean_paper` 和 `tests/test_zh.py::test_full_thesis_no_false_positives`；`tests/test_zh.py`、`tests/test_real_papers.py`、`tests/test_real_radar_paper.py`、`tests/test_round4_rules.py` 整个文件都必须通过。失败说明新规则有误报，要收紧规则。
3. 数值计算一律用 `Decimal`（`paper_audit/checks/_numbers.py` 中的工具），比较用 `within_rounding`。
4. 每条“确认问题”和“疑似问题”都必须有 `location`，且 `bboxes` 不为空。
5. `paper_audit/models.py` 中的数据模型只能加字段（带默认值），不能删除或改名已有字段。
6. 一个核查项一个文件，放在 `paper_audit/checks/`，用 `@register` 登记；共用工具放在以下划线开头的文件中。
7. 外部请求只能通过 `ctx.services.http`；它为 `None` 时返回“无法评估”。不要自己新建 HTTP 客户端。
8. 用户能看到的文字（标题、说明、计算过程、摘要）用中文；`reason_code` 用任务卡中给定的英文名，不要改名。
9. 新增依赖要写进 `requirements.txt` 并说明理由；能用标准库、pymupdf、httpx 解决的不要加。
10. 结论类型拿不准时降一级，宁可漏报，不要误报。某类对象一个都没解析出来时，跳过这类检查。
11. 只做当前任务要求的事，不要顺手重构其他文件。不要修改 `paper_audit/parser/` 下的文件；解析结果不对时停下来，附上 `python -m paper_audit.parser 论文.pdf` 的输出说明问题。
12. 改完运行 `pytest`，全部通过才算完成；同时更新被修改的核查项文件顶部文档中的“已实现”列表，并在 `TRAE_GUIDE.md` 第 6 节进度表中把该任务标为 ✅。
13. 下载的论文 PDF、评测报告、解析缓存不要提交到仓库；只处理公开发表的论文，未公开的稿件不要放进语料。

## 代码风格

- Python 3.10+，类型标注，函数保持短小，复杂判断写中文注释说明“为什么”。
- 正则表达式定义为模块级常量，起有意义的名字。
- 完成后用几句话说明改了哪些文件、pytest 结果。
