"""核查项基类与注册机制。

每个核查项是 checks/ 目录下的一个文件，里面一个继承 Check 的类，用 @register 登记：

    @register
    class MyCheck(Check):
        id = "my_check"          # 唯一标识，定下来后不要改
        name = "我的核查项"       # 界面上显示的名称
        description = "一句话说明检查什么"
        order = 70               # 界面中的排序

        def run(self, ctx: CheckContext) -> CheckOutcome:
            findings = [...]
            return CheckOutcome(findings=findings, summary="检查了 N 处，发现 M 个问题")

文件放进 checks/ 目录就会被自动加载（以下划线开头的文件除外，留给共用工具）。
run() 抛出 NotImplementedError 时，该项显示为“尚未实现”；抛出其他异常时显示为“出错”，不影响其他核查项。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Protocol

import httpx

from ..models import Evidence, Finding, Location, PaperDoc, Severity, Status


class ForensicsClient(Protocol):
    """AI 图像识别接口（任务 T7 实现真实客户端）。返回 0–1 的分数，越大越像 AI 生成。"""

    def detect(self, png_bytes: bytes) -> float: ...


@dataclass
class Services:
    """核查项可以使用的外部能力。未配置的为 None，核查项应据此返回“无法评估”。"""
    http: Optional[httpx.Client] = None            # 访问外部文献数据库（离线模式下为 None）
    forensics: Optional[ForensicsClient] = None    # AI 图像识别接口
    pdf_path: Optional[Path] = None                # 原始 PDF，需要取图片时使用
    llm: Optional[Any] = None                      # 可选的大模型客户端（未配置时为 None）


@dataclass
class CheckContext:
    doc: PaperDoc
    services: Services = field(default_factory=Services)
    config: dict[str, Any] = field(default_factory=dict)   # 本核查项的配置（default_config 与 config.py 合并后）

    def cfg(self, key: str, default: Any = None) -> Any:
        return self.config.get(key, default)


@dataclass
class CheckOutcome:
    findings: list[Finding] = field(default_factory=list)
    summary: str = ""
    details: dict[str, Any] = field(default_factory=dict)


class Check:
    id: str = ""
    name: str = ""
    description: str = ""
    order: int = 100
    default_config: dict[str, Any] = {}

    def __init__(self) -> None:
        self._count = 0

    def run(self, ctx: CheckContext) -> CheckOutcome:
        raise NotImplementedError

    # ---- 生成发现项的帮助函数 ------------------------------------------------

    def finding(self, status: Status, reason_code: str, title: str, *, severity: Severity = Severity.MINOR,
                message: str = "", location: Optional[Location] = None, evidence: Optional[list[Evidence]] = None,
                computation: str = "", ref_label: str = "", details: Optional[dict] = None) -> Finding:
        """生成一条发现项，id 自动编号为 “<核查项 id>-<序号>”。"""
        self._count += 1
        return Finding(id=f"{self.id}-{self._count}", check_id=self.id, status=status, severity=severity,
                       reason_code=reason_code, title=title, message=message, location=location,
                       evidence=evidence or [], computation=computation, ref_label=ref_label,
                       details=details or {})

    def not_assessable(self, reason_code: str, title: str, message: str = "") -> CheckOutcome:
        """条件不满足、无法判断时返回“无法评估”（产生一条发现项，提醒人工处理）。"""
        f = self.finding(Status.NOT_ASSESSABLE, reason_code, title, severity=Severity.INFO, message=message)
        return CheckOutcome(findings=[f], summary=title)

    def not_applicable(self, summary: str) -> CheckOutcome:
        """论文中没有这一项要检查的对象（如没有参考文献表、没有表格）时返回，不产生发现项。"""
        return CheckOutcome(findings=[], summary=summary)


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------

REGISTRY: dict[str, type[Check]] = {}


def register(cls: type[Check]) -> type[Check]:
    if not cls.id:
        raise ValueError(f"{cls.__name__} 没有设置 id")
    if cls.id in REGISTRY and REGISTRY[cls.id] is not cls:
        raise ValueError(f"核查项 id 重复：{cls.id}")
    REGISTRY[cls.id] = cls
    return cls
