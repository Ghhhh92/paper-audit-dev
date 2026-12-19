import type {
  CheckInfo,
  Decision,
  ReviewDoc,
  ReviewEvent,
  ReviewResult,
  ReviewSummary,
  ReviewResult as Result,
} from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, init);
  if (!resp.ok) {
    let message = `${resp.status} ${resp.statusText}`;
    try {
      const body = await resp.json();
      if (body?.detail) message = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* 非 JSON 响应 */
    }
    throw new ApiError(resp.status, message);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  checks: () => request<CheckInfo[]>("/api/checks"),
  reviews: () => request<ReviewSummary[]>("/api/reviews"),
  clearReviews: () => request<{ deleted: number; skipped: number }>("/api/reviews", { method: "DELETE" }),
  review: (id: string) => request<Result>(`/api/reviews/${id}`),
  doc: (id: string) => request<ReviewDoc>(`/api/reviews/${id}/doc`),
  references: (id: string) =>
    request<{ references: { reference: import("./types").Reference; status: string; findings: import("./types").Finding[] }[]; note?: string }>(
      `/api/reviews/${id}/references`,
    ),
  async startReview(file: File): Promise<{ review_id: string; status: string }> {
    const form = new FormData();
    form.append("file", file);
    return request("/api/reviews/async", { method: "POST", body: form });
  },
  async createPaper(file: File): Promise<{ paper_id: string; filename: string }> {
    const form = new FormData();
    form.append("file", file);
    return request("/api/papers", { method: "POST", body: form });
  },
  startPaperReview(paperId: string, checks: string[] = []) {
    return request<{ review_id: string; paper_id: string; status: string }>(
      `/api/papers/${paperId}/reviews`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ checks }),
      },
    );
  },
  addVerdict(
    reviewId: string,
    findingId: string,
    body: { decision: Decision; reason: string; reviewer: string; expected_revision: number },
  ) {
    return request<{ verdict_revision: number; verdicts: ReviewResult["verdicts"] }>(
      `/api/reviews/${reviewId}/findings/${findingId}/verdicts`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      },
    );
  },
  reportUrl: (reviewId: string, format: "html" | "json" | "pdf" = "html") =>
    `/api/reviews/${reviewId}/report?format=${format}`,
  pageUrl: (reviewId: string, page: number) => `/api/reviews/${reviewId}/pages/${page}.png`,
  fileUrl: (reviewId: string) => `/api/reviews/${reviewId}/file`,
  figureUrl: (reviewId: string, index: number) => `/api/reviews/${reviewId}/figures/${index}.png`,
};

export function subscribeEvents(
  reviewId: string,
  onEvent: (event: ReviewEvent) => void,
  since = 0,
): () => void {
  const source = new EventSource(`/api/reviews/${reviewId}/events?since=${since}`);
  const kinds = ["progress", "status", "parsed", "check_start", "check_done", "check_failed", "stage", "done", "failed"];
  for (const kind of kinds) {
    source.addEventListener(kind, (event) => {
      try {
        onEvent({ type: kind, ...JSON.parse((event as MessageEvent).data) });
      } catch {
        /* 忽略格式错误的事件 */
      }
      if (kind === "done" || kind === "failed") source.close();
    });
  }
  return () => source.close();
}
