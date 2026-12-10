import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { CheckInfo, ReviewSummary } from "../types";
import { REVIEW_STATUS_LABEL, STATUS_META, STATUS_ORDER, formatDate } from "../lib/status";

type BatchStatus = "等待上传" | "上传中" | "已提交" | "失败";
type BatchItem = { file: File; status: BatchStatus; reviewId?: string; error?: string };

const HISTORY_LIMIT = 3;

export default function HomePage() {
  const [checks, setChecks] = useState<CheckInfo[]>([]);
  const [reviews, setReviews] = useState<ReviewSummary[] | null>(null);
  const [historyExpanded, setHistoryExpanded] = useState(false);
  const [files, setFiles] = useState<File[]>([]);
  const [batch, setBatch] = useState<BatchItem[] | null>(null);
  const [message, setMessage] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.checks().then(setChecks).catch((error) => setMessage(`无法连接后端：${error.message}`));
    api.reviews().then(setReviews).catch(() => setReviews([]));
  }, []);

  function resetFiles() {
    setFiles([]);
    setBatch(null);
    setMessage("");
    if (inputRef.current) inputRef.current.value = "";
  }

  function updateBatch(index: number, patch: Partial<BatchItem>) {
    setBatch((previous) =>
      previous ? previous.map((item, i) => (i === index ? { ...item, ...patch } : item)) : previous,
    );
  }

  // 先建立论文实体（同一文件会去重），再发起审查；重复上传同一篇时复用已解析结果。
  async function submitFile(file: File): Promise<{ review_id: string }> {
    const paper = await api.createPaper(file);
    return api.startPaperReview(paper.paper_id);
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (files.length === 0) return;
    setSubmitting(true);
    setMessage("");
    if (files.length === 1) {
      try {
        const { review_id } = await submitFile(files[0]);
        window.location.hash = `#/review/${review_id}`;
      } catch (error) {
        setMessage(`提交失败：${(error as Error).message}`);
      } finally {
        setSubmitting(false);
      }
      return;
    }

    setBatch(files.map((file) => ({ file, status: "等待上传" })));
    let succeeded = 0;
    for (let index = 0; index < files.length; index += 1) {
      updateBatch(index, { status: "上传中" });
      try {
        const { review_id } = await submitFile(files[index]);
        updateBatch(index, { status: "已提交", reviewId: review_id });
        succeeded += 1;
      } catch (error) {
        updateBatch(index, { status: "失败", error: (error as Error).message });
      }
    }
    setSubmitting(false);
    setMessage(succeeded === files.length
      ? `已提交 ${succeeded} 篇，审查在后台进行。`
      : `已提交 ${succeeded} 篇，${files.length - succeeded} 篇失败。`);
    api.reviews().then(setReviews).catch(() => undefined);
  }

  return (
    <main className="home">
      <h1>审查论文</h1>
      <p className="lead">
        上传 PDF 或 Word 文档，可以一次选择多篇。系统会核对参考文献、引用信息、编号、图片、实验结果和数值计算，
        并在原文中标出位置。
      </p>

      <form className="upload" onSubmit={submit}>
        <input
          ref={inputRef}
          type="file"
          accept=".pdf,.docx,.doc"
          multiple
          onChange={(event) => {
            setFiles(Array.from(event.target.files ?? []));
            setBatch(null);
            setMessage("");
          }}
        />
        <button className="primary" type="submit" disabled={files.length === 0 || submitting || batch !== null}>
          {submitting ? "正在提交……" : files.length > 1 ? `开始审查（${files.length} 篇）` : "开始审查"}
        </button>
        <span className={message.startsWith("提交失败") ? "error" : "muted"}>{message}</span>
      </form>

      {files.length > 0 && (
        <div className="file-list">
          {files.map((file, index) => (
            <div className="file-row" key={`${file.name}-${index}`}>
              <span className="file-name">{file.name}</span>
              <span className="muted">{formatSize(file.size)}</span>
              <button type="button" className="link" disabled={submitting}
                onClick={() => setFiles((previous) => previous.filter((_, i) => i !== index))}>
                移除
              </button>
            </div>
          ))}
        </div>
      )}

      {batch && (
        <section className="batch">
          <h2>批量审查</h2>
          <p className="muted">每篇论文在后台独立审查，点击“打开结果”查看详情。</p>
          {batch.map((item, index) => (
            <div className="batch-row" key={`${item.file.name}-${index}`}>
              <span className="file-name">{item.file.name}</span>
              <span className={`state ${item.status === "失败" ? "state-failed" : item.status === "已提交" ? "state-done" : "state-checking"}`}>
                {item.status}
              </span>
              {item.reviewId ? (
                <a href={`#/review/${item.reviewId}`}>打开结果</a>
              ) : (
                <span className="error">{item.error ?? ""}</span>
              )}
            </div>
          ))}
          <button type="button" className="button" onClick={resetFiles}>继续添加</button>
        </section>
      )}

      <section className="checks">
        {checks.map((check) => (
          <div className="check-card" key={check.id}>
            <strong>{check.name}</strong>
            <span>{check.description}</span>
          </div>
        ))}
      </section>

      <div className="section-head">
        <h2>审查记录</h2>
        {reviews !== null && reviews.length > HISTORY_LIMIT && (
          <button type="button" className="link" onClick={() => setHistoryExpanded((value) => !value)}>
            {historyExpanded ? "收起" : `展开全部（${reviews.length}）`}
          </button>
        )}
      </div>
      {reviews === null ? (
        <p className="muted">正在读取……</p>
      ) : reviews.length === 0 ? (
        <p className="muted">还没有审查记录，上传第一篇论文开始。</p>
      ) : (
        <div className="history">
          {(historyExpanded ? reviews : reviews.slice(0, HISTORY_LIMIT)).map((review) => (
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

function formatSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}
