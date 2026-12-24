"""数值工具（多个核查项共用）。一律使用 Decimal，避免浮点误差造成误报。"""

from __future__ import annotations

import re
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal


def to_decimal(text: str) -> Decimal:
    """“1,234.5%” → Decimal("1234.5")；“−3.2” → Decimal("-3.2")。"""
    cleaned = text.replace(",", "").replace("−", "-").replace("％", "").replace("%", "").strip()
    # 论文排版常把负号排成 en dash（“β = –0.223”）；只处理开头的负号，不动 “0.77–0.85” 这类区间
    if cleaned.startswith(("–", "—")):
        cleaned = "-" + cleaned[1:]
    return Decimal(cleaned)


def decimals_of(text: str) -> int:
    """原文写了几位小数：“26.0%” → 1，“120” → 0。"""
    m = re.search(r"\.(\d+)", text)
    return len(m.group(1)) if m else 0


def within_rounding(value: Decimal, reported: str, *, allow_truncation: bool = False) -> bool:
    """按原文的小数位数判断是否一致：真实值与文中数值之差不超过半个末位单位。

    例：value = 25.0、文中 “26.0” → 不一致；value = 84.27、文中 “84.3” → 一致。
    allow_truncation=True 时也接受向零截断到原文小数位的结果（149/864 = 17.24537… 写成 17.24%）。
    """
    d = decimals_of(reported)
    half_unit = Decimal(5) * Decimal(10) ** -(d + 1)
    shown = to_decimal(reported)
    if abs(value - shown) <= half_unit + Decimal("1e-9"):
        return True
    if allow_truncation and value >= 0 and shown >= 0:
        quantum = Decimal(1).scaleb(-d)
        truncated = value.quantize(quantum, rounding=ROUND_DOWN)
        return abs(truncated - shown) <= Decimal("1e-9")
    return False


def fmt(value: Decimal, decimals: int) -> str:
    """四舍五入到指定小数位，用于在计算过程中展示。"""
    return str(value.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP))
