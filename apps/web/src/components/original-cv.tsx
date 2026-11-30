'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, Download, FileText } from 'lucide-react';
import type { PDFDocumentLoadingTask, PDFDocumentProxy, RenderTask, TextLayer } from 'pdfjs-dist';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';

type Document = components['schemas']['MatchDocument'];
export type Citation = components['schemas']['EvidenceSpan'];
type Rect = { left: number; top: number; width: number; height: number };

export function citationPage(citation: Citation) {
  const page = /^pdf:p(\d+):/.exec(citation.block_id)?.[1];
  return page ? Number(page) : null;
}

function passageRects(excerpt: string, layer: TextLayer, container: HTMLElement): Rect[] {
  const normalize = (text: string) => text.normalize('NFKC').toLowerCase().replace(/[\s\u00ad]/gu, '');
  const needle = normalize(excerpt);
  if (!needle) return [];
  const positions: { div: HTMLElement; offset: number }[] = [];
  let pageText = '';
  for (const [index, div] of layer.textDivs.entries()) {
    const text = layer.textContentItemsStr[index] || '';
    for (let offset = 0; offset < text.length; offset++) {
      const normalized = normalize(text[offset]);
      pageText += normalized;
      for (let index = 0; index < normalized.length; index++) positions.push({ div, offset });
    }
  }
  const start = pageText.indexOf(needle);
  if (start < 0 || pageText.indexOf(needle, start + 1) >= 0) return [];
  const origin = container.getBoundingClientRect();
  const rects: Rect[] = [];
  for (let index = start; index < start + needle.length;) {
    const first = positions[index++];
    let last = first;
    while (index < start + needle.length && positions[index].div === first.div) last = positions[index++];
    const node = first.div.firstChild;
    if (!node || node.nodeType !== Node.TEXT_NODE) continue;
    const range = document.createRange();
    range.setStart(node, first.offset);
    range.setEnd(node, last.offset + 1);
    for (const rect of range.getClientRects()) {
      rects.push({ left: rect.left - origin.left, top: rect.top - origin.top, width: rect.width, height: rect.height });
    }
  }
  return rects;
}

function PdfPreview({ url, page, excerpt, onLoadedPages, onUnavailable }: {
  url: string;
  page: number;
  excerpt: string | undefined;
  onLoadedPages: (numPages: number) => void;
  onUnavailable: () => void;
}) {
  const [pdf, setPdf] = useState<PDFDocumentProxy>();
  const [width, setWidth] = useState(0);
  const [rects, setRects] = useState<Rect[]>([]);
  const panel = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const textLayer = useRef<HTMLDivElement>(null);
  const highlighted = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = panel.current;
    if (!el) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let task: PDFDocumentLoadingTask | undefined;
    void (async () => {
      try {
        const [pdfjs, response] = await Promise.all([import('pdfjs-dist'), fetch(url, { signal: controller.signal })]);
        if (!response.ok) throw new Error('PDF is unavailable');
        const data = new Uint8Array(await response.arrayBuffer());
        if (controller.signal.aborted) return;
        pdfjs.GlobalWorkerOptions.workerSrc = new URL('pdfjs-dist/build/pdf.worker.min.mjs', import.meta.url).toString();
        task = pdfjs.getDocument({ data, isEvalSupported: false, enableXfa: false });
        task.onPassword = () => onUnavailable();
        const source = await task.promise;
        if (!controller.signal.aborted) {
          setPdf(source);
          onLoadedPages(source.numPages);
        }
      } catch {
        if (!controller.signal.aborted) onUnavailable();
      }
    })();
    return () => {
      controller.abort();
      void task?.destroy().catch(() => undefined);
    };
  }, [url, onLoadedPages, onUnavailable]);

  useEffect(() => {
    const container = stage.current;
    const surface = canvas.current;
    const layerElement = textLayer.current;
    if (!pdf || !container || !surface || !layerElement || width === 0) return;
    let cancelled = false;
    let render: RenderTask | undefined;
    let layer: TextLayer | undefined;
    void (async () => {
      try {
        const [pdfjs, source] = await Promise.all([import('pdfjs-dist'), pdf.getPage(page)]);
        if (cancelled) return;
        const original = source.getViewport({ scale: 1 });
        const scale = Math.min(width / original.width, 2);
        const viewport = source.getViewport({ scale });
        const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
        container.style.width = `${viewport.width}px`;
        container.style.height = `${viewport.height}px`;
        container.style.setProperty('--total-scale-factor', String(scale * viewport.userUnit));
        surface.width = Math.ceil(viewport.width * pixelRatio);
        surface.height = Math.ceil(viewport.height * pixelRatio);
        render = source.render({
          canvas: surface, viewport, transform: [pixelRatio, 0, 0, pixelRatio, 0, 0],
          annotationMode: pdfjs.AnnotationMode.DISABLE,
        });
        layer = new pdfjs.TextLayer({ textContentSource: source.streamTextContent(), container: layerElement, viewport });
        await Promise.all([render.promise, layer.render()]);
        if (!cancelled) setRects(excerpt ? passageRects(excerpt, layer, container) : []);
      } catch {
        if (!cancelled) onUnavailable();
      }
    })();
    return () => {
      cancelled = true;
      render?.cancel();
      layer?.cancel();
      layerElement.replaceChildren();
    };
  }, [pdf, page, width, excerpt, onUnavailable]);

  useEffect(() => {
    if (excerpt) highlighted.current?.scrollIntoView({ block: 'nearest' });
  }, [excerpt, page, rects]);

  return (
    <div ref={panel} className="grid min-w-0 gap-3">
      {!pdf && <p role="status" className="text-sm">Loading original PDF…</p>}
      <div ref={stage} className="cv-pdf-page relative mx-auto max-w-full overflow-hidden rounded-sm" aria-label={`Original PDF page ${page}`}>
        <canvas ref={canvas} aria-hidden="true" className="block h-full w-full" />
        <div aria-hidden="true" className="pointer-events-none absolute inset-0">
          {rects.map((rect, index) => <div ref={index === 0 ? highlighted : undefined} className="cv-pdf-highlight absolute" data-cited="true" key={index} style={rect} />)}
        </div>
        <div ref={textLayer} className="cv-pdf-text" />
      </div>
    </div>
  );
}

