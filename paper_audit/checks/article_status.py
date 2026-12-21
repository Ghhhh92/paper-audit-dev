"""论文自身状态：检查论文本身是否被撤稿、撤回、发布关注声明或更正/勘误。

与前两项文献核查的区别：
- `reference_existence` 查的是“参考文献表中的某条文献是否真实存在”；
- 本项查的是“正在审查的这篇论文本身”的外部状态，避免把撤稿论文当作正常论文继续阅读。

在线：从论文首页/前两页提取 DOI（并由文件名给出候选 DOI），查询 Crossref 的
`updated-by` / `relation` / `retracted` 字段；Crossref 未挂状态关系时补查 Europe PMC
（pubType / commentCorrection，默认开启）和 OpenAlex `is_retracted`（可选开启）；
找不到可靠 DOI 时按论文标题检索。
离线：只识别首页明示的 RETRACTED / WITHDRAWN / EXPRESSION OF CONCERN 标记；
没有联网能力且无明示标记时返回“无法评估”，不推断论文状态。

reason_code：
    article_retracted              本文已被撤稿            确认问题
    article_withdrawn              本文已被撤回            确认问题
    article_expression_of_concern  本文存在关注声明        确认问题
    article_corrected              本文有更正/勘误记录     提示
    article_status_offline         离线未核验论文自身状态   无法评估
    article_status_lookup_failed   外部查询失败            无法评估
"""

from __future__ import annotations

import html
import re
import time
from pathlib import Path
from typing import Any, Optional

from ..models import Evidence, Location, PaperDoc, Reference, Severity, Status
from . import _crossref, register
from .base import Check, CheckContext, CheckOutcome

# 兼容 “doi:10.xxxx/...”“https://doi.org/10.xxxx/...”“10.xxxx/...”
_DOI_RE = re.compile(r"(?<![\w])10\.\d{4,9}/[^\s\"'<>]+", re.I)
_RETRACTED_TITLE_RE = re.compile(r"^\s*(?:RETRACTED(?:\s+ARTICLE)?|WITHDRAWN)\s*[:：.\-–—]?\s*", re.I)
_STATUS_PREFIX_RE = re.compile(
    r"^\s*(?:RETRACTED(?:\s+ARTICLE)?|WITHDRAWN(?:\s+ARTICLE)?|"
    r"(?:EDITORIAL\s+)?EXPRESSION\s+OF\s+CONCERN|CORRECTION|ERRATUM|CORRIGENDUM)\s*[:：.\-–—]?\s*",
    re.I)

_KIND_META = {
    "retraction": ("article_retracted", "本文已被撤稿", Status.CONFIRMED, Severity.MAJOR),
    "withdrawal": ("article_withdrawn", "本文已被撤回", Status.CONFIRMED, Severity.MAJOR),
    "concern": ("article_expression_of_concern", "本文存在关注声明", Status.CONFIRMED, Severity.MAJOR),
    "correction": ("article_corrected", "本文有更正/勘误记录", Status.ADVISORY, Severity.MINOR),
}
_KIND_PHRASES = {
    "retraction": ("撤稿", "retraction"),
    "withdrawal": ("撤回", "withdrawal"),
    "concern": ("关注声明", "expression of concern"),
    "correction": ("更正/勘误", "correction/erratum"),
}


