"""真实论文回归测试：《雷达学报》2024 年 JR23105（CC BY 4.0，见 fixtures/real/README.md）。

用户在这篇论文上发现的问题（第四轮）：
- 第 11 页“作 者 简 介”排在左栏参考文献 [21] 之后、右栏 [22]–[28] 之前（阅读顺序），
  参考文献区在作者简介处结束，[22]–[28] 被当成正文，误报 7 条“正文引用了不存在的文献编号”；
- 解析一篇要 100 秒左右：第 9 页图 9 由约 4.3 万个矢量小点组成，PyMuPDF 2.x 的 find_tables
  默认启用的版面模型和图形聚类在这一页上极慢；
- 9 张表中有 4 张没识别（同页多表、中英双语多行表注、三线表、表格紧贴表注），
  表格内容被当成正文，派生出“正文 0.0014 与表 7 不一致”“在平均实际虚警率上最优与表 6 不符”等误报。

后面几组是这些修复对应规则的小测试（用构造的数据）。
"""

import time
from pathlib import Path

import pytest

from paper_audit.models import Line, Status
from paper_audit.parser.layout import DENSE_DRAWINGS, _band_breaks, _Frag, _grid_clusters, _Row
from paper_audit.parser.regions import mark_regions

from .conftest import FIXTURES, run, text_doc

REAL_RADAR_PDF = FIXTURES / "real" / "zh_radar_JR23105.pdf"


@pytest.fixture(scope="module")
def real_radar():
    from paper_audit.parser import parse_pdf
    started = time.perf_counter()
    doc = parse_pdf(REAL_RADAR_PDF)
    return doc, time.perf_counter() - started


# ---------------------------------------------------------------------------
# 整篇论文
# ---------------------------------------------------------------------------

def test_all_28_references_found(real_radar):
    doc, _ = real_radar
    assert [r.label for r in doc.references] == [str(i) for i in range(1, 29)]
    assert not any("博士生" in r.raw or "责任编辑" in r.raw for r in doc.references)
    ref21 = next(r for r in doc.references if r.label == "21")
    assert "Bi-" in ref21.raw and "LSTM" in ref21.raw          # [21] 跨栏的后半段接回来了
    assert any(ln.kind == "back" and "崔国龙" in ln.text for ln in doc.lines())


def test_figures_and_tables(real_radar):
    doc, _ = real_radar
    assert [f.label for f in doc.figures] == [str(i) for i in range(1, 10)]
    assert [t.label for t in doc.tables] == [str(i) for i in range(1, 10)]
    assert all(t.rows for t in doc.tables), [(t.label, len(t.rows)) for t in doc.tables]
    table7 = next(t for t in doc.tables if t.label == "7")
    assert table7.rows[0] == ["检测器名称", "HH", "HV", "VV", "VH"]
    assert ["三特征", "0.6465", "0.8620", "0.5848", "08630"] in table7.rows
    table9 = next(t for t in doc.tables if t.label == "9")
    assert table9.rows[1] == ["MFF", "0.0004", "0.9870"]


def test_sentence_across_page_break_and_table(real_radar):
    # 第 6 页右栏末尾 “同时，MFF的” 接第 7 页 “平均检测概率为0.9870……”，中间隔着通栏的表 1、表 2 和表注
    doc, _ = real_radar
    assert any(s.text.startswith("同时，MFF的平均检测概率为0.9870") for s in doc.sentences)
    assert not any("注：对于3个序列" in s.text for s in doc.sentences)    # 表注 “注：…” 属于表格


def test_only_the_misprint_is_reported(real_radar):
    from paper_audit.checks import Services
    from paper_audit.review import run_checks
    doc, _ = real_radar
    runs, findings = run_checks(doc, Services(http=None, forensics=None, pdf_path=REAL_RADAR_PDF))
    reported = [(f.reason_code, f.title) for f in findings if f.status != Status.NOT_ASSESSABLE]
    assert reported == [("table_number_malformed", "表 7 “三特征 / VH” 的 “08630” 格式异常，疑似应为 0.8630")]
    summary = {r.check_id: r.summary for r in runs}
    assert "比对 2 个正文结果数值" in summary["result_consistency"]       # 正文数值确实与表格比对过


def test_parse_is_fast(real_radar):
    import pymupdf
    _, seconds = real_radar
    with pymupdf.open(REAL_RADAR_PDF) as pdf:
        assert len(pdf[8].get_drawings()) > DENSE_DRAWINGS       # 第 9 页是“密集页”
    assert seconds < 40, f"解析用了 {seconds:.1f} 秒（修复前约 100 秒，修复后约 7 秒）"


# ---------------------------------------------------------------------------
# 阅读顺序：双栏页中部分区
# ---------------------------------------------------------------------------

def _row(text: str, x0: float, y0: float, x1: float, size: float = 8.0) -> _Row:
    return _Row(frags=[_Frag(text=text, bbox=(x0, y0, x1, y0 + size + 1), size=size, bold=False)])


def _cols(rows: list[_Row], mid: float = 297.0):
    from paper_audit.parser.layout import _column_of
    return [(r, _column_of(r.bbox, mid)) for r in rows]


