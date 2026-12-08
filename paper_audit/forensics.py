"""AI 图像识别接口适配层。

接口地址、字段名和分数量纲通过 config/forensics.yaml 配置，接口格式变化时通常只改 YAML。
请求优先使用 Services.http（与文献查询共用连接和超时）；没有传入时才退回 httpx.post。
"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx


@dataclass
class ForensicsResult:
    score: float                      # 统一为“疑似 AI 生成的概率”，0–1，越大越可疑
    label: Optional[str] = None
    heatmap_png: Optional[str] = None  # base64 编码的热力图（接口提供时）
    model_version: Optional[str] = None
    raw: dict[str, Any] = field(default_factory=dict)


def get_path(data: Any, path: Optional[str]) -> Any:
    """按点号路径取值：'data.result.0.score'。"""
    if not path:
        return None
    cur = data
    for part in path.split("."):
        if isinstance(cur, list) and part.isdigit():
            idx = int(part)
            cur = cur[idx] if idx < len(cur) else None
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
        if cur is None:
            return None
    return cur


class HttpForensicsClient:
    name = "http"

    def __init__(self, url: str, token: str = "", *, http: Optional[httpx.Client] = None,
                 config: Optional[dict[str, Any]] = None, score_key: str = "score",
                 score_scale: float = 1.0, timeout: float = 30.0):
        self.url = url
        self.token = token
        self.http = http
        self.config = config or {}
        self.score_key = score_key
        self.score_scale = score_scale
        self.timeout = timeout

    def analyze(self, png_bytes: bytes) -> ForensicsResult:
        cfg = self.config
        request = cfg.get("request") or {}
        response = cfg.get("response") or {}
        headers = {}
        if self.token:
            headers[cfg.get("auth_header", "Authorization")] = cfg.get("auth_prefix", "Bearer ") + self.token
        if request.get("mode", "multipart") == "json_base64":
            body = {request.get("image_field", "image"): base64.b64encode(png_bytes).decode(),
                    **(request.get("extra_fields") or {})}
            resp = self._post(json=body, headers=headers)
        else:
            files = {request.get("file_field", "file"): ("image.png", png_bytes, "image/png")}
            resp = self._post(files=files, data=request.get("extra_fields") or {}, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        score = get_path(data, response.get("score_path") or self.score_key)
        if score is None:
            raise ValueError(f"接口返回中找不到分数字段 {response.get('score_path') or self.score_key}")
        score = float(score) / float(response.get("score_scale") or self.score_scale or 1)
        if response.get("score_means", "ai_probability") == "real_probability":
            score = 1.0 - score
        heatmap_path = response.get("heatmap_path")
        return ForensicsResult(
            score=max(0.0, min(1.0, score)),
            label=_str(get_path(data, response.get("label_path"))),
            heatmap_png=_str(get_path(data, heatmap_path)),
            model_version=_str(get_path(data, response.get("model_version_path"))) or cfg.get("model_version"),
            raw={k: v for k, v in data.items() if k != heatmap_path} if isinstance(data, dict) else {},
        )

    def detect(self, png_bytes: bytes) -> float:
        """兼容旧接口：只返回分数。"""
        return self.analyze(png_bytes).score

    def _post(self, **kwargs) -> httpx.Response:
        if self.http is not None:
            return self.http.post(self.url, timeout=self.timeout, **kwargs)
        return httpx.post(self.url, timeout=self.timeout, **kwargs)


class MockForensicsClient:
    """测试与演示用：分数由图片内容哈希决定（同一张图结果固定）。"""

    name = "mock"

    def __init__(self, fixed_score: Optional[float] = None):
        self.fixed_score = fixed_score

    def analyze(self, png_bytes: bytes) -> ForensicsResult:
        score = self.fixed_score if self.fixed_score is not None else \
            int(hashlib.sha256(png_bytes).hexdigest()[:4], 16) / 0xFFFF
        return ForensicsResult(score=score, label="mock", model_version="mock（仅供测试，非真实检测）")

    def detect(self, png_bytes: bytes) -> float:
        return self.analyze(png_bytes).score


def build_forensics_client(config: Any, http: Optional[httpx.Client] = None):
    """按 config/forensics.yaml 创建客户端；未配置地址时返回 None。"""
    cfg = config.load_yaml("forensics.yaml") if hasattr(config, "load_yaml") else {}
    mode = (cfg.get("mode") or ("http" if getattr(config, "FORENSICS_URL", "") else "none")).lower()
    if mode == "mock":
        return MockForensicsClient(cfg.get("mock_score"))
    if mode != "http":
        return None
    url = getattr(config, "FORENSICS_URL", "") or cfg.get("url")
    if not url:
        return None
    return HttpForensicsClient(url, getattr(config, "FORENSICS_TOKEN", ""), http=http, config=cfg)


def _str(value: Any) -> Optional[str]:
    return None if value is None else str(value)
