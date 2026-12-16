import { useEffect, useState } from "react";
import { api } from "../api";
import type { Finding, Reference } from "../types";
import { MANUAL_STATUS_LABEL, STATUS_META, STATUS_ORDER } from "../lib/status";

type Row = { reference: Reference; status: string; findings: Finding[]; latest_verdict?: import("../types").Verdict | null };

export default function ReferencesTable({ reviewId, onSelectFinding }: {
  reviewId: string;
  onSelectFinding: (id: string) => void;
}) {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [note, setNote] = useState("");

  useEffect(() => {
    api.references(reviewId)
      .then((data) => {
        setRows(data.references);
        setNote(data.note ?? "");
      })
      .catch((error) => {
        setRows([]);
        setNote(error.message);
      });
  }, [reviewId]);

  if (rows === null) return <p className="muted">正在读取参考文献……</p>;
  if (rows.length === 0) return <p className="muted">{note || "没有参考文献。"}</p>;

  return (
    <div className="references">
      <table>
        <thead>
          <tr>
            <th>编号</th>
            <th>题名</th>
            <th>作者</th>
            <th>年份</th>
            <th>来源</th>
            <th>状态</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const status = row.status === "verified" ? "已核实"
              : row.status === "unknown" ? "—"
                : MANUAL_STATUS_LABEL[row.status] ?? row.status;
            const finding = row.findings[0];
            const manualLabel = row.latest_verdict && ["exists", "missing"].includes(row.latest_verdict.decision)
              ? MANUAL_STATUS_LABEL[`manual_${row.latest_verdict.decision}`]
              : "";
            return (
              <tr key={row.reference.label}>
                <td>[{row.reference.label}]</td>
                <td>
                  {row.reference.doi ? (
                    <a href={`https://doi.org/${row.reference.doi}`} target="_blank" rel="noreferrer">
                      {row.reference.title || row.reference.raw}
                    </a>
                  ) : (
                    row.reference.title || row.reference.raw
                  )}
                </td>
                <td>{(row.reference.authors ?? []).join("，")}</td>
                <td>{row.reference.year ?? ""}</td>
                <td>{row.reference.venue ?? ""}</td>
                <td>
                  {finding ? (
                    <>
                      <button className="link" type="button" onClick={() => onSelectFinding(finding.id)}
                        style={{ color: STATUS_META[finding.status].color }}>
                        {manualLabel || STATUS_META[finding.status]?.label || status}
                      </button>
                      {finding.details?.fabrication_risk === "high" && (
                        <span style={{ marginLeft: 6, fontSize: 12, color: "#c2410c" }}>疑似编造·重点核对</span>
                      )}
                      {finding.details?.fabrication_risk === "medium" && (
                        <span style={{ marginLeft: 6, fontSize: 12, color: "#b45309" }}>风险中等</span>
                      )}
                    </>
                  ) : (
                    <span className={row.status === "verified" ? "ok" : "muted"}>{status}</span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function isReportableStatus(status: string): boolean {
  return (STATUS_ORDER as string[]).includes(status);
}
