"""批量评测：一次处理几十上百篇论文，输出 summary.csv、findings.csv、anomalies.md。

用法：
    python -m paper_audit.evaluate 论文文件夹 --out 报告目录 [--online] [--workers 4]

默认离线：不访问 Crossref、doi.org 或 AI 图像接口，只做解析和本地规则核查。

语料目录里常有同一篇论文的历史副本（round5/、round6/ 等子目录），
内容完全相同却会让统计口径翻倍。按文件内容 sha256 去重，默认只保留首次出现的那份。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from .cache import parse_cached
from .checks import Services
from .review import default_services, parse_document, run_checks

SUMMARY_FIELDS = [
    "file", "pages", "seconds", "sentences", "abstract_sentences", "headings", "references",
    "citations", "max_citation_label", "figures", "tables", "equations",
    "confirmed", "suspected", "to_verify", "advisory", "not_assessable", "enhancements",
    "error", "anomalies",
]


def dedupe_by_content(paths: list[Path]) -> tuple[list[Path], list[Path]]:
    """按文件内容 sha256 去重，返回 (保留的路径, 被跳过的重复路径)。

    语料目录里同一篇论文常有多份历史副本（不同子目录、不同文件名），
    内容却完全相同；不去重会让篇数和各项计数翻倍。
    保留排序后首次出现的那份，其余跳过。内容相同即视为同一篇论文。
    """
    kept: list[Path] = []
    skipped: list[Path] = []
    seen: dict[str, Path] = {}
    for path in sorted((Path(p) for p in paths), key=lambda p: str(p)):
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            # 读不出来的文件不参与去重，交给评测阶段记录错误
            kept.append(path)
            continue
        if digest in seen:
            skipped.append(path)
        else:
            seen[digest] = path
            kept.append(path)
    return kept, skipped


def evaluate_paths(paths: list[Path], online: bool = False, workers: int = 1,
                   cache_dir: Path | None = None, slow: float = 30.0) -> list[dict[str, Any]]:
    """每个文件一行，按文件名排序；一个文件失败不影响其他文件。"""
    ordered = sorted((Path(p) for p in paths), key=lambda p: p.name)
    workers = max(1, min(int(workers or 1), 8))
    cache_text = str(cache_dir) if cache_dir else None
    if workers == 1:
        rows = [_evaluate_one(str(path), online, cache_text, slow) for path in ordered]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            rows = list(pool.map(_evaluate_one, [str(p) for p in ordered],
                                 [online] * len(ordered), [cache_text] * len(ordered),
                                 [slow] * len(ordered)))
    return rows


def _evaluate_one(path_text: str, online: bool, cache_dir_text: str | None = None,
                  slow: float = 30.0) -> dict[str, Any]:
    path = Path(path_text)
    started = time.perf_counter()
    row = _empty_row(path.name)
    services = default_services(path) if online else Services(pdf_path=path)
    try:
        if cache_dir_text:
            doc = parse_cached(path, Path(cache_dir_text))
            notes = {}
        else:
            doc, notes = parse_document(path, http=services.http)
        try:
            runs, findings = run_checks(doc, services)
        finally:
            if services.http is not None:
                services.http.close()

        # parse_quality 是嵌套统计，不塞进单行 CSV；完整内容仍在 result.json / environment 中
        row["enhancements"] = "；".join(f"{key}: {value}" for key, value in notes.items() if key != "parse_quality")
        row.update({
            "pages": doc.page_count,
            "sentences": len(doc.sentences),
            "abstract_sentences": sum(1 for s in doc.sentences if s.kind == "abstract"),
            "headings": len(doc.lines("heading")),
            "references": len(doc.references),
            "citations": len(doc.citations),
            "max_citation_label": _max_citation(doc),
            "figures": len(doc.figures),
            "tables": len(doc.tables),
            "equations": len(doc.equations),
        })
        for finding in findings:
            status = finding.status.value
            if status in row:
                row[status] += 1
            row["findings"].append({
                "check_id": finding.check_id,
                "status": status,
                "reason_code": finding.reason_code,
                "title": finding.title,
                "page": finding.location.page if finding.location else None,
            })
        row["seconds"] = round(time.perf_counter() - started, 3)
        row["anomalies"] = _anomalies(row, findings, doc, slow=slow)
    except Exception as exc:  # 一个文件出错不影响其他文件
        row["error"] = f"{type(exc).__name__}: {exc}"
        row["anomalies"] = ["处理失败"]
        row["seconds"] = round(time.perf_counter() - started, 3)
    return row


def _empty_row(filename: str) -> dict[str, Any]:
    row: dict[str, Any] = {key: 0 for key in SUMMARY_FIELDS
                           if key not in {"file", "seconds", "error", "anomalies", "enhancements"}}
    row.update({"file": filename, "seconds": 0.0, "enhancements": "", "error": "", "anomalies": [],
                "findings": []})
    return row


def _max_citation(doc) -> int:
    numbers = [int(label) for c in doc.citations for label in c.labels if label.isdigit()]
    return max(numbers, default=0)


def _anomalies(row: dict[str, Any], findings, doc, slow: float = 30.0) -> list[str]:
    out = []
    # 补充材料表（S1 Table 等）在正文 PDF 里往往只有标题、没有表格本体，不算解析异常
    empty_tables = [table.label for table in doc.tables
                    if not table.rows and not str(table.label).upper().startswith("S")]
    if empty_tables:
        out.append("、".join(f"表 {label}" for label in empty_tables) + " 未解析出内容")
    seconds = float(row.get("seconds", 0.0))
    if seconds > slow:
        out.append(f"处理耗时 {round(seconds)} 秒（超过 {slow:g} 秒）")
    if row["references"] == 0:
        out.append("未识别到参考文献")
    if row["sentences"] == 0:
        out.append("未识别到正文句子")
    if row["headings"] == 0:
        out.append("未识别到章节标题")
    if row["references"] > 0 and row["max_citation_label"] > row["references"]:
        out.append("引用编号超出参考文献数量")
    missing = sum(1 for f in findings if f.reason_code in {
        "figure_number_missing", "table_number_missing", "equation_number_missing"
    })
    if missing >= 3:
        out.append("大量编号不存在（可能是解析问题）")
    if any(_suspicious_sentence(s.text) for s in doc.sentences):
        out.append("存在超长句子（可能混入了表格或页眉）")
    return out


def _suspicious_sentence(text: str) -> bool:
    """像是混进了表格、图内文字或页眉的“句子”：中文超过 300 字、英文超过 700 字符（正常英文长句可达 400–500），
    或者一半以上是数字。"""
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    limit = 300 if cjk > 0.3 * len(text) else 700
    digits = sum(ch.isdigit() for ch in text)
    return len(text) > limit or (len(text) > 120 and digits > 0.4 * len(text))


def write_report(rows: list[dict[str, Any]], out_dir: Path) -> None:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    with (out_dir / "summary.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=SUMMARY_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({**{k: row.get(k, "") for k in SUMMARY_FIELDS},
                             "anomalies": "；".join(row.get("anomalies", []))})

    with (out_dir / "findings.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["file", "check_id", "status", "reason_code", "title", "page"])
        writer.writeheader()
        for row in rows:
            for finding in row.get("findings", []):
                writer.writerow({"file": row["file"], **finding})

    _write_anomalies(rows, out_dir / "anomalies.md")


def _write_anomalies(rows: list[dict[str, Any]], path: Path) -> None:
    lines = ["# 批量评测异常清单", ""]
    for row in rows:
        if row.get("anomalies"):
            lines.append(f"## {row['file']}")
            lines += [f"- {item}" for item in row["anomalies"]]
            lines.append("")
    lines += ["## 原因代码统计", ""]
    counts: dict[str, int] = {}
    for row in rows:
        for finding in row.get("findings", []):
            code = finding["reason_code"]
            counts[code] = counts.get(code, 0) + 1
    lines += [f"- `{code}`：{count}" for code, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


def main() -> None:
    parser = argparse.ArgumentParser(description="批量评测论文")
    parser.add_argument("folder", type=Path, help="论文文件夹（递归查找 PDF），也可以是一个 PDF 文件")
    parser.add_argument("--out", type=Path, required=True, help="报告输出目录")
    parser.add_argument("--online", action="store_true", help="访问 Crossref 和图像接口（默认离线）")
    parser.add_argument("--workers", type=int, default=1, help="并行进程数，默认 1")
    parser.add_argument("--cache", type=Path, help="解析结果缓存目录（默认不缓存）")
    parser.add_argument("--slow", type=float, default=30.0, help="超过这个秒数提示处理耗时过长，默认 30")
    parser.add_argument("--keep-duplicates", action="store_true",
                        help="不去重：同一篇论文的历史副本也各算一篇（默认按内容 sha256 去重）")
    args = parser.parse_args()

    if args.folder.is_dir():
        paths = sorted(args.folder.rglob("*.pdf"))
    else:
        paths = [args.folder]
    if not paths:
        parser.error("没有找到 PDF 文件")

    if not args.keep_duplicates:
        paths, skipped = dedupe_by_content(paths)
        if skipped:
            print(f"按内容去重：跳过 {len(skipped)} 个重复文件"
                  f"（例如 {skipped[0].name} 与另一份内容相同）")

    started = time.perf_counter()
    if args.workers <= 1:
        rows: list[dict[str, Any]] = []
        for i, path in enumerate(paths, 1):
            print(f"[{i}/{len(paths)}] {path.name} ...", end="", flush=True)
            row = _evaluate_one(str(path), args.online, str(args.cache) if args.cache else None,
                                slow=args.slow)
            rows.append(row)
            print(f" {row['seconds']:.2f}s" + (f"  错误：{row['error']}" if row["error"] else ""))
    else:
        print(f"并行处理 {len(paths)} 篇（workers={args.workers}）...")
        rows = evaluate_paths(paths, online=args.online, workers=args.workers, cache_dir=args.cache,
                              slow=args.slow)
        for i, row in enumerate(rows, 1):
            print(f"[{i}/{len(rows)}] {row['file']} {row['seconds']:.2f}s"
                  + (f"  错误：{row['error']}" if row["error"] else ""))
    write_report(rows, args.out)
    print(f"\n完成：{len(rows)} 篇，用时 {time.perf_counter() - started:.1f}s")
    print(f"报告：{args.out / 'summary.csv'}、{args.out / 'findings.csv'}、{args.out / 'anomalies.md'}")


if __name__ == "__main__":
    main()