@register
class ArticleStatusCheck(Check):
    id = "article_status"
    name = "论文自身状态"
    description = "检查论文本身是否被撤稿、撤回、发布关注声明或更正/勘误，并展示外部状态标记。"
    order = 5
    default_config = {"check_crossref": True, "check_europepmc": True, "check_openalex": False}
    EUROPEPMC_SEARCH = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
    OPENALEX_WORKS = "https://api.openalex.org/works"

    def run(self, ctx: CheckContext) -> CheckOutcome:
        doc = ctx.doc
        local_kind, local_line = _local_notice(doc)
        if local_kind:
            return self._local_outcome(doc, local_kind, local_line)

        http = ctx.services.http
        if http is None:
            return self.not_assessable(
                "article_status_offline", "离线模式，未核验论文自身撤稿/更正状态",
                "需要联网查询 Crossref 等外部数据库；离线时只识别 PDF 首页明示的撤稿/撤回/关注声明标记，"
                "未发现明示标记不代表论文状态正常。")
        if not any(ctx.cfg(key, default) for key, default in (
                ("check_crossref", True), ("check_europepmc", True), ("check_openalex", False))):
            return self.not_applicable("已关闭论文自身状态的外部查询")

        cross_records, errors = ([], [])
        cross_seconds = 0.0
        if ctx.cfg("check_crossref", True):
            t0 = time.perf_counter()
            cross_records, errors = _collect_records(http, doc)
            cross_seconds = time.perf_counter() - t0
        records: list[tuple[str, dict, str]] = [(doi, record, "Crossref") for doi, record in cross_records]
        t1 = time.perf_counter()
        extra_records, extra_errors = _collect_extra_records(
            http, doc, records,
            use_epmc=ctx.cfg("check_europepmc", True),
            use_openalex=ctx.cfg("check_openalex", False))
        extra_seconds = time.perf_counter() - t1
        records.extend(extra_records)
        errors.extend(extra_errors)
        if not records:
            if errors:
                return self.not_assessable(
                    "article_status_lookup_failed", "论文自身状态查询失败",
                    "未能从 Crossref / Europe PMC 等外部数据库取得这篇论文的元数据，本次无法确认其撤稿/更正状态。"
                    + f"（技术信息：{errors[0]}）")
            return self.not_applicable("未能定位这篇论文的外部记录，未发现撤稿/更正标记")

        # 不同来源可能重复报告同一状态（如 Crossref 与 Europe PMC 都标撤稿）；
        # 按状态种类合并声明 DOI/来源，再只取最严重的一种状态，避免重复发现项。
        event_by_kind: dict[str, dict] = {}
        for doi, record, source in records:
            for kind, notice_dois, note in _status_events(record):
                entry = event_by_kind.setdefault(
                    kind, {"notice_dois": [], "notes": [], "sources": [], "records": []})
                for notice_doi in notice_dois:
                    value = notice_doi.lower()
                    if value and value not in entry["notice_dois"]:
                        entry["notice_dois"].append(value)
                if note and note not in entry["notes"]:
                    entry["notes"].append(note)
                if source not in entry["sources"]:
                    entry["sources"].append(source)
                entry["records"].append((doi, record, source))

        findings = []
        if event_by_kind:
            kind = next(k for k in ("retraction", "withdrawal", "concern", "correction")
                        if k in event_by_kind)
            entry = event_by_kind[kind]
            reason_code, title, status, severity = _KIND_META[kind]
            notice_dois = entry["notice_dois"]
            notice_text = "、".join(notice_dois)
            if kind == "correction":
                message = ("外部数据库显示这篇论文有更正/勘误记录"
                           + (f"（更正声明 DOI：{notice_text}）" if notice_text else "")
                           + "。请核对期刊发布的更正内容，确认当前版本是否已修订。")
            elif kind == "concern":
                message = ("外部数据库显示这篇论文存在关注声明（expression of concern）"
                           + (f"（声明 DOI：{notice_text}）" if notice_text else "")
                           + "。关注声明不等于最终撤稿，但说明期刊正在核查论文，请谨慎引用。")
            else:
                word = "撤稿" if kind == "retraction" else "撤回"
                message = (f"外部数据库显示这篇论文已被{word}"
                           + (f"（{word}声明 DOI：{notice_text}）" if notice_text else "")
                           + f"。请停止引用该文，并核对期刊{word}声明页面的具体原因。")
            for note in entry["notes"]:
                message += f" 说明：{note}"
            source_names = entry["sources"]
            primary_doi, primary_record, _ = entry["records"][0]
            canonical_doi = str(primary_record.get("DOI") or primary_doi)
            url = f"https://doi.org/{canonical_doi}" if canonical_doi else ""
            evidence = []
            seen_evidence = set()
            for source in source_names:
                _, record, _ = next(item for item in entry["records"] if item[2] == source)
                rec_doi = str(record.get("DOI") or canonical_doi)
                key = (source, rec_doi)
                if key in seen_evidence:
                    continue
                seen_evidence.add(key)
                evidence.append(Evidence(
                    label=f"{source} 记录",
                    text=f"{_record_title(record)}（DOI：{rec_doi or '未知'}）",
                    url=f"https://doi.org/{rec_doi}" if rec_doi else ""))
            for notice_doi in notice_dois:
                evidence.append(Evidence(label=f"{_KIND_PHRASES[kind][0]}声明",
                                         text=f"DOI：{notice_doi}", url=f"https://doi.org/{notice_doi}"))
            match_basis, identity_confidence, exempt = _match_identity(doc, primary_record)
            findings.append(self.finding(
                status, reason_code, title, severity=severity, message=message,
                location=_title_location(doc), evidence=evidence,
                details={"article_doi": canonical_doi, "queried_doi": primary_doi,
                         "status": kind, "notice_dois": notice_dois,
                         "source": "、".join(source_names), "sources": source_names,
                         "record_title": _record_title(primary_record),
                         "match_basis": match_basis,
                         "identity_confidence": identity_confidence,
                         "ocr_downgrade_exempt": exempt}))
            worst = kind
            summary = f"外部记录显示论文状态：{_KIND_PHRASES[worst][0]}。"
        else:
            summary = f"已查询 {len(records)} 条外部记录，未发现撤稿/撤回/关注/更正标记。"
        return CheckOutcome(findings=findings, summary=summary,
                            details={"checked_records": len(records),
                                     "article_dois": list(dict.fromkeys(doi for doi, _, _ in records)),
                                     "sources": list(dict.fromkeys(source for _, _, source in records)),
                                     "timings": {"crossref_seconds": round(cross_seconds, 3),
                                                 "extra_seconds": round(extra_seconds, 3)}})

    def _local_outcome(self, doc: PaperDoc, kind: str, line) -> CheckOutcome:
        reason_code, title, status, severity = _KIND_META[kind]
        location = Location(page=line.page, bboxes=[line.bbox], quote=line.text[:120])
        f = self.finding(
            status, reason_code, title, severity=severity,
            message=f"PDF 首页/前两页出现“{line.text.strip()[:100]}”标记；这通常是期刊添加的"
                    f"{_KIND_PHRASES[kind][0]}标识。请以期刊官方页面为准。",
            location=location, evidence=[Evidence(label="原文标记", text=line.text[:200], location=location)],
            details={"status": kind, "source": "pdf_marker"})
        return CheckOutcome(findings=[f], summary=f"PDF 中发现{_KIND_PHRASES[kind][0]}标记。",
                            details={"pdf_marker": kind})


