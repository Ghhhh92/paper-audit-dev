import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, subscribeEvents } from "../api";
import type { BBox, CheckRun, Finding, ReviewDoc, ReviewResult, Status, Verdict } from "../types";
import { DECISION_LABEL, SEVERITY_LABEL, STATUS_META, STATUS_ORDER, formatDate } from "../lib/status";
import FigureWall from "../components/FigureWall";
import PageViewer from "../components/PageViewer";
import type { ScrollTarget } from "../components/PdfViewer";
import ReferencesTable from "../components/ReferencesTable";
import VerdictForm from "../components/VerdictForm";

// pdfjs 体积较大：只在打开“原文 PDF”标签时加载，首屏不再下载阅读器代码
const PdfViewer = lazy(() => import("../components/PdfViewer"));

// 大模型复核只做“可能误报”标记，不改变结论；疑似问题仍然保留，避免模型误判把真问题藏起来
function isLlmInvalid(finding: Finding): boolean {
  const review = finding.details?.llm_review as { verdict?: string } | null | undefined;
  return review?.verdict === "invalid";
}

export default function ReviewPage({ reviewId }: { reviewId: string }) {
  const [review, setReview] = useState<ReviewResult | null>(null);
  const [doc, setDoc] = useState<ReviewDoc | null>(null);
  const [error, setError] = useState("");
  const [progressMessage, setProgressMessage] = useState("正在读取审查结果……");
  const [progressPercent, setProgressPercent] = useState(0);
  const eventsSinceRef = useRef(0);
  const initialCursorSetRef = useRef(false);
  const [tab, setTab] = useState<"findings" | "pdf" | "figures" | "references" | "info">("findings");
  const [statusFilter, setStatusFilter] = useState<Set<Status>>(new Set(STATUS_ORDER));
  const [checkFilter, setCheckFilter] = useState<string | null>(null);
  const [llmOnly, setLlmOnly] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [pdfTarget, setPdfTarget] = useState<ScrollTarget | null>(null);
  const [pdfMounted, setPdfMounted] = useState(false);
  const [rerunOpen, setRerunOpen] = useState(false);
  const [rerunChecks, setRerunChecks] = useState<Set<string>>(new Set());
  const [rerunBusy, setRerunBusy] = useState(false);
  const [rerunError, setRerunError] = useState("");

  const load = useCallback(async () => {
    try {
      const result = await api.review(reviewId);
      if (!initialCursorSetRef.current) {
        eventsSinceRef.current = result.events_seq ?? 0;
        initialCursorSetRef.current = true;
      }
      setReview(result);
      if (typeof result.progress === "number") setProgressPercent(result.progress);
      else if (result.status === "done") setProgressPercent(100);
      if (result.progress_message) setProgressMessage(result.progress_message);
      else if (result.status === "done") setProgressMessage("审查完成");
      if (result.status === "done" || result.status === "failed") {
        api.doc(reviewId).then(setDoc).catch(() => undefined);
      }
    } catch (err) {
      setError((err as Error).message);
    }
  }, [reviewId]);

  useEffect(() => {
    setReview(null);
    setDoc(null);
    setSelectedId(null);
    setError("");
    setProgressMessage("正在读取审查结果……");
    setProgressPercent(0);
    eventsSinceRef.current = 0;
    initialCursorSetRef.current = false;
    setRerunOpen(false);
    setRerunBusy(false);
    setRerunError("");
    load();
  }, [load]);

  const activeReview = !!review && review.status !== "done" && review.status !== "failed";

  useEffect(() => {
    if (!activeReview) return;
    setProgressMessage("正在连接审查任务……");
    return subscribeEvents(reviewId, (event) => {
      if (typeof event.seq === "number") {
        // 浏览器自动重连或刷新后可能重放旧事件：只处理游标之后的新事件，避免进度倒退
        if (event.seq < eventsSinceRef.current) return;
        eventsSinceRef.current = event.seq + 1;
      }
      const syncProgress = () => {
        if (typeof event.message === "string" && event.message) setProgressMessage(event.message);
        if (typeof event.progress === "number") setProgressPercent(event.progress);
        if (typeof event.status !== "string" && typeof event.progress !== "number"
          && typeof event.message !== "string" && typeof event.completed_checks !== "number"
          && typeof event.total_checks !== "number") return;
        setReview((previous) => {
          if (!previous) return previous;
          return {
            ...previous,
            status: typeof event.status === "string" ? event.status : previous.status,
            progress: typeof event.progress === "number" ? event.progress : previous.progress,
            progress_message: typeof event.message === "string" ? event.message : previous.progress_message,
            stage: typeof event.stage === "string" ? event.stage : previous.stage,
            completed_checks: typeof event.completed_checks === "number"
              ? event.completed_checks : previous.completed_checks,
            total_checks: typeof event.total_checks === "number" ? event.total_checks : previous.total_checks,
          };
        });
      };
      if (event.type === "progress") syncProgress();
      if (event.type === "status") {
        if (typeof event.message === "string" && event.message) setProgressMessage(event.message);
        if (typeof event.progress === "number") setProgressPercent(event.progress);
        syncProgress();
      }
      if (event.type === "parsed") {
        setProgressMessage(`已解析 ${event.pages} 页、${event.references} 条参考文献、${event.figures} 张图、${event.tables} 张表，正在核查……`);
      }
      if (event.type === "check_start") {
        syncProgress();
      }
      if (event.type === "check_done") {
        const check = event.check as CheckRun;
        if (typeof event.message === "string" && event.message) setProgressMessage(event.message);
        else setProgressMessage(`已完成：${check.name}`);
        if (typeof event.progress === "number") setProgressPercent(event.progress);
        const updateMeta = (previous: ReviewResult | null) => previous ? {
          ...previous,
          completed_checks: typeof event.completed_checks === "number"
            ? event.completed_checks : previous.completed_checks,
          total_checks: typeof event.total_checks === "number" ? event.total_checks : previous.total_checks,
        } : previous;
        setReview(updateMeta);
        load();
      }
      if (event.type === "check_failed") {
        const check = event.check as CheckRun;
        if (typeof event.message === "string" && event.message) setProgressMessage(event.message);
        else setProgressMessage(`核查项「${check.name}」出错，继续执行其他项……`);
        if (typeof event.progress === "number") setProgressPercent(event.progress);
        const updateMeta = (previous: ReviewResult | null) => previous ? {
          ...previous,
          completed_checks: typeof event.completed_checks === "number"
            ? event.completed_checks : previous.completed_checks,
          total_checks: typeof event.total_checks === "number" ? event.total_checks : previous.total_checks,
        } : previous;
        setReview(updateMeta);
        load();
      }
      if (event.type === "stage") syncProgress();
      if (event.type === "done") {
        setProgressPercent(100);
        setProgressMessage("审查完成");
        load();
      }
      if (event.type === "failed") {
        setProgressMessage(`审查失败：${String(event.error ?? "未知错误")}`);
        load();
      }
    }, eventsSinceRef.current);
  }, [reviewId, activeReview, load]);

  const ordered = useMemo(() => {
    if (!review) return [];
    return STATUS_ORDER.flatMap((status) => review.findings.filter((finding) => finding.status === status));
  }, [review]);
  const visible = useMemo(() => ordered.filter((finding) =>
    statusFilter.has(finding.status) && (!checkFilter || finding.check_id === checkFilter)
    && (!llmOnly || isLlmInvalid(finding))),
    [ordered, statusFilter, checkFilter, llmOnly]);
  const llmInvalidCount = useMemo(() => ordered.filter(isLlmInvalid).length, [ordered]);
  const articleAlert = review?.findings.find(
    (finding) => finding.check_id === "article_status" && finding.severity === "major"
      && (finding.status === "confirmed" || finding.status === "suspected"),
  );
  const latestVerdicts = useMemo(() => {
    const latest = new Map<string, Verdict>();
    for (const verdict of review?.verdicts ?? []) {
      const previous = latest.get(verdict.finding_id);
      if (!previous || verdict.revision > previous.revision) latest.set(verdict.finding_id, verdict);
    }
    return latest;
  }, [review?.verdicts]);

  useEffect(() => {
    // 切换筛选后，原来选中的问题可能已经被隐藏：自动选中当前列表第一条
    if (visible.length === 0) {
      setSelectedId(null);
      return;
    }
    if (!selectedId || !visible.some((finding) => finding.id === selectedId)) {
      setSelectedId(visible[0].id);
    }
  }, [visible, selectedId]);

  if (error) {
    return (
      <main className="centered">
        <h1>无法打开这次审查</h1>
        <p className="error">{error}</p>
        <a href="#/">返回首页</a>
      </main>
    );
  }
  if (!review) {
    return <main className="centered muted">正在读取审查结果……</main>;
  }

  const finished = review.status === "done" || review.status === "failed";
  const selected = review.findings.find((finding) => finding.id === selectedId) ?? null;

  const locateInPdf = (page: number, bbox?: BBox) => {
    setPdfTarget({ page, bbox, nonce: Date.now() });
    setPdfMounted(true);
    setTab("pdf");
  };

  const openRerun = () => {
    setRerunChecks(new Set(review.checks.map((check) => check.check_id)));
    setRerunError("");
    setRerunOpen(true);
  };

  const startRerun = async () => {
    if (!review.paper_id) return;
    setRerunBusy(true);
    setRerunError("");
    try {
      const { review_id } = await api.startPaperReview(review.paper_id, [...rerunChecks]);
      window.location.hash = `#/review/${review_id}`;
    } catch (err) {
      setRerunError((err as Error).message);
      setRerunBusy(false);
    }
  };

  const toggleRerunCheck = (checkId: string) => {
    setRerunChecks((previous) => {
      const next = new Set(previous);
      if (next.has(checkId)) next.delete(checkId);
      else next.add(checkId);
      return next;
    });
  };

  const toggleStatus = (status: Status) => {
    // 点击某种结论 = 只看这种结论；再点一次恢复全部（之前是“点一下取消该状态”，容易被理解成反向操作）
    setStatusFilter((previous) => {
      if (previous.size === 1 && previous.has(status)) return new Set(STATUS_ORDER);
      return new Set([status]);
    });
  };

  return (
    <main className="review">
      <header className="review-head">
        <div>
          <h1>{doc?.title || review.filename}</h1>
          <p className="muted">
            {review.filename}，{formatDate(review.created_at)} 提交
            {doc ? `，共 ${doc.page_count} 页` : ""}
          </p>
        </div>
        <div className="review-actions">
          <a className="button" href="#/">＋ 新建审查</a>
          {finished && (
            <>
              {review.paper_id && (
                <button type="button" className="button" onClick={openRerun}>重新审查</button>
              )}
              <a className="button" href={api.reportUrl(review.review_id)} target="_blank" rel="noreferrer">HTML 报告</a>
              <a className="button" href={api.reportUrl(review.review_id, "pdf")}>PDF 报告</a>
              <a className="button" href={api.reportUrl(review.review_id, "json")}>导出 JSON</a>
            </>
          )}
        </div>
      </header>

      {rerunOpen && review.paper_id && (
        <section className="panel rerun">
          <h2>重新审查</h2>
          <p className="muted">复用已解析的文档，只重新运行勾选的核查项。</p>
          <div className="rerun-checks">
            {review.checks.map((check) => (
              <label key={check.check_id}>
                <input
                  type="checkbox"
                  checked={rerunChecks.has(check.check_id)}
                  onChange={() => toggleRerunCheck(check.check_id)}
                />
                {check.name}
              </label>
            ))}
          </div>
          {rerunError && <p className="error">{rerunError}</p>}
          <div className="rerun-actions">
            <button
              type="button"
              className="primary"
              disabled={rerunBusy || rerunChecks.size === 0}
              onClick={startRerun}
            >
              {rerunBusy ? "正在提交……" : "开始重新审查"}
            </button>
            <button type="button" className="button" onClick={() => setRerunOpen(false)}>取消</button>
          </div>
        </section>
      )}

      {!finished ? (
        <section className="progress">
          <div className="progress-head">
            <span className="progress-action">{progressMessage || review.progress_message || "正在处理……"}</span>
            <strong className="progress-percent">
              {Math.max(0, Math.min(100, progressPercent))}%
            </strong>
          </div>
          <div
            className="progress-bar"
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.max(0, Math.min(100, progressPercent))}
          >
            <span style={{ width: `${Math.max(0, Math.min(100, progressPercent))}%` }} />
          </div>
          <p className="muted progress-count">
            {review.total_checks
              ? `已完成 ${review.completed_checks ?? review.checks.length} / ${review.total_checks} 个核查项`
              : `已完成 ${review.completed_checks ?? review.checks.length} 个核查项`}
          </p>
        </section>
      ) : review.status === "failed" ? (
        <section className="panel error-panel">
          <h2>审查失败</h2>
          <p>{review.error}</p>
        </section>
      ) : (
        <>
          {articleAlert && (
            <section className="article-status-alert" role="alert">
              <strong>{articleAlert.title}</strong>
              <span>{articleAlert.message}</span>
            </section>
          )}
          <div className="status-strip" role="group" aria-label="按结论类型筛选">
            {STATUS_ORDER.map((status) => (
              <button
                key={status}
                type="button"
                className="status-chip"
                aria-pressed={statusFilter.has(status)}
                disabled={!review.counts[status]}
                style={{ ["--chip-color" as string]: STATUS_META[status].color }}
                title={STATUS_META[status].hint}
                onClick={() => toggleStatus(status)}
              >
                {STATUS_META[status].label}
                <strong>{review.counts[status] ?? 0}</strong>
              </button>
            ))}
          </div>

          <nav className="tabs">
            <button type="button" className={tab === "findings" ? "current" : ""} onClick={() => setTab("findings")}>
              发现项 {review.findings.length}
            </button>
            <button
              type="button"
              className={tab === "pdf" ? "current" : ""}
              onClick={() => {
                setPdfMounted(true);
                setTab("pdf");
              }}
            >
              原文 PDF
            </button>
            <button type="button" className={tab === "figures" ? "current" : ""} onClick={() => setTab("figures")}>
              图表 {doc ? doc.figures.length : ""}
            </button>
            <button type="button" className={tab === "references" ? "current" : ""} onClick={() => setTab("references")}>
              参考文献 {doc ? doc.references.length : ""}
            </button>
            <button type="button" className={tab === "info" ? "current" : ""} onClick={() => setTab("info")}>
              审查信息
            </button>
          </nav>

          {tab === "findings" && (
            <div className="workbench">
              <nav className="rail" aria-label="按核查项筛选">
                {llmInvalidCount > 0 && (
                  <label className="rail-filter">
                    <input type="checkbox" checked={llmOnly}
                      onChange={(event) => setLlmOnly(event.target.checked)} />
                    <span>只看复核可能误报</span>
                    <span className="rail-count">{llmInvalidCount}</span>
                  </label>
                )}
                <RailItem
                  label="全部核查项"
                  count={ordered.filter((finding) => statusFilter.has(finding.status)).length}
                  current={checkFilter === null}
                  onClick={() => setCheckFilter(null)}
                />
                {review.checks.map((check) => (
                  <RailItem
                    key={check.check_id}
                    label={check.name}
                    note={check.status === "failed" ? "运行出错" : undefined}
                    count={ordered.filter((finding) => finding.check_id === check.check_id && statusFilter.has(finding.status)).length}
                    current={checkFilter === check.check_id}
                    onClick={() => setCheckFilter(check.check_id)}
                  />
                ))}
              </nav>

              <aside className="finding-list" aria-label="发现项">
                {visible.length === 0 && <p className="muted pad">当前筛选下没有发现项。</p>}
                {visible.map((finding, index) => (
                  <button
                    key={finding.id}
                    type="button"
                    className={`finding-row ${selectedId === finding.id ? "selected" : ""}`}
                    style={{ ["--row-color" as string]: STATUS_META[finding.status].color }}
                    onClick={() => setSelectedId(finding.id)}
                  >
                    <span className="finding-index">{index + 1}</span>
                    <span>
                      <span className="finding-title-line">
                        <strong>{finding.title}</strong>
                        {isLlmInvalid(finding) && <span className="llm-badge">复核：可能误报</span>}
                        {latestVerdicts.has(finding.id) && (
                          <span className="llm-badge manual-badge">
                            {DECISION_LABEL[latestVerdicts.get(finding.id)!.decision] ?? "已人工复核"}
                          </span>
                        )}
                      </span>
                      <small>
                        {STATUS_META[finding.status].label}
                        {finding.location ? ` · 第 ${finding.location.page} 页` : ""}
                      </small>
                    </span>
                  </button>
                ))}
              </aside>

              <section className="finding-content">
                {selected ? (
                  <>
                    <FindingDetail
                      review={review}
                      finding={selected}
                      onSaved={(revision, verdicts) => {
                        setReview((previous) => previous ? { ...previous, verdict_revision: revision, verdicts } : previous);
                      }}
                      onLocate={locateInPdf}
                    />
                    <PageViewer
                      reviewId={review.review_id}
                      location={selected.location}
                      status={selected.status}
                      pageZoom={review.page_zoom ?? 2}
                    />
                  </>
                ) : (
                  <p className="muted pad">选择左侧的发现项查看详情。</p>
                )}
              </section>
            </div>
          )}

          {pdfMounted && (
            <div className="pdf-tab" style={{ display: tab === "pdf" ? "block" : "none" }}>
              <Suspense fallback={<p className="muted pad">正在加载 PDF 阅读器……</p>}>
                <PdfViewer
                  reviewId={review.review_id}
                  findings={visible}
                  activeFindingId={selectedId}
                  onSelect={(id) => setSelectedId(id)}
                  onOpenDetail={(id) => {
                    setSelectedId(id);
                    setTab("findings");
                  }}
                  scrollTo={pdfTarget}
                />
              </Suspense>
            </div>
          )}

          {tab === "figures" && (
            <section className="panel page-pad">
              <FigureWall
                reviewId={review.review_id}
                figures={doc?.figures ?? []}
                onLocate={(page) => locateInPdf(page)}
              />
            </section>
          )}

          {tab === "references" && (
            <section className="panel page-pad">
              <ReferencesTable
                reviewId={review.review_id}
                onSelectFinding={(id) => {
                  setSelectedId(id);
                  setTab("findings");
                }}
              />
            </section>
          )}

          {tab === "info" && (
            <section className="panel page-pad info">
              <h2>核查项</h2>
              <table>
                <thead><tr><th>核查项</th><th>状态</th><th>结果</th></tr></thead>
                <tbody>
                  {review.checks.map((check) => (
                    <tr key={check.check_id}>
                      <td>{check.name}</td>
                      <td>{check.status === "done" ? "完成" : check.status === "failed" ? "出错" : "未实现"}</td>
                      <td>{check.error || check.summary}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <h2>运行环境</h2>
              <dl>
                {Object.entries(review.environment ?? {}).map(([key, value]) => (
                  <div key={key}>
                    <dt>{key}</dt>
                    <dd>{typeof value === "object" && value !== null ? JSON.stringify(value) : String(value)}</dd>
                  </div>
                ))}
              </dl>
              <p className="muted">本系统的结论用于辅助人工审查。“待核实”不等于文献不存在，“疑似”类结论需人工复核。</p>
            </section>
          )}
        </>
      )}
    </main>
  );
}

function FindingDetail({ review, finding, onSaved, onLocate }: {
  review: ReviewResult;
  finding: Finding;
  onSaved: (revision: number, verdicts: Verdict[]) => void;
  onLocate: (page: number, bbox?: BBox) => void;
}) {
  const meta = STATUS_META[finding.status];
  return (
    <article className="detail">
      <div className="detail-head">
        <span className="tag" style={{ background: meta.color }}>{meta.label}</span>
        <span className="tag light">{SEVERITY_LABEL[finding.severity] ?? finding.severity}</span>
        {isLlmInvalid(finding) && <span className="llm-badge">复核：可能误报</span>}
        {finding.location && <span className="tag light">第 {finding.location.page} 页</span>}
        {finding.location && (
          <button
            type="button"
            className="link"
            onClick={() => onLocate(finding.location!.page, finding.location!.bboxes[0])}
          >
            在 PDF 中定位
          </button>
        )}
      </div>
      <h2>{finding.title}</h2>
      {finding.message && <p>{finding.message}</p>}
      {finding.location?.quote && <blockquote>{finding.location.quote}</blockquote>}
      {finding.computation && <pre>{finding.computation}</pre>}
      {finding.evidence.map((evidence, index) => (
        <p className="evidence" key={index}>
          <span className="muted">{evidence.label}：</span>
          {evidence.text}
          {evidence.url && <a href={evidence.url} target="_blank" rel="noreferrer"> 查看记录</a>}
        </p>
      ))}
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

function RailItem({ label, note, count, current, onClick }: {
  label: string;
  note?: string;
  count: number;
  current: boolean;
  onClick: () => void;
}) {
  return (
    <button type="button" className="rail-item" aria-current={current} onClick={onClick}>
      <span>
        {label}
        {note && <small>{note}</small>}
      </span>
      <span className="rail-count">{count}</span>
    </button>
  );
}
