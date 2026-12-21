"""引用信息准确性：核对题名、作者、年份、发表来源、页码和 DOI 是否与外部记录一致。

只比对 T5 已核实的文献；记录可能来自 Crossref，也可能来自 DataCite 或 PA_EXTRA_SOURCES 配置的补充来源。
每条文献最多产生一条发现项，所有字段差异写进 computation。
有重要差异时结论为“疑似问题”，只有一般差异时结论为“提示”。

已实现：
    reason_code         结论      严重程度  含义
    metadata_mismatch   疑似/提示  重要/一般  题名、作者、年份、来源、页码或 DOI 与外部记录不一致

字段级别：
    题名（副标题/短题名变体除外）、第一作者（复姓/前缀/变音符除外）、DOI、漏列合作者 → major（疑似问题）
    年份（差 1–2 年；同出处预印本的在线/正式年份差、发表来源（缩写/全称、预印本/会议版/期刊版）、页码（差 ≤ 4）→ minor（提示）
    作者顺序目前不比对；留待下一步单独评估误报率。
    外部记录有多个日期字段时取任一匹配年份，避免 online-first / print 年份差 1 年误报。
    作者姓氏支持 Unicode 变音折叠（ø/ı/ł/đ 等）、短姓作为长姓前缀（如 Lu’mu / Lu’mu Cahyadi）；
    发表来源明显是题名/作者/PMID/年份卷期等误解析内容时不比较，缩写按顺序前缀/首字母匹配全称（J Exp Bot、Reg Anesth Pain Med 等）。
"""

from __future__ import annotations

import html
import re
from difflib import SequenceMatcher

from ..models import Evidence, Severity, Status
from ._crossref import (_cross_language_match, _has_cjk, _min_year_gap, _normalize, _record_authors, _record_years, _same_surname,
                        _same_work, _surname, _surnames_equivalent, _title, _title_similarity, _titles, _year,
                        _year_matches, resolve_all, resolve, retry_stats_snapshot)
from .base import Check, CheckContext, CheckOutcome, register

PAGES_RE = re.compile(r"(?:pages?|pp\.?)\s*(\d+)\s*[-–—−]+\s*(\d+)", re.I)
ANY_PAGES_RE = re.compile(r"(?:,|，|:|：)\s*([A-Za-z]?\d{1,5})\s*[-–—−]\s*([A-Za-z]?\d{1,5})\s*\.?\s*$")
# 文中作者列表用了缩写：无法比对人数
ABBREVIATED_RE = re.compile(r"\bet\s+al\b|等人|等\s*[.．]|…|(?:\.\s*){3,}", re.I)
# 解析置信度低于这个值时作者列表可能不完整，不比人数
AUTHOR_CONFIDENCE_MIN = 0.6
# 常见会议/期刊的缩写与全称归到同一来源类别
VENUE_FAMILY_PATTERNS = {
    "cvpr": (r"\bcvpr\b", r"computer vision and pattern recognition"),
    "iccv": (r"\biccv\b", r"international conference on computer vision"),
    "eccv": (r"\beccv\b", r"european conference on computer vision"),
    "neurips": (r"\b(?:nips|neurips)\b", r"neural information processing systems"),
    "icml": (r"\bicml\b", r"international conference on machine learning"),
    "iclr": (r"\biclr\b", r"international conference on learning representations"),
    "acl": (r"\bacl\b", r"association for computational linguistics"),
    "emnlp": (r"\bemnlp\b", r"empirical methods in natural language processing"),
    "naacl": (r"\bnaacl\b", r"north american chapter of the association for computational linguistics"),
    "aaai": (r"\baaai\b", r"aaai conference on artificial intelligence"),
    "ijcai": (r"\bijcai\b", r"international joint conference on artificial intelligence"),
    "bmvc": (r"\bbmvc\b", r"british machine vision conference"),
    "tpami": (r"\btpami\b", r"pattern analysis and machine intelligence"),
    "ijcv": (r"\bijcv\b", r"international journal of computer vision"),
    "jmlr": (r"\bjmlr\b", r"journal of machine learning research"),
    "tmlr": (r"\btmlr\b", r"transactions on machine learning research"),
    "pnas": (r"\bpnas\b", r"proceedings of the national academy of sciences"),
}
GENERIC_VENUE_RE = re.compile(
    r"\b(?:arxiv|corr|preprint|biorxiv|medrxiv|ssrn|lecture notes in computer science|lncs|"
    r"openreview|research square)\b", re.I)
