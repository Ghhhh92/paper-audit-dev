"""引用信息准确性：核对题名、作者、年份、发表来源、页码是否与外部记录一致。

只比对 T5 已核实的文献；记录可能来自 Crossref，也可能来自 DataCite 或 PA_EXTRA_SOURCES 配置的补充来源。
每条文献最多产生一条发现项，所有字段差异写进 computation。
有重要差异时结论为“疑似问题”，只有一般差异时结论为“提示”。
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from ..models import Evidence, Severity, Status
from ._crossref import _has_cjk, _normalize, _surname, _title, _title_similarity, _titles, _year, resolve, resolve_all
from .base import Check, CheckContext, CheckOutcome, register

PAGES_RE = re.compile(r"(?:pages?|pp\.?)\s*(\d+)\s*[-–—]+\s*(\d+)", re.I)
ANY_PAGES_RE = re.compile(r"\b(\d{2,5})\s*[-–—]+\s*(\d{2,5})\b")


@register
class CitationMetadataCheck(Check):
    id = "citation_metadata"
    name = "引用信息准确性"
    description = "核对题名、作者、年份、发表来源和页码是否与 Crossref 记录一致。"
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
            compared += 1
            diffs = self._compare(ref, result.record)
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

    def _compare(self, ref, record: dict) -> list[tuple[str, str, str, str]]:
        diffs: list[tuple[str, str, str, str]] = []

        rec_title = _title(record)
        cross_language = _has_cjk(ref.title) and not any(_has_cjk(t) for t in _titles(record))
        best_title = max((_title_similarity(ref.title, t) for t in _titles(record)), default=0.0)
        if ref.title and rec_title and not cross_language and best_title < 0.85:
            diffs.append(("题名", ref.title, rec_title, "major"))

        # Crossref 有时把全名放进 family（“Xiao-Ke Xu”），不是纯姓氏
        rec_authors = [_surname(str(a.get("family", ""))) for a in (record.get("author") or []) if isinstance(a, dict)]
        if ref.authors and rec_authors:
            cited_first = _surname(ref.authors[0])
            comparable = _has_cjk(cited_first) == _has_cjk(rec_authors[0])   # 中文姓名与拼音不比较
            same = (cited_first.lower() == rec_authors[0].lower()
                    or (_has_cjk(cited_first) and cited_first.startswith(rec_authors[0])))
            if comparable and not same:
                diffs.append(("第一作者", cited_first, rec_authors[0], "major"))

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

        return diffs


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
