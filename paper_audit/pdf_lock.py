"""PyMuPDF 进程内互斥锁。

PyMuPDF（含 find_tables）不是线程安全的：后台解析线程、FastAPI 同步接口的线程池、
AI 图像检测同时打开 PDF 时，表格/文本提取可能互相干扰，且异常会残留到同一进程后续的解析。
所有直接调用 pymupdf 打开/渲染/检测的地方（解析器、页面截图、AI 图像取图）都应持有这把锁。
网络请求等慢操作不要放在锁内。
"""

from __future__ import annotations

import threading

PYMUPDF_LOCK = threading.RLock()