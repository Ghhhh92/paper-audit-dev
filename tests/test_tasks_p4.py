"""第四阶段任务（T18–T19）验收测试，先用 skip 标记跳过。规则同 test_tasks.py：

完成某个任务时：删掉对应的 @TODO_Tn 那一行（不要修改测试内容），运行 pytest，全部通过才算完成。
如果你认为某条测试本身写错了，停下来说明理由，不要改测试去迁就代码。

任务说明见 TRAE_GUIDE.md 第 4.4 节。
"""

import json
from pathlib import Path

import pytest

from .conftest import CLEAN_PDF, SAMPLE_PDF, text_doc

TODO_T18 = pytest.mark.skip(reason="任务 T18 未完成：回归对比工具")
TODO_T19 = pytest.mark.skip(reason="任务 T19 未完成：评测报告中的表格与耗时异常")


# ---------------------------------------------------------------------------
# T18 回归对比工具
# ---------------------------------------------------------------------------

@TODO_T18
def test_t18_snapshot_structure(tmp_path):
    from paper_audit.regress import snapshot
    missing = tmp_path / "missing.pdf"
    snap = snapshot([SAMPLE_PDF, CLEAN_PDF, missing])
    assert set(snap) == {"sample_paper.pdf", "clean_paper.pdf", "missing.pdf"}
    sample = snap["sample_paper.pdf"]
    assert set(sample) >= {"seconds", "references", "figures", "tables", "citations", "findings"}
    assert sample["references"] == [str(i) for i in range(1, 7)]
    assert all(isinstance(t, list) and len(t) == 2 for t in sample["tables"])     # [编号, 行数]
    assert sample["findings"] == sorted(sample["findings"])
    assert all(f.count("|") >= 2 and not f.startswith("not_assessable") for f in sample["findings"])
    assert any(f.startswith("confirmed|citation_number_missing|") for f in sample["findings"])
    assert snap["clean_paper.pdf"]["findings"] == []
    assert "error" in snap["missing.pdf"] and snap["missing.pdf"]["error"]
    json.dumps(snap, ensure_ascii=False)                                            # 可以直接存成 JSON


@TODO_T18
def test_t18_compare():
    from paper_audit.regress import compare
    old = {"a.pdf": {"references": ["1", "2"], "figures": ["1"], "tables": [["1", 3]], "citations": 4,
                     "findings": ["advisory|figure_not_mentioned|图 1 在正文中没有被提及",
                                  "confirmed|citation_number_missing|正文引用了不存在的文献编号 [3]"], "seconds": 9.0},
           "b.pdf": {"references": [], "figures": [], "tables": [], "citations": 0, "findings": [], "seconds": 1.0},
           "gone.pdf": {"references": [], "figures": [], "tables": [], "citations": 0, "findings": [], "seconds": 1.0}}
    new = {"a.pdf": {"references": ["1", "2", "3"], "figures": ["1"], "tables": [["1", 3]], "citations": 4,
                     "findings": ["advisory|figure_not_mentioned|图 1 在正文中没有被提及"], "seconds": 2.0},
           "b.pdf": {"references": [], "figures": [], "tables": [], "citations": 0, "findings": [], "seconds": 0.5},
           "new.pdf": {"error": "FileDataError: cannot open"}}
    diffs = {d["file"]: d for d in compare(old, new)}
    assert set(diffs) == {"a.pdf", "gone.pdf", "new.pdf"}          # 没有变化的 b.pdf 不列出（耗时变化不算）
    a = diffs["a.pdf"]
    assert a["removed"] == ["confirmed|citation_number_missing|正文引用了不存在的文献编号 [3]"]
    assert a["added"] == []
    assert a["changes"] == {"references": [2, 3]}                 # 参考文献只比条数；图、表、引用数没变的不列
    assert diffs["gone.pdf"]["only_in"] == "old"
    assert diffs["new.pdf"]["only_in"] == "new"


@TODO_T18
def test_t18_write_diff(tmp_path):
    from paper_audit.regress import write_diff
    old = {"a.pdf": {"references": ["1"], "figures": [], "tables": [], "citations": 1, "seconds": 9.0,
                     "findings": ["confirmed|citation_number_missing|正文引用了不存在的文献编号 [3]",
                                  "suspected|text_table_mismatch|正文中的 85.3% 与表 1 不一致"]}}
    new = {"a.pdf": {"references": ["1"], "figures": [], "tables": [], "citations": 1, "seconds": 2.0,
                     "findings": ["suspected|text_table_mismatch|正文中的 85.3% 与表 1 不一致"]}}
    out = tmp_path / "diff.md"
    write_diff(old, new, out)
    text = out.read_text(encoding="utf-8")
    assert "| 结论类型 | 之前 | 之后 |" in text
    assert "| confirmed | 1 | 0 |" in text and "| suspected | 1 | 1 |" in text
    assert "| 总耗时（秒） | 9.0 | 2.0 |" in text
    assert "## a.pdf" in text
    assert "- confirmed|citation_number_missing|正文引用了不存在的文献编号 [3]" in text


# ---------------------------------------------------------------------------
# T19 评测报告中的表格与耗时异常
# ---------------------------------------------------------------------------

def _row(**kw):
    row = {"references": 5, "sentences": 10, "headings": 3, "max_citation_label": 5, "seconds": 1.0}
    row.update(kw)
    return row


@TODO_T19
def test_t19_empty_tables_reported():
    from paper_audit.evaluate import _anomalies
    doc = text_doc("正文一句。", tables=[[], [["方法", "准确率"], ["本文方法", "85.3"]], []])
    assert "表 1、表 3 未解析出内容" in _anomalies(_row(), [], doc)
    doc = text_doc("正文一句。", tables=[[["方法", "准确率"], ["本文方法", "85.3"]]])
    assert not any("未解析出内容" in a for a in _anomalies(_row(), [], doc))


@TODO_T19
def test_t19_slow_paper_reported():
    from paper_audit.evaluate import _anomalies
    doc = text_doc("正文一句。")
    assert "处理耗时 96 秒（超过 30 秒）" in _anomalies(_row(seconds=96.4), [], doc)
    assert "处理耗时 12 秒（超过 10 秒）" in _anomalies(_row(seconds=12.0), [], doc, slow=10)
    assert not any("处理耗时" in a for a in _anomalies(_row(seconds=29.0), [], doc))
