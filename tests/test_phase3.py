"""第三阶段：YAML 配置、可选 LLM、图像识别字段映射、GROBID/MinerU 后处理。"""

from __future__ import annotations

from pathlib import Path

import httpx

from paper_audit import config
from paper_audit.checks import _crossref
from paper_audit.enrich import enrich_document, fill_tables, merge_tei_references, parse_tei_references
from paper_audit.forensics import HttpForensicsClient
from paper_audit.llm import LlmClient
from paper_audit.models import Location, PaperDoc, Reference, Table


def _ref() -> Reference:
    return Reference(label="1", raw="[1] A test paper.", title="A Test Paper for Multi Source Verification",
                     authors=["Zhang, San"], year="2024", venue="Journal",
                     location=Location(page=1, bboxes=[(0, 0, 10, 10)]))


def test_yaml_check_config_is_loaded():
    assert config.load_yaml("checks.yaml")["checks"]["ai_image"]["suspect_threshold"] == 0.7
    assert config.CHECK_CONFIG["ai_image"]["suspect_threshold"] == 0.7


def test_llm_adjudicates_weak_match():
    """规则只拿到弱匹配时，让大模型在候选里裁决；模型选了第一条就升级为已核实。"""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            item = {"DOI": "10.1000/similar", "title": ["A Test Paper for Multi Source Verification"],
                    "author": [{"family": "Kim"}], "issued": {"date-parts": [[2019]]},
                    "container-title": ["Journal"]}
            return httpx.Response(200, json={"message": {"items": [item]}})
        if request.url.host == "llm.test":
            assert request.url.path.endswith("/chat/completions")
            return httpx.Response(200, json={"choices": [{"message": {"content": "{\"index\": 0}"}}]})
        raise AssertionError(f"不应请求 {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    llm = LlmClient("http://llm.test/v1", "", "test-model", http)
    result = _crossref.resolve(http, _ref(), adjudicator=llm.adjudicate_reference)

    assert result.status == "verified"
    assert result.record and result.record["DOI"] == "10.1000/similar"
    assert llm.calls == 1


def test_forensics_field_mapping_and_shared_http():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "forensics.test"
        return httpx.Response(200, json={"data": {"result": [{
            "score": 95, "label": "ai", "heatmap": "base64-heatmap", "model_version": "v1.2",
        }]}})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = HttpForensicsClient("http://forensics.test/analyze", http=http, config={
        "request": {"mode": "multipart", "file_field": "file"},
        "response": {"score_path": "data.result.0.score", "score_scale": 100,
                     "label_path": "data.result.0.label", "heatmap_path": "data.result.0.heatmap",
                     "model_version_path": "data.result.0.model_version"},
    })
    result = client.analyze(b"png-bytes")

    assert result.score == 0.95
    assert result.label == "ai" and result.heatmap_png == "base64-heatmap"
    assert result.model_version == "v1.2"


TEI = """<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><back><div><listBibl>
<biblStruct>
  <analytic><title>Attention Is All You Need</title>
    <author><persName><forename>Ashish</forename><surname>Vaswani</surname></persName></author>
  </analytic>
  <monogr><title>NeurIPS</title><imprint><date when="2017"/>
    <biblScope unit="page" from="1" to="11"/></imprint></monogr>
  <idno type="arXiv">1706.03762</idno>
</biblStruct>
</listBibl></div></back></text></TEI>"""


def test_grobid_tei_merge():
    ref = _ref()
    parsed = parse_tei_references(TEI)
    assert parsed[0]["title"] == "Attention Is All You Need"
    assert parsed[0]["authors"] == ["Vaswani A"] and parsed[0]["pages"] == "1-11"

    updated = merge_tei_references([ref], TEI)
    assert updated == 1
    assert ref.title == "Attention Is All You Need" and ref.year == "2017"
    assert ref.arxiv_id == "1706.03762"


def test_grobid_enrichment_uses_services_http(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "GROBID_URL", "http://grobid.test")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/api/processFulltextDocument")
        return httpx.Response(200, text=TEI)

    pdf = tmp_path / "demo.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    http = httpx.Client(transport=httpx.MockTransport(handler))
    doc = PaperDoc(filename="demo.pdf", page_count=1, references=[_ref()])
    notes = enrich_document(doc, pdf, http)

    assert notes["grobid"].startswith("更新 1 条")
    assert doc.references[0].title == "Attention Is All You Need"


def test_mineru_fill_missing_table_rows():
    table = Table(label="1", caption="表 1", page=2,
                  location=Location(page=2, bboxes=[(0, 0, 100, 100)]))
    content = [{"type": "table", "page_idx": 1, "table_body":
                "<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>"}]

    assert fill_tables([table], content) == 1
    assert table.rows == [["A", "B"], ["1", "2"]]
    assert table.cell_bboxes == [[None, None], [None, None]]
