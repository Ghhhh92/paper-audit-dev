"""文中编号对应：正文提到的编号是否真的存在，存在的对象是否被提到过。

已实现（可作为写法示例）：
    reason_code               结论      严重程度   含义
    citation_number_missing   确认问题  重要       正文引用了参考文献表中不存在的编号
    reference_not_cited       提示      一般       参考文献从未在正文中被引用
    figure_number_missing     确认问题  重要       正文提到的图不存在
    subfigure_missing         确认问题  一般       正文提到的子图（如 2e）在图注中不存在
    table_number_missing      确认问题  重要       正文提到的表不存在
    equation_number_missing   确认问题  一般       正文提到的公式编号不存在
    figure_not_mentioned      提示      一般       图在正文中没有被提及
    table_not_mentioned       提示      一般       表在正文中没有被提及

中文支持：复合词（视图/代表/方式）不当作编号前缀；支持“图2、3”“图1(a)和(b)”等并列写法。
覆盖率不足降级：仅解析到 1–2 个编号、缺失编号明显超出已识别最大值、或公式缺失编号远超已识别最大值时，
更可能是题注/公式未被解析，统一降为“疑似问题”，不直接判“确认问题”。
PLOS 版式支持：补充材料“S1 Fig”“S2 Table”、括号别名“Table 3 (S1 Table)”、分组子图“(G, H)”；
带定位说明的引用“[22, Section 5.1]”视为正文引用；引用括号内的“Table 2”和“Fig. 7 in 17”不算本文图表提及。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from ..models import Evidence, Finding, Line, Location, PaperDoc, Sentence, Severity, Status
from ..parser import author_surname, canonical_label, locate_text
from ..parser.regions import match_caption
from ..parser.text import roman_to_int
from . import evidence
from .base import Check, CheckContext, CheckOutcome, register

# 编号：1、S1（附录）、2-1 / 2.1（学位论文按章编号）。比较时用 canonical_label，“2.1”“2-1”视为同一个
LABEL = r"S?\d+(?:[.\-–—]\d+)?"

# 图、表、公式的前缀；英文和中文分开处理，中文还要排除复合词
PREFIX_RE = re.compile(
    r"(?P<en_fig>(?<![A-Za-z])(?:Figs?\.?(?=\s*S?\d)|Figures?))|"
    r"(?P<en_tab>(?<![A-Za-z])(?:Tables?|Tab\.))|"
    r"(?P<en_eq>(?<![A-Za-z])(?:Eqs?\.|Equations?))|"
    r"(?P<cn_fig>图)|(?P<cn_tab>表)|(?P<cn_eq>公式|式)",
    re.I,
)
# PLOS 版式的补充材料编号：“S1 Fig”“S2 Table”（S 编号在 Fig/Table 前面）
PLOS_PREFIX_RE = re.compile(r"(?P<label>S\d+)\s+(?P<marker>Figs?\.?|Figures?|Tables?|Tab\.)(?![A-Za-z])", re.I)
# “Table 3 (S1 Table)”：正文用表号 3 标注，括号里给出补充材料编号 S1
PLOS_ALIAS_RE = re.compile(r"\s*[(（]\s*(?P<label>S\d+)\s+(?P<marker>Fig(?:ure)?s?|Tables?|Tab\.)\b", re.I)
# “视图/代表/方式”这类复合词里的 图/表/式 不是编号前缀（只列会出现在前面的字）
COMPOUND_PREFIXES = {
    "图": set("视地试意企构草蓝截制绘版拼"),
    "表": set("代发列外仪报年课图"),
    "式": set("方模形格样范仪程正"),
}
SEPARATOR_RE = re.compile(r"\s*(?:,|，|、|and|&|和|与|及)\s*", re.I)
PAREN_SUB_RE = re.compile(r"\s*[（(]\s*([a-z])\s*[)）]", re.I)
EN_SUB_RE = re.compile(r"([a-z])(?![a-z])", re.I)
QUANTIFIERS = set("个种类项篇张例人名年月日次组倍")
# 附录标题：“Appendix A”“A. …”“附录 A”；主文标题通常是 “3 Methods”“3.1 …”
APPENDIX_HEADING_RE = re.compile(r"^(?:Appendix\b|APPENDIX\b|附录\b|[A-Z]\.(?:\d+\.)?\s)")
# 出版社单独打包的补充材料（Electronic Supplementary Material / ESI / Supporting Information）：
# 正文常引用主文的 Figure 7 / Table 1，但补充材料本身只包含 Fig. S1、Table S1 等，不能按主文编号查缺失。
SUPPLEMENT_FRONT_RE = re.compile(
    r"electronic\s+supplementary\s+(?:material|information)|supplementary\s+material\s*\(esi\)|"
    r"supporting\s+information|supplementary\s+information", re.I)


def _is_supplement_document(doc: PaperDoc) -> bool:
    """判断是否为出版社单独打包的补充材料（ESI/Supporting Information），而不是主文。"""
    front = " ".join(ln.text for ln in doc.lines()
                     if ln.kind == "front" and ln.page <= 2)[:4000]
    if not front:
        front = " ".join(ln.text for ln in doc.lines() if ln.page <= 1)[:4000]
    return bool(SUPPLEMENT_FRONT_RE.search(front))


def _is_supplement_label(label: str) -> bool:
    return bool(re.match(r"^\s*S\s*\d", label or "", re.I))


@dataclass
class _Mention:
    kind: str                # figure / table / equation
    label: str
    subfigures: list[str]
    raw: str
    sentence: Sentence


@dataclass
class _ParsedMention:
    kind: str
    label: str
    subfigures: list[str]
    raw: str


@register
class NumberingCheck(Check):
    id = "numbering"
    name = "文中编号对应"
    description = "正文中的文献编号、图号、表号、子图号、公式号是否存在，有没有从未被引用的文献和图表。"
    order = 30

    def run(self, ctx: CheckContext) -> CheckOutcome:
        doc = ctx.doc
        findings = self._check_citations(doc)
        mentions = self._collect_mentions(doc)
        findings += self._check_figures(doc, mentions)
        findings += self._check_tables(doc, mentions)
        findings += self._check_equations(doc, mentions)
        problems = sum(1 for f in findings if f.status == Status.CONFIRMED)
        summary = (f"检查了 {len(doc.citations)} 处文献引用、{len(mentions)} 处图表公式提及；"
                   f"确认问题 {problems} 个，提示 {len(findings) - problems} 个。")
        return CheckOutcome(findings=findings, summary=summary)

    # ---- 文献编号 -------------------------------------------------------------

    def _check_citations(self, doc: PaperDoc) -> list[Finding]:
        if not doc.references:
            return []    # 没有解析出参考文献表时不做判断，避免把所有引用都报成“不存在”
        if not any(r.numbered for r in doc.references):
            return self._check_author_year(doc)
        cited_labels = {label for c in doc.citations for label in c.labels}
        if len(cited_labels & {r.label for r in doc.references}) < 0.3 * len(doc.references):
            # 参考文献表带编号，正文却几乎没有编号引用：可能正文用的是著者-出版年（“(Knuth, 1989)”），按著者和年份核对
            author_year = self._check_author_year(doc, min_found=0.5)
            if author_year is not None:
                return author_year
        if not doc.citations:
            return []    # 一处 [n] 引用都没找到（可能是上标数字引用），不判断“从未被引用”
        known = {r.label for r in doc.references}
        numbers = sorted(int(x) for x in known if x.isdigit())
        listed = f"编号 {numbers[0]}–{numbers[-1]}" if numbers else "编号见参考文献表"
        missing_numbers = sorted({int(label) for c in doc.citations for label in c.labels
                                  if label.isdigit() and label not in known})
        max_known = numbers[-1] if numbers else 0
        gap_ratio = (len([n for n in missing_numbers if n <= max_known]) / max(1, len(known)))
        far_beyond = bool(max_known and missing_numbers and
                          max(missing_numbers) > max_known * 1.15 and
                          max(missing_numbers) - max_known >= max(15, 0.15 * max_known))
        short_ref_list_suspect = bool(
            len(known) < 20 and missing_numbers
            and (len(missing_numbers) >= max(3, len(known) // 2)
                 or (max_known and max(missing_numbers) > max_known * 1.5)))
        coverage_suspect = bool((max_known >= 40 and (far_beyond or gap_ratio >= 0.12))
                                or short_ref_list_suspect)
        findings: list[Finding] = []
        cited: set[str] = set()
        reported: set[str] = set()

        for c in doc.citations:
            for label in c.labels:
                cited.add(label)
                if label in known or label in reported:
                    continue
                reported.add(label)           # 同一个不存在的编号只报一次（第一次出现的位置）
                sentence = doc.sentence(c.sentence_id)
                status, message = Status.CONFIRMED, f"参考文献表共 {len(known)} 条（{listed}），没有编号 [{label}]。"
                proof = evidence.reference_entry_line(doc, label)
                if proof is not None:
                    status, message = Status.NOT_ASSESSABLE, _parse_miss(message, proof)
                elif coverage_suspect:
                    # 一次出现大量超出末尾或内部缺失的编号，更像是参考文献表只解析出一部分，
                    # 不能据此确认论文引用了不存在的文献。
                    status = Status.SUSPECTED
                    message = (f"{message}但正文同时出现 {len(missing_numbers)} 个未在参考文献表中找到的编号"
                               f"（最大 [{max(missing_numbers)}]），已解析参考文献可能不完整，"
                               f"不作为确认问题，请人工核对参考文献表。")
                findings.append(self.finding(
                    status, "citation_number_missing", f"正文引用了不存在的文献编号 [{label}]",
                    severity=Severity.MAJOR, message=message, location=c.location,
                    evidence=[Evidence(label="所在句子", text=sentence.text)] if sentence else [],
                ))

        for ref in doc.references:
            if ref.label not in cited:
                findings.append(self.finding(
                    Status.ADVISORY, "reference_not_cited", f"参考文献 [{ref.label}] 在正文中没有被引用",
                    message="请确认是否漏写了引用，或者删除这条文献。", location=ref.location,
                ))
        return findings

    def _check_author_year(self, doc: PaperDoc, min_found: float = 0.0) -> list[Finding] | None:
        """著者-出版年制：文中应出现第一作者姓氏和年份，如 (Smith et al., 2010)、Smith and Lee (2010a)、(张三等, 2020)。

        姓氏或年份解析不出来的条目不判断；全文一处都对不上时（多半是解析问题）整体不判断。
        """
        text = _fold(" ".join([s.text for s in doc.sentences] +
                              [ln.text for ln in doc.lines()
                               if ln.kind in ("body", "abstract", "caption", "table", "footnote", "front")]))
        # 行末断词的姓氏：“(Grish- man and Sundheim 1996)”“(Hernandez- Garcia & Sutton, 2019)”（复合姓保留连字符）
        text += " " + re.sub(r"([a-z])-\s+([a-z])", r"\1\2", text, flags=re.I) \
            + " " + re.sub(r"([a-z])-\s+([a-z])", r"\1-\2", text, flags=re.I)
        candidates = []
        for ref in doc.references:
            surname = _fold(author_surname(ref.authors[0])) if ref.authors else ""
            if len(surname) < 2 or not ref.year:
                continue
            # 英文姓氏后面可能直接粘着 “et al.”（PDF 抽取丢空格：“Rebuffiet al., 2017”）
            pattern = (re.escape(surname) if re.search(r"[\u4e00-\u9fff]", surname)
                       else rf"(?<![a-z]){re.escape(surname.lower())}(?=(?:et\s*al|[^a-z]))")
            year_re = r"n\.\s?d\." if ref.year == "n.d." else rf"\b{re.escape(ref.year)}[a-z]?\b"
            # 年份一般紧跟姓氏；首页脚注（“*Equal contribution …”）可能插在姓氏和年份之间，窗口放宽到 300 字符
            found = any(re.search(year_re, text[m.end():m.end() + 300], re.I)
                        for m in re.finditer(pattern, text if re.search(r"[\u4e00-\u9fff]", surname) else text.lower()))
            candidates.append((ref, surname, found))
        if not candidates or not any(found for _, _, found in candidates):
            return [] if not min_found else None
        if min_found and sum(1 for *_, found in candidates) and \
                sum(1 for *_, found in candidates if found) < min_found * len(candidates):
            return None              # 按著者-出版年也大多对不上：不是这种情况，交回编号核对
        findings = []
        for ref, surname, found in candidates:
            if not found:
                name = ref.authors[0] if ref.authors else surname
                findings.append(self.finding(
                    Status.ADVISORY, "reference_not_cited", f"参考文献“{name}（{ref.year}）”在正文中没有被引用",
                    message="正文中没有找到这位作者的姓氏和该年份同时出现，请确认是否漏写了引用，或者删除这条文献。",
                    location=ref.location,
                ))
        return findings

    # ---- 图、表、公式 ---------------------------------------------------------

    @staticmethod
    def _collect_mentions(doc: PaperDoc) -> list[_Mention]:
        raw = NumberingCheck._raw_mentions(doc)
        known = {"figure": {canonical_label(f.label) for f in doc.figures},
                 "table": {canonical_label(t.label) for t in doc.tables},
                 "equation": {canonical_label(e.label) for e in doc.equations}}
        mentions: list[_Mention] = []
        for m in raw:
            m.label = canonical_label(m.label)
            m.label = _drop_footnote_mark(m, known[m.kind])
            if m.kind == "equation":
                m = _drop_equation_decimal(m, known["equation"])
            mentions += _expand_range(m, known[m.kind])
        return mentions

    @staticmethod
    def _raw_mentions(doc: PaperDoc) -> list[_Mention]:
        """正文句子中的提及，以及不成句子的正文行（项目列表、短行）中的提及。"""
        mentions: list[_Mention] = []
        table_boxes = [(t.location.page, box) for t in doc.tables
                       for box in (t.location.bboxes or [])]
        for s in doc.sentences:
            for m in _scan_mentions(s.text):
                mentions.append(_Mention(m.kind, m.label, m.subfigures, m.raw, s))
        covered = {(s.location.page, round(b[1])) for s in doc.sentences for b in s.location.bboxes}
        lines = list(doc.lines())
        # 同一页、左端对齐的相邻行（版面顺序里的相邻行可能是另一栏或图内文字）；用于补看跨行截断的引用
        by_key: dict[tuple[int, int], list[Line]] = {}
        for ln in lines:
            by_key.setdefault((ln.page, round(ln.bbox[0] / 4)), []).append(ln)
        after_by_id: dict[int, str] = {}
        for group in by_key.values():
            group.sort(key=lambda x: x.bbox[1])
            for cur, nxt in zip(group, group[1:]):
                if -3 <= nxt.bbox[1] - cur.bbox[3] < 24:
                    after_by_id[id(cur)] = nxt.text
        above: dict[tuple[int, int], Line] = {}
        for ln in lines:
            key = (ln.page, round(ln.bbox[0] / 4))
            prev = above.get(key)
            before = prev.text if prev is not None and -3 <= ln.bbox[1] - prev.bbox[3] < 6 else ""
            above[key] = ln
            if ln.kind not in ("body", "abstract", "footnote") or (ln.page, round(ln.bbox[1])) in covered:
                continue
            if _inside_table(Location(page=ln.page, bboxes=[ln.bbox]), table_boxes):
                continue
            pseudo = Sentence(id="", text=ln.text, kind=ln.kind, section=ln.section,
                              location=Location(page=ln.page, bboxes=[ln.bbox], quote=ln.text[:80]))
            for m in _scan_mentions(ln.text, before, after_by_id.get(id(ln), "")):
                mentions.append(_Mention(m.kind, m.label, m.subfigures, m.raw, pseudo))
        return mentions

    def _check_figures(self, doc: PaperDoc, mentions: list[_Mention]) -> list[Finding]:
        figures = {canonical_label(f.label): f for f in doc.figures}
        if not figures:
            return []        # 一个图注都没解析出来时跳过，避免把所有提及都报成“不存在”
        supplement = _is_supplement_document(doc)
        findings: list[Finding] = []
        reported_missing: set[str] = set()
        reported_sub: set[tuple[str, str]] = set()
        mentions = [_without_footnote_marker(doc, m, figures) for m in mentions]
        for m in (x for x in mentions if x.kind == "figure"):
            if supplement and not _is_supplement_label(m.label):
                continue          # 补充材料正文引用主文 Figure 7 等，不能当作本文缺图
            matched = _matching_objects(m.label, figures)
            if not matched:
                recovered = _recover_glued_label(m.label, figures)
                if recovered is not None:
                    matched = [recovered]
            if not matched:
                if _numbered_children(m.label, figures) or _implausible(m.label, figures):
                    continue          # “Figure 1” 是按章编号 Figure 1.1–1.3 的统称，不算不存在
                if m.label in reported_missing:
                    continue
                reported_missing.add(m.label)
                status, message = _missing_status(doc, "figure", m.label, figures,
                                                  f"论文中只有{_label_text('图', [f.label for f in figures.values()])}。")
                findings.append(self.finding(
                    status, "figure_number_missing", f"正文提到的图 {m.label} 不存在",
                    severity=Severity.MAJOR, message=message, location=self._locate(doc, m)))
                continue
            fig = matched[0]
            available_sub = set(fig.subfigures)
            for item in matched:
                if item is not fig:
                    available_sub |= set(item.subfigures)
                suffix = _label_suffix(canonical_label(item.label))
                if suffix:
                    available_sub.add(suffix)
            for letter in m.subfigures:
                if available_sub and letter not in available_sub and (m.label, letter) not in reported_sub:
                    reported_sub.add((m.label, letter))
                    status = Status.CONFIRMED
                    if len(fig.subfigures) == 1:
                        listed = fig.subfigures[0]
                    elif fig.subfigures and all(ord(b) - ord(a) == 1 for a, b in zip(fig.subfigures, fig.subfigures[1:])):
                        listed = f"{fig.subfigures[0]}–{fig.subfigures[-1]}"
                    elif available_sub:
                        listed = "、".join(sorted(available_sub))
                    else:
                        listed = "无"
                    message = f"图注中列出的子图为 {listed}。"
                    proof = evidence.subfigure_line(doc, fig.location.page, letter)
                    if proof is not None:
                        status = Status.NOT_ASSESSABLE
                        message = (f"{message}但图所在的第 {proof.page} 页有“{evidence.quote(proof)}”，"
                                   f"子图标签可能只标在子图下方，不作为论文的问题报告，请人工确认。")
                    else:
                        status = Status.ADVISORY
                        message = (f"{message}子图标签也可能只标在子图图像上而未被文字层识别，"
                                   f"该条降为提示，请人工核对图注或原图。")
                    findings.append(self.finding(
                        status, "subfigure_missing", f"图 {fig.label} 没有子图 {letter}",
                        severity=Severity.MINOR, message=message, location=self._locate(doc, m)))

        if supplement:
            return findings          # 补充材料常采用 “Part A. Figures” 清单式引用，不做“未被提及”统计
        mentioned: set[str] = set()
        for m in (x for x in mentions if x.kind == "figure"):
            matched = _matching_objects(m.label, figures)
            if not matched:
                recovered = _recover_glued_label(m.label, figures)
                if recovered is not None:
                    matched = [recovered]
            if matched:
                mentioned.update(canonical_label(item.label) for item in matched)
            else:
                mentioned |= _numbered_children(m.label, figures)
        appendix = _appendix_start(doc)
        unmentioned = [fig for label, fig in figures.items()
                       if label not in mentioned and not _in_appendix(fig.location, appendix)
                       and not _in_appendix_section(doc, fig.location)
                       and evidence.mention_line(doc, "figure", label, fig.location) is None
                       and not _discussed_in_text(doc, fig)]
        if len(unmentioned) == 1:
            fig = unmentioned[0]
            findings.append(self.finding(
                Status.ADVISORY, "figure_not_mentioned", f"图 {fig.label} 在正文中没有被提及",
                severity=Severity.MINOR, location=fig.location))
        elif len(unmentioned) > 1:
            # 一篇论文有大量图都没有按编号引用时，逐条报会把发现项列表刷屏：
            # 合成一条“格式提示”，列出编号即可。它不是可信性问题，正文可能已经在描述图的内容。
            labels = "、".join(f"图 {fig.label}" for fig in unmentioned)
            findings.append(self.finding(
                Status.ADVISORY, "figure_not_mentioned",
                f"正文没有按编号引用图（共 {len(unmentioned)} 个）",
                severity=Severity.MINOR, location=unmentioned[0].location,
                message=f"包括{labels}。这些图的内容可能在正文中被讨论，但没有出现“图N”这样的编号引用；"
                        "如果期刊不要求编号引用，可忽略这条格式提示。",
                evidence=[Evidence(label=f"图 {fig.label}", text=(fig.caption or "")[:100], location=fig.location)
                          for fig in unmentioned[:12]]))
        return findings

    def _check_tables(self, doc: PaperDoc, mentions: list[_Mention]) -> list[Finding]:
        tables = {canonical_label(t.label): t for t in doc.tables}
        if not tables:
            return []
        # 只有表注、没有表体的表（提示词示例框等）：表号确实出现过，不算「不存在」
        caption_only = {canonical_label(label) for label in doc.caption_only_tables} - set(tables)
        supplement = _is_supplement_document(doc)
        findings: list[Finding] = []
        reported_missing: set[str] = set()
        range_mentioned: set[str] = set()
        mentions = [_without_footnote_marker(doc, m, tables) for m in mentions]
        for m in (x for x in mentions if x.kind == "table"):
            if supplement and not _is_supplement_label(m.label):
                continue          # 补充材料引用主文 Table 1 等，不能当作本文缺表
            matched = _matching_objects(m.label, tables)
            if not matched:
                recovered = _recover_glued_label(m.label, tables)
                if recovered is not None:
                    matched = [recovered]
            if not matched:
                anchored = _anchored_table_range(m, tables)
                if anchored is not None:
                    range_mentioned.update(anchored)
                    continue          # “Table 14-25” 是表号区间（至少一个端点存在），不能把 “14-25” 当成单个表号
                if _numbered_children(m.label, tables) or _implausible(m.label, tables):
                    continue          # 按章编号的“表 3”同理
                if canonical_label(m.label) in caption_only:
                    continue          # 只有表注没有表体的表：表号存在，不报“不存在”
                if m.label in reported_missing:
                    continue
                reported_missing.add(m.label)
                status, message = _missing_status(doc, "table", m.label, tables,
                                                  f"论文中只有{_label_text('表', [t.label for t in tables.values()])}。")
                findings.append(self.finding(
                    status, "table_number_missing", f"正文提到的表 {m.label} 不存在",
                    severity=Severity.MAJOR, message=message, location=self._locate(doc, m)))

        if supplement:
            return findings
        mentioned: set[str] = set(range_mentioned)
        for m in (x for x in mentions if x.kind == "table"):
            matched = _matching_objects(m.label, tables)
            if not matched:
                recovered = _recover_glued_label(m.label, tables)
                if recovered is not None:
                    matched = [recovered]
            if matched:
                mentioned.update(canonical_label(item.label) for item in matched)
            else:
                mentioned |= _numbered_children(m.label, tables)
        appendix = _appendix_start(doc)
        unmentioned = [table for label, table in tables.items()
                       if label not in mentioned and not _in_appendix(table.location, appendix)
                       and not _in_appendix_section(doc, table.location)
                       and evidence.mention_line(doc, "table", label, table.location) is None
                       and not _discussed_in_text(doc, table)]
        if len(unmentioned) == 1:
            table = unmentioned[0]
            findings.append(self.finding(
                Status.ADVISORY, "table_not_mentioned", f"表 {table.label} 在正文中没有被提及",
                severity=Severity.MINOR, location=table.location))
        elif len(unmentioned) > 1:
            labels = "、".join(f"表 {table.label}" for table in unmentioned)
            findings.append(self.finding(
                Status.ADVISORY, "table_not_mentioned",
                f"正文没有按编号引用表（共 {len(unmentioned)} 个）",
                severity=Severity.MINOR, location=unmentioned[0].location,
                message=f"包括{labels}。这些表的内容可能在正文中被讨论，但没有出现“表N”这样的编号引用；"
                        "如果期刊不要求编号引用，可忽略这条格式提示。",
                evidence=[Evidence(label=f"表 {table.label}", text=(table.caption or "")[:100],
                                   location=table.location)
                          for table in unmentioned[:12]]))
        return findings

    def _check_equations(self, doc: PaperDoc, mentions: list[_Mention]) -> list[Finding]:
        equations = {canonical_label(e.label): e for e in doc.equations}
        if not equations:
            return []
        findings: list[Finding] = []
        reported: set[str] = set()
        for m in (x for x in mentions if x.kind == "equation"):
            if m.label not in equations and m.label not in reported:
                if _equation_mention_is_reference(doc, m):
                    continue          # “using the Institute of Medicine equations (28)”：括号数字是参考文献 28，不是公式号
                reported.add(m.label)
                status = Status.CONFIRMED
                message = f"识别到的公式编号：{'、'.join(_ordered_labels([e.label for e in equations.values()]))}。"
                proof = evidence.equation_line(doc, m.label)
                nums = [int(k) for k in equations if str(k).isdigit()]
                missing_num = int(m.label) if m.label.isdigit() else None
                near = bool(nums) and missing_num is not None and min(nums) <= missing_num <= max(nums)
                # 缺失编号远超已识别公式的最大编号（如只识别到 1–10 却引用 (17)）时，
                # 更可能是带编号公式未被解析器识别，不足以确认“公式不存在”，统一降为疑似。
                far_beyond = bool(nums) and missing_num is not None and missing_num > max(nums) + 2
                if proof is not None:
                    status, message = Status.NOT_ASSESSABLE, _parse_miss(message, proof)
                elif near or far_beyond:
                    status = Status.SUSPECTED
                    reason = ("缺失编号位于已识别公式编号范围内" if near
                              else "缺失编号超出已识别公式编号的最大值，可能存在未解析的带编号公式")
                    message += (f"{reason}，可能是公式编号未被解析，"
                                "也可能是正文编号引用有误，请人工核对原文。")
                findings.append(self.finding(
                    status, "equation_number_missing", f"正文提到的公式 ({m.label}) 不存在",
                    severity=Severity.MINOR, message=message, location=self._locate(doc, m)))
        return findings

    @staticmethod
    def _locate(doc: PaperDoc, mention: _Mention):
        return locate_text(doc, mention.raw, page=mention.sentence.location.page) or mention.sentence.location


def _equation_mention_is_reference(doc: PaperDoc, mention: _Mention) -> bool:
    """括号式参考文献编号有时紧跟在 “equations” 后，如 “... Institute of Medicine equations (28)”。"""
    ref = next((r for r in doc.references if canonical_label(r.label) == mention.label), None)
    if ref is None:
        return False
    text = mention.sentence.text
    idx = text.find(mention.raw)
    if idx < 0:
        return False
    before = text[max(0, idx - 160):idx]
    if not before:
        return False
    names = []
    if ref.authors:
        first_author = ref.authors[0]
        names.extend(piece.strip() for piece in re.split(r"\.\s+", first_author) if piece.strip())
        surname = author_surname(first_author)
        if surname:
            names.append(surname)
    return any(len(name) >= 4 and re.search(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", before, re.I)
               for name in names)


_CONTENT_STOP = set("图表的是在与和及为了中上下所示如见一二三四五六七八九十本文我们其这那有无不对从到由按个种条项".split())
_EN_CONTENT_STOP = {"table", "figure", "fig", "number", "per", "the", "and", "of", "in", "on", "for", "with",
                    "from", "to", "by", "at", "as", "is", "are", "was", "were", "this", "that", "these",
                    "those", "all", "two", "three", "one", "a", "an"}


def _caption_terms(caption: str) -> set[str]:
    """图注/表注里的内容词：中文 2–3 字片段和英文单词。"""
    caption = re.sub(r"^(?:图|表)\s*[0-9A-Za-z.\-]+\s*", "", caption or "")
    terms: set[str] = set()
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", caption):
        for size in (2, 3):
            for start in range(len(run) - size + 1):
                term = run[start:start + size]
                if term not in _CONTENT_STOP and any(ch not in _CONTENT_STOP for ch in term):
                    terms.add(term)
    terms.update(word.lower() for word in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", caption)
                 if word.lower() not in _EN_CONTENT_STOP)
    return terms


def _discussed_in_text(doc: PaperDoc, obj) -> bool:
    """正文没有写“图N/表N”，但同一页附近在讨论它的内容时，不报“未提及”。

    规则只用于提示级发现项：图注/表注的内容词（2–3 字片段、英文词）在前后两页的
    正文句子中出现至少 3 个，就认为作者已经在描述这个图/表，只是没有按编号引用。
    """
    terms = _caption_terms(getattr(obj, "caption", "") or "")
    if len(terms) < 4:
        return False
    page = getattr(getattr(obj, "location", None), "page", 0) or 0
    nearby = " ".join(s.text for s in doc.sentences
                      if s.kind in ("body", "abstract") and abs((s.location.page or 0) - page) <= 2).lower()
    return bool(nearby) and sum(term in nearby for term in terms) >= 3


def _fold(text: str) -> str:
    """去掉重音符号（PDF 中常拆成 “D´ejean”“G¨obel”），便于比较姓氏。"""
    import unicodedata
    text = re.sub(r"[´`¨˜ˆ˘˚¸]", "", text)
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


def extract_mentions(text: str) -> list[tuple[str, str, list[str]]]:
    """从一句话里提取图、表、公式提及，返回 (类型, 编号, 子图列表)，按出现顺序排列。"""
    return [(m.kind, m.label, m.subfigures) for m in _scan_mentions(text)]


def _scan_mentions(text: str, before: str = "", after: str = "") -> list[_ParsedMention]:
    """before/after：上一行/下一行的文字（行被拆开时，“Supplementary” 或文献引用可能落在相邻行）。"""
    out: list[_ParsedMention] = []
    pos = 0
    while True:
        prefix = PREFIX_RE.search(text, pos)
        plos = PLOS_PREFIX_RE.search(text, pos)
        if plos and (prefix is None or plos.start() < prefix.start()):
            kind = "table" if plos.group("marker").lower().startswith("tab") else "figure"
            if not _in_citation(text, plos.start()) \
                    and not _refers_to_other_source(text, plos.end()):
                out.append(_ParsedMention(kind, canonical_label(plos.group("label")), [],
                                          text[plos.start():plos.end()]))
            pos = plos.end()
            continue
        if not prefix:
            break
        kind, chinese, marker = _prefix_info(prefix)
        # “historical figures93”中的 figures 是普通复数名词，后面直接粘着上标引用数字，不是 Figure 93
        prefix_text = text[prefix.start():prefix.end()]
        if (not chinese and kind in ("figure", "table") and prefix_text.lower().endswith("s")
                and prefix.end() < len(text) and text[prefix.end()].isdigit()):
            pos = prefix.end()
            continue
        if chinese and marker and _is_compound(text, prefix.start(), marker):
            pos = prefix.end()
            continue
        external_before = _refers_to_other_source_before(text, prefix.start())
        if _in_citation(text, prefix.start()) or external_before:
            pos = prefix.end()            # “[9, Table 6b]”“(Smith et al., 2020, Fig. 3)”“见文献[6]中的图10”：被引文献里的图表
            if external_before:
                # 同一来源的并列编号：“见文献[6]中的图4和图10”里的“图10”也要跳过
                first_parsed = _parse_label(text, prefix.end(), kind) if kind in ("figure", "table") else None
                if first_parsed is not None:
                    pos = first_parsed[2]
                while True:
                    sep = SEPARATOR_RE.match(text, pos)
                    if not sep:
                        break
                    nxt_pos = sep.end()
                    nxt_prefix = PREFIX_RE.match(text, nxt_pos)
                    if nxt_prefix:
                        kind3, _, _ = _prefix_info(nxt_prefix)
                        parsed = _parse_label(text, nxt_prefix.end(), kind3) if kind3 in ("figure", "table") else None
                        if parsed is not None:
                            pos = parsed[2]
                            continue
                    parsed = _parse_label(text, nxt_pos, kind)
                    if parsed is not None:
                        pos = parsed[2]
                        continue
                    break
            continue
        if SUPPLEMENT_BEFORE_RE.search((before + " " + text[:prefix.start()])[-30:]):
            pos = prefix.end()            # “Supplementary Fig. 10”“Extended Data Table 2”“补充材料图 3”：另附的材料
            continue

        if kind == "equation":
            m = re.match(rf"\s*[（(]\s*({LABEL})\s*[)）]", text[prefix.end():])
            if not m:
                pos = prefix.end()
                continue
            end = prefix.end() + m.end()
            out.append(_ParsedMention(kind, canonical_label(m.group(1)), [], text[prefix.start():end]))
            pos = end
            continue

        first = _parse_label(text, prefix.end(), kind)
        if first is None:
            pos = prefix.end()
            continue

        run_start = len(out)
        label, subs, end = first
        # “Table 159,77,79.”：表号 1 后面粘着上标文献 59,77,79；“Table 3118,120–124”
        # 是表 3 + 上标文献 118,120–124；“Table 5141–144” 是表 5 + 文献 [141–144]。
        # 这些逗号/破折号数字不是并列的表号/图号，不能继续拆成表 77、表 120。
        head_digits = label.split("-", 1)[0]
        if (kind in ("figure", "table") and len(head_digits) >= 3 and head_digits.isdigit()
                and not prefix_text.lower().endswith("s")):
            glued_comma = re.match(r"(?:\s*,\s*\d{1,3}(?:\s*[–\-—]\s*\d{1,3})?)+", text[end:])
            if glued_comma or "-" in label:
                end += glued_comma.end() if glued_comma else 0
                out.append(_ParsedMention(kind, canonical_label(label), subs, text[prefix.start():end]))
                pos = end
                continue
        alias = PLOS_ALIAS_RE.match(text[end:])
        if alias:
            alias_kind = "table" if alias.group("marker").lower().startswith("tab") else "figure"
            if alias_kind == kind:
                label = alias.group("label")
                end += alias.end()
        if _refers_to_other_source(text, end):
            pos = end                  # “Fig. 7 in [17]”：引用的是另一篇文献里的图，不是本文的图
            continue
        if prefix.start() == 0 and text[end:end + 1] == ")":
            pos = end                  # 页首页尾被截断的“Fig. 25).”残句，前缀“Supplementary (”在上一页/上一栏丢失
            continue
        tail_after = text[end:] + (" " + after if after else "")
        if re.match(r"\s*[)）](?:\s+\d{1,3})?\s*\[\d{1,3}(?:\s*[,，–\-]\s*\d{1,3})*\]", tail_after):
            pos = end                  # “(Figure 4) [50]”（中间可能夹有 PDF 行号）：括号内图号后紧跟文献引用，通常指被引文献里的图
            continue
        if re.match(r"\s*\)[.,;]?\s*$", text[end:]) \
                and re.search(r"(?<!\w)\d+(?:\.\d+)?(?:\s+\d+(?:\.\d+)?){2,}", text[max(0, prefix.start() - 80):prefix.start()]):
            pos = end                  # 图内坐标/刻度的数字串和正文残行粘连成句（“generations 0 100 100 220 0 … Fig. 25).”）
            continue
        if re.match(r"(?:\s+[-+]?\d+(?:\.\d+)?%?){2,}", text[end:end + 40]):
            pos = end                     # “Table 81.4 51.3 73.68 …”：表格数据行（类别名 Table 后面是数值），不是提及
            continue
        out.append(_ParsedMention(kind, canonical_label(label), subs, text[prefix.start():end]))
        while True:
            separator = SEPARATOR_RE.match(text, end)
            if not separator:
                break
            next_pos = separator.end()
            if kind == "figure":
                sub = PAREN_SUB_RE.match(text, next_pos)
                if sub:
                    out[-1].subfigures.append(sub.group(1).lower())
                    end = sub.end()
                    continue
            # “Fig 3B and S8 Table”：并列项带自己的类型/前缀时按它自己的类型解析，不能沿用前面的图
            next_plos = PLOS_PREFIX_RE.match(text, next_pos)
            if next_plos:
                kind2 = "table" if next_plos.group("marker").lower().startswith("tab") else "figure"
                out.append(_ParsedMention(kind2, canonical_label(next_plos.group("label")), [],
                                          text[next_pos:next_plos.end()]))
                end = next_plos.end()
                continue
            next_prefix = PREFIX_RE.match(text, next_pos)
            if next_prefix:
                kind2, chinese2, _ = _prefix_info(next_prefix)
                if kind2 not in ("figure", "table"):
                    break
                first2 = _parse_label(text, next_prefix.end(), kind2)
                if first2 is None:
                    break
                label2, subs2, end2 = first2
                out.append(_ParsedMention(kind2, canonical_label(label2), subs2, text[next_pos:end2]))
                end = end2
                continue
            nxt = _parse_label(text, next_pos, kind)
            if nxt is None:
                break
            label2, subs2, end2 = nxt
            if kind == "figure":
                if text[end2:end2 + 1] in "%％":
                    break              # “Fig. 2, 17.9%”：逗号后是百分比，不是另一张图
                if re.match(r"[-–—][A-Za-z]{2,}", text[end2:]):
                    break              # “Figure 4, 4E-BP1”：逗号后是蛋白名/化学名，不是子图 E
            if not chinese and _is_quantifier(text, end2):
                break
            if chinese and _is_quantifier(text, end2):
                break
            out.append(_ParsedMention(kind, canonical_label(label2), subs2, text[next_pos:end2]))
            end = end2

        pos = end
    return out


def _prefix_info(prefix: re.Match) -> tuple[str, bool, str | None]:
    if prefix.group("en_fig"):
        return "figure", False, None
    if prefix.group("en_tab"):
        return "table", False, None
    if prefix.group("en_eq"):
        return "equation", False, None
    if prefix.group("cn_fig"):
        return "figure", True, "图"
    if prefix.group("cn_tab"):
        return "table", True, "表"
    marker = "式" if prefix.group("cn_eq") == "式" else None
    return "equation", True, marker


def _is_compound(text: str, start: int, marker: str) -> bool:
    return start > 0 and text[start - 1] in COMPOUND_PREFIXES[marker]


def _is_quantifier(text: str, end: int) -> bool:
    m = re.match(r"\s*([个种类项篇张例人名年月日次组倍])", text[end:])
    if m:
        return True
    return bool(re.match(
        r"\s+(?:kinds?|types?|classes?|categories|items?|entries|papers?|articles?|examples?|persons?|people|"
        r"patients?|subjects?|participants?|years?|months?|days?|times?|groups?|studies|trials?|strains?|"
        r"species|samples?|sites?|cases?|genes?|proteins?|methods?|steps?|stages?|levels?|domains?|segments?|"
        r"regions?|sections?|chapters?|parts?|rows?|columns?|variables?|factors?|models?|datasets?|cohorts?|"
        r"centers?|countries?|schools?|hospitals?|clinics?|wards?|aspects?|features?|components?|parameters?|"
        r"indicators?|dimensions?|patterns?|clusters?|subtypes?|variants?|alleles?|mutations?|diseases?)\b",
        text[end:], re.I))


def _implausible(label: str, known: dict) -> bool:
    """编号远超论文中的最大编号（≥100 且超过 5 倍）：“in the figure 128²” 抽取后成了 “figure 1282”，是数值不是图号。"""
    numbers = [int(k) for k in known if k.isdigit()]
    return label.isdigit() and bool(numbers) and int(label) >= 100 and int(label) > 5 * max(numbers)


def _without_footnote_marker(doc: PaperDoc, m: "_Mention", known: dict) -> "_Mention":
    """“shown in Table 1.28”：上标脚注号 28 紧跟在 “Table 1.” 后面，抽取文字时变成了 “1.28”。
    论文里的图表都是整数编号、原文也没有 “Table 1.28” 这样的图注表注时，按 “表 1” 处理。"""
    if m.kind not in ("figure", "table") or "-" not in m.label or m.label in known or not known:
        return m
    if any("-" in k for k in known) or not re.search(r"\d\.\d", m.raw):
        return m
    if evidence.caption_line(doc, m.kind, m.label) is not None:
        return m
    return replace(m, label=m.label.split("-", 1)[0])


def _missing_status(doc: PaperDoc, kind: str, label: str, known: dict, message: str) -> tuple[Status, str]:
    """“图/表 N 不存在”的结论：原文中有这个图注、表注时是解析遗漏（无法评估）；
    带 S 的编号（补充材料中的图表）一律降为提示/待核实，避免把补充材料差异报成正文错误。"""
    proof = evidence.caption_line(doc, kind, label)
    if proof is not None:
        return Status.NOT_ASSESSABLE, _parse_miss(message, proof)
    # 题注行被版面识别成 body、且 “Table2” 中间漏空格时，caption_line 匹配不到；
    # 行首仍能看出是图/表题注（后面不是 shows/presents 等谓语）时视为解析遗漏。
    raw_line = _raw_caption_line(doc, kind, label)
    if raw_line:
        return Status.NOT_ASSESSABLE, (
            f"{message}但原文第 {raw_line.page} 页有一行“{raw_line.text[:120]}”，应是题注未识别出来，"
            f"不作为论文的问题报告，请人工确认。")
    if label.startswith("S"):
        name = "图" if kind == "figure" else "表"
        labels = [canonical_label(v.label) for v in known.values()] if known else []
        return Status.ADVISORY, (f"{name} {label} 的编号带 S，通常指补充材料中的{name}；当前解析到的编号为"
                                 f"{_label_text(name, labels) if known else '无'}，"
                                 f"请确认补充材料是否随论文一并提交以及编号是否只在补充材料中定义。")
    # 扫描件由 review.run_checks 统一把“确认”降为“疑似”并附扫描件说明，这里保持原结论。
    if evidence.is_scanned(doc):
        return Status.CONFIRMED, message
    # 题注解析自检门槛：缺失编号落在已解析编号范围内或紧邻最大值时，很可能是图注/表注没识别出来；
    # 证据不足时不再报 confirmed，降为 suspected 提示人工核对原文。
    if kind in ("figure", "table") and known:
        name = "图" if kind == "figure" else "表"
        canonical_labels = [canonical_label(v.label) for v in known.values()]
        nums = []
        for item in canonical_labels:
            m = re.match(r"^(\d+)(?:[.\-]\d+)?", str(item))
            if m:
                nums.append(int(m.group(1)))
        try:
            missing = int(re.match(r"^(\d+)", label).group(1))
        except Exception:
            missing = None
        near_existing = bool(nums) and missing is not None and (
            missing <= max(nums) or (max(nums) >= 3 and missing <= max(nums) + 3))
        # 解析覆盖率过低（只识别到 1–2 个编号，且最大值不超过 2）或缺失编号明显超出已识别最大值时，
        # 更可能是多栏/罗马数字/图片型题注没有解析出来，不足以确认“图表不存在”，统一降为疑似。
        sparse_known = bool(nums) and len(nums) <= 1 and max(nums) <= 2
        # 多页论文只解析到 1–2 个图/表却引用更后面的编号：大概率是图注/表注漏解析，
        # 不把“论文中只有图 1、图 2”当成确认错误（单页测试样张不受影响）。
        few_known_pdf = bool(nums) and len(nums) <= 2 and max(nums) <= 2 and (doc.page_count or 1) >= 5 \
            and missing is not None and missing >= max(nums) + 1
        far_beyond = bool(nums) and missing is not None and missing > max(nums) + 2
        if near_existing or sparse_known or far_beyond or few_known_pdf:
            if near_existing:
                reason = "缺失编号位于已有编号范围内或紧邻最大值"
            elif sparse_known or few_known_pdf:
                reason = "当前仅解析到极少量的图注/表注"
            else:
                reason = "缺失编号超出已识别编号的最大值"
            return Status.SUSPECTED, (
                f"{message}但当前{name}注解析到的编号为{_label_text(name, canonical_labels)}，"
                f"{reason}，可能是{name}注未被识别，也可能是正文编号引用有误，请人工核对原文。")
    return Status.CONFIRMED, message


def _raw_caption_line(doc: PaperDoc, kind: str, label: str):
    """在版面行里找行首的图/表题注；排除 “Table 2 shows…” 这类正文句子。"""
    for ln in doc.lines():
        text = (ln.text or "").strip()
        hit = match_caption(text)
        if not hit or hit[0] != kind or canonical_label(hit[1]) != canonical_label(label):
            continue
        tail = text
        prefix = r"Table|Tab\.?" if kind == "table" else r"Figure|Fig\.?"
        m = re.match(rf"^(?:\d{{1,3}}\s+)?(?:{prefix})\s*{re.escape(hit[1])}(?![0-9A-Za-z])", text, re.I)
        if m:
            tail = text[m.end():].lstrip(" .:：—-")
        if not tail or re.match(r"(?:shows?|presents?|lists?|summarizes?|reports?|gives?|displays?|indicates?)\b",
                                tail, re.I):
            continue
        return ln
    return None


def _parse_miss(message: str, proof) -> str:
    return (f"{message}但原文第 {proof.page} 页有“{evidence.quote(proof)}”，应是解析时没有识别出来，"
            f"不作为论文的问题报告，请人工确认。")


def _appendix_start(doc: PaperDoc) -> tuple[int, float] | None:
    """参考文献表结束的位置（页, y）。之后的图表在附录、补充材料里，常见的示例图集不在正文提及，不报“未被提及”。"""
    if not doc.references:
        return None
    last = max(doc.references, key=lambda r: (r.location.page, max((b[3] for b in r.location.bboxes), default=0)))
    return last.location.page, max((b[3] for b in last.location.bboxes), default=0)


def _split_sub_label(label: str) -> tuple[str, str]:
    """判断编号是不是带字母后缀的子编号：“6A”→("6","a")，“1b”→("1","b")。"""
    low = canonical_label(label).lower()
    m = re.fullmatch(r"(.*?\d)([a-z])", low)
    return (m.group(1), m.group(2)) if m else (low, "")


def _label_suffix(label: str) -> str:
    return _split_sub_label(label)[1]


def _matching_objects(label: str, known: dict) -> list:
    """把正文的“图1”“表6”与图注“FIG. 1a/1b”“TABLE 6A/6B”对应起来。

    有些期刊把子图/分表直接命名成主编号带字母（如 FIG. 1a、TABLE 6A），正文却写“图1”“表6”；
    按基础编号匹配，避免把确实存在的图表误报成缺失。
    """
    low = canonical_label(label).lower()
    exact = [v for k, v in known.items() if k.lower() == low]
    if exact:
        return exact
    base, suffix = _split_sub_label(label)
    matched = []
    for key, value in known.items():
        key_base, key_suffix = _split_sub_label(key)
        if key_base == low:              # 正文说“图1”，图注是 FIG. 1a/1b
            matched.append(value)
        elif suffix and key_base == base and not key_suffix:   # 正文说“图1a”，图注只有图1
            matched.append(value)
    return matched


def _numbered_children(label: str, known: set[str]) -> set[str]:
    """按章编号的父编号：“1” → {“1-1”, “1-2”, …}。"""
    prefix = label + "-"
    return {item for item in known if item.startswith(prefix)}


def _in_appendix_section(doc: PaperDoc, location: Location) -> bool:
    """对象是否位于附录标题之后：DeepSeek-R1 等把附录放在参考文献之前，只按“最后一条参考文献”判断不够。"""
    if not location.bboxes:
        return False
    page, y = location.page, min(box[1] for box in location.bboxes)
    last = None
    for ln in doc.lines():
        if ln.kind != "heading":
            continue
        if ln.page < page or (ln.page == page and ln.bbox[1] <= y):
            if last is None or (ln.page, ln.bbox[1]) > (last.page, last.bbox[1]):
                last = ln
    return bool(last and APPENDIX_HEADING_RE.match(last.text.strip()))


def _in_appendix(location: Location, appendix: tuple[int, float] | None) -> bool:
    if appendix is None or not location.bboxes:
        return False
    page, y = appendix
    return location.page > page or (location.page == page and location.bboxes[0][1] > y)


SUPPLEMENT_BEFORE_RE = re.compile(r"(?:Supplementa(?:ry|l)|Suppl\.|Supporting(?:\s+Information)?|Extended\s+Data|"
                                  r"Online|SI|补充材料|补充|附录|电子附件)\s*(?:[(（]?\s*)$", re.I)


def _refers_to_other_source(text: str, end: int) -> bool:
    """“Fig. 7 in [17]”“Table 2 in 17”“Figure 3 of Vermeesch, 2018a”“Figures 3 and 5 of Vermeesch, 2006”：引用的是被引文献里的图/表。"""
    tail = text[end:end + 120]
    author_year = (r"[A-Z][A-Za-z'’\-]+(?:\s+(?:et\s+al\.?|and\s+[A-Z][A-Za-z'’\-]+))?"
                   r",?\s*\(?(?:19|20)\d{2}[a-z]?\)?")
    if re.match(r"\s+(?:in|of)\s+\[?\d{1,3}\]?(?=\s|[,.;:)]|$)", tail):
        return True
    if re.match(rf"\s+(?:in|of)\s+(?:ref(?:erence)?\.?\s*)?{author_year}", tail):
        return True
    # “Figures 3 and 5 of Vermeesch, 2006”：并列编号共享外部来源后缀
    if re.match(rf"\s*(?:,|and|&)\s*\d{{1,3}}(?:\s*,\s*\d{{1,3}})*\s+(?:in|of)\s+(?:ref(?:erence)?\.?\s*)?{author_year}", tail):
        return True
    return bool(re.search(r"\b(?:in|of)\s+(?:ref(?:erence)?\.?)\s*\[?\d{1,3}\]?(?=\s|[,.;:)]|$)", tail, re.I))


def _refers_to_other_source_before(text: str, start: int) -> bool:
    """中文“见文献[6]中的图10”“摘引自文献[6]的图10”“文献[6]原图10”：被引文献里的图，不是本文图。"""
    before = text[max(0, start - 40):start]
    return bool(re.search(r"(?:文献|reference|ref\.?)\s*\[?\d{1,3}(?:\s*[-–,，]\s*\d{1,3})*\]?"
                          r"\s*(?:中|原)?(?:的)?\s*$", before, re.I))


def _in_citation(text: str, pos: int) -> bool:
    """提及位于引用括号内、跟在文献编号或著者年份之后：“[9, Table 6b]”“[21, Section 4, Table 2]”
    “(Smith et al., 2020, Fig. 3)”。"""
    before = text[max(0, pos - 120):pos]
    if re.search(r"\([^()]*\b(?:19|20)\d{2}[a-z]?\s*[,;]\s*(?:see\s+)?$", before):
        return True
    last_open = text.rfind("[", 0, pos)
    if last_open < 0 or text.rfind("]", 0, pos) > last_open:
        return False
    close = text.find("]", pos)
    if close < 0:
        return False
    inner = text[last_open + 1:pos]
    # 引用括号里先出现文献编号，后面还可以跟 “Section 4,”“see” 等定位说明
    return bool(re.match(r"^\s*\d{1,3}(?:\s*[,–\-—]\s*\d{1,3})*(?:\s*[,;]\s*[^\[\]]*)?$", inner))


def _parse_label(text: str, pos: int, kind: str) -> tuple[str, list[str], int] | None:
    m = re.match(rf"\s*({LABEL})(?![A-Za-z]{{2}})", text[pos:])      # “Table 1, S2ORC provides” 中的 S2ORC 不是编号
    if not m and kind == "table":                                   # IEEE 等期刊的表号：Table I、Tables I–III
        roman = re.match(r"\s*([IVX]{1,6})(?:\s*[–—-]\s*([IVX]{1,6}))?(?![A-Za-z])", text[pos:])
        if roman:
            a, b = roman_to_int(roman.group(1)), roman_to_int(roman.group(2) or "")
            label = f"{a}-{b}" if a and b and b > a else str(a)
            return label, [], pos + roman.end()
    if not m:
        return None
    label = m.group(1)
    end = pos + m.end()
    subs: list[str] = []
    if kind == "figure":
        sub = EN_SUB_RE.match(text, end)
        if sub:
            subs = [sub.group(1).lower()]
            end = sub.end()
        else:
            sub = PAREN_SUB_RE.match(text, end)
            if sub:
                subs = [sub.group(1).lower()]
                end = sub.end()
    return label, subs, end


def _drop_footnote_mark(m: _Mention, known: set[str]) -> str:
    """“…are reported in Figure 8.⁵ We fit…”：句末的脚注上标抽取后变成 “Figure 8.5”。

    全文图表都是整数编号、整数部分的编号存在、且后面紧接大写开头的新句子时，按整数编号处理。
    """
    label = m.label
    if "-" not in label or label in known or any("-" in k for k in known):
        return label
    head, tail = label.split("-", 1)
    if head not in known or not tail.isdigit():
        return label
    text = m.sentence.text
    i = text.find(m.raw)
    after = text[i + len(m.raw):] if i >= 0 else ""
    return head if re.match(r"\s+[A-Z]", after) else label


def _drop_equation_decimal(m: _Mention, known: set[str]) -> _Mention:
    """论文公式全是整数编号时，“equation (3.2)” 多是把第 3 节/第 3 个公式的编号读成了小数；
    若整数部分 3 确实存在，按公式 3 处理，避免把正文中的交叉引用误报成公式不存在。"""
    if "-" not in m.label or m.label in known or not known or any("-" in k for k in known):
        return m
    head, tail = m.label.split("-", 1)
    if head in known and tail.isdigit():
        return replace(m, label=head)
    return m


def _inside_table(location: Location, table_boxes: list[tuple[int, tuple[float, float, float, float]]]) -> bool:
    """文字块主体落在已识别表格区域内时，不把它当作正文提及（表格单元格里的编号不是正文引用）。"""
    if not location or not location.bboxes:
        return False
    for page, tbox in table_boxes:
        if page != location.page:
            continue
        tx1, ty1, tx2, ty2 = tbox
        area = max(1.0, (tx2 - tx1) * (ty2 - ty1))
        for box in location.bboxes:
            x1, y1, x2, y2 = box
            overlap = max(0.0, min(x2, tx2) - max(x1, tx1)) * max(0.0, min(y2, ty2) - max(y1, ty1))
            if overlap / area >= 0.5:
                return True
    return False


def _recover_glued_label(label: str, known: dict) -> object | None:
    """“Table 3118,120–124” 解析成编号 3118（实为表 3 + 上标文献 118,120–124）：
    若编号前缀对应一个已解析表/图，则归回该对象，避免把粘连编号报成不存在的表/图。"""
    head = str(label or "").split("-", 1)[0]
    if not head.isdigit() or len(head) < 3:
        return None
    for cut in range(len(head) - 1, 0, -1):
        prefix = head[:cut]
        if prefix in known:
            return known[prefix]
    return None


def _anchored_table_range(m: _Mention, known: dict[str, object]) -> set[str] | None:
    """单数写法 “Table 14-25” 若区间端点中至少有一个确实存在，按表号区间处理，而不是单个表号。"""
    if m.kind != "table" or "-" not in m.label:
        return None
    if not re.match(r"^(?:Table(?!s)|Tab\.?|表)\s", m.raw, re.I):
        return None
    a, b = m.label.split("-", 1)
    if not (a.isdigit() and b.isdigit()) or not 0 < int(b) - int(a) <= 60:
        return None
    if a not in known and b not in known:
        return None
    return {label for label in known if label.isdigit() and int(a) <= int(label) <= int(b)}


def _expand_range(m: _Mention, known: set[str]) -> list[_Mention]:
    """“Figs. 2-4” 在按章编号的论文里是图 2-4，在普通论文里是图 2 到图 4。

    编号本身存在、或论文用的就是按章编号（有带“-”的编号）时，按一个编号处理；否则按区间展开。
    """
    if "-" not in m.label or m.label in known or any("-" in k for k in known):
        return [m]
    a, b = m.label.split("-", 1)
    plural = (m.kind == "equation" or
              bool(re.match(r"(?:Tables|Figures|Figs\.?|Tabs\.?|Equations?|Eqs\.?|图|表|公式|式)\s",
                            m.raw, re.I)))
    if not plural:
        return [m]          # 单数 “Table 14-25” 更像一个异常编号/排版错误，不展开成十几个不存在的表
    if not (a.isdigit() and b.isdigit()) or not 0 < int(b) - int(a) <= 60:
        return [m]
    return [_Mention(m.kind, str(n), [], m.raw, m.sentence) for n in range(int(a), int(b) + 1)]


def _label_key(label: str) -> tuple:
    return tuple(int(part) if part.isdigit() else 10 ** 6 for part in re.split(r"[.\-]", label.lstrip("S")))


def _ordered_labels(labels) -> list[str]:
    return sorted(labels, key=lambda x: (x.startswith("S"), _label_key(x), x))


def _label_text(prefix: str, labels) -> str:
    return "、".join(f"{prefix} {label}" for label in _ordered_labels(labels))
