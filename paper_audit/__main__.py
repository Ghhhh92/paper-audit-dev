"""python -m paper_audit  启动网页版（默认 http://127.0.0.1:8000）。"""

import argparse

import uvicorn


def run() -> None:
    parser = argparse.ArgumentParser(description="启动论文审查网页版")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true", help="开发模式：修改代码后自动重启")
    args = parser.parse_args()
    uvicorn.run("paper_audit.api:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    run()
