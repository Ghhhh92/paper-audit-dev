// 连续 PDF 阅读器：逐页渲染并在页面上叠加发现项高亮和页边编号。
//
// bbox 是 PDF 坐标（点，左上角为原点），屏幕像素 = bbox × scale。
// 页面滚动到附近时才渲染画布，长论文也不会一次画完所有页。

import * as pdfjs from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { memo, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { BBox, Finding } from "../types";
import { STATUS_META } from "../lib/status";

// 带版本参数：避免浏览器复用修复 MIME 之前缓存的 text/plain 响应
pdfjs.GlobalWorkerOptions.workerSrc = `${workerUrl}?v=${pdfjs.version}`;

export interface ScrollTarget {
  page: number;
  bbox?: BBox;
  nonce: number; // 每次点击“定位”都换一个值，保证重复点击同一处也会滚动
}

interface Highlight {
  key: string;
  findingId: string;
  page: number;
  bboxes: BBox[];
  color: string;
  pin?: number;
  title: string;
  dim?: boolean;
}

interface Props {
  reviewId: string;
  findings: Finding[];
  activeFindingId?: string | null;
  onSelect?: (findingId: string) => void;
  onOpenDetail?: (findingId: string) => void;
  scrollTo?: ScrollTarget | null;
}

type PageSize = { width: number; height: number };

const PAGE_GUTTER = 96;

export default function PdfViewer({ reviewId, findings, activeFindingId, onSelect, onOpenDetail, scrollTo }: Props) {
  const url = `/api/reviews/${reviewId}/file`;
  const scrollRef = useRef<HTMLDivElement>(null);
  const [doc, setDoc] = useState<pdfjs.PDFDocumentProxy | null>(null);
  const [sizes, setSizes] = useState<PageSize[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [containerWidth, setContainerWidth] = useState(800);

  useEffect(() => {
    let cancelled = false;
    const task = pdfjs.getDocument({ url });
    task.promise
      .then(async (pdf) => {
        const list: PageSize[] = [];
        for (let i = 1; i <= pdf.numPages; i++) {
          const viewport = (await pdf.getPage(i)).getViewport({ scale: 1 });
          list.push({ width: viewport.width, height: viewport.height });
        }
        if (!cancelled) {
          setDoc(pdf);
          setSizes(list);
        }
      })
      .catch((err) => !cancelled && setError(String(err?.message ?? err)));
    return () => {
      cancelled = true;
      task.destroy();
    };
  }, [url]);

  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const observer = new ResizeObserver(([entry]) => setContainerWidth(entry.contentRect.width));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const maxPageWidth = Math.max(...sizes.map((size) => size.width), 595);
  const scale = Math.min(2, Math.max(0.5, (containerWidth - PAGE_GUTTER) / maxPageWidth));

  useEffect(() => {
    if (!scrollTo || !scrollRef.current) return;
    const pageEl = scrollRef.current.querySelector<HTMLElement>(`[data-page="${scrollTo.page}"]`);
    if (!pageEl) return;
    const offset = scrollTo.bbox ? scrollTo.bbox[1] * scale - 120 : -16;
    scrollRef.current.scrollTo({ top: pageEl.offsetTop + offset, behavior: "smooth" });
  }, [scrollTo, scale, sizes.length]);

  const highlights = buildHighlights(findings);
  const active = findings.find((finding) => finding.id === activeFindingId) ?? null;

  if (error) {
    return (
      <section className="pdf-panel">
        <p className="error">PDF 加载失败：{error}</p>
      </section>
    );
  }

  return (
    <section className="pdf-panel">
      {active && (
        <div className="pdf-selection">
          <span>{active.title}</span>
          {onOpenDetail && (
            <button type="button" onClick={() => onOpenDetail(active.id)}>查看详情</button>
          )}
        </div>
      )}
      <div className="pdf-scroll" ref={scrollRef}>
        {!doc && <p className="muted pad">正在加载 PDF……</p>}
        {sizes.map((size, index) => (
          <PdfPage
            key={index}
            doc={doc}
            pageNumber={index + 1}
            size={size}
            scale={scale}
            root={scrollRef.current}
            highlights={highlights.filter((highlight) => highlight.page === index + 1)}
            activeFindingId={activeFindingId}
            onSelect={onSelect}
          />
        ))}
      </div>
    </section>
  );
}

function buildHighlights(findings: Finding[]): Highlight[] {
  const numbers = new Map(findings.map((finding, index) => [finding.id, index + 1]));
  const out: Highlight[] = [];
  for (const finding of findings) {
    const locations = [
      ...(finding.location ? [{ location: finding.location, primary: true }] : []),
      ...finding.evidence.map((evidence) => ({ location: evidence.location, primary: false })),
    ];
    locations.forEach(({ location, primary }, index) => {
      if (!location || location.bboxes.length === 0) return;
      out.push({
        key: `${finding.id}-${index}`,
        findingId: finding.id,
        page: location.page,
        bboxes: location.bboxes,
        color: STATUS_META[finding.status].color,
        pin: primary ? numbers.get(finding.id) : undefined,
        title: primary ? `${numbers.get(finding.id)}. ${finding.title}` : `${finding.title}（证据）`,
        dim: !primary,
      });
    });
  }
  return out;
}

interface PageProps {
  doc: pdfjs.PDFDocumentProxy | null;
  pageNumber: number;
  size: PageSize;
  scale: number;
  root: HTMLElement | null;
  highlights: Highlight[];
  activeFindingId?: string | null;
  onSelect?: (findingId: string) => void;
}

const PdfPage = memo(function PdfPage({
  doc, pageNumber, size, scale, root, highlights, activeFindingId, onSelect,
}: PageProps) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [visible, setVisible] = useState(false);
  const width = Math.floor(size.width * scale);
  const height = Math.floor(size.height * scale);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const observer = new IntersectionObserver(
      ([entry]) => entry.isIntersecting && setVisible(true),
      { root, rootMargin: "600px 0px" },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [root]);

  useEffect(() => {
    if (!visible || !doc || !canvasRef.current) return;
    let task: pdfjs.RenderTask | null = null;
    let cancelled = false;
    const canvas = canvasRef.current;
    doc.getPage(pageNumber).then((page) => {
      if (cancelled) return;
      const ratio = window.devicePixelRatio || 1;
      const viewport = page.getViewport({ scale: scale * ratio });
      canvas.width = Math.floor(viewport.width);
      canvas.height = Math.floor(viewport.height);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      task = page.render({ canvas, viewport });
      task.promise.catch(() => undefined); // 缩放时取消渲染会抛异常，忽略
    });
    return () => {
      cancelled = true;
      task?.cancel();
    };
  }, [visible, doc, pageNumber, scale, width, height]);

  return (
    <div className="pdf-page" data-page={pageNumber} ref={wrapRef} style={{ width, height }}>
      <span className="pdf-page-number">{pageNumber}</span>
      <canvas ref={canvasRef} aria-label={`第 ${pageNumber} 页`} />
      {highlights.map((highlight) => {
        const isActive = highlight.findingId === activeFindingId;
        return highlight.bboxes.map(([x0, y0, x1, y1], index) => (
          <button
            key={`${highlight.key}-${index}`}
            type="button"
            className={`hl${isActive ? " active" : ""}${highlight.dim ? " dim" : ""}`}
            style={{
              ["--hl" as string]: highlight.color,
              left: x0 * scale - 2,
              top: y0 * scale - 2,
              width: (x1 - x0) * scale + 4,
              height: (y1 - y0) * scale + 4,
              zIndex: isActive ? 3 : 2,
            }}
            title={highlight.title}
            aria-label={highlight.title}
            onClick={() => onSelect?.(highlight.findingId)}
          />
        ));
      })}
      {layoutPins(highlights, size.width, scale).map(({ highlight, top, left }) => (
        <button
          key={`pin-${highlight.key}`}
          type="button"
          className={`pin${left ? " left" : ""}${highlight.findingId === activeFindingId ? " active" : ""}`}
          style={{ ["--hl" as string]: highlight.color, top }}
          title={highlight.title}
          aria-label={`第 ${highlight.pin} 条：${highlight.title}`}
          onClick={() => onSelect?.(highlight.findingId)}
        >
          {highlight.pin}
        </button>
      ))}
    </div>
  );
});

/** 页边编号放在框所在一侧，同一侧上下太近时依次错开，避免重叠。 */
function layoutPins(highlights: Highlight[], pageWidth: number, scale: number) {
  const PIN = 24;
  const lastTop = { left: -Infinity, right: -Infinity };
  return highlights
    .filter((highlight) => highlight.pin !== undefined && highlight.bboxes.length > 0)
    .map((highlight) => ({
      highlight,
      y: highlight.bboxes[0][1] * scale - 3,
      left: highlight.bboxes[0][0] < pageWidth / 2,
    }))
    .sort((a, b) => a.y - b.y)
    .map(({ highlight, y, left }) => {
      const side = left ? "left" : "right";
      const top = Math.max(y, lastTop[side] + PIN);
      lastTop[side] = top;
      return { highlight, top, left };
    });
}
