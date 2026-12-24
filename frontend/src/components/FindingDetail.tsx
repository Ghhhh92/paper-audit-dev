import { useEffect, useState } from "react";
import type { BBox, Finding, ReviewResult, Verdict } from "../types";
import { DECISION_LABEL, SEVERITY_LABEL, STATUS_META, formatDate } from "../lib/status";
import {
  buildFindingCopyText,
  copyText,
  findingLocationLabel,
  findingSuggestion,
  latestFindingVerdict,
} from "../lib/finding";
import VerdictForm from "./VerdictForm";

interface Props {
  review: ReviewResult;
  finding: Finding;
  checkName?: string;
  onSaved: (revision: number, verdicts: Verdict[]) => void;
  onLocate: (page: number, bbox?: BBox) => void;
}

function isLlmInvalid(finding: Finding): boolean {
  const review = finding.details?.llm_review as { verdict?: string } | null | undefined;
  return review?.verdict === "invalid";
}

export default function FindingDetail({ review, finding, checkName, onSaved, onLocate }: Props) {
  const meta = STATUS_META[finding.status];
  const latest = latestFindingVerdict(review.verdicts, finding.id);
  const locationLabel = findingLocationLabel(finding, checkName);
  const suggestion = findingSuggestion(finding);
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState("");

  useEffect(() => {
    setCopied(false);
    setCopyError("");
  }, [finding.id]);

  async function handleCopy() {
    const ok = await copyText(buildFindingCopyText(finding, checkName || finding.check_id, latest));
    if (ok) {
      setCopied(true);
      setCopyError("");
      window.setTimeout(() => setCopied(false), 2200);
    } else {
      setCopied(false);
      setCopyError("复制失败，请手动选择文字复制");
    }
  }

  return (
    <article className="detail evidence-card">
      <div className="detail-head">
        <span className="tag" style={{ background: meta.color }}>{meta.label}</span>
        <span className="tag light">{SEVERITY_LABEL[finding.severity] ?? finding.severity}</span>
        {checkName && <span className="tag light">{checkName}</span>}
        <span className="location-tag">{locationLabel}</span>
        {isLlmInvalid(finding) && <span className="llm-badge">复核：可能误报</span>}
        <div className="detail-actions">
          {finding.location && (
            <button
              type="button"
              className="link"
              onClick={() => onLocate(finding.location!.page, finding.location!.bboxes[0])}
            >
              在 PDF 中定位
            </button>
          )}
          <button type="button" className="button copy-button" onClick={handleCopy}>
            {copied ? "已复制" : "复制说明"}
          </button>
        </div>
      </div>
      {copyError && <p className="error copy-error">{copyError}</p>}
      <h2>{finding.title}</h2>

      <div className="evidence-sections">
        <section className="evidence-section">
          <h3>问题说明</h3>
          <p>{finding.message || "系统未提供额外说明，请结合下方原文和依据核对。"}</p>
        </section>

        {(finding.location?.quote || finding.evidence.length > 0) && (
          <section className="evidence-section">
            <h3>原文与依据</h3>
            {finding.location?.quote && <blockquote>{finding.location.quote}</blockquote>}
            {finding.evidence.map((evidence, index) => (
              <div className="evidence-item" key={index}>
                <p className="evidence">
                  <span className="muted">{evidence.label}：</span>
                  {evidence.text}
                  {evidence.url && (
                    <>
                      {" "}
                      <a href={evidence.url} target="_blank" rel="noreferrer">查看记录</a>
                    </>
                  )}
                </p>
                {evidence.location?.page && (
                  <button
                    type="button"
                    className="link evidence-locate"
                    onClick={() => onLocate(evidence.location!.page, evidence.location!.bboxes[0])}
                  >
                    定位依据（第 {evidence.location.page} 页）
                  </button>
                )}
              </div>
            ))}
          </section>
        )}

        {finding.computation && (
          <section className="evidence-section">
            <h3>计算 / 比对过程</h3>
            <pre>{finding.computation}</pre>
          </section>
        )}

        <section className="evidence-section suggestion-section">
          <h3>修改建议</h3>
          <p>{suggestion}</p>
        </section>

        <section className="evidence-section">
          <h3>人工核对结果</h3>
          {latest ? (
            <p className="verdict-summary">
              <strong>{DECISION_LABEL[latest.decision] ?? latest.decision}</strong>
              <span>
                {latest.reviewer}，{formatDate(latest.created_at)}：{latest.reason}
              </span>
            </p>
          ) : (
            <p className="muted">尚未人工复核。</p>
          )}
        </section>
      </div>

      <VerdictForm
        reviewId={review.review_id}
        finding={finding}
        revision={review.verdict_revision}
        verdicts={review.verdicts}
        onSaved={onSaved}
      />
    </article>
  );
}