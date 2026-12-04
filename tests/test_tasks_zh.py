"""第二阶段任务（T9–T14）验收测试，先用 skip 标记跳过。规则同 test_tasks.py：

完成某个任务时：删掉对应的 @TODO_Tn 那一行（不要修改测试内容），运行 pytest，全部通过才算完成。
如果你认为某条测试本身写错了，停下来说明理由，不要改测试去迁就代码。

任务说明见 TRAE_GUIDE.md 第二阶段；中文样例中预埋的错误见 tests/fixtures/zh/EXPECTED_zh.md。
"""

import shutil
import threading
import time
from pathlib import Path

import httpx
import pytest

from paper_audit.models import Status

from .conftest import (SAMPLE_PDF, ZH, ZH_SAMPLE_PDF, ZH_THESIS_CLEAN_PDF, ZH_THESIS_PDF, by_reason, run,
                       text_doc)
from .fake_crossref import FakeCrossref

TODO_T9 = pytest.mark.skip(reason="任务 T9 未完成：中文图表编号提及")
TODO_T10 = pytest.mark.skip(reason="任务 T10 未完成：中文数值写法")
TODO_T11 = pytest.mark.skip(reason="任务 T11 未完成：“最优”类表述")
TODO_T12 = pytest.mark.skip(reason="任务 T12 未完成：Crossref 并发与重试")
TODO_T13 = pytest.mark.skip(reason="任务 T13 未完成：上传 Word 文档")
TODO_T14 = pytest.mark.skip(reason="任务 T14 未完成：批量评测脚本")

TABLE = [["方法", "CellBench", "BloodCell"], ["ResNet", "80.4", "88.9"], ["ViT", "82.1", "92.0"],
         ["本文方法", "84.27", "91.2"]]


# ---------------------------------------------------------------------------
# T9 中文图表编号提及：复合词误报、并列写法
# ---------------------------------------------------------------------------

@TODO_T9
@pytest.mark.parametrize("text, expected", [
    ("该数据集代表3种细胞，发表2篇论文，选取视图4作为参照，地图5与意图6无关，列表7项。", []),
    ("按以下方式(1)处理，其格式(2)见式(3)。", [("equation", "3", [])]),
    ("由等式(4)可得。", [("equation", "4", [])]),
    ("Figs. 2 and 3 show the results.", [("figure", "2", []), ("figure", "3", [])]),
    ("Figures 2, 3 and 5 show the results.", [("figure", "2", []), ("figure", "3", []), ("figure", "5", [])]),
    ("Tables 1 and 2 list the data.", [("table", "1", []), ("table", "2", [])]),
    ("如图2、3所示，详见表1和2。", [("figure", "2", []), ("figure", "3", []), ("table", "1", []), ("table", "2", [])]),
    ("如图2和图3所示。", [("figure", "2", []), ("figure", "3", [])]),
    ("见图1(a)和(b)。", [("figure", "1", ["a", "b"])]),
    ("见图2-1(a)与表3.2。", [("figure", "2-1", ["a"]), ("table", "3-2", [])]),
    ("Figs. 2-4 are examples.", [("figure", "2-4", [])]),        # 区间由检查时按论文的编号方式展开，这里保留原样
    ("as shown in Fig. 1a and Table 2.", [("figure", "1", ["a"]), ("table", "2", [])]),
])
def test_t9_extract_mentions(text, expected):
    from paper_audit.checks.numbering import extract_mentions
    assert extract_mentions(text) == expected


@TODO_T9
def test_t9_no_compound_word_false_positives(zh_doc, zh_thesis_clean_doc):
    findings = run(zh_doc, "numbering", pdf=ZH_SAMPLE_PDF)
    assert [f.title for f in by_reason(findings, "figure_number_missing")] == ["正文提到的图 3 不存在"]   # 不再有 “视图4”
    assert by_reason(findings, "table_number_missing") == []                                       # 不再有 “代表3种”
    findings = run(zh_thesis_clean_doc, "numbering", pdf=ZH_THESIS_CLEAN_PDF)
    assert [f.title for f in findings if f.status == Status.CONFIRMED] == []                     # “发表2篇”“代表4类”


