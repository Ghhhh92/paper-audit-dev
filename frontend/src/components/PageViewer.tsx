import { useEffect, useRef, useState } from "react";
import type { BBox, Location } from "../types";
import { STATUS_META } from "../lib/status";
import type { Status } from "../types";

interface Props {
  reviewId: string;
  location: Location | null | undefined;
  status: Status;
  pageZoom: number;
}

export default function PageViewer({ reviewId, location, status, pageZoom }: Props) {
  const imgRef = useRef<HTMLImageElement>(null);
  const [natural, setNatural] = useState<{ width: number; height: number } | null>(null);

  useEffect(() => {
    setNatural(null);
  }, [location?.page, reviewId]);

  if (!location?.page) {
    return <div className="page-empty">这条发现项没有原文位置。</div>;
  }

  const color = STATUS_META[status].color;
  const boxes = location.bboxes ?? [];
  const renderBox = (box: BBox, index: number) => {
    if (!natural) return null;
    const [x0, y0, x1, y1] = box;
    const left = (x0 * pageZoom) / natural.width * 100;
    const top = (y0 * pageZoom) / natural.height * 100;
    const width = (x1 - x0) * pageZoom / natural.width * 100;
    const height = (y1 - y0) * pageZoom / natural.height * 100;
    return (
      <span
        key={index}
        className="highlight"
        style={{ left: `${left - 0.3}%`, top: `${top - 0.3}%`, width: `${width + 0.6}%`, height: `${height + 0.6}%`, borderColor: color, background: `${color}22` }}
      />
    );
  };

  return (
    <figure className="page-view">
      <div className="page-shell">
        <img
          ref={imgRef}
          src={`/api/reviews/${reviewId}/pages/${location.page}.png`}
          alt={`第 ${location.page} 页`}
          onLoad={(event) => {
            const image = event.currentTarget;
            setNatural({ width: image.naturalWidth, height: image.naturalHeight });
          }}
        />
        {natural && boxes.map(renderBox)}
      </div>
      {location.quote && <figcaption>{location.quote}</figcaption>}
    </figure>
  );
}
