"""生成仿《雷达学报》排版的中文期刊论文（内容为虚构）：xelatex 双栏、页眉、首页引用格式行、
中英双语图注和表注、带中文坐标轴文字的矢量图和子图、中英双语参考文献（中文条目后接不编号的英文译文）、
文末“作者简介”和“责任编辑”。在本目录运行：python3 make_radar.py（需要 xelatex、pgfplots、Noto CJK 字体）。

预埋的情况见 ../EXPECTED_zh.md 中 zh_radar.pdf 一节。
"""
import subprocess

PREAMBLE = r"""
\documentclass[twocolumn,10pt]{article}
\usepackage[a4paper,margin=18mm,top=22mm,columnsep=7mm]{geometry}
\usepackage{fontspec}
\setmainfont{Noto Serif CJK SC}
\newfontfamily\heifont{Noto Sans CJK SC}
\newcommand{\hei}{\heifont}
\XeTeXlinebreaklocale "zh"
\XeTeXlinebreakskip = 0pt plus 1pt
\usepackage{booktabs,amsmath,graphicx,fancyhdr,caption,subcaption,xcolor}
\usepackage{pgfplots}
\pgfplotsset{compat=1.16}
\usepackage[colorlinks,urlcolor=blue,linkcolor=blue,citecolor=black]{hyperref}
\captionsetup{labelsep=space,font=small}
\captionsetup[sub]{labelformat=parens,labelsep=space,font=small}
\pagestyle{fancy}\fancyhf{}
\fancyhead[L]{\small\thepage}\fancyhead[C]{\small 雷达学报(中英文)}\fancyhead[R]{\small 第13卷}
\renewcommand{\headrulewidth}{0.6pt}
\fancypagestyle{first}{\fancyhf{}\fancyhead[L]{\small 第13卷第3期\\2024年6月}\fancyhead[C]{\small 雷\quad 达\quad 学\quad 报\\Journal of Radars}\fancyhead[R]{\small Vol.13No.3\\Jun.2024}}
\setlength{\parindent}{2em}
\renewcommand{\refname}{参考文献}
\newcommand{\bicap}[2]{\caption*{#1\\{\normalfont #2}}}
\begin{document}
"""

FRONT = r"""
\twocolumn[{%
\thispagestyle{first}
\begin{center}
{\hei\LARGE 海杂波背景下基于多特征融合的小目标检测方法}\\[3mm]
{\large 王一\textsuperscript{①}\quad 李二\textsuperscript{①}\quad 张三\textsuperscript{①②}\quad 赵四\textsuperscript{*①}}\\[1mm]
{\small \textsuperscript{①}(某某大学信息与通信工程学院\quad 成都\quad 611731)}\\
{\small \textsuperscript{②}(某某研究所\quad 南京\quad 210039)}
\end{center}
\small
\noindent{\hei 摘\quad 要：}海杂波背景下的小目标检测一直是雷达信号处理中的难点。该文提出一种多特征融合（MFF）检测器，
联合时域、频域和极化域特征构造检测统计量。基于IPIX数据集的实验表明，所提检测器在4种极化方式下的平均检测概率均高于对比方法，
在雷达对海探测数据集上的检测概率达到0.9870，实际虚警率为0.0004。\par
\noindent{\hei 关键词：}海杂波；小目标检测；特征融合；恒虚警率\par
\noindent{\hei 中图分类号：}TN957.51\qquad{\hei 文献标识码：}A\qquad{\hei 文章编号：}2095-283X(2024)03-0553-13\par
\noindent{\hei DOI：}10.12000/JR24000\par
\noindent{\hei 引用格式：}王一, 李二, 张三, 等. 海杂波背景下基于多特征融合的小目标检测方法[J]. 雷达学报(中英文), 2024, 13(3): 553--565. doi: 10.12000/JR24000.\par
\vspace{3mm}
\begin{center}
{\large\bfseries Small Target Detection in Sea Clutter Based on Multi-feature Fusion}\\[1mm]
WANG Yi\textsuperscript{①}\quad LI Er\textsuperscript{①}\quad ZHANG San\textsuperscript{①②}\quad ZHAO Si\textsuperscript{*①}
\end{center}
\noindent\textbf{Abstract:} Small target detection in sea clutter is difficult. A Multi-Feature Fusion (MFF) detector is proposed.
Experiments on the IPIX database show that the averaged detection probability of the proposed detector is higher than that of the
compared methods under all four polarizations.\par
\noindent\textbf{Key words:} Sea clutter; Small target detection; Feature fusion; Constant false alarm rate\par
\vspace{4mm}
}]
\renewcommand{\thefootnote}{}\footnotetext{\hspace{-1.8em}\footnotesize 收稿日期：2024-01-02；改回日期：2024-03-04；网络出版：2024-03-20\\
*通信作者：赵四\quad zhaosi@example.edu.cn\\
基金项目：国家自然科学基金(62000000)}
"""

