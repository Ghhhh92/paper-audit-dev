"""第九轮：关闭大模型复核时暴露的参考文献解析与引用信息误报回归测试。"""

from __future__ import annotations

from paper_audit.checks._crossref import (_record_authors, _score, _surnames_equivalent,
                                         _title_match_score)
from paper_audit.checks.citation_metadata import CitationMetadataCheck, _pages_from_raw
from paper_audit.models import Location, Reference
from paper_audit.parser.references import parse_reference, split_authors
from paper_audit.sources.base import SourceError
from paper_audit.sources.providers import Arxiv

LOC = Location(page=1, bboxes=[(0, 0, 100, 10)])


def _ref(**kwargs) -> Reference:
    base = dict(label="1", raw="", authors=["Doe, J."], title="A complete title",
                venue="Journal of Simulated Studies", year="2020", pages="10-20", location=LOC)
    base.update(kwargs)
    return Reference(**base)


# ---------------------------------------------------------------------------
# 参考文献解析
# ---------------------------------------------------------------------------

def test_acl_year_segment_is_not_title():
    raw = ("Alan Akbik, Duncan Blythe, and Roland Vollgraf. 2018. Contextual string embeddings "
           "for sequence labeling. In Proceedings of the 27th International Conference on "
           "Computational Linguistics, pages 1638–1649.")
    ref = parse_reference(raw, "1", LOC)
    assert ref.title == "Contextual string embeddings for sequence labeling"
    assert ref.venue.startswith("Proceedings of the 27th")
    assert ref.year == "2018"
    assert ref.pages == "1638-1649"
    assert ref.authors == ["Alan Akbik", "Duncan Blythe", "Roland Vollgraf"]


def test_ieee_quoted_title_and_no_author_webpage():
    raw = ("A. Tamkin, M. Brundage, J. Clark, and D. Ganguli, “Understanding the Capabilities, "
           "Limitations, and Societal Impact of Large Language Models,”Feb. 2021.")
    ref = parse_reference(raw, "1", LOC)
    assert ref.title == "Understanding the Capabilities, Limitations, and Societal Impact of Large Language Models"
    assert ref.authors == ["A. Tamkin", "M. Brundage", "J. Clark", "D. Ganguli"]
    assert ref.venue == ""
    assert ref.year == "2021"

    web = parse_reference("“Introducing the new Bing.”https://www.bing.com/new.", "2", LOC)
    assert web.title == "Introducing the new Bing"
    assert web.authors == []
    assert web.venue == ""


def test_ieee_quoted_title_with_venue_and_pages():
    raw = ("M. Mitchell, S. Wu, A. Zaldivar, P. Barnes, L. Vasserman, B. Hutchinson, E. Spitzer, "
           "I. D. Raji, and T. Gebru, “Model Cards for Model Reporting,”in Proceedings of the "
           "Conference on Fairness, Accountability, and Transparency, pp. 220–229, Jan. 2019.")
    ref = parse_reference(raw, "1", LOC)
    assert ref.title == "Model Cards for Model Reporting"
    assert ref.venue == "Proceedings of the Conference on Fairness, Accountability, and Transparency"
    assert ref.pages == "220-229"
    assert ref.year == "2019"


def test_corr_abs_extracts_arxiv_id_and_apa_authors():
    raw = ("Bell, S., Upchurch, P., Snavely, N., and Bala, K. Material recognition in the wild "
           "with the materials in context database. CoRR, abs/1412.0623v5, 2014.")
    ref = parse_reference(raw, "1", LOC)
    assert ref.arxiv_id == "1412.0623"
    assert ref.title == "Material recognition in the wild with the materials in context database"
    assert ref.authors == ["Bell, S.", "Upchurch, P.", "Snavely, N.", "Bala, K."]


