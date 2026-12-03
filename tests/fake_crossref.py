"""模拟的 Crossref 接口，供任务 T5、T6 的测试使用（测试不访问真实网络）。

用法：
    http = httpx.Client(transport=httpx.MockTransport(FakeCrossref()))
    services = Services(http=http)

模拟数据围绕样例论文的 6 条参考文献：
    [1] DOI 能查到，信息一致
    [2] 没有 DOI，题名检索能找到
    [3] DOI 能查到，但记录中第一作者是 Bengio（模拟“作者顺序写错”）
    [4] 没有 DOI，题名检索能找到
    [5] 虚构文献：DOI 查不到（404），题名检索只有不相关的结果
    [6] 没有 DOI，题名检索能找到

接口行为：
    GET https://api.crossref.org/works/{doi}            → 200 {"message": 记录}，查不到时 404
    GET https://api.crossref.org/works?query.bibliographic=…&rows=…
                                                        → 200 {"message": {"items": [所有记录 + 一条不相关记录]}}
      （真实接口按相关度排序返回；这里总是返回全部，由被测代码自己打分挑选）
"""

from __future__ import annotations

from urllib.parse import unquote

import httpx


def record(doi, title, authors, year, container, page=None, volume=None, issue=None):
    item = {"DOI": doi, "title": [title], "author": [{"family": f, "given": g} for f, g in authors],
            "issued": {"date-parts": [[year]]}, "container-title": [container], "type": "journal-article",
            "URL": f"https://doi.org/{doi}"}
    if page:
        item["page"] = page
    if volume:
        item["volume"] = volume
    if issue:
        item["issue"] = issue
    return item


RECORDS = [
    record("10.1109/CVPR.2016.90", "Deep Residual Learning for Image Recognition",
           [("He", "Kaiming"), ("Zhang", "Xiangyu"), ("Ren", "Shaoqing"), ("Sun", "Jian")], 2016,
           "Proceedings of the IEEE Conference on Computer Vision and Pattern Recognition", page="770-778"),
    record("10.48550/arXiv.1706.03762", "Attention Is All You Need",
           [("Vaswani", "Ashish"), ("Shazeer", "Noam"), ("Parmar", "Niki")], 2017,
           "Advances in Neural Information Processing Systems"),
    record("10.1038/nature14539", "Deep learning",
           [("Bengio", "Yoshua"), ("LeCun", "Yann"), ("Hinton", "Geoffrey")], 2015, "Nature",
           page="436-444", volume="521", issue="7553"),
    record("10.48550/arXiv.2010.11929",
           "An Image is Worth 16x16 Words: Transformers for Image Recognition at Scale",
           [("Dosovitskiy", "Alexey"), ("Beyer", "Lucas"), ("Kolesnikov", "Alexander")], 2021,
           "International Conference on Learning Representations"),
    record("10.1007/978-3-319-24574-4_28", "U-Net: Convolutional Networks for Biomedical Image Segmentation",
           [("Ronneberger", "Olaf"), ("Fischer", "Philipp"), ("Brox", "Thomas")], 2015,
           "Medical Image Computing and Computer-Assisted Intervention", page="234-241"),
]
UNRELATED = record("10.1000/unrelated", "Microwave imaging of soil moisture in arid regions", [("Kim", "Ho")],
                   2019, "Remote Sensing Letters")


class FakeCrossref:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.by_doi = {r["DOI"].lower(): r for r in RECORDS}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host != "api.crossref.org":
            return httpx.Response(404)
        path = unquote(request.url.path)
        if path.startswith("/works/"):
            item = self.by_doi.get(path[len("/works/"):].lower())
            return httpx.Response(200, json={"message": item}) if item else httpx.Response(404)
        if path == "/works":
            return httpx.Response(200, json={"message": {"items": RECORDS + [UNRELATED]}})
        return httpx.Response(404)


def fake_http() -> tuple[httpx.Client, FakeCrossref]:
    fake = FakeCrossref()
    return httpx.Client(transport=httpx.MockTransport(fake)), fake
