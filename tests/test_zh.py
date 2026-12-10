"""中文论文支持：解析（期刊双栏、Word 学位论文、完整论文结构）、GB/T 7714 参考文献、中文文献核验策略、
结果一致性的中文写法、按章编号。预埋的错误见 fixtures/zh/EXPECTED_zh.md。"""

import pytest

from urllib.parse import unquote

from paper_audit.checks import Services
from paper_audit.models import Figure, Location, Reference, Status
from paper_audit.parser import author_surname, canonical_label, expand_citation, parse_reference
from paper_audit.parser.references import split_authors
from paper_audit.parser.text import normalize_text, tighten_cjk_spaces

from .conftest import ZH_SAMPLE_PDF, ZH_THESIS_PDF, by_reason, run, text_doc
from .fake_crossref import HANDLE_ONLY_DOI, fake_http

LOC = Location(page=1)


# ---------------------------------------------------------------------------
# 解析：中文期刊（xelatex 双栏）
# ---------------------------------------------------------------------------

def test_zh_journal_structure(zh_doc):
    assert zh_doc.title == "基于轻量注意力的细胞图像鲁棒分类方法"
    assert [ln.text for ln in zh_doc.lines("heading")] == [
        "0 引言", "1 方法", "1.1 数据", "1.2 模型", "2 实验结果", "3 结论", "参考文献"]


def test_zh_abstract_label_removed_and_short_last_line_kept(zh_doc):
    # “摘要” 与正文之间没有冒号；摘要末行 “5.5%。” 很短，只落在左半页，仍属于摘要
    abstract = [s.text for s in zh_doc.sentences if s.kind == "abstract"]
    assert abstract == ["提出一种用于细胞图像分类的轻量注意力网络。",
                        "在CellBench数据集上，本文方法的准确率达到85.3%，在所有数据集上均优于对比方法。",
                        "与最强基线相比，准确率由82.1%提升至87.6%，相对提高了5.5%。"]
    assert not any("关键词" in s.text for s in zh_doc.sentences)


def test_zh_citations_across_line_break(zh_doc):
    # “[1‑2]” 用的是不换行连字符（U+2011），并且在 “[1-” 处折行
    assert [c.labels for c in zh_doc.citations] == [["1", "2"], ["3"], ["4"], ["5", "7"], ["3"]]


def test_zh_sentences_have_no_spaces_at_line_breaks(zh_doc):
    texts = [s.text for s in zh_doc.sentences]
    assert "示例图像见图1(a)和图1(b)。" in texts
    assert "在参与标注的120名人员中，专家45人（37.5%），学生30人（26.0%）。" in texts


def test_zh_objects(zh_doc):
    assert [(f.label, f.subfigures) for f in zh_doc.figures] == [("1", ["a", "b"]), ("2", ["a", "b", "c", "d"])]
    assert [t.label for t in zh_doc.tables] == ["1", "2"]
    assert zh_doc.tables[0].rows[3] == ["本文方法", "84.27", "91.2"]
    assert zh_doc.tables[1].rows[0] == ["划分", "正常", "异常"]
    assert [e.label for e in zh_doc.equations] == ["1"]
    texts = " ".join(s.text for s in zh_doc.sentences)
    assert "训练 70 50" not in texts and "训练70 50" not in texts       # 表格行不是句子


def test_zh_gbt_references(zh_doc):
    refs = {r.label: r for r in zh_doc.references}
    assert len(refs) == 6
    r1 = refs["1"]
    assert (r1.doc_type, r1.authors, r1.title, r1.year, r1.pages) == (
        "C", ["HE K", "ZHANG X", "REN S"], "Deep residual learning for image recognition", "2016", "770-778")
    assert r1.venue == "Proceedings of the IEEE Conference on Computer Vision and Pattern Recognition"
    r3 = refs["3"]
    assert (r3.doc_type, r3.title, r3.venue, r3.volume, r3.issue, r3.pages) == (
        "J", "Deep learning", "Nature", "521", "7553", "436-444")
    assert r3.doi == "10.1038/nature14539"                 # DOI 在 “10.1038/ na-” 处折行
    r5 = refs["5"]
    assert (r5.authors, r5.title, r5.venue) == (["张三", "李四"], "显微图像分类方法综述", "虚构学报")
    r6 = refs["6"]
    assert (r6.doc_type, r6.title, r6.venue, r6.year) == ("M", "机器学习", "清华大学出版社", "2016")


