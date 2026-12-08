import { useEffect, useState } from "react";
import { api } from "../api";
import type { CheckInfo, ReviewSummary } from "../types";
import { REVIEW_STATUS_LABEL, STATUS_META, STATUS_ORDER, formatDate } from "../lib/status";

export default function HomePage() {
  const [checks, setChecks] = useState<CheckInfo[]>([]);
  const [reviews, setReviews] = useState<ReviewSummary[] | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [message, setMessage] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    api.checks().then(setChecks).catch((error) => setMessage(`无法连接后端：${error.message}`));
    api.reviews().then(setReviews).catch(() => setReviews([]));
  }, []);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!file) return;
    setSubmitting(true);
    setMessage("正在上传……");
    try {
      const { review_id } = await api.startReview(file);
      window.location.hash = `#/review/${review_id}`;
    } catch (error) {
      setMessage(`提交失败：${(error as Error).message}`);
      setSubmitting(false);
    }
  }

  return (
    <main className="home">
      <h1>审查一篇论文</h1>
      <p className="lead">
        上传 PDF 或 Word 文档，系统会核对参考文献、引用信息、编号、图片、实验结果和数值计算，并在原文中标出位置。
      </p>

      <form className="upload" onSubmit={submit}>
        <input
          type="file"
          accept=".pdf,.docx,.doc"
          onChange={(event) => setFile(event.target.files?.[0] ?? null)}
        />
        <button className="primary" type="submit" disabled={!file || submitting}>
          {submitting ? "正在上传……" : "开始审查"}
        </button>
        <span className={message.startsWith("提交失败") ? "error" : "muted"}>{message}</span>
      </form>

      <section className="checks">
        {checks.map((check) => (
          <div className="check-card" key={check.id}>
            <strong>{check.name}</strong>
            <span>{check.description}</span>
          </div>
        ))}
      </section>

      <h2>审查记录</h2>
      {reviews === null ? (
        <p className="muted">正在读取……</p>
      ) : reviews.length === 0 ? (
        <p className="muted">还没有审查记录，上传第一篇论文开始。</p>
      ) : (
        <div className="history">
          {reviews.map((review) => (
            <a className="history-row" href={`#/review/${review.review_id}`} key={review.review_id}>
              <span className="history-name">{review.filename}</span>
              <span className="muted">{formatDate(review.created_at)}</span>
              <span className={`state state-${review.status}`}>
                {REVIEW_STATUS_LABEL[review.status] ?? review.status}
              </span>
              <span className="history-counts">
                {STATUS_ORDER.filter((status) => review.counts?.[status]).map((status) => (
                  <span key={status} style={{ color: STATUS_META[status].color }}>
                    {STATUS_META[status].label} {review.counts[status]}
                  </span>
                ))}
              </span>
            </a>
          ))}
        </div>
      )}
    </main>
  );
}
