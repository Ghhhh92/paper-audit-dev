"""解析准确性基准：按 gold 标注检查表头、数值和科学计数法。

与 regress.py 的区别：regress 比较“发现项增删”，这里直接检查解析结果本身，
避免“表头修好了但没有检查项依赖它”时看不出来。

用法：
    python -m paper_audit.parse_bench --pdf-dir corpus/pdfs --gold corpus/parse_gold \
        --out corpus/reports-parse
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from . import storage
from .models import Table, now_iso
from .parser import parse_pdf
from .parser.text import canonical_label, normalize_text

SCI_RE = re.compile(r"^(\d+(?:\.\d+)?)e([+-]?\d+)$", re.I)
SPACE_RE = re.compile(r"\s+")


def _norm(text: Any) -> str:
    return SPACE_RE.sub(" ", normalize_text(str(text or ""))).strip().lower()


def _sci_variants(value: str) -> list[str]:
    """2.3e19 同时接受 2.3×10^19、2.3 · 10^19 等写法。"""
    match = SCI_RE.match(value.strip())
    if not match:
        return [value]
    base, exp = match.group(1), match.group(2).lstrip("+")
    return [
        f"{base}e{exp}",
        f"{base}×10^{exp}",
        f"{base} · 10^{exp}",
        f"{base} × 10^{exp}",
        f"{base}x10^{exp}",
        f"{base}*10^{exp}",
    ]


def _cell_matches(cell: Any, expected: str) -> bool:
    cell_text = _norm(cell)
    return any(_norm(variant) in cell_text for variant in _sci_variants(_norm(expected)))


def evaluate_table(table: Table, spec: dict[str, Any]) -> list[str]:
    """返回失败项；空列表表示这张表通过。"""
    failures: list[str] = []
    caption = _norm(table.caption)
    if spec.get("caption_contains") and _norm(spec["caption_contains"]) not in caption:
        failures.append(f"表注不含 {spec['caption_contains']!r}")

    header_text = _norm(" ".join(" ".join(row) for row in table.rows[:2]))
    for header in spec.get("headers", []):
        if _norm(header) not in header_text:
            failures.append(f"表头缺少 {header!r}")

    cells = [cell for row in table.rows for cell in row]
    for value in spec.get("values", []):
        if not any(_cell_matches(cell, value) for cell in cells):
            failures.append(f"数值缺少 {value!r}")
    return failures


def run(pdf_dir: Path, gold_dir: Path, out_dir: Path) -> dict[str, Any]:
    pdf_dir, gold_dir, out_dir = Path(pdf_dir), Path(gold_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    by_file: dict[str, list[dict[str, Any]]] = {}
    for path in sorted(gold_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        filename = str(data.get("file") or "")
        if filename:
            by_file.setdefault(filename, []).extend(data.get("tables", []))

    papers: list[dict[str, Any]] = []
    for filename, specs in sorted(by_file.items()):
        pdf = pdf_dir / filename
        if not pdf.exists():
            papers.append({"file": filename, "status": "missing_pdf", "tables": []})
            continue
        doc = parse_pdf(pdf, filename)
        table_results = []
        for spec in specs:
            label = canonical_label(str(spec.get("label", "")))
            table = next((item for item in doc.tables if canonical_label(item.label) == label), None)
            failures = [f"未解析出表 {spec.get('label')}"] if table is None else evaluate_table(table, spec)
            table_results.append({"label": spec.get("label"), "ok": not failures, "failures": failures})
        papers.append({"file": filename, "status": "ok", "tables": table_results})

    tables = [table for paper in papers for table in paper["tables"]]
    summary = {
        "papers": len(papers),
        "tables": len(tables),
        "passed": sum(1 for table in tables if table["ok"]),
        "failed": sum(1 for table in tables if not table["ok"]),
        "missing_pdf": sum(1 for paper in papers if paper["status"] == "missing_pdf"),
    }
    report = {"generated_at": now_iso(), "summary": summary, "papers": papers}
    storage.write_json(out_dir / "parse_bench.json", report)
    (out_dir / "parse_bench.md").write_text(_markdown(report), encoding="utf-8")
    return report


def _markdown(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        "# 解析准确性基准",
        "",
        f"- 论文：{summary['papers']} 篇（缺 PDF {summary['missing_pdf']} 篇）",
        f"- 表格：{summary['tables']} 张，通过 {summary['passed']}，失败 {summary['failed']}",
        "",
        "| 论文 | 表 | 结果 | 失败项 |",
        "|---|---|---|---|",
    ]
    for paper in report["papers"]:
        if paper["status"] == "missing_pdf":
            lines.append(f"| {paper['file']} | - | 跳过（缺 PDF） | - |")
            continue
        for table in paper["tables"]:
            result = "通过" if table["ok"] else "失败"
            failures = "<br>".join(table["failures"]) or "-"
            lines.append(f"| {paper['file']} | {table['label']} | {result} | {failures} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="按 gold 标注评估解析准确性")
    parser.add_argument("--pdf-dir", type=Path, default=Path("corpus/pdfs"))
    parser.add_argument("--gold", type=Path, default=Path("corpus/parse_gold"))
    parser.add_argument("--out", type=Path, default=Path("corpus/reports-parse"))
    args = parser.parse_args()
    if not args.gold.exists():
        print(f"gold 目录不存在：{args.gold}")
        return 2
    report = run(args.pdf_dir, args.gold, args.out)
    summary = report["summary"]
    print(f"表格 {summary['tables']} 张：通过 {summary['passed']}，失败 {summary['failed']}；"
          f"报告：{args.out / 'parse_bench.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