def _local_notice(doc: PaperDoc) -> tuple[str, Any] | None:
    """只识别首页/前两页明示的论文状态标记，避免把正文讨论撤稿的句子当成本文状态。"""
    strong = [
        (re.compile(r"\bthis\s+(?:article|paper|study)\s+(?:has\s+been|was)\s+retracted\b", re.I), "retraction"),
        (re.compile(r"\bthis\s+(?:article|paper|study)\s+(?:has\s+been|was)\s+withdrawn\b", re.I), "withdrawal"),
        (re.compile(r"^\s*(?:RETRACTED(?:\s+ARTICLE)?|RETRACTION\s+NOTICE)\b"), "retraction"),
        (re.compile(r"^\s*WITHDRAWN(?:\s+ARTICLE)?\b"), "withdrawal"),
        (re.compile(r"^\s*(?:EDITORIAL\s+)?EXPRESSION\s+OF\s+CONCERN\b"), "concern"),
        (re.compile(r"^\s*(?:CORRECTION|ERRATUM|CORRIGENDUM)\s*(?:TO|:|-|–)\s*", re.I), "correction"),
    ]
    for page in doc.pages[:2]:
        for line in page.lines:
            if line.kind in ("references", "table", "figure"):
                continue
            text = line.text.strip()
            if not text or len(text) > 300:
                continue
            for pattern, kind in strong:
                if pattern.search(text):
                    return kind, line
    return None, None


