"""指标词表（config/metrics.yaml）的读取与匹配。供结果一致性、数值计算两个核查项共用。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

from ..config import load_yaml


@dataclass
class Metric:
    name: str
    aliases: list[str]
    label: str = ""
    higher_is_better: bool = True
    bounds: Optional[tuple[float, float]] = None
    _pattern: re.Pattern = field(init=False, repr=False)

    def __post_init__(self) -> None:
        parts = sorted({a.lower() for a in self.aliases + [self.name]}, key=len, reverse=True)
        alt = "|".join(re.escape(p) for p in parts)
        # 英文按词边界匹配，中文直接匹配；短横线也视为词内连接符，
        # 避免把 “Semantic-Map-to-Image” 里的 Map 当成指标 mAP
        self._pattern = re.compile(
            rf"(?<![A-Za-z-])(?:{alt})(?![A-Za-z-])", re.I)

    @property
    def display_name(self) -> str:
        return self.label or self.name

    def found_in(self, text: str) -> bool:
        return bool(self._pattern.search(text or ""))


@dataclass
class Vocabulary:
    metrics: list[Metric]
    ours_aliases: list[str]

    def metric_in(self, text: str) -> Optional[Metric]:
        for metric in self.metrics:
            if metric.found_in(text):
                return metric
        return None

    def is_ours(self, text: str) -> bool:
        t = (text or "").strip().lower()
        return any(re.search(rf"(?<![a-z]){re.escape(a.lower())}(?![a-z])", t) for a in self.ours_aliases)


@lru_cache
def load_vocabulary(config_dir: Optional[Path] = None) -> Vocabulary:
    data = load_yaml("metrics.yaml", config_dir)
    metrics = []
    for name, spec in (data.get("metrics") or {}).items():
        spec = spec or {}
        bounds = spec.get("bounds")
        metrics.append(Metric(
            name=str(name),
            aliases=[str(a) for a in spec.get("aliases") or []],
            label=str(spec.get("label") or ""),
            higher_is_better=bool(spec.get("higher_is_better", True)),
            bounds=(float(bounds[0]), float(bounds[1])) if bounds else None,
        ))
    return Vocabulary(metrics=metrics, ours_aliases=[str(a) for a in data.get("ours_aliases") or []])
