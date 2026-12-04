"""命令行：python -m paper_audit.cli 论文.pdf|论文.docx [--offline] [--json 结果.json] [--checks numbering,numeric_accuracy]"""

from __future__ import annotations

import argparse
import os
import tempfile
from pathlib import Path

from .models import STATUS_LABELS


def main() -> None:
    parser = argparse.ArgumentParser(description="审查一篇论文")
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--offline", action="store_true", help="不访问外部文献数据库")
    parser.add_argument("--json", type=Path, help="把结果保存为 JSON")
    parser.add_argument("--checks", help="只运行指定核查项，逗号分隔")
    args = parser.parse_args()
    if args.offline:
        os.environ["PA_OFFLINE"] = "1"

    suffix = args.pdf.suffix.lower()
    if suffix not in {".pdf", ".docx", ".doc"}:
        parser.error("目前只支持 PDF 和 Word（.docx/.doc）文件")

    from .review import review_pdf   # 设置好环境变量后再导入，config 才能读到

    temp_dir = None
    pdf_path = args.pdf
    if suffix in {".docx", ".doc"}:
        from . import convert
        temp_dir = tempfile.TemporaryDirectory()
        try:
            pdf_path = convert.to_pdf(args.pdf, Path(temp_dir.name))
        except convert.ConversionError as exc:
            temp_dir.cleanup()
            parser.error(str(exc))

    result, doc = review_pdf(pdf_path, filename=args.pdf.name,
                             check_ids=args.checks.split(",") if args.checks else None)
    print(f"{doc.filename}：{doc.page_count} 页，{len(doc.sentences)} 句，{len(doc.references)} 条参考文献\n")
    for run in result.checks:
        mark = {"done": "✓", "failed": "✗", "not_implemented": "·"}[run.status]
        print(f"{mark} {run.name}：{run.error or run.summary}")
    print()
    for f in result.findings:
        page = f"第 {f.location.page} 页" if f.location else ""
        print(f"[{STATUS_LABELS[f.status]}] {f.title}  {page}")
        if f.computation:
            print(f"    {f.computation}")
    if args.json:
        args.json.write_text(result.model_dump_json(indent=1), encoding="utf-8")
        print(f"\n结果已保存到 {args.json}")
    if temp_dir is not None:
        temp_dir.cleanup()


if __name__ == "__main__":
    main()
