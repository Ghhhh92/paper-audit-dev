"""解析准确性基准的单元测试（不依赖真实 PDF）。"""

from paper_audit.models import Location, Table
from paper_audit.parse_bench import _cell_matches, evaluate_table


def _table(rows: list[list[str]]) -> Table:
    return Table(label="2", caption="Table 2: The Transformer achieves better BLEU scores at lower training cost.",
                 location=Location(page=1, bboxes=[(0, 0, 100, 100)]), rows=rows, page=1)


SPEC = {
    "label": "2",
    "caption_contains": "BLEU",
    "headers": ["BLEU", "EN-DE", "EN-FR", "Training Cost"],
    "values": ["24.6", "2.3e19"],
}


def test_complete_table_passes():
    table = _table([
        ["Model", "BLEU", "", "Training Cost (FLOPs)", ""],
        ["", "EN-DE", "EN-FR", "EN-DE", "EN-FR"],
        ["GNMT + RL", "24.6", "39.92", "2.3 × 10^19", "1.4 × 10^20"],
    ])
    assert evaluate_table(table, SPEC) == []


def test_broken_table_reports_missing_header_and_value():
    table = _table([
        ["Model", "", "EN-DE", "EN-FR"],
        ["GNMT + RL", "", "24.6", "39.92"],
        ["", "", "2.3", "1019"],
    ])
    failures = evaluate_table(table, SPEC)
    assert any("表头缺少 'BLEU'" in failure for failure in failures)
    assert any("数值缺少 '2.3e19'" in failure for failure in failures)


def test_scientific_notation_variants_match():
    assert _cell_matches("2.3 × 10^19", "2.3e19")
    assert _cell_matches("2.3 · 10^19", "2.3e19")
    assert _cell_matches("2.3e19", "2.3e19")
    assert not _cell_matches("1019", "2.3e19")
