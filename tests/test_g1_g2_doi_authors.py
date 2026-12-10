"""G1（DOI 比对）与 G2（作者人数）验收测试。

覆盖：
    G1-1  DOI 张冠李戴，题名 + 第一作者都对不上       → confirmed
    G1-2  DOI 张冠李戴，但只题名不同（作者相同）      → suspected（预印本/版本差异保护）
    G1-3  DOI 无法解析，但文献本身已核实存在          → to_verify（之前被 verified 分支吞掉）
    G1-4  中文文献 DOI 记录只有英文题名                → 不报（中英文保护）
    G1-5  DOI 归一化后一致（大小写/前缀差异）          → 不报
    G1-6  DOI 指向同一篇（题名相符）                   → 不报
    G1-7  DOI 异常在 weak_match 分支同样能报           → 独立于 status
    G1-8  DOI 异常在 not_found 分支同样能报            → 独立于 status
    G2-1  漏列合作者                                  → 报作者人数
    G2-2  文中写 et al.                               → 不报人数
    G2-3  解析置信度低                                → 不报人数
    G2-4  单作者                                      → 不报人数
    G2-5  人数一致                                    → 不报
"""

from __future__ import annotations

import httpx
import pytest

from paper_audit.checks import Services
from paper_audit.checks.citation_metadata import CitationMetadataCheck
from paper_audit.checks.reference_existence import ReferenceExistenceCheck
from paper_audit.models import Location, PaperDoc, Reference, Status
from paper_audit.review import run_checks

LOC = Location(page=1, bboxes=[(0, 0, 100, 10)])

DOI_A = "10.1109/CVPR.2016.90"       # 真实记录：Deep Residual Learning，第一作者 He
DOI_B = "10.1038/nature14539"        # 真实记录：Deep learning，第一作者 Bengio


def _rec(doi, title, authors, year, container="Nature", page="1-10"):
    return {"DOI": doi, "title": [title],
            "author": [{"family": f, "given": g} for f, g in authors],
            "issued": {"date-parts": [[year]]}, "container-title": [container],
            "page": page, "URL": f"https://doi.org/{doi}", "type": "journal-article"}


RECORD_A = _rec(DOI_A, "Deep Residual Learning for Image Recognition",
                [("He", "Kaiming"), ("Zhang", "Xiangyu")], 2016, "CVPR", "770-778")
RECORD_B = _rec(DOI_B, "Deep learning", [("Bengio", "Yoshua"), ("LeCun", "Yann")], 2015, "Nature", "436-444")
UNRELATED = _rec("10.1000/unrelated", "Microwave imaging of soil moisture", [("Kim", "Ho")], 2019,
                 "Remote Sensing Letters")


class FakeCrossref:
    """按 DOI 返回指定记录的模拟接口；题名检索返回 search_items。"""

    def __init__(self, by_doi: dict, search_items: list, registered: set[str] | None = None):
        self.by_doi = {k.lower(): v for k, v in by_doi.items()}
        self.search_items = search_items
        self.registered = {d.lower() for d in (registered or set())}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        from urllib.parse import unquote
        if request.url.host == "doi.org":
            doi = unquote(request.url.path).removeprefix("/api/handles/").lower()
            if doi in self.by_doi or doi in self.registered:
                return httpx.Response(200, json={"responseCode": 1, "handle": doi})
            return httpx.Response(404, json={"responseCode": 100})
        if request.url.host != "api.crossref.org":
            return httpx.Response(404)
        path = unquote(request.url.path)
        if path.startswith("/works/"):
            item = self.by_doi.get(path[len("/works/"):].lower())
            return httpx.Response(200, json={"message": item}) if item else httpx.Response(404)
        if path == "/works":
            return httpx.Response(200, json={"message": {"items": self.search_items}})
        return httpx.Response(404)


def _services(by_doi, search_items, registered=None) -> Services:
    fake = FakeCrossref(by_doi, search_items, registered)
    return Services(http=httpx.Client(transport=httpx.MockTransport(fake)))


def _ref(**kwargs) -> Reference:
    # 作者用 GB/T 写法（姓在前）：“HE K” 能被 author_surname 正确提取成 “HE”
    base = dict(label="1", raw="", authors=["HE K"], title="Deep Residual Learning",
                venue="CVPR", year="2016", pages="770-778", location=LOC)
    base.update(kwargs)
    return Reference(**base)


