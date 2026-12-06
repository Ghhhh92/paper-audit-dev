# 第五轮评测语料清单

第五轮真实论文评测共使用 **29 篇公开论文**（27 篇英文 + 2 篇中文）。
这些 PDF 不提交到仓库；需要复现时，按下表链接下载到 `corpus/pdfs/`，文件名使用第一列。

- 论文来源：arXiv、ACL Anthology、《雷达学报》开放获取论文。
- 雷达学报的 PDF 直链可能被站点反爬拦截，表里同时给了 DOI 页面。
- 3 篇下载失败、未计入本轮：JR20115、JR23105、ACL 2022（`2022.acl-long.1`）。

| 文件名 | 标题 | 语言 | 来源 | 链接 |
|---|---|---|---|---|
| acl-2020-main1.pdf | Learning to Understand Child-directed and Adult-directed Speech | 英文 | ACL 2020 | [PDF](https://aclanthology.org/2020.acl-main.1.pdf) |
| en-adam.pdf | Adam: A Method for Stochastic Optimization | 英文 | ICLR | [PDF](https://arxiv.org/pdf/1412.6980) |
| en-attention.pdf | Attention Is All You Need | 英文 | NeurIPS | [PDF](https://arxiv.org/pdf/1706.03762) |
| en-batchnorm.pdf | Batch Normalization | 英文 | ICML | [PDF](https://arxiv.org/pdf/1502.03167) |
| en-bert.pdf | BERT: Pre-training of Deep Bidirectional Transformers | 英文 | NAACL | [PDF](https://arxiv.org/pdf/1810.04805) |
| en-clip.pdf | Learning Transferable Visual Models | 英文 | ICML | [PDF](https://arxiv.org/pdf/2103.00020) |
| en-dalle2.pdf | Hierarchical Text-Conditional Image Generation | 英文 | arXiv | [PDF](https://arxiv.org/pdf/2204.06125) |
| en-ddpm.pdf | Denoising Diffusion Probabilistic Models | 英文 | NeurIPS | [PDF](https://arxiv.org/pdf/2006.11239) |
| en-deepseek-v3.pdf | DeepSeek-V3 Technical Report | 英文 | arXiv | [PDF](https://arxiv.org/pdf/2412.19437) |
| en-faster-rcnn.pdf | Faster R-CNN | 英文 | NeurIPS | [PDF](https://arxiv.org/pdf/1506.01497) |
| en-gan.pdf | Generative Adversarial Networks | 英文 | NeurIPS | [PDF](https://arxiv.org/pdf/1406.2661) |
| en-gpt3.pdf | Language Models are Few-Shot Learners | 英文 | NeurIPS | [PDF](https://arxiv.org/pdf/2005.14165) |
| en-gpt4.pdf | GPT-4 Technical Report | 英文 | arXiv | [PDF](https://arxiv.org/pdf/2303.08774) |
| en-llama.pdf | LLaMA | 英文 | arXiv | [PDF](https://arxiv.org/pdf/2302.13971) |
| en-mistral.pdf | Mistral 7B | 英文 | arXiv | [PDF](https://arxiv.org/pdf/2310.06825) |
| en-resnet.pdf | Deep Residual Learning for Image Recognition | 英文 | CVPR | [PDF](https://arxiv.org/pdf/1512.03385) |
| en-sam.pdf | Segment Anything | 英文 | ICCV | [PDF](https://arxiv.org/pdf/2304.02643) |
| en-seq2seq.pdf | Sequence to Sequence Learning | 英文 | NIPS | [PDF](https://arxiv.org/pdf/1409.3215) |
| en-stable-diffusion.pdf | High-Resolution Image Synthesis with Latent Diffusion Models | 英文 | CVPR | [PDF](https://arxiv.org/pdf/2112.10752) |
| en-swin.pdf | Swin Transformer | 英文 | ICCV | [PDF](https://arxiv.org/pdf/2103.14030) |
| en-unet.pdf | U-Net: Convolutional Networks for Biomedical Image Segmentation | 英文 | MICCAI | [PDF](https://arxiv.org/pdf/1505.04597) |
| en-vae.pdf | Auto-Encoding Variational Bayes | 英文 | arXiv | [PDF](https://arxiv.org/pdf/1312.6114) |
| en-vgg.pdf | Very Deep Convolutional Networks | 英文 | ICLR | [PDF](https://arxiv.org/pdf/1409.1556) |
| en-vit.pdf | An Image is Worth 16x16 Words | 英文 | ICLR | [PDF](https://arxiv.org/pdf/2010.11929) |
| en-wgan.pdf | Wasserstein GAN | 英文 | ICML | [PDF](https://arxiv.org/pdf/1701.07875) |
| en-word2vec.pdf | word2vec | 英文 | ICLR | [PDF](https://arxiv.org/pdf/1301.3781) |
| en-yolo.pdf | You Only Look Once | 英文 | CVPR | [PDF](https://arxiv.org/pdf/1506.02640) |
| zh-radar-jr21011.pdf | X波段雷达对海探测试验与数据获取年度进展 | 中文 | 雷达学报 | [PDF](https://radars.ac.cn/cn/article/pdf/preview/10.12000/JR21011.pdf) · [DOI 页](https://radars.ac.cn/cn/article/doi/10.12000/JR21011) |
| zh-radar-jr22228.pdf | 时空域稀疏条件下基于雷达回波时序依赖关系的目标检测 | 中文 | 雷达学报 | [PDF](https://radars.ac.cn/cn/article/pdf/preview/10.12000/JR22228.pdf) · [DOI 页](https://radars.ac.cn/cn/article/doi/10.12000/JR22228) |

## 复现

```bash
# 按上表下载到 corpus/pdfs/，然后批量评测
python -m paper_audit.evaluate corpus/pdfs --out corpus/reports-round5 --workers 4 --cache corpus/cache --slow 30
```

完整问题清单和解析器改进方向见 [bug-round5-corpus.md](bug-round5-corpus.md)、[parser-improvement-options.md](parser-improvement-options.md)。
