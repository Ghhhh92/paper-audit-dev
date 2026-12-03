"""配置。部署相关的从环境变量读取（也可以写在项目根目录的 .env 文件里）；判定规则相关的写在 CHECK_CONFIG。

环境变量：
    PA_DATA_DIR         上传文件和审查结果的存放目录，默认 ./data
    PA_OFFLINE          设为 1 时不访问外部文献数据库
    PA_CROSSREF_MAILTO  联系邮箱，填写后 Crossref 限流更宽松（任务 T5）
    PA_FORENSICS_URL    AI 图像识别接口地址（任务 T7）
    PA_FORENSICS_TOKEN  AI 图像识别接口令牌（任务 T7）
"""

from __future__ import annotations

import os
from pathlib import Path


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
OFFLINE = os.environ.get("PA_OFFLINE", "0") == "1"
CROSSREF_MAILTO = os.environ.get("PA_CROSSREF_MAILTO", "")
FORENSICS_URL = os.environ.get("PA_FORENSICS_URL", "")
FORENSICS_TOKEN = os.environ.get("PA_FORENSICS_TOKEN", "")

# 各核查项的参数，覆盖核查项类里的 default_config。键是核查项 id。
CHECK_CONFIG: dict[str, dict] = {
    # "ai_image": {"suspect_threshold": 0.7},
}