def _run_existence(ref: Reference, services: Services):
    """直接跑 reference_existence 的判定逻辑（绕过 doc 构造）。"""
    from paper_audit.checks._crossref import resolve
    result = resolve(services.http, ref)
    findings = []
    check = ReferenceExistenceCheck()
    mismatch = None
    from paper_audit.checks.reference_existence import _doi_mismatch
    mismatch = _doi_mismatch(ref, result)
    return result, mismatch


# ---------------------------------------------------------------------------
# G1 · DOI 张冠李戴
# ---------------------------------------------------------------------------

def test_g1_doi_points_to_another_paper_confirmed():
    """题名和第一作者都对不上，且题名检索定位到另一篇 → 确认问题。"""
    ref = _ref(doi=DOI_B, title="Deep Residual Learning for Image Recognition")
    services = _services({DOI_B: RECORD_B}, [RECORD_A, RECORD_B, UNRELATED])
    result, mismatch = _run_existence(ref, services)
    assert result.status == "verified"                     # 文献本身核实存在
    assert mismatch is not None
    assert mismatch.status == Status.CONFIRMED             # 四条件全满足
    assert "第一作者" in mismatch.computation
    # 年份差只写进计算过程，不参与 confirmed 判定
    assert "仅作参考" in mismatch.computation


def test_g1_doi_title_differs_but_author_same_is_suspected():
    """只题名不同、第一作者相同 → 疑似（预印本转正式发表的保护）。"""
    preprint = _rec("10.9999/preprint", "Convolutional Nets for Soil Moisture Mapping",
                    [("He", "Kaiming"), ("Zhang", "Xiangyu")], 2015, "arXiv", "1-10")
    ref = _ref(doi="10.9999/preprint", title="Deep Residual Learning for Image Recognition")
    services = _services({"10.9999/preprint": preprint}, [RECORD_A, preprint])
    result, mismatch = _run_existence(ref, services)
    assert mismatch is not None
    assert mismatch.status == Status.SUSPECTED             # 作者相同，不给确认
    assert "仅作参考" in mismatch.computation              # 年份差写进计算过程但不参与判定


def test_g1_doi_not_found_but_paper_verified():
    """DOI 在 Crossref 和 doi.org 都 404，但题名检索核实了文献 → 必须报待核实，且不能重复报 DOI 差异。"""
    ref = _ref(doi="10.9999/nonexistent", title="Deep Residual Learning for Image Recognition")
    services = _services({}, [RECORD_A])
    doc = PaperDoc(filename="demo.pdf", page_count=1, references=[ref])
    _, findings = run_checks(doc, services, ["reference_existence", "citation_metadata"])

    doi_findings = [f for f in findings if f.reason_code == "doi_not_found"]
    assert len(doi_findings) == 1
    assert doi_findings[0].status == Status.TO_VERIFY
    assert not [f for f in findings if f.computation.startswith("DOI：")]


def test_g1_cross_language_title_not_reported():
    """中文文献的 DOI 记录只有英文题名 → 不按题名判张冠李戴（中英文保护）。"""
    ref = _ref(doi="10.55555/zh.sim.2021.0012", title="面向血涂片分析的轻量级网络",
               authors=["王五"], year="2021", pages="101-110", venue="仿真学报")
    zh_record = _rec("10.55555/zh.sim.2021.0012", "Lightweight networks for blood smear analysis",
                     [("Wang", "Wu")], 2021, "Journal of Simulated Studies", "101-110")
    services = _services({"10.55555/zh.sim.2021.0012": zh_record}, [zh_record])
    result, mismatch = _run_existence(ref, services)
    assert mismatch is None                               # 保护生效，不误报


def test_g1_doi_subtitle_and_translation_same_work_not_reported():
    """DOI 记录 = 文中题名 + 副标题 + 英文译名，第一作者、年份一致 → 不报张冠李戴。"""
    doi = "10.5281/zenodo.23217100"
    record = _rec(
        doi,
        "错位的时间:为什么我们总是来不及:社会系统的时间错配与可控性边界 / "
        "Desynchronized Times: Why We Are Always Too Late",
        [("李", "毅芃")], 2026, "Zenodo")
    ref = _ref(doi=doi, title="错位的时间: 为什么我们总是来不及", authors=["李毅芃"],
               year="2026", venue="", pages="")
    services = _services({doi: record}, [record])
    result, mismatch = _run_existence(ref, services)

    assert result.status == "verified" and result.record["DOI"] == doi
    assert mismatch is None
    diffs = CitationMetadataCheck()._compare(ref, result.record)
    assert "题名" not in [field for field, _, _, _ in diffs]


