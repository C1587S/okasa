/**
 * Wires of tracked links. A tracked link is drawn from the row
 * it leaves to the row it reaches. Where the face draws no row (an operation, the card face, a hidden node) the wire
 * uses the node port, so a drawn link runs row, operation, row. A wire replaces the quiet edge it rides on and follows
 * its route. One wire per channel and port pair: a wire that carries several links lists their ids.
 * Pure: the layout, the open tracks and the row positions in, wires out.
 */
import type { Pt } from "./geometry";
import type { VisibleGraph } from "./graph";
import type { LayoutResult } from "./layout";
import type { Detail, EdgeView, Face, NodeView, ViewPayload } from "./payload";
import { drawnRows } from "./rowfacts";
import type { ChannelNo, Highlight } from "./tracks";

export interface Wire {
  id: string;
  channel: ChannelNo;
  /** Key of the visible edge the wire rides on. */
  edgeKey: string;
  /** Key of the payload edge of its first link. */
  payloadEdge: string;
  links: string[];
  source: string;
  target: string;
  sourceHandle: string;
  targetHandle: string;
  /** The wire leaves a row (it ends on a row port dot). */
  fromRow: boolean;
  toRow: boolean;
  points: Pt[];
  /** True when `points` are the four points of a cubic curve, else an orthogonal polyline. */
  cubic: boolean;
}

export interface WireInput {
  payload: ViewPayload;
  vg: VisibleGraph;
  layout: LayoutResult;
  hl: Highlight | null;
  face: Face;
  detail: Detail;
  vertical: boolean;
  /** Centre of a drawn row, from the top of its node, as measured. Undefined when unknown. */
  rowY?: (nodeId: string, rowId: string) => number | undefined;
  /** Arrangement: only `layered` routes are orthogonal and worth following. */
  layered?: boolean;
}

/** Height of the port of a node at the side: the middle of a table header, of a pill, of a tui title rule. */
export function headerY(face: Face, h: number): number {
  if (face === "table") return 14;
  if (face === "tui") return 10;
  return h / 2;
}

/** Centre of a row in a face without a measurement: the row geometry of the face. */
export function fallbackRowY(face: Face, index: number, rowH = 22): number {
  if (face === "tui") return 20 + index * 20 + 10;
  return 32 + index * rowH + rowH / 2;
}

const near = (a: number, b: number) => Math.abs(a - b) < 0.5;

/** Remove repeated points and points in the middle of a straight run. */
function simplify(pts: Pt[]): Pt[] {
  const out: Pt[] = [];
  for (const p of pts) {
    const last = out[out.length - 1];
    if (last && near(last.x, p.x) && near(last.y, p.y)) continue;
    if (out.length >= 2) {
      const a = out[out.length - 2];
      const b = last!;
      if ((near(a.x, b.x) && near(b.x, p.x)) || (near(a.y, b.y) && near(b.y, p.y))) out.pop();
    }
    out.push(p);
  }
  return out;
}

/**
 * The route of a wire in a left to right layered layout: the quiet edge's route, with a short jog at each end from the
 * row's height to the height where the route leaves or enters the node. The jog sits 12 px from the node side.
 */
export function followRoute(route: Pt[], from: Pt, to: Pt): Pt[] {
  if (route.length < 2) return [from, to];
  const p0 = route[0];
  const q = route[route.length - 1];
  const first = route[1];
  const before = route[route.length - 2];
  const room = (a: number, b: number) => Math.max(4, Math.min(12, Math.abs(b - a) / 2));
  const xs = from.x + room(p0.x, first.x === p0.x ? p0.x + 24 : first.x);
  const xe = to.x - room(before.x === q.x ? q.x - 24 : before.x, q.x);
  if (route.length === 2 && near(p0.y, q.y)) {
    // A straight route: one jog in the middle.
    const xm = (from.x + to.x) / 2;
    return simplify([from, { x: xm, y: from.y }, { x: xm, y: to.y }, to]);
  }
  const mid = route.slice(1, -1);
  return simplify([from, { x: xs, y: from.y }, { x: xs, y: p0.y }, ...mid, { x: xe, y: q.y }, { x: xe, y: to.y }, to]);
}

/**
 * An orthogonal route from port to port, leaving and entering along the port's direction. It replaces the free curve:
 * every wire in every arrangement is made of horizontal and vertical runs.
 */
