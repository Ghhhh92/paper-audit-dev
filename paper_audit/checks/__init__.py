"""核查项。自动导入本目录下所有不以下划线开头的模块，触发其中的 @register。"""

from __future__ import annotations

import importlib
import pkgutil

from .base import REGISTRY, Check, CheckContext, CheckOutcome, Services, register

__all__ = ["REGISTRY", "Check", "CheckContext", "CheckOutcome", "Services", "register", "load_checks"]


def load_checks() -> list[type[Check]]:
    """返回所有核查项（按 order 排序）。"""
    for module in pkgutil.iter_modules(__path__):
        if module.name != "base" and not module.name.startswith("_"):
            importlib.import_module(f"{__name__}.{module.name}")
    return sorted(REGISTRY.values(), key=lambda c: (c.order, c.id))
