"""审查报告：把 result.json 渲染成可直接打印或另存为 PDF 的 HTML；可选导出 PDF。"""

from __future__ import annotations

import html
from collections import defaultdict
from typing import Any

STATUS_ORDER = ["confirmed", "suspected", "to_verify", "advisory", "not_assessable"]
STATUS_LABELS = {"confirmed": "确认问题", "suspected": "疑似问题", "to_verify": "待核实",
                 "advisory": "提示", "not_assessable": "无法评估"}
SEVERITY_LABELS = {"major": "重要", "minor": "一般", "info": "信息"}
DECISION_LABELS = {"confirmed": "确认问题成立", "rejected": "误报", "uncertain": "暂无法判断",
                   "exists": "人工核实存在", "missing": "人工检索未找到（不等于不存在）"}


def render_pdf(html: str) -> bytes:
    """把报告 HTML 转成 PDF；需要可选依赖 weasyprint。"""
    try:
        from weasyprint import HTML
    except ImportError as exc:
        raise RuntimeError(
            "导出 PDF 需要安装 weasyprint（pip install weasyprint）；"
            "也可以在浏览器中打开 HTML 报告后打印为 PDF。") from exc
    return HTML(string=html).write_pdf()


def render_html(data: dict[str, Any]) -> str:
    """生成自包含的 HTML 报告；所有论文文字都经过转义。"""
    counts = {status: 0 for status in STATUS_ORDER}
    for finding in data.get("findings", []):
        if finding.get("status") in counts:
            counts[finding["status"]] += 1
    verdicts = defaultdict(list)
    for verdict in data.get("verdicts", []):
        verdicts[verdict.get("finding_id", "")].append(verdict)

    parts = [
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">",
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
        f"<title>审查报告 - {_e(data.get('filename', ''))}</title>",
        "<style>",
        "body{margin:0;background:#f6f8fa;color:#1e2a36;font:14px/1.7 'PingFang SC','Microsoft YaHei',sans-serif}",
        "main{max-width:980px;margin:0 auto;padding:32px 24px 64px}",
        "h1{font-size:24px;margin:0 0 4px}h2{font-size:17px;margin:28px 0 10px}",
        ".meta{color:#5a6673;margin-bottom:18px}.counts{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0}",
        ".count{background:#fff;border:1px solid #d5dce3;border-radius:6px;padding:6px 12px}",
        ".count b{margin-left:6px;font-size:16px}",
        "table{width:100%;border-collapse:collapse;background:#fff}",
        "th,td{border:1px solid #d5dce3;padding:6px 9px;text-align:left;vertical-align:top}",
        "th{background:#eef1f4;font-weight:600}",
        ".finding{background:#fff;border:1px solid #d5dce3;border-left:4px solid #6b7785;border-radius:6px;padding:12px 15px;margin:10px 0}",
        ".finding h3{margin:0 0 6px;font-size:15px}.tag{display:inline-block;padding:1px 8px;border-radius:4px;background:#eef1f4;font-size:12px;margin-right:6px}",
        ".finding p{margin:6px 0}.muted{color:#5a6673}.quote{background:#f6f8fa;border-left:3px solid #d5dce3;padding:6px 10px;margin:8px 0}",
        "pre{white-space:pre-wrap;background:#f1f4f7;padding:8px 10px;border-radius:4px;margin:8px 0;font:inherit}",
        "a{color:#24476b}.verdict{margin-top:8px;padding-top:6px;border-top:1px dashed #d5dce3;color:#5a6673}",
        "@media print{body{background:#fff}main{padding:0}.finding{break-inside:avoid}}",
        "</style></head><body><main>",
        "<h1>学术论文可信性审查报告</h1>",
        f"<div class=\"meta\">{_e(data.get('filename', ''))}　·　{_e(str(data.get('page_count', 0)))} 页"
        f"　·　{_e(data.get('created_at', ''))}　·　编号 {_e(data.get('review_id', ''))}</div>",
        _counts_html(counts),
        _verdict_summary_html(verdicts),
        _checks_html(data.get("checks", [])),
        "<h2>发现项</h2>",
    ]

    findings = data.get("findings", [])
    if not findings:
        parts.append("<p class=\"muted\">没有发现问题。</p>")
    for status in STATUS_ORDER:
        group = [f for f in findings if f.get("status") == status]
        if not group:
            continue
        parts.append(f"<h2>{_e(STATUS_LABELS[status])}（{len(group)}）</h2>")
        parts.extend(_finding_html(f, verdicts.get(f.get("id", ""), [])) for f in group)

    parts.append("</main></body></html>")
    return "".join(parts)