function SourceText({ blocks, citation }: { blocks: Document['blocks']; citation?: Citation }) {
  const passage = useRef<HTMLElement>(null);
  useEffect(() => {
    passage.current?.scrollIntoView({ block: 'nearest' });
  }, [citation]);
  return (
    <div className="grid gap-3 border-t border-border pt-3" aria-label="Extracted source passages">
      {blocks.map((block) => {
        if (block.anchor !== citation?.block_id) return <p key={block.anchor} className="whitespace-pre-wrap">{block.text}</p>;
        // Evidence offsets count Unicode code points, while JavaScript strings count UTF-16 code units.
        const text = Array.from(block.text);
        return (
          <p key={block.anchor} className="whitespace-pre-wrap">
            {text.slice(0, citation.start).join('')}
            <mark ref={passage} className="bg-evidence text-inherit">{text.slice(citation.start, citation.end).join('')}</mark>
            {text.slice(citation.end).join('')}
          </p>
        );
      })}
    </div>
  );
}

export function OriginalCV({ document, page, citation, onPage }: {
  document: Document;
  page: number;
  citation?: Citation;
  onPage: (page: number) => void;
}) {
  const [unavailable, setUnavailable] = useState(false);
  const [numPages, setNumPages] = useState<number>();
  const fallback = useCallback(() => setUnavailable(true), []);
  const url = `/api/v1/documents/${document.id}/content`;
  const pdf = document.media_type === 'application/pdf';
  return (
    <div className="[overflow-wrap:anywhere]">
      <div className="match-pane-heading">
        <span className="inline-flex min-w-0 items-center gap-1.5 font-medium">
          <FileText className="size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
          <span>{document.filename}</span>
        </span>
        <div className="flex flex-wrap items-center gap-3">
          {pdf && !unavailable && numPages && (
            <nav aria-label="CV pages" className="flex items-center gap-1 text-xs text-secondary">
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                aria-label="Previous page"
                title="Previous page"
                disabled={page <= 1}
                onClick={() => onPage(page - 1)}
              >
                <ChevronLeft className="size-3.5 text-icon" strokeWidth={1.65} aria-hidden="true" />
              </Button>
              <span aria-live="polite" className="tabular-nums">Page {page} of {numPages}</span>
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                aria-label="Next page"
                title="Next page"
                disabled={page >= numPages}
                onClick={() => onPage(page + 1)}
              >
                <ChevronRight className="size-3.5 text-icon" strokeWidth={1.65} aria-hidden="true" />
              </Button>
            </nav>
          )}
          <a className="row-action text-link inline-flex items-center gap-1.5 font-medium" href={url} download>
            <Download className="size-4 text-icon" strokeWidth={1.65} aria-hidden="true" />
            Download CV
          </a>
        </div>
      </div>
      <div className="document-body grid gap-3">
        {pdf && !unavailable ? (
          <PdfPreview
            url={url} page={page} onLoadedPages={setNumPages} onUnavailable={fallback}
            excerpt={citation && citationPage(citation) === page ? citation.excerpt : undefined}
          />
        ) : (
          <>
            {unavailable ? (
              <p role="status" className="feedback feedback-warning">PDF preview is unavailable. Download the CV to view the original.</p>
            ) : <p className="text-secondary">Download the original to view its layout.</p>}
            {document.blocks.length === 0 && <p className="metadata">No extracted source passages are available.</p>}
            {document.blocks.length > 0 && <SourceText blocks={document.blocks} citation={citation} />}
          </>
        )}
      </div>
    </div>
  );
}