def _extract_dois(text: str) -> list[str]:
    out = []
    for match in _DOI_RE.finditer(text or ""):
        doi = match.group(0).strip().rstrip(".,;:)]}>\u3002\uff0c\uff1b")
        doi = doi.lower()
        if doi.count("/") >= 1 and len(doi) >= 8 and doi not in out:
            out.append(doi)
    return out


def _article_dois(doc: PaperDoc) -> list[tuple[str, str]]:
    """返回 [(doi, source)]；source 是 text（首页/前两页正文）或 filename（文件名编码 DOI）。"""
    candidates: list[tuple[str, str]] = []
    for page in doc.pages[:2]:
        for line in page.lines:
            if line.kind in ("references", "table"):
                continue
            for doi in _extract_dois(line.text):
                if all(existing != doi for existing, _ in candidates):
                    candidates.append((doi, "text"))
    for doi in _filename_dois(doc.filename):
        if all(existing != doi for existing, _ in candidates):
            candidates.append((doi, "filename"))
    return candidates[:6]


def _filename_dois(filename: str) -> list[str]:
    """从常见命名 “10-3390-molecules27123828.pdf”/“10-1002-ctm2-707.pdf” 还原 DOI 候选。"""
    stem = Path(filename or "").stem
    match = re.match(r"^(10)[-_](\d{4,9})[-_](.+)$", stem)
    if not match:
        return []
    registrant, suffix = match.group(2), match.group(3).strip("-_")
    out = [f"10.{registrant}/{suffix}".lower()]

    def add(value: str) -> None:
        value = value.lower()
        if value not in out:
            out.append(value)

    # Wiley 等旧式 DOI 把末段点号在文件名里写成连字符：ctm2-707 → ctm2.707
    if "-" in suffix:
        head, tail = suffix.rsplit("-", 1)
        add(f"10.{registrant}/{head}.{tail}")
    # PLOS 文件名 “10-1371-journal-pone-0121529” 对应 DOI “10.1371/journal.pone.0121529”
    plos = re.match(r"^journal-([a-z]+)-(\d+)$", suffix, re.I)
    if plos:
        add(f"10.{registrant}/journal.{plos.group(1)}.{plos.group(2)}")
    # 多段 DOI 的每个连字符都可能实际是点号（jci-insight-129270 → jci.insight.129270）：
    # 对 2–4 个连字符枚举把其中若干连字符替换成点号的写法（先少后多），最多 8 个候选。
    hyphens = [m.start() for m in re.finditer(r"-", suffix)]
    if 2 <= len(hyphens) <= 4:
        variants = []
        for mask in range(1, 1 << len(hyphens)):
            chars = list(suffix)
            for bit, pos in enumerate(hyphens):
                if mask & (1 << bit):
                    chars[pos] = "."
            variants.append(("".join(chars), mask.bit_count()))
        for variant, _ in sorted(variants, key=lambda x: (x[1], -x[0].rfind("."))):
            add(f"10.{registrant}/{variant}")
            if len(out) >= 8:
                break
    return out


def _record_title(record: dict) -> str:
    value = _crossref._title(record) or ""
    value = re.sub(r"</?[A-Za-z][^>]{0,120}>", " ", html.unescape(value))
    return re.sub(r"\s+", " ", value).strip()


def _container_titles(record: dict) -> list[str]:
    values: list[str] = []
    for key in ("container-title", "short-container-title", "container_title", "journal-title"):
        value = record.get(key)
        if isinstance(value, list):
            values.extend(str(x) for x in value if x)
        elif isinstance(value, str) and value:
            values.append(value)
    journal_info = record.get("journalInfo")
    if isinstance(journal_info, dict):
        journal = journal_info.get("journal")
        if isinstance(journal, dict) and journal.get("title"):
            values.append(str(journal["title"]))
    return values