def test_apa_author_formats_ellipsis_pairs_unicode_and_conjunction():
    assert split_authors("Berkovich-Ohana, A., Brown, W. K., Giommi, F., …Amaro, A.") == [
        "Berkovich-Ohana, A.", "Brown, W. K.", "Giommi, F.", "Amaro, A."]
    assert split_authors("Graves, Alex, Mohamed, Abdel-rahman, and Hinton, Geoffrey") == [
        "Graves, Alex", "Mohamed, Abdel-rahman", "Hinton, Geoffrey"]
    assert split_authors("Lyu, S and Simoncelli, E P.") == ["Lyu, S", "Simoncelli, E P."]
    assert split_authors("G¨ulc¸ehre, C¸ aglar and Bengio, Yoshua") == [
        "G¨ulc¸ehre, C¸ aglar", "Bengio, Yoshua"]
    assert len(split_authors(
        "Russakovsky, Olga, Deng, Jia, Su, Hao, Krause, Jonathan, Satheesh, Sanjeev, Ma, Sean, "
        "Huang, Zhiheng, Karpathy, Andrej, Khosla, Aditya, Bernstein, Michael, Berg, Alexander C., "
        "and Fei-Fei, Li.")) == 12
    assert split_authors(
        "Cheng, C., Cheung, M. W. L., Montasem, A., & International Network of Well Being Studies.")[-1] == (
        "International Network of Well Being Studies")


def test_apa_tail_volume_issue_pages_and_question_title():
    ref = parse_reference(
        "Berkovich-Ohana, A., Brown, W. K., …Amaro, A. (2024). Pattern theory of selflessness: "
        "How meditation may transform the self-pattern. Mindfulness, 15(8), 2114− 2140.", "1", LOC)
    assert (ref.volume, ref.issue, ref.pages) == ("15", "8", "2114-2140")

    question = parse_reference(
        "Binda, D. D., Greco, C. M., & Morone, N. E. (2022). What are adverse events in mindfulness "
        "meditation? Global Advances in Health and Medicine, 11, Article 2164957X221096640.", "2", LOC)
    assert question.title == "What are adverse events in mindfulness meditation?"
    assert question.venue == "Global Advances in Health and Medicine"
    assert question.pages == "2164957X221096640"

    subtitle = parse_reference(
        "Xin, S. F., Wang, Y. X., Sheng, L. (2020). Impact of social changes and birth cohort on "
        "anxiety in adolescents in mainland China (1992-2017). A cross-temporal meta-analysis. "
        "Children and Youth Services Review. 116, 105159", "3", LOC)
    assert subtitle.title.endswith("A cross-temporal meta-analysis")
    assert subtitle.venue == "Children and Youth Services Review"
    assert subtitle.pages == "105159"


def test_apa_advance_online_venue_and_editor_book_venue():
    ref = parse_reference(
        "Hariyanto. (2025). Buddhist epistemology and critical thinking. Human Arenas, "
        "Advance online publication. https://doi.org/10.1007/s42087-025-00508-8", "1", LOC)
    assert ref.venue == "Human Arenas"
    assert ref.authors == ["Hariyanto"]

    chapter = parse_reference(
        "LeCun, Y., Bottou, L., Orr, G., and Muller, K. Efficient backprop. In Orr, G. and K., "
        "Muller (eds.), Neural Networks: Tricks of the trade. Springer, 1998b.", "2", LOC)
    assert chapter.title == "Efficient backprop"
    assert chapter.venue == "Neural Networks: Tricks of the trade"


def test_chinese_gbt_author_cut_and_doi_space():
    raw = ("[14]乔冬菊,王良友,谢文军,等.2010—2022年浙江省台州市居民恶性肿瘤死亡趋势分析[J]."
           "中国慢性病预防与控制,2024,32(04):314-317.DOI:10.16386/j.cjpccd. issn.1004-6194.2024.04.017.")
    ref = parse_reference(raw, "14", LOC)
    assert ref.authors == ["乔冬菊", "王良友", "谢文军"]
    assert ref.title == "2010—2022年浙江省台州市居民恶性肿瘤死亡趋势分析"
    assert ref.doi == "10.16386/j.cjpccd.issn.1004-6194.2024.04.017"
    assert (ref.volume, ref.issue, ref.pages) == ("32", "04", "314-317")


# ---------------------------------------------------------------------------
# 引用信息比对
# ---------------------------------------------------------------------------

def test_record_years_accept_online_first_and_print_year():
    record = {"issued": {"date-parts": [[2021]]}, "published-print": {"date-parts": [[2023]]}}
    ref = _ref(year="2023")
    assert CitationMetadataCheck()._compare(ref, record) == []