export function elbowRoute(from: Pt, fromDir: Pt, to: Pt, toDir: Pt, stub = 12): Pt[] {
  const s = { x: from.x + fromDir.x * stub, y: from.y + fromDir.y * stub };
  const e = { x: to.x - toDir.x * stub, y: to.y - toDir.y * stub };
  const fromH = fromDir.x !== 0;
  const toH = toDir.x !== 0;
  if (fromH && toH) {
    if (s.x <= e.x) {
      const xm = (s.x + e.x) / 2;
      return simplify([from, { x: xm, y: from.y }, { x: xm, y: to.y }, to]);
    }
    const ym = (from.y + to.y) / 2;
    return simplify([from, s, { x: s.x, y: ym }, { x: e.x, y: ym }, e, to]);
  }
  if (!fromH && !toH) {
    if (s.y <= e.y) {
      const ym = (s.y + e.y) / 2;
      return simplify([from, { x: from.x, y: ym }, { x: to.x, y: ym }, to]);
    }
    const xm = (from.x + to.x) / 2;
    return simplify([from, s, { x: xm, y: s.y }, { x: xm, y: e.y }, e, to]);
  }
  if (fromH) return simplify([from, s, { x: e.x, y: s.y }, e, to]);
  return simplify([from, s, { x: s.x, y: e.y }, e, to]);
}

const swapXY = (p: Pt): Pt => ({ x: p.y, y: p.x });

/** Shift a polyline by `d` px to the right of its direction of travel. Orthogonal corners keep their angle. */
export function offsetPolyline(pts: Pt[], d: number): Pt[] {
  if (d === 0 || pts.length < 2) return pts;
  const normal = (a: Pt, b: Pt) => {
    const len = Math.hypot(b.x - a.x, b.y - a.y) || 1;
    // Right of the direction (x right, y down): (-dy, dx).
    return { x: -(b.y - a.y) / len, y: (b.x - a.x) / len };
  };
  return pts.map((p, i) => {
    const n1 = i > 0 ? normal(pts[i - 1], p) : normal(p, pts[i + 1]);
    const n2 = i < pts.length - 1 ? normal(p, pts[i + 1]) : n1;
    const dot = n1.x * n2.x + n1.y * n2.y;
    const s = d / (1 + Math.max(-0.9, dot));
    return { x: p.x + (n1.x + n2.x) * s, y: p.y + (n1.y + n2.y) * s };
  });
}

