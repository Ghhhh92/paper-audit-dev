import type { Status } from "../types";

export const STATUS_ORDER: Status[] = ["confirmed", "suspected", "to_verify", "advisory", "not_assessable"];

export const STATUS_META: Record<Status, { label: string; color: string; hint: string }> = {
  confirmed: { label: "确认问题", color: "#b42318", hint: "证据完整、判断确定" },
  suspected: { label: "疑似问题", color: "#b54708", hint: "依赖推断，需人工复核" },
  to_verify: { label: "待核实", color: "#3e4fb8", hint: "外部数据库没有找到可靠记录，不等于不存在" },
  advisory: { label: "提示", color: "#0e7c7b", hint: "不一定是错误，建议核对" },
  not_assessable: { label: "无法评估", color: "#6b7785", hint: "条件不满足或缺少外部服务" },
};

export const SEVERITY_LABEL: Record<string, string> = { major: "重要", minor: "一般", info: "信息" };

export const DECISION_LABEL: Record<string, string> = {
  confirmed: "确认问题成立",
  rejected: "误报",
  uncertain: "暂无法判断",
  exists: "人工核实存在",
  missing: "人工检索未找到",
};

export const MANUAL_STATUS_LABEL: Record<string, string> = {
  manual_exists: "人工核实存在",
  manual_missing: "人工检索未找到",
  manual_rejected: "人工判定误报",
  manual_confirmed: "人工确认问题",
  manual_uncertain: "人工暂无法判断",
};

export const REVIEW_STATUS_LABEL: Record<string, string> = {
  parsing: "解析中",
  checking: "核查中",
  done: "已完成",
  failed: "失败",
};

export function formatDate(value?: string): string {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN");
}
