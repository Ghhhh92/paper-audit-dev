export type BBox = [number, number, number, number];

export type Status = "confirmed" | "suspected" | "to_verify" | "advisory" | "not_assessable";
export type Severity = "major" | "minor" | "info";
export type Decision = "confirmed" | "rejected" | "uncertain" | "exists" | "missing";

export interface Location {
  page: number;
  bboxes: BBox[];
  quote?: string;
}

export interface Evidence {
  label: string;
  text?: string;
  url?: string;
  location?: Location | null;
}

export interface Finding {
  id: string;
  check_id: string;
  status: Status;
  severity: Severity;
  reason_code: string;
  title: string;
  message?: string;
  location?: Location | null;
  evidence: Evidence[];
  computation?: string;
  ref_label?: string;
  details?: Record<string, unknown>;
}

export interface CheckRun {
  check_id: string;
  name: string;
  status: "done" | "failed" | "not_implemented";
  summary?: string;
  error?: string;
}

export interface Verdict {
  finding_id: string;
  decision: Decision;
  reason: string;
  reviewer: string;
  created_at: string;
  revision: number;
}

export interface ReviewResult {
  review_id: string;
  paper_id?: string;
  filename: string;
  page_count: number;
  created_at: string;
  status: string;
  error?: string;
  progress?: number;
  progress_message?: string;
  stage?: string;
  completed_checks?: number;
  total_checks?: number;
  events_seq?: number;
  checks: CheckRun[];
  findings: Finding[];
  verdicts: Verdict[];
  verdict_revision: number;
  environment: Record<string, unknown>;
  counts: Record<Status, number>;
  page_zoom: number;
}

export interface ReviewSummary {
  review_id: string;
  filename: string;
  created_at: string;
  status: string;
  counts: Record<Status, number>;
  progress?: number;
  progress_message?: string;
  stage?: string;
  completed_checks?: number;
  total_checks?: number;
}

export interface CheckInfo {
  id: string;
  name: string;
  description: string;
}

export interface Reference {
  label: string;
  raw: string;
  title?: string;
  authors: string[];
  year?: string;
  venue?: string;
  doi?: string;
  arxiv_id?: string;
  location: Location;
}

export interface ReferenceRow {
  reference: Reference;
  status: string;
  findings: Finding[];
  latest_verdict?: Verdict | null;
}

export interface FigureSummary {
  label?: string;
  caption?: string;
  page?: number;
  bboxes: BBox[];
  image_bboxes: BBox[];
}

export interface ReviewDoc {
  filename: string;
  title?: string;
  page_count: number;
  references: Reference[];
  figures: FigureSummary[];
  tables: { label?: string; caption?: string; page?: number }[];
}

export interface ReviewEvent {
  seq: number;
  type: string;
  at: string;
  [key: string]: unknown;
}