# ---------------------------------------------------------------------------
# 解析：Word 导出的学位论文
# ---------------------------------------------------------------------------

def test_thesis_headings_and_numbered_objects(zh_thesis_doc):
    assert [ln.text for ln in zh_thesis_doc.lines("heading")] == [
        "摘 要", "第1章 绪论", "1.1 研究背景", "第2章 研究方法", "2.1 数据集", "2.2 模型结构", "第3章 实验结果",
        "第4章 总结与展望", "参考文献"]
    assert [(f.label, f.subfigures) for f in zh_thesis_doc.figures] == [("2-1", ["a", "b"])]
    assert [(t.label, len(t.rows)) for t in zh_thesis_doc.tables] == [("3-1", 4), ("3-2", 4)]
    assert [e.label for e in zh_thesis_doc.equations] == ["2-1"]


def test_thesis_superscript_citations(zh_thesis_doc):
    # Word 的上标引用在 PDF 中是单独的文本块，要并回所在行
    assert [c.labels for c in zh_thesis_doc.citations] == [["1", "2"], ["3"], ["4"], ["5", "7"]]
    assert "自动显微图像分析已成为生物学研究的重要工具[1-2]。" in [s.text for s in zh_thesis_doc.sentences]


# ---------------------------------------------------------------------------
# 解析：完整学位论文结构（封面、目录、页眉页脚、跨页句子）
# ---------------------------------------------------------------------------

def test_full_thesis_title_not_cover_words(zh_thesis_full_doc):
    assert zh_thesis_full_doc.title == "基于轻量注意力的细胞图像分类研究"


def test_full_thesis_running_headers_removed(zh_thesis_full_doc):
    headings = [ln.text for ln in zh_thesis_full_doc.lines("heading")]
    assert headings.count("第1章 绪论") == 1                         # 页眉 “第1章 绪论” 不算标题
    assert headings.count("第4章 总结与展望") == 1                   # 只有一页的章节：页眉靠位置识别
    assert not any(ln.size < 10 for ln in zh_thesis_full_doc.lines())   # 页眉页脚（9 磅）全部去掉
    assert not any("基于轻量注意力" in s.text for s in zh_thesis_full_doc.sentences)


def test_full_thesis_toc_is_not_headings_or_captions(zh_thesis_full_doc):
    assert [f.label for f in zh_thesis_full_doc.figures] == ["2-1"]
    assert zh_thesis_full_doc.figures[0].location.page == 8          # 不是目录页上的 “图2-1 显微图像示例……3”
    assert [(t.label, t.page) for t in zh_thesis_full_doc.tables] == [("3-1", 11), ("3-2", 12)]
    toc = [ln for ln in zh_thesis_full_doc.lines() if "....." in ln.text]
    assert toc and all(ln.kind == "front" for ln in toc)


def test_full_thesis_sentence_across_pages(zh_thesis_full_doc):
    texts = [s.text for s in zh_thesis_full_doc.sentences]
    assert "与基线相比，本文方法在CellBench上的准确率由82.1%提升至84.3%，提升了2.2个百分点。" in texts
    assert sum(s.kind == "abstract" for s in zh_thesis_full_doc.sentences) == 4    # 中英文摘要


def test_full_thesis_no_false_positives(zh_thesis_full_doc):
    """内容没有错误的完整学位论文：除了模拟数据本身带来的两项，不应报告任何问题。"""
    from paper_audit.review import run_checks

    class Forensics:
        def detect(self, png):
            return 0.1

    http, _ = fake_http()
    services = Services(http=http, forensics=Forensics(), pdf_path=ZH_THESIS_PDF)
    _, findings = run_checks(zh_thesis_full_doc, services)
    reported = [(f.reason_code, f.title) for f in findings if f.reason_code != "metadata_mismatch"]
    assert reported == []


# ---------------------------------------------------------------------------
# 文字与参考文献工具
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name, surname", [
    ("K. He", "He"), ("Kaiming He", "He"), ("HE K", "HE"), ("He K", "He"), ("LECUN Y", "LECUN"),
    ("HE Kaiming", "HE"), ("He, K.", "He"), ("van der Maaten L", "van der Maaten"), ("张三", "张三"),
    ("WU JH", "WU"),
])
def test_author_surname(name, surname):
    assert author_surname(name) == surname


