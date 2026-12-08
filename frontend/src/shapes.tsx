import { useLayoutEffect, useState, type RefObject } from "react";
import type { Shape } from "./payload";
import { SHAPES } from "./payload";

/** Every shape of `okasa.shapes.SHAPES`. An unknown name falls back to `card`. */
export const DRAWN_SHAPES: ReadonlySet<string> = new Set(SHAPES);

export function drawnShape(shape: string | undefined | null): Shape {
  return shape && DRAWN_SHAPES.has(shape) ? (shape as Shape) : "card";
}

export interface Box {
  w: number;
  h: number;
}

/** Track the pixel size of an element. The outline is drawn from it. */
export function useBox(ref: RefObject<HTMLElement | null>): Box {
  const [box, setBox] = useState<Box>({ w: 0, h: 0 });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const read = () => {
      const w = el.offsetWidth;
      const h = el.offsetHeight;
      setBox((p) => (p.w === w && p.h === h ? p : { w, h }));
    };
    read();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(read);
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
  return box;
}

const n = (v: number) => (Math.round(v * 100) / 100).toString();

function rr(x: number, y: number, w: number, h: number, r: number): string {
  r = Math.max(0, Math.min(r, w / 2, h / 2));
  return (
    `M${n(x + r)},${n(y)} H${n(x + w - r)} Q${n(x + w)},${n(y)} ${n(x + w)},${n(y + r)} ` +
    `V${n(y + h - r)} Q${n(x + w)},${n(y + h)} ${n(x + w - r)},${n(y + h)} ` +
    `H${n(x + r)} Q${n(x)},${n(y + h)} ${n(x)},${n(y + h - r)} V${n(y + r)} Q${n(x)},${n(y)} ${n(x + r)},${n(y)} Z`
  );
}

/** Static padding of the content box, per shape. Circle and diamond use `dynamicPad`. */
export const SHAPE_INSET: Record<string, string> = {
  card: "8px 10px",
  rect: "8px 10px",
  pill: "8px 18px",
  stack: "8px 20px 20px 10px",
  cylinder: "22px 12px 14px",
  document: "10px 18px 8px 10px",
  folder: "22px 10px 8px",
  hexagon: "8px 26px",
  chip: "8px 16px",
  circle: "12px 24px",
  diamond: "16px 40px",
  frame: "16px 10px 8px",
};

/**
 * Padding that keeps a content box of size w by h inside the outline.
 * An ellipse that holds a rectangle needs the rectangle times the square root of 2.
 * A diamond needs the rectangle times 2.
 */
export function dynamicPad(shape: Shape, w: number, h: number): string | null {
  if (w <= 0 || h <= 0) return null;
  if (shape === "circle") {
    const k = Math.SQRT2 / 2 - 0.5;
    return `${Math.ceil(h * k + 6)}px ${Math.ceil(w * k + 8)}px`;
  }
  if (shape === "diamond") {
    return `${Math.ceil(h / 2 + 4)}px ${Math.ceil(w / 2 + 6)}px`;
  }
  return null;
}

/** Padding of a shape. It follows the content size for circle and diamond. */
export function useShapePad(shape: Shape, content: RefObject<HTMLElement | null>): string {
  const [pad, setPad] = useState<string>(SHAPE_INSET[shape]);
  useLayoutEffect(() => {
    if (shape !== "circle" && shape !== "diamond") {
      setPad(SHAPE_INSET[shape]);
      return;
    }
    const el = content.current;
    if (!el) return;
    const read = () => {
      const next = dynamicPad(shape, el.offsetWidth, el.offsetHeight) ?? SHAPE_INSET[shape];
      setPad((p) => (p === next ? p : next));
    };
    read();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(read);
    ro.observe(el);
    return () => ro.disconnect();
  }, [shape, content]);
  return pad;
}

/** One drawn piece of an outline. Used by the React component and by the SVG export. */
export interface OutlinePart {
  d: string;
  /** `face` takes the node fill and stroke. `layer` is a back layer. `line` is a stroke only. */
  role: "face" | "layer" | "line";
}

