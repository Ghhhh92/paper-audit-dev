"""审查报告：把 result.json 渲染成可直接打印或另存为 PDF 的 HTML；可选导出 PDF。"""

from __future__ import annotations

import html
import re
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
    check_names = {check.get("check_id", ""): check.get("name", "") for check in data.get("checks", [])}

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
        ".finding-head{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:4px}.finding-head .copy{margin-left:auto}",
        ".loc{background:#e8eff6;color:#24476b;font-weight:600}.copy{border:1px solid #d5dce3;border-radius:4px;background:#fff;color:#24476b;padding:2px 8px;font:inherit;font-size:12px;cursor:pointer}",
        ".finding p{margin:4px 0}.muted{color:#5a6673}.quote{background:#f6f8fa;border-left:3px solid #d5dce3;padding:6px 10px;margin:6px 0}",
        ".card-section{border-top:1px solid #eef1f4;padding-top:7px;margin-top:7px}.card-section h4{margin:0 0 4px;color:#5a6673;font-size:12px}",
        ".suggestion{background:#f1f6fb;border-radius:4px;padding:7px 9px;margin-top:7px;border-top:0}",
        "pre{white-space:pre-wrap;background:#f1f4f7;padding:8px 10px;border-radius:4px;margin:4px 0;font:inherit}",
        "a{color:#24476b}.verdict{margin-top:8px;padding-top:6px;border-top:1px dashed #d5dce3;color:#5a6673}",
        "@media print{body{background:#fff}main{padding:0}.finding{break-inside:avoid}.copy{display:none}}",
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
        parts.extend(
            _finding_html(f, verdicts.get(f.get("id", ""), []), check_names.get(f.get("check_id", ""), ""))
            for f in group
        )

    parts.append(_COPY_SCRIPT)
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


_COPY_SCRIPT = """<script>
function fallbackCopy(text){
  var area=document.createElement('textarea');area.value=text;area.setAttribute('readonly','');
  area.style.position='fixed';area.style.opacity='0';document.body.appendChild(area);area.select();
  try{document.execCommand('copy')}finally{document.body.removeChild(area)}
}
function copyFinding(button){
  var text=button.getAttribute('data-copy')||'';
  var done=function(){button.textContent='已复制';setTimeout(function(){button.textContent='复制说明'},1600)};
  if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(text).then(done,function(){fallbackCopy(text);done()})}
  else{fallbackCopy(text);done()}
}
</script>"""


def _finding_location_label(finding: dict) -> str:
    parts: list[str] = []
    title = str(finding.get("title") or "")
    labels = [str(item.get("label") or "") for item in finding.get("evidence", [])]
    haystack = " ".join([title, *labels])
    ref_label = finding.get("ref_label")
    if ref_label:
        parts.append(f"参考文献 [{ref_label}]")
    else:
        reference = re.search(r"参考文献\s*\[?([^\]\s，。]+)\]?", title)
        table = re.search(r"表\s*([A-Za-z]?\d+(?:[-.]\d+)*)", haystack)
        figure = re.search(r"图\s*([A-Za-z]?\d+(?:[-.]\d+)*)", haystack)
        equation = re.search(r"公式\s*[（(]?([A-Za-z]?\d+(?:[-.]\d+)*)", haystack)
        section = next((word for word in ("摘要", "结论", "结果", "正文") if word in title), "")
        if reference:
            parts.append(f"参考文献 [{reference.group(1)}]")
        elif finding.get("check_id") == "result_consistency":
            # 正文-表格比对的 location 是正文句子，不是表格页，不能把表号和句子页码拼在一起
            parts.append(section or "实验表述")
        elif table:
            parts.append(f"表 {table.group(1)}")
        elif figure:
            parts.append(f"图 {figure.group(1)}")
        elif equation:
            parts.append(f"公式 ({equation.group(1)})")
        elif section:
            parts.append(section)
    page = (finding.get("location") or {}).get("page")
    if page:
        parts.append(f"第 {page} 页")
    return " · ".join(parts) if parts else "未定位位置"