@pytest.mark.parametrize("text, authors", [
    ("K. He, X. Zhang, S. Ren, and J. Sun", ["K. He", "X. Zhang", "S. Ren", "J. Sun"]),
    ("He, K., Zhang, X., & Sun, J.", ["He, K.", "Zhang, X.", "Sun, J."]),
    ("HE K, ZHANG X, REN S, et al", ["HE K", "ZHANG X", "REN S"]),
    ("张三，李四，王五，等", ["张三", "李四", "王五"]),
])
def test_split_authors(text, authors):
    assert split_authors(text) == authors


def test_parse_gbt_thesis_and_chinese_journal():
    d = parse_reference("[7] 王五. 基于深度学习的细胞图像分类研究[D]. 杭州: 浙江大学, 2020.", "7", LOC)
    assert (d.doc_type, d.authors, d.title, d.venue, d.year) == ("D", ["王五"], "基于深度学习的细胞图像分类研究", "浙江大学", "2020")
    j = parse_reference("[8] 赵六, 钱七. 轻量网络综述[J]. 计算机学报, 2021, 44(5): 1001-1020.", "8", LOC)
    assert (j.doc_type, j.title, j.venue, j.volume, j.issue, j.pages) == ("J", "轻量网络综述", "计算机学报", "44", "5", "1001-1020")


def test_text_normalization():
    assert normalize_text("［1‑3］，ｎ＝１２０，５０％") == "[1-3]，n=120，50%"
    assert tighten_cjk_spaces("共 120 名 受试者，在 CellBench 上") == "共120名 受试者，在CellBench上"
    assert tighten_cjk_spaces("1.1 研究背景") == "1.1 研究背景"
    assert canonical_label("2.1") == canonical_label("2-1") == canonical_label("2–1") == "2-1"
    assert expand_citation("1~3，5") == ["1", "2", "3", "5"]


# ---------------------------------------------------------------------------
# 参考文献核验：中文文献与 Crossref 覆盖不到的类型
# ---------------------------------------------------------------------------

def test_zh_reference_existence(zh_doc):
    http, _ = fake_http()
    findings = run(zh_doc, "reference_existence", Services(http=http), pdf=ZH_SAMPLE_PDF)
    by_label = {f.title.split("[")[1].split("]")[0]: f for f in findings}
    assert set(by_label) == {"5", "6"}                    # [1]–[4] 英文文献按 GB/T 格式也能核实
    assert (by_label["5"].status, by_label["5"].reason_code) == (Status.TO_VERIFY, "doi_not_found")
    assert (by_label["6"].status, by_label["6"].reason_code) == (Status.NOT_ASSESSABLE, "cjk_not_supported")
    # 自动数据库覆盖不到时，必须给人工核验入口，而不是只说“查不到”
    labels = {item.label for item in by_label["6"].evidence}
    assert {"中国知网", "万方", "Google Scholar", "百度学术"} <= labels
    assert "Google Scholar" in {item.label for item in by_label["5"].evidence}


def test_ancient_reference_manual_links_use_book_title():
    """古籍题名解析成“作者, 年份”时，人工检索词应取《》里的书名。"""
    from paper_audit.checks.reference_existence import _manual_query, _search_links

    ref = Reference(label="1", title="吕肃高修, 张雄图纂, 1747",
                    raw="[1]乾隆《长沙府志》卷22《驿传》. 吕肃高修, 张雄图纂, 1747.",
                    location=LOC)
    assert _manual_query(ref) == "长沙府志"
    links = _search_links(ref)
    assert {"中国知网", "万方", "Google Scholar", "百度学术"} <= {item.label for item in links}
    assert all("长沙府志" in unquote(item.url or "") for item in links)


def test_zh_reference_metadata_uses_surname(zh_doc):
    http, _ = fake_http()
    findings = run(zh_doc, "citation_metadata", Services(http=http), pdf=ZH_SAMPLE_PDF)
    assert [f.computation for f in findings] == ["第一作者：文中 LECUN，记录 Bengio"]   # 不是 “文中 Y”


def _ref_doc(raw: str):
    doc = text_doc("占位。")
    doc.references = [parse_reference(raw, "1", LOC)]
    return doc


