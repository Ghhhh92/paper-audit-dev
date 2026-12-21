"""论文自身状态：检查论文本身是否被撤稿、撤回、发布关注声明或更正/勘误。

与前两项文献核查的区别：
- `reference_existence` 查的是“参考文献表中的某条文献是否真实存在”；
- 本项查的是“正在审查的这篇论文本身”的外部状态，避免把撤稿论文当作正常论文继续阅读。

在线：从论文首页/前两页提取 DOI（并由文件名给出候选 DOI），查询 Crossref 的
`updated-by` / `relation` / `retracted` 字段；找不到可靠 DOI 时按论文标题检索。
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
from pathlib import Path
from typing import Any, Optional

from ..models import Evidence, Location, PaperDoc, Reference, Severity, Status
from . import _crossref, register
from .base import Check, CheckContext, CheckOutcome

_DOI_RE = re.compile(r"(?<![\w/])10\.\d{4,9}/[^\s\"'<>]+", re.I)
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
    default_config = {"check_crossref": True}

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
        if not ctx.cfg("check_crossref", True):
            return self.not_applicable("已关闭论文自身状态的 Crossref 查询")

        records, errors = _collect_records(http, doc)
        if not records:
            if errors:
                return self.not_assessable(
                    "article_status_lookup_failed", "论文自身状态查询失败",
                    "未能从 Crossref 取得这篇论文的元数据，本次无法确认其撤稿/更正状态。"
                    + f"（技术信息：{errors[0]}）")
            return self.not_applicable("未能定位这篇论文的外部记录，未发现撤稿/更正标记")

        findings = []
        seen: set[tuple[str, str]] = set()
        for doi, record in records:
            for kind, notice_dois, note in _status_events(record):
                key = (kind, ",".join(sorted(notice_dois)))
                if key in seen:
                    continue
                seen.add(key)
                reason_code, title, status, severity = _KIND_META[kind]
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
                if note:
                    message += f" 说明：{note}"
                canonical_doi = str(record.get("DOI") or doi)
                url = f"https://doi.org/{canonical_doi}" if canonical_doi else ""
                evidence = [Evidence(
                    label="Crossref 记录",
                    text=f"{_record_title(record)}（DOI：{canonical_doi or '未知'}）",
                    url=url)]
                for notice_doi in notice_dois:
                    evidence.append(Evidence(label=f"{_KIND_PHRASES[kind][0]}声明",
                                             text=f"DOI：{notice_doi}", url=f"https://doi.org/{notice_doi}"))
                findings.append(self.finding(
                    status, reason_code, title, severity=severity, message=message,
                    location=_title_location(doc), evidence=evidence,
                    details={"article_doi": str(record.get("DOI") or doi), "queried_doi": doi,
                             "status": kind, "notice_dois": notice_dois,
                             "source": "Crossref", "record_title": _record_title(record)}))
                break   # 同一 DOI 记录按最严重的状态报一条（retraction > withdrawal > concern > correction）
        if findings:
            worst = next(k for k in ("retraction", "withdrawal", "concern", "correction")
                         if any(f.reason_code == _KIND_META[k][0] for f in findings))
            summary = f"外部记录显示论文状态：{_KIND_PHRASES[worst][0]}。"
        else:
            summary = f"已查询 {len(records)} 条外部记录，未发现撤稿/撤回/关注/更正标记。"
        return CheckOutcome(findings=findings, summary=summary,
                            details={"checked_records": len(records),
                                     "article_dois": [doi for doi, _ in records]})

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
    base = f"10.{registrant}/{suffix}"
    out = [base.lower()]
    # Wiley 等旧式 DOI 把末段点号在文件名里写成连字符：ctm2-707 → ctm2.707
    if "-" in suffix:
        alt = f"10.{registrant}/{suffix.rsplit('-', 1)[0]}.{suffix.rsplit('-', 1)[1]}"
        if alt.lower() not in out:
            out.append(alt.lower())
    return out


def _record_title(record: dict) -> str:
    value = _crossref._title(record) or ""
    value = re.sub(r"</?[A-Za-z][^>]{0,120}>", " ", html.unescape(value))
    return re.sub(r"\s+", " ", value).strip()


def _title_matches(doc: PaperDoc, record: dict) -> float:
    if not (doc.title or "").strip():
        return 0.0
    clean_doc = _STATUS_PREFIX_RE.sub("", doc.title).strip()
    best = 0.0
    for raw in _crossref._titles(record):
        title = _STATUS_PREFIX_RE.sub("", str(raw or "")).strip()
        best = max(best, _crossref._title_similarity(clean_doc, title))
    return best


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
        records.append((doi, record))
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
                records.append((doi, record))
            break
    return records, errors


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