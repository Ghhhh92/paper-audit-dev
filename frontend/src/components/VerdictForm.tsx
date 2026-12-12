import { useState } from "react";
import { api } from "../api";
import type { Decision, Finding, Verdict } from "../types";
import { DECISION_LABEL } from "../lib/status";

interface Props {
  reviewId: string;
  finding: Finding;
  revision: number;
  verdicts: Verdict[];
  onSaved: (revision: number, verdicts: Verdict[]) => void;
}

export default function VerdictForm({ reviewId, finding, revision, verdicts, onSaved }: Props) {
  const [reason, setReason] = useState("");
  const [reviewer, setReviewer] = useState(() => localStorage.getItem("pa-reviewer") ?? "");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const mine = verdicts.filter((verdict) => verdict.finding_id === finding.id);
  const existenceQuestion = Boolean(finding.ref_label)
    && (finding.status === "not_assessable" || finding.status === "to_verify");
  const decisions: Decision[] = existenceQuestion
    ? ["exists", "missing", "uncertain"]
    : ["confirmed", "rejected", "uncertain"];
  const decisionHint = existenceQuestion
    ? "“核实存在”表示您已打开可靠书目或原文记录；“检索未找到”不等于证明文献不存在。"
    : "";

  async function save(decision: Decision) {
    if (!reason.trim() || !reviewer.trim()) {
      setMessage("请填写复核理由和复核人");
      return;
    }
    setBusy(true);
    setMessage("正在保存……");
    try {
      const data = await api.addVerdict(reviewId, finding.id, {
        decision,
        reason: reason.trim(),
        reviewer: reviewer.trim(),
        expected_revision: revision,
      });
      localStorage.setItem("pa-reviewer", reviewer.trim());
      setReason("");
      setMessage("已保存");
      onSaved(data.verdict_revision, data.verdicts);
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="verdict">
      <h3>人工复核</h3>
      {decisionHint && <p className="muted verdict-hint">{decisionHint}</p>}
      {mine.map((verdict) => (
        <p className="verdict-item" key={verdict.revision}>
          <strong>{DECISION_LABEL[verdict.decision] ?? verdict.decision}</strong>
          <span>
            {verdict.reviewer}：{verdict.reason}
          </span>
        </p>
      ))}
      <div className="verdict-form">
        <input value={reason} onChange={(event) => setReason(event.target.value)} placeholder="复核理由（必填）" maxLength={1000} />
        <input value={reviewer} onChange={(event) => setReviewer(event.target.value)} placeholder="复核人" maxLength={64} />
        {decisions.map((decision) => (
          <button key={decision} type="button" disabled={busy} onClick={() => save(decision)}>
            {DECISION_LABEL[decision]}
          </button>
        ))}
      </div>
      {message && <p className="muted">{message}</p>}
    </section>
  );
}