def _title_matches(doc: PaperDoc, record: dict) -> float:
    # 扫描件/部分出版社 PDF 的首页标题被误提取成期刊名（“PLOS ONE”“Reproductive Biology and
    # Endocrinology”）。此时按期刊容器名匹配记录，避免把按 DOI 查到的正确记录过滤掉。
    doc_title = (doc.title or "").strip()
    if doc_title:
        norm_doc = _crossref._normalize(doc_title)
        if len(norm_doc) >= 4:
            for container in _container_titles(record):
                norm_container = _crossref._normalize(container)
                if norm_container and norm_doc == norm_container:
                    return 1.0
    if not doc_title:
        return 0.0
    clean_doc = _STATUS_PREFIX_RE.sub("", doc_title).strip()
    best = 0.0
    norm_doc = _crossref._normalize(clean_doc)
    for raw in _crossref._titles(record):
        title = _STATUS_PREFIX_RE.sub("", str(raw or "")).strip()
        best = max(best, _crossref._title_similarity(clean_doc, title))
        # 首页标题漏提取副标题/开头词（IJN 等）：文档标题是记录题名的连续子串且覆盖过半时，
        # 仍视为同一篇论文，避免按文件名 DOI 查到的正确记录被 0.85 阈值过滤。
        norm_title = _crossref._normalize(title)
        if len(norm_doc) >= 20 and len(norm_title) >= 20 and norm_doc in norm_title:
            coverage = len(norm_doc) / len(norm_title)
            if coverage >= 0.5:
                best = max(best, 0.85 + 0.15 * coverage)
    return best


def _match_identity(doc: PaperDoc, record: dict) -> tuple[str, str, bool]:
    """返回 (匹配依据, 身份置信度, 是否豁免 OCR 降级)。

    外部数据库只要 DOI 与 PDF 题名同时对齐，撤稿状态就不依赖扫描页的 OCR 文字，
    因而可以保留“确认问题”；仅题名检索或弱匹配时仍按扫描页规则降级。
    """
    basis = str(record.get("_pa_match_basis") or "")
    score = _title_matches(doc, record)
    if basis.startswith("doi_") and score >= 0.85:
        return basis, "high", True
    if basis == "title_search" and score >= 0.85:
        return basis, "medium", False
    if score >= 0.85:
        return basis or "title_match", "medium", False
    return basis or "weak", "low", False


def _collect_records(http, doc: PaperDoc) -> tuple[list[tuple[str, dict]], list[str]]:
    records: list[tuple[str, dict]] = []
    errors: list[str] = []
    seen_dois: set[str] = set()
    for doi, source in _article_dois(doc):
        if doi in seen_dois:
            continue
        seen_dois.add(doi)
        try:
            record = _crossref._lookup_doi(http, doi)
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
            continue
        if not record:
            continue
        score = _title_matches(doc, record)
        if source == "filename" and score < 0.85:
            continue
        if source == "text" and score and score < 0.6:
            continue
        basis = "doi_text_title" if source == "text" else "doi_filename_title"
        records.append((doi, {**record, "_pa_match_basis": basis}))
    if records and any(_status_events(record) for _, record in records):
        return records, errors
    # 没找到时按标题检索；正式版/预印本/文件名有误时，题名检索可作为兜底
    title = (doc.title or "").strip()
    if not title or len(title) < 8:
        return records, errors
    try:
        loc = _title_location(doc)
        ref = Reference(label="", raw=title, title=title, location=loc)
        scored = _crossref._search(http, ref)
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {exc}")
        return records, errors
    for score, record in scored[:3]:
        sim = _title_matches(doc, record)
        if score >= 0.85 and sim >= 0.85:
            doi = str(record.get("DOI") or "").lower()
            if all(existing != doi for existing, _ in records):
                records.append((doi, {**record, "_pa_match_basis": "title_search"}))
            break
    return records, errors


def _fetch_status_json(http, cache_key: str, url: str, params: Optional[dict] = None):
    """带缓存的状态查询 JSON 请求；404 表示无记录，其他非 200 视为查询错误。"""
    def fetch():
        resp = _crossref._get(http, url, params)
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}")
        return resp.json()
    return _crossref._cached_fetch(cache_key, fetch)


