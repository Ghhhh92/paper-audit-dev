"""任务验收测试。每个任务一组，先用 skip 标记跳过。

完成某个任务时：删掉对应的 @TODO_Tn 那一行（不要修改测试内容），运行 pytest，全部通过才算完成。
如果你认为某条测试本身写错了，停下来说明理由，不要改测试去迁就代码。

样例论文中预埋的错误见 tests/fixtures/EXPECTED.md。
"""

import pytest

from paper_audit.checks import Services
from paper_audit.models import Severity, Status

from .conftest import CLEAN_PDF, SAMPLE_PDF, by_reason, run
from .fake_crossref import fake_http

TODO_T1 = pytest.mark.skip(reason="任务 T1 未完成：百分点与相对变化")
TODO_T2 = pytest.mark.skip(reason="任务 T2 未完成：各部分之和与总数")
TODO_T3 = pytest.mark.skip(reason="任务 T3 未完成：图、表、公式编号")
TODO_T4 = pytest.mark.skip(reason="任务 T4 未完成：表格内容与合计")
TODO_T5 = pytest.mark.skip(reason="任务 T5 未完成：参考文献真实性")
TODO_T6 = pytest.mark.skip(reason="任务 T6 未完成：引用信息准确性")
TODO_T7 = pytest.mark.skip(reason="任务 T7 未完成：图片是否疑似 AI 生成")
TODO_T8 = pytest.mark.skip(reason="任务 T8 未完成：实验结果前后一致性")


# ---------------------------------------------------------------------------
# T1 百分点与相对变化（numeric_accuracy）
# 样例：“Accuracy improves from 82.1% to 87.6%, a relative improvement of 5.5%” ——5.5 是百分点差，相对提高应为 6.70%
# ---------------------------------------------------------------------------

@TODO_T1
def test_t1_relative_vs_pp(sample_doc):
    found = by_reason(run(sample_doc, "numeric_accuracy"), "relative_vs_pp_mixup")
    assert len(found) == 1
    f = found[0]
    assert f.status == Status.CONFIRMED and f.severity == Severity.MAJOR
    assert "5.5" in f.computation and "6.70" in f.computation
    assert f.location and f.location.page == 1


@TODO_T1
def test_t1_correct_pp_not_reported(clean_doc):
    # 干净论文写的是 “an improvement of 2.2 percentage points”，84.3 − 82.1 = 2.2，正确
    findings = run(clean_doc, "numeric_accuracy", pdf=CLEAN_PDF)
    assert not [f for f in findings if f.reason_code in ("relative_vs_pp_mixup", "change_mismatch")]


# ---------------------------------------------------------------------------
# T2 各部分之和与总数（numeric_accuracy）
# 样例：“A total of 200 images were collected, of which 120 … and 70 …” ——120 + 70 = 190 ≠ 200
# ---------------------------------------------------------------------------

@TODO_T2
def test_t2_sum_mismatch(sample_doc):
    found = by_reason(run(sample_doc, "numeric_accuracy"), "sum_mismatch")
    assert len(found) == 1
    f = found[0]
    assert f.status == Status.SUSPECTED          # 列举可能不完整，只能到“疑似”
    assert "190" in f.computation and "200" in f.computation


# ---------------------------------------------------------------------------
# T3 图、表、公式编号（parser + numbering）
# 样例：提到了不存在的图 3、子图 2e、公式 (2)；表 2 从未被提及
# ---------------------------------------------------------------------------

@TODO_T3
def test_t3_parser_objects(sample_doc):
    assert [f.label for f in sample_doc.figures] == ["1", "2"]
    assert sample_doc.figures[0].subfigures == ["a", "b"]
    assert sample_doc.figures[1].subfigures == ["a", "b", "c", "d"]
    assert [t.label for t in sample_doc.tables] == ["1", "2"]
    assert [e.label for e in sample_doc.equations] == ["1"]
    assert all(f.location.bboxes for f in sample_doc.figures)


@TODO_T3
def test_t3_numbering_objects(sample_doc):
    findings = run(sample_doc, "numbering")
    fig = by_reason(findings, "figure_number_missing")
    assert len(fig) == 1 and "图 3" in fig[0].title and fig[0].status == Status.CONFIRMED
    sub = by_reason(findings, "subfigure_missing")
    assert len(sub) == 1 and "图 2" in sub[0].title and "e" in sub[0].title
    eq = by_reason(findings, "equation_number_missing")
    assert len(eq) == 1 and "(2)" in eq[0].title
    tab = by_reason(findings, "table_not_mentioned")
    assert len(tab) == 1 and "表 2" in tab[0].title and tab[0].status == Status.ADVISORY
    assert not by_reason(findings, "table_number_missing")
    assert not by_reason(findings, "figure_not_mentioned")
    for f in fig + sub + eq:
        assert f.location and f.location.bboxes


# ---------------------------------------------------------------------------
# T4 表格内容与合计（parser + numeric_accuracy）
# 样例：表 2 Abnormal 列 50 + 30 = 80，合计行写 85
# ---------------------------------------------------------------------------

@TODO_T4
def test_t4_table_rows(sample_doc):
    t1, t2 = sample_doc.tables
    assert t1.rows == [["Method", "CellBench", "BloodCell"], ["ResNet", "80.4", "88.9"], ["ViT", "82.1", "92.0"],
                       ["Ours", "84.27", "91.2"]]
    assert t2.rows == [["Split", "Normal", "Abnormal"], ["Train", "70", "50"], ["Test", "40", "30"],
                       ["Total", "110", "85"]]
    assert t1.page == 1