def _finding_suggestion(finding: dict) -> str:
    if finding.get("status") == "not_assessable":
        return "该条缺少自动核查所需条件，请人工核对论文中的对应信息。"
    by_reason = {
        "figure_number_missing": "请核对正文引用编号与图表/公式的实际编号，修正引用，或补充对应的图表、子图和公式。",
        "subfigure_missing": "请核对正文引用编号与图表/公式的实际编号，修正引用，或补充对应的图表、子图和公式。",
        "table_number_missing": "请核对正文引用编号与图表/公式的实际编号，修正引用，或补充对应的图表、子图和公式。",
        "equation_number_missing": "请核对正文引用编号与图表/公式的实际编号，修正引用，或补充对应的图表、子图和公式。",
        "figure_not_mentioned": "请确认该图表是否需要在正文中引用；需要时补充交叉引用，不需要时说明保留原因。",
        "table_not_mentioned": "请确认该图表是否需要在正文中引用；需要时补充交叉引用，不需要时说明保留原因。",
        "citation_number_missing": "请核对正文引用编号与参考文献表，补齐缺失条目或删除未被引用的文献。",
        "reference_not_cited": "请核对正文引用编号与参考文献表，补齐缺失条目或删除未被引用的文献。",
        "not_found": "请对照出版社、数据库或原文记录核对文献是否真实存在、DOI 是否指向该文献；查不到时补充可核实的出处或替换来源。",
        "doi_not_found": "请对照出版社、数据库或原文记录核对文献是否真实存在、DOI 是否指向该文献；查不到时补充可核实的出处或替换来源。",
        "weak_match": "请对照出版社、数据库或原文记录核对文献是否真实存在、DOI 是否指向该文献；查不到时补充可核实的出处或替换来源。",
        "doi_mismatch": "请对照出版社、数据库或原文记录核对文献是否真实存在、DOI 是否指向该文献；查不到时补充可核实的出处或替换来源。",
        "metadata_mismatch": "请按外部数据库记录核对题名、作者、年份、发表来源、卷期页码或 DOI，并在参考文献表中修正。",
        "ratio_mismatch": "请按原文数据重新计算并修正正文或表格中的数值，同时确认分母、单位和舍入口径一致。",
        "sum_mismatch": "请按原文数据重新计算并修正正文或表格中的数值，同时确认分母、单位和舍入口径一致。",
        "change_mismatch": "请按原文数据重新计算并修正正文或表格中的数值，同时确认分母、单位和舍入口径一致。",
        "relative_vs_pp_mixup": "请按原文数据重新计算并修正正文或表格中的数值，同时确认分母、单位和舍入口径一致。",
        "pp_written_as_percent": "请按原文数据重新计算并修正正文或表格中的数值，同时确认分母、单位和舍入口径一致。",
        "table_total_mismatch": "请按原文数据重新计算并修正正文或表格中的数值，同时确认分母、单位和舍入口径一致。",
        "value_out_of_bounds": "请按原文数据重新计算并修正正文或表格中的数值，同时确认分母、单位和舍入口径一致。",
        "text_table_mismatch": "请核对摘要、正文、结论与图表中的实验设置和数值，统一表述；如口径不同，请补充说明差异原因。",
        "text_claim_mismatch": "请核对摘要、正文、结论与图表中的实验设置和数值，统一表述；如口径不同，请补充说明差异原因。",
        "superlative_contradicted": "请核对摘要、正文、结论与图表中的实验设置和数值，统一表述；如口径不同，请补充说明差异原因。",
        "ai_generated_suspected": "请结合原始图像和实验记录人工复核该图，必要时提供原始图像或替换为可追溯来源的图片。",
        "article_retracted": "请核对论文的正式发表状态及撤稿/关注声明，引用和结论表述需谨慎处理。",
        "article_expression_of_concern": "请核对论文的正式发表状态及撤稿/关注声明，引用和结论表述需谨慎处理。",
    }
    if finding.get("reason_code") in by_reason:
        return by_reason[finding["reason_code"]]
    by_check = {
        "numbering": "请核对正文中的图、表、公式和参考文献编号，修正引用或补充对应对象。",
        "numeric_accuracy": "请按原文数据重新计算并修正数值，确保计算过程、单位和舍入口径一致。",
        "reference_existence": "请人工核对文献来源；未找到可靠记录不等于文献不存在，请补充 DOI 或可核实出处。",
        "citation_metadata": "请按外部数据库记录逐字段核对并修正参考文献信息。",
        "ai_image": "请结合原始图像和实验记录人工复核，不要仅凭检测分数下结论。",
        "result_consistency": "请核对正文、摘要、结论和图表中的数值与实验设置，统一表述或补充口径说明。",
        "article_status": "请核对论文的发表状态及撤稿/关注声明，谨慎引用相关内容。",
    }
    return by_check.get(str(finding.get("check_id") or ""),
                        "请结合原文位置核对证据，确认后修正论文，或将本条标记为误报。")


