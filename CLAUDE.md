# CLAUDE.md

本项目是“学术论文可信性审查系统”的最小可运行版。开发规则以 `.trae/rules/project_rules.md` 为准，任务卡见 `TRAE_GUIDE.md`。

## 开始任务前先读

1. `TRAE_GUIDE.md` 第 1–3 节和当前任务卡
2. `.trae/rules/project_rules.md`
3. `AGENTS.md`

## 必须遵守

- 不要修改测试来让它通过。完成任务卡时只删除 `tests/test_tasks.py`、`tests/test_tasks_zh.py` 或 `tests/test_tasks_p3.py` 中对应的 `@TODO_Tn` 标记行。
- `tests/test_zh.py`（中文支持，含完整学位论文的误报测试）、`tests/test_real_papers.py`、`tests/test_real_radar_paper.py`、`tests/test_round4_rules.py`（真实论文问题的回归测试）必须一直通过。
- `pytest` 全部通过才算完成（只允许其他任务的测试显示 skipped）。
- 每条“确认问题”和“疑似问题”都必须有 `location`，且 `bboxes` 不为空。
- 数值计算一律用 `Decimal` 和 `within_rounding`，不要用 float。
- 外部请求只能通过 `ctx.services.http`；它为 `None` 时返回“无法评估”。
- 数据模型只加字段（带默认值），不要删除或改名已有字段。
- 只做当前任务卡要求的事，不要顺手重构其他文件。任务卡没有要求时不要修改 `paper_audit/parser/`。
- 文档和代码中不使用个人姓名或称谓指代需求来源、参考实现或协作者。

## 参考实现

完整版放在 `.reference/paper-audit-full/`，只用于借鉴思路；两个项目的数据模型不同，不要整文件复制。该目录已在 `.gitignore` 中排除，不提交到仓库。

## 完成后说明

用几句话说明：改了哪些文件、`pytest` 结果、还有什么未完成。
