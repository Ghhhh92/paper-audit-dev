"""解析结果缓存：文件内容 sha256 + PARSER_VERSION 作键。

解析器改动后由解析器负责人增加 PARSER_VERSION，旧缓存自然失效。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from . import config
from .models import PaperDoc
from .parser import PARSER_VERSION, parse_pdf


def parse_cached(path: Path, cache_dir: Path) -> PaperDoc:
    path, cache_dir = Path(path), Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    cache_file = cache_dir / f"{digest}-{PARSER_VERSION}.json"
    if cache_file.exists():
        doc = PaperDoc.model_validate_json(cache_file.read_text(encoding="utf-8"))
        doc.filename = path.name
        return doc
    doc = parse_pdf(path, ocr=config.OCR_ENABLED, tessdata=config.OCR_TESSDATA)
    cache_file.write_text(doc.model_dump_json(), encoding="utf-8")
    return doc
