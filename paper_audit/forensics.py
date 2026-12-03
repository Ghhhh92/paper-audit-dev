"""AI 图像识别接口客户端。

课题组接口的字段名以实际文档为准；score_key / score_scale 可在构造时调整。
"""

from __future__ import annotations

import httpx


class HttpForensicsClient:
    name = "http"

    def __init__(self, url: str, token: str = "", *, score_key: str = "score",
                 score_scale: float = 1.0, timeout: float = 30.0):
        self.url = url
        self.token = token
        self.score_key = score_key
        self.score_scale = score_scale
        self.timeout = timeout

    def detect(self, png_bytes: bytes) -> float:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        resp = httpx.post(
            self.url,
            files={"file": ("image.png", png_bytes, "image/png")},
            headers=headers,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        score = data.get(self.score_key) if isinstance(data, dict) else None
        if score is None:
            raise ValueError(f"接口返回中没有分数字段 {self.score_key}")
        return float(score) / self.score_scale
