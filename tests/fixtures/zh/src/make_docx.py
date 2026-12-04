"""生成学位论文风格的中文 Word 文档并用 LibreOffice 转 PDF（章节编号、图2-1、上标引用、三线表）。"""
import subprocess
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Cm

def set_font(run, size=12, bold=False, sup=False):
    run.font.size = Pt(size); run.bold = bold; run.font.superscript = sup
    run.font.name = "Noto Serif CJK SC"
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "Noto Serif CJK SC")

def para(doc, parts, size=12, align=None, bold=False, indent=True):
    p = doc.add_paragraph()
    if indent: p.paragraph_format.first_line_indent = Cm(0.85)
    if align is not None: p.alignment = align
    for text in ([parts] if isinstance(parts, str) else parts):
        sup = isinstance(text, tuple)
        set_font(p.add_run(text[0] if sup else text), size, bold, sup)
    return p

def heading(doc, text, size):
    p = para(doc, text, size=size, bold=True, indent=False)
    p.paragraph_format.space_before = Pt(12); p.paragraph_format.space_after = Pt(6)

def three_line_table(doc, rows):
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    t.alignment = 1
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            c = t.cell(i, j); c.text = ""
            set_font(c.paragraphs[0].add_run(v), 10.5); c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    # 三线表：表格上下粗线 + 表头下细线，无竖线
    tbl = t._tbl; pr = tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge, sz in (("top", 12), ("bottom", 12), ("left", 0), ("right", 0), ("insideH", 0), ("insideV", 0)):
        el = OxmlElement(f"w:{edge}"); el.set(qn("w:val"), "single" if sz else "nil"); el.set(qn("w:sz"), str(sz)); borders.append(el)
    pr.append(borders)
    for c in t.rows[0].cells:
        tcPr = c._tc.get_or_add_tcPr(); b = OxmlElement("w:tcBorders"); el = OxmlElement("w:bottom")
        el.set(qn("w:val"), "single"); el.set(qn("w:sz"), "6"); b.append(el); tcPr.append(b)

def build(clean: bool, name: str):
    E = lambda wrong, right: right if clean else wrong
    doc = Document()
    for s in doc.sections: s.left_margin = s.right_margin = Cm(2.5)
    para(doc, "基于轻量注意力的细胞图像分类研究", size=18, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    heading(doc, "摘  要", 14)
    para(doc, "本文提出一种轻量注意力网络。实验表明，本文方法在CellBench数据集上的准确率为" + E("85.3", "84.3") + "%，在所有数据集上均取得最优结果。")
    heading(doc, "第1章 绪论", 16)
    heading(doc, "1.1 研究背景", 14)
    para(doc, ["自动显微图像分析已成为生物学研究的重要工具", ("[1-2]",), "。卷积网络", ("[3]",), "和注意力模型", ("[4]",),
               "被广泛使用，近期综述", (E("[5,7]", "[5,6]"),), "总结了尚存的挑战。本文的主要贡献发表2篇论文，研究对象代表4类细胞。"])
    heading(doc, "第2章 研究方法", 16)
    heading(doc, "2.1 数据集", 14)
    para(doc, "本研究共纳入受试者120例，其中男性45例（37.5%），女性30例（" + E("26.0", "25.0") + "%）。共采集图像200张，其中训练集120张，测试集" + E("70", "80") + "张。数据集示例如图2-1所示。")
    doc.add_picture("fig_micro.png", width=Cm(12)); doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    para(doc, "图2-1 显微图像示例：(a) 正常细胞；(b) 异常细胞", size=10.5, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    heading(doc, "2.2 模型结构", 14)
    para(doc, "注意力权重的计算方法见式(2-1)。与基线相比，准确率由82.1%提升至" + E("87.6%，相对提升了5.5%。", "84.3%，提升了2.2个百分点。"))
    para(doc, "a_i = exp(s_i) / Σ_j exp(s_j)\t\t(2-1)", indent=False, align=WD_ALIGN_PARAGRAPH.CENTER)
    heading(doc, "第3章 实验结果", 16)
    para(doc, "各方法的准确率见表3-1。本文方法在CellBench上的准确率为84.27%，在BloodCell上为91.2%。" + E("各类别准确率如图3-2所示。", "各划分的图像数量见表3-2。"))
    para(doc, "表3-1 各方法准确率（%）", size=10.5, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    three_line_table(doc, [["方法", "CellBench", "BloodCell"], ["ResNet", "80.4", "88.9"], ["ViT", "82.1", E("92.0", "90.5")], ["本文方法", "84.27", "91.2"]])
    para(doc, "表3-2 各划分图像数量", size=10.5, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    three_line_table(doc, [["划分", "正常", "异常"], ["训练", "70", "50"], ["测试", "40", E("30", "40")], ["合计", "110", E("85", "90")]])
    heading(doc, "第4章 总结与展望", 16)
    para(doc, "本文方法在CellBench上的准确率达到" + E("85.3", "84.3") + "%。")
    heading(doc, "参考文献", 16)
    refs = [
        "[1] HE K, ZHANG X, REN S, et al. Deep residual learning for image recognition[C]//Proceedings of the IEEE Conference on Computer Vision and Pattern Recognition. Las Vegas: IEEE, 2016: 770-778.",
        "[2] VASWANI A, SHAZEER N, PARMAR N, et al. Attention is all you need[C]//Advances in Neural Information Processing Systems. 2017: 5998-6008.",
        "[3] LECUN Y, BENGIO Y, HINTON G. Deep learning[J]. Nature, 2015, 521(7553): 436-444. DOI: 10.1038/nature14539.",
        "[4] DOSOVITSKIY A, BEYER L, KOLESNIKOV A, et al. An image is worth 16x16 words: transformers for image recognition at scale[C]//International Conference on Learning Representations. 2021.",
        E("[5] 张三, 李四. 显微图像分类方法综述[J]. 虚构学报, 2022, 12(3): 45-67. DOI: 10.9999/fake.2022.001.",
          "[5] RONNEBERGER O, FISCHER P, BROX T. U-Net: convolutional networks for biomedical image segmentation[C]//Medical Image Computing and Computer-Assisted Intervention. 2015: 234-241."),
        "[6] 周志华. 机器学习[M]. 北京: 清华大学出版社, 2016.",
    ]
    for r in refs:
        para(doc, r, size=10.5, indent=False)
    doc.save(f"{name}.docx")
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", f"{name}.docx"], capture_output=True, timeout=120)

if __name__ == "__main__":
    build(False, "zh_thesis_sample")
    build(True, "zh_thesis_clean")