def _counts_html(counts: dict[str, int]) -> str:
    items = "".join(f"<span class=\"count\">{_e(STATUS_LABELS[s])}<b>{n}</b></span>"
                    for s, n in counts.items())
    return f"<div class=\"counts\">{items}</div>"


def _latest_verdicts(verdicts: dict[str, list[dict]]) -> list[dict]:
    latest = [max(items, key=lambda item: item.get("revision", 0)) for items in verdicts.values() if items]
    return sorted(latest, key=lambda item: item.get("revision", 0))


def _verdict_summary_html(verdicts: dict[str, list[dict]]) -> str:
    latest = _latest_verdicts(verdicts)
    if not latest:
        return ""
    exists = sum(item.get("decision") == "exists" for item in latest)
    missing = sum(item.get("decision") == "missing" for item in latest)
    other = len(latest) - exists - missing
    return (f"<p class=\"muted\">人工已处理 {len(latest)} 项：核实存在 {exists} 项，"
            f"检索未找到 {missing} 项，其他结论 {other} 项。"
            "人工结论单独追加保存，不改变上方自动核查计数。</p>")


def _checks_html(checks: list[dict]) -> str:
    if not checks:
        return ""
    rows = []
    for check in checks:
        summary = check.get("error") or check.get("summary") or ""
        rows.append(f"<tr><td>{_e(check.get('name', ''))}</td><td>{_e(summary)}</td></tr>")
    return ("<h2>核查项</h2><table><tr><th style=\"width:180px\">核查项</th><th>结果</th></tr>"
            + "".join(rows) + "</table>")


def _finding_html(finding: dict, verdicts: list[dict]) -> str:
    title = finding.get("title", "")
    severity = SEVERITY_LABELS.get(finding.get("severity", ""), finding.get("severity", ""))
    location = finding.get("location") or {}
    tags = [f"<span class=\"tag\">{_e(severity)}</span>"]
    if location.get("page"):
        tags.append(f"<span class=\"tag\">第 {_e(str(location['page']))} 页</span>")

    body = [f"<div class=\"finding\"><h3>{_e(title)}</h3><div>{''.join(tags)}</div>"]
    if finding.get("message"):
        body.append(f"<p>{_e(finding['message'])}</p>")
    if location.get("quote"):
        body.append(f"<div class=\"quote\">{_e(location['quote'])}</div>")
    if finding.get("computation"):
        body.append(f"<pre>{_e(finding['computation'])}</pre>")
    for evidence in finding.get("evidence", []):
        text = evidence.get("text") or ""
        line = f"<p class=\"muted\">{_e(evidence.get('label', ''))}：{_e(text)}"
        if evidence.get("url"):
            line += f"　<a href=\"{_e(evidence['url'])}\" target=\"_blank\" rel=\"noreferrer\">查看记录</a>"
        body.append(line + "</p>")
    for verdict in verdicts:
        body.append(f"<div class=\"verdict\">人工复核：{_e(DECISION_LABELS.get(verdict.get('decision', ''), ''))}"
                    f"（{_e(verdict.get('reviewer', ''))}）{_e(verdict.get('reason', ''))}</div>")
    body.append("</div>")
    return "".join(body)


def _e(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)