ORG_AUTHOR_RE = re.compile(
    r"\b(?:university|institute|institution|college|school|department|center|centre|laborator(?:y|ies)|"
    r"panel|authority|administration|commission|board|council|office|task\s+force|working\s+group|"
    r"network|consortium|collaboration|group|team|committee|society|association|organization|organisation|"
    r"studies|workshop|foundation|hospital|agency|government|ministry|bureau|company|corp|inc|ltd|"
    r"efsa|cope|publication\s+ethics|"
    r"openai|google|microsoft|meta|facebook|deepmind|anthropic)\b", re.I)


def _is_org_author(name: str) -> bool:
    return bool(ORG_AUTHOR_RE.search(name or ""))


def _first_author_compatible(ref, record: dict) -> bool:
    ref_authors = getattr(ref, "authors", None) or []
    rec_authors = _record_authors(record)
    if not ref_authors or not rec_authors:
        return True
    cited = _surname(ref_authors[0])
    recorded = _surname(rec_authors[0])
    if not cited or not recorded:
        return True
    if _is_org_author(ref_authors[0]) or _is_org_author(rec_authors[0]):
        return True
    if _has_cjk(cited) != _has_cjk(recorded):
        return True
    return _surnames_equivalent(cited, rec_authors[0])


def _looks_like_book(ref) -> bool:
    if str(getattr(ref, "doc_type", "") or "").upper() in ("M", "D", "R", "S", "P"):
        return True
    venue = getattr(ref, "venue", "") or ""
    if re.match(r"^(?:New York|London|Oxford|Cambridge|Berlin|Heidelberg|Boston|Amsterdam|"
                r"Philadelphia|Hoboken|Chichester|Weinheim|Tokyo|Beijing|上海|北京)\b", venue, re.I):
        return True
    return bool(re.search(r"\b(?:Press|Publishing|Publisher|Springer|Elsevier|Wiley|Routledge|"
                          r"Harper|Row|Verlag|Books)\b", venue, re.I))