# ---------------------------------------------------------------------------
# T10 中文数值写法：量词、总数说法、“由……提升至……”、年份不是变化
# ---------------------------------------------------------------------------

def _numeric(*sentences):
    return run(text_doc(*sentences), "numeric_accuracy")


@TODO_T10
@pytest.mark.parametrize("sentence", [
    "在参与标注的120名人员中，专家45人（37.5%），学生30人（26.0%）。",
    "本研究共纳入受试者120例，其中男性45例（37.5%），女性30例（26.0%）。",
    "120例患者中，男性45例（37.5%），女性30例（26.0%）。",
    "受试者（n=120）中男性45例（37.5%），女性30例（26.0%）。",
])
def test_t10_zh_ratio(sentence):
    findings = by_reason(_numeric(sentence), "ratio_mismatch")
    assert [f.computation for f in findings] == ["30 / 120 × 100 = 25.0%，文中为 26.0%"]
    assert findings[0].status == Status.CONFIRMED            # 同句 “45例（37.5%）” 用同一个分母算对了


@TODO_T10
def test_t10_zh_ratio_correct_not_reported():
    assert _numeric("本研究共纳入受试者120例，其中男性45例（37.5%），女性75例（62.5%）。") == []


@TODO_T10
@pytest.mark.parametrize("sentence", [
    "共采集图像200张，其中训练集120张，测试集70张。",
    "共收集200张图像，其中120张用于训练，70张用于测试。",
])
def test_t10_zh_sum(sentence):
    findings = by_reason(_numeric(sentence), "sum_mismatch")
    assert [f.computation for f in findings] == ["120 + 70 = 190，文中总数为 200"]


@TODO_T10
def test_t10_zh_sum_correct_not_reported():
    assert _numeric("共收集200张图像，其中120张用于训练，80张用于测试。") == []


@TODO_T10
def test_t10_zh_change_you_tisheng_zhi():
    findings = by_reason(_numeric("与最强基线相比，准确率由82.1%提升至87.6%，相对提高了5.5%。"), "relative_vs_pp_mixup")
    assert len(findings) == 1 and findings[0].status == Status.CONFIRMED
    assert _numeric("准确率由82.1%提升至84.3%，提升了2.2个百分点。") == []
    assert _numeric("准确率由82.1%提升至87.6%，相对提高了6.7%。") == []


@TODO_T10
def test_t10_years_are_not_changes():
    assert _numeric("Data were collected from 2019 to 2021, an increase of 3%.") == []
    assert _numeric("数据采集时间由2019年至2021年，样本量增加了3%。") == []
    # 不带 % 的普通数值仍然核算
    findings = _numeric("Accuracy rose from 82.1 to 87.6, a relative improvement of 5.5%.")
    assert [f.reason_code for f in findings] == ["relative_vs_pp_mixup"]


@TODO_T10
def test_t10_zh_fixtures(zh_doc, zh_thesis_doc):
    for doc, pdf in ((zh_doc, ZH_SAMPLE_PDF), (zh_thesis_doc, ZH_THESIS_PDF)):
        findings = run(doc, "numeric_accuracy", pdf=pdf)
        assert {f.reason_code for f in findings} >= {"ratio_mismatch", "relative_vs_pp_mixup", "sum_mismatch",
                                                     "table_total_mismatch"}


# ---------------------------------------------------------------------------
# T11 “最优”类表述：更多说法；只点名某个数据集时只查这一列
# ---------------------------------------------------------------------------

def _superlative(sentence):
    return by_reason(run(text_doc(sentence, tables=[TABLE]), "result_consistency"), "superlative_contradicted")


