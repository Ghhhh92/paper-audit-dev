"""配置。部署相关的从环境变量读取（也可以写在项目根目录的 .env 文件里）；判定规则相关的写在 CHECK_CONFIG。

环境变量：
    PA_DATA_DIR         上传文件和审查结果的存放目录，默认 ./data
    PA_OFFLINE          设为 1 时不访问外部文献数据库
    PA_CROSSREF_MAILTO  联系邮箱，填写后 Crossref 限流更宽松
    PA_EXTRA_SOURCES    Crossref 之外的文献来源，逗号分隔（openalex、semantic_scholar、arxiv、dblp、douban、web_search、web_cn、bocha、google_books、open_library），默认不启用
    PA_OPENALEX_API_KEY        OpenAlex 的 API key（2026 年 2 月起建议配置；未配置时共享免费日额度）
    PA_SEMANTIC_SCHOLAR_API_KEY Semantic Scholar 的 API key（可选，提高限速）
    PA_SERPAPI_KEY      SerpAPI key（可选）：用 Google Scholar 检索中文文献；不配置时只给人工核验链接
    PA_BOCHA_API_KEY    博查 Web Search API key（可选）：通用网页搜索，用于中文期刊/图书等 Crossref 覆盖不到的文献
    PA_GOOGLE_BOOKS_API_KEY Google Books API key（可选，提高配额；不配置也可低配额检索）
    PA_FORENSICS_URL    AI 图像识别接口地址
    PA_FORENSICS_TOKEN  AI 图像识别接口令牌
    PA_GROBID_URL       GROBID 服务地址（可选，用于增强参考文献字段）
    PA_MINERU_CMD       MinerU 命令（可选，用于补全没有单元格的表格）
    PA_LLM_BASE_URL     OpenAI 兼容接口地址（可选）
    PA_LLM_API_KEY      大模型 API key
    PA_LLM_MODEL        模型名，配置后启用大模型兜底
    PA_LLM_REVIEW       设为 1 开启在线复核：确认问题可能误报时降为疑似，疑似问题只加备注
    PA_LLM_REVIEW_MAX   单篇论文最多复核多少条确认/疑似问题，默认 40
    PA_LLM_REVIEW_BATCH 每次请求包含多少条发现项，默认 5
    PA_CONFIG_DIR       YAML 配置目录，默认 ./config
    PA_OCR              设为 0 关闭扫描页 OCR；默认开启
    PA_TESSDATA         Tesseract 语言包目录（需包含 chi_sim.traineddata/eng.traineddata）
    PA_SOURCE_CACHE     设为 0 关闭外部文献接口的持久缓存；默认开启
    PA_SOURCE_CACHE_DAYS 缓存有效期（天），默认 30
    PA_SOURCE_CACHE_PATH 缓存文件路径，默认 ./data/sources.sqlite
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


def _load_dotenv(path: Path = Path(".env")) -> None:
    """读取 .env（KEY=VALUE 每行一个），不覆盖已经设置的环境变量。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()

DATA_DIR = Path(os.environ.get("PA_DATA_DIR", "data"))
CONFIG_DIR = Path(os.environ.get("PA_CONFIG_DIR", "config"))
OFFLINE = os.environ.get("PA_OFFLINE", "0") == "1"
CROSSREF_MAILTO = os.environ.get("PA_CROSSREF_MAILTO", "")
EXTRA_SOURCES = {name.strip().lower() for name in os.environ.get("PA_EXTRA_SOURCES", "").split(",") if name.strip()}
OPENALEX_API_KEY = os.environ.get("PA_OPENALEX_API_KEY", "")
SEMANTIC_SCHOLAR_API_KEY = os.environ.get("PA_SEMANTIC_SCHOLAR_API_KEY", "")
SERPAPI_KEY = os.environ.get("PA_SERPAPI_KEY", "")
BOCHA_API_KEY = os.environ.get("PA_BOCHA_API_KEY", "")
GOOGLE_BOOKS_API_KEY = os.environ.get("PA_GOOGLE_BOOKS_API_KEY", "")
FORENSICS_URL = os.environ.get("PA_FORENSICS_URL", "")
FORENSICS_TOKEN = os.environ.get("PA_FORENSICS_TOKEN", "")
GROBID_URL = os.environ.get("PA_GROBID_URL", "")
MINERU_CMD = os.environ.get("PA_MINERU_CMD", "")
LLM_BASE_URL = os.environ.get("PA_LLM_BASE_URL", "")
LLM_API_KEY = os.environ.get("PA_LLM_API_KEY", "")
LLM_MODEL = os.environ.get("PA_LLM_MODEL", "")
LLM_MAX_CALLS = int(os.environ.get("PA_LLM_MAX_CALLS", "200"))
LLM_REVIEW_ENABLED = os.environ.get("PA_LLM_REVIEW", "0") == "1"
LLM_REVIEW_MAX = int(os.environ.get("PA_LLM_REVIEW_MAX", "40"))
LLM_REVIEW_BATCH = int(os.environ.get("PA_LLM_REVIEW_BATCH", "5"))
OCR_ENABLED = os.environ.get("PA_OCR", "1") == "1"


def _default_tessdata() -> str:
    """Windows 默认语言包目录（%LOCALAPPDATA%\\pa_tessdata）；不存在时返回空，交给 Tesseract 系统目录。"""
    local = os.environ.get("LOCALAPPDATA")
    path = Path(local) / "pa_tessdata" if local else None
    return str(path) if path and path.is_dir() else ""


OCR_TESSDATA = os.environ.get("PA_TESSDATA", "") or _default_tessdata()
SOURCE_CACHE = os.environ.get("PA_SOURCE_CACHE", "1") == "1"
SOURCE_CACHE_DAYS = float(os.environ.get("PA_SOURCE_CACHE_DAYS", "30"))
SOURCE_CACHE_PATH = Path(os.environ.get("PA_SOURCE_CACHE_PATH", str(DATA_DIR / "sources.sqlite")))


def load_yaml(name: str, config_dir: Path | None = None) -> dict[str, Any]:
    """读取 config/ 下的 YAML；文件不存在或内容为空时返回空字典。"""
    path = (config_dir or CONFIG_DIR) / name
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


# 各核查项的参数，覆盖核查项类里的 default_config。键是核查项 id。
# 优先写 config/checks.yaml，便于不改代码调整阈值。
CHECK_CONFIG: dict[str, dict] = dict((load_yaml("checks.yaml").get("checks") or {}))