@TODO_T4
def test_t4_table_total(sample_doc):
    found = by_reason(run(sample_doc, "numeric_accuracy"), "table_total_mismatch")
    assert len(found) == 1                       # Normal 列 70 + 40 = 110 是对的
    f = found[0]
    assert f.status == Status.CONFIRMED and "Abnormal" in f.title and "表 2" in f.title
    assert "80" in f.computation and "85" in f.computation
    assert f.location and f.location.bboxes


# ---------------------------------------------------------------------------
# T5 参考文献真实性（reference_existence，模拟 Crossref）
# ---------------------------------------------------------------------------

@TODO_T5
def test_t5_reference_existence(sample_doc):
    http, fake = fake_http()
    findings = run(sample_doc, "reference_existence", Services(http=http))
    to_verify = [f for f in findings if f.status == Status.TO_VERIFY]
    assert [f.title for f in to_verify] == ["参考文献 [5] 待核实"]
    assert to_verify[0].reason_code == "doi_not_found" and to_verify[0].severity == Severity.MAJOR
    assert "不等于" in to_verify[0].message           # 必须说明“查不到不等于不存在”
    assert to_verify[0].location and to_verify[0].location.bboxes
    assert fake.requests                               # 确实通过 services.http 发出了请求


@TODO_T5
def test_t5_offline(sample_doc):
    findings = run(sample_doc, "reference_existence", Services(http=None))
    assert [f.status for f in findings] == [Status.NOT_ASSESSABLE]
    assert findings[0].reason_code == "offline"


# ---------------------------------------------------------------------------
# T6 引用信息准确性（citation_metadata，模拟 Crossref）
# 模拟记录中 [3] 的第一作者是 Bengio，文中写的是 LeCun
# ---------------------------------------------------------------------------

@TODO_T6
def test_t6_citation_metadata(sample_doc):
    http, _ = fake_http()
    findings = run(sample_doc, "citation_metadata", Services(http=http))
    lecun = [f for f in findings if "[3]" in f.title]
    assert len(lecun) == 1
    assert lecun[0].reason_code == "metadata_mismatch" and lecun[0].severity == Severity.MAJOR
    assert lecun[0].status == Status.SUSPECTED
    assert "Bengio" in lecun[0].computation and "LeCun" in lecun[0].computation
    assert not [f for f in findings if "[1]" in f.title]      # [1] 与记录一致
    assert not [f for f in findings if "[5]" in f.title]      # [5] 没有核实到记录，不比对


@TODO_T6
def test_t6_offline(sample_doc):
    findings = run(sample_doc, "citation_metadata", Services(http=None))
    assert [f.reason_code for f in findings] == ["offline"]


# ---------------------------------------------------------------------------
# T7 图片是否疑似 AI 生成（ai_image，依赖 T3；接口用模拟客户端）
# 样例：图 1 是显微照片（适用），图 2 是柱状图（不适用）
# ---------------------------------------------------------------------------

class FakeForensics:
    def __init__(self, score: float):
        self.score = score
        self.calls = 0

    def detect(self, png_bytes: bytes) -> float:
        assert png_bytes.startswith(b"\x89PNG"), "送检的应是 PNG 图片"
        self.calls += 1
        return self.score


@TODO_T7
def test_t7_suspected(sample_doc):
    client = FakeForensics(0.95)
    findings = run(sample_doc, "ai_image", Services(forensics=client, pdf_path=SAMPLE_PDF))
    suspected = by_reason(findings, "ai_generated_suspected")
    assert suspected and all(f.status == Status.SUSPECTED for f in suspected)
    assert all("图 1" in f.title for f in suspected)
    assert not [f for f in findings if "图 2" in f.title]     # 柱状图不送检
    assert "0.95" in suspected[0].computation
    assert suspected[0].location and suspected[0].location.page == 2


@TODO_T7
def test_t7_low_score_and_not_configured(sample_doc):
    low = run(sample_doc, "ai_image", Services(forensics=FakeForensics(0.1), pdf_path=SAMPLE_PDF))
    assert not by_reason(low, "ai_generated_suspected")
    none = run(sample_doc, "ai_image", Services(forensics=None, pdf_path=SAMPLE_PDF))
    assert [f.reason_code for f in none] == ["forensics_not_configured"]


# ---------------------------------------------------------------------------
# T8 实验结果前后一致性（result_consistency，依赖 T4）
# 样例：摘要和结论写 85.3%，表 1 Ours / CellBench 为 84.27；“在所有数据集上最优”，但 BloodCell 上 ViT 92.0 > 91.2
# ---------------------------------------------------------------------------

@TODO_T8
def test_t8_text_table_mismatch(sample_doc):
    findings = run(sample_doc, "result_consistency")
    mismatch = by_reason(findings, "text_table_mismatch")
    assert mismatch and all(f.status == Status.SUSPECTED for f in mismatch)
    assert all("85.3" in f.title and "84.27" in f.title for f in mismatch)
    assert not [f for f in mismatch if "91.2" in f.title]      # 正文 “91.2% on BloodCell” 与表格一致


@TODO_T8
def test_t8_superlative(sample_doc):
    found = by_reason(run(sample_doc, "result_consistency"), "superlative_contradicted")
    assert len(found) == 1 and found[0].status == Status.SUSPECTED
    assert "ViT" in found[0].title and "BloodCell" in found[0].title
