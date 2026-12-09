"""表格结构重建：连接符窄列、跨列表头、上标科学计数法。

用合成页面验证算法本身，不需要真实的论文 PDF；
另外检查普通表格（sample_paper）的解析结果没有被重建逻辑改动。
"""

from __future__ import annotations

import pymupdf

from paper_audit.parser.table_structure import _merge_fragment_columns, rebuild_table_grid

COLUMNS = [(45, 150), (150, 175), (175, 240), (240, 315), (315, 340),
           (340, 345), (345, 395), (395, 420), (420, 425), (425, 470)]


class _Row:
    def __init__(self, bbox, cells):
        self.bbox = bbox
        self.cells = cells


class _RawTable:
    """rebuild_table_grid 只用到 bbox、rows[].cells、rows[].bbox 和 extract()。"""

    def __init__(self, bbox, rows, texts):
        self.bbox = bbox
        self.rows = rows
        self._texts = texts

    def extract(self):
        return self._texts


def _synthetic_table():
    """模拟 Attention 表 2：10 个检测列（含两个 “·” 碎片列）、跨列 BLEU/Training Cost 表头、上标指数。"""
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=220)
    page.insert_text((225, 90), "BLEU", fontsize=10)
    page.insert_text((320, 90), "Training Cost (FLOPs)", fontsize=10)
    page.insert_text((50, 104), "Model", fontsize=10)
    page.insert_text((180, 117), "EN-DE", fontsize=10)
    page.insert_text((260, 117), "EN-FR", fontsize=10)
    page.insert_text((330, 117), "EN-DE", fontsize=10)
    page.insert_text((410, 117), "EN-FR", fontsize=10)
    page.insert_text((50, 132), "M1", fontsize=10)
    page.insert_text((190, 132), "24.6", fontsize=10)
    page.insert_text((265, 132), "39.9", fontsize=10)
    page.insert_text((325, 132), "2.3 · 10", fontsize=10)
    page.insert_text((362, 129), "19", fontsize=6)
    page.insert_text((405, 132), "1.4 · 10", fontsize=10)
    page.insert_text((442, 129), "20", fontsize=6)
    rows = [
        _Row((45, 96, 470, 106), [(x0, 96, x1, 106) for x0, x1 in COLUMNS]),
        _Row((45, 108, 470, 120), [(x0, 108, x1, 120) for x0, x1 in COLUMNS]),
        _Row((45, 122, 470, 136), [(x0, 122, x1, 136) for x0, x1 in COLUMNS]),
    ]
    texts = [
        ["Model", "", "", "", "", "", "", "", "", ""],
        ["", "", "EN-DE", "EN-FR", "EN", "-", "DE", "EN", "-", "FR"],
        ["M1", "", "24.6", "39.9", "2.3", "·", "1019", "1.4", "·", "1020"],
    ]
    return doc, page, _RawTable((45, 96, 470, 136), rows, texts)


def test_merge_fragment_columns():
    columns = [(0, 100), (100, 120), (120, 140), (140, 160), (160, 165), (165, 190)]
    texts = [["A", "B"], ["C", "D"], ["E", "F"], ["G", "H"], ["-", "·"], ["I", "J"]]
    groups, merged = _merge_fragment_columns(columns, texts)
    assert merged is True
    assert groups == [[0], [1], [2], [3, 4, 5]]


def test_narrow_x_column_is_not_connector():
    columns = [(0, 100), (100, 105), (105, 200)]
    texts = [["Method", ""], ["x", "x"], ["Name", ""]]
    groups, merged = _merge_fragment_columns(columns, texts)
    assert merged is False
    assert groups == [[0], [1], [2]]


def test_rebuild_recovers_headers_and_scientific_notation():
    doc, page, raw = _synthetic_table()
    try:
        grid = rebuild_table_grid(raw, page)
        assert grid is not None
        assert grid.rows[0] == ["Model", "BLEU", "BLEU",
                                "Training Cost (FLOPs)", "Training Cost (FLOPs)"]
        assert grid.rows[1] == ["", "EN-DE", "EN-FR", "EN-DE", "EN-FR"]
        assert grid.rows[2] == ["M1", "24.6", "39.9", "2.3e19", "1.4e20"]
        assert len(grid.cell_bboxes) == 3 and all(len(row) == 5 for row in grid.cell_bboxes)
        assert grid.cell_bboxes[0][1] is not None          # 补回的表头也有 bbox，可用于高亮
    finally:
        doc.close()


def test_plain_table_keeps_original_rows(sample_doc):
    """普通三线表不满足重建条件，parse 结果应与改动前一致。"""
    assert sample_doc.tables[0].rows[0] == ["Method", "CellBench", "BloodCell"]
    assert sample_doc.tables[0].rows[3] == ["Ours", "84.27", "91.2"]
    assert sample_doc.tables[1].rows[0] == ["Split", "Normal", "Abnormal"]
