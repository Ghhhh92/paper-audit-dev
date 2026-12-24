"""参考文献真实性：按 DOI 或题名、作者到 Crossref 核实文献是否存在。

有 DOI 时先查 Crossref，Crossref 没有时再查 DataCite；DOI 查不到或题名不相符时，再按题名检索并打分。
DOI 在 doi.org 有效但不是 Crossref/DataCite 登记的（中文期刊常见）时，继续抓 DOI 落地页上的
标准元数据（citation_* 标签或中文 DOI 多重解析页字段）来比对题名、作者和年份，可在 citation_metadata 中继续比对。
Crossref 题名检索没有可靠匹配时，可按 PA_EXTRA_SOURCES 查询 OpenAlex、Semantic Scholar、arXiv、DBLP
（默认关闭）；配置 PA_SERPAPI_KEY 后还会用 Google Scholar 补查中文文献。PA_EXTRA_SOURCES=douban /
google_books / open_library 时额外用豆瓣读书、Google Books、Open Library 补查图书（只确认书目存在）；
PA_EXTRA_SOURCES=web_search / web_cn / bocha 时再用维普、360 搜索网页或博查 Web Search API 补查
中文期刊（只确认题名+作者/期刊同时出现，不核对卷期页码）。
查不到可靠记录的标为“待核实”，不判定为编造，并附万方/必应网页/知网/Google Scholar/百度学术/豆瓣读书的人工核验链接。
“待核实”项会带 `details.fabrication_risk`（high / medium / low）帮助人工排优先级：DOI 查不到、
原文残留大模型对话文字、或英文期刊格式但 Crossref 无相近记录为 high；图书、报告、中文文献等
Crossref 覆盖不足的类型为 low。所有文献结论仍是“待核实”，不会升级为“确认编造”。
“无法自动核验”和“查询失败”不等于文献不存在，可在工作台追加“人工核实存在 / 检索未找到”结论。
核验逻辑与缓存放在 _crossref.py，供 T6 复用。

Crossref 覆盖不到的文献不标“待核实”，而是“无法判断”，并说明原因：
- 中文文献（多数中文期刊、学位论文、图书不在 Crossref 登记）；
- 专著、学位论文、标准、专利、报告、报纸、网页等 Crossref 收录很少的类型（GB/T 7714 类型标识）；
- DOI 存在但不是 Crossref 登记的（拿不到题名，无法比对）。
DOI 在 doi.org 也查不到时，无论中英文都标“待核实”：这是可以确定的异常。

已实现：
    reason_code                 结论        严重程度  含义
    doi_mismatch                确认/疑似   重要      DOI 指向了另一篇文献（题名、作者都对不上）
    doi_not_found               待核实      重要      DOI 在 Crossref 和 doi.org 都查不到，但文献本身已核实存在
    not_found / weak_match      待核实      重要/一般  题名检索没有可靠匹配
    book_record_found           提示        信息      图书源找到书目，仅确认可能存在，版本仍需人工核对
    reference_parse_incomplete  无法评估    信息      文献字段解析不完整（《》有书名时仍尝试图书补查）
    cjk_not_supported           无法评估    信息      中文文献，Crossref 覆盖不到
    type_not_supported          无法评估    信息      专著、学位论文等 Crossref 收录很少的类型
    doi_not_in_crossref         无法评估    信息      DOI 有效但不是 Crossref 登记的
    source_error                无法评估    信息      外部查询失败
    cited_work_retracted        提示        重要      被引文献已被撤稿（Crossref updated-by / OpenAlex）

DOI 异常判断独立于 Resolution.status：只要 doi_record 存在且与文中题名明显不符就报，
不依赖 status 是不是 verified——题名检索成功时 status 是 verified，同样需要报。
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from urllib.parse import quote

from ..models import Evidence, Severity, Status
from ..sources.resolver import BOOK_SOURCES
from ._crossref import (Resolution, _book_base_title, _has_cjk, _is_chinese_book, _normalize, _record_authors,
                        _same_surname, _same_work, _title, _title_similarity, _titles, _year,
                        resolve, resolve_all, retraction_note, retry_stats_snapshot)
from ..sources.direct import reference_title_key

BOOK_SOURCE_LABELS = {"douban_books": "豆瓣读书", "google_books": "Google Books",
                      "open_library": "Open Library"}

# Crossref 主要收录期刊论文、会议论文和部分图书；以下 GB/T 7714 类型查不到很正常
UNCOVERED_TYPES = {"M": "专著", "D": "学位论文", "R": "报告", "S": "标准", "P": "专利", "N": "报纸",
                   "G": "汇编", "Z": "其他文献", "EB": "网络资源", "DB": "数据库", "CP": "计算机程序"}

# DOI 记录题名与文中题名的相似度低于这个值才考虑“张冠李戴”
DOI_TITLE_MISMATCH = 0.5

# 英文期刊论文的 APA 引文格式：
#   “Journal of Marriage and Family, 62(1), 1–12.” 或 “Demographic Research, 32, 1–30.”
# 用来判断“查不到时该文献是否属于 Crossref 覆盖较好的英文期刊论文”，只影响提示优先级，不下结论。
JOURNAL_CITE_RE = re.compile(
    r"(?:\b\d{1,4}\s*\(\s*\d{1,4}\s*\)\s*[,，]\s*[eE]?\d"
    r"|\b\d{1,4}\s*[,，]\s*[eE]?\d{1,5}\s*[–\-—]\s*[eE]?\d)",
    re.I)
JOURNAL_RISK_HIGH_SCORE = 0.7
# 参考文献原文里残留的大模型对话 / 复制痕迹（PLOS ONE 撤稿论文第 62 条末尾就带着 ChatGPT 的
# “Regenerate response”按钮文字）。只匹配很少见于正常文献的固定短语，避免误伤研究 ChatGPT 的论文。
AI_RESIDUE_RE = re.compile(
    r"regenerate\s+response|as\s+an?\s+(?:ai|large)\s+language\s+model"
    r"|as\s+an?\s+ai\s+text[- ]based\s+model|i(?:'|’)m\s+sorry,?\s+but\s+i\s+can(?:'|’)t"
    r"|i\s+cannot\s+fulfill\s+this\s+request",
    re.I)
# 中文参考文献“标题.期刊名”之间常无空格，解析器可能把期刊名粘进 title
CJK_GLUED_VENUE_RE = re.compile(r"[.．]\s*(?=[\u4e00-\u9fff])")
from .base import Check, CheckContext, CheckOutcome, register


@register
class ReferenceExistenceCheck(Check):
    id = "reference_existence"
    name = "参考文献真实性"
    description = "按 DOI 或题名、作者核实文献是否存在，并检查 DOI 是否指向另一篇文献。"
    order = 10
    default_config = {"workers": 2, "check_retraction": True}

    def run(self, ctx: CheckContext) -> CheckOutcome:
        refs = ctx.doc.references
        if not refs:
            return self.not_applicable("论文没有参考文献表")
        if ctx.services.http is None:
            return self.not_assessable("offline", "离线模式，未核验参考文献")
        adjudicator = getattr(ctx.services.llm, "adjudicate_reference", None)
        resolvable = [ref for ref in refs if _can_resolve(ref)]
        retry_before = retry_stats_snapshot()
        resolve_all(ctx.services.http, resolvable, workers=ctx.cfg("workers", 2), adjudicator=adjudicator)

        findings = []
        verified = to_verify = errors = uncovered = mismatched = retracted = 0
        reason_counts: dict[str, int] = {}
        verified_by_title: dict[str, dict] = {}
        for ref in refs:
            if not _can_resolve(ref) or not _title_usable(ref):
                uncovered += 1
                reason_counts["reference_parse_incomplete"] = reason_counts.get("reference_parse_incomplete", 0) + 1
                findings.append(self.finding(
                    Status.NOT_ASSESSABLE, "reference_parse_incomplete",
                    f"参考文献 [{ref.label}] 解析不完整，无法自动核验",
                    severity=Severity.INFO, location=ref.location,
                    message="这条文献的题名、作者等字段没有解析出来，系统无法检索；"
                            "请对照原文人工核对，或用下方链接按原文检索。",
                    evidence=[Evidence(label="原文", text=ref.raw[:200])] + _search_links(ref),
                    ref_label=ref.label))
                continue
            result = resolve(ctx.services.http, ref, adjudicator=adjudicator)

            # DOI 异常独立于 status 判断：题名检索成功时 status 是 verified，同样要报 DOI 张冠李戴。
            # 只在 verified 分支里判断会漏掉 weak_match / not_found 两种情况。
            mismatch = _doi_mismatch(ref, result)
            if mismatch:
                mismatched += 1
                reason_counts["doi_mismatch"] = reason_counts.get("doi_mismatch", 0) + 1
                findings.append(self.finding(
                    mismatch.status, "doi_mismatch",
                    f"参考文献 [{ref.label}] 的 DOI 指向了另一篇文献",
                    severity=Severity.MAJOR, location=ref.location,
                    message=mismatch.message, computation=mismatch.computation,
                    evidence=mismatch.evidence, ref_label=ref.label))

            # 同一篇论文里重复出现的同一文献（编号重复/两段参考文献）：复用已核实记录
            if (result.status in ("not_found", "weak_match") and not mismatch
                    and not result.doi_not_found and result.record is None):
                key = reference_title_key(ref.title)
                if key and key in verified_by_title:
                    result = Resolution(status="verified", record=verified_by_title[key], score=0.9)

            if result.status == "verified":
                verified += 1
                key = reference_title_key(ref.title)
                if key and result.record:
                    verified_by_title.setdefault(key, result.record)
                if result.record and result.record.get("_source") in BOOK_SOURCES:
                    # 图书搜索页只能证明有同名/相关书目，不能确认具体版本、卷次或引文内容
                    source_label = BOOK_SOURCE_LABELS.get(result.record.get("_source"), "图书来源")
                    findings.append(self.finding(
                        Status.ADVISORY, "book_record_found", f"参考文献 [{ref.label}] 找到书目记录",
                        severity=Severity.INFO, location=ref.location,
                        message=f"已在{source_label}找到高度匹配的书目记录，仅说明该书可能存在；"
                                "搜索页不能确认本条引用的具体版本、卷次、页码或观点，请结合版权页与原文核对。",
                        evidence=[Evidence(label=f"{source_label}书目", text=_record_title(result.record),
                                           url=_record_url(result.record))],
                        ref_label=ref.label,
                        details={"existence_verified": True, "metadata_available": False}))
                # 文献本身已核实存在，但 DOI 无法解析：这是可以确定的异常，之前被 verified 分支吞掉
                if result.doi_not_found and ref.doi:
                    to_verify += 1
                    reason_counts["doi_not_found"] = reason_counts.get("doi_not_found", 0) + 1
                    findings.append(self.finding(
                        Status.TO_VERIFY, "doi_not_found", f"参考文献 [{ref.label}] 的 DOI 无法解析",
                        severity=Severity.MAJOR, location=ref.location,
                        message=f"文献本身已核实存在，但 DOI {ref.doi} 在 Crossref 和 doi.org 都查不到，"
                                "可能是排印错误，请核对。",
                        evidence=[Evidence(label="按题名核实的记录", text=_record_title(result.record or {}),
                                           url=_record_url(result.record or {}))],
                        ref_label=ref.label))
                note = retraction_note(result.record) if ctx.cfg("check_retraction", True) else ""
                if note:
                    retracted += 1
                    reason_counts["cited_work_retracted"] = reason_counts.get("cited_work_retracted", 0) + 1
                    findings.append(self.finding(
                        Status.ADVISORY, "cited_work_retracted", f"参考文献 [{ref.label}] 已被撤稿",
                        severity=Severity.MAJOR, location=ref.location,
                        message="引用已撤稿文献需要说明理由；数据来自 Crossref（含 Retraction Watch）或 OpenAlex。",
                        evidence=[Evidence(label="撤稿记录", text=note,
                                           url=_record_url(result.record or {}))],
                        ref_label=ref.label))
                continue
            if result.status == "doi_registered":
                uncovered += 1
                reason_counts["doi_not_in_crossref"] = reason_counts.get("doi_not_in_crossref", 0) + 1
                findings.append(self.finding(
                    Status.NOT_ASSESSABLE, "doi_not_in_crossref", f"参考文献 [{ref.label}] 的 DOI 有效，但无法自动比对",
                    severity=Severity.INFO, location=ref.location,
                    message="该 DOI 已在 doi.org 登记，但不是 Crossref 登记的（中文期刊常见），"
                            "系统拿不到它的题名和作者，请打开链接核对是否为同一篇文献。",
                    evidence=[Evidence(label="DOI 链接", text=ref.doi, url=f"https://doi.org/{ref.doi}")],
                    ref_label=ref.label))
                continue
            if not result.doi_not_found and result.status != "error" and _uncovered_reason(ref):
                uncovered += 1
                reason_code, reason_message = _uncovered_reason(ref)  # type: ignore[misc]
                reason_counts[reason_code] = reason_counts.get(reason_code, 0) + 1
                kind = _reference_kind(ref)
                if result.candidates and any(r.get("_source") in BOOK_SOURCES
                                             for _, r in result.candidates):
                    reason_message += " 图书来源未返回同时满足书名与作者/年份条件的可靠匹配，" \
                                      "这不代表文献不存在。"
                findings.append(self.finding(
                    Status.NOT_ASSESSABLE, reason_code, f"参考文献 [{ref.label}] 无法自动核验",
                    severity=Severity.INFO, location=ref.location, message=reason_message,
                    evidence=_search_links(ref), ref_label=ref.label,
                    details={"reference_kind": kind} if kind else None))
                continue
            if result.status == "error":
                errors += 1
                reason_counts["source_error"] = reason_counts.get("source_error", 0) + 1
                findings.append(self.finding(
                    Status.NOT_ASSESSABLE, "source_error", f"参考文献 [{ref.label}] 自动查询失败",
                    severity=Severity.INFO, location=ref.location,
                    message="外部数据库暂时不可用或请求过于频繁，本次未能完成自动核验；"
                            "这不代表文献不存在。请稍后重试，或用下方链接人工核对。"
                            + (f"（技术信息：{result.error}）" if result.error else ""),
                    evidence=_search_links(ref), ref_label=ref.label))
                continue

            to_verify += 1
            if result.doi_not_found:
                reason = "doi_not_found"
            elif result.status == "weak_match":
                reason = "weak_match"
            else:
                reason = "not_found"
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
            severity = Severity.MAJOR if reason in ("doi_not_found", "not_found") else Severity.MINOR
            message = "未在 Crossref 等外部数据库中找到可靠记录，不等于文献不存在，请人工核对。"
            if result.doi_not_found and ref.doi:
                message += f" DOI {ref.doi} 无法解析。"
            risk, signals = _fabrication_risk(ref, result)
            if risk == "high":
                reason_text = signals[0] if signals else "存在疑似编造特征"
                message = (f"风险提示：这条文献符合“大模型编造参考文献”的常见特征（{reason_text}），"
                           "建议优先核对它是否真实存在。" + message)
            elif risk == "medium":
                message = "风险提示：只检索到部分相似的记录，可能是题名/作者写错或出处不实，请核对。" + message
            evidence = []
            if result.candidates:
                best_score, best = result.candidates[0]
                evidence.append(Evidence(
                    label="最相近的记录",
                    text=_record_title(best),
                    url=best.get("URL") or (f"https://doi.org/{best.get('DOI')}" if best.get("DOI") else ""),
                ))
            evidence.extend(_search_links(ref))
            findings.append(self.finding(
                Status.TO_VERIFY, reason, f"参考文献 [{ref.label}] 待核实",
                severity=severity, message=message + " 可点击下方链接到知网、万方或 Google Scholar 人工确认。",
                location=ref.location, evidence=evidence, ref_label=ref.label,
                details={"fabrication_risk": risk, "fabrication_signals": signals},
            ))

        retry_after = retry_stats_snapshot()
        retry_counts = {key: retry_after.get(key, 0) - retry_before.get(key, 0)
                        for key in ("retry_count", "retry_success", "retry_exhausted")}
        details = {
            "total_references": len(refs),
            "verified": verified,
            "to_verify": to_verify,
            "not_assessable": uncovered,
            "doi_mismatch": mismatched,
            "retracted": retracted,
            "source_error": errors,
            "not_assessable_total": uncovered + errors,
            "reason_counts": reason_counts,
            "retry_count": retry_counts["retry_count"],
            "retry_success": retry_counts["retry_success"],
            "retry_exhausted": retry_counts["retry_exhausted"],
        }
        summary = (f"核验了 {len(refs)} 条参考文献：已核实 {verified} 条，待核实 {to_verify} 条"
                   + (f"，DOI 指向其他文献 {mismatched} 条" if mismatched else "")
                   + (f"，已撤稿 {retracted} 条" if retracted else "")
                   + (f"，无法自动核验 {uncovered} 条" if uncovered else "")
                   + (f"，查询失败 {errors} 条" if errors else "")
                   + (f"，重试 {retry_counts['retry_count']} 次" if retry_counts["retry_count"] else "") + "。")
        return CheckOutcome(findings=findings, summary=summary, details=details)


class _DoiMismatch:
    """DOI 张冠李戴的判定结果。"""

    def __init__(self, status: Status, message: str, computation: str, evidence: list[Evidence]):
        self.status = status
        self.message = message
        self.computation = computation
        self.evidence = evidence


def _doi_mismatch(ref, result) -> _DoiMismatch | None:
    """判断文中的 DOI 是否指向了另一篇文献。不依赖 result.status。

    返回 None 表示不报：DOI 记录与文中题名相符、中英文无法比较、或版本歧义。
    """
    record = result.doi_record
    if not record or not ref.title or not _title_sufficient(ref):
        return None

    record_titles = [t for t in _titles(record) if t]
    if not record_titles:
        return None                                  # 条件 1：DOI 记录没有题名，无法判断

    # 第 0 层保护：解析器常把会议论文集/出版社/期刊容器名误当题名（“Proceedings of the IEEE
    # conference ...”“2019 scientific meeting ... (IEEE), pp. 1–5”），此时 DOI 记录题名对不上
    # 是抽取错位而不是 DOI 错误，不能报张冠李戴。
    if _looks_like_container_title(ref.title):
        return None

    # 第 1 层保护：中英文题名无法直接比较。
    # 中文文献的 Crossref 记录常常只有英文题名，_title_similarity 会得到接近 0 的值，
    # 按“相似度 < 0.5”必然误判。改用年份 + 页码 / 卷期判断是否同一篇。
    cross_language = any(_has_cjk(t) for t in record_titles) != _has_cjk(ref.title)
    if cross_language:
        # 中文题名与英文记录不能用题名相似度判断；年份和页码/卷期对得上视为同一篇，
        # 对不上也宁可不报，避免把中文译名差异当成 DOI 错误。
        return None

    similarity = max((_title_similarity(ref.title, t) for t in record_titles), default=0.0)
    if similarity >= DOI_TITLE_MISMATCH:
        return None                                  # 题名相符

    # 第 2 层保护：DOI 记录题名以文中题名开头（后面是副标题或英文译名）、第一作者和年份一致。
    # 这是同一篇文献的另一种题名写法，不是张冠李戴。
    if _same_work(ref, record):
        return None

    # 第 1 层保护：会议版 / 期刊版同题名不同 DOI 时，题名检索会找到另一个版本，
    # 这不是引用错误。沿用 citation_metadata._ambiguous_version 的判断思路。
    if _version_ambiguous(ref, result):
        return None

    rec_authors = _record_authors(record)
    cited_first = ref.authors[0] if ref.authors else ""
    author_differs = bool(cited_first and rec_authors and not _same_surname(cited_first, rec_authors))
    rec_year = _year(record)
    year_differs = bool(ref.year and rec_year and ref.year != rec_year)

    evidence = [Evidence(label="DOI 指向的记录", text=_title(record),
                         url=record.get("URL") or (f"https://doi.org/{record.get('DOI')}" if record.get("DOI") else ""))]
    if result.record and result.record is not record:
        evidence.append(Evidence(label="按题名检索到的记录", text=_record_title(result.record),
                                 url=_record_url(result.record)))

    # 第 2 层：四个条件全满足才给确认问题，否则一律疑似。
    # 条件 4 只看第一作者：预印本转正式发表时作者相同、年份差 > 1 很常见，
    # 用年份判会把 arXiv 论文误报成确认问题。
    # 同时要求按题名检索到的 result.record 与 ref 的题名强匹配，避免拿弱候选当“另一篇”。
    located_elsewhere = bool(result.record and result.record is not record
                             and _record_matches_ref(ref, result.record))
    if located_elsewhere and author_differs:
        status = Status.CONFIRMED
        message = ("文中所写的 DOI 指向了另一篇文献：题名和第一作者都对不上，"
                   "而按题名检索到的是另一篇。请核对 DOI 是否写错或串号。")
    else:
        status = Status.SUSPECTED
        message = ("文中所写的 DOI 指向的记录与文中题名明显不同。"
                   "可能是预印本 / 会议版与正式版差异，也可能是 DOI 写错，请人工核对。")

    parts = [f"题名相似度 {similarity:.2f}（低于 {DOI_TITLE_MISMATCH}）",
             f"文中题名：{ref.title}", f"DOI 记录题名：{_title(record)}"]
    if cited_first:
        parts.append(f"文中第一作者：{cited_first}；DOI 记录第一作者：{rec_authors[0] if rec_authors else '（无）'}")
    if year_differs:
        # 年份差只作为辅助证据写进计算过程，不参与 confirmed 判定
        parts.append(f"年份：文中 {ref.year}，DOI 记录 {rec_year}（仅作参考：预印本转正式发表时年份常不同）")
    return _DoiMismatch(status, message, "\n".join(parts), evidence)


def _looks_like_container_title(title: str) -> bool:
    """题名实际是会议、出版社、丛书等容器名而非论文题名。"""
    text = re.sub(r"\s+", " ", (title or "").strip(" .;,"))
    if not text:
        return False
    if re.search(r"(?:^|\s)(?:pp\.?|pages?)\s*\d+\s*[-–—]\s*\d+", text, re.I):
        return True
    return bool(re.search(
        r"\b(?:proceedings|conference|symposium|workshop|scientific\s+meeting|congress|"
        r"lecture\s+notes|verlag|publishing|publishers?|university\s+press|"
        r"springer|elsevier|wiley|ieee\s+press)\b", text, re.I)) and len(text.split()) <= 14


def _title_sufficient(ref) -> bool:
    """题名足以判断 DOI 张冠李戴：排除只解析到期刊名、缩写或过短的题名。"""
    title = re.sub(r"\s+", " ", (getattr(ref, "title", "") or "").strip(" .;,"))
    if not title:
        return False
    if _has_cjk(title):
        return len(re.findall(r"[\u4e00-\u9fff]", title)) >= 4
    if len(re.findall(r"[A-Za-z]{2,}", title)) < 3:
        return False
    if len(title) < 10 or re.fullmatch(r"[A-Z][A-Za-z.\s]{0,30}", title) and len(title.split()) <= 3:
        return False
    return True


def _record_matches_ref(ref, record) -> bool:
    title = max((_title_similarity(ref.title, t) for t in _titles(record) if t), default=0.0)
    if title >= 0.9 or _same_work(ref, record):
        return True
    ref_doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", (ref.doi or "").strip().lower())
    rec_doi = str(record.get("DOI") or "").strip().lower()
    return bool(ref_doi and rec_doi and ref_doi == rec_doi)


def _journal_like(ref) -> bool:
    """是否像 Crossref 覆盖较好的英文期刊论文（只看格式特征，不下结论）。"""
    raw = getattr(ref, "raw", "") or ""
    title = getattr(ref, "title", "") or ""
    if _has_cjk(raw) or _has_cjk(title):
        return False
    doc_type = (getattr(ref, "doc_type", "") or "").upper()
    if doc_type and doc_type != "J":
        return False
    if getattr(ref, "volume", "") or getattr(ref, "issue", ""):
        return True
    venue = (getattr(ref, "venue", "") or "").strip()
    return bool(venue and JOURNAL_CITE_RE.search(raw))


def _fabrication_risk(ref, result) -> tuple[str, list[str]]:
    """给“待核实”文献分一个疑似编造的风险等级（high / medium / low）。

    只影响人工核对的先后顺序，不改变结论：所有文献仍然是“待核实”，不会写成“确认不存在”。
    - high：DOI 在 Crossref、DataCite、doi.org 都查不到；或英文期刊格式的文献在 Crossref
      连相近记录都没有（最高相似度 < 0.7）。英文期刊是 Crossref 覆盖最好的类型，大模型编造
      的参考文献常带看似正常的卷期页码却查无此文。
    - medium：英文期刊论文只找到 0.7–0.85 的弱匹配记录（可能是题名/作者写错）。
    - low：图书、报告、政府文件、学位论文、中文文献等 Crossref 收录本来就少的类型；
      查不到很正常，不提示编造。
    """
    if AI_RESIDUE_RE.search(getattr(ref, "raw", "") or ""):
        return "high", ["参考文献原文残留大模型对话文字：Regenerate response 等"]
    if getattr(result, "doi_not_found", False):
        return "high", ["DOI 在 Crossref、DataCite 和 doi.org 都查不到"]
    if not _journal_like(ref):
        return "low", []
    best = result.candidates[0][0] if result.candidates else 0.0
    if best < JOURNAL_RISK_HIGH_SCORE:
        signals = ["英文期刊格式的文献，Crossref 按题名检索没有足够相近的记录"]
        signals.append(f"最相近记录相似度 {best:.2f}" if result.candidates else "Crossref 没有返回类似记录")
        return "high", signals
    return "medium", [f"英文期刊论文，Crossref 只检索到相似度 {best:.2f} 的弱匹配记录"]


def _version_ambiguous(ref, result) -> bool:
    """题名检索的候选里有多个同题名、不同 DOI 的版本，且最佳记录来源与文中不符：跳过，不报 DOI 张冠李戴。

    只看“同题名多版本”不够：两份同题名记录都来自 CVPR 时，DOI 指向另一篇仍然是错误，
    不能因为候选多就吞掉。必须同时满足“最佳记录的来源与文中发表来源明显不同”，
    与 citation_metadata._ambiguous_version 的判断保持一致。
    """
    same_title = []
    for _, record in (result.candidates or []):
        if max((_title_similarity(ref.title, t) for t in _titles(record)), default=0.0) >= 0.95:
            same_title.append(record)
    dois = {str(record.get("DOI") or "").lower() for record in same_title if record.get("DOI")}
    if len(dois) < 2 or not ref.venue:
        return False
    best = result.record or {}
    titles = best.get("container-title") or [""]
    best_venue = str(titles[0]) if titles else ""
    if not best_venue or _has_cjk(ref.venue) != _has_cjk(best_venue):
        return False
    return SequenceMatcher(None, _normalize(ref.venue), _normalize(best_venue)).ratio() < 0.6


def _can_resolve(ref) -> bool:
    """题名或标识符至少有一个，且解析置信度不是“基本没解析出来”。

    古籍/方志的 title 可能是年份或编者，但《》中有可靠书名，仍可尝试图书源。
    """
    if ref.confidence < 0.5:
        return False
    if (ref.doi or ref.arxiv_id) and ref.confidence >= 0.5:
        return True
    if _is_chinese_book(ref) and _book_base_title(ref.raw or ""):
        return True
    return bool((ref.title or "").strip())


def _reference_kind(ref) -> str:
    """把覆盖不到的中文文献再分成学位论文/图书/会议/网页，便于给出更准确的提示。"""
    raw = f"{getattr(ref, 'raw', '') or ''} {getattr(ref, 'title', '') or ''}"
    venue = getattr(ref, "venue", "") or ""
    doc_type = (getattr(ref, "doc_type", "") or "").upper()
    if doc_type == "D" or re.search(
            r"硕士|博士|学位论文|dissertation|doctoral\s+thesis|master['’]?s\s+thesis|ph\.?d\.?\s+(?:thesis|dissertation)",
            raw, re.I):
        return "thesis"
    if doc_type == "C" or re.search(r"会议|conference|symposium|workshop|文摘选集|会刊", raw, re.I):
        return "conference"
    if re.search(r"取自\s*https?://|新华网|人民网|光明网|中国新闻网|央视网|新浪网|搜狐网|网易网", raw, re.I):
        return "news"
    if doc_type in ("M", "G", "Z", "R") or "出版社" in (raw + venue) or re.search(
            r"\b(?:University Press|Press|Publishing|Publishers|Books)\b|\(pp\.", raw + venue, re.I):
        return "book"
    return ""


def _uncovered_reason(ref) -> tuple[str, str] | None:
    """Crossref 覆盖不到这条文献的原因：(原因代码, 说明)；能覆盖时返回 None。"""
    query_title = _book_base_title(ref.raw or "") or ref.title
    has_cjk = _has_cjk(query_title) or any(_has_cjk(a) for a in ref.authors[:1])
    kind = _reference_kind(ref)
    kind_messages = {
        "thesis": "该文献是学位论文，期刊数据库和 Crossref 通常不收录学位论文，系统无法自动核验；"
                  "请到知网/万方学位论文库或学校图书馆人工核对。",
        "book": "该文献是图书/专著（含章节），期刊数据库覆盖有限，系统无法自动核验；"
                "请结合豆瓣读书、图书馆目录或出版社页面人工核对。",
        "conference": "该文献是会议论文/会议文摘，公开期刊库检索不稳定，系统无法自动核验；"
                      "请到会议论文集或万方/知网人工核对。",
        "news": "该文献是新闻/网页来源，不属于学术期刊数据库核验范围；"
                "请直接打开原文链接核对。",
    }
    if kind:
        return ("cjk_not_supported" if has_cjk else "type_not_supported", kind_messages[kind])
    if has_cjk:
        return ("cjk_not_supported", "中文期刊文献在 Crossref/维普未找到可靠记录，系统暂时无法自动核验。"
                "这不代表文献有问题，请点击下方链接到知网、万方等数据库核对。")
    if ref.doc_type in UNCOVERED_TYPES:
        kind = UNCOVERED_TYPES[ref.doc_type]
        return ("type_not_supported", f"该文献是{kind}，Crossref 对这类文献收录很少，系统无法自动核验，请人工核对。")
    return None


def _record_title(record: dict) -> str:
    titles = record.get("title") or [""]
    return str(titles[0]) if titles else ""


def _title_usable(ref) -> bool:
    """题名太短或只是年份时不拿去检索；《》中的主书名可作为补救检索词。"""
    raw = getattr(ref, "raw", "") or ""
    explicit_book = bool(re.search(r"《[^》]{2,80}》", raw))
    title = _book_base_title(raw) or (getattr(ref, "title", "") or "").strip()
    min_length = 2 if explicit_book else 4
    if len(title) < min_length or re.fullmatch(r"\d{4}", title):
        return False
    return bool(re.search(r"[\u4e00-\u9fffA-Za-z]", title))


def _manual_query(ref) -> str:
    """人工核验检索词：优先用《》里的主书名，否则用清理后的解析题名，最后才退回原文。"""
    raw = (getattr(ref, "raw", "") or "").strip()
    book = re.search(r"《([^》]{2,80})》", raw)
    if book:
        # 《浏阳市志·交通运输》的具体卷篇在数据库里未必单独收录，先核对整部方志
        return re.split(r"[·•・]", book.group(1), maxsplit=1)[0].strip()
    title = (getattr(ref, "title", "") or "").strip()
    # 中文 APA/GB/T 常见“标题.期刊名”之间没有空格，解析器可能把期刊名粘进题名。
    # 直接拿“标题.期刊名”去检索会搜不到任何结果，这里只保留点号前的主标题。
    title = CJK_GLUED_VENUE_RE.split(title, maxsplit=1)[0].strip(" .．。;；")
    if title and _title_usable(ref.model_copy(update={"title": title})):
        return title
    return re.sub(r"^\[\d+\]\s*", "", raw)[:160]


def _search_links(ref) -> list[Evidence]:
    """自动数据库覆盖不到时，给出万方/必应精确题名/知网等人工核验入口。"""
    raw = _manual_query(ref)
    if not raw:
        return []
    query = quote(raw[:120])
    # 精确短语检索，避免搜索引擎把标题拆成常见词后返回大量无关结果
    exact_query = quote(f'"{raw[:120].replace(chr(34), " ")}"')
    return [
        Evidence(label="万方", text="在万方检索", url=f"https://s.wanfangdata.com.cn/paper?q={query}"),
        Evidence(label="必应网页", text="精确题名搜网页", url=f"https://www.bing.com/search?q={exact_query}"),
        Evidence(label="中国知网", text="在知网检索（可能需安全验证）",
                 url=f"https://kns.cnki.net/kns8s/defaultresult/index?kw={query}"),
        Evidence(label="Google Scholar", text="在 Google Scholar 检索",
                 url=f"https://scholar.google.com/scholar?q={query}"),
        Evidence(label="百度学术", text="在百度学术检索", url=f"https://xueshu.baidu.com/s?wd={query}"),
        Evidence(label="豆瓣读书", text="在豆瓣读书检索",
                 url=f"https://book.douban.com/subject_search?search_text={query}"),
    ]


def _record_url(record: dict) -> str:
    doi = str(record.get("DOI") or "")
    return str(record.get("URL") or "") or (f"https://doi.org/{doi}" if doi else "")
