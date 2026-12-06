# 第五轮真实论文评测：解析器待修问题

评测范围：18 篇论文（16 篇英文 arXiv + 2 篇中文《雷达学报》），解析器 `PARSER_VERSION = 4`。
评测报告在 `corpus/reports-v5/`（`summary.csv`、`findings.csv`、`anomalies.md`，不提交仓库）。

复现：

```bash
python -m paper_audit.evaluate corpus/pdfs --out corpus/reports-v5 --workers 4 --cache corpus/cache --slow 30
python -m paper_audit.parser corpus/pdfs/en-ddpm.pdf
```

以下问题都在 `paper_audit/parser/` 下，按影响排序。核查规则侧本轮已修复的三项见文末，不需要再处理。

> **处理状态（round5-parser 分支，PARSER_VERSION 5）**：P1–P6、P8 已处理，P7 中的字母数字标签（“[ADG+16]”）留到下一轮。
> 做法、改动的文件和批量评测前后对比见 `docs/parser-round5-report.md`。
>
> | 问题 | 状态 |
> |---|---|
> | P1 表格只有表注 | 表注与表格整页统一配对，并排三线表、上下切成几段的表都能填上；评测语料中空表 26 → 14 |
> | P2 图注漏识别 | 并排图注拆开（DDPM 图 4）；表注紧接表格文字时按字号变化识别；仍漏的由原文证据复核改为“无法评估” |
> | P3 正文提及被当成图注 | “图8直观地…”“图6(a)—图6(d)所示” 不再当图注；“未被提及”报告前回到原文再查提及 |
> | P4 公式漏识别 | 公式与正文同块时逐行识别编号；“不存在”报告前查原文行末编号 |
> | P5 参考文献区与条目 | 附录标题结束参考文献区；不编号条目切分重写；年份取法修正（含 “arXiv–2008”） |
> | P6 数值区间 | “[256, 480]”“[256; 512]” 不再当引用 |
> | P7 引用体系 | 著者-出版年核对已有；字母数字标签未做 |
> | P8 表格内容混入正文 | 随 P1 减少 |

## P1 表格只有表注、没有内容（影响最大）

表注识别正常，但 `Table.rows` 为空，数值核查和表格合计核查完全看不到这些表。

已确认的论文和表号：

- BERT（arXiv 1810.04805）：表 3、表 6
- DDPM（arXiv 2006.11239）：表 1、表 2
- ResNet（arXiv 1512.03385）：表 5、表 8、表 12
- ViT（arXiv 2010.11929）：表 6
- DALL·E 2（arXiv 2204.06125）：表 1
- CLIP（arXiv 2103.00020）：表 5、表 7、表 15
- Faster R-CNN（arXiv 1506.01497）：表 1、表 9
- LLaMA（arXiv 2302.13971）：表 14
- GPT-3（arXiv 2005.14165）：表 3.10
- VGG（arXiv 1409.1556）：表 1–12 全部为空（PDF 中表格内容都是文本，不是扫描图）

共同点：多数表的表注在表格下方（IEEE/CVPR 排版），解析器只拿到表注，没有把表体并入 `Table`。
验收标准：上述表至少能解析出表头和数据行；`python -m paper_audit.evaluate` 的 `anomalies.md` 不再出现这些表。

## P2 图注/表注漏识别

PDF 中有图注/表注，但 `doc.figures` / `doc.tables` 里没有对应编号，导致“确认问题”误报：

- DDPM 第 6 页有 `Figure 4: LSUN Bedroom samples. FID=4.90`，解析出的图号是 1,2,3,5…，没有 4；
  正文引用 Figure 4，报“图 4 不存在”。
- ResNet 第 11 页有 `Table 9. Object detection improvements on MS COCO...`，解析出的表号跳过 9；
  正文引用 Table 9，报“表 9 不存在”。
