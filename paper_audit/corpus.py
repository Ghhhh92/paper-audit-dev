"""公开论文语料下载：读取 CSV 清单，逐篇下载 PDF，记录 manifest.json。

用法：
    python -m paper_audit.corpus corpus/sources.csv --out corpus/pdfs [--max-mb 50]

只下载公开、可免费获取的论文；需要登录的网页、超过大小限制的文件不会保存。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Optional

import httpx

from . import config


def download_corpus(manifest: Path, out_dir: Path, http: Optional[httpx.Client] = None,
                    max_mb: float = 50) -> list[dict[str, Any]]:
    manifest, out_dir = Path(manifest), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = list(csv.DictReader(manifest.open(encoding="utf-8-sig")))

    previous: dict[str, dict[str, Any]] = {}
    manifest_path = out_dir / "manifest.json"
    if manifest_path.exists():
        try:
            previous = {str(item["id"]): item for item in json.loads(manifest_path.read_text(encoding="utf-8"))}
        except (ValueError, KeyError, TypeError):
            previous = {}

    owns_http = http is None
    client = http or httpx.Client(
        follow_redirects=True, timeout=60,
        headers={"User-Agent": "paper-audit-demo/0.1" + (f" (mailto:{config.CROSSREF_MAILTO})"
                                                          if config.CROSSREF_MAILTO else "")},
    )
    results: list[dict[str, Any]] = []
    try:
        for row in rows:
            item = _download_one(client, row, out_dir, previous, max_mb)
            results.append(item)
            previous[item["id"]] = item
    finally:
        if owns_http:
            client.close()

    manifest_path.write_text(json.dumps(list(previous.values()), ensure_ascii=False, indent=1), encoding="utf-8")
    return results


def _download_one(client: httpx.Client, row: dict[str, str], out_dir: Path,
                  previous: dict[str, dict[str, Any]], max_mb: float) -> dict[str, Any]:
    item = {
        "id": (row.get("id") or "").strip(),
        "url": (row.get("url") or "").strip(),
        "lang": (row.get("lang") or "").strip(),
        "venue": (row.get("venue") or "").strip(),
        "note": (row.get("note") or "").strip(),
        "status": "",
        "sha256": "",
        "bytes": 0,
    }
    target = out_dir / f"{item['id']}.pdf"
    old = previous.get(item["id"])
    if old and target.exists():
        return {**old, "status": "skipped"}

    try:
        time.sleep(1)
        resp = client.get(item["url"])
        if resp.status_code >= 400:
            item["status"] = f"error: HTTP {resp.status_code}"
            return item
        content = resp.content
        if len(content) > max_mb * 1024 * 1024:
            item["status"] = "too_large"
            return item
        if not content.startswith(b"%PDF"):
            item["status"] = "not_pdf"
            return item
        target.write_bytes(content)
        item.update({"status": "ok", "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)})
    except Exception as exc:
        item["status"] = f"error: {type(exc).__name__}: {exc}"
    return item


def main() -> None:
    parser = argparse.ArgumentParser(description="下载公开论文 PDF")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-mb", type=float, default=50)
    args = parser.parse_args()

    rows = download_corpus(args.manifest, args.out, max_mb=args.max_mb)
    for row in rows:
        print(f"{row['id']}: {row['status']}")
    ok = sum(1 for row in rows if row["status"] == "ok")
    print(f"\n完成：{len(rows)} 条，成功 {ok} 条，输出目录 {args.out}")


if __name__ == "__main__":
    main()
