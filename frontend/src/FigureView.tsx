import { useCallback, useEffect, useLayoutEffect, useRef, useState, type MutableRefObject } from "react";
import type { ThemeName, ViewPayload } from "./payload";
import { artKey } from "./parts";
import { sanitizedClone } from "./sanitize";

/** The SVG text of the figure for a theme, or undefined. */
export function figureText(payload: ViewPayload, themeName: ThemeName): string | undefined {
  const key = artKey(payload.figure, themeName);
  return key ? payload.assets?.[key] : undefined;
}

export interface FigureTransform {
  x: number;
  y: number;
  k: number;
}

/** Zoom that fits the figure to the canvas. Never above 1. Pure. */
export function figureFitZoom(fig: { width: number; height: number }, canvas: { w: number; h: number }, mode: "width" | "all" = "all", margin = 24): number {
  const kw = (canvas.w - 2 * margin) / Math.max(1, fig.width);
  const kh = (canvas.h - 2 * margin) / Math.max(1, fig.height);
  return Math.max(0.02, Math.min(1, mode === "width" ? kw : Math.min(kw, kh)));
}

/** Id of the `data-node` group around an element of the figure, or null. */
export function nodeIdAt(target: Element | null, root: Element | null): string | null {
  let cur: Element | null = target;
  while (cur && cur !== root) {
    const id = cur.getAttribute?.("data-node");
    if (id) return id;
    cur = cur.parentElement;
  }
  return null;
}

export interface FigureViewProps {
  payload: ViewPayload;
  themeName: ThemeName;
  selected: string | null;
  knownIds: ReadonlySet<string>;
  onSelect(id: string | null): void;
  /** The viewer reads the controls through this ref. */
  controls: MutableRefObject<{ fit(): void; zoomIn(): void; zoomOut(): void } | null>;
}

/**
 * The static figure of one layout, with pan and zoom. It shows the sanitized SVG of the active theme.
 * A click on an element inside a `data-node` group selects that node. A solid outline marks it:
 * an overlay rectangle around the group, so the figure itself is not restyled.
 */
export function FigureView({ payload, themeName, selected, knownIds, onSelect, controls }: FigureViewProps) {
  const fig = payload.figure!;
  const text = figureText(payload, themeName);
  const host = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const [t, setT] = useState<FigureTransform>({ x: 24, y: 24, k: 1 });
  const [overlay, setOverlay] = useState<{ x: number; y: number; w: number; h: number } | null>(null);
  const tRef = useRef(t);
  tRef.current = t;
  const moved = useRef(false);

  const canvasSize = useCallback(() => ({ w: box.current?.clientWidth || 900, h: box.current?.clientHeight || 600 }), []);
  const fit = useCallback(
    (mode: "width" | "all" = "all") => {
      const c = canvasSize();
      const k = figureFitZoom(fig, c, mode);
      setT({ k, x: Math.max(24, (c.w - fig.width * k) / 2), y: 24 });
    },
    [fig, canvasSize],
  );
  const zoomBy = useCallback(
    (f: number, at?: { x: number; y: number }) => {
      const c = canvasSize();
      const p = at ?? { x: c.w / 2, y: c.h / 2 };
      setT((cur) => {
        const k = Math.max(0.05, Math.min(8, cur.k * f));
        const r = k / cur.k;
        return { k, x: p.x - (p.x - cur.x) * r, y: p.y - (p.y - cur.y) * r };
      });
    },
    [canvasSize],
  );
  useEffect(() => {
    controls.current = { fit: () => fit("all"), zoomIn: () => zoomBy(1.25), zoomOut: () => zoomBy(1 / 1.25) };
    return () => {
      controls.current = null;
    };
  }, [controls, fit, zoomBy]);

  // Insert the sanitized SVG as DOM nodes.
  useLayoutEffect(() => {
    const el = host.current;
    if (!el) return;
    const svg = sanitizedClone(text);
    el.replaceChildren();
    if (svg) {
      svg.setAttribute("width", String(fig.width));
      svg.setAttribute("height", String(fig.height));
      svg.setAttribute("focusable", "false");
      svg.style.display = "block";
      el.appendChild(svg);
    }
  }, [text, fig.width, fig.height]);

  // First view: fit to the width, never above 100 percent.
  const first = useRef(true);
  useLayoutEffect(() => {
    if (!first.current) return;
    first.current = false;
    fit("width");
  }, [fit]);

  // Wheel zoom around the pointer. A native listener, because React's is passive.
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      zoomBy(Math.exp(-e.deltaY * 0.0015), { x: e.clientX - r.left, y: e.clientY - r.top });
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [zoomBy]);

  // Drag to pan.
  const onPointerDown = (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    moved.current = false;
    const start = { x: e.clientX, y: e.clientY, tx: tRef.current.x, ty: tRef.current.y };
    const move = (m: PointerEvent) => {
      const dx = m.clientX - start.x;
      const dy = m.clientY - start.y;
      if (Math.abs(dx) + Math.abs(dy) > 4) moved.current = true;
      if (moved.current) setT((cur) => ({ ...cur, x: start.tx + dx, y: start.ty + dy }));
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };
  const onClick = (e: React.MouseEvent) => {
    if (moved.current) return;
    const id = nodeIdAt(e.target as Element, host.current);
    if (id && knownIds.has(id)) onSelect(id);
    else onSelect(null);
  };

  // The outline of the selected node.
  useLayoutEffect(() => {
    const root = host.current;
    const st = stage.current;
    if (!root || !st || !selected) {
      setOverlay(null);
      return;
    }
    const g = Array.from(root.querySelectorAll("[data-node]")).find((e) => e.getAttribute("data-node") === selected);
    if (!g) {
      setOverlay(null);
      return;
    }
    const a = g.getBoundingClientRect();
    const b = st.getBoundingClientRect();
    const k = tRef.current.k || 1;
    setOverlay({ x: (a.left - b.left) / k, y: (a.top - b.top) / k, w: a.width / k, h: a.height / k });
  }, [selected, text, t.k]);

  const hasSelected = !!selected && knownIds.has(selected);
  return (
    <div className="okasa-canvascol">
      <div
        ref={box}
        className="okasa-canvas okasa-figure"
        onPointerDown={onPointerDown}
        onClick={onClick}
        role="img"
        aria-label={`Static figure of the layout ${payload.figure_layout ?? ""}. Drag to pan, scroll to zoom, click a node to select it.`}
      >
        <div ref={stage} className="okasa-figure-stage" style={{ transform: `translate(${t.x}px, ${t.y}px) scale(${t.k})` }}>
          <div ref={host} className="okasa-figure-host" style={{ width: fig.width, height: fig.height }} />
          {hasSelected && overlay ? (
            <div className="okasa-fig-sel" style={{ left: overlay.x - 3, top: overlay.y - 3, width: overlay.w + 6, height: overlay.h + 6 }} />
          ) : null}
        </div>
        {!text ? <div className="okasa-error">The figure is missing from the payload.</div> : null}
      </div>
      <div className="okasa-statusbar" role="toolbar" aria-label="Zoom controls">
        <button type="button" onClick={() => zoomBy(1 / 1.25)} aria-label="Zoom out" title="Zoom out">
          {"−"}
        </button>
        <button type="button" onClick={() => zoomBy(1.25)} aria-label="Zoom in" title="Zoom in">
          +
        </button>
        <button type="button" onClick={() => fit("all")} aria-label="Fit the figure" title="Fit the figure">
          Fit
        </button>
        <span className="okasa-zoom" aria-live="off">{`${Math.round(t.k * 100)}%`}</span>
      </div>
    </div>
  );
}