@register
class CitationMetadataCheck(Check):
    id = "citation_metadata"
    name = "引用信息准确性"
    description = "核对题名、作者、年份、发表来源、页码和 DOI 是否与外部记录一致。"
    order = 20
    default_config = {"workers": 2}

    def run(self, ctx: CheckContext) -> CheckOutcome:
        refs = ctx.doc.references
        if not refs:
            return self.not_applicable("论文没有参考文献表")
        if ctx.services.http is None:
            return self.not_assessable("offline", "离线模式，未核对引用信息")
        adjudicator = getattr(ctx.services.llm, "adjudicate_reference", None)
        resolvable = [ref for ref in refs if ref.confidence >= 0.5]
        retry_before = retry_stats_snapshot()
        resolve_all(ctx.services.http, resolvable, workers=ctx.cfg("workers", 2), adjudicator=adjudicator)

        findings = []
        compared = 0
        verified = 0
        suspected = 0
        advisory = 0
        for ref in resolvable:
            result = resolve(ctx.services.http, ref, adjudicator=adjudicator)
            if result.status == "verified" and result.record:
                verified += 1
            if result.status != "verified" or not result.record:
                continue
            if not self._strong_verification(ref, result):
                continue          # 题名/DOI 都没有强匹配：不拿弱候选的外部记录做字段级比对，避免张冠李戴
            if _looks_like_book(ref):
                continue          # 专著/报告没有稳定的期刊卷期页元数据，外部同名记录常是书评或另一个版本
            if self._ambiguous_version(ref, result):
                continue          # 会议版/期刊版同题名，无法确定是哪一版：宁可漏报，不误报
            if result.record.get("_metadata_available") is False:
                continue          # 豆瓣/网页结果只证明存在，没有可核对的完整元数据
            compared += 1
            diffs = self._compare(ref, result.record, result)
            if not diffs:
                continue
            major = any(level == "major" for _, _, _, level in diffs)
            if major:
                suspected += 1
            else:
                advisory += 1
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

        retry_after = retry_stats_snapshot()
        summary = f"比对了 {compared} 条已核实文献，发现 {len(findings)} 条引用信息不一致。"
        return CheckOutcome(findings=findings, summary=summary, details={
            "total_references": len(refs),
            "resolvable": len(resolvable),
            "verified": verified,
            "compared": compared,
            "suspected": suspected,
            "advisory": advisory,
            "retry_count": retry_after.get("retry_count", 0) - retry_before.get("retry_count", 0),
        })

    def _strong_verification(self, ref, result) -> bool:
        """只有 DOI 精确一致、题名高度一致，或 raw 中能看到完整题名时才允许做字段级比对。

        题名检索在解析不完整/同题记录较多时会选出“已验证”的弱候选；此时拿它比作者/年份/页码
        会产生大量张冠李戴误报，宁可跳过比对。
        """
        record = result.record or {}
        cited_doi = _normalize_doi(ref.doi)
        record_doi = _normalize_doi(str(record.get("DOI") or ""))
        if cited_doi and record_doi and cited_doi == record_doi:
            return True
        # 没有精确 DOI 时，只靠题名匹配到的记录必须第一作者也对得上；否则常见于
        # 书评/同题会议摘要/不同版本，拿它比对作者和卷期页会产生“张冠李戴”误报。
        if not _first_author_compatible(ref, record):
            return False
        if ref.title:
            best_title = max((_title_similarity(ref.title, t) for t in _titles(record)), default=0.0)
            if best_title >= 0.9 or _cross_language_match(ref, record) or _raw_supports_title(ref, record):
                return True
        # 题名略短/副标题差异：同 work 且题名相似度足够高
        if ref.title and _same_work(ref, record) and \
                max((_title_similarity(ref.title, t) for t in _titles(record)), default=0.0) >= 0.82:
            return True
        return False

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
        rec_venue = _container_title(record)
        # 文中引用的是预印本、外部匹配到正式期刊版：作者列表扩写、年份/卷期页码不同是版本差异，不逐字段比对
        ref_preprint = (_is_preprint_venue(ref.venue) or bool(getattr(ref, "arxiv_id", ""))
                        or bool(re.search(r"\barxiv\b|biorxiv|medrxiv|preprint", ref.raw or "", re.I)))
        version_shift = ref_preprint and not _is_preprint_venue(rec_venue)
        cross_language = _has_cjk(ref.title) and not any(_has_cjk(t) for t in _titles(record))
        best_title = max((_title_similarity(ref.title, t) for t in _titles(record)), default=0.0)
        if ref.title and rec_title and not cross_language and best_title < 0.85 \
                and not _same_work(ref, record) and not _raw_supports_title(ref, record):
            # 同一篇文献的副标题/英文译名会让整串相似度变低，不能据此报题名不一致
            diffs.append(("题名", ref.title, rec_title, "major"))

        if not ref_preprint:
            diffs += self._compare_authors(ref, record)   # 预印本被更新/正式发表后作者列表常扩写，不报人数差异
        venue_compatible = bool(ref.venue and rec_venue and _has_cjk(ref.venue) == _has_cjk(rec_venue)
                                and _venue_compatible(ref, record, rec_venue))
        rec_year = _year(record)
        record_years = _record_years(record)
        if ref.year and rec_year and not version_shift and not _year_matches(ref.year, record) \
                and not _is_web_reference(ref):
            gap = _min_year_gap(ref.year, record_years)
            gap = 99 if gap is None else gap
            rec_display = rec_year if len(record_years) <= 1 else " / ".join(record_years)
            # 预印本（CoRR/arXiv/bioRxiv 等）与正式卷期常差 1–2 年，属于版本差异，不报年份
            if not (gap <= 2 and venue_compatible and (
                    _is_preprint_venue(ref.venue) or _is_preprint_venue(rec_venue))):
                diffs.append(("年份", ref.year, rec_display, "minor" if gap <= 2 else "major"))

        if ref.venue and rec_venue and not version_shift and _has_cjk(ref.venue) == _has_cjk(rec_venue) \
                and not _is_web_reference(ref) and not _venue_unreliable(ref):
            if not venue_compatible:
                diffs.append(("发表来源", ref.venue, rec_venue, "minor"))

        cited_pages = ref.pages or _pages_from_raw(ref.raw)
        rec_pages = str(record.get("page") or "").strip()
        # IEEE 早期访问记录常写 “1–5”“1–11”，论文正式发表后是文章编号（4023405）
        # 或正式页码（1505–1509），两者不可比，不能据此报引用错误
        if cited_pages and rec_pages and not version_shift and not _early_access_pages(rec_pages) \
                and not _early_access_pages(cited_pages) and not _is_web_reference(ref):
            cited_start, rec_start = _first_int(cited_pages), _first_int(rec_pages)
            if cited_start is not None and rec_start is not None:
                gap = abs(cited_start - rec_start)
                if not _pages_consistent(cited_pages, rec_pages):
                    if gap >= 5:
                        diffs.append(("页码", cited_pages, rec_pages, "major"))
                    else:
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
        if _author_region_corrupt(ref):
            return diffs                      # PDF 作者区 OCR/排版损坏（如混入引号、乱码），人数不可比

        cited_first = _surname(ref.authors[0])
        comparable = _has_cjk(cited_first) == _has_cjk(rec_authors[0])   # 中文姓名与拼音不比较
        # Crossref 大型合作论文常把 “XX Workshop” 等机构列在首位，作者本人排在后面
        same = _surnames_equivalent(cited_first, rec_authors[0]) or (
            _is_org_author(rec_authors[0])
            and any(_surnames_equivalent(cited_first, author) for author in rec_authors[1:]))
        # 文中第一作者是团体作者（EFSA Panel、COPE Council 等）时，外部记录可能用个人作者或另一机构名，
        # 不能把机构名与个人姓氏的差异当成第一作者错误
        if comparable and cited_first and not same and not _is_org_author(ref.authors[0]):
            diffs.append(("第一作者", cited_first, rec_authors[0], "major"))

        # 人数比对的前置守卫
        if ABBREVIATED_RE.search(ref.raw or ""):
            return diffs                      # 文中写了“et al.”/“等”：人数本来就省略了
        if len(ref.authors) <= 1 or len(rec_authors) <= 1:
            return diffs                      # 单作者时 Crossref 常带 editor/translator，比人数没有意义
        if ref.parse_status != "parsed" or ref.confidence < AUTHOR_CONFIDENCE_MIN:
            return diffs                      # 解析不可靠：作者列表可能不全

        cited_surnames = [_surname(a) for a in ref.authors if not _is_org_author(a)]
        cited_surnames = [s for s in cited_surnames if s]
        if not cited_surnames or any(_is_org_author(a) for a in rec_authors):
            return diffs                      # 团体作者无法按人数比对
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


