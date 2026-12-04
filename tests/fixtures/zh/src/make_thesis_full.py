"""生成结构完整的学位论文（封面、中英文摘要、带点线的目录和图表目录、每章不同的页眉、页脚页码、跨页段落），
内容没有错误，用于检查解析器不会因为论文结构产生误报。用 LibreOffice 转 PDF。"""
import subprocess
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm

from make_docx import set_font, para, heading, three_line_table

TITLE = "基于轻量注意力的细胞图像分类研究"
FILLER = ("显微图像中细胞形态差异细微，背景噪声和染色差异会影响分类结果，因此需要在保持模型轻量的同时提高特征表达能力。"
          "已有研究多采用加深网络或引入复杂注意力模块的方式，计算开销较大，难以部署在实验室常用的普通设备上。")


def toc_line(doc, text, page, level=0):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Cm(0.8 * level)
    p.paragraph_format.tab_stops.add_tab_stop(Cm(15.5), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
    set_font(p.add_run(f"{text}\t{page}"), 12)


def set_header_footer(section, header_text):
    section.header.is_linked_to_previous = False
    section.footer.is_linked_to_previous = False
    hp = section.header.paragraphs[0]
    hp.text = ""
    set_font(hp.add_run(header_text), 9)
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fp = section.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = fp.add_run()
    set_font(run, 9)
    for kind, text in (("begin", None), (None, "PAGE"), ("end", None)):
        if kind:
            el = OxmlElement("w:fldChar"); el.set(qn("w:fldCharType"), kind); run._r.append(el)
        else:
            el = OxmlElement("w:instrText"); el.set(qn("xml:space"), "preserve"); el.text = text; run._r.append(el)


def new_chapter(doc, header_text):
    section = doc.add_section(WD_SECTION.NEW_PAGE)
    set_header_footer(section, header_text)


def build(name="zh_thesis_full"):
    doc = Document()
    for s in doc.sections:
        s.left_margin = s.right_margin = Cm(2.5)
    # 封面
    for text, size in (("某某大学", 22), ("本科毕业论文", 26)):
        para(doc, text, size=size, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    para(doc, TITLE, size=18, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    for text in ("学生姓名：张明", "学    号：2022000001", "指导教师：李华 教授", "2026年5月"):
        para(doc, text, size=14, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    # 摘要
    new_chapter(doc, TITLE)
    heading(doc, "摘  要", 16)
    para(doc, "本文提出一种轻量注意力网络。实验表明，本文方法在CellBench数据集上的准确率为84.3%，"
              "在BloodCell数据集上为91.2%，参数量仅为对比方法的三分之一。")
    para(doc, "关键词：细胞图像；注意力机制；轻量网络", indent=False)
    new_chapter(doc, TITLE)
    heading(doc, "ABSTRACT", 16)
    para(doc, "We propose a lightweight attention network for cell image classification. "
              "Our method reaches an accuracy of 84.3% on CellBench and 91.2% on BloodCell.")
    para(doc, "Key words: cell image; attention; lightweight network", indent=False)
    # 目录、图表目录
    new_chapter(doc, TITLE)
    heading(doc, "目  录", 16)
    for text, page, level in (("摘  要", "I", 0), ("ABSTRACT", "II", 0), ("第1章 绪论", "1", 0), ("1.1 研究背景", "1", 1),
                              ("第2章 研究方法", "3", 0), ("2.1 数据集", "3", 1), ("2.2 模型结构", "4", 1),
                              ("第3章 实验结果", "5", 0), ("第4章 总结与展望", "7", 0), ("参考文献", "8", 0), ("致  谢", "9", 0)):
        toc_line(doc, text, page, level)
    heading(doc, "图表目录", 16)
    for text, page in (("图2-1 显微图像示例", "3"), ("表3-1 各方法准确率（%）", "5"), ("表3-2 各划分图像数量", "6")):
        toc_line(doc, text, page)
    # 正文
    new_chapter(doc, "第1章 绪论")
    heading(doc, "第1章 绪论", 16)
    heading(doc, "1.1 研究背景", 14)
    para(doc, ["自动显微图像分析已成为生物学研究的重要工具", ("[1-2]",), "。卷积网络", ("[3]",), "和注意力模型", ("[4]",),
               "被广泛使用，近期综述", ("[5]",), "总结了尚存的挑战。"])
    for _ in range(9):
        para(doc, FILLER * 2)
    para(doc, FILLER + "本文在三个方面开展工作：设计轻量注意力模块，在两个公开数据集上验证，并分析各类别的分类效果。" + FILLER * 3)
    new_chapter(doc, "第2章 研究方法")
    heading(doc, "第2章 研究方法", 16)
    heading(doc, "2.1 数据集", 14)
    para(doc, "本研究共纳入受试者120例，其中男性45例（37.5%），女性75例（62.5%）。共采集图像200张，其中训练集120张，"
              "测试集80张。数据集示例如图2-1所示。")
    doc.add_picture("fig_micro.png", width=Cm(12)); doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    para(doc, "图2-1 显微图像示例：(a) 正常细胞；(b) 异常细胞", size=10.5, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    heading(doc, "2.2 模型结构", 14)
    for _ in range(6):
        para(doc, FILLER * 2)
    para(doc, "注意力权重的计算方法见式(2-1)。" + FILLER * 3 + "与基线相比，本文方法在CellBench上的准确率由82.1%提升至84.3%，"
              "提升了2.2个百分点。" + FILLER)
    para(doc, "a_i = exp(s_i) / Σ_j exp(s_j)\t\t(2-1)", indent=False, align=WD_ALIGN_PARAGRAPH.CENTER)
    new_chapter(doc, "第3章 实验结果")
    heading(doc, "第3章 实验结果", 16)
    para(doc, "各方法的准确率见表3-1，各划分的图像数量见表3-2。本文方法在CellBench上的准确率为84.27%，在BloodCell上为91.2%。")
    para(doc, "表3-1 各方法准确率（%）", size=10.5, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    three_line_table(doc, [["方法", "CellBench", "BloodCell"], ["ResNet", "80.4", "88.9"], ["ViT", "82.1", "90.5"], ["本文方法", "84.27", "91.2"]])
    for _ in range(7):
        para(doc, FILLER * 2)
    para(doc, "表3-2 各划分图像数量", size=10.5, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    three_line_table(doc, [["划分", "正常", "异常"], ["训练", "70", "50"], ["测试", "40", "40"], ["合计", "110", "90"]])
    new_chapter(doc, "第4章 总结与展望")
    heading(doc, "第4章 总结与展望", 16)
    para(doc, "本文方法在CellBench上的准确率达到84.3%，在所有数据集上均取得最优结果。")
    new_chapter(doc, "参考文献")
    heading(doc, "参考文献", 16)
    refs = [
        "[1] HE K, ZHANG X, REN S, et al. Deep residual learning for image recognition[C]//Proceedings of the IEEE Conference on Computer Vision and Pattern Recognition. Las Vegas: IEEE, 2016: 770-778.",
        "[2] VASWANI A, SHAZEER N, PARMAR N, et al. Attention is all you need[C]//Advances in Neural Information Processing Systems. 2017: 5998-6008.",
        "[3] LECUN Y, BENGIO Y, HINTON G. Deep learning[J]. Nature, 2015, 521(7553): 436-444. DOI: 10.1038/nature14539.",
        "[4] DOSOVITSKIY A, BEYER L, KOLESNIKOV A, et al. An image is worth 16x16 words: transformers for image recognition at scale[C]//International Conference on Learning Representations. 2021.",
        "[5] RONNEBERGER O, FISCHER P, BROX T. U-Net: convolutional networks for biomedical image segmentation[C]//Medical Image Computing and Computer-Assisted Intervention. 2015: 234-241.",
    ]
    for r in refs:
        para(doc, r, size=10.5, indent=False)
    new_chapter(doc, "致谢")
    heading(doc, "致  谢", 16)
    para(doc, "感谢指导教师在论文写作过程中给予的帮助。")
    doc.save(f"{name}.docx")
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", f"{name}.docx"], capture_output=True, timeout=180)


if __name__ == "__main__":
    build()