def test_venue_aliases_and_preprint_are_not_reported():
    ref = _ref(venue="CVPR", title="Deep Residual Learning for Image Recognition",
               authors=["HE K"], year="2016", pages="770-778")
    record = {"title": ["Deep Residual Learning for Image Recognition"],
              "container-title": ["IEEE/CVF Conference on Computer Vision and Pattern Recognition"],
              "author": [{"family": "He"}], "issued": {"date-parts": [[2016]]}, "page": "770-778"}
    assert CitationMetadataCheck()._compare(ref, record) == []

    preprint_ref = _ref(venue="CoRR", title="Deep Residual Learning for Image Recognition",
                        authors=["HE K"], year="2016", pages="")
    preprint_record = {"title": ["Deep Residual Learning for Image Recognition"],
                       "container-title": ["arXiv"], "author": [{"family": "He"}],
                       "issued": {"date-parts": [[2015]]}, "page": ""}
    assert CitationMetadataCheck()._compare(preprint_ref, preprint_record) == []


def test_surname_variants_institution_author_and_page_start():
    assert _surnames_equivalent("Abdul Manan, H.", "Manan")
    assert _surnames_equivalent("De Filippi, E.", "Filippi")
    assert _surnames_equivalent("Hölzel, B. K.", "Holzel")
    assert _surnames_equivalent("van der Velden, A.", "Velden")
    assert _record_authors({"author": [{"name": "International Network of Well Being Studies"}]}) == [
        "International Network of Well Being Studies"]

    ref = _ref(authors=["Robinson, W. S."], title="Ecological correlations", year="1950",
               venue="American Sociology Review", pages="351-357")
    record = {"title": ["Ecological correlations"], "author": [{"family": "Robinson"}],
              "container-title": ["American Sociology Review"],
              "issued": {"date-parts": [[1950]]}, "page": "351"}
    assert CitationMetadataCheck()._compare(ref, record) == []


def test_pages_from_raw_ignores_doi_and_title_year_range():
    raw = ("Gao, S. (2019). Recent changes in narcissism of Chinese youth: A cross-temporal "
           "meta-analysis, 2008–2017. Personality and Individual Differences, 148, 62–66. "
           "https://doi.org/10.1007/s42087-025-00508-8")
    assert _pages_from_raw(raw) == "62-66"
    assert _pages_from_raw("Hariyanto. (2025). A title. https://doi.org/10.1007/s42087-025-00508-8") == ""


def test_full_name_comma_list_is_not_split_into_pairs():
    names = split_authors("Jianpeng Cheng, Li Dong, and Mirella Lapata")
    assert names == ["Jianpeng Cheng", "Li Dong", "Mirella Lapata"]
    assert split_authors("John Blitzer, Ryan McDonald, and Fernando Pereira") == [
        "John Blitzer", "Ryan McDonald", "Fernando Pereira"]
    assert split_authors("T. Schick, J. Dwivedi-Yu, R. Dessì, and T. Scialom") == [
        "T. Schick", "J. Dwivedi-Yu", "R. Dessì", "T. Scialom"]
    assert split_authors("Kevin Clark, Minh-Thang Luong, Christopher D Manning, and Quoc Le") == [
        "Kevin Clark", "Minh-Thang Luong", "Christopher D Manning", "Quoc Le"]


def test_nested_ascii_quotes_in_quoted_title():
    raw = ('S. L. Blodgett, S. Barocas, H. Daumé III, and H. Wallach, “Language (Technology) is '
           'Power: A Critical Survey of "Bias" in NLP.”https://arxiv.org/abs/2005.14050v2, May 2020.')
    ref = parse_reference(raw, "1", LOC)
    assert ref.title == 'Language (Technology) is Power: A Critical Survey of "Bias" in NLP'
    assert ref.venue == ""
    assert ref.authors == ["S. L. Blodgett", "S. Barocas", "H. Daumé III", "H. Wallach"]