@TODO_T11
@pytest.mark.parametrize("sentence", [
    "本文方法在两个数据集上均取得了最优结果。",
    "本文方法在各数据集上全面优于对比方法。",
    "本文方法在所有指标上均达到最佳。",
    "Our method achieves the best performance on all datasets.",
    "Our method is superior to all compared methods on every dataset.",
    "本文方法在BloodCell上取得了最高的准确率。",
])
def test_t11_superlative_phrases(sentence):
    assert [f.computation for f in _superlative(sentence)] == ["表 1 中 BloodCell：ViT = 92.0，本文方法 = 91.2"]


@TODO_T11
@pytest.mark.parametrize("sentence", [
    "本文方法在CellBench上取得了最优结果。",              # 只说了 CellBench，本文方法在这一列确实最高
    "Our method achieves the highest accuracy on CellBench.",
    "ViT在BloodCell上取得了最优结果。",                    # 说的不是本文方法
])
def test_t11_not_reported(sentence):
    assert _superlative(sentence) == []


# ---------------------------------------------------------------------------
# T12 Crossref 并发与重试
# ---------------------------------------------------------------------------

class SlowCrossref(FakeCrossref):
    """每个请求耗时 50 毫秒，记录同时进行的最大请求数。"""

    def __init__(self):
        super().__init__()
        self.lock = threading.Lock()
        self.inflight = self.max_inflight = 0

    def __call__(self, request):
        with self.lock:
            self.inflight += 1
            self.max_inflight = max(self.max_inflight, self.inflight)
        time.sleep(0.05)
        try:
            return super().__call__(request)
        finally:
            with self.lock:
                self.inflight -= 1


class FlakyCrossref(FakeCrossref):
    """每个网址的前 fail_times 次请求返回 429。"""

    def __init__(self, fail_times):
        super().__init__()
        self.fail_times = fail_times
        self.seen: dict[str, int] = {}

    def __call__(self, request):
        key = str(request.url)
        self.seen[key] = self.seen.get(key, 0) + 1
        if self.seen[key] <= self.fail_times:
            self.requests.append(request)
            return httpx.Response(429, headers={"Retry-After": "0"})
        return super().__call__(request)


@TODO_T12
def test_t12_resolve_all_in_parallel(sample_doc):
    from paper_audit.checks import _crossref
    fake = SlowCrossref()
    http = httpx.Client(transport=httpx.MockTransport(fake))
    results = _crossref.resolve_all(http, sample_doc.references, workers=4)
    assert set(results) == {"1", "2", "3", "4", "5", "6"}
    assert results["1"].status == "verified" and results["5"].doi_not_found
    assert fake.max_inflight >= 2


@TODO_T12
def test_t12_retry_on_429(sample_doc, monkeypatch):
    from paper_audit.checks import _crossref
    monkeypatch.setattr(_crossref.time, "sleep", lambda seconds: None)
    http = httpx.Client(transport=httpx.MockTransport(FlakyCrossref(fail_times=2)))
    assert _crossref.resolve(http, sample_doc.references[0]).status == "verified"


@TODO_T12
def test_t12_give_up_after_retries(sample_doc, monkeypatch):
    from paper_audit.checks import _crossref
    monkeypatch.setattr(_crossref.time, "sleep", lambda seconds: None)
    http = httpx.Client(transport=httpx.MockTransport(FlakyCrossref(fail_times=99)))
    result = _crossref.resolve(http, sample_doc.references[0])
    assert result.status == "error" and "429" in result.error


# ---------------------------------------------------------------------------
# T13 上传 Word 文档
# ---------------------------------------------------------------------------

@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from paper_audit import api, config
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "OFFLINE", True)
    return TestClient(api.app)


DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@TODO_T13
def test_t13_docx_upload(client, monkeypatch):
    from paper_audit import convert

    def fake_to_pdf(src, out_dir):
        dst = Path(out_dir) / "converted.pdf"
        shutil.copy(ZH_THESIS_PDF, dst)
        return dst

    monkeypatch.setattr(convert, "to_pdf", fake_to_pdf)
    resp = client.post("/api/reviews", files={"file": ("论文.docx", b"PK\x03\x04fake", DOCX_TYPE)})
    assert resp.status_code == 200
    assert resp.json()["filename"] == "论文.docx" and resp.json()["page_count"] == 3


