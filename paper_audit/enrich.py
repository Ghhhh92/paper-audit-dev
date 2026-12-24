"""解析后的可选增强：GROBID 补参考文献字段、MinerU 补没有单元格的表格。

这两个工具都在 parse_pdf() 之后运行，只修改 PaperDoc 中已有的参考文献和表格对象，
不改 parser/ 的解析规则；未配置或调用失败时原样返回，不影响主流程。
"""

from __future__ import annotations

import json
import logging
import shlex
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Optional

import httpx

from . import config
from .models import PaperDoc, Reference, Table

log = logging.getLogger(__name__)
TEI = {"tei": "http://www.tei-c.org/ns/1.0"}


def enrich_document(doc: PaperDoc, pdf_path: Path, http: Optional[httpx.Client],
                    on_progress: Optional[Callable[[str], None]] = None) -> dict[str, Any]:
    """按配置执行增强，返回写入 ReviewResult.environment 的说明。"""
    notes: dict[str, Any] = {}
    if config.GROBID_URL and http is not None:
        if on_progress is not None:
            on_progress("GROBID 解析中")
        tei = _grobid_process(pdf_path, config.GROBID_URL, http)
        if tei:
            updated = merge_tei_references(doc.references, tei)
            if updated:
                notes["grobid"] = f"更新 {updated} 条参考文献"
    if config.MINERU_CMD:
        if on_progress is not None:
            on_progress("MinerU 表格解析中")
        content = run_mineru(pdf_path, config.MINERU_CMD)
        if content:
            filled = fill_tables(doc.tables, content)
            if filled:
                notes["mineru"] = f"补全 {filled} 张表格"
    return notes


# ---------------------------------------------------------------------------
# GROBID
# ---------------------------------------------------------------------------

def _grobid_process(pdf: Path, base_url: str, http: httpx.Client) -> Optional[str]:
    url = base_url.rstrip("/") + "/api/processFulltextDocument"
    data = {"consolidateCitations": "0", "includeRawCitations": "1",
            "teiCoordinates": ["biblStruct", "ref"]}
    try:
        with pdf.open("rb") as f:
            resp = http.post(url, files={"input": (pdf.name, f, "application/pdf")}, data=data, timeout=120)
        resp.raise_for_status()
        return resp.text
    except (httpx.HTTPError, OSError) as exc:
        log.warning("GROBID 调用失败，保留正则解析结果：%s", exc)
        return None


def merge_tei_references(refs: list[Reference], tei_xml: str) -> int:
    """用 GROBID 的 TEI 结果更新已有参考文献的字段，返回更新条数。"""
    parsed = parse_tei_references(tei_xml)
    if not parsed or not refs:
        return 0
    pairs: list[tuple[Reference, dict[str, Any]]] = []
    if len(refs) == len(parsed):
        pairs = list(zip(refs, parsed))
    else:
        used: set[int] = set()
        for ref in refs:
            best_index, best_score = None, 0.0
            for i, item in enumerate(parsed):
                if i in used:
                    continue
                score = SequenceMatcher(None, _norm(ref.raw), _norm(item.get("raw") or item.get("title") or "")).ratio()
                if score > best_score:
                    best_index, best_score = i, score
            if best_index is not None and best_score >= 0.8:
                used.add(best_index)
                pairs.append((ref, parsed[best_index]))
    updated = 0
    for ref, item in pairs:
        changed = False
        for name in ("title", "year", "venue", "volume", "issue", "pages", "doi", "arxiv_id"):
            value = item.get(name)
            if value and getattr(ref, name, "") != value:
                setattr(ref, name, value)
                changed = True
        if item.get("authors") and ref.authors != item["authors"]:
            ref.authors = item["authors"]
            changed = True
        updated += int(changed)
    return updated