def test_organization_author_and_first_author_consortium_do_not_trigger_mismatch():
    # 机构/合作组作者不算进“作者人数”差异
    ref = _ref(authors=["Cheng, C.", "Cheung, M. W. L.", "Montasem, A.",
                        "International Network of Well Being Studies"], year="2016")
    record = {"title": [ref.title], "author": [{"family": "Cheng"}, {"family": "Cheung"},
                                               {"family": "Montasem"}],
              "issued": {"date-parts": [[2016]]}}
    assert CitationMetadataCheck()._compare_authors(ref, record) == []

    # 大型合作论文的记录把合作组排在第一位，作者本人排在后面：不算第一作者不一致
    bloom = _ref(authors=["Scao, T. L."], title="BLOOM", year="2022")
    bloom_record = {"author": [{"family": "Workshop"}, {"family": "Scao"}, {"family": "Fan"}]}
    assert CitationMetadataCheck()._compare_authors(bloom, bloom_record) == []


def test_particle_surname_and_prefix_surname_still_pair_correctly():
    assert split_authors("Abdul Manan, H., Mir, I. A., Humayra, S., Tee, R. Y., & Vasu, D. T.") == [
        "Abdul Manan, H.", "Mir, I. A.", "Humayra, S.", "Tee, R. Y.", "Vasu, D. T."]
    assert split_authors(
        "Badanta, B., González-Cano-Caballero, M., Suárez-Reina, P., Lucchetti, G., "
        "& de Diego-Cordero, R.") == [
        "Badanta, B.", "González-Cano-Caballero, M.", "Suárez-Reina, P.", "Lucchetti, G.",
        "de Diego-Cordero, R."]


def test_thesis_and_book_type_inference_and_title_notes():
    thesis = parse_reference(
        "Miyakawa, M. (2024). Critique of modern instrumental mindfulness [Unpublished doctoral "
        "dissertation]. Simon Fraser University.", "1", LOC)
    assert thesis.title == "Critique of modern instrumental mindfulness"
    assert thesis.doc_type == "D"

    book = parse_reference(
        "Stuart, D. M., & Goenka, S. N. (2020). SN Goenka: Emissary of insight (Vol. 5). "
        "Shambhala Publications.", "2", LOC)
    assert book.title == "SN Goenka: Emissary of insight"
    assert book.volume == "5"
    assert book.doc_type == "M"


def test_record_authors_prefer_personal_over_affiliation_name():
    assert _record_authors({"author": [
        {"name": "Faculty Of Foreign Languages -Social Sciences"},
        {"family": "Vu", "given": "H. X."},
    ]}) == ["Vu"]
    assert _record_authors({"author": [
        {"name": "International Network of Well Being Studies"},
    ]}) == ["International Network of Well Being Studies"]


def test_short_title_prefix_matches_subtitle_record():
    assert _title_match_score(
        "Mindfulness revisited: A Buddhist-based conceptualization", "Mindfulness Revisited") == 1.0
    ref = _ref(title="Mindfulness revisited: A Buddhist-based conceptualization",
               authors=["Purser, R. E.", "Milillo, J."], year="2015", pages="3-24")
    record = {"title": ["Mindfulness Revisited"], "author": [{"family": "Purser"}],
              "issued": {"date-parts": [[2014]]}}
    assert _score(ref, record) >= 0.85


def test_arxiv_api_failure_falls_back_to_abs_page():
    html = ('<html><head><meta name="citation_title" content="A Test arXiv Paper" />'
            '<meta name="citation_author" content="Doe, Jane" />'
            '<meta name="citation_date" content="2020/01/02" /></head><body></body></html>')

    class FakeHttp:
        def get(self, url, **kwargs):
            if "export.arxiv.org" in url:
                raise SourceError("rate limited")
            assert "arxiv.org/abs/2001.00001" in url
            return html

    record = Arxiv(FakeHttp()).lookup_id("2001.00001")
    assert record and record.title == "A Test arXiv Paper"
    assert record.authors == ["Doe, Jane"]
    assert record.year == "2020"


def test_polluted_record_with_large_year_gap_gets_low_score():
    record = {"DOI": "10.65215/r5bs2d54", "title": ["Attention Is All You Need"],
              "author": [{"family": "Vaswani"}], "issued": {"date-parts": [[2025]]}}
    ref = _ref(title="Attention is all you need", authors=["Vaswani, A."], year="2017", pages="")
    assert _score(ref, record) < 0.6