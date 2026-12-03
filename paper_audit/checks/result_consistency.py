"""实验结果前后一致性：摘要、正文、结论中的结果数值是否与表格一致。

只在“本文方法 + 表格列名”唯一对应到一个单元格时比较；对应关系由规则推断，结论最多到“疑似”。
同时检查“在所有数据集上最优”这类表述是否与表格中的其他方法矛盾。
"""

from __future__ import annotations

import re
from decimal import Decimal

from ..models import Evidence, Location, Severity, Status
from ..parser import locate_text
from ._numbers import to_decimal, within_rounding
from .base import Check, CheckContext, CheckOutcome, register

PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
OURS_RE = re.compile(r"\b(?:our method|ours|we|proposed)\b|本文|我们", re.I)
SUPERLATIVE_RE = re.compile(
    r"outperform\w*\s+all|best\s+(?:on|across)\s+(?:all|every)|state-of-the-art\s+on\s+all|"
    r"在所有.*(?:最优|最好)|均优于",
    re.I,
)
OURS_ROW_NAMES = {"ours", "our method", "proposed", "本文方法", "本文"}


@register
class ResultConsistencyCheck(Check):
    id = "result_consistency"
    name = "实验结果前后一致性"
    description = "对比摘要、正文、结论与表格中同一方法、同一数据集、同一指标的数值。"
    order = 50

    def run(self, ctx: CheckContext) -> CheckOutcome:
        doc = ctx.doc
        tables = [t for t in doc.tables if t.rows and len(t.rows) >= 2]
        if not tables:
            return self.not_applicable("没有识别到结果表格")

        findings, claims = self._text_vs_table(doc, tables)
        findings += self._superlatives(doc, tables)
        summary = f"比对 {claims} 个正文结果数值，发现 {len(findings)} 处疑似不一致。"
        return CheckOutcome(findings=findings, summary=summary)

    # ------------------------------------------------------------------

    def _text_vs_table(self, doc, tables) -> tuple[list, int]:
        findings = []
        claims = 0
        for s in doc.sentences:
            if not OURS_RE.search(s.text):
                continue
            for m in PERCENT_RE.finditer(s.text):
                raw = m.group(1)
                column = _nearest_column(s.text, m.start(), tables)
                if column is None:
                    continue
                matches = _matching_cells(tables, column)
                if len(matches) != 1:
                    continue
                claims += 1
                table, ours_row, col_index, cell = matches[0]
                cell_value = to_decimal(cell)
                if within_rounding(cell_value, raw):
                    continue
                ours_label = table.rows[ours_row][0].strip()
                name = f"表 {table.label}" if table.label else "表格"
                where = _where(s)
                bbox = None
                if ours_row < len(table.cell_bboxes) and col_index < len(table.cell_bboxes[ours_row]):
                    bbox = table.cell_bboxes[ours_row][col_index]
                cell_location = Location(
                    page=table.page or 1,
                    bboxes=[bbox] if bbox else table.location.bboxes,
                    quote=cell,
                )
                findings.append(self.finding(
                    Status.SUSPECTED, "text_table_mismatch",
                    f"{where}中的 {raw}% 与{name} “{ours_label} / {column}” 的 {cell} 不一致",
                    severity=Severity.MAJOR,
                    message="数值与表格单元格的对应关系由规则推断，请人工确认是否为同一实验设置。",
                    location=locate_text(doc, m.group(0), page=s.location.page) or s.location,
                    evidence=[Evidence(label=f"{name}单元格", text=cell, location=cell_location)],
                    computation=f"{name} 中 {ours_label} / {column} = {cell}，文中为 {raw}%",
                ))
        return findings, claims

    def _superlatives(self, doc, tables) -> list:
        findings = []
        for s in doc.sentences:
            if not (SUPERLATIVE_RE.search(s.text) and OURS_RE.search(s.text)):
                continue
            involved = [t for t in tables if t.label and _columns_in_text(t, s.text)]
            if not involved:
                involved = [t for t in tables if _ours_row(t) is not None]
            violation = None
            for table in involved:
                ours_row = _ours_row(table)
                if ours_row is None or not table.rows:
                    continue
                for col in range(1, len(table.rows[0])):
                    ours_value = _cell_number(table, ours_row, col)
                    if ours_value is None:
                        continue
                    for row in range(1, len(table.rows)):
                        if row == ours_row:
                            continue
                        value = _cell_number(table, row, col)
                        if value is not None and value > ours_value:
                            violation = (table, row, col, ours_value, value)
                            break
                    if violation:
                        break
                if violation:
                    break
            if not violation:
                continue
            table, row, col, ours_value, value = violation
            column = table.rows[0][col].strip() or f"第 {col + 1} 列"
            other = table.rows[row][0].strip() or f"第 {row + 1} 行"
            ours = table.rows[_ours_row(table)][0].strip()
            bbox = None
            if row < len(table.cell_bboxes) and col < len(table.cell_bboxes[row]):
                bbox = table.cell_bboxes[row][col]
            evidence_location = Location(
                page=table.page or 1,
                bboxes=[bbox] if bbox else table.location.bboxes,
                quote=table.rows[row][col],
            )
            name = f"表 {table.label}" if table.label else "表格"
            findings.append(self.finding(
                Status.SUSPECTED, "superlative_contradicted",
                f"“在所有数据集上最优”与{name}不符：{column} 上 {other}（{value}）高于本文方法（{ours_value}）",
                severity=Severity.MAJOR,
                message="表述可能指其他表格或其他设置，请人工确认。",
                location=locate_text(doc, s.text[:80], page=s.location.page) or s.location,
                evidence=[Evidence(label=f"{name}单元格", text=table.rows[row][col],
                                   location=evidence_location)],
                computation=f"{name} 中 {column}：{other} = {value}，{ours} = {ours_value}",
            ))
        return findings


