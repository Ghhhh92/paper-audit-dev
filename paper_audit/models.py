"""数据模型。整个系统只有两类核心数据：

1. PaperDoc：PDF 解析后的论文结构（页面、文本行、句子、参考文献、引用、图、表、公式）。
   解析器（parser.py）负责生成，核查项（checks/）只读不改。
2. Finding：核查项发现的一条问题（结论类型、原因代码、标题、说明、原文位置、证据、计算过程）。

坐标约定：所有 bbox 都是 PDF 坐标 (x0, y0, x1, y1)，单位是“点”，左上角为原点；页码从 1 开始。

修改约定：可以新增字段（给默认值），不要删除或改名已有字段——前端和测试都依赖它们。
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field

BBox = tuple[float, float, float, float]


# ---------------------------------------------------------------------------
# 论文结构
# ---------------------------------------------------------------------------

class Location(BaseModel):
    """原文位置：第几页、哪些矩形框。前端据此在页面上画高亮框。"""
    page: int
    bboxes: list[BBox] = Field(default_factory=list)
    quote: str = ""                       # 这段位置对应的原文（可选）


# 文本行所属的区域
# footnote：正文页底部的脚注（不切成正文句子，但其中的文献引用、图表提及计入）
LineKind = Literal["front", "abstract", "heading", "body", "caption", "references", "table", "figure", "back", "footnote"]


class Line(BaseModel):
    text: str
    page: int
    bbox: BBox
    block: int                            # 所在文本块编号（全文递增），同一段落通常在同一块
    kind: LineKind = "body"
    section: str = ""                     # 所在章节标题，如 "2 Methods"
    size: float = 0.0                     # 字号（这一行中字数最多的那段文字）
    bold: bool = False                    # 是否粗体（含黑体等标题字体）


class Sentence(BaseModel):
    id: str                               # 如 "s-12"
    text: str
    kind: LineKind                        # "abstract" 或 "body"
    section: str
    location: Location


class Reference(BaseModel):
    """参考文献表中的一条。title/authors/year/venue 由规则粗略解析，可能为空。"""
    label: str                            # 编号，如 "3"
    raw: str                              # 原文整条
    authors: list[str] = Field(default_factory=list)
    title: str = ""
    venue: str = ""
    year: str = ""
    doi: str = ""                         # 小写，不含 https://doi.org/
    arxiv_id: str = ""
    volume: str = ""
    issue: str = ""
    pages: str = ""                       # 如 "436-444"
    doc_type: str = ""                    # GB/T 7714 文献类型标识：J 期刊、C 会议、M 专著、D 学位论文等
    numbered: bool = True                 # 参考文献表是否按编号排列（[1]、1.）；著者-出版年制为 False，label 只是序号
    location: Location
    parse_status: Literal["parsed", "partial", "missing"] = "parsed"   # 字段解析完整度
    confidence: float = 1.0               # 0–1，低置信时核查项应降低结论强度


class Citation(BaseModel):
    """正文中的一处文献引用，如 “[1, 3–5]” → labels = ["1", "3", "4", "5"]。"""
    raw: str
    labels: list[str]
    sentence_id: str
    location: Location


class Figure(BaseModel):
    """图。由图注生成。"""
    label: str                            # "2"；补充材料为 "S1"
    caption: str
    subfigures: list[str] = Field(default_factory=list)   # 图注中出现的子图标签，如 ["a", "b", "c", "d"]
    location: Location                    # 图注位置
    image_bboxes: list[BBox] = Field(default_factory=list)  # 图片所在区域（AI 图像检测使用）
    parse_status: Literal["parsed", "partial", "missing"] = "parsed"
    confidence: float = 1.0


class Table(BaseModel):
    """表。由表注生成，单元格内容由解析器填充。"""
    label: str
    caption: str
    location: Location                    # 表注位置
    rows: list[list[str]] = Field(default_factory=list)       # 单元格文本，第 0 行通常是表头
    cell_bboxes: list[list[Optional[BBox]]] = Field(default_factory=list)  # 与 rows 一一对应
    page: int = 0
    parse_status: Literal["parsed", "partial", "missing"] = "parsed"
    confidence: float = 1.0


class Equation(BaseModel):
    """带编号的公式。"""
    label: str                            # "1"
    location: Location
    parse_status: Literal["parsed", "partial", "missing"] = "parsed"
    confidence: float = 1.0


class Page(BaseModel):
    number: int
    width: float
    height: float
    scanned: bool = False                 # 整页被一张图片覆盖：扫描件，文字层由 OCR 生成，可能缺字漏行
    read_status: Literal["native", "ocr", "partial", "failed"] = "native"  # 文字来源/读取完整度
    lines: list[Line] = Field(default_factory=list)


class PaperDoc(BaseModel):
    filename: str
    page_count: int
    title: str = ""
    pages: list[Page] = Field(default_factory=list)
    sentences: list[Sentence] = Field(default_factory=list)
    references: list[Reference] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    figures: list[Figure] = Field(default_factory=list)
    tables: list[Table] = Field(default_factory=list)
    equations: list[Equation] = Field(default_factory=list)
    # 只有表注、找不到表体的表号（如提示词示例框、纯描述段落被当成表注）。
    # 这些不是数据表格，不放进 tables；但编号检查要知道这个表号出现过，
    # 否则正文引用它会被误报成「表 N 不存在」。
    caption_only_tables: list[str] = Field(default_factory=list)
    parse_quality: dict = Field(default_factory=dict)   # 各类对象的解析状态统计（见 quality.py）

    def lines(self, kind: Optional[str] = None) -> list[Line]:
        """全文的文本行（按阅读顺序），可按区域筛选。"""
        return [ln for p in self.pages for ln in p.lines if kind is None or ln.kind == kind]

    def sentence(self, sentence_id: str) -> Optional[Sentence]:
        return next((s for s in self.sentences if s.id == sentence_id), None)


# ---------------------------------------------------------------------------
# 核查结果
# ---------------------------------------------------------------------------

class Status(str, Enum):
    """结论类型。选择原则见 TRAE_GUIDE.md 第 3 节。"""
    CONFIRMED = "confirmed"               # 确认问题：证据完整、判断确定
    SUSPECTED = "suspected"               # 疑似问题：依赖推断，需人工复核
    TO_VERIFY = "to_verify"               # 待核实：外部数据库查不到可靠记录（不等于不存在）
    ADVISORY = "advisory"                 # 提示：不一定是错误，建议核对
    NOT_ASSESSABLE = "not_assessable"     # 无法评估：条件不满足（离线、未配置接口等）


STATUS_LABELS = {
    Status.CONFIRMED: "确认问题",
    Status.SUSPECTED: "疑似问题",
    Status.TO_VERIFY: "待核实",
    Status.ADVISORY: "提示",
    Status.NOT_ASSESSABLE: "无法评估",
}


class Severity(str, Enum):
    MAJOR = "major"                       # 重要
    MINOR = "minor"                       # 一般
    INFO = "info"                         # 信息


class VerdictDecision(str, Enum):
    """人工复核结论。exists/missing 用于“系统无法自动核验”的文献条目。"""
    CONFIRMED = "confirmed"               # 人工确认问题成立
    REJECTED = "rejected"                 # 人工判断为误报
    UNCERTAIN = "uncertain"               # 人工暂时无法判断
    EXISTS = "exists"                     # 人工已查到可靠书目记录，确认文献存在
    MISSING = "missing"                   # 人工检索后仍未找到；不等于证明文献不存在


class Verdict(BaseModel):
    """一条人工复核记录，追加保存，不覆盖历史。"""
    finding_id: str
    decision: VerdictDecision
    reason: str = ""
    reviewer: str = ""
    created_at: str = Field(default_factory=lambda: now_iso())
    revision: int = 0


class Evidence(BaseModel):
    """证据：论文中的其他位置（如表格单元格），或外部记录（如 Crossref 条目）。"""
    label: str                            # 如 "表 1 单元格"、"Crossref 记录"
    text: str = ""
    location: Optional[Location] = None
    url: str = ""


class Finding(BaseModel):
    id: str                               # 如 "numbering-1"，由 Check.finding() 自动生成
    check_id: str
    status: Status
    severity: Severity = Severity.MINOR
    reason_code: str                      # 稳定的英文原因代码，如 "citation_number_missing"
    title: str                            # 一句话标题
    message: str = ""                     # 说明：为什么是问题、怎么改
    location: Optional[Location] = None   # 原文位置（前端高亮）
    evidence: list[Evidence] = Field(default_factory=list)
    computation: str = ""                 # 计算过程，如 "30 / 120 × 100 = 25.0%，文中为 26.0%"
    ref_label: str = ""                   # 关联的参考文献编号（参考文献总览使用）
    details: dict = Field(default_factory=dict)   # 结构化补充信息（如图像检测分数、来源）


class CheckRun(BaseModel):
    """一个核查项的运行情况。"""
    check_id: str
    name: str
    status: Literal["done", "failed", "not_implemented"]
    summary: str = ""
    error: str = ""
    details: dict = Field(default_factory=dict)   # 结构化覆盖统计等；旧结果没有该字段时为空


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ReviewResult(BaseModel):
    review_id: str
    filename: str
    page_count: int
    paper_id: str = ""                    # 论文实体编号（按文件 sha256 去重）；旧结果没有该字段
    created_at: str = Field(default_factory=now_iso)
    checks: list[CheckRun] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    status: str = "done"                  # parsing / checking / done / failed；旧结果没有该字段时视为 done
    progress: int = 0                     # 0–100 的总体进度；旧结果没有该字段时为 0
    progress_message: str = ""            # 当前实际执行的动作，如“PyMuPDF 调用中（读取第 2/10 页）”
    stage: str = ""                       # 当前阶段代码，如 parsing / checking / llm_review / done
    completed_checks: int = 0             # 已完成（含失败）的核查项数
    total_checks: int = 0                 # 本次应运行的核查项总数
    error: str = ""
    verdicts: list[Verdict] = Field(default_factory=list)
    verdict_revision: int = 0
    environment: dict = Field(default_factory=dict)   # 解析规模、外部服务配置等运行信息

    def counts(self) -> dict[str, int]:
        out = {s.value: 0 for s in Status}
        for f in self.findings:
            out[f.status.value] += 1
        return out
