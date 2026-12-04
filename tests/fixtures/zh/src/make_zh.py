"""生成中文测试论文（期刊格式，双栏，xelatex）：zh_sample（含预埋错误）与 zh_clean（改正后）。"""
import subprocess

def paper(clean: bool) -> str:
    E = lambda wrong, right: right if clean else wrong
    return r"""\documentclass[twocolumn,10pt]{article}
\usepackage[a4paper,margin=2cm]{geometry}
\usepackage{fontspec}
\setmainfont{Noto Serif CJK SC}
\XeTeXlinebreaklocale "zh"
\XeTeXlinebreakskip = 0pt plus 1pt
\usepackage{graphicx,booktabs,caption,titlesec,amsmath}
\DeclareCaptionLabelFormat{nospace}{#1#2}
\captionsetup{labelformat=nospace,labelsep=quad,font=small}
\renewcommand{\figurename}{图}
\renewcommand{\tablename}{表}
\titleformat{\section}{\large\bfseries}{\thesection}{1em}{}
\titleformat{\subsection}{\normalsize\bfseries}{\thesubsection}{1em}{}
\setcounter{section}{-1}
\pagestyle{plain}
\begin{document}
\twocolumn[{\centering
{\LARGE\bfseries 基于轻量注意力的细胞图像鲁棒分类方法\par}\vspace{1em}
{张明\quad 李华\par}\vspace{1em}
\begin{minipage}{0.9\textwidth}\small
\textbf{摘\ 要}\quad 提出一种用于细胞图像分类的轻量注意力网络。在CellBench数据集上，本文方法的准确率达到"""+E("85.3","84.3")+r"""\%，在所有数据集上均优于对比方法。与最强基线相比，准确率由82.1\%提升至"""+E("87.6\\%，相对提高了5.5\\%","84.3\\%，提高了2.2个百分点")+r"""。

\textbf{关键词}\quad 细胞图像；注意力机制；图像分类
\end{minipage}\vspace{2em}}]

\section{引言}
自动显微图像分析已成为生物学研究的重要工具[1-2]。卷积网络[3]和注意力模型[4]被广泛使用。近期综述["""+E("5,7","5,6")+r"""]总结了尚存的挑战。该数据集代表3种常见细胞类型。本文在残差学习[3]的基础上提出新方法，实验结果见表1和图1。

\section{方法}
\subsection{数据}
共收集200张图像，其中120张用于训练，"""+E("70","80")+r"""张用于测试。在参与标注的120名人员中，专家45人（37.5\%），学生30人（"""+E("26.0","25.0")+r"""\%）。示例图像见图1(a)和图1(b)。

\subsection{模型}
每幅图像划分为4个局部区域，选取视图4作为参照。注意力权重按下式计算：
\begin{equation}
a_i = \frac{\exp(s_i)}{\sum_j \exp(s_j)}
\end{equation}
损失函数见"""+E("式(1)和式(2)","式(1)")+r"""。

\begin{table}[t]
\centering\small
\caption{各方法在两个数据集上的准确率（\%）}
\begin{tabular}{lcc}
\toprule
方法 & CellBench & BloodCell \\
\midrule
ResNet & 80.4 & 88.9 \\
ViT & 82.1 & """+E("92.0","90.5")+r""" \\
本文方法 & 84.27 & 91.2 \\
\bottomrule
\end{tabular}
\end{table}

\begin{table}[t]
\centering\small
\caption{各划分的图像数量}
\begin{tabular}{lcc}
\toprule
划分 & 正常 & 异常 \\
\midrule
训练 & 70 & 50 \\
测试 & 40 & """+E("30","40")+r""" \\
合计 & 110 & """+E("85","90")+r""" \\
\bottomrule
\end{tabular}
\end{table}

\section{实验结果}
表1比较了各方法的准确率。本文方法在CellBench上的准确率为84.27\%，在BloodCell上为91.2\%。图2给出了各类别的准确率，"""+E("图2(e)给出了混淆矩阵。训练曲线见图3。","图2(d)给出了最难区分的类别。表2列出了各划分的图像数量。")+r"""

\section{结论}
本文方法在CellBench上的准确率达到"""+E("85.3","84.3")+r"""\%。

\begin{figure}[t]
\centering
\includegraphics[width=0.95\columnwidth]{fig_micro.png}
\caption{显微图像示例。(a) 正常细胞；(b) 异常细胞}
\end{figure}

\begin{figure}[t]
\centering
\includegraphics[width=0.95\columnwidth]{fig_chart.png}
\caption{各类别准确率。(a) 类别一；(b) 类别二；(c) 类别三；(d) 类别四}
\end{figure}

\section*{参考文献}
\small\setlength{\parindent}{0pt}\setlength{\parskip}{2pt}
[1] HE K, ZHANG X, REN S, et al. Deep residual learning for image recognition[C]//Proceedings of the IEEE Conference on Computer Vision and Pattern Recognition. Las Vegas: IEEE, 2016: 770-778.

[2] VASWANI A, SHAZEER N, PARMAR N, et al. Attention is all you need[C]//Advances in Neural Information Processing Systems. 2017: 5998-6008.

[3] LECUN Y, BENGIO Y, HINTON G. Deep learning[J]. Nature, 2015, 521(7553): 436-444. DOI: 10.1038/nature14539.

[4] DOSOVITSKIY A, BEYER L, KOLESNIKOV A, et al. An image is worth 16x16 words: transformers for image recognition at scale[C]//International Conference on Learning Representations. 2021.

[5] """+E("张三, 李四. 显微图像分类方法综述[J]. 虚构学报, 2022, 12(3): 45-67. DOI: 10.9999/fake.2022.001.","RONNEBERGER O, FISCHER P, BROX T. U-Net: convolutional networks for biomedical image segmentation[C]//Medical Image Computing and Computer-Assisted Intervention. 2015: 234-241.")+r"""

[6] 周志华. 机器学习[M]. 北京: 清华大学出版社, 2016.
\end{document}
"""

if __name__ == "__main__":
    for name, clean in (("zh_sample", False), ("zh_clean", True)):
        open(f"{name}.tex", "w", encoding="utf-8").write(paper(clean))
        for _ in range(2):
            r = subprocess.run(["xelatex", "-interaction=nonstopmode", f"{name}.tex"], capture_output=True, text=True)
        print(name, "ok" if r.returncode == 0 else r.stdout[-2000:])
