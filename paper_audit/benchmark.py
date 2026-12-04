"""人工标注与准确率统计。

用法：
    python -m paper_audit.benchmark template 报告/findings.csv --out corpus/labels
    python -m paper_audit.benchmark score corpus/labels --out corpus/benchmark.md
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any


def make_label_templates(findings_csv: Path, out_dir: Path) -> None:
    findings_csv, out_dir = Path(findings_csv), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    grouped: dict[str, list[dict[str, str]]] = {}
    with findings_csv.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("status") == "not_assessable":
                continue
            grouped.setdefault(row.get("file", ""), []).append(row)

    for filename, rows in grouped.items():
        if not filename or not rows:
            continue
        target = out_dir / f"{Path(filename).stem}.labels.json"
        if target.exists():          # 人可能已经标了一半，不覆盖
            continue
        data = {
            "file": filename,
            "findings": [
                {
                    "check_id": row.get("check_id", ""),
                    "status": row.get("status", ""),
                    "reason_code": row.get("reason_code", ""),
                    "title": row.get("title", ""),
                    "page": row.get("page", ""),
                    "verdict": "",
                    "note": "",
                }
                for row in rows
            ],
            "missed": [],
        }
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def score(labels_dir: Path) -> dict[str, Any]:
    totals = {"true": 0, "false": 0, "unlabeled": 0, "missed": 0}
    by_reason: dict[str, dict[str, int]] = {}
    for path in sorted(Path(labels_dir).glob("*.labels.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for item in data.get("findings", []):
            reason = item.get("reason_code", "")
            bucket = by_reason.setdefault(reason, {"true": 0, "false": 0, "unlabeled": 0, "missed": 0})
            verdict = item.get("verdict", "")
            key = verdict if verdict in ("true", "false") else "unlabeled"
            totals[key] += 1
            bucket[key] += 1
        for missed in data.get("missed", []):
            reason = missed.get("reason_code", "")
            bucket = by_reason.setdefault(reason, {"true": 0, "false": 0, "unlabeled": 0, "missed": 0})
            totals["missed"] += 1
            bucket["missed"] += 1

    return {
        "overall": _with_rates(totals),
        "by_reason": {reason: _with_rates(counts) for reason, counts in sorted(by_reason.items())},
    }


def _with_rates(counts: dict[str, int]) -> dict[str, Any]:
    true, false, missed = counts["true"], counts["false"], counts["missed"]
    return {
        **counts,
        "precision": true / (true + false) if true + false else None,
        "recall": true / (true + missed) if true + missed else None,
    }


def write_benchmark(result: dict[str, Any], path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# 人工标注准确率",
        "",
        "| 原因代码 | 属实 | 误报 | 未标注 | 漏报 | 准确率 | 召回率 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for reason, stats in result.get("by_reason", {}).items():
        lines.append(_table_row(reason, stats))
    lines.append(_table_row("**总计**", result["overall"]))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _table_row(name: str, stats: dict[str, Any]) -> str:
    return (f"| {name} | {stats['true']} | {stats['false']} | {stats['unlabeled']} | {stats['missed']} | "
            f"{_percent(stats['precision'])} | {_percent(stats['recall'])} |")


def _percent(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.1f}%"


def main() -> None:
    parser = argparse.ArgumentParser(description="人工标注与准确率统计")
    sub = parser.add_subparsers(dest="command", required=True)

    template = sub.add_parser("template", help="从 findings.csv 生成标注模板")
    template.add_argument("findings_csv", type=Path)
    template.add_argument("--out", type=Path, required=True)

    score_parser = sub.add_parser("score", help="汇总标注文件，输出 Markdown")
    score_parser.add_argument("labels_dir", type=Path)
    score_parser.add_argument("--out", type=Path, required=True)

    args = parser.parse_args()
    if args.command == "template":
        make_label_templates(args.findings_csv, args.out)
        print(f"标注模板已写入 {args.out}")
    else:
        result = score(args.labels_dir)
        write_benchmark(result, args.out)
        print(f"准确率报告已写入 {args.out}")


if __name__ == "__main__":
    main()