export function outlineParts(shape: Shape, w: number, h: number): OutlinePart[] {
  switch (shape) {
    case "rect":
      return [{ d: rr(0.5, 0.5, w - 1, h - 1, 2), role: "face" }];
    case "pill":
      return [{ d: rr(0.5, 0.5, w - 1, h - 1, Math.min((h - 1) / 2, 30)), role: "face" }];
    case "stack": {
      const o = 6;
      return [
        { d: rr(0.5 + 2 * o, 0.5 + 2 * o, w - 1 - 2 * o, h - 1 - 2 * o, 6), role: "layer" },
        { d: rr(0.5 + o, 0.5 + o, w - 1 - 2 * o, h - 1 - 2 * o, 6), role: "layer" },
        { d: rr(0.5, 0.5, w - 1 - 2 * o, h - 1 - 2 * o, 6), role: "face" },
      ];
    }
    case "cylinder": {
      const ry = 8;
      const rx = (w - 1) / 2;
      return [
        {
          d: `M0.5,${ry + 0.5} A${n(rx)},${ry} 0 0 1 ${n(w - 0.5)},${ry + 0.5} V${n(h - ry - 0.5)} A${n(rx)},${ry} 0 0 1 0.5,${n(h - ry - 0.5)} Z`,
          role: "face",
        },
        { d: `M0.5,${ry + 0.5} A${n(rx)},${ry} 0 0 0 ${n(w - 0.5)},${ry + 0.5}`, role: "line" },
      ];
    }
    case "document": {
      const f = Math.min(14, w / 4, h / 3);
      return [
        {
          d: `M2.5,0.5 H${n(w - f - 0.5)} L${n(w - 0.5)},${n(f + 0.5)} V${n(h - 2.5)} Q${n(w - 0.5)},${n(h - 0.5)} ${n(w - 2.5)},${n(h - 0.5)} H2.5 Q0.5,${n(h - 0.5)} 0.5,${n(h - 2.5)} V2.5 Q0.5,0.5 2.5,0.5 Z`,
          role: "face",
        },
        { d: `M${n(w - f - 0.5)},0.5 V${n(f + 0.5)} H${n(w - 0.5)}`, role: "line" },
      ];
    }
    case "folder": {
      const tabW = Math.min(64, w * 0.4);
      const tabH = 12;
      return [
        {
          d: `M2.5,0.5 H${n(tabW)} L${n(tabW + 8)},${tabH + 0.5} H${n(w - 2.5)} Q${n(w - 0.5)},${tabH + 0.5} ${n(w - 0.5)},${tabH + 2.5} V${n(h - 2.5)} Q${n(w - 0.5)},${n(h - 0.5)} ${n(w - 2.5)},${n(h - 0.5)} H2.5 Q0.5,${n(h - 0.5)} 0.5,${n(h - 2.5)} V2.5 Q0.5,0.5 2.5,0.5 Z`,
          role: "face",
        },
      ];
    }
    case "hexagon": {
      const s = Math.min(16, w / 4);
      return [
        {
          d: `M${n(s)},0.5 H${n(w - s)} L${n(w - 0.5)},${n(h / 2)} L${n(w - s)},${n(h - 0.5)} H${n(s)} L0.5,${n(h / 2)} Z`,
          role: "face",
        },
      ];
    }
    case "diamond":
      return [
        {
          d: `M${n(w / 2)},0.5 L${n(w - 0.5)},${n(h / 2)} L${n(w / 2)},${n(h - 0.5)} L0.5,${n(h / 2)} Z`,
          role: "face",
        },
      ];
    case "circle": {
      const rx = (w - 1) / 2;
      const ry = (h - 1) / 2;
      return [
        {
          d: `M0.5,${n(h / 2)} A${n(rx)},${n(ry)} 0 1 1 ${n(w - 0.5)},${n(h / 2)} A${n(rx)},${n(ry)} 0 1 1 0.5,${n(h / 2)} Z`,
          role: "face",
        },
      ];
    }
    case "chip": {
      const pin = 4;
      const parts: OutlinePart[] = [{ d: rr(0.5, 0.5, w - 1, h - 1, 3), role: "face" }];
      const count = Math.max(2, Math.min(6, Math.floor(h / 16)));
      for (let i = 1; i <= count; i++) {
        const y = (h / (count + 1)) * i;
        parts.push({ d: `M0.5,${n(y)} h${pin}`, role: "line" }, { d: `M${n(w - 0.5)},${n(y)} h${-pin}`, role: "line" });
      }
      return parts;
    }
    case "frame":
      // A hairline frame. The label sits on the top edge and is drawn by the face.
      return [{ d: rr(0.5, 9.5, w - 1, h - 10, 4), role: "face" }];
    case "card":
    default:
      return [{ d: rr(0.5, 0.5, w - 1, h - 1, 7), role: "face" }];
  }
}

export interface OutlineProps {
  shape: Shape;
  w: number;
  h: number;
  /** Dash pattern of the frame line, for collapsed groups. */
  dash?: string;
  /** Quiet fill instead of the card fill. */
  quiet?: boolean;
}

/** SVG outline drawn behind the HTML content. It scales with the node by redrawing from pixel size. */
export function Outline({ shape, w, h, dash, quiet }: OutlineProps) {
  if (w <= 0 || h <= 0) return null;
  const fill = quiet ? "var(--d-faint)" : "var(--d-card)";
  return (
    <svg className="dn-outline" width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true" focusable="false">
      {outlineParts(shape, w, h).map((p, i) =>
        p.role === "line" ? (
          <path key={i} className="dn-line" fill="none" d={p.d} />
        ) : p.role === "layer" ? (
          <path key={i} className="dn-layer" fill={fill} d={p.d} />
        ) : (
          <path key={i} className="dn-face" fill={shape === "frame" ? "none" : fill} strokeDasharray={dash} d={p.d} />
        ),
      )}
    </svg>
  );
}
