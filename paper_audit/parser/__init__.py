"""PDF 解析：把 PDF 变成 PaperDoc（见 models.py）。

模块分工（按处理顺序）：
    layout.py      读出视觉行（合并上标、被拆开的行），按阅读顺序排列，按几何关系分段落
    regions.py     标注区域：题名作者区、摘要、章节标题、正文、图表注、参考文献
    objects.py     图、表、公式对象；表格区域检测与表格内容；识别「只有表注、没有表体」的表
    table_structure.py  用页面字符和字号重建表格结构（跨列表头、上标、科学计数法）
    sentences.py   句子切分与文献引用 [n]
    references.py  参考文献条目解析（GB/T 7714、IEEE、APA），作者姓氏
    text.py        字符规范化、中文判断、句子切分等文字工具
    pipeline.py    把以上步骤串起来

调试：python -m paper_audit.parser 论文.pdf    打印每一行的区域、句子切分和参考文献解析结果
"""

from .pipeline import locate_text, parse_pdf

# 解析器版本：解析规则改动后加一。缓存的解析结果（任务 T17）按这个版本失效
PARSER_VERSION = "73"
from .references import author_surname, parse_reference
from .text import canonical_label, expand_citation, looks_like_prose

__all__ = ["PARSER_VERSION", "parse_pdf", "locate_text", "parse_reference", "author_surname", "canonical_label",
           "expand_citation", "looks_like_prose"]