PREPRINT_VENUE_RE = re.compile(r"\b(?:arxiv|corr|biorxiv|medrxiv|ssrn|preprint)\b", re.I)


def _is_web_reference(ref) -> bool:
    """网页/在线指南类文献：没有固定卷期页码，年份也常随页面更新，不用严格按期刊元数据比对。"""
    raw = ref.raw or ""
    return bool(re.search(r"https?://|\b(?:available|retrieved|accessed)\s+(?:from|at)\b", raw, re.I))


def _raw_supports_title(ref, record: dict) -> bool:
    """解析器把题名截成副标题或误取期刊名时，原文 raw 中若完整包含外部记录题名，就不报题名不一致。"""
    raw = _normalize(getattr(ref, "raw", "") or "")
    if len(raw) < 12:
        return False
    for title in _titles(record):
        candidate = _normalize(title)
        if len(candidate) >= 12 and candidate in raw:
            return True
    return False


def _author_region_corrupt(ref) -> bool:
    """参考文献作者区是否混入 PDF 断行/OCR 损坏字符（例如 ”essay SDS“P.“）。"""
    raw = getattr(ref, "raw", "") or ""
    raw = re.sub(r"^\s*(?:\[\d+\]|\(\d+\)|\d+)[.)、]?\s*", "", raw)
    match = re.search(r"\.\s+", raw)
    region = raw[:match.start()] if match else raw[:220]
    return bool(re.search(r"[“”\ufffd]", region))