def test_doi_registered_outside_crossref():
    doc = _ref_doc(f"[1] 孙八. 模拟期刊论文[J]. 模拟学报, 2020, 3(1): 1-9. DOI: {HANDLE_ONLY_DOI}.")
    http, fake = fake_http()
    findings = run(doc, "reference_existence", Services(http=http))
    assert [(f.status, f.reason_code) for f in findings] == [(Status.NOT_ASSESSABLE, "doi_not_in_crossref")]
    assert any(r.url.host == "doi.org" for r in fake.requests)


def test_chinese_reference_with_english_crossref_record():
    doc = _ref_doc("[1] 王五, 赵六. 面向血涂片分析的轻量网络[J]. 模拟研究学报, 2021, 8(2): 101-110. "
                   "DOI: 10.55555/zh.sim.2021.0012.")
    http, _ = fake_http()
    assert run(doc, "reference_existence", Services(http=http)) == []
    assert run(doc, "citation_metadata", Services(http=http)) == []       # 中文题名、姓名不与英文记录比较


def test_uncovered_type_not_reported_as_to_verify():
    doc = _ref_doc("[1] SMITH J. Imaginary handbook of microscopy[M]. Oxford: Imaginary Press, 2019.")
    http, _ = fake_http()
    findings = run(doc, "reference_existence", Services(http=http))
    assert [(f.status, f.reason_code) for f in findings] == [(Status.NOT_ASSESSABLE, "type_not_supported")]


# ---------------------------------------------------------------------------
# 结果一致性：中文语序、方法归属、分别为、提升量
# ---------------------------------------------------------------------------

TABLE = [["方法", "CellBench", "BloodCell"], ["ResNet", "80.4", "88.9"], ["ViT", "82.1", "92.0"],
         ["本文方法", "84.27", "91.2"]]


def _consistency(*sentences):
    return by_reason(run(text_doc(*sentences, tables=[TABLE]), "result_consistency"), "text_table_mismatch")


def test_zh_column_before_number():
    assert _consistency("本文方法在CellBench上的准确率为84.27%，在BloodCell上为91.2%。") == []
    found = _consistency("本文方法在CellBench上的准确率为84.27%，在BloodCell上为90.2%。")
    assert [f.computation for f in found] == ["表 1 中 本文方法 / BloodCell = 91.2，文中为 90.2%"]


def test_context_clause_and_respectively():
    assert _consistency("在CellBench数据集上，本文方法的准确率达到84.3%。") == []
    assert _consistency("本文方法在CellBench和BloodCell上的准确率分别为84.27%和91.2%。") == []
    assert _consistency("Our method achieves 84.27% and 91.2% on CellBench and BloodCell, respectively.") == []
    found = _consistency("本文方法在CellBench和BloodCell上的准确率分别为84.27%和92.2%。")
    assert [f.title for f in found] == ["正文中的 92.2% 与表 1 “本文方法 / BloodCell” 的 91.2 不一致"]


def test_baseline_numbers_attributed_to_baseline_rows():
    assert _consistency("我们比较了ResNet，它在CellBench上的准确率为80.4%。") == []
    found = _consistency("ResNet在CellBench上的准确率为81.4%，本文方法为84.27%。")
    assert [f.computation for f in found] == ["表 1 中 ResNet / CellBench = 80.4，文中为 81.4%"]


def test_deltas_are_not_compared():
    assert _consistency("本文方法在CellBench上比ResNet提高了3.87%，相对提升了4.8%。") == []
    assert _consistency("On CellBench, our method improves over ResNet by 3.9%.") == []


# ---------------------------------------------------------------------------
# 编号：按章编号与区间
# ---------------------------------------------------------------------------

def test_thesis_numbering_multilevel(zh_thesis_doc):
    findings = run(zh_thesis_doc, "numbering", pdf=ZH_THESIS_PDF)
    assert [f.title for f in by_reason(findings, "figure_number_missing")] == ["正文提到的图 3-2 不存在"]
    assert by_reason(findings, "equation_number_missing") == []
    assert [f.title for f in by_reason(findings, "table_not_mentioned")] == ["表 3-2 在正文中没有被提及"]


def test_figure_range_expanded():
    figs = [Figure(label=str(i), caption=f"Figure {i}", location=LOC) for i in (1, 2, 3)]
    findings = run(text_doc("Figs. 1-3 show examples.", figures=figs), "numbering")
    assert findings == []
    findings = run(text_doc("Figs. 2-4 show examples.", figures=figs), "numbering")
    assert [f.title for f in by_reason(findings, "figure_number_missing")] == ["正文提到的图 4 不存在"]