@TODO_T13
def test_t13_rejects_other_types(client):
    resp = client.post("/api/reviews", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert resp.status_code == 400 and "PDF" in resp.json()["detail"] and "Word" in resp.json()["detail"]
    resp = client.post("/api/reviews", files={"file": ("fake.docx", b"%PDF-1.7 not a docx", DOCX_TYPE)})
    assert resp.status_code == 400 and "扩展名" in resp.json()["detail"]


@TODO_T13
def test_t13_libreoffice_missing(client, monkeypatch):
    from paper_audit import convert
    monkeypatch.setattr(convert.shutil, "which", lambda name: None)
    resp = client.post("/api/reviews", files={"file": ("论文.docx", b"PK\x03\x04fake", DOCX_TYPE)})
    assert resp.status_code == 400 and "LibreOffice" in resp.json()["detail"]


@TODO_T13
@pytest.mark.skipif(shutil.which("soffice") is None and shutil.which("libreoffice") is None,
                    reason="本机未安装 LibreOffice")
def test_t13_real_conversion(tmp_path):
    from paper_audit import convert
    from paper_audit.parser import parse_pdf
    pdf = convert.to_pdf(ZH / "zh_thesis_sample.docx", tmp_path)
    assert [f.label for f in parse_pdf(pdf).figures] == ["2-1"]


# ---------------------------------------------------------------------------
# T14 批量评测脚本
# ---------------------------------------------------------------------------

@TODO_T14
def test_t14_evaluate_fixtures():
    from paper_audit.evaluate import evaluate_paths
    rows = evaluate_paths(sorted(ZH.glob("*.pdf")))
    assert [r["file"] for r in rows] == ["zh_clean.pdf", "zh_sample.pdf", "zh_thesis_clean.pdf", "zh_thesis_full.pdf",
                                         "zh_thesis_sample.pdf"]
    full = rows[3]
    assert (full["pages"], full["figures"], full["tables"], full["equations"], full["references"]) == (16, 1, 2, 1, 5)
    assert full["error"] == "" and full["anomalies"] == []
    assert rows[1]["confirmed"] >= 4 and isinstance(rows[1]["seconds"], float)


@TODO_T14
def test_t14_anomalies_and_errors(tmp_path):
    import pymupdf

    from paper_audit.evaluate import evaluate_paths
    blank = tmp_path / "blank.pdf"
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), "hello world")
    pdf.save(blank)
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a pdf at all")
    rows = {r["file"]: r for r in evaluate_paths([blank, broken, SAMPLE_PDF])}
    assert {"未识别到参考文献", "未识别到章节标题"} <= set(rows["blank.pdf"]["anomalies"])
    assert rows["broken.pdf"]["error"] and "处理失败" in rows["broken.pdf"]["anomalies"]
    assert rows["sample_paper.pdf"]["error"] == ""                    # 一篇失败不影响其他


@TODO_T14
def test_t14_offline_and_parallel(monkeypatch):
    from paper_audit.evaluate import evaluate_paths

    def no_network(*args, **kwargs):
        raise AssertionError("离线评测不应访问网络")

    monkeypatch.setattr(httpx.Client, "send", no_network)
    paths = [SAMPLE_PDF, ZH_SAMPLE_PDF, ZH_THESIS_PDF]
    one = evaluate_paths(paths, workers=1)
    two = evaluate_paths(paths, workers=2)
    strip = lambda rows: [{k: v for k, v in r.items() if k != "seconds"} for r in rows]
    assert strip(one) == strip(two)


@TODO_T14
def test_t14_write_report(tmp_path):
    from paper_audit.evaluate import evaluate_paths, write_report
    write_report(evaluate_paths([ZH_SAMPLE_PDF]), tmp_path)
    assert {p.name for p in tmp_path.iterdir()} >= {"summary.csv", "findings.csv", "anomalies.md"}
    header = (tmp_path / "summary.csv").read_text(encoding="utf-8-sig").splitlines()[0]
    assert header.startswith("file,") and "anomalies" in header