def plot(name, ylabel, xlabel, marks):
    return rf"""\begin{{tikzpicture}}
\begin{{axis}}[width=\linewidth,height=4.2cm,xmin=0,xmax=2000,ymin=0,ymax=3500,y dir=reverse,
xlabel={{{xlabel}}},ylabel={{{ylabel}}},tick label style={{font=\scriptsize}},/pgf/number format/1000 sep={{}},label style={{font=\scriptsize}},
xtick={{0,400,800,1200,1600,2000}},ytick={{0,500,1000,1500,2000,2500,3000,3500}}]
\addplot[only marks,mark size=0.6pt,blue] coordinates {{{marks}}};
\end{{axis}}
\end{{tikzpicture}}"""

MARKS = "(120,3400) (300,2050) (300,2300) (980,1100) (1400,400) (1550,1450) (1700,1200) (1780,2100)"

BODY = r"""
\section*{1\quad 引言}
海面小目标检测在海上搜救和航行安全中具有重要应用[1--3]。传统的恒虚警率（CFAR）检测器在复杂海况下性能下降[4]，
基于特征的检测方法通过提取回波的多维特征来区分目标与杂波[5,6]。文献[7]利用极化特征实现了浮动小目标检测，
文献[8]在高维特征域中采用随机森林完成检测。近年来，深度网络也被用于海面目标检测[9--11]。

本文的主要工作如下：提出联合时域、频域和极化域特征的多特征融合检测器；在IPIX数据集和雷达对海探测数据集上与3个经典恒虚警率检测器比较。

\section*{2\quad 多特征融合检测器}
\subsection*{2.1\quad 特征提取}
设第$n$个脉冲的回波为$x(n)$，相对平均幅度定义为
\begin{equation}
\xi=\frac{1}{N}\sum_{n=1}^{N}|x(n)|\Big/\bar{c}
\end{equation}
其中$\bar{c}$为参考单元的平均幅度。相对多普勒峰高按式(2)计算：
\begin{equation}
\eta=\max_{f}S(f)\Big/\frac{1}{F}\sum_{f}S(f)
\end{equation}
特征的分布如图1所示。

\begin{figure}[t]
\centering
\begin{tikzpicture}
\begin{axis}[width=0.9\linewidth,height=3.6cm,xlabel={相对平均幅度},ylabel={相对多普勒峰高},
tick label style={font=\scriptsize},/pgf/number format/1000 sep={},label style={font=\scriptsize},legend style={font=\scriptsize}]
\addplot[only marks,mark=o,mark size=1pt] coordinates {(1,2) (1.5,2.5) (2,2.2) (2.4,3.1)};
\addplot[only marks,mark=*,mark size=1pt,red] coordinates {(3,5) (3.5,6) (4,5.5) (4.2,6.4)};
\legend{杂波,目标}
\end{axis}
\end{tikzpicture}
\bicap{图 1\quad 特征空间中杂波与目标的分布}{Fig. 1\quad Distribution of clutter and target in the feature space}
\end{figure}

\subsection*{2.2\quad 检测流程}
检测流程分为训练和检测两个阶段[12]。训练阶段利用纯杂波样本构造判决区域，检测阶段判断待检单元的特征是否落在判决区域之外[13,14]。

\section*{3\quad 实验结果与分析}
\subsection*{3.1\quad IPIX数据集}
IPIX数据集包含4种极化方式的回波[15]。不同检测器在IPIX数据集不同极化数据上的平均检测概率见表1，平均实际虚警率见表2。
所提MFF检测器在4种极化方式下的平均检测概率均为最高，平均实际虚警率均为最低。

\begin{table}[t]
\centering
\bicap{表 1\quad 不同检测器在IPIX数据集不同极化数据上的平均检测概率}{Tab. 1\quad Averagely detection probability of various detectors in IPIX database with different polarizations}
\small
\begin{tabular}{ccccc}
\toprule
检测器名称 & HH & HV & VV & VH\\
\midrule
MFF & \textbf{1.0000} & \textbf{1.0000} & \textbf{1.0000} & \textbf{1.0000}\\
三特征 & 0.6465 & 0.8620 & 0.5848 & 08630\\
支持向量机 & 0.6767 & 0.7673 & 0.6053 & 0.7761\\
MDCCNN & 0.8224 & 0.8998 & 0.8217 & 0.9100\\
\bottomrule
\end{tabular}
\end{table}

\begin{table}[t]
\centering
\bicap{表 2\quad 不同检测器在IPIX数据集不同极化数据上的平均实际虚警率}{Tab. 2\quad Averagely actual false alarm rate of various detectors in IPIX database with different polarizations}
\small
\begin{tabular}{ccccc}
\toprule
检测器名称 & HH & HV & VV & VH\\
\midrule
MFF & \textbf{0.0014} & \textbf{0.0016} & \textbf{0.0016} & \textbf{0.0017}\\
三特征 & 0.0037 & 0.0043 & 0.0038 & 0.0043\\
支持向量机 & 0.0033 & 0.0036 & 0.0042 & 0.0035\\
MDCCNN & 0.0047 & 0.0020 & 0.0049 & 0.0020\\
\bottomrule
\end{tabular}
\end{table}

\subsection*{3.2\quad 雷达对海探测数据集}
不同检测器在雷达对海探测数据集上的检测性能见表3。所提MFF检测器的检测概率为0.9870，高于其他3个检测器；实际虚警率为0.0004，
在所有检测器中最低。这说明所提MFF检测器在复杂海面环境下的检测性能优于3个经典恒虚警率检测器。
测试集“2021010150614\_03\_staring.mat”幅度图如图2所示。4个检测器在测试集上的检测结果如图3所示，其中图3(a)为MFF检测器的结果。

\begin{table}[t]
\centering
\bicap{表 3\quad 不同检测器在雷达对海探测数据集上的检测性能}{Tab. 3\quad Detection performance of various detectors in SDRDSP database}
\small
\begin{tabular}{ccc}
\toprule
检测器名称 & 实际虚警率 & 检测概率\\
\midrule
MFF & \textbf{0.0004} & \textbf{0.9870}\\
CA-CFAR & 0.0083 & 0.9265\\
GO-CFAR & 0.0052 & 0.8944\\
SO-CFAR & 0.0225 & 0.9588\\
\bottomrule
\end{tabular}
\end{table}

\begin{figure}[t]
\centering
""" + plot("a", "脉冲数", "距离单元", MARKS) + r"""
\bicap{图 2\quad “2021010150614\_03\_staring.mat”数据集幅度图}{Fig. 2\quad Amplitude image of “2021010150614\_03\_staring.mat” data set}
\end{figure}

\begin{figure*}[t]
\centering
\begin{subfigure}{0.48\linewidth}\centering
""" + plot("b", "脉冲数", "距离单元", MARKS) + r"""
\caption{MFF}\end{subfigure}\hfill
\begin{subfigure}{0.48\linewidth}\centering
""" + plot("c", "脉冲数", "距离单元", MARKS) + r"""
\caption{CA-CFAR}\end{subfigure}
\bicap{图 3\quad 不同检测器在测试集上的检测结果}{Fig. 3\quad Detection results of different detectors on the test set}
\end{figure*}

\section*{4\quad 结束语}
本文提出了多特征融合检测器。实验表明，所提检测器在IPIX数据集4种极化方式下的平均检测概率均高于对比方法，
在雷达对海探测数据集上的检测概率为0.9870，实际虚警率为0.0004。
"""