def _ours_row(table) -> int | None:
    for row in range(1, len(table.rows)):
        if table.rows[row] and table.rows[row][0].strip().lower() in OURS_ROW_NAMES:
            return row
    return None


def _matching_cells(tables, column: str):
    matches = []
    for table in tables:
        ours_row = _ours_row(table)
        if ours_row is None or not table.rows:
            continue
        for col, name in enumerate(table.rows[0]):
            if col == 0 or name.strip().lower() != column.lower():
                continue
            cell = table.rows[ours_row][col] if col < len(table.rows[ours_row]) else ""
            if re.fullmatch(r"\d+(?:\.\d+)?", cell.strip()):
                matches.append((table, ours_row, col, cell.strip()))
    return matches


def _nearest_column(text: str, position: int, tables) -> str | None:
    names = {name.strip() for table in tables if table.rows for name in table.rows[0][1:] if name.strip()}
    after, before = [], []
    for name in names:
        for m in re.finditer(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", text, re.I):
            if m.start() >= position:
                after.append((m.start() - position, name))
            else:
                before.append((position - m.end(), name))
    candidates = after or before
    return min(candidates)[1] if candidates else None


def _columns_in_text(table, text: str) -> bool:
    if not table.rows:
        return False
    return any(name.strip() and re.search(rf"(?<![A-Za-z0-9]){re.escape(name.strip())}(?![A-Za-z0-9])",
                                          text, re.I)
               for name in table.rows[0][1:])


def _cell_number(table, row: int, col: int) -> Decimal | None:
    if row >= len(table.rows) or col >= len(table.rows[row]):
        return None
    text = table.rows[row][col].strip()
    return to_decimal(text) if re.fullmatch(r"\d+(?:\.\d+)?", text) else None


def _where(sentence) -> str:
    section = (sentence.section or "").lower()
    if sentence.kind == "abstract":
        return "摘要"
    if "conclusion" in section or "结论" in sentence.section:
        return "结论"
    return "正文"
