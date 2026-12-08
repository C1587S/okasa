import { labelPoint, labelWidth, simplify, type Pt } from "./geometry";
import type { VisibleGraph, VisibleEdge } from "./graph";
import type { LayoutResult } from "./layout";

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Height of the band at the top of an open group that holds its header. */
export const HEADER_BAND = 34;
export const LABEL_HEIGHT = 16;
/** Distance the label keeps from the arrow tip. */
const TIP_CLEAR = 16;

/** Text of an edge label. It is the label, else the port, else the dependency. */
export function edgeLabelText(e: Pick<VisibleEdge, "label" | "port" | "dependency">): string | null {
  return e.label ?? e.port ?? e.dependency ?? null;
}

const overlap = (a: Rect, b: Rect, pad = 0): boolean =>
  a.x < b.x + b.w + pad && a.x + a.w + pad > b.x && a.y < b.y + b.h + pad && a.y + a.h + pad > b.y;

const overlapArea = (a: Rect, b: Rect): number => {
  const w = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
  const h = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
  return w > 0 && h > 0 ? w * h : 0;
};

/** Boxes a label must not cover: every node face, every collapsed group, and the header band of every open group. */
export function obstacleRects(vg: VisibleGraph, layout: Pick<LayoutResult, "abs">): Rect[] {
  const out: Rect[] = [];
  for (const id of [...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)]) {
    const b = layout.abs.get(id);
    if (b) out.push({ x: b.x, y: b.y, w: b.w, h: b.h });
  }
  for (const g of vg.expanded) {
    const b = layout.abs.get(g.id);
    if (b) out.push({ x: b.x, y: b.y, w: b.w, h: Math.min(HEADER_BAND, b.h) });
  }
  return out;
}

/**
 * Place one label along its route, on a free spot. Pure.
 * It tries the middle of each segment first (longest segment first), then steps outward.
 * A spot is free when the label box touches no node, no group header, no earlier label and no edge mark.
 * It stays clear of the arrow tip. When nothing is free it takes the spot with the least overlap, beside the line.
 */
export function placeLabel(points: Pt[], width: number, obstacles: readonly Rect[], height = LABEL_HEIGHT): Rect | null {
  return placeLabelWithCost(points, width, obstacles, height)?.rect ?? null;
}

/** Same as `placeLabel`, and says how much of the box covers an obstacle. 0 means a free spot. */
export function placeLabelWithCost(points: Pt[], width: number, obstacles: readonly Rect[], height = LABEL_HEIGHT): { rect: Rect; cost: number } | null {
  const pts = simplify(points);
  if (pts.length < 2) return null;
  const segs = pts.slice(0, -1).map((a, i) => {
    const b = pts[i + 1];
    return { a, b, len: Math.hypot(b.x - a.x, b.y - a.y), last: i === pts.length - 2 };
  });
  segs.sort((s1, s2) => s2.len - s1.len);
  const box = (cx: number, cy: number): Rect => ({ x: cx - width / 2, y: cy - height / 2, w: width, h: height });
  let best: { r: Rect; cost: number } | null = null;
  const consider = (r: Rect, bias: number) => {
    let cost = bias;
    for (const o of obstacles) cost += overlapArea(r, o) + (overlap(r, o, 2) ? 1 : 0);
    if (!best || cost < best.cost) best = { r, cost };
    return cost === bias;
  };
  // On the line.
  for (const s of segs) {
    const ux = (s.b.x - s.a.x) / s.len;
    const uy = (s.b.y - s.a.y) / s.len;
    const horizontal = Math.abs(ux) >= Math.abs(uy);
    const need = (horizontal ? width : height) + 4;
    const tip = s.last ? TIP_CLEAR : 0;
    const usable = s.len - tip;
    if (usable < need) continue;
    const mid = usable / 2;
    const room = usable / 2 - need / 2;
    for (let d = 0; d <= room + 0.1; d += 3) {
      for (const t of d === 0 ? [mid] : [mid - d, mid + d]) {
        if (t < need / 2 || t > usable - need / 2) continue;
        if (consider(box(s.a.x + ux * t, s.a.y + uy * t), 0)) return { rect: best!.r, cost: 0 };
      }
    }
  }
  // Beside the line, at the middle of the longest segments. Slightly penalised, so the line is preferred.
  for (const s of segs.slice(0, 3)) {
    const mx = (s.a.x + s.b.x) / 2;
    const my = (s.a.y + s.b.y) / 2;
    const horizontal = Math.abs(s.b.x - s.a.x) >= Math.abs(s.b.y - s.a.y);
    const offs = horizontal
      ? [[0, -(height / 2 + 3)], [0, height / 2 + 3]]
      : [[width / 2 + 4, 0], [-(width / 2 + 4), 0]];
    for (const [dx, dy] of offs) if (consider(box(mx + dx, my + dy), 0.5)) return { rect: best!.r, cost: 0.5 };
  }
  const b = best as { r: Rect; cost: number } | null;
  return b ? { rect: b.r, cost: b.cost } : null;
}