- Swin（arXiv 2103.14030）第 8–10 页有 `Table 5.`、`Table 6.`、`Table 8.`，解析出的表号是 1,2,3,4,7,9,10；
  报 3 条“表 5/6/8 不存在”。

## P3 正文里的图表提及被误判成图注或表格行

这些行被标成了 `caption` / `table`，`numbering` 的“未被提及”检查只扫描正文句子和未覆盖的正文行，于是误报：

- ViT 第 6 页 `Figure 2 decomposes the VTAB tasks ...`：行类型是 `table`；
- 雷达 JR21011 第 5 页 `图6(a)—图6(d)所示，限于篇幅……`：行类型是 `caption`；
- 雷达 JR22228 第 12 页 `图8直观地展示了这些模型的大致训练过程……`：行类型是 `caption`。

验收标准：这三行是正文，且不再产生 `figure_not_mentioned` 提示。

## P4 公式漏识别

雷达 JR22228 正文引用了式 (2)(5)(6)(16)，PDF 里也有这些编号（例如第 6 页公式末尾的 `(2)`、`(5)`，第 7 页的 `(6)`，第 9 页的 `(16)`），
但 `doc.equations` 只有 1,3,4,7,8,9,10,11,13,14,15,17，导致 4 条“公式不存在”的确认问题误报。

## P5 参考文献区域和条目切分

- VGG：参考文献区从第 9 页一直延伸到文末附录，解析出 212 条，末尾条目是
  `C PAPER REVISIONS`、`v6 Camera-ready ICLR-2015 conference paper...` 等正文。
  由此产生 31 条 `reference_not_cited` 提示，作者名和年份都是正文碎片。
- CLIP：第 17 条文献 `... arXiv e-prints, pp. arXiv–2008, 2020.` 被解析成年份 **2008**
  （把 arXiv 编号 2008 当成年份），实际是 2020，导致一条“未被引用”误报。

建议：参考文献区在附录标题（如 `C PAPER REVISIONS`、`APPENDIX`、`附录`）处结束；未编号文献按段落合并续行，
不要把每一行单独当作一条文献；年份优先取文献末尾的 4 位年份。

## P6 数值区间被当成文献引用

- ResNet 第 4 页：`The image is resized with its shorter side randomly sampled in [256, 480] ... [41].`
  解析成文献 `[256]`、`[480]`，产生 2 条“文献编号不存在”的确认问题。
- VGG：`[256; 512]` 出现 15 处，全部被当成文献引用，`max_citation_label = 512`，
  触发批量评测的“引用编号超出参考文献数量”异常。

## P7 引用体系覆盖不足（不是误报，是功能缺口）

- BERT、ViT、CLIP、LLaMA 使用著者-出版年制，`citations = 0` 属正常，但目前没有逐条引用核查；
- GPT-3 使用 `[ADG+16]` 这类字母数字标签，`citations = 0`，文献编号检查完全跳过。

可以先不做，但评测报告里最好能区分“著者-出版年/字母数字标签”和“真的没解析出引用”。

## P8 表格内容混入正文

BERT、CLIP、GPT-3、雷达 JR22228 的 `anomalies.md` 都报“存在超长句子”，抽查确认是表格行或图内文字被拼进了正文句子。
这是 P1 的伴生问题，修好表格区域后应会减少。

## 本轮已修复的核查规则误报（不需要处理）

- `result_consistency`：`+10%`、`2-3%`、`adds 3%` 这类相对变化/增量不再与表格绝对值比较
  （LLaMA、YOLO 的疑似误报已消失，CLIP 的 88% vs 99.2 保留为疑似）；
- `numeric_accuracy`：`N = 1000 (55.8%)` 里的 N 不再当作占比分母（Faster R-CNN 的疑似误报已消失）；
- `numbering`：按章编号的 `Figure 1` 可匹配 `Figure 1.1–1.3`，不再报“图 1 不存在”（GPT-3）；
  表格同理。真实不存在的图/表仍会报。
