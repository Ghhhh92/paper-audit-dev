"""实验结果前后一致性：摘要、正文、结论中的结果数值是否与表格一致。

数值与单元格的对应规则（结论最多到“疑似”）：
- 方法（行）：数值前面最近提到的方法，可以是本文方法（“本文方法”“our method”等），
  也可以是表格里的某个对比方法（“ResNet”）；
- 数据集或指标（列）：按分句找。中文 “在 CellBench 上的准确率为 84.27%” 列名在数值前，
  英文 “84.27% on CellBench” 列名在数值后；分句里没有时，看前面不含数值的分句（“在 CellBench 上，……”）；
  “分别为 x% 和 y%” / “respectively” 按顺序配对；
- 提升量、差值（“提高了 5.5%”“by 3.9%”“from 82.1%”）不是表格里的结果，跳过。
只有方法和列都唯一对应到一个单元格时才比较。
同时检查“在所有数据集上最优”“在某个数据集上最高”这类表述是否与表格中的其他方法矛盾。
"""

from __future__ import annotations

import re
from decimal import Decimal

from ..models import Evidence, Location, Severity, Status
from ..parser import locate_text
from ._numbers import to_decimal, within_rounding
from .base import Check, CheckContext, CheckOutcome, register

PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
# 指代本文方法的说法。单独的 “we”“我们” 不算：“我们比较了 ResNet（80.4%）” 里的数值不是本文方法的
OURS_RE = re.compile(
    r"\b(?:our\s+(?:method|model|approach|network|framework|system)s?|ours|"
    r"the\s+proposed\s+(?:method|model|approach|network|framework)|proposed\s+(?:method|model|approach))\b|"
    r"本文(?:提出的|所提的?)?(?:方法|模型|网络|算法|框架)|本文|所提(?:出的)?(?:方法|模型|网络|算法)|本方法|"
    r"我们(?:提出)?的(?:方法|模型|网络|算法)",
    re.I,
)
# 全面最优：“在所有/各/两个数据集上 + 均/都/全面 + 最优/最好/最佳/优于”
FULL_SUPERLATIVE_RE = re.compile(
    r"(?:在所有|在各|在两个|在全部|在每一个|在每个)[^，。；]*?(?:均|都|全面|全部)[^，。；]*?"
    r"(?:最优|最好|最佳|优于|领先|超过)"
    r"|(?:均|都|全面)(?:优于|超过|领先)"
    r"|(?:outperform\w*|superior\s+to|better\s+than)\s+(?:all|every|each)"
    r"|(?:best\s+performance\s+on|state-of-the-art\s+on|best\s+on)\s+(?:all|every|each)",
    re.I,
)
# 不带“所有”的最优说法：只点名某个数据集时，需要检查该列
BEST_SUPERLATIVE_RE = re.compile(r"最优|最好|最佳|最高|最低|\bbest\b|\bhighest\b|\blowest\b", re.I)
OURS_ROW_RE = re.compile(
    r"^(?:ours|our\s+method|our\s+model|proposed(?:\s+method|\s+model)?|本文方法|本文模型|本文|本方法|"
    r"所提方法|我们的方法)$|[(（]\s*(?:ours|本文|本文方法)\s*[)）]",
    re.I,
)
CLAUSE_SPLIT_RE = re.compile(r"[,;，；]")
RESPECTIVELY_RE = re.compile(r"分别|respectively", re.I)
# 数值前后出现这些词时，它是提升量、差值或变化前的数值，不是表格中的结果
DELTA_BEFORE_RE = re.compile(
    r"(?:\bby|\bfrom|improvement\s+of|gain\s+of|increase\s+of|decrease\s+of|margin\s+of|"
    r"提高了?|提升了?|增加了?|增长了?|降低了?|下降了?|减少了?|高出|低于|高于|领先|超出|超过|相差|差距为?|由|从)\s*$",
    re.I,
)
DELTA_AFTER_RE = re.compile(r"^\s*(?:%\s*)?(?:higher|lower|more|less|better|worse|improvement|gain|个百分点|百分点)", re.I)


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
        columns = _column_names(tables)
        methods = _method_names(tables)
        for s in doc.sentences:
            for m, method, column in _claims(s.text, columns, methods):
                matches = _matching_cells(tables, method, column)
                if len(matches) != 1:
                    continue
                claims += 1
                raw = m.group(1)
                table, row, col_index, cell = matches[0]
                if within_rounding(to_decimal(cell), raw):
                    continue
                row_label = table.rows[row][0].strip()
                name = f"表 {table.label}" if table.label else "表格"
                where = _where(s)
                bbox = None
                if row < len(table.cell_bboxes) and col_index < len(table.cell_bboxes[row]):
                    bbox = table.cell_bboxes[row][col_index]
                cell_location = Location(
                    page=table.page or 1,
                    bboxes=[bbox] if bbox else table.location.bboxes,
                    quote=cell,
                )
                findings.append(self.finding(
                    Status.SUSPECTED, "text_table_mismatch",
                    f"{where}中的 {raw}% 与{name} “{row_label} / {table.rows[0][col_index].strip()}” 的 {cell} 不一致",
                    severity=Severity.MAJOR,
                    message="数值与表格单元格的对应关系由规则推断，请人工确认是否为同一实验设置。",
                    location=locate_text(doc, m.group(0), page=s.location.page) or s.location,
                    evidence=[Evidence(label=f"{name}单元格", text=cell, location=cell_location)],
                    computation=f"{name} 中 {row_label} / {table.rows[0][col_index].strip()} = {cell}，文中为 {raw}%",
                ))
        return findings, claims

    def _superlatives(self, doc, tables) -> list:
        findings = []
        methods = _method_names(tables)
        columns = _column_names(tables)
        for s in doc.sentences:
            if not OURS_RE.search(s.text):
                continue
            full = FULL_SUPERLATIVE_RE.search(s.text)
            best = full or BEST_SUPERLATIVE_RE.search(s.text)
            if not best:
                continue
            if _subject_is_other(s.text, best.start(), methods):
                continue

            mentioned = [name for _, _, name in _mentions(s.text, columns)]
            if full:
                # “在所有/各数据集上”即使前面点了某个数据集，也要检查该表的每一列
                selected = [t for t in tables if not mentioned or
                            any(name.strip() in mentioned for name in t.rows[0][1:])]
                check_all_columns = True
                wanted = mentioned
            elif mentioned:
                selected = tables
                check_all_columns = False
                wanted = mentioned
            else:
                continue        # 只说了“最优”但没点名数据集：无法确定该查哪一列

            violation = None
            for table in selected:
                ours_row = _ours_row(table)
                if ours_row is None or not table.rows:
                    continue
                header = table.rows[0]
                for col in range(1, len(header)):
                    if not check_all_columns and header[col].strip() not in wanted:
                        continue
                    ours_value = _cell_number(table, ours_row, col)
                    if ours_value is None:
                        continue
                    for row in range(1, len(table.rows)):
                        if row == ours_row:
                            continue
                        value = _cell_number(table, row, col)
                        if value is not None and value > ours_value:
                            violation = (table, row, col, ours_value, value, bool(full))
                            break
                    if violation:
                        break
                if violation:
                    break
            if not violation:
                continue

            table, row, col, ours_value, value, is_full = violation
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
            prefix = "在所有数据集上最优" if is_full else f"在 {column} 上最优"
            findings.append(self.finding(
                Status.SUSPECTED, "superlative_contradicted",
                f"“{prefix}”与{name}不符：{column} 上 {other}（{value}）高于本文方法（{ours_value}）",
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
        if table.rows[row] and OURS_ROW_RE.search(_row_label(table.rows[row][0])):
            return row
    return None


def _row_label(text: str) -> str:
    """行名去掉文献引用和多余空白：“ResNet [3]” → “ResNet”。"""
    return re.sub(r"\s*\[[\d,\s\-–]+\]\s*$", "", " ".join((text or "").split()))


def _column_names(tables) -> list[str]:
    return sorted({name.strip() for t in tables if t.rows for name in t.rows[0][1:] if name.strip()},
                  key=len, reverse=True)


def _method_names(tables) -> list[str]:
    """表格中对比方法的行名（不含本文方法行），用于判断数值说的是哪个方法。"""
    names = set()
    for t in tables:
        ours = _ours_row(t)
        for row in range(1, len(t.rows)):
            label = _row_label(t.rows[row][0]) if t.rows[row] else ""
            if row != ours and len(label) >= 2 and not NUMBER_RE.fullmatch(label):
                names.add(label)
    return sorted(names, key=len, reverse=True)


def _mentions(text: str, names: list[str]) -> list[tuple[int, int, str]]:
    """文中出现的名称 (起, 止, 名称)，长名称优先，互不重叠。"""
    found: list[tuple[int, int, str]] = []
    for name in names:
        for m in re.finditer(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", text, re.I):
            if all(m.end() <= a or m.start() >= b for a, b, _ in found):
                found.append((m.start(), m.end(), name))
    return sorted(found)


def _subject_is_other(text: str, position: int, methods: list[str]) -> bool:
    """“ViT在BloodCell上最优”说的是对比方法，不能拿来核对本文方法。"""
    spans = _mentions(text, methods) + [(m.start(), m.end(), "ours") for m in OURS_RE.finditer(text)]
    spans.sort()
    before = [span for span in spans if span[1] <= position]
    return bool(before) and before[-1][2] != "ours"


def _claims(text: str, columns: list[str], methods: list[str]):
    """找出句子中可以与表格比较的结果数值：[(数值的匹配, 方法, 列名)]，方法为 "ours" 或对比方法的行名。"""
    col_spans = _mentions(text, columns)
    method_spans = _mentions(text, methods) + [(m.start(), m.end(), "ours") for m in OURS_RE.finditer(text)]
    method_spans.sort()
    taken = [(a, b) for a, b, _ in col_spans + method_spans]

    def outside(m) -> bool:          # 列名、方法名里的数字（CIFAR-10、ResNet-50）不算数值
        return all(m.end() <= a or m.start() >= b for a, b in taken)

    numbers = [m for m in NUMBER_RE.finditer(text) if outside(m)]
    percents = [m for m in PERCENT_RE.finditer(text) if outside(m)]
    clauses = _clauses(text)
    cjk = bool(re.search(r"[\u4e00-\u9fff]", text))
    out = []
    for m in percents:
        if _is_delta(text, m):
            continue
        method = _method_for(m, method_spans, clauses)
        if method is None:
            continue
        column = _column_for(m, text, col_spans, numbers, percents, clauses, cjk)
        if column is not None:
            out.append((m, method, column))
    return out


def _clauses(text: str) -> list[tuple[int, int]]:
    bounds, start = [], 0
    for m in CLAUSE_SPLIT_RE.finditer(text):
        bounds.append((start, m.start()))
        start = m.end()
    bounds.append((start, len(text)))
    return bounds


def _clause_index(pos: int, clauses: list[tuple[int, int]]) -> int:
    return next((i for i, (a, b) in enumerate(clauses) if a <= pos <= b), len(clauses) - 1)


def _is_delta(text: str, m) -> bool:
    before = text[max(0, m.start() - 16):m.start()]
    return bool(DELTA_BEFORE_RE.search(before) or DELTA_AFTER_RE.match(text[m.end():m.end() + 12]))


def _method_for(m, method_spans, clauses) -> str | None:
    """数值前面最近提到的方法；前面没有时，取同一分句中数值后面第一个。"""
    before = [name for a, b, name in method_spans if b <= m.start()]
    if before:
        return before[-1]
    a, b = clauses[_clause_index(m.start(), clauses)]
    after = [name for s, e, name in method_spans if m.end() <= s <= b]
    return after[0] if after else None


def _column_for(m, text, col_spans, numbers, percents, clauses, cjk) -> str | None:
    ci = _clause_index(m.start(), clauses)
    a, b = clauses[ci]
    in_clause = [(s, e, name) for s, e, name in col_spans if a <= s and e <= b]

    # “在 A 和 B 上分别为 x% 和 y%” / “x% and y% on A and B, respectively”：按顺序配对
    tail = text[a:clauses[ci + 1][1]] if ci + 1 < len(clauses) else text[a:b]
    if RESPECTIVELY_RE.search(tail):
        clause_percents = [p for p in percents if a <= p.start() <= b and not _is_delta(text, p)]
        if len(in_clause) == len(clause_percents) >= 2:
            return in_clause[[p.start() for p in clause_percents].index(m.start())][2]

    prev_num = max((n.end() for n in numbers if a <= n.end() <= m.start()), default=a)
    next_num = min((n.start() for n in numbers if m.end() <= n.start() <= b), default=b)
    before = [name for s, e, name in in_clause if prev_num <= s and e <= m.start()]
    after = [name for s, e, name in in_clause if m.end() <= s and e <= next_num]
    first, second = (before[-1:], after[:1]) if cjk else (after[:1], before[-1:])
    if first or second:
        return (first or second)[0]

    # 分句里没有列名：往前找不含数值的分句（“在 CellBench 数据集上，本文方法的准确率达到 85.3%”）
    for j in range(ci - 1, -1, -1):
        pa, pb = clauses[j]
        if any(pa <= n.start() < pb for n in numbers):
            break
        names = [name for s, e, name in col_spans if pa <= s and e <= pb]
        if names:
            return names[-1]
    return None


def _matching_cells(tables, method: str, column: str):
    """方法所在行与列名对应的单元格；method 为 "ours" 时取本文方法行。"""
    matches = []
    for table in tables:
        if not table.rows:
            continue
        if method == "ours":
            row = _ours_row(table)
        else:
            row = next((r for r in range(1, len(table.rows))
                        if table.rows[r] and _row_label(table.rows[r][0]).lower() == method.lower()), None)
        if row is None:
            continue
        for col, name in enumerate(table.rows[0]):
            if col == 0 or name.strip().lower() != column.lower():
                continue
            cell = table.rows[row][col] if col < len(table.rows[row]) else ""
            if re.fullmatch(r"\d+(?:\.\d+)?", cell.strip()):
                matches.append((table, row, col, cell.strip()))
    return matches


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
    if "conclusion" in section or any(word in sentence.section for word in ("结论", "总结", "结束语")):
        return "结论"
    return "正文"
