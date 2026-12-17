"""第十轮：中文参考文献人工检索词与入口修复。

真实样本里常见 “标题.期刊名” 之间没有空格，解析器会把期刊名粘进 title；
如果直接拿它去知网/万方/网页搜索，精确匹配永远搜不到。这里锁住检索词清理和
必应精确题名入口，避免后续回归。
"""

from urllib.parse import unquote

from paper_audit.checks.reference_existence import _manual_query, _search_links
from paper_audit.models import Location, Reference

LOC = Location(page=14)


def _ref(title: str, raw: str) -> Reference:
    return Reference(label="1", title=title, raw=raw, location=LOC)


def test_manual_query_strips_glued_chinese_journal_name():
    ref = _ref(
        "我国青少年学生观念现代性的研究.心理科学",
        "蔡笑岳, 吴萍. (1999). 我国青少年学生观念现代性的研究.心理科学, (2), 148–151.",
    )
    assert _manual_query(ref) == "我国青少年学生观念现代性的研究"


def test_manual_query_keeps_subtitle_when_stripping_glued_venue():
    ref = _ref(
        "信任: 父母的代内相似和亲子的代际传递.心理学报",
        "池丽萍. (2013). 信任: 父母的代内相似和亲子的代际传递.心理学报, 45(3), 336–344.",
    )
    assert _manual_query(ref) == "信任: 父母的代内相似和亲子的代际传递"


def test_manual_query_does_not_touch_english_periods():
    ref = _ref("A Study of Something. Journal Name", "Someone. (2020). A Study of Something. Journal Name, 1, 1–2.")
    # 解析器已经拆开英文期刊名时，句点后是空格；这里只验证中文粘连规则不误伤
    assert _manual_query(ref) == "A Study of Something. Journal Name"


def test_search_links_use_clean_title_and_bing_exact_phrase():
    ref = _ref(
        "信任: 父母的代内相似和亲子的代际传递.心理学报",
        "池丽萍. (2013). 信任: 父母的代内相似和亲子的代际传递.心理学报, 45(3), 336–344.",
    )
    links = _search_links(ref)
    labels = {item.label for item in links}
    assert {"中国知网", "万方", "Google Scholar", "百度学术", "必应网页"} <= labels
    for item in links:
        decoded = unquote(item.url or "")
        assert "心理学报" not in decoded
    bing = next(item for item in links if item.label == "必应网页")
    assert '"信任: 父母的代内相似和亲子的代际传递"' in unquote(bing.url or "")