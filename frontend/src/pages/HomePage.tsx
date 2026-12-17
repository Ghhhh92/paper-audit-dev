import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { CheckInfo, ReviewSummary } from "../types";
import { REVIEW_STATUS_LABEL, STATUS_META, STATUS_ORDER, formatDate } from "../lib/status";

type BatchStatus = "等待上传" | "上传中" | "已提交" | "失败";
type BatchItem = { file: File; status: BatchStatus; reviewId?: string; error?: string };

const HISTORY_LIMIT = 3;
const ACCEPTED_EXTENSIONS = [".pdf", ".docx", ".doc"];

function fileKey(file: File): string {
  return `${file.name}:${file.size}:${file.lastModified}`;
}

function isAcceptedFile(file: File): boolean {
  const name = file.name.toLowerCase();
  return ACCEPTED_EXTENSIONS.some((extension) => name.endsWith(extension));
}

export default function HomePage() {
  const [checks, setChecks] = useState<CheckInfo[]>([]);
  const [reviews, setReviews] = useState<ReviewSummary[] | null>(null);
  const [historyExpanded, setHistoryExpanded] = useState(false);
  const [files, setFiles] = useState<File[]>([]);
  const [batch, setBatch] = useState<BatchItem[] | null>(null);
  const [message, setMessage] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.checks().then(setChecks).catch((error) => setMessage(`无法连接后端：${error.message}`));
    api.reviews().then(setReviews).catch(() => setReviews([]));
  }, []);

  const hasActiveReview = reviews?.some((review) =>
    review.status === "parsing" || review.status === "checking") ?? false;

  useEffect(() => {
    if (!hasActiveReview) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "hidden") return;
      api.reviews().then(setReviews).catch(() => undefined);
    }, 1500);
    return () => window.clearInterval(timer);
  }, [hasActiveReview]);

  function resetFiles() {
    setFiles([]);
    setBatch(null);
    setMessage("");
    if (inputRef.current) inputRef.current.value = "";
  }

  // 追加文件而不是覆盖：拖入或再次选择文件时，保留已选文件并自动去重
  function appendFiles(incoming: File[]) {
    const supported = incoming.filter(isAcceptedFile);
    if (supported.length === 0) {
      if (inputRef.current) inputRef.current.value = "";
      return;
    }
    setFiles((previous) => {
      const seen = new Set(previous.map(fileKey));
      const next = [...previous];
      for (const file of supported) {
        const key = fileKey(file);
        if (!seen.has(key)) {
          seen.add(key);
          next.push(file);
        }
      }
      return next;
    });
    setBatch(null);
    setMessage("");
    if (inputRef.current) inputRef.current.value = "";
  }

  function handleFileInput(event: React.ChangeEvent<HTMLInputElement>) {
    appendFiles(Array.from(event.target.files ?? []));
  }

  function handleDragOver(event: React.DragEvent<HTMLDivElement>) {
    event.preventDefault();
    if (!submitting) setDragActive(true);
  }

  function handleDragLeave(event: React.DragEvent<HTMLDivElement>) {
    if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragActive(false);
  }

  function handleDrop(event: React.DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragActive(false);
    if (submitting) return;
    appendFiles(Array.from(event.dataTransfer.files ?? []));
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

    const submittingFiles = files;
    setBatch(submittingFiles.map((file) => ({ file, status: "等待上传" })));
    let succeeded = 0;
    for (let index = 0; index < submittingFiles.length; index += 1) {
      updateBatch(index, { status: "上传中" });
      try {
        const { review_id } = await submitFile(submittingFiles[index]);
        updateBatch(index, { status: "已提交", reviewId: review_id });
        succeeded += 1;
      } catch (error) {
        updateBatch(index, { status: "失败", error: (error as Error).message });
      }
    }
    setSubmitting(false);
    setFiles([]);
    if (inputRef.current) inputRef.current.value = "";
    setMessage(succeeded === submittingFiles.length
      ? `已提交 ${succeeded} 篇，审查在后台进行。`
      : `已提交 ${succeeded} 篇，${submittingFiles.length - succeeded} 篇失败。`);
    api.reviews().then(setReviews).catch(() => undefined);
  }

  async function clearHistory() {
    if (!window.confirm("确定清空全部审查历史记录吗？此操作不可恢复，正在审查中的记录会保留。")) return;
    setClearing(true);
    try {
      const { deleted, skipped } = await api.clearReviews();
      setReviews(await api.reviews());
      setMessage(skipped > 0
        ? `已清除 ${deleted} 条历史记录，${skipped} 条正在审查未清除。`
        : `已清除 ${deleted} 条历史记录。`);
    } catch (error) {
      setMessage(`清除失败：${(error as Error).message}`);
    } finally {
      setClearing(false);
    }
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
          className="file-input-hidden"
          type="file"
          accept=".pdf,.docx,.doc"
          multiple
          onChange={handleFileInput}
        />
        <div
          className={`dropzone ${dragActive ? "dragging" : ""}`}
          role="button"
          tabIndex={0}
          onClick={() => {
            if (!submitting) inputRef.current?.click();
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              if (!submitting) inputRef.current?.click();
            }
          }}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
        >
          <strong>{dragActive ? "松开即可添加文件" : "把 PDF 或 Word 拖到这里"}</strong>
          <span className="muted">
            或点击选择文件；支持一次选多篇，选完或拖入后仍可继续添加，不会覆盖已选文件
          </span>
          {files.length > 0 && <span className="dropzone-count">已选择 {files.length} 篇</span>}
        </div>
        <div className="upload-actions">
          {files.length > 0 && (
            <button
              type="button"
              className="button"
              disabled={submitting}
              onClick={() => inputRef.current?.click()}
            >
              继续添加文件
            </button>
          )}
          <button className="primary" type="submit" disabled={files.length === 0 || submitting || batch !== null}>
            {submitting ? "正在提交……" : files.length > 1 ? `开始审查（${files.length} 篇）` : "开始审查"}
          </button>
          <span className={message.startsWith("提交失败") || message.startsWith("清除失败") ? "error" : "muted"}>{message}</span>
        </div>
      </form>

      {files.length > 0 && (
        <div className="file-list">
          {files.map((file, index) => (
            <div className="file-row" key={`${fileKey(file)}-${index}`}>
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
        <div className="section-actions">
          {reviews !== null && reviews.length > HISTORY_LIMIT && (
            <button type="button" className="link" onClick={() => setHistoryExpanded((value) => !value)}>
              {historyExpanded ? "收起" : `展开全部（${reviews.length}）`}
            </button>
          )}
          {reviews !== null && reviews.length > 0 && (
            <button type="button" className="link danger" disabled={clearing} onClick={clearHistory}>
              {clearing ? "正在清除……" : "清空历史记录"}
            </button>
          )}
        </div>
      </div>
      {reviews === null ? (
        <p className="muted">正在读取……</p>
      ) : reviews.length === 0 ? (
        <p className="muted">还没有审查记录，上传第一篇论文开始。</p>
      ) : (
        <div className="history">
          {(historyExpanded ? reviews : reviews.slice(0, HISTORY_LIMIT)).map((review) => {
            const active = review.status === "parsing" || review.status === "checking";
            const percent = Math.max(0, Math.min(100, review.progress ?? 0));
            const totalChecks = review.total_checks ?? 0;
            const completedChecks = review.completed_checks ?? 0;
            return (
              <a className="history-row" href={`#/review/${review.review_id}`} key={review.review_id}>
                <span className="history-name">{review.filename}</span>
                <span className="muted">{formatDate(review.created_at)}</span>
                <span className={`state state-${review.status}`}>
                  {REVIEW_STATUS_LABEL[review.status] ?? review.status}{active ? ` ${percent}%` : ""}
                </span>
                {active ? (
                  <span className="history-progress">
                    <span className="history-progress-text">
                      {review.progress_message || (review.status === "parsing" ? "正在解析文档" : "正在运行核查项")}
                    </span>
                    {review.status === "checking" && totalChecks > 0 && (
                      <span className="history-progress-meta">已完成 {completedChecks}/{totalChecks} 项</span>
                    )}
                    <span className="history-progress-bar" aria-hidden="true">
                      <span style={{ width: `${percent}%` }} />
                    </span>
                  </span>
                ) : (
                  <span className="history-counts">
                    {STATUS_ORDER.filter((status) => review.counts?.[status]).map((status) => (
                      <span key={status} style={{ color: STATUS_META[status].color }}>
                        {STATUS_META[status].label} {review.counts[status]}
                      </span>
                    ))}
                  </span>
                )}
              </a>
            );
          })}
        </div>
      )}
    </main>
  );
}

function formatSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}