def test_g1_same_title_prefix_but_different_author_still_reported():
    """题名开头相同但第一作者不同：不能当作同一篇，仍然报 DOI 错配。"""
    doi = "10.5281/zenodo.23217100"
    record = _rec(
        doi,
        "错位的时间:为什么我们总是来不及:社会系统的时间错配与可控性边界 / "
        "Desynchronized Times: Why We Are Always Too Late — Temporal Mismatch and the Boundary",
        [("王", "五")], 2026, "Zenodo")
    ref = _ref(doi=doi, title="错位的时间: 为什么我们总是来不及", authors=["李毅芃"],
               year="2026", venue="", pages="")
    services = _services({doi: record}, [record])
    _, mismatch = _run_existence(ref, services)

    assert mismatch is not None and mismatch.status == Status.SUSPECTED


def test_g1_doi_normalization_not_reported():
    """DOI 大小写、前缀差异归一化后一致 → 不报。"""
    from paper_audit.checks.citation_metadata import _normalize_doi
    assert _normalize_doi("https://doi.org/10.1109/CVPR.2016.90") == "10.1109/cvpr.2016.90"
    assert _normalize_doi("doi:10.1109/cvpr.2016.90") == "10.1109/cvpr.2016.90"
    assert _normalize_doi("10.1109/CVPR.2016.90.") == "10.1109/cvpr.2016.90"


def test_g1_doi_matches_title_not_reported():
    """DOI 指向的记录题名相符 → 不报。"""
    ref = _ref(doi=DOI_A, title="Deep Residual Learning for Image Recognition")
    services = _services({DOI_A: RECORD_A}, [RECORD_A])
    result, mismatch = _run_existence(ref, services)
    assert mismatch is None


def test_g1_doi_mismatch_in_not_found_branch():
    """status 是 not_found 时 DOI 异常同样要报（独立于 status 判断）。"""
    ref = _ref(doi=DOI_B, title="A Totally Different Paper About Soil Moisture")
    services = _services({DOI_B: RECORD_B}, [UNRELATED])
    result, mismatch = _run_existence(ref, services)
    assert result.status != "verified"
    assert mismatch is not None                           # 不依赖 status 是 verified


def test_g1_doi_mismatch_in_weak_match_branch():
    """status 是 weak_match 时 DOI 异常同样要报。"""
    partial = _rec("10.9999/partial", "Deep residual networks",
                   [("He", "Kaiming")], 2016, "Remote Sensing", "1-10")
    ref = _ref(doi=DOI_B, title="Deep Residual Learning for Image Recognition")
    services = _services({DOI_B: RECORD_B}, [partial, UNRELATED])
    result, mismatch = _run_existence(ref, services)
    assert result.status == "weak_match"
    assert mismatch is not None
    assert mismatch.status == Status.SUSPECTED


def test_g1_doi_mismatch_creates_finding_without_duplicate_metadata():
    """DOI 张冠李戴在 reference_existence 产生一条确认问题，citation_metadata 不再重复 DOI 字段。"""
    ref = _ref(doi=DOI_B, title="Deep Residual Learning for Image Recognition")
    services = _services({DOI_B: RECORD_B}, [RECORD_A, RECORD_B, UNRELATED])
    doc = PaperDoc(filename="demo.pdf", page_count=1, references=[ref])
    _, findings = run_checks(doc, services, ["reference_existence", "citation_metadata"])

    mismatches = [f for f in findings if f.reason_code == "doi_mismatch"]
    assert len(mismatches) == 1 and mismatches[0].status == Status.CONFIRMED
    assert not [f for f in findings if f.computation.startswith("DOI：")]


def test_g1_version_ambiguity_does_not_hide_real_mismatch():
    """同题名两个版本来自同一来源时，不能把 DOI 指向另一篇也当成版本歧义跳过。"""
    version_a = _rec("10.1109/CVPR.2016.90", "Deep Residual Learning for Image Recognition",
                     [("He", "Kaiming")], 2016, "CVPR", "770-778")
    version_b = _rec("10.1007/978-3-319-24574-4_28", "Deep Residual Learning for Image Recognition",
                     [("He", "Kaiming")], 2016, "CVPR", "1-10")
    ref = _ref(doi=DOI_B, title="Deep Residual Learning for Image Recognition", venue="CVPR")
    services = _services({DOI_B: RECORD_B}, [version_a, version_b, UNRELATED])
    result, mismatch = _run_existence(ref, services)

    assert result.status == "verified"
    assert mismatch is not None and mismatch.status == Status.CONFIRMED


