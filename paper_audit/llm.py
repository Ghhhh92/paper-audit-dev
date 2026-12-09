"""可选的大模型客户端（OpenAI 兼容接口）。

只做一件事：在规则拿不准时，让模型从候选文献中选一个。未配置或调用失败时返回 None，
调用方自动保持“弱匹配”或“无法评估”，不会因为大模型不可用而影响其他核查项。

外部请求使用 Services.http，不新建 HTTP 客户端，也不引入 openai 等新依赖。
"""

from __future__ import annotations

import json
import logging
import re
import threading
from typing import Any, Optional

import httpx

log = logging.getLogger(__name__)

ADJUDICATE_SYSTEM = (
    "你是学术文献核验助手。给定一条参考文献和若干候选记录，判断哪一条是同一篇文献。"
    "只输出 JSON，例如 {\"index\": 0}；没有一条是同一篇时输出 {\"index\": null}。"
)


class LlmClient:
    def __init__(self, base_url: str, api_key: str, model: str, http: httpx.Client,
                 max_calls: int = 200, timeout: float = 60.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.http = http
        self.max_calls = max_calls
        self.timeout = timeout
        self.calls = 0
        self._lock = threading.Lock()

    @classmethod
    def from_config(cls, config: Any, http: Optional[httpx.Client]) -> Optional["LlmClient"]:
        base_url = getattr(config, "LLM_BASE_URL", "")
        model = getattr(config, "LLM_MODEL", "")
        if not (base_url and model and http is not None):
            return None
        return cls(base_url, getattr(config, "LLM_API_KEY", ""), model, http,
                   getattr(config, "LLM_MAX_CALLS", 200))

    def info(self) -> dict[str, Any]:
        return {"model": self.model, "calls": self.calls}

    def adjudicate_reference(self, ref, candidates: list[tuple[float, dict[str, Any]]]) -> Optional[int]:
        """从候选记录中选一个下标；模型不可用、输出不合法或越界时返回 None。"""
        if not candidates:
            return None
        payload = {
            "reference": {"title": ref.title, "authors": ref.authors[:3], "year": ref.year,
                          "venue": ref.venue, "doi": ref.doi},
            "candidates": [{"index": i, "title": _title(record), "authors": _authors(record),
                            "year": _year(record), "venue": _venue(record), "doi": record.get("DOI", "")}
                           for i, (_, record) in enumerate(candidates)],
        }
        data = self._complete_json(ADJUDICATE_SYSTEM, json.dumps(payload, ensure_ascii=False))
        if not data:
            return None
        index = data.get("index")
        if isinstance(index, int) and 0 <= index < len(candidates):
            return index
        return None

    def complete_json(self, system: str, user: str) -> Optional[dict[str, Any]]:
        """通用 JSON 调用入口，供离线复核等场景复用（在线核查项仍只走专用方法）。"""
        return self._complete_json(system, user)

    def _complete_json(self, system: str, user: str) -> Optional[dict[str, Any]]:
        with self._lock:
            if self.calls >= self.max_calls:
                log.warning("本次审查的大模型调用次数已达上限 %d", self.max_calls)
                return None
            self.calls += 1
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = {"model": self.model, "temperature": 0,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "response_format": {"type": "json_object"}}
        try:
            resp = self.http.post(f"{self.base_url}/chat/completions", json=body, headers=headers,
                                  timeout=self.timeout)
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            log.info("大模型调用失败：%s", exc)
            return None
        try:
            return json.loads(_strip_fences(str(content)))
        except json.JSONDecodeError:
            return None


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    return text


def _title(record: dict[str, Any]) -> str:
    titles = record.get("title") or [""]
    return str(titles[0]) if titles else ""


def _authors(record: dict[str, Any]) -> list[str]:
    return [str(a.get("family", "")) for a in (record.get("author") or []) if isinstance(a, dict)][:3]


def _year(record: dict[str, Any]) -> str:
    parts = (record.get("issued") or {}).get("date-parts") or [[None]]
    return str(parts[0][0]) if parts and parts[0] else ""


def _venue(record: dict[str, Any]) -> str:
    titles = record.get("container-title") or [""]
    return str(titles[0]) if titles else ""