/**
 * Place every edge label of a layout. Labels go on top of nodes in the drawing, so they must not
 * hide a node: each takes a free spot, and later labels also avoid earlier ones. Keys are edge keys. Pure.
 */
export interface PlacedLabel extends Rect {
  /** Text to print. It is the first word and an ellipsis when the full label found no free place. */
  text: string;
  full: string;
  truncated: boolean;
  /** No free place, even for an ellipsis: the label is not drawn. */
  hidden?: boolean;
}

/** First word and an ellipsis. A single long word keeps its first five letters. */
export function shortLabel(text: string): string {
  const words = text.split(/[\s:\u00b7]+/).filter(Boolean);
  if (words.length > 1) return `${words[0]}\u2026`;
  return text.length > 6 ? `${text.slice(0, 5)}\u2026` : text;
}

/** Is this edge a dependency? Its word is always printed in full on the edge. */
export const isDependency = (e: Pick<VisibleEdge, "kind" | "dependency">): boolean => e.kind === "control" && !!e.dependency;

/** Thin boxes along a polyline, widened by `pad`. Used to keep marks and words off other edges. */
export function segmentRects(points: Pt[], pad: number): Rect[] {
  const out: Rect[] = [];
  for (let i = 0; i < points.length - 1; i++) {
    const a = points[i];
    const b = points[i + 1];
    out.push({ x: Math.min(a.x, b.x) - pad, y: Math.min(a.y, b.y) - pad, w: Math.abs(a.x - b.x) + 2 * pad, h: Math.abs(a.y - b.y) + 2 * pad });
  }
  return out;
}

/** Distance of a rectangle from a polyline of axis-parallel segments. 0 when they touch. */
export function rectDistance(r: Rect, points: Pt[]): number {
  let best = Infinity;
  for (let i = 0; i < points.length - 1; i++) {
    const a = points[i];
    const b = points[i + 1];
    const x0 = Math.min(a.x, b.x);
    const x1 = Math.max(a.x, b.x);
    const y0 = Math.min(a.y, b.y);
    const y1 = Math.max(a.y, b.y);
    const dx = Math.max(0, x0 - (r.x + r.w), r.x - x1);
    const dy = Math.max(0, y0 - (r.y + r.h), r.y - y1);
    best = Math.min(best, Math.hypot(dx, dy));
  }
  return best;
}

/** One mark on its route: where no node lies, no other edge passes within 10 px and no `avoid` box is. Falls back to the middle. */
function placeMark(pts: Pt[], obstacles: readonly Rect[], others: readonly Pt[][], word?: Rect): Rect {
  const clear = (r: Rect) => !obstacles.some((o) => overlap(r, o, 2)) && others.every((o) => rectDistance(r, o) >= 10);
  const simple = simplify(pts);
  const segs = simple
    .slice(0, -1)
    .map((a, i) => ({ a, b: simple[i + 1], len: Math.hypot(simple[i + 1].x - a.x, simple[i + 1].y - a.y), last: i === simple.length - 2 }))
    .sort((p, q) => q.len - p.len);
  for (const s of segs) {
    const usable = s.len - (s.last ? TIP_CLEAR : 0);
    if (usable < 22) continue;
    const ux = (s.b.x - s.a.x) / s.len;
    const uy = (s.b.y - s.a.y) / s.len;
    for (let d = 0; d <= usable / 2 - 11; d += 3) {
      for (const t of d === 0 ? [usable / 2] : [usable / 2 - d, usable / 2 + d]) {
        const r = { x: s.a.x + ux * t - 9, y: s.a.y + uy * t - 9, w: 18, h: 18 };
        if (clear(r)) return r;
      }
    }
  }
  // No spot on the route is free. The mark never goes under its word or a node: it sits beside the word, like a stamp.
  if (word) {
    const cy = word.y + word.h / 2 - 9;
    for (const x of [word.x + word.w + 4, word.x - 22]) {
      const r = { x, y: cy, w: 18, h: 18 };
      if (!obstacles.some((o) => o !== word && overlap(r, o, 2))) return r;
    }
  }
  const mid = markBox(pts);
  if (word && overlap(mid, word, 0)) return { ...mid, x: word.x + word.w + 4, y: word.y + word.h / 2 - 9 };
  return mid;
}

/**
 * The mark of a toned edge (the cross of afternotok, the check, the triangle). It sits on the route where no node lies and
 * no other edge passes within 10 px. When no such place exists it takes the middle of the longest segment. Pure.
 */
