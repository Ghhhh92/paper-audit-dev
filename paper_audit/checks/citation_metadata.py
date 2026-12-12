"""引用信息准确性：核对题名、作者、年份、发表来源、页码和 DOI 是否与外部记录一致。

只比对 T5 已核实的文献；记录可能来自 Crossref，也可能来自 DataCite 或 PA_EXTRA_SOURCES 配置的补充来源。
每条文献最多产生一条发现项，所有字段差异写进 computation。
有重要差异时结论为“疑似问题”，只有一般差异时结论为“提示”。

已实现：
    reason_code         结论      严重程度  含义
    metadata_mismatch   疑似/提示  重要/一般  题名、作者、年份、来源、页码或 DOI 与外部记录不一致

字段级别：
    题名、第一作者、DOI、漏列合作者  → major（疑似问题）
    年份（差 1 年）、发表来源、页码（差 ≤ 4）→ minor（提示）
    作者顺序目前不比对；留待下一步单独评估误报率。
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from ..models import Evidence, Severity, Status
from ._crossref import (_has_cjk, _normalize, _record_authors, _same_work, _surname, _title, _title_similarity,
                        _titles, _year, resolve, resolve_all)
from .base import Check, CheckContext, CheckOutcome, register

PAGES_RE = re.compile(r"(?:pages?|pp\.?)\s*(\d+)\s*[-–—]+\s*(\d+)", re.I)
ANY_PAGES_RE = re.compile(r"\b(\d{2,5})\s*[-–—]+\s*(\d{2,5})\b")
# 文中作者列表用了缩写：无法比对人数
ABBREVIATED_RE = re.compile(r"\bet\s+al\b|等人|等\s*[.．]", re.I)
# 解析置信度低于这个值时作者列表可能不完整，不比人数
AUTHOR_CONFIDENCE_MIN = 0.6


@register
class CitationMetadataCheck(Check):
    id = "citation_metadata"
    name = "引用信息准确性"
    description = "核对题名、作者、年份、发表来源、页码和 DOI 是否与外部记录一致。"
    order = 20
    default_config = {"workers": 4}

    def run(self, ctx: CheckContext) -> CheckOutcome:
        refs = ctx.doc.references
        if not refs:
            return self.not_applicable("论文没有参考文献表")
        if ctx.services.http is None:
            return self.not_assessable("offline", "离线模式，未核对引用信息")
        adjudicator = getattr(ctx.services.llm, "adjudicate_reference", None)
        resolvable = [ref for ref in refs if ref.confidence >= 0.5]
        resolve_all(ctx.services.http, resolvable, workers=ctx.cfg("workers", 4), adjudicator=adjudicator)

        findings = []
        compared = 0
        for ref in resolvable:
            result = resolve(ctx.services.http, ref, adjudicator=adjudicator)
            if result.status != "verified" or not result.record:
                continue
            if self._ambiguous_version(ref, result):
                continue          # 会议版/期刊版同题名，无法确定是哪一版：宁可漏报，不误报
            if result.record.get("_metadata_available") is False:
                continue          # 豆瓣/网页结果只证明存在，没有可核对的完整元数据
            compared += 1
            diffs = self._compare(ref, result.record, result)
            if not diffs:
                continue
            major = any(level == "major" for _, _, _, level in diffs)
            findings.append(self.finding(
                Status.SUSPECTED if major else Status.ADVISORY, "metadata_mismatch",
                f"参考文献 [{ref.label}] 的引用信息与外部记录不一致",
                severity=Severity.MAJOR if major else Severity.MINOR,
                location=ref.location,
                computation="\n".join(f"{field}：文中 {cited}，记录 {record}"
                                      for field, cited, record, _ in diffs),
                evidence=[Evidence(label="外部记录", text=_title(result.record),
                                   url=result.record.get("URL") or
                                   (f"https://doi.org/{result.record.get('DOI')}" if result.record.get("DOI") else ""))],
                ref_label=ref.label,
            ))

        summary = f"比对了 {compared} 条已核实文献，发现 {len(findings)} 条引用信息不一致。"
        return CheckOutcome(findings=findings, summary=summary)

    def _ambiguous_version(self, ref, result) -> bool:
        """题名检索返回多个同题名、不同 DOI 的版本，且最佳记录来源与文中不符：
        这是会议版/期刊版的差异，不是引用错误，跳过比对。"""
        same_title = []
        for _, record in (result.candidates or []):
            if max((_title_similarity(ref.title, t) for t in _titles(record)), default=0.0) >= 0.95:
                same_title.append(record)
        dois = {str(record.get("DOI") or "").lower() for record in same_title if record.get("DOI")}
        if len(dois) < 2 or not ref.venue:
            return False
        best_venue = _container_title(result.record)
        if not best_venue or _has_cjk(ref.venue) != _has_cjk(best_venue):
            return False
        return SequenceMatcher(None, _normalize(ref.venue), _normalize(best_venue)).ratio() < 0.6

    def _compare(self, ref, record, result=None) -> list[tuple[str, str, str, str]]:
        """比对文中引用信息与外部记录。

        record 是采用的记录（dict）；result 是完整的 Resolution（可选），只在需要 doi_record
        判断 DOI 差异时传入。保留 record 单独传参的签名是为了兼容既有测试与调用方。
        """
        if record.get("_metadata_available") is False:
            return []          # 网页检索只证明文献存在，元数据不完整，不逐字段比对
        diffs: list[tuple[str, str, str, str]] = []

        rec_title = _title(record)
        cross_language = _has_cjk(ref.title) and not any(_has_cjk(t) for t in _titles(record))
        best_title = max((_title_similarity(ref.title, t) for t in _titles(record)), default=0.0)
        if ref.title and rec_title and not cross_language and best_title < 0.85 \
                and not _same_work(ref, record):
            # 同一篇文献的副标题/英文译名会让整串相似度变低，不能据此报题名不一致
            diffs.append(("题名", ref.title, rec_title, "major"))

        diffs += self._compare_authors(ref, record)

        rec_year = _year(record)
        if ref.year and rec_year and ref.year != rec_year:
            try:
                gap = abs(int(ref.year) - int(rec_year))
            except ValueError:
                gap = 99
            diffs.append(("年份", ref.year, rec_year, "minor" if gap == 1 else "major"))

        rec_venue = _container_title(record)
        if ref.venue and rec_venue and _has_cjk(ref.venue) == _has_cjk(rec_venue):
            similarity = SequenceMatcher(None, _normalize(ref.venue), _normalize(rec_venue)).ratio()
            if similarity < 0.6:
                diffs.append(("发表来源", ref.venue, rec_venue, "minor"))

        cited_pages = ref.pages or _pages_from_raw(ref.raw)
        rec_pages = str(record.get("page") or "").strip()
        # IEEE 早期访问记录常写 “1–5”“1–11”，论文正式发表后是文章编号（4023405）
        # 或正式页码（1505–1509），两者不可比，不能据此报引用错误
        if cited_pages and rec_pages and not _early_access_pages(rec_pages):
            cited_start, rec_start = _first_int(cited_pages), _first_int(rec_pages)
            if cited_start is not None and rec_start is not None:
                gap = abs(cited_start - rec_start)
                if gap >= 5:
                    diffs.append(("页码", cited_pages, rec_pages, "major"))
                elif _normalize_pages(cited_pages) != _normalize_pages(rec_pages):
                    diffs.append(("页码", cited_pages, rec_pages, "minor"))

        if result is not None:
            diffs += self._compare_doi(ref, record, result)
        return diffs

    def _compare_authors(self, ref, record: dict) -> list[tuple[str, str, str, str]]:
        """作者比对：第一作者不同、漏列合作者。

        只在文中列全作者、两边都多于 1 人、且解析可信时才比人数——
        “et al.” 缩写、解析置信度低的条目（作者列表可能不完整）都比不出有意义的结果。

        顺序差异按方案留到第二步：姓氏相同顺序不同更可能是解析顺序问题，
        且第一作者已经单独报出时顺序差异是重复噪音（test_zh 验证过）。
        """
        diffs: list[tuple[str, str, str, str]] = []
        # Crossref 有时把全名放进 family（“Xiao-Ke Xu”），不是纯姓氏：两边都过一遍 _surname
        # 再比，否则 “XU Xiaoke” 与 “Xiao-Ke Xu” 会被当成两个不同的姓
        rec_authors = [_surname(a) for a in _record_authors(record)]
        rec_authors = [a for a in rec_authors if a]
        if not ref.authors or not rec_authors:
            return diffs

        cited_first = _surname(ref.authors[0])
        comparable = _has_cjk(cited_first) == _has_cjk(rec_authors[0])   # 中文姓名与拼音不比较
        same = (cited_first.lower() == rec_authors[0].lower()
                or (_has_cjk(cited_first) and cited_first.startswith(rec_authors[0])))
        if comparable and not same:
            diffs.append(("第一作者", cited_first, rec_authors[0], "major"))

        # 人数比对的前置守卫
        if ABBREVIATED_RE.search(ref.raw or ""):
            return diffs                      # 文中写了“et al.”/“等”：人数本来就省略了
        if len(ref.authors) <= 1 or len(rec_authors) <= 1:
            return diffs                      # 单作者时 Crossref 常带 editor/translator，比人数没有意义
        if ref.parse_status != "parsed" or ref.confidence < AUTHOR_CONFIDENCE_MIN:
            return diffs                      # 解析不可靠：作者列表可能不全

        cited_surnames = [_surname(a) for a in ref.authors]
        cited_surnames = [s for s in cited_surnames if s]
        if not _same_language(cited_surnames, rec_authors):
            return diffs                      # 中文姓名与拼音记录无法逐位比较

        if len(cited_surnames) != len(rec_authors):
            diffs.append(("作者人数", f"{len(cited_surnames)} 人（{'、'.join(cited_surnames[:5])}）",
                          f"{len(rec_authors)} 人（{'、'.join(rec_authors[:5])}）", "major"))
        return diffs

    def _compare_doi(self, ref, record: dict, result) -> list[tuple[str, str, str, str]]:
        """DOI 比对：文中写的 DOI 与实际采用的记录是否一致。

        reference_existence 已经在 doi_record 与文中题名明显不符时报了 doi_mismatch，
        这里只在 doi_record 与最终记录不冲突时补字段级差异，避免重复报告。
        """
        cited = _normalize_doi(ref.doi)
        if not cited:
            return []
        record_doi = _normalize_doi(str(record.get("DOI") or ""))
        if not record_doi or cited == record_doi:
            return []
        # DOI 记录存在且与最终记录不是同一条：reference_existence 已报 doi_mismatch，这里不重复
        if result.doi_record and result.doi_record is not record:
            return []
        # DOI 完全查不到但文献本身已核实：reference_existence 已报 doi_not_found，这里不重复
        if result.doi_not_found:
            return []
        return [("DOI", cited, record_doi, "major")]


def _container_title(record: dict) -> str:
    titles = record.get("container-title") or [""]
    return str(titles[0]) if titles else ""


def _pages_from_raw(raw: str) -> str:
    m = PAGES_RE.search(raw or "") or ANY_PAGES_RE.search(raw or "")
    return f"{m.group(1)}-{m.group(2)}" if m else ""


def _first_int(text: str) -> int | None:
    m = re.search(r"\d+", text or "")
    return int(m.group(0)) if m else None


def _early_access_pages(pages: str) -> bool:
    """Crossref 的 “1-5”“1-11” 是早期访问占位页码，不是正式页码。"""
    m = re.fullmatch(r"1\s*[-–—]\s*(\d{1,3})", pages.strip())
    return bool(m and int(m.group(1)) <= 20)


def _normalize_pages(text: str) -> str:
    return re.sub(r"\s+", "", text).replace("–", "-").replace("—", "-")


def _normalize_doi(doi: str) -> str:
    """DOI 归一化：去掉 https://doi.org/ 前缀、doi: 前缀、尾部标点和空格，统一小写。

    “https://doi.org/10.1109/TAP.2005.861541”“doi:10.1109/tap.2005.861541”“10.1109/TAP.2005.861541.”
    都归一化成 “10.1109/tap.2005.861541”——前缀和大小写差异不算引用错误。
    """
    text = (doi or "").strip().lower()
    text = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text)
    return text.strip().rstrip(".,;")


def _same_language(cited: list[str], record: list[str]) -> bool:
    """两边作者姓名是否同语言：中文姓名与拼音记录无法逐位比较。"""
    cited_cjk = any(_has_cjk(s) for s in cited)
    record_cjk = any(_has_cjk(s) for s in record)
    return cited_cjk == record_cjk
