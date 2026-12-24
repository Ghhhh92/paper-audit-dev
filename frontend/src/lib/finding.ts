import type { Finding, Verdict } from "../types";
import { DECISION_LABEL, SEVERITY_LABEL, STATUS_META, formatDate } from "./status";

export function latestFindingVerdict(verdicts: Verdict[], findingId: string): Verdict | null {
  let latest: Verdict | null = null;
  for (const verdict of verdicts) {
    if (verdict.finding_id !== findingId) continue;
    if (!latest || verdict.revision > latest.revision) latest = verdict;
  }
  return latest;
}

/** 生成给人看的简短位置标签，例如「表 1 · 第 5 页」「参考文献 [5] · 第 8 页」。 */
export function findingLocationLabel(finding: Finding, checkName?: string): string {
  const parts: string[] = [];
  const title = finding.title || "";
  const evidenceLabels = (finding.evidence ?? []).map((item) => item.label || "");
  const haystack = [title, ...evidenceLabels].join(" ");

  if (finding.ref_label) {
    parts.push(`参考文献 [${finding.ref_label}]`);
  } else {
    const reference = title.match(/参考文献\s*\[?([^\]\s，。]+)\]?/);
    const table = haystack.match(/表\s*([A-Za-z]?\d+(?:[-.]\d+)*)/);
    const figure = haystack.match(/图\s*([A-Za-z]?\d+(?:[-.]\d+)*)/);
    const equation = haystack.match(/公式\s*[（(]?([A-Za-z]?\d+(?:[-.]\d+)*)/);
    const section = ["摘要", "结论", "结果", "正文"].find((word) => title.includes(word));

    if (reference) parts.push(`参考文献 [${reference[1]}]`);
    else if (finding.check_id === "result_consistency") {
      // 正文-表格比对类问题的 location 是正文句子，不是表格所在页；避免把“表 1”和句子页码拼在一起造成误导
      parts.push(section || "实验表述");
    } else if (table) parts.push(`表 ${table[1]}`);
    else if (figure) parts.push(`图 ${figure[1]}`);
    else if (equation) parts.push(`公式 (${equation[1]})`);
    else if (section) parts.push(section);
    else if (checkName) parts.push(checkName);
  }

  if (finding.location?.page) parts.push(`第 ${finding.location.page} 页`);
  return parts.length > 0 ? parts.join(" · ") : "未定位位置";
}

/** 按问题类型给出下一步修改建议，避免报告只指出错误却不告诉作者怎么做。 */
export function findingSuggestion(finding: Finding): string {
  if (finding.status === "not_assessable") {
    return "该条缺少自动核查所需条件，请人工核对论文中的对应信息。";
  }
  switch (finding.reason_code) {
    case "figure_number_missing":
    case "subfigure_missing":
    case "table_number_missing":
    case "equation_number_missing":
      return "请核对正文引用编号与图表/公式的实际编号，修正引用，或补充对应的图表、子图和公式。";
    case "figure_not_mentioned":
    case "table_not_mentioned":
      return "请确认该图表是否需要在正文中引用；需要时补充交叉引用，不需要时说明保留原因。";
    case "citation_number_missing":
    case "reference_not_cited":
      return "请核对正文引用编号与参考文献表，补齐缺失条目或删除未被引用的文献。";
    case "not_found":
    case "doi_not_found":
    case "weak_match":
    case "doi_mismatch":
    case "reference_retracted":
      return "请对照出版社、数据库或原文记录核对文献是否真实存在、DOI 是否指向该文献；查不到时补充可核实的出处或替换来源。";
    case "metadata_mismatch":
      return "请按外部数据库记录核对题名、作者、年份、发表来源、卷期页码或 DOI，并在参考文献表中修正。";
    case "ratio_mismatch":
    case "sum_mismatch":
    case "change_mismatch":
    case "relative_vs_pp_mixup":
    case "pp_written_as_percent":
    case "table_total_mismatch":
    case "value_out_of_bounds":
      return "请按原文数据重新计算并修正正文或表格中的数值，同时确认分母、单位和舍入口径一致。";
    case "text_table_mismatch":
    case "text_claim_mismatch":
    case "superlative_contradicted":
      return "请核对摘要、正文、结论与图表中的实验设置和数值，统一表述；如口径不同，请补充说明差异原因。";
    case "ai_generated_suspected":
      return "请结合原始图像和实验记录人工复核该图，必要时提供原始图像或替换为可追溯来源的图片。";
    case "article_retracted":
    case "article_expression_of_concern":
    case "article_status_unknown":
      return "请核对论文的正式发表状态及撤稿/关注声明，引用和结论表述需谨慎处理。";
    default:
      break;
  }
  switch (finding.check_id) {
    case "numbering":
      return "请核对正文中的图、表、公式和参考文献编号，修正引用或补充对应对象。";
    case "numeric_accuracy":
      return "请按原文数据重新计算并修正数值，确保计算过程、单位和舍入口径一致。";
    case "reference_existence":
      return "请人工核对文献来源；未找到可靠记录不等于文献不存在，请补充 DOI 或可核实出处。";
    case "citation_metadata":
      return "请按外部数据库记录逐字段核对并修正参考文献信息。";
    case "ai_image":
      return "请结合原始图像和实验记录人工复核，不要仅凭检测分数下结论。";
    case "result_consistency":
      return "请核对正文、摘要、结论和图表中的数值与实验设置，统一表述或补充口径说明。";
    case "article_status":
      return "请核对论文的发表状态及撤稿/关注声明，谨慎引用相关内容。";
    default:
      return "请结合原文位置核对证据，确认后修正论文，或将本条标记为误报。";
  }
}

/** 生成可粘贴到邮件、群聊或审稿意见里的纯文本说明。 */
export function buildFindingCopyText(
  finding: Finding,
  checkName: string,
  latestVerdict: Verdict | null,
): string {
  const meta = STATUS_META[finding.status];
  const severity = SEVERITY_LABEL[finding.severity] ?? finding.severity;
  const lines: string[] = [
    `【${meta.label}｜${severity}】${finding.title}`,
    `核查项：${checkName || finding.check_id}`,
    `位置：${findingLocationLabel(finding, checkName)}`,
  ];
  if (finding.message) lines.push(`问题说明：${finding.message}`);
  if (finding.location?.quote) lines.push(`原文摘录：${finding.location.quote}`);
  if (finding.evidence.length > 0) {
    lines.push("依据：");
    for (const evidence of finding.evidence) {
      const suffix = evidence.url ? `（${evidence.url}）` : "";
      lines.push(`- ${evidence.label}：${evidence.text || ""}${suffix}`);
    }
  }
  if (finding.computation) lines.push(`计算/比对过程：${finding.computation}`);
  lines.push(`修改建议：${findingSuggestion(finding)}`);
  if (latestVerdict) {
    lines.push(
      `人工核对结果：${DECISION_LABEL[latestVerdict.decision] ?? latestVerdict.decision}`
      + `（${latestVerdict.reviewer}，${formatDate(latestVerdict.created_at)}）`
      + (latestVerdict.reason ? `：${latestVerdict.reason}` : ""),
    );
  } else {
    lines.push("人工核对结果：尚未人工复核");
  }
  return lines.join("\n");
}

export async function copyText(text: string): Promise<boolean> {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // 非安全上下文或浏览器拒绝时退回 textarea 复制
    }
  }
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.select();
  try {
    return document.execCommand("copy");
  } finally {
    document.body.removeChild(textarea);
  }
}