export function placeEdgeMarks(vg: VisibleGraph, layout: LayoutResult, routeOf: (e: VisibleEdge) => Pt[] | undefined): Map<string, Rect> {
  return placeEdgeDecor(vg, layout, routeOf).marks;
}

export interface EdgeDecor {
  labels: Map<string, PlacedLabel>;
  marks: Map<string, Rect>;
}

/**
 * Place every edge label and mark of a layout. Labels go on top of nodes in the drawing, so they must not hide a node.
 * A dependency comes first: its word is placed at the middle of its edge, then its mark beside the word. The word is never
 * shortened and never dropped. It keeps 10 px from every other edge when a place allows.
 * Data labels follow and may be shortened or dropped. Keys are edge keys. Pure.
 */
export function placeEdgeDecor(vg: VisibleGraph, layout: LayoutResult, routeOf: (e: VisibleEdge) => Pt[] | undefined): EdgeDecor {
  const obstacles = obstacleRects(vg, layout);
  const routes = new Map<string, Pt[]>();
  for (const e of vg.edges) {
    const pts = routeOf(e);
    if (pts) routes.set(e.key, pts);
  }
  const marks = new Map<string, Rect>();
  const out = new Map<string, PlacedLabel>();
  const order = [...vg.edges].sort((p, q) => Number(isDependency(q)) - Number(isDependency(p)));
  for (const e of order) {
    const text = edgeLabelText(e);
    const pts = routes.get(e.key);
    if (!pts) continue;
    const dep = isDependency(e);
    const others = [...routes].filter(([k]) => k !== e.key).map(([, v]) => v);
    const markRects = [...marks.values()];
    const wantMark = !!e.tone;
    // A data edge puts its mark first, a dependency its word first.
    if (wantMark && !dep) {
      const m = placeMark(pts, [...obstacles], others);
      marks.set(e.key, m);
      markRects.push(m);
    }
    if (text) {
      const near = dep ? others.flatMap((v) => segmentRects(v, 10)) : [];
      const all = [...obstacles, ...markRects, ...near];
      let placed = placeLabelWithCost(pts, labelWidth(text), all);
      let shown = text;
      if (dep) {
        // The word stays whole. With no place at all it sits at the middle of the route.
        if (!placed) {
          const m = labelPoint(pts) ?? pts[0];
          const w = labelWidth(text);
          placed = { rect: { x: m.x - w / 2, y: m.y - LABEL_HEIGHT / 2, w, h: LABEL_HEIGHT }, cost: 1 };
        }
        out.set(e.key, { ...placed.rect, text, full: text, truncated: false, hidden: false });
        obstacles.push(placed.rect);
      } else {
        // No free place: shorten the label rather than cover a node.
        if (placed && placed.cost > 0) {
          const short = shortLabel(text);
          if (short !== text) {
            const again = placeLabelWithCost(pts, labelWidth(short), all);
            if (again && again.cost < placed.cost) {
              placed = again;
              shown = short;
            }
          }
        }
        // Still no free place: a bare ellipsis, else no label on the line. The inspector keeps the full text.
        let hidden = false;
        if (placed && placed.cost > 0) {
          const dots = placeLabelWithCost(pts, labelWidth("\u2026"), all);
          if (dots && dots.cost === 0) {
            placed = dots;
            shown = "\u2026";
          } else {
            hidden = true;
          }
        }
        if (placed) {
          out.set(e.key, { ...placed.rect, text: shown, full: text, truncated: shown !== text, hidden });
          if (!hidden) obstacles.push(placed.rect);
        }
      }
    }
    if (wantMark && dep) {
      const lab = out.get(e.key);
      marks.set(e.key, placeMark(pts, lab ? [...obstacles, lab] : [...obstacles], others, lab));
    }
  }
  return { labels: out, marks };
}

export function placeEdgeLabels(vg: VisibleGraph, layout: LayoutResult, routeOf: (e: VisibleEdge) => Pt[] | undefined): Map<string, PlacedLabel> {
  return placeEdgeDecor(vg, layout, routeOf).labels;
}

function markBox(points: Pt[]): Rect {
  const pts = simplify(points);
  let best = 0;
  let bestLen = -1;
  for (let i = 0; i < pts.length - 1; i++) {
    const len = Math.hypot(pts[i + 1].x - pts[i].x, pts[i + 1].y - pts[i].y);
    if (len > bestLen) {
      bestLen = len;
      best = i;
    }
  }
  const mx = (pts[best].x + pts[best + 1].x) / 2;
  const my = (pts[best].y + pts[best + 1].y) / 2;
  return { x: mx - 9, y: my - 9, w: 18, h: 18 };
}
