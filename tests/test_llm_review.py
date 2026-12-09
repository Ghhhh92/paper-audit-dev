"""大模型复核离线评测的测试（不访问真实模型）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from paper_audit import config, llm_review, storage
from paper_audit.checks import Services
from paper_audit.models import (Finding, Location, PaperDoc, ReviewResult, Sentence, Severity, Status,
                                Table, now_iso)
from paper_audit.review import run_checks

from .conftest import text_doc

TABLE = Table(
    label="2",
    caption="Table 2: The Transformer achieves better BLEU scores at a fraction of the training cost.",
    location=Location(page=8, bboxes=[(40, 300, 550, 420)]),
    rows=[
        ["Model", "", "EN-DE", "EN-FR", "EN-DE", "EN-FR"],
        ["GNMT + RL", "", "24.6", "39.92", "2.3", "1019"],
        ["ConvS2S", "", "25.16", "40.46", "9.6", "1018"],
    ],
    page=8,
)


def _finding(finding_id: str, status: Status, check_id: str, title: str, quote: str,
             computation: str = "") -> Finding:
    return Finding(
        id=finding_id,
        check_id=check_id,
        status=status,
        severity=Severity.MAJOR,
        reason_code="value_out_of_bounds" if check_id == "numeric_accuracy" else "superlative_contradicted",
        title=title,
        message="请核对原表。",
        computation=computation,
        location=Location(page=8, bboxes=[(230, 350, 270, 370)], quote=quote),
        evidence=[],
    )


def _write_review(root: Path) -> Path:
    folder = root / "abcdef123456"
    folder.mkdir(parents=True)
    result = ReviewResult(
        review_id="abcdef123456",
        filename="attention.pdf",
        page_count=8,
        status="done",
        created_at=now_iso(),
        findings=[
            _finding("numeric_accuracy-1", Status.CONFIRMED, "numeric_accuracy",
                     "表 2 中 BLEU 取值越界：1019", "1019", "1019 不在 0.0–100.0 范围内（BLEU）"),
            _finding("result_consistency-1", Status.SUSPECTED, "result_consistency",
                     "“在所有数据集上最优”与表 2 不符", "24.6"),
            _finding("numbering-1", Status.ADVISORY, "numbering", "图 3 在正文中没有被提及", ""),
        ],
    )
    doc = PaperDoc(
        filename="attention.pdf",
        page_count=8,
        tables=[TABLE],
        sentences=[Sentence(id="s-1", text="GNMT + RL 在 EN-DE 上的 BLEU 为 24.6。",
                            kind="body", section="", location=Location(page=8, bboxes=[(0, 0, 10, 10)]))],
    )
    storage.write_json(folder / "result.json", result.model_dump(mode="json"))
    storage.write_json(folder / "paperdoc.json", doc.model_dump(mode="json"))
    return folder


class FakeLlm:
    model = "fake-model"

    def __init__(self, verdicts: dict[str, str], fail: bool = False):
        self.verdicts = verdicts
        self.fail = fail
        self.calls = 0
        self.items: list[dict] = []

    def complete_json(self, system: str, user: str):
        self.calls += 1
        if self.fail:
            raise AssertionError("缓存命中时不应再调用大模型")
        payload = json.loads(user)
        self.items.extend(payload["findings"])
        return {"reviews": [
            {"id": item["id"], "verdict": self.verdicts.get(item["id"], "uncertain"), "reason": "测试理由"}
            for item in payload["findings"]
        ]}


def test_review_marks_downgrades_without_touching_original_result(tmp_path):
    reviews = tmp_path / "reviews"
    folder = _write_review(reviews)
    before = (folder / "result.json").read_bytes()

    labels = tmp_path / "labels"
    labels.mkdir()
    (labels / "attention.labels.json").write_text(json.dumps({
        "file": "attention.pdf",
        "findings": [{"check_id": "numeric_accuracy", "reason_code": "value_out_of_bounds",
                      "title": "表 2 中 BLEU 取值越界：1019", "verdict": "true"}],
    }, ensure_ascii=False), encoding="utf-8")

    llm = FakeLlm({"numeric_accuracy-1": "invalid", "result_consistency-1": "valid"})
    report = llm_review.run_reviews(reviews, tmp_path / "out", llm, labels_dir=labels)

    summary = report["summary"]
    assert summary["findings"] == 2                      # advisory 不参与复核
    assert summary["invalid"] == 1 and summary["valid"] == 1
    assert summary["downgrade"] == 1
    assert summary["label_true_downgraded"] == 1

    entry = next(item for item in report["papers"][0]["findings"] if item["id"] == "numeric_accuracy-1")
    assert entry["action"] == "downgrade"
    assert entry["status"] == "confirmed"
    assert (tmp_path / "out" / "llm_review.md").exists()
    assert (folder / "result.json").read_bytes() == before    # 不改动线上结果

    # 表格上下文：模型必须看到 BLEU 表注和 GNMT 行，而不是孤立的 1019
    context = next(item["table"] for item in llm.items if item["id"] == "numeric_accuracy-1")
    assert "BLEU" in context and "GNMT + RL" in context


def test_review_cache_skips_second_llm_call(tmp_path):
    reviews = tmp_path / "reviews"
    _write_review(reviews)
    first = FakeLlm({"numeric_accuracy-1": "invalid", "result_consistency-1": "valid"})
    llm_review.run_reviews(reviews, tmp_path / "out", first)
    assert first.calls == 1

    second = FakeLlm({}, fail=True)
    report = llm_review.run_reviews(reviews, tmp_path / "out", second)
    assert second.calls == 0
    assert report["summary"]["invalid"] == 1


def test_apply_only_downgrades_confirmed_and_keeps_suspected():
    """确认+invalid 才降级；疑似+invalid、确认+uncertain 都只加备注，不删除、不升级。"""
    doc = PaperDoc(filename="p.pdf", page_count=1)
    findings = [
        _finding("a", Status.CONFIRMED, "numeric_accuracy", "确认 A：1019", "1019"),
        _finding("b", Status.CONFIRMED, "numeric_accuracy", "确认 B：24.6", "24.6"),
        _finding("c", Status.SUSPECTED, "result_consistency", "疑似 C", "24.6"),
        _finding("d", Status.CONFIRMED, "numeric_accuracy", "确认 D", "39.2"),
    ]
    llm = FakeLlm({"a": "invalid", "b": "valid", "c": "invalid", "d": "uncertain"})
    changed = llm_review.apply_llm_review(doc, findings, llm, llm_review.ReviewCache(None),
                                          max_findings=10)
    assert changed == 1
    a, b, c, d = findings
    assert a.status == Status.SUSPECTED and "可能误报" in a.message
    assert a.details["llm_review"]["verdict"] == "invalid"
    assert b.status == Status.CONFIRMED and "大模型" not in b.message
    assert c.status == Status.SUSPECTED and "可能误报" in c.message
    assert d.status == Status.CONFIRMED and "上下文不足" in d.message
    assert len(findings) == 4                     # 没有任何发现项被删除


def test_apply_keeps_findings_when_llm_fails():
    doc = PaperDoc(filename="p.pdf", page_count=1)
    findings = [_finding("a", Status.CONFIRMED, "numeric_accuracy", "确认 A", "1019")]
    llm = FakeLlm({})
    llm.complete_json = lambda system, user: None      # 模拟接口不可用
    changed = llm_review.apply_llm_review(doc, findings, llm, llm_review.ReviewCache(None))
    assert changed == 0
    assert findings[0].status == Status.CONFIRMED
    assert "大模型" not in findings[0].message


def test_run_checks_applies_llm_review_when_enabled(tmp_path, monkeypatch):
    from paper_audit import review as review_module

    called = {}

    def fake_apply(doc, findings, llm, cache, **kwargs):
        called["yes"] = True
        return 0

    monkeypatch.setattr(config, "LLM_REVIEW_ENABLED", True)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(review_module, "apply_llm_review", fake_apply)
    run_checks(text_doc("Result is shown in Table 1."), Services(llm=FakeLlm({})), ["numbering"])
    assert called.get("yes")


def test_run_checks_skips_llm_review_by_default(monkeypatch):
    class RaisingLlm:
        model = "fake-model"

        def complete_json(self, system, user):
            raise AssertionError("默认不应调用大模型复核")

    monkeypatch.setattr(config, "LLM_REVIEW_ENABLED", False)
    run_checks(text_doc("Result is shown in Table 1."), Services(llm=RaisingLlm()), ["numbering"])


def test_cli_without_llm_exits_with_hint(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "LLM_BASE_URL", "")
    monkeypatch.setattr(config, "LLM_MODEL", "")
    monkeypatch.setattr(sys, "argv", ["llm_review", str(tmp_path), "--out", str(tmp_path / "out")])
    assert llm_review.main() == 2
    assert "PA_LLM_BASE_URL" in capsys.readouterr().out