def test_g1_doi_field_diff_reported_when_no_doi_record():
    """DOI 记录不可用时，citation_metadata 仍应报告文中 DOI 与采用记录不一致。"""
    from paper_audit.checks._crossref import Resolution

    record = _rec("10.1000/actual", "Deep Residual Learning for Image Recognition",
                  [("He", "Kaiming")], 2016, "CVPR", "770-778")
    ref = _ref(doi="10.1000/wrong", title="Deep Residual Learning for Image Recognition")
    diffs = CitationMetadataCheck()._compare(
        ref, record, Resolution(status="verified", record=record, doi_record=None))

    assert any(diff[0] == "DOI" and diff[3] == "major" for diff in diffs)


# ---------------------------------------------------------------------------
# G2 · 作者人数
# ---------------------------------------------------------------------------

def _compare(ref: Reference, record: dict):
    return CitationMetadataCheck()._compare(ref, record)


def test_g2_missing_coauthor_reported():
    """文中 2 人，记录 4 人 → 报作者人数（漏列合作者）。"""
    record = _rec(DOI_A, "Deep Residual Learning for Image Recognition",
                  [("He", "Kaiming"), ("Zhang", "Xiangyu"), ("Ren", "Shaoqing"), ("Sun", "Jian")],
                  2016, "CVPR", "770-778")
    ref = _ref(raw="[1] HE K, ZHANG X. Deep Residual Learning[C]//CVPR. 2016: 770-778.",
               authors=["HE K", "ZHANG X"], parse_status="parsed", confidence=0.95)
    diffs = _compare(ref, record)
    fields = [d[0] for d in diffs]
    assert "作者人数" in fields
    assert next(d for d in diffs if d[0] == "作者人数")[3] == "major"


def test_g2_et_al_not_reported():
    """文中写 et al. → 不比人数。"""
    record = _rec(DOI_A, "Deep Residual Learning for Image Recognition",
                  [("He", "Kaiming"), ("Zhang", "Xiangyu"), ("Ren", "Shaoqing")], 2016, "CVPR", "770-778")
    ref = _ref(raw="[1] HE K, ZHANG X, REN S, et al. Deep Residual Learning[C]//CVPR. 2016: 770-778.",
               authors=["HE K", "ZHANG X", "REN S"], parse_status="parsed", confidence=0.95)
    diffs = _compare(ref, record)
    assert "作者人数" not in [d[0] for d in diffs]


def test_g2_low_confidence_not_reported():
    """解析置信度低 → 不比人数（作者列表可能不完整）。"""
    record = _rec(DOI_A, "Deep Residual Learning for Image Recognition",
                  [("He", "Kaiming"), ("Zhang", "Xiangyu"), ("Ren", "Shaoqing")], 2016, "CVPR", "770-778")
    ref = _ref(raw="[1] HE K, ZHANG X. Deep Residual Learning[C]//CVPR. 2016: 770-778.",
               authors=["HE K", "ZHANG X"], parse_status="partial", confidence=0.5)
    diffs = _compare(ref, record)
    assert "作者人数" not in [d[0] for d in diffs]


def test_g2_single_author_not_reported():
    """单作者 → 不比人数（Crossref 常带 editor/translator）。"""
    record = _rec(DOI_A, "Deep Residual Learning for Image Recognition",
                  [("He", "Kaiming"), ("Zhang", "Xiangyu")], 2016, "CVPR", "770-778")
    ref = _ref(raw="[1] HE K. Deep Residual Learning[C]//CVPR. 2016: 770-778.",
               authors=["HE K"], parse_status="parsed", confidence=0.95)
    diffs = _compare(ref, record)
    assert "作者人数" not in [d[0] for d in diffs]


def test_g2_same_count_not_reported():
    """人数一致 → 不报。"""
    record = _rec(DOI_A, "Deep Residual Learning for Image Recognition",
                  [("He", "Kaiming"), ("Zhang", "Xiangyu")], 2016, "CVPR", "770-778")
    ref = _ref(raw="[1] HE K, ZHANG X. Deep Residual Learning[C]//CVPR. 2016: 770-778.",
               authors=["HE K", "ZHANG X"], parse_status="parsed", confidence=0.95)
    diffs = _compare(ref, record)
    assert "作者人数" not in [d[0] for d in diffs]
