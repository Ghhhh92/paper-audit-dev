"""Word 文档转 PDF：网页和命令行共用的 LibreOffice 封装。

服务器需要安装 LibreOffice（Ubuntu: libreoffice-writer；Windows: soffice.exe 在 PATH 中）。
转换失败只影响当前文件，不抛到 FastAPI 之外。
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path


class ConversionError(Exception):
    """给用户看的转换错误。"""


def to_pdf(src: Path, out_dir: Path) -> Path:
    exe = shutil.which("soffice") or shutil.which("libreoffice")
    if not exe:
        raise ConversionError("服务器未安装 LibreOffice，无法处理 Word 文件，请上传 PDF")

    src, out_dir = Path(src), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    profile = Path(tempfile.mkdtemp(prefix="paper-audit-lo-"))
    try:
        cmd = [
            exe,
            f"-env:UserInstallation={profile.as_uri()}",
            "--headless",
            "--convert-to", "pdf",
            "--outdir", str(out_dir),
            str(src),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired as exc:
            raise ConversionError("Word 转 PDF 超时，请改传 PDF") from exc
        target = out_dir / f"{src.stem}.pdf"
        if proc.returncode != 0 or not target.exists():
            raise ConversionError("Word 转 PDF 失败，请确认文件没有损坏，或直接上传 PDF")
        return target
    finally:
        shutil.rmtree(profile, ignore_errors=True)