def _epmc_record(item: dict, doi: str) -> dict:
    """把 Europe PMC core 记录转换成与 Crossref 记录兼容的状态事件结构。"""
    pub_types = item.get("pubTypeList", {}).get("pubType", [])
    if isinstance(pub_types, str):
        pub_types = [pub_types]
    updated_by: list[dict] = []
    retracted = False
    for pub_type in pub_types or []:
        text = str(pub_type or "").lower()
        if "retracted publication" in text:
            retracted = True
        elif "withdrawn publication" in text:
            updated_by.append({"type": "withdrawal", "DOI": ""})
    comments = item.get("commentCorrectionList", {}).get("commentCorrection", [])
    if isinstance(comments, dict):
        comments = [comments]
    for comment in comments or []:
        if not isinstance(comment, dict):
            continue
        type_text = str(comment.get("type") or "")
        low = type_text.lower()
        if "retract" in low and "retraction of publication" not in low:
            kind = "retraction"
        elif "withdraw" in low:
            kind = "withdrawal"
        elif "concern" in low:
            kind = "concern"
        elif any(word in low for word in ("correct", "erratum", "corrigend")):
            kind = "correction"
        else:
            continue
        reference = str(comment.get("reference") or "")
        notice_dois = _extract_dois(reference)
        updated_by.append({"type": kind, "DOI": notice_dois[0] if notice_dois else "",
                           "label": type_text})
    title = item.get("title") or ""
    journal = ((item.get("journalInfo") or {}).get("journal") or {}) if isinstance(item.get("journalInfo"), dict) else {}
    journal_title = journal.get("title") if isinstance(journal, dict) else ""
    return {
        "DOI": str(item.get("doi") or doi),
        "title": [title],
        "container-title": [journal_title] if journal_title else [],
        "updated-by": updated_by,
        "retracted": retracted,
        "retraction_note": "Europe PMC 将这篇论文标记为 Retracted Publication" if retracted else "",
    }


def _europepmc_lookup(http, doi: str) -> Optional[dict]:
    data = _fetch_status_json(
        http, f"europepmc:status:{doi.lower()}", ArticleStatusCheck.EUROPEPMC_SEARCH,
        {"query": f'DOI:"{doi}"', "format": "json", "resultType": "core"})
    if not isinstance(data, dict):
        return None
    results = data.get("resultList", {}).get("result", [])
    if not isinstance(results, list):
        return None
    for item in results:
        if not isinstance(item, dict):
            continue
        item_doi = str(item.get("doi") or "").lower()
        if item_doi == doi.lower():
            return _epmc_record(item, doi)
    return None


def _openalex_lookup(http, doi: str) -> Optional[dict]:
    data = _fetch_status_json(
        http, f"openalex:status:{doi.lower()}",
        f"{ArticleStatusCheck.OPENALEX_WORKS}/https://doi.org/{doi}")
    if not isinstance(data, dict):
        return None
    title = str(data.get("title") or data.get("display_name") or "")
    retracted = bool(data.get("is_retracted"))
    return {
        "DOI": doi,
        "title": [title],
        "retracted": retracted,
        "retraction_note": "OpenAlex 将这篇论文标记为 is_retracted=true" if retracted else "",
    }


def _external_title_ok(doc: PaperDoc, record: dict, source_kind: str) -> bool:
    score = _title_matches(doc, record)
    if not (doc.title or "").strip():
        return True
    if source_kind == "filename":
        return score >= 0.85
    return not score or score >= 0.6