def _is_preprint_venue(venue: str) -> bool:
    return bool(PREPRINT_VENUE_RE.search(venue or ""))


def _venue_families(venue: str) -> set[str]:
    raw = re.sub(r"[^a-z0-9]+", " ", (venue or "").lower().replace("&", " and ")).strip()
    return {family for family, patterns in VENUE_FAMILY_PATTERNS.items()
            if any(re.search(pattern, raw) for pattern in patterns)}


def _venue_compatible(ref, record: dict, rec_venue: str) -> bool:
    cited, recorded = ref.venue or "", rec_venue or ""
    nc, nr = _normalize(cited), _normalize(recorded)
    if SequenceMatcher(None, nc, nr).ratio() >= 0.6:
        return True
    # 期刊全称/缩写（“J Biol Chem” vs “Journal of Biological Chemistry”）
    if _venue_abbreviation_compatible(cited, recorded):
        return True
    # 带副标题/学会名（“Thyroid : official journal of ...” vs “Thyroid®”）
    if nc and nr and min(len(nc), len(nr)) >= 4 and (nc.startswith(nr) or nr.startswith(nc)):
        return True
    # arXiv/CoRR/LNCS 等泛型容器，只说明版本/收录渠道不同，不是引用错误
    if GENERIC_VENUE_RE.search(cited) or GENERIC_VENUE_RE.search(recorded):
        return True
    if _venue_families(cited) & _venue_families(recorded):
        return True
    # 题名和第一作者都高度一致时，会议版/期刊版/正式版来源不同属于版本差异
    best_title = max((_title_similarity(ref.title, t) for t in _titles(record)), default=0.0)
    return best_title >= 0.95 and bool(ref.authors) and _same_surname(ref.authors[0], _record_authors(record))


def _pages_from_raw(raw: str) -> str:
    text = re.sub(r"(?:https?://\S+|doi:\s*\S+|10\.\d{4,9}/\S+)", " ", raw or "", flags=re.I)
    m = PAGES_RE.search(text) or ANY_PAGES_RE.search(text)
    return f"{m.group(1)}-{m.group(2)}" if m else ""


def _venue_unreliable(ref) -> bool:
    """解析器取出的“发表来源”明显不是期刊名时不报来源差异，避免产生大量提示噪声。

    常见误解析：把题名/作者/PMID/年份卷期当成 venue（“Using functional magnetic ...”
    “Kreutzer, J. S., DeLuca, J”“PMID: 16410525”“2010;39(suppl_1):i21–31”）。
    """
    cited = (getattr(ref, "venue", "") or "").strip()
    if not cited:
        return False
    if re.search(r"^(?:In\s*:|PMID\b|pp\.?\s*$)", cited, re.I):
        return True
    if re.search(r"\d{4}\s*[;:]|^\s*\d{4,}\s*$|\b\d{5,}\b", cited):
        return True
    if re.search(r"\b[A-Z]\.\s*(?:[A-Z]\.\s*)?,", cited):
        return True
    nc, nt = _normalize(cited), _normalize(getattr(ref, "title", "") or "")
    if len(nc) >= 8 and nt and (nc in nt or SequenceMatcher(None, nc, nt).ratio() >= 0.55):
        return True
    words = cited.split()
    if len(words) >= 5 and not re.search(
            r"\b(?:journal|proceedings|review|letters|transactions|annals|bulletin|archives|acta|"
            r"international|society|university)\b", cited, re.I):
        return True
    return False


