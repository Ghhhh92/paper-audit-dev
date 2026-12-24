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
import threading
import time
from pathlib import Path
from typing import Any

# 同一进程内按文件加锁：后台任务写 result.json 时，SSE/API 可能正在读同一个文件。
# Windows 下 os.replace 遇到目标文件被读取会报 WinError 5，必须避免读写交错。
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(path: Path) -> threading.Lock:
    key = str(path)
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.Lock())


def read_json(path: Path) -> dict[str, Any]:
    path = Path(path).resolve()
    with _lock_for(path):
        return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict[str, Any]) -> None:
    write_text(path, json.dumps(data, ensure_ascii=False))


def review_summary(data: dict[str, Any]) -> dict[str, Any]:
    """历史列表用的轻量摘要：首页只读这个文件，不再把几十个 result.json 全文读一遍。"""
    counts: dict[str, int] = {}
    for finding in data.get("findings", []):
        status = finding.get("status", "")
        counts[status] = counts.get(status, 0) + 1
    summary = {"review_id": data.get("review_id", ""), "filename": data.get("filename", ""),
               "created_at": data.get("created_at", ""), "status": data.get("status", "done"),
               "counts": counts}
    # 旧结果（没有进度字段）保持原摘要结构；新结果才附带进度，首页历史列表可直接显示
    for key in ("progress", "progress_message", "stage", "completed_checks", "total_checks"):
        if key in data:
            summary[key] = data[key]
    return summary


def write_text(path: Path, text: str) -> None:
    # mkstemp 返回绝对路径；Windows 下 os.replace 的源和目标必须同为绝对或同为相对路径
    path = Path(path).resolve()
    with _lock_for(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp_")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        # 外部程序（杀毒、编辑器）也可能短暂持有目标文件：重试几次再放弃
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 4:
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
                    raise
                time.sleep(0.05 * (attempt + 1))
