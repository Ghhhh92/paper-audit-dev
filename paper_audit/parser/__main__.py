"""python -m paper_audit.parser 论文.pdf：打印解析结果，用于调试。"""

import sys

from .. import config
from .pipeline import parse_pdf


def main(path: str) -> None:
    doc = parse_pdf(path, ocr=config.OCR_ENABLED, tessdata=config.OCR_TESSDATA)
    print(f"题名：{doc.title}\n页数：{doc.page_count}\n")
    for ln in doc.lines():
        style = ("B" if ln.bold else " ") + f"{ln.size:>4.1f}"
        print(f"p{ln.page} b{ln.block:<3} {style} {ln.kind:<10} {ln.text[:90]}")
    print(f"\n句子 {len(doc.sentences)} 句：")
    for s in doc.sentences:
        print(f"  [{s.id}] ({s.kind}) {s.text[:110]}")
    print(f"\n参考文献 {len(doc.references)} 条：")
    for r in doc.references:
        print(f"  [{r.label}] {r.doc_type or '-'} 作者={r.authors[:3]} 题名={r.title!r} 出处={r.venue!r} "
              f"年={r.year} 卷期页={r.volume}/{r.issue}/{r.pages} doi={r.doi}")
    print(f"\n引用：{[c.raw for c in doc.citations]}")
    print(f"图：{[(f.label, f.subfigures) for f in doc.figures]}")
    print(f"表：{[(t.label, len(t.rows)) for t in doc.tables]}")
    print(f"公式：{[e.label for e in doc.equations]}")


if __name__ == "__main__":
    main(sys.argv[1])