/** The wires of every open track. */
export function linkWires(input: WireInput): Wire[] {
  const { payload, vg, layout, hl, face, detail, vertical } = input;
  if (!hl) return [];
  const nodeById = new Map((payload.nodes ?? []).map((n) => [n.id, n]));
  const edgeOfLink = new Map<string, { edge: EdgeView; target: string | null; source: string }>();
  for (const e of payload.edges ?? []) for (const k of e.links ?? []) edgeOfLink.set(k.id, { edge: e, target: k.target ?? null, source: k.source });
  const drawnIndex = new Map<string, Map<string, number>>();
  const rowsOf = (n: NodeView) => {
    let m = drawnIndex.get(n.id);
    if (!m) {
      m = new Map(drawnRows(face, n, detail).map((r, i) => [r.id, i]));
      drawnIndex.set(n.id, m);
    }
    return m;
  };
  const visibleEdge = (key: string) => vg.edges.find((ve) => ve.keys.includes(key));
  const byKey = new Map<string, Wire>();
  const sharing = new Map<string, ChannelNo[]>();
  for (const { n, track } of hl.channels) {
    for (const linkId of track.links ?? []) {
      const hit = edgeOfLink.get(linkId);
      if (!hit) continue;
      const { edge, target, source } = hit;
      const vs = vg.represent.get(edge.source);
      const vt = vg.represent.get(edge.target);
      if (!vs || !vt || vs === vt) continue;
      const ve = visibleEdge(edge.key);
      if (!ve) continue;
      const sNode = nodeById.get(edge.source);
      const tNode = nodeById.get(edge.target);
      const fromRow = vs === edge.source && !!sNode && rowsOf(sNode).has(source);
      const toRow = vt === edge.target && !!tNode && target !== null && rowsOf(tNode).has(target);
      const sourceHandle = fromRow ? `out:${source}` : `out:${vs}`;
      const targetHandle = toRow ? `in:${target}` : `in:${vt}`;
      const id = `link:${n}:${sourceHandle}->${targetHandle}`;
      const had = byKey.get(id);
      if (had) {
        if (!had.links.includes(linkId)) had.links.push(linkId);
        continue;
      }
      const sb = layout.abs.get(vs);
      const tb = layout.abs.get(vt);
      if (!sb || !tb) continue;
      const rowPoint = (box: typeof sb, nodeId: string, rowId: string, side: "in" | "out") => {
        const node = nodeById.get(nodeId)!;
        const idx = rowsOf(node).get(rowId) ?? 0;
        const y = input.rowY?.(nodeId, rowId) ?? fallbackRowY(face, idx);
        return { x: side === "out" ? box.x + box.w : box.x, y: box.y + y };
      };
      // A node without a row of the link: its anchor (the pill, the header, the formula) when the layout has one, so a
      // wire through an operation leaves the pill, not the end of its caption (canvas part C, item 2).
      const nodePoint = (box: typeof sb, side: "in" | "out", id: string) => {
        if (vertical) return { x: box.x + box.w / 2, y: side === "out" ? box.y + box.h : box.y };
        const a = layout.anchors?.get(id);
        if (a) return { x: side === "out" ? box.x + a.x + a.w : box.x + a.x, y: box.y + a.y + a.h / 2 };
        return { x: side === "out" ? box.x + box.w : box.x, y: box.y + headerY(face, box.h) };
      };
      const from = fromRow ? rowPoint(sb, edge.source, source, "out") : nodePoint(sb, "out", vs);
      const to = toRow ? rowPoint(tb, edge.target, target!, "in") : nodePoint(tb, "in", vt);
      const lanes = sharing.get(ve.key) ?? [];
      const lane = lanes.filter((c) => c < n).length;
      if (!lanes.includes(n)) sharing.set(ve.key, [...lanes, n]);
      const route = layout.edges.get(ve.key);
      // A top to bottom layout follows the ELK route with the axes swapped, when both ends are on a node side.
      // Free arrangements keep the box-side routes of their own wires, which can leave a row backwards: they take elbows.
      const hasRoute = input.layered !== false && !!route && route.length >= 2;
      const orthogonal = hasRoute && !vertical;
      const vertRoute = hasRoute && vertical && !fromRow && !toRow && ve.target === vt;
      let points: Pt[];
      const cubic = false;
      if (orthogonal && ve.target !== vt && layout.abs.has(ve.target)) {
        // The quiet edge ends at the frame of a group (one wire per group). Inside the frame the wire runs down one lane
        // left of every member, then straight into its row, so it never crosses the pill of another member.
        const q = route![route!.length - 1];
        const xs = vg.nodes.filter((n) => vg.parentOf.get(n.id) === ve.target).map((n) => layout.abs.get(n.id)?.x ?? Infinity);
        const lane = Math.max(q.x + 4, Math.min(to.x, ...xs) - 10);
        points = simplify([...followRoute(route!, from, q), { x: lane, y: q.y }, { x: lane, y: to.y }, to]);
      } else if (orthogonal) {
        points = followRoute(route!, from, to);
      } else if (vertRoute) {
        points = followRoute(route!.map(swapXY), swapXY(from), swapXY(to)).map(swapXY);
      } else {
        const fromDir = fromRow || !vertical ? { x: 1, y: 0 } : { x: 0, y: 1 };
        const toDir = toRow || !vertical ? { x: 1, y: 0 } : { x: 0, y: 1 };
        points = elbowRoute(from, fromDir, to, toDir);
      }
      // A second track on the same edge runs 3.5 px to the right of the first, in the direction of flow.
      if (lane > 0) points = offsetPolyline(points, 3.5 * lane);
      byKey.set(id, { id, channel: n, edgeKey: ve.key, payloadEdge: edge.key, links: [linkId], source: vs, target: vt, sourceHandle, targetHandle, fromRow, toRow, points, cubic });
    }
  }
  return [...byKey.values()];
}

/** Keys of the visible edges that a wire replaces. */
export function replacedEdges(wires: readonly Wire[]): Set<string> {
  return new Set(wires.map((w) => w.edgeKey));
}
