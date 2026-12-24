"""回归对比工具：改动解析规则前后各生成一次快照，比较两次结果。

用法：
    python -m paper_audit.regress snapshot corpus/pdfs --out corpus/snapshots/基线.json --cache corpus/cache
    python -m paper_audit.regress compare corpus/snapshots/基线.json corpus/snapshots/新.json --out corpus/diff.md

快照按文件名记录参考文献、图、表、引用数和发现项；处理失败的论文只记录错误，不影响其他论文。
离线运行，不访问 Crossref 或图像接口。
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

from . import config
from .cache import parse_cached
from .checks import Services
from .evaluate import dedupe_by_content
from .parser import parse_pdf
from .review import run_checks

# 汇总表里列出的结论类型（“无法评估”不进入快照，也不统计）
SUMMARY_STATUSES = ["confirmed", "suspected", "to_verify", "advisory"]


def snapshot(paths: list[Path], cache_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """每篇论文一项，键为文件名。单篇失败只记录 error。"""
    out: dict[str, dict[str, Any]] = {}
    for path in sorted((Path(p) for p in paths), key=lambda p: p.name):
        started = time.perf_counter()
        try:
            doc = (parse_cached(path, cache_dir) if cache_dir
                   else parse_pdf(path, ocr=config.OCR_ENABLED, tessdata=config.OCR_TESSDATA))
            _, findings = run_checks(doc, Services(pdf_path=path))
            out[path.name] = {
                "seconds": round(time.perf_counter() - started, 3),
                "references": [ref.label for ref in doc.references],
                "figures": [fig.label for fig in doc.figures],
                "tables": [[table.label, len(table.rows)] for table in doc.tables],
                "citations": len(doc.citations),
                "findings": sorted(_finding_key(f) for f in findings if f.status.value != "not_assessable"),
            }
        except Exception as exc:  # 一个文件失败不影响其他文件
            out[path.name] = {"error": f"{type(exc).__name__}: {exc}"}
    return out


def _finding_key(finding) -> str:
    """发现项的稳定文本形式：状态|原因代码|标题。"""
    return f"{finding.status.value}|{finding.reason_code}|{finding.title}"


def compare(old: dict[str, dict[str, Any]], new: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """只列有变化的论文，按文件名排序。耗时变化不算变化。"""
    diffs: list[dict[str, Any]] = []
    for name in sorted(set(old) | set(new)):
        if name not in old:
            diffs.append({"file": name, "only_in": "new"})
            continue
        if name not in new:
            diffs.append({"file": name, "only_in": "old"})
            continue
        diff = _compare_one(name, old[name], new[name])
        if diff:
            diffs.append(diff)
    return diffs


def _compare_one(name: str, before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any] | None:
    changes: dict[str, list[Any]] = {}
    # 参考文献只比条数：编号本身变化（例如多解析出一条）已经体现在条数里
    if len(before.get("references", [])) != len(after.get("references", [])):
        changes["references"] = [len(before.get("references", [])), len(after.get("references", []))]
    for field in ("figures", "tables", "citations"):
        if before.get(field) != after.get(field):
            changes[field] = [before.get(field), after.get(field)]

    old_findings = set(before.get("findings", []))
    new_findings = set(after.get("findings", []))
    added = sorted(new_findings - old_findings)
    removed = sorted(old_findings - new_findings)
    if not (changes or added or removed):
        return None
    return {"file": name, "added": added, "removed": removed, "changes": changes}


def write_diff(old: dict[str, dict[str, Any]], new: dict[str, dict[str, Any]], path: Path) -> None:
    """写出 Markdown 对比报告：汇总表 + 每篇有变化的论文。"""
    lines = ["# 解析结果对比", "", "| 结论类型 | 之前 | 之后 |", "|---|---|---|"]
    for status in SUMMARY_STATUSES:
        lines.append(f"| {status} | {_count_status(old, status)} | {_count_status(new, status)} |")
    lines.append(f"| 总耗时（秒） | {_total_seconds(old):.1f} | {_total_seconds(new):.1f} |")
    lines.append("")

    field_names = {
        "references": "参考文献条数",
        "figures": "图编号",
        "tables": "表（编号、行数）",
        "citations": "引用处数",
    }
    for diff in compare(old, new):
        lines.append(f"## {diff['file']}")
        if diff.get("only_in") == "old":
            lines.append("- 只出现在旧快照中（本次未处理该论文）")
        elif diff.get("only_in") == "new":
            lines.append("+ 只出现在新快照中（新增论文）")
        else:
            lines += [f"+ {item}" for item in diff["added"]]
            lines += [f"- {item}" for item in diff["removed"]]
            for field, (before, after) in diff["changes"].items():
                lines.append(f"- {field_names.get(field, field)}：{before} → {after}")
        lines.append("")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def _count_status(snap: dict[str, dict[str, Any]], status: str) -> int:
    return sum(1 for entry in snap.values() for key in entry.get("findings", [])
               if key.split("|", 1)[0] == status)


def _total_seconds(snap: dict[str, dict[str, Any]]) -> float:
    return sum(float(entry.get("seconds", 0.0)) for entry in snap.values())


def _expand(inputs: list[Path]) -> list[Path]:
    """输入可以是文件夹（递归查找 PDF）或单个文件。

    同一篇论文的历史副本（不同子目录、内容完全相同）按内容 sha256 去重，
    否则快照以文件名为键，重名文件会互相覆盖、或者同一篇被统计两次。
    """
    files: list[Path] = []
    for item in inputs:
        item = Path(item)
        files.extend(sorted(item.rglob("*.pdf")) if item.is_dir() else [item])
    kept, _ = dedupe_by_content(files)
    return kept


def main() -> None:
    parser = argparse.ArgumentParser(description="解析与核查结果的回归快照")
    sub = parser.add_subparsers(dest="command", required=True)

    p_snapshot = sub.add_parser("snapshot", help="对一批论文生成结果快照")
    p_snapshot.add_argument("paths", nargs="+", type=Path, help="论文文件或文件夹（文件夹递归查找 PDF）")
    p_snapshot.add_argument("--out", type=Path, required=True, help="快照 JSON 输出路径")
    p_snapshot.add_argument("--cache", type=Path, help="解析缓存目录（可选，反复生成快照时省时间）")

    p_compare = sub.add_parser("compare", help="比较两次快照，输出 Markdown 报告")
    p_compare.add_argument("old", type=Path, help="旧快照 JSON")
    p_compare.add_argument("new", type=Path, help="新快照 JSON")
    p_compare.add_argument("--out", type=Path, required=True, help="对比报告输出路径")

    args = parser.parse_args()
    if args.command == "snapshot":
        paths = _expand(args.paths)
        if not paths:
            parser.error("没有找到 PDF 文件")
        snap = snapshot(paths, args.cache)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
        failed = sum(1 for entry in snap.values() if "error" in entry)
        print(f"完成：{len(snap)} 篇，失败 {failed} 篇，快照：{args.out}")
    else:
        old = json.loads(args.old.read_text(encoding="utf-8"))
        new = json.loads(args.new.read_text(encoding="utf-8"))
        write_diff(old, new, args.out)
        print(f"有变化的论文：{len(compare(old, new))} 篇，报告：{args.out}")


if __name__ == "__main__":
    main()