def _collect_extra_records(http, doc: PaperDoc, records: list[tuple[str, dict, str]],
                           *, use_epmc: bool, use_openalex: bool) -> tuple[list[tuple[str, dict, str]], list[str]]:
    """Crossref 之外的状态来源：Europe PMC（默认）与 OpenAlex（可选）。

    只查询论文首页提取到的 DOI 候选（及 Crossref 已定位到的 DOI）；标题校验规则与 Crossref 一致。
    Crossref 已明确给出撤稿/撤回/关注声明时，不再重复查询该 DOI 的其他来源。
    """
    if not use_epmc and not use_openalex:
        return [], []
    extra: list[tuple[str, dict, str]] = []
    errors: list[str] = []
    candidates: list[tuple[str, str]] = list(_article_dois(doc))
    for doi, _, _ in records:
        if all(existing.lower() != doi.lower() for existing, _ in candidates):
            candidates.append((doi, "text"))
    for doi, source_kind in candidates:
        existing = [record for rec_doi, record, _ in records
                    if rec_doi.lower() == doi.lower()]
        strong = any(any(kind in ("retraction", "withdrawal", "concern")
                         for kind, _, _ in _status_events(record)) for record in existing)
        if strong:
            continue
        found_strong = False
        extra_basis = "doi_text_title" if source_kind == "text" else "doi_filename_title"
        if use_epmc:
            try:
                record = _europepmc_lookup(http, doi)
            except Exception as exc:
                errors.append(f"Europe PMC {type(exc).__name__}: {exc}")
                record = None
            if record and _external_title_ok(doc, record, source_kind):
                extra.append((doi, {**record, "_pa_match_basis": extra_basis}, "Europe PMC"))
                found_strong = any(kind in ("retraction", "withdrawal", "concern")
                                   for kind, _, _ in _status_events(record))
        if use_openalex and not found_strong:
            try:
                record = _openalex_lookup(http, doi)
            except Exception as exc:
                errors.append(f"OpenAlex {type(exc).__name__}: {exc}")
                record = None
            if record and _external_title_ok(doc, record, source_kind):
                extra.append((doi, {**record, "_pa_match_basis": extra_basis}, "OpenAlex"))
    return extra, errors


def _normalize_update_type(raw: Any) -> str:
    return re.sub(r"[^a-z]+", "_", str(raw or "").lower()).strip("_")


def _classify_update(type_text: str, label_text: str = "") -> Optional[str]:
    text = f"{type_text} {label_text}".lower()
    if "retract" in text:
        return "retraction"
    if "withdraw" in text:
        return "withdrawal"
    if "concern" in text:
        return "concern"
    if any(word in text for word in ("correct", "erratum", "corrigend")):
        return "correction"
    return None


def _status_events(record: dict) -> list[tuple[str, list[str], str]]:
    """从 Crossref 记录提取状态事件；返回 [(kind, notice_dois, note)]，按严重程度去重。"""
    events: list[tuple[str, list[str], str]] = []
    seen: set[str] = set()

    def add(kind: Optional[str], notice_doi: str = "", note: str = "") -> None:
        if not kind or kind in seen:
            return
        seen.add(kind)
        events.append((kind, [notice_doi.lower()] if notice_doi else [], note))

    for update in record.get("updated-by") or []:
        if not isinstance(update, dict):
            continue
        kind = _classify_update(_normalize_update_type(update.get("type")), str(update.get("label") or ""))
        add(kind, str(update.get("DOI") or ""), str(update.get("update-time") or ""))
    relation = record.get("relation") or {}
    if isinstance(relation, dict):
        for key, value in relation.items():
            if "retract" in str(key).lower() or "withdraw" in str(key).lower():
                items = value if isinstance(value, list) else [value]
                notice_doi = ""
                for item in items:
                    if isinstance(item, dict) and item.get("id"):
                        notice_doi = str(item.get("id"))
                        break
                add("retraction" if "retract" in str(key).lower() else "withdrawal", notice_doi)
    if record.get("retracted"):
        add("retraction", "", str(record.get("retraction_note") or ""))
    title = _crossref._title(record) or ""
    if _RETRACTED_TITLE_RE.match(title):
        add("retraction", "", "外部记录题名带 RETRACTED/WITHDRAWN 前缀")
    if re.match(r"^\s*(?:EDITORIAL\s+)?EXPRESSION\s+OF\s+CONCERN\b", title, re.I):
        add("concern")
    order = {"retraction": 0, "withdrawal": 1, "concern": 2, "correction": 3}
    events.sort(key=lambda item: order.get(item[0], 9))
    return events


def _title_location(doc: PaperDoc) -> Location:
    """状态结论高亮位置：优先首页第一行，其次第一页整页。"""
    for page in doc.pages[:1]:
        for line in page.lines:
            if line.bbox:
                return Location(page=line.page, bboxes=[line.bbox], quote=line.text[:120])
        if page.width and page.height:
            return Location(page=page.number, bboxes=[(0, 0, page.width, page.height)])
    return Location(page=1, bboxes=[(0, 0, 1, 1)])