def test_band_break_at_in_column_bio_heading():
    # 上半页双栏参考文献；“作 者 简 介” 居中在左栏上方，右栏同一高度是空白；下半页双栏作者简介
    rows = [_row(f"[{i}] ref", 52, 80 + 20 * i, 286) for i in range(1, 6)] \
        + [_row(f"[{i}] ref", 309, 80 + 20 * (i - 5), 542) for i in range(6, 11)] \
        + [_row("作 者 简 介", 143, 220, 201, 10.5)] \
        + [_row("汪 翔，博士生，主要研究方向为…", 53, 240, 285, 9), _row("臧传飞，硕士生，主要研究方向为…", 310, 240, 541, 9)]
    cols = _cols(rows)
    assert _band_breaks(cols, 100, 250) == [220]


def test_no_band_break_for_ordinary_section_heading():
    # 栏内的普通章节标题（“3 实验”）即使另一栏同一高度恰好空白，也不切分：只认“作者简介”一类文末标题
    rows = [_row("正文", 52, 80 + 20 * i, 286) for i in range(5)] \
        + [_row("正文", 309, 80 + 20 * i, 542) for i in range(5)] \
        + [_row("3 实验", 52, 190, 100, 10.5)] \
        + [_row("正文", 52, 210, 286), _row("正文", 309, 210, 542)]
    assert _band_breaks(_cols(rows), 80, 220) == []


def test_slightly_overflowing_line_is_not_a_separator():
    # 左栏某行超出中线 10 pt（被判为跨栏），但右栏同一高度有行：不是分隔
    rows = [_row("左栏", 52, 80 + 20 * i, 286) for i in range(6)] \
        + [_row("右栏", 309, 80 + 20 * i, 542) for i in range(6)] \
        + [_row("左栏超出中线的一行", 52, 300, 310)] \
        + [_row("右栏", 320, 300, 542)] \
        + [_row("左栏", 52, 320, 286), _row("右栏", 309, 320, 542)]
    assert _band_breaks(_cols(rows), 80, 330) == []


def test_references_resume_after_misplaced_bios():
    # 版面顺序乱了时的兜底：作者简介之后又出现编号接续的 [n]，回到参考文献区
    def line(text, block, size=8.0, bold=False):
        return Line(text=text, page=1, bbox=(50, 100 + block * 12, 280, 110 + block * 12), block=block,
                    size=size, bold=bold)
    lines = [line("参 考 文 献", 0, 10.5, True), line("[1] 甲. 论文一[J]. 期刊, 2020.", 1),
             line("[2] 乙. 论文二[J]. 期刊, 2021.", 2), line("作 者 简 介", 3, 10.5, True),
             line("汪 翔，博士生，主要研究方向为雷达目标检测。", 4, 9.0),
             line("[3] 丙. 论文三[J]. 期刊, 2022.", 5), line("[4] 丁. 论文四[J]. 期刊, 2023.", 6),
             line("[7] 不接续的编号不算", 7, 9.0)]
    mark_regions(lines, 10.5)
    assert [ln.kind for ln in lines] == ["heading", "references", "references", "back", "back",
                                         "references", "references", "references"]


# ---------------------------------------------------------------------------
# 密集矢量图形、表格
# ---------------------------------------------------------------------------

def test_grid_clusters_groups_dense_dots():
    import pymupdf
    dots = [pymupdf.Rect(x, y, x + 1, y + 1) for x in range(100, 200, 2) for y in range(100, 160, 2)]   # 一团散点
    far = [pymupdf.Rect(400, 400, 401, 401), pymupdf.Rect(402, 400, 403, 401)]                            # 另一团
    clusters = sorted(_grid_clusters(dots + far), key=lambda r: r.x0)
    assert len(clusters) == 2
    assert clusters[0] == pymupdf.Rect(100, 100, 199, 159)


def test_find_tables_wrapper_disables_layout_model():
    import inspect
    import pymupdf
    from paper_audit.parser import objects
    calls = {}

    class FakePage:
        def find_tables(self, **kwargs):
            calls.update(kwargs)
            return type("T", (), {"tables": []})()

    dense = [{"rect": pymupdf.Rect(0, 0, 1, 1)}] * (DENSE_DRAWINGS + 1) + [{"rect": pymupdf.Rect(0, 0, 200, 0.5)}]
    objects.find_tables(FakePage(), dense, clip=(0, 0, 10, 10))
    params = set(inspect.signature(pymupdf.table.find_tables).parameters)
    if "use_layout" in params:
        assert calls["use_layout"] is False
    if "paths" in params:
        assert len(calls["paths"]) == 1                         # 只把长线条交给表格检测
    assert calls["clip"] == (0, 0, 10, 10)


def test_misprinted_cell_not_used_in_comparison():
    rows = [["方法", "VH"], ["MFF", "1.0000"], ["三特征", "08630"], ["支持向量机", "0.7761"]]
    doc = text_doc("所提MFF检测器在VH上的检测概率最高。", tables=[rows])
    findings = run(doc, "result_consistency")
    assert [f.reason_code for f in findings if f.status != Status.NOT_ASSESSABLE] == []


def test_comparison_uses_table_named_in_sentence():
    # 表 1、表 2 都有“平均实际虚警率”列和本文方法行；句子说的是表 1，不应拿表 2 去比
    t1 = [["检测器", "平均实际虚警率"], ["MFF", "0.0004"], ["变体1", "0.0005"]]
    t2 = [["融合方法", "平均实际虚警率"], ["本文方法", "0.0004"], ["特征串接", "0.0003"]]
    doc = text_doc("从表1可以看到，本文方法的平均实际虚警率为0.0004，低于其他两个变体检测器。", tables=[t1, t2])
    findings = run(doc, "result_consistency")
    assert [f.title for f in findings if f.status != Status.NOT_ASSESSABLE] == []
