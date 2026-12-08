export interface Pt {
  x: number;
  y: number;
}

const f = (n: number) => (Math.round(n * 100) / 100).toString();

/** Drop repeated points and points on a straight run. */
export function simplify(points: Pt[]): Pt[] {
  const out: Pt[] = [];
  for (const p of points) {
    const last = out[out.length - 1];
    if (last && Math.abs(last.x - p.x) < 0.01 && Math.abs(last.y - p.y) < 0.01) continue;
    out.push(p);
  }
  return out;
}

/** One corner radius for every wire, and one distance between parallel wires. Same values as the static figures. */
export const WIRE_RADIUS = 6;
export const WIRE_LANE = 12;

/** A polyline with rounded corners. The end stops `trim` px short, to leave room for an arrow head. */
export function roundedPath(points: Pt[], radius = WIRE_RADIUS, trim = 0): string {
  const pts = simplify(points);
  if (pts.length < 2) return "";
  if (trim > 0) {
    const a = pts[pts.length - 2];
    const b = pts[pts.length - 1];
    const len = Math.hypot(b.x - a.x, b.y - a.y);
    if (len > trim) {
      pts[pts.length - 1] = { x: b.x - ((b.x - a.x) / len) * trim, y: b.y - ((b.y - a.y) / len) * trim };
    }
  }
  let d = `M${f(pts[0].x)},${f(pts[0].y)}`;
  for (let i = 1; i < pts.length - 1; i++) {
    const p0 = pts[i - 1];
    const p1 = pts[i];
    const p2 = pts[i + 1];
    const l1 = Math.hypot(p1.x - p0.x, p1.y - p0.y);
    const l2 = Math.hypot(p2.x - p1.x, p2.y - p1.y);
    const r = Math.min(radius, l1 / 2, l2 / 2);
    if (r < 0.5) {
      d += ` L${f(p1.x)},${f(p1.y)}`;
      continue;
    }
    const ax = p1.x - ((p1.x - p0.x) / l1) * r;
    const ay = p1.y - ((p1.y - p0.y) / l1) * r;
    const bx = p1.x + ((p2.x - p1.x) / l2) * r;
    const by = p1.y + ((p2.y - p1.y) / l2) * r;
    d += ` L${f(ax)},${f(ay)} Q${f(p1.x)},${f(p1.y)} ${f(bx)},${f(by)}`;
  }
  const last = pts[pts.length - 1];
  d += ` L${f(last.x)},${f(last.y)}`;
  return d;
}

/** Position and angle (degrees) of the arrow head at the end of a polyline. */
export function arrowAt(points: Pt[]): { x: number; y: number; angle: number } | null {
  const pts = simplify(points);
  if (pts.length < 2) return null;
  const a = pts[pts.length - 2];
  const b = pts[pts.length - 1];
  return { x: b.x, y: b.y, angle: (Math.atan2(b.y - a.y, b.x - a.x) * 180) / Math.PI };
}

/** Midpoint of the longest segment. Good place for a label. */
export function labelPoint(points: Pt[]): Pt | null {
  const pts = simplify(points);
  if (pts.length < 2) return null;
  let best = 0;
  let bestLen = -1;
  for (let i = 0; i < pts.length - 1; i++) {
    const len = Math.hypot(pts[i + 1].x - pts[i].x, pts[i + 1].y - pts[i].y);
    if (len > bestLen) {
      bestLen = len;
      best = i;
    }
  }
  return { x: (pts[best].x + pts[best + 1].x) / 2, y: (pts[best].y + pts[best + 1].y) / 2 };
}

/** Width estimate of an edge label in px (11 px text with padding). */
export const labelWidth = (text: string): number => Math.ceil(text.length * 6.2 + 10);

/**
 * Where an edge label sits. On the longest segment, centred, but never over the arrow head at the end:
 * the label stays 16 px clear of the tip. When the segment is too short for that, the label moves
 * beside the line instead of on it.
 */
export function labelPlacement(points: Pt[], width: number, height = 16): Pt | null {
  const pts = simplify(points);
  if (pts.length < 2) return null;
  let best = 0;
  let bestLen = -1;
  for (let i = 0; i < pts.length - 1; i++) {
    const len = Math.hypot(pts[i + 1].x - pts[i].x, pts[i + 1].y - pts[i].y);
    if (len > bestLen) {
      bestLen = len;
      best = i;
    }
  }
  const a = pts[best];
  const b = pts[best + 1];
  const last = best === pts.length - 2;
  const ux = (b.x - a.x) / bestLen;
  const uy = (b.y - a.y) / bestLen;
  const horizontal = Math.abs(ux) >= Math.abs(uy);
  const need = horizontal ? width : height;
  const tip = last ? 16 : 0;
  if (bestLen - tip >= need + 4) {
    const end = bestLen - tip;
    const t = end / 2;
    return { x: a.x + ux * t, y: a.y + uy * t };
  }
  // Too short for the label on the line. Put it beside the segment, at its middle.
  const mx = (a.x + b.x) / 2;
  const my = (a.y + b.y) / 2;
  return horizontal ? { x: mx, y: my - height / 2 - 6 } : { x: mx + width / 2 + 8, y: my };
}

/** Straight fallback between two boxes when ELK gave no route. */
export function straightRoute(
  a: { x: number; y: number; w: number; h: number },
  b: { x: number; y: number; w: number; h: number },
  horizontal: boolean,
): Pt[] {
  return horizontal
    ? [
        { x: a.x + a.w, y: a.y + a.h / 2 },
        { x: b.x, y: b.y + b.h / 2 },
      ]
    : [
        { x: a.x + a.w / 2, y: a.y + a.h },
        { x: b.x + b.w / 2, y: b.y },
      ];
}
