# 接口文档

启动后端后打开 `http://127.0.0.1:8000/docs` 可查看 FastAPI 自动生成的交互式文档。本文列出工作台实际使用的接口。

## 审查流程

1. `POST /api/papers` 上传 PDF/Word，按文件内容 sha256 去重，返回 `paper_id`；
2. `POST /api/papers/{paper_id}/reviews` 发起审查（`{"checks": []}` 表示全部核查项），立即返回 `review_id`；
3. `GET /api/reviews/{review_id}/events` 订阅 SSE 进度；
4. 收到 `done` 后 `GET /api/reviews/{review_id}` 取结果；
5. 可选：查看参考文献、提交人工复核、导出报告；对同一 `paper_id` 可再次发起审查，复用已解析文档。

旧接口 `POST /api/reviews/async` 仍然可用（直接上传并审查，不建立论文实体）；同步接口
`POST /api/reviews` 保留给命令行和旧页面，会等到审查结束再返回。

## 接口列表

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/papers` | 上传论文并去重，返回 `paper_id`、`filename`、`sha256` |
| POST | `/api/papers/{paper_id}/reviews` | 在论文上发起审查；body 可传 `{"checks":["numbering"]}`，空数组表示全部 |
| GET | `/api/checks` | 核查项列表 |
| POST | `/api/reviews/async` | 上传文件并开始异步审查 |
| POST | `/api/reviews` | 上传文件并同步审查 |
| GET | `/api/reviews` | 最近 50 次审查 |
| GET | `/api/reviews/{id}` | 审查结果（进行中也可查询） |
| GET | `/api/reviews/{id}/events` | SSE 进度，支持 `?since=序号` |
| GET | `/api/reviews/{id}/doc` | 解析结果精简版（题名、页数、文献、图、表） |
| GET | `/api/reviews/{id}/references` | 参考文献总览 |
| GET | `/api/reviews/{id}/report?format=html\|json\|pdf` | 导出报告；PDF 需要可选依赖 weasyprint，未安装时返回 501 |
| POST | `/api/reviews/{id}/findings/{finding_id}/verdicts` | 人工复核 |
| GET | `/api/reviews/{id}/file` | 原始 PDF，供前端连续阅读器加载 |
| GET | `/api/reviews/{id}/pages/{n}.png` | 第 n 页图片（2 倍渲染） |
| GET | `/api/reviews/{id}/figures/{i}.png` | 第 i 张图的裁剪图（图片墙）；没有图片区域时 404 |

## 上传与进度

```bash
curl -F "file=@paper.pdf" http://127.0.0.1:8000/api/reviews/async
# {"review_id":"d4b8f8cd9375","status":"parsing"}

curl -N http://127.0.0.1:8000/api/reviews/d4b8f8cd9375/events
# event: status
# data: {"status":"parsing","message":"正在解析文档",...}
# event: parsed
# data: {"pages":12,"references":30,...}
# event: check_done
# data: {"check":{"check_id":"reference_existence",...},...}
# event: done
# data: {"counts":{"confirmed":1,...}}
```

事件类型：`status`、`parsed`、`check_done`、`check_failed`、`done`、`failed`。

## 审查结果

```json
{
  "review_id": "d4b8f8cd9375",
  "filename": "paper.pdf",
  "page_count": 12,
  "status": "done",
  "counts": {"confirmed": 1, "suspected": 2, "to_verify": 0, "advisory": 3, "not_assessable": 1},
  "checks": [{"check_id": "reference_existence", "name": "参考文献真实性", "status": "done", "summary": "..."}],
  "findings": [
    {
      "id": "reference_existence-1",
      "check_id": "reference_existence",
      "status": "to_verify",
      "severity": "major",
      "reason_code": "not_found",
      "title": "参考文献 [3] 待核实",
      "message": "...",
      "location": {"page": 8, "bboxes": [[100, 200, 500, 220]], "quote": "[3] ..."},
      "ref_label": "3"
    }
  ],
  "verdicts": [],
  "verdict_revision": 0,
  "environment": {
    "pages": 12,
    "references": 30,
    "parse_quality": {
      "references": {"total": 30, "parsed": 27, "partial": 2, "missing": 1, "min_confidence": 0.2},
      "tables": {"total": 5, "parsed": 4, "partial": 0, "missing": 1, "min_confidence": 0.2}
    }
  }
}
```

图、表、参考文献、公式对象带有 `parse_status`（`parsed` / `partial` / `missing`）和 `confidence`（0–1）。依赖低置信对象的“确认问题”会自动降为“疑似”。

## 人工复核

```bash
curl -X POST http://127.0.0.1:8000/api/reviews/d4b8f8cd9375/findings/reference_existence-1/verdicts \
  -H "Content-Type: application/json" \
  -d '{"decision":"confirmed","reason":"已人工核对原文","reviewer":"张三","expected_revision":0}'
```

`decision` 取值：`confirmed`（确认问题成立）、`rejected`（误报）、`uncertain`（暂无法判断）。
`expected_revision` 与当前版本不一致时返回 `409`，前端刷新后重试，避免多人同时修改互相覆盖。

## 参考文献总览

```json
{
  "references": [
    {
      "reference": {"label": "1", "title": "...", "authors": ["He K"], "year": "2016", "doi": "..."},
      "status": "verified",
      "findings": []
    }
  ]
}
```

`status` 为 `verified`（已核实）、`unknown`（未运行）或某条发现项的结论类型。

## 配置

YAML 配置在 `config/`：

- `config/checks.yaml`：核查项阈值、并发数；
- `config/forensics.yaml`：AI 图像识别接口的请求/响应字段映射。

环境变量见 README 的“配置”一节。
