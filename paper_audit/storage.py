"""运行数据的读写。沿用现有的 data/reviews/<review_id>/ 目录结构：

    paper.pdf       用于解析和显示
    result.json     审查结果（进行中也会写入）
    paperdoc.json   解析结果（参考文献总览、报告使用）
    pages/          按需生成的页面图片

写入一律先写临时文件再替换，避免前端或另一个线程读到半个 JSON。
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict[str, Any]) -> None:
    write_text(path, json.dumps(data, ensure_ascii=False))


def write_text(path: Path, text: str) -> None:
    # mkstemp 返回绝对路径；Windows 下 os.replace 的源和目标必须同为绝对或同为相对路径
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp_")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
