"""第三阶段任务（T15–T17）验收测试，先用 skip 标记跳过。规则同 test_tasks.py：

完成某个任务时：删掉对应的 @TODO_Tn 那一行（不要修改测试内容），运行 pytest，全部通过才算完成。
如果你认为某条测试本身写错了，停下来说明理由，不要改测试去迁就代码。

任务说明见 TRAE_GUIDE.md 第 4.3 节。
"""

import csv
import json
from pathlib import Path

import httpx
import pytest

from .conftest import SAMPLE_PDF, ZH_SAMPLE_PDF

TODO_T15 = pytest.mark.skip(reason="任务 T15 未完成：公开论文语料下载")
TODO_T16 = pytest.mark.skip(reason="任务 T16 未完成：人工标注与准确率统计")
TODO_T17 = pytest.mark.skip(reason="任务 T17 未完成：解析结果缓存")

PDF_BYTES = SAMPLE_PDF.read_bytes()


# ---------------------------------------------------------------------------
# T15 公开论文语料下载
# ---------------------------------------------------------------------------

def _manifest(tmp_path: Path, rows: list[dict]) -> Path:
    path = tmp_path / "sources.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "url", "lang", "venue", "note"])
        writer.writeheader()
        writer.writerows(rows)
    return path


def _fake_http(calls: list[str]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        path = request.url.path
        if path.endswith("/ok.pdf"):
            return httpx.Response(200, content=PDF_BYTES, headers={"content-type": "application/pdf"})
        if path.endswith("/page.html"):
            return httpx.Response(200, content=b"<html>login required</html>", headers={"content-type": "text/html"})
        if path.endswith("/big.pdf"):
            return httpx.Response(200, content=b"%PDF-1.7" + b"0" * (3 * 1024 * 1024))
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


@TODO_T15
def test_t15_download_statuses(tmp_path):
    from paper_audit.corpus import download_corpus
    manifest = _manifest(tmp_path, [
        {"id": "p1", "url": "https://example.org/ok.pdf", "lang": "en", "venue": "arXiv", "note": ""},
        {"id": "p2", "url": "https://example.org/page.html", "lang": "zh", "venue": "某学报", "note": ""},
        {"id": "p3", "url": "https://example.org/big.pdf", "lang": "zh", "venue": "某学报", "note": ""},
        {"id": "p4", "url": "https://example.org/missing.pdf", "lang": "en", "venue": "x", "note": ""},
    ])
    calls: list[str] = []
    out = tmp_path / "pdfs"
    rows = download_corpus(manifest, out, http=_fake_http(calls), max_mb=2)
    status = {r["id"]: r["status"] for r in rows}
    assert status["p1"] == "ok" and status["p2"] == "not_pdf" and status["p3"] == "too_large"
    assert status["p4"].startswith("error") and "404" in status["p4"]
    assert (out / "p1.pdf").read_bytes() == PDF_BYTES
    assert not (out / "p2.pdf").exists() and not (out / "p3.pdf").exists()
    saved = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    entry = next(r for r in saved if r["id"] == "p1")
    assert len(entry["sha256"]) == 64 and entry["bytes"] == len(PDF_BYTES) and entry["lang"] == "en"


@TODO_T15
def test_t15_skip_existing(tmp_path):
    from paper_audit.corpus import download_corpus
    manifest = _manifest(tmp_path, [{"id": "p1", "url": "https://example.org/ok.pdf", "lang": "en",
                                      "venue": "arXiv", "note": ""}])
    calls: list[str] = []
    out = tmp_path / "pdfs"
    download_corpus(manifest, out, http=_fake_http(calls))
    rows = download_corpus(manifest, out, http=_fake_http(calls))
    assert len(calls) == 1 and rows[0]["status"] == "skipped"


@TODO_T15
def test_t15_example_sources_file():
    path = Path(__file__).resolve().parent.parent / "corpus" / "sources.example.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
    assert len(rows) >= 10 and {r["lang"] for r in rows} == {"zh", "en"}
    assert all(r["url"].startswith("https://") and r["id"] for r in rows)
    assert len({r["id"] for r in rows}) == len(rows)


# ---------------------------------------------------------------------------
# T16 人工标注与准确率统计
# ---------------------------------------------------------------------------

def _findings_csv(tmp_path: Path) -> Path:
    path = tmp_path / "findings.csv"
    rows = [
        {"file": "a.pdf", "check_id": "numbering", "status": "confirmed", "reason_code": "figure_number_missing",
         "title": "正文提到的图 8 不存在", "page": "9"},
        {"file": "a.pdf", "check_id": "numbering", "status": "advisory", "reason_code": "reference_not_cited",
         "title": "参考文献 [35] 在正文中没有被引用", "page": "11"},
        {"file": "a.pdf", "check_id": "numeric_accuracy", "status": "suspected", "reason_code": "table_number_malformed",
         "title": "表 7 “三特征 / VH” 的 “08630” 格式异常", "page": "9"},
        {"file": "b.pdf", "check_id": "numbering", "status": "not_assessable", "reason_code": "offline",
         "title": "离线模式", "page": ""},
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path


@TODO_T16
def test_t16_label_templates(tmp_path):
    from paper_audit.benchmark import make_label_templates
    out = tmp_path / "labels"
    make_label_templates(_findings_csv(tmp_path), out)
    data = json.loads((out / "a.labels.json").read_text(encoding="utf-8"))
    assert [item["title"] for item in data["findings"]] == [
        "正文提到的图 8 不存在", "参考文献 [35] 在正文中没有被引用", "表 7 “三特征 / VH” 的 “08630” 格式异常"]
    assert all(item["verdict"] == "" for item in data["findings"]) and data["missed"] == []
    assert not (out / "b.labels.json").exists()          # 只有“无法评估”的论文不生成模板


@TODO_T16
def test_t16_score(tmp_path):
    from paper_audit.benchmark import make_label_templates, score, write_benchmark
    out = tmp_path / "labels"
    make_label_templates(_findings_csv(tmp_path), out)
    path = out / "a.labels.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["findings"][0]["verdict"] = "false"      # 图 8 其实存在：误报
    data["findings"][1]["verdict"] = "false"      # [35] 是作者简介：误报
    data["findings"][2]["verdict"] = "true"
    data["missed"] = [{"reason_code": "text_table_mismatch", "page": "3", "note": "摘要 85.3 与表 1 不符"}]
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    result = score(out)
    assert result["overall"] == {"true": 1, "false": 2, "unlabeled": 0, "missed": 1,
                                 "precision": pytest.approx(1 / 3), "recall": pytest.approx(1 / 2)}
    assert result["by_reason"]["figure_number_missing"]["precision"] == 0
    assert result["by_reason"]["text_table_mismatch"]["missed"] == 1
    write_benchmark(result, tmp_path / "benchmark.md")
    text = (tmp_path / "benchmark.md").read_text(encoding="utf-8")
    assert "figure_number_missing" in text and "33.3%" in text


@TODO_T16
def test_t16_unlabeled_counted_separately(tmp_path):
    from paper_audit.benchmark import make_label_templates, score
    out = tmp_path / "labels"
    make_label_templates(_findings_csv(tmp_path), out)
    result = score(out)
    assert result["overall"]["unlabeled"] == 3 and result["overall"]["precision"] is None


# ---------------------------------------------------------------------------
# T17 解析结果缓存
# ---------------------------------------------------------------------------

@TODO_T17
def test_t17_cache_hit_and_invalidation(tmp_path, monkeypatch):
    from paper_audit import cache
    from paper_audit.parser import parse_pdf as real_parse

    calls = []

    def counting(path, *args, **kwargs):
        calls.append(Path(path).name)
        return real_parse(path, *args, **kwargs)

    monkeypatch.setattr(cache, "parse_pdf", counting)
    first = cache.parse_cached(ZH_SAMPLE_PDF, tmp_path)
    second = cache.parse_cached(ZH_SAMPLE_PDF, tmp_path)
    assert calls == ["zh_sample.pdf"]
    assert second.model_dump() == first.model_dump()
    monkeypatch.setattr(cache, "PARSER_VERSION", "test-new-version")
    cache.parse_cached(ZH_SAMPLE_PDF, tmp_path)
    assert len(calls) == 2


@TODO_T17
def test_t17_evaluate_uses_cache(tmp_path, monkeypatch):
    from paper_audit import cache, evaluate
    calls = []
    real = cache.parse_pdf

    def counting(path, *args, **kwargs):
        calls.append(Path(path).name)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(cache, "parse_pdf", counting)
    rows1 = evaluate.evaluate_paths([ZH_SAMPLE_PDF], cache_dir=tmp_path)
    rows2 = evaluate.evaluate_paths([ZH_SAMPLE_PDF], cache_dir=tmp_path)
    assert calls == ["zh_sample.pdf"]
    strip = lambda rows: [{k: v for k, v in r.items() if k != "seconds"} for r in rows]
    assert strip(rows1) == strip(rows2)