def parse_tei_references(tei_xml: str) -> list[dict[str, Any]]:
    try:
        root = ET.fromstring(tei_xml.encode("utf-8"))
    except ET.ParseError as exc:
        raise ValueError(f"GROBID 返回的 TEI 无法解析：{exc}") from exc
    out = []
    for bs in root.iterfind(".//tei:back//tei:listBibl/tei:biblStruct", TEI):
        item: dict[str, Any] = {"raw": _text(bs.find("tei:note[@type='raw_reference']", TEI))}
        analytic = bs.find("tei:analytic", TEI)
        monogr = bs.find("tei:monogr", TEI)
        if analytic is not None:
            item["title"] = _text(analytic.find("tei:title", TEI)) or None
            item["authors"] = _authors(analytic)
            if monogr is not None:
                item["venue"] = _text(monogr.find("tei:title", TEI)) or None
        elif monogr is not None:
            item["title"] = _text(monogr.find("tei:title", TEI)) or None
            item["authors"] = _authors(monogr)
        if monogr is not None:
            date = monogr.find("tei:imprint/tei:date", TEI)
            if date is not None:
                when = date.get("when") or _text(date)
                item["year"] = when[:4] if when and when[:4].isdigit() else None
            for scope in monogr.iterfind("tei:imprint/tei:biblScope", TEI):
                unit = scope.get("unit")
                value = _text(scope) or "-".join(v for v in (scope.get("from"), scope.get("to")) if v)
                if unit in ("volume", "issue", "page") and value:
                    item[{"page": "pages"}.get(unit, unit)] = value
        for idno in bs.iterfind(".//tei:idno", TEI):
            kind = (idno.get("type") or "").lower()
            value = _text(idno)
            if kind == "doi":
                item["doi"] = value.replace("https://doi.org/", "").lower()
            elif kind == "arxiv":
                item["arxiv_id"] = value.replace("arXiv:", "")
        out.append(item)
    return out


def _authors(node: ET.Element) -> list[str]:
    names = []
    for pers in node.iterfind("tei:author/tei:persName", TEI):
        surname = _text(pers.find("tei:surname", TEI))
        forenames = [_text(f) for f in pers.iterfind("tei:forename", TEI)]
        initials = "".join(f[0] for f in forenames if f)
        if surname:
            names.append(f"{surname} {initials}".strip())
    return names


def _text(node: Optional[ET.Element]) -> str:
    if node is None:
        return ""
    return " ".join("".join(node.itertext()).split())


def _norm(text: str) -> str:
    return "".join(ch.lower() for ch in text if ch.isalnum())


# ---------------------------------------------------------------------------
# MinerU
# ---------------------------------------------------------------------------

def run_mineru(pdf: Path, cmd: str, timeout: int = 1800) -> Optional[list[dict]]:
    out_dir = Path(tempfile.mkdtemp(prefix="mineru_"))
    args = shlex.split(cmd) + ["-p", str(pdf), "-o", str(out_dir)]
    try:
        subprocess.run(args, check=True, timeout=timeout, capture_output=True)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("MinerU 运行失败，跳过：%s", exc)
        return None
    files = list(out_dir.rglob("*_content_list.json"))
    if not files:
        log.warning("未找到 MinerU 输出的 content_list.json")
        return None
    return json.loads(files[0].read_text(encoding="utf-8"))


def fill_tables(tables: list[Table], content_list: list[dict]) -> int:
    """用 MinerU 表格补全没有 rows 的表格，按页码顺序一一对应。"""
    by_page: dict[int, list[dict]] = {}
    for item in content_list:
        if item.get("type") == "table" and item.get("table_body"):
            by_page.setdefault(int(item.get("page_idx", 0)) + 1, []).append(item)
    filled = 0
    for page, items in by_page.items():
        empty = [t for t in tables if t.page == page and not t.rows]
        for table, item in zip(empty, items):
            rows = html_table_rows(item["table_body"])
            if not rows:
                continue
            table.rows = rows
            table.cell_bboxes = [[None] * len(row) for row in rows]
            filled += 1
    return filled


class _TableParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._row: Optional[list[str]] = None
        self._cell: Optional[list[str]] = None
        self._span = 1

    def handle_starttag(self, tag: str, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
            try:
                self._span = max(1, int(dict(attrs).get("colspan", "1") or 1))
            except ValueError:
                self._span = 1

    def handle_data(self, data: str):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag: str):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            text = " ".join("".join(self._cell).split())
            self._row.extend([text] + [""] * (self._span - 1))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None


def html_table_rows(table_html: str) -> list[list[str]]:
    parser = _TableParser()
    try:
        parser.feed(table_html)
        parser.close()
    except Exception:
        return []
    return parser.rows