REFS = r"""
\small
\section*{参考文献}
\setlength{\parindent}{0pt}
\def\R#1#2{\par\hangindent=2.2em\hangafter=1\noindent\makebox[2.2em][l]{[#1]}#2}
\def\T#1{\par\hangindent=0em\leftskip=2.2em\noindent #1\par\leftskip=0em}
\R{1}{丁一, 钱二. 海杂波中目标检测技术综述[J]. 雷达学报, 2020, 9(4): 664--673. doi: \href{https://doi.org/10.12000/JR20072}{10.12000/JR20072}.}
\T{DING Yi and QIAN Er. Review of target detection in sea clutter[J]. \textit{Journal of Radars}, 2020, 9(4): 664--673. doi: 10.12000/JR20072.}
\R{2}{XU Shuwen, ZHENG Jibin, PU Jia, \textit{et al}. Sea-surface floating small target detection based on polarization features[J]. \textit{IEEE Geoscience and Remote Sensing Letters}, 2018, 15(10): 1505--1509. doi: \href{https://doi.org/10.1109/LGRS.2018.2852560}{10.1109/LGRS.2018.2852560}.}
\R{3}{孙五, 周六. 基于高维特征域随机森林的海面小目标检测[J]. 现代雷达, 2022, 44(3): 63--69.}
\T{SUN Wu and ZHOU Liu. Detection of small sea-surface target based on random forest in high-dimensional feature domain[J]. \textit{Modern Radar}, 2022, 44(3): 63--69.}
\R{4}{CHEN Simin, FENG Chen, HUANG Yong, \textit{et al}. Small target detection in X-band sea clutter using the visibility graph[J]. \textit{IEEE Transactions on Geoscience and Remote Sensing}, 2022, 60: 5115011.}
\R{5}{WANG Jingang and LI Songbin. Maritime radar target detection in sea clutter based on CNN with dual-perspective attention[J]. \textit{IEEE Geoscience and Remote Sensing Letters}, 2023, 20: 3500405.}
\R{6}{吴七, 郑八. 时频域深度网络海面小目标特征检测[J]. 雷达科学与技术, 2022, 20(2): 209--216, 230.}
\T{WU Qi and ZHENG Ba. Feature detection of small sea-surface target via deep network in time-frequency domain[J]. \textit{Radar Science and Technology}, 2022, 20(2): 209--216, 230.}
\R{7}{SHUI Penglang, LI Dongchen, and XU Shuwen. Tri-feature-based detection of floating small targets in sea clutter[J]. \textit{IEEE Transactions on Aerospace and Electronic Systems}, 2014, 50(2): 1416--1430.}
\R{8}{LI Yuzhou, XIE Pengcheng, TANG Zeshen, \textit{et al}. SVM-based sea-surface small target detection: A false-alarm-rate-controllable approach[J]. \textit{IEEE Geoscience and Remote Sensing Letters}, 2019, 16(8): 1225--1229.}
\R{9}{CHEN Xiaolong, SU Ningyuan, HUANG Yong, \textit{et al}. False-alarm-controllable radar detection for marine target based on multi features fusion via CNNs[J]. \textit{IEEE Sensors Journal}, 2021, 21(7): 9099--9111.}
\R{10}{TRABELSI C, BILANIUK O, ZHANG Ying, \textit{et al}. Deep complex networks[C]. 6th International Conference on Learning Representations, Vancouver, Canada, 2018: 1--19.}
\R{11}{冯九, 陈十. 基于双向长短时记忆网络的海面目标检测[J]. 信号处理, 2023, 39(1): 1--10.}
\T{FENG Jiu and CHEN Shi. Sea-surface target detection based on bi-directional long short-term memory network[J]. \textit{Journal of Signal Processing}, 2023, 39(1): 1--10.}
\R{12}{IPIX Radar. The McMaster IPIX radar sea clutter database[EB/OL]. http://soma.ece.mcmaster.ca/ipix/, 2021.}
\R{13}{刘甲, 丁乙, 黄丙, 等. X波段雷达对海探测试验与数据获取年度进展[J]. 雷达学报, 2021, 10(1): 173--182. doi: \href{https://doi.org/10.12000/JR21011}{10.12000/JR21011}.}
\T{LIU Jia, DING Yi, HUANG Bing, \textit{et al}. Annual progress of the sea-detecting X-band radar and data acquisition program[J]. \textit{Journal of Radars}, 2021, 10(1): 173--182. doi: 10.12000/JR21011.}
\R{14}{HAYKIN S, BAKKER R, and CURRIE B W. Uncovering nonlinear dynamics: The case study of sea clutter[J]. \textit{Proceedings of the IEEE}, 2002, 90(5): 860--881.}
\R{15}{WARD K D, TOUGH R J A, and WATTS S. Sea Clutter: Scattering, the K Distribution and Radar Performance[M]. London: IET, 2006.}
\par
\onecolumn
\begin{center}{\hei\large 作\quad 者\quad 简\quad 介}\end{center}
\begin{multicols}{2}
\setlength{\parindent}{0pt}
王\quad 一，博士生，主要研究方向为雷达目标检测识别和机器学习。

李\quad 二，博士生，主要研究方向为雷达目标检测、杂波抑制和深度学习。

张\quad 三，硕士生，主要研究方向为雷达杂波抑制、雷达目标跟踪和深度学习。

赵\quad 四，教授，博士生导师，主要研究方向为最优化理论和算法、雷达目标检测理论、波形多样性以及阵列信号处理等。

\hfill（责任编辑：某某）
\end{multicols}
\end{document}
"""


def build(name="zh_radar"):
    tex = PREAMBLE.replace(r"\usepackage{pgfplots}", r"\usepackage{pgfplots}\usepackage{multicol}") + FRONT + BODY + REFS
    open(f"{name}.tex", "w", encoding="utf-8").write(tex)
    for _ in range(2):
        r = subprocess.run(["xelatex", "-no-shell-escape", "-interaction=nonstopmode", f"{name}.tex"],
                           capture_output=True, text=True)
    print(name, "ok" if r.returncode == 0 else r.stdout[-3000:])


if __name__ == "__main__":
    build()
