"""只有表注、没有表体的表：不是数据表格，不生成 Table 对象，但表号仍要算数。

背景：有些排版里 “Table 18 | …” 后面跟的不是数据表格，而是提示词示例框、代码片段
或纯描述段落。解析器原先照样按表注生成一个 Table 对象，结果是一个永远填不满的空表，
在评测报告里被列成「表 N 未解析出内容」。

防护：这些表号记进 PaperDoc.caption_only_tables，编号检查据此不报「表 N 不存在」。
"""

from __future__ import annotations

from paper_audit.checks import Services
from paper_audit.models import Location, PaperDoc, Sentence, Table
from paper_audit.review import run_checks


def _doc(tables: list[Table], caption_only: list[str], body: str = "") -> PaperDoc:
    doc = PaperDoc(filename="demo.pdf", page_count=2, tables=tables,
                   caption_only_tables=caption_only)
    if body:
        doc.sentences = [Sentence(id="s-1", text=body, kind="body", section="1",
                                  location=Location(page=1, bboxes=[(10, 10, 100, 20)]))]
    return doc


def _table(label: str, page: int = 1) -> Table:
    return Table(label=label, caption=f"Table {label}: 说明", page=page,
                 location=Location(page=page, bboxes=[(10, 10, 100, 20)]))


def _missing_reports(findings) -> list:
    return [f for f in findings if f.reason_code == "table_number_missing"]


def test_caption_only_table_label_is_not_reported_as_missing():
    doc = _doc([_table("1")], caption_only=["2"], body="见表 2 和表 3。")
    findings = run_checks(doc, Services(), ["numbering"])[1]
    titles = " ".join(f.title for f in _missing_reports(findings))
    assert "表 2" not in titles          # 只有表注：不算不存在
    assert "表 3" in titles              # 完全没出现过的：照常报


def test_regular_missing_table_is_still_reported():
    doc = _doc([_table("1")], caption_only=[], body="见表 2。")
    findings = run_checks(doc, Services(), ["numbering"])[1]
    titles = " ".join(f.title for f in _missing_reports(findings))
    assert "表 2" in titles


def test_caption_only_tables_default_is_empty():
    doc = PaperDoc(filename="demo.pdf", page_count=1)
    assert doc.caption_only_tables == []
