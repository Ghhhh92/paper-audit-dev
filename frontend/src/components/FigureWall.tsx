// 图片墙：展示解析出的图（后端按图注位置裁剪），可跳转到 PDF 对应页。

import { useState } from "react";
import { api } from "../api";
import type { FigureSummary } from "../types";

interface Props {
  reviewId: string;
  figures: FigureSummary[];
  onLocate: (page: number) => void;
}

export default function FigureWall({ reviewId, figures, onLocate }: Props) {
  if (figures.length === 0) {
    return <p className="muted pad">没有解析到图片。矢量图或未嵌入图片的图可能无法生成预览。</p>;
  }
  return (
    <div className="figure-wall">
      {figures.map((figure, index) => (
        <FigureCard
          key={`${figure.label ?? "figure"}-${index}`}
          reviewId={reviewId}
          figure={figure}
          index={index}
          onLocate={onLocate}
        />
      ))}
    </div>
  );
}

function FigureCard({ reviewId, figure, index, onLocate }: {
  reviewId: string;
  figure: FigureSummary;
  index: number;
  onLocate: (page: number) => void;
}) {
  const [failed, setFailed] = useState(false);
  const title = figure.label ? `图 ${figure.label}` : `第 ${index + 1} 张图`;
  return (
    <figure className="figure-card">
      <div className="figure-frame">
        {failed ? (
          <span className="muted">无预览（可能是矢量图或未嵌入图片）</span>
        ) : (
          <img
            src={api.figureUrl(reviewId, index)}
            alt={title}
            loading="lazy"
            onError={() => setFailed(true)}
          />
        )}
      </div>
      <figcaption>
        <strong>{title}</strong>
        {figure.caption && <span className="figure-caption">{figure.caption}</span>}
        {figure.page ? (
          <button type="button" className="link" onClick={() => onLocate(figure.page as number)}>
            第 {figure.page} 页 · 在 PDF 中定位
          </button>
        ) : null}
      </figcaption>
    </figure>
  );
}