def _copy_text(finding: dict, verdicts: list[dict], check_name: str) -> str:
    status = STATUS_LABELS.get(finding.get("status", ""), finding.get("status", ""))
    severity = SEVERITY_LABELS.get(finding.get("severity", ""), finding.get("severity", ""))
    lines = [
        f"【{status}｜{severity}】{finding.get('title', '')}",
        f"核查项：{check_name or finding.get('check_id', '')}",
        f"位置：{_finding_location_label(finding)}",
    ]
    if finding.get("message"):
        lines.append(f"问题说明：{finding['message']}")
    quote = (finding.get("location") or {}).get("quote")
    if quote:
        lines.append(f"原文摘录：{quote}")
    if finding.get("evidence"):
        lines.append("依据：")
        for evidence in finding["evidence"]:
            suffix = f"（{evidence.get('url')}）" if evidence.get("url") else ""
            lines.append(f"- {evidence.get('label', '')}：{evidence.get('text', '')}{suffix}")
    if finding.get("computation"):
        lines.append(f"计算/比对过程：{finding['computation']}")
    lines.append(f"修改建议：{_finding_suggestion(finding)}")
    if verdicts:
        latest = max(verdicts, key=lambda item: item.get("revision", 0))
        lines.append(
            f"人工核对结果：{DECISION_LABELS.get(latest.get('decision', ''), latest.get('decision', ''))}"
            f"（{latest.get('reviewer', '')}）：{latest.get('reason', '')}"
        )
    else:
        lines.append("人工核对结果：尚未人工复核")
    return "\n".join(lines)


def _finding_html(finding: dict, verdicts: list[dict], check_name: str = "") -> str:
    title = finding.get("title", "")
    severity = SEVERITY_LABELS.get(finding.get("severity", ""), finding.get("severity", ""))
    location = finding.get("location") or {}
    copy_text = _copy_text(finding, verdicts, check_name)
    tags = [f"<span class=\"tag\">{_e(severity)}</span>"]
    if check_name:
        tags.append(f"<span class=\"tag\">{_e(check_name)}</span>")
    tags.append(f"<span class=\"tag loc\">{_e(_finding_location_label(finding))}</span>")

    body = [
        "<div class=\"finding\">",
        f"<div class=\"finding-head\">{''.join(tags)}"
        f"<button class=\"copy\" type=\"button\" onclick=\"copyFinding(this)\" "
        f"data-copy=\"{_e(copy_text)}\">复制说明</button></div>",
        f"<h3>{_e(title)}</h3>",
        "<section class=\"card-section\"><h4>问题说明</h4>",
        f"<p>{_e(finding.get('message') or '系统未提供额外说明，请结合下方原文和依据核对。')}</p></section>",
    ]
    if location.get("quote") or finding.get("evidence"):
        body.append("<section class=\"card-section\"><h4>原文与依据</h4>")
        if location.get("quote"):
            body.append(f"<div class=\"quote\">{_e(location['quote'])}</div>")
        for evidence in finding.get("evidence", []):
            text = evidence.get("text") or ""
            line = f"<p class=\"muted\">{_e(evidence.get('label', ''))}：{_e(text)}"
            if evidence.get("url"):
                line += f"　<a href=\"{_e(evidence['url'])}\" target=\"_blank\" rel=\"noreferrer\">查看记录</a>"
            body.append(line + "</p>")
        body.append("</section>")
    if finding.get("computation"):
        body.append("<section class=\"card-section\"><h4>计算 / 比对过程</h4>"
                    f"<pre>{_e(finding['computation'])}</pre></section>")
    body.append("<section class=\"card-section suggestion\"><h4>修改建议</h4>"
                f"<p>{_e(_finding_suggestion(finding))}</p></section>")
    body.append("<section class=\"card-section\"><h4>人工核对结果</h4>")
    if verdicts:
        for verdict in verdicts:
            body.append(f"<div class=\"verdict\">人工复核：{_e(DECISION_LABELS.get(verdict.get('decision', ''), ''))}"
                        f"（{_e(verdict.get('reviewer', ''))}）{_e(verdict.get('reason', ''))}</div>")
    else:
        body.append("<p class=\"muted\">尚未人工复核。</p>")
    body.append("</section></div>")
    return "".join(body)


def _e(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)
