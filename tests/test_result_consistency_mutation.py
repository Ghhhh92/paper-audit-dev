"""实验结果前后一致性的变异测试。

用 clean_paper.pdf（所有数字都自洽）作为基线，分别改表格、改正文、改基线数值，
确认 result_consistency 能发现人为引入的错误，而不是只对预埋错误的样例有效。
"""

from __future__ import annotations

from pathlib import Path

import pymupdf

from paper_audit.checks import Services
from paper_audit.parser import parse_pdf
from paper_audit.review import run_checks

CLEAN = Path(__file__).parent / "fixtures" / "clean_paper.pdf"


def _consistency(path: Path):
    doc = parse_pdf(path, ocr=False)
    _, findings = run_checks(doc, Services(pdf_path=path), ["result_consistency"])
    return doc, findings


def _replace_word(source: Path, target: Path, page_no: int, text: str, new_text: str, choose):
    """只替换一个词，保留表格线；choose(rect) 用来在多个同名数字中选目标。"""
    pdf = pymupdf.open(source)
    page = pdf[page_no - 1]
    hits = [rect for rect in page.search_for(text) if choose(rect)]
    assert len(hits) == 1, f"预期 1 处 {text}，实际 {len(hits)} 处"
    rect = hits[0]
    span = next((span for block in page.get_text("dict")["blocks"]
                 for line in block.get("lines", []) for span in line.get("spans", [])
                 if text in span["text"] and pymupdf.Rect(span["bbox"]).intersects(rect)), None)
    page.add_redact_annot(rect + (-1, -1, 1, 1), fill=(1, 1, 1))
    page.apply_redactions(graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    size, origin = (span["size"], span["origin"]) if span else (8, (rect.x0, rect.y1 - 1))
    page.insert_text((rect.x0, origin[1]), new_text, fontsize=size, fontname="helv")
    pdf.save(target)
    pdf.close()


def _inside(cell: pymupdf.Rect):
    """数字的中心落在单元格内。"""
    return lambda rect: cell.contains(pymupdf.Point((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2))


def test_clean_paper_result_consistency_is_clean():
    _, findings = _consistency(CLEAN)
    assert not [f for f in findings if f.reason_code in ("text_table_mismatch", "superlative_contradicted")]


def test_mutated_table_value_is_detected(tmp_path):
    """把 Ours/CellBench 从 84.27 改成 74.27：摘要、正文、结论都应报不一致。"""
    doc, _ = _consistency(CLEAN)
    table = doc.tables[0]
    cell = pymupdf.Rect(table.cell_bboxes[3][1])
    target = tmp_path / "mutated-table.pdf"
    _replace_word(CLEAN, target, table.page or 1, "84.27", "74.27", _inside(cell))

    mutated, findings = _consistency(target)
    assert mutated.tables[0].rows[3] == ["Ours", "74.27", "91.2"]
    mismatches = [f for f in findings if f.reason_code == "text_table_mismatch"]
    assert len(mismatches) == 3
    assert all("74.27" in f.title for f in mismatches)
    # 74.27 低于 ResNet 的 80.4，正文“在所有数据集上最优”也应被推翻
    assert any(f.reason_code == "superlative_contradicted" for f in findings)


def test_mutated_body_number_is_detected(tmp_path):
    """只改正文（表格仍是 84.27）：正文的 94.27 应被找出，摘要/结论不受影响。"""
    doc, _ = _consistency(CLEAN)
    table = doc.tables[0]
    target = tmp_path / "mutated-body.pdf"
    # 正文中的 84.27 在左栏（x < 200），表格中的在右栏
    _replace_word(CLEAN, target, table.page or 1, "84.27", "94.27", lambda rect: rect.x0 < 200)

    _, findings = _consistency(target)
    mismatches = [f for f in findings if f.reason_code == "text_table_mismatch"]
    assert len(mismatches) == 1
    assert "94.27" in mismatches[0].title and "84.27" in mismatches[0].title


def test_mutated_baseline_breaks_best_claim(tmp_path):
    """把 ViT/BloodCell 从 90.5 改成 92.0：正文“所有数据集上最优”与表格矛盾。"""
    doc, _ = _consistency(CLEAN)
    table = doc.tables[0]
    cell = pymupdf.Rect(table.cell_bboxes[2][2])
    target = tmp_path / "mutated-baseline.pdf"
    _replace_word(CLEAN, target, table.page or 1, "90.5", "92.0", _inside(cell))

    _, findings = _consistency(target)
    assert any(f.reason_code == "superlative_contradicted" for f in findings)