def _venue_abbreviation_compatible(cited: str, recorded: str) -> bool:
    def tokens(value: str) -> list[str]:
        raw = re.sub(r"[^a-z0-9]+", " ", html.unescape(value or "").lower()).split()
        return [t for t in raw if t not in {"of", "the", "and", "for", "in", "on", "de", "la", "et"}]

    a, b = tokens(cited), tokens(recorded)
    if not a or not b:
        return False
    nc, nr = _normalize(cited), _normalize(recorded)
    if len(nc) >= 3 and (nc in nr or nr in nc):
        return True
    # 期刊缩写不一定与全称词数相同（“Reg Anesth Pain Med” vs “Regional Anesthesia and Pain Medicine”，
    # “Zool Anz” vs “Zoologischer Anzeiger ...”）：按顺序把每个缩写词匹配到全称词的前缀/首字母。
    pos = matched = 0
    for x in a:
        for j in range(pos, len(b)):
            y = b[j]
            if (x == y
                    or (len(x) >= 2 and (y.startswith(x) or x.startswith(y) or (len(x) >= 3 and x[:3] == y[:3])))
                    or (len(x) == 1 and y.startswith(x))):
                matched += 1
                pos = j + 1
                break
    return matched == len(a) and (matched >= 2 or (len(a) == 1 and len(a[0]) >= 3))


def _pages_consistent(cited: str, recorded: str) -> bool:
    c, r = _normalize_pages(cited), _normalize_pages(recorded)
    if c == r:
        return True
    # Crossref 有些记录只写起始页，而文中写完整页码范围；“S564” 与 “S564-S564” 等价
    if "-" not in r and c.startswith(r + "-"):
        return True
    if "-" in r and r.split("-", 1)[0] == r.split("-", 1)[1] and c == r.split("-", 1)[0]:
        return True
    def canon(value: str) -> list[str]:
        out = []
        for part in value.split("-"):
            m = re.fullmatch(r"[A-Za-z]*0*(\d+[A-Za-z]?)", part)
            out.append(m.group(1) if m else part)
        return out
    cc, rr = canon(c), canon(r)
    if cc == rr:
        return True
    if len(rr) == 2 and rr[0] == rr[1] and cc == rr[:1]:
        return True
    return False


def _first_int(text: str) -> int | None:
    m = re.search(r"\d+", text or "")
    return int(m.group(0)) if m else None


def _early_access_pages(pages: str) -> bool:
    """Crossref 的 “1-5”“1-11” 是早期访问占位页码，不是正式页码。"""
    m = re.fullmatch(r"1\s*[-–—]\s*(\d{1,3})", pages.strip())
    return bool(m and int(m.group(1)) <= 20)


def _normalize_pages(text: str) -> str:
    value = re.sub(r"\s+", "", text or "").replace("–", "-").replace("—", "-").replace("−", "-")
    value = re.sub(r"^Article", "", value, flags=re.I)
    # 页码缩写：“781-93” → “781-793”，“160-8” → “160-168”，“e84-7” → “e84-e87”
    m = re.fullmatch(r"([A-Za-z]?)(\d+)-(?:([A-Za-z]?))?(\d+)", value)
    if m and len(m.group(4)) < len(m.group(2)) and m.group(1).lower() == (m.group(3) or m.group(1)).lower():
        prefix = m.group(1)
        value = f"{prefix}{m.group(2)}-{prefix}{m.group(2)[:len(m.group(2)) - len(m.group(4))]}{m.group(4)}"
    return value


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
