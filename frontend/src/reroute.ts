import type { Pt } from "./geometry";
import type { VisibleGraph } from "./graph";
import type { Direction } from "./payload";

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export const routeLength = (pts: Pt[]): number => pts.reduce((sum, p, i) => (i === 0 ? 0 : sum + Math.hypot(p.x - pts[i - 1].x, p.y - pts[i - 1].y)), 0);

/**
 * Boxes of every visible node and collapsed card, by id. A stack (an array of jobs) is its front card. Its back layers are two thin
 * boxes `id#r` and `id#b`: no edge crosses them, except the edges of the stack itself, which leave from the front card across them.
 */
export function nodeBoxes(vg: VisibleGraph, abs: ReadonlyMap<string, Rect>, stacks: ReadonlySet<string> = new Set()): Map<string, Rect> {
  const out = new Map<string, Rect>();
  for (const id of [...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)]) {
    const b = abs.get(id);
    if (!b) continue;
    if (stacks.has(id)) {
      const o = STACK_OFFSET;
      out.set(id, { x: b.x, y: b.y, w: b.w - o, h: b.h - o });
      out.set(`${id}#r`, { x: b.x + b.w - o, y: b.y + o, w: o, h: b.h - o });
      out.set(`${id}#b`, { x: b.x + o, y: b.y + b.h - o, w: b.w - o, h: o });
    } else out.set(id, b);
  }
  return out;
}

/** Edges keep this far from a group border when they run along it. The brief asks for 8 px, 12 leaves a margin. */
export const BORDER_CLEAR = 12;

export interface Violation {
  rule: 1 | 2;
  at: Pt;
  with: string;
}

/** Points of a polyline every `step` px, without the last `skip` px at each end. */
export function samplePolyline(pts: Pt[], step = 2, skip = 2): Pt[] {
  const total = routeLength(pts);
  const out: Pt[] = [];
  let walked = 0;
  for (let i = 0; i < pts.length - 1; i++) {
    const a = pts[i];
    const b = pts[i + 1];
    const len = Math.hypot(b.x - a.x, b.y - a.y);
    for (let d = 0; d < len; d += step) {
      const at = walked + d;
      if (at < skip || at > total - skip) continue;
      out.push({ x: a.x + ((b.x - a.x) * d) / (len || 1), y: a.y + ((b.y - a.y) * d) / (len || 1) });
    }
    walked += len;
  }
  return out;
}

const inside = (p: Pt, r: Rect, pad = 0) => p.x > r.x - pad && p.x < r.x + r.w + pad && p.y > r.y - pad && p.y < r.y + r.h + pad;

/**
 * Rule 1: no sample of the polyline lies inside any node box, the two ends included (the last 2 px at each end are skipped).
 * Rule 2: none lies inside a group header, and no stretch of more than 16 px runs along a group border closer than 8 px.
 */
export function auditRoute(pts: Pt[], nodes: ReadonlyMap<string, Rect>, headers: ReadonlyMap<string, Rect>, groups: ReadonlyMap<string, Rect>, own: readonly string[] = []): Violation[] {
  const out: Violation[] = [];
  const samples = samplePolyline(pts);
  for (const p of samples) {
    for (const [id, r] of nodes) if (inside(p, r) && !(id.includes("#") && own.includes(id.split("#")[0]))) out.push({ rule: 1, at: p, with: id });
    for (const [id, r] of headers) if (inside(p, r)) out.push({ rule: 2, at: p, with: `${id} header` });
  }
  for (let i = 0; i < pts.length - 1; i++) {
    const a = pts[i];
    const b = pts[i + 1];
    const horizontal = Math.abs(a.y - b.y) < 0.01;
    const vertical = Math.abs(a.x - b.x) < 0.01;
    if (!horizontal && !vertical) continue;
    for (const [id, g] of groups) {
      const lines = horizontal ? [g.y, g.y + g.h] : [g.x, g.x + g.w];
      const along = horizontal ? [Math.min(a.x, b.x), Math.max(a.x, b.x), g.x, g.x + g.w] : [Math.min(a.y, b.y), Math.max(a.y, b.y), g.y, g.y + g.h];
      const overlap = Math.min(along[1], along[3]) - Math.max(along[0], along[2]);
      if (overlap <= 16) continue;
      const c = horizontal ? a.y : a.x;
      for (const l of lines) if (Math.abs(c - l) < BORDER_CLEAR) out.push({ rule: 2, at: a, with: `${id} border` });
    }
  }
  return out;
}

export type Dir = 0 | 1 | 2 | 3; // right, down, left, up
const DX = [1, 0, -1, 0];
const DY = [0, 1, 0, -1];
const STEP = 10;

/** Side of a box on which a point lies, as the outward direction. */
function sideOf(p: Pt, r: Rect): Dir {
  const d = [Math.abs(p.x - (r.x + r.w)), Math.abs(p.y - (r.y + r.h)), Math.abs(p.x - r.x), Math.abs(p.y - r.y)];
  return d.indexOf(Math.min(...d)) as Dir;
}

class Heap {
  private a: { k: number; v: number }[] = [];
  get size() {
    return this.a.length;
  }
  push(k: number, v: number) {
    const a = this.a;
    a.push({ k, v });
    let i = a.length - 1;
    while (i > 0) {
      const p = (i - 1) >> 1;
      if (a[p].k <= a[i].k) break;
      [a[p], a[i]] = [a[i], a[p]];
      i = p;
    }
  }
  /** Key of the entry the last `pop` returned. */
  lastKey = 0;
  pop(): number {
    const a = this.a;
    const top = a[0];
    this.lastKey = top.k;
    const last = a.pop()!;
    if (a.length > 0) {
      a[0] = last;
      let i = 0;
      for (;;) {
        const l = 2 * i + 1;
        const r = l + 1;
        let m = i;
        if (l < a.length && a[l].k < a[m].k) m = l;
        if (r < a.length && a[r].k < a[m].k) m = r;
        if (m === i) break;
        [a[m], a[i]] = [a[i], a[m]];
        i = m;
      }
    }
    return top.v;
  }
}

export interface RouteWorld {
  nodes: Map<string, Rect>;
  headers: Map<string, Rect>;
  groups: Map<string, Rect>;
}

function simplify(pts: Pt[]): Pt[] {
  const out: Pt[] = [];
  for (const p of pts) {
    const last = out[out.length - 1];
    if (last && Math.abs(last.x - p.x) < 0.01 && Math.abs(last.y - p.y) < 0.01) continue;
    out.push(p);
  }
  for (let i = out.length - 2; i > 0; i--) {
    const a = out[i - 1];
    const b = out[i];
    const c = out[i + 1];
    if ((Math.abs(a.x - b.x) < 0.01 && Math.abs(b.x - c.x) < 0.01) || (Math.abs(a.y - b.y) < 0.01 && Math.abs(b.y - c.y) < 0.01)) out.splice(i, 1);
  }
  return out;
}

/** A hop of a few px at a port (a grid snap) becomes a straight run: the run before it moves onto the port line. */
function removeJogs(pts: Pt[]): Pt[] {
  const out = pts.slice();
  const fix = (a: number, b: number, c: number, d: number) => {
    // points a..d, the hop is b->c, a->b and c->d are the long runs
    const A = out[a];
    const B = out[b];
    const C = out[c];
    const D = out[d];
    if (!A || !B || !C || !D) return;
    const hop = Math.hypot(C.x - B.x, C.y - B.y);
    if (hop >= 8 || hop < 0.01) return;
    const hz = Math.abs(C.y - B.y) < 0.01;
    if (hz) return;
    // vertical hop: A->B and C->D horizontal. Move B onto the D line.
    if (Math.abs(A.y - B.y) < 0.01 && Math.abs(C.y - D.y) < 0.01) {
      out[a] = { x: A.x, y: D.y };
      out.splice(b, 2);
    }
  };
  const n = out.length;
  if (n >= 4) fix(n - 4, n - 3, n - 2, n - 1);
  return simplify(out);
}

/**
 * An orthogonal route from the port `s` of the box `from` to the port `t` of the box `to`.
 * It leaves and enters on the sides where the ports lie. It crosses no node box, no group header, runs along no group border,
 * and keeps away from the cells of routes already placed. Cost: length, bends, nearness to boxes and borders, shared cells.
 * Returns null when no clean route exists. Pure.
 */
export function routeClean(s: Pt, from: Rect, t: Pt, to: Rect, world: RouteWorld, used: Set<number>, bounds: Rect, sSide: Dir = sideOf(s, from), tSide: Dir = sideOf(t, to), clear = 7, limit?: Rect): Pt[] | null {
  const ox = Math.floor(bounds.x / STEP) * STEP;
  const oy = Math.floor(bounds.y / STEP) * STEP;
  const cols = Math.ceil(bounds.w / STEP) + 2;
  const rows = Math.ceil(bounds.h / STEP) + 2;
  const cx = (i: number) => ox + i * STEP;
  const cy = (j: number) => oy + j * STEP;
  const boxes = [...world.nodes.values()];
  const heads = [...world.headers.values()];
  const near = new Map<number, number>();
  const cell = (i: number, j: number) => j * cols + i;
  const cost = (i: number, j: number): number => {
    const key = cell(i, j);
    const hit = near.get(key);
    if (hit !== undefined) return hit;
    const p = { x: cx(i), y: cy(j) };
    let c = 0;
    // A search held to a region (a long route on a large canvas) sees nothing outside it.
    if (limit && !inside(p, limit)) {
      near.set(key, Infinity);
      return Infinity;
    }
    for (const r of boxes) {
      if (inside(p, r)) {
        c = Infinity;
        break;
      }
      if (inside(p, r, clear)) c += 14;
      else if (inside(p, r, 26)) {
        // A gentle push toward the middle of a gutter.
        const dx = Math.max(0, r.x - p.x, p.x - (r.x + r.w));
        const dy = Math.max(0, r.y - p.y, p.y - (r.y + r.h));
        c += (26 - Math.hypot(dx, dy)) * 0.35;
      }
    }
    if (c !== Infinity) {
      for (const r of heads) {
        if (inside(p, r, 2)) {
          c = Infinity;
          break;
        }
      }
    }
    if (c !== Infinity) {
      for (const g of world.groups.values()) {
        if (Math.abs(p.y - g.y) < BORDER_CLEAR + 1 || Math.abs(p.y - (g.y + g.h)) < BORDER_CLEAR + 1) {
          if (p.x > g.x && p.x < g.x + g.w) c += 40;
        }
        if (Math.abs(p.x - g.x) < BORDER_CLEAR + 1 || Math.abs(p.x - (g.x + g.w)) < BORDER_CLEAR + 1) {
          if (p.y > g.y && p.y < g.y + g.h) c += 40;
        }
      }
    }
    if (c !== Infinity && used.has(key)) c += 60;
    near.set(key, c);
    return c;
  };
  // The first and last free cell on the port sides.
  const endCell = (p: Pt, r: Rect, side: Dir): { i: number; j: number; q: Pt } | null => {
    let best: { i: number; j: number; q: Pt; d: number } | null = null;
    for (let k = 0; k < 4; k++) {
      for (let off = -1; off <= 2; off++) {
        let i: number;
        let j: number;
        if (side === 0 || side === 2) {
          const x = side === 0 ? Math.max(r.x + r.w + 6, p.x + 6) : Math.min(r.x - 6, p.x - 6);
          i = side === 0 ? Math.ceil((x - ox) / STEP) + (k >> 1) * 0 + Math.floor(k / 2) : Math.floor((x - ox) / STEP) - Math.floor(k / 2);
          j = Math.floor((p.y - oy) / STEP) + off;
        } else {
          const y = side === 1 ? Math.max(r.y + r.h + 6, p.y + 6) : Math.min(r.y - 6, p.y - 6);
          j = side === 1 ? Math.ceil((y - oy) / STEP) + Math.floor(k / 2) : Math.floor((y - oy) / STEP) - Math.floor(k / 2);
          i = Math.floor((p.x - ox) / STEP) + off;
        }
        if (i < 0 || j < 0 || i >= cols || j >= rows) continue;
        if (cost(i, j) === Infinity) continue;
        const d = Math.abs(cx(i) - p.x) + Math.abs(cy(j) - p.y) + Math.floor(k / 2) * 4;
        if (!best || d < best.d) {
          const q: Pt = side === 0 || side === 2 ? { x: cx(i), y: p.y } : { x: p.x, y: cy(j) };
          best = { i, j, q, d };
        }
      }
      if (best) break;
    }
    return best;
  };
  const a = endCell(s, from, sSide);
  const b = endCell(t, to, tSide);
  if (!a || !b) return null;
  const arrive = ((tSide + 2) % 4) as Dir;
  const N = cols * rows * 4;
  const g = new Float64Array(N).fill(Infinity);
  const prev = new Int32Array(N).fill(-1);
  const heap = new Heap();
  const start = cell(a.i, a.j) * 4 + sSide;
  g[start] = 0;
  heap.push(0, start);
  const goalCell = cell(b.i, b.j);
  void arrive;
  const h = (i: number, j: number) => (Math.abs(i - b.i) + Math.abs(j - b.j)) * STEP;
  let expanded = 0;
  let goalState = -1;
  while (heap.size > 0 && expanded < 400000) {
    const cur = heap.pop();
    // An entry pushed before its state got a cheaper cost is stale. Expanding it again finds nothing better, so skip it
    // without spending a step: a long route on a large canvas then does not run out of steps.
    {
      const c0 = (cur - (cur % 4)) / 4;
      const i0 = c0 % cols;
      if (heap.lastKey - h(i0, (c0 - i0) / cols) > g[cur] + 1e-6) continue;
    }
    expanded++;
    if ((cur - (cur % 4)) / 4 === goalCell && (cur % 4) !== tSide) {
      goalState = cur;
      break;
    }
    const d = (cur % 4) as Dir;
    const c = (cur - d) / 4;
    const i = c % cols;
    const j = (c - i) / cols;
    for (let nd = 0; nd < 4; nd++) {
      if (nd === (d + 2) % 4) continue;
      const ni = i + DX[nd];
      const nj = j + DY[nd];
      if (ni < 0 || nj < 0 || ni >= cols || nj >= rows) continue;
      const cc = cost(ni, nj);
      if (cc === Infinity) continue;
      const turn = nd === d ? 0 : 24;
      const ns = cell(ni, nj) * 4 + nd;
      const ng = g[cur] + STEP + cc + turn;
      if (ng < g[ns]) {
        g[ns] = ng;
        prev[ns] = cur;
        heap.push(ng + h(ni, nj), ns);
      }
    }
  }
  if (goalState < 0) return null;
  const cells: Pt[] = [];
  for (let cur = goalState; cur >= 0; cur = prev[cur]) {
    const c = (cur - (cur % 4)) / 4;
    const i = c % cols;
    cells.push({ x: cx(i), y: cy((c - i) / cols) });
  }
  cells.reverse();
  const path = removeJogs(simplify([s, a.q, ...cells, b.q, t]));
  return path;
}

/** Does a polyline run back over itself along one line? */
export function doublesBack(pts: Pt[]): boolean {
  for (let i = 0; i + 2 < pts.length; i++) {
    const a = pts[i];
    const b = pts[i + 1];
    const c = pts[i + 2];
    if (Math.abs(a.y - b.y) < 0.01 && Math.abs(b.y - c.y) < 0.01 && (b.x - a.x) * (c.x - b.x) < 0) return true;
    if (Math.abs(a.x - b.x) < 0.01 && Math.abs(b.x - c.x) < 0.01 && (b.y - a.y) * (c.y - b.y) < 0) return true;
  }
  return false;
}

/** The port of a box on a given side, as near as possible to a point. */
function portOn(p: Pt, r: Rect, side: Dir): Pt {
  const cl = (v: number, lo: number, hi: number) => Math.max(lo + 10, Math.min(hi - 10, v));
  if (side === 0) return { x: r.x + r.w, y: cl(p.y, r.y, r.y + r.h) };
  if (side === 2) return { x: r.x, y: cl(p.y, r.y, r.y + r.h) };
  if (side === 1) return { x: cl(p.x, r.x, r.x + r.w), y: r.y + r.h };
  return { x: cl(p.x, r.x, r.x + r.w), y: r.y };
}

/** Ports spread along one side of a box, nearest to `near` first. */
function sideSamples(r: Rect, side: Dir, near: Pt): Pt[] {
  const pts: Pt[] = [];
  for (const f of [0.1, 0.25, 0.4, 0.5, 0.6, 0.75, 0.85, 0.92, 0.97]) {
    pts.push(side === 0 ? { x: r.x + r.w, y: r.y + r.h * f } : side === 2 ? { x: r.x, y: r.y + r.h * f } : side === 1 ? { x: r.x + r.w * f, y: r.y + r.h } : { x: r.x + r.w * f, y: r.y });
  }
  return pts.sort((a, b) => Math.hypot(a.x - near.x, a.y - near.y) - Math.hypot(b.x - near.x, b.y - near.y));
}

/** Flow sides: an edge leaves on `exit` and enters on `entry`. */
export function flowSides(direction: Direction): { exit: Dir; entry: Dir } {
  return direction === "TB" ? { exit: 1, entry: 3 } : { exit: 0, entry: 2 };
}

/** Do two boxes share a rank, that is, overlap along the flow axis? */
export function sameRank(a: Rect, b: Rect, direction: Direction): boolean {
  return direction === "TB" ? a.y < b.y + b.h && b.y < a.y + a.h : a.x < b.x + b.w && b.x < a.x + a.w;
}

/** Offset of the back layers of an array stack. The front card is smaller than the box by this much. */
export const STACK_OFFSET = 12;

/**
 * Rule 5: an edge leaves its source on the flow side and enters its target on the entry side, heading away from and into the box.
 * A control edge between two nodes of one rank may use a side. Returns the faults found.
 */
export function auditSides(pts: Pt[], from: Rect, to: Rect, kind: string, direction: Direction): string[] {
  if (pts.length < 2) return [];
  if (kind === "control" && sameRank(from, to, direction)) return [];
  const { exit, entry } = flowSides(direction);
  const out: string[] = [];
  const ss = sideOf(pts[0], from);
  const ts = sideOf(pts[pts.length - 1], to);
  if (ss !== exit) out.push(`leaves on side ${ss}`);
  if (ts !== entry) out.push(`enters on side ${ts}`);
  const a = pts[0];
  const b = pts[1];
  if ((b.x - a.x) * DX[exit] + (b.y - a.y) * DY[exit] <= 0.01) out.push("first segment does not head away from the source");
  const c = pts[pts.length - 2];
  const d = pts[pts.length - 1];
  const into = ((entry + 2) % 4) as Dir;
  if ((d.x - c.x) * DX[into] + (d.y - c.y) * DY[into] <= 0.01) out.push("last segment does not head into the target");
  return out;
}

/** Rule 7: keys of edges that run parallel to another edge for more than 40 px at a distance of 0.5 to 10 px. */
export function parallelClose(routes: ReadonlyMap<string, Pt[]>, minOverlap = 40, minGap = 10, deps: ReadonlySet<string> = new Set()): Set<string> {
  const segs: { key: string; h: boolean; c: number; lo: number; hi: number }[] = [];
  for (const [key, pts] of routes) {
    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i];
      const b = pts[i + 1];
      if (Math.abs(a.y - b.y) < 0.01 && Math.abs(a.x - b.x) > 0.01) segs.push({ key, h: true, c: a.y, lo: Math.min(a.x, b.x), hi: Math.max(a.x, b.x) });
      else if (Math.abs(a.x - b.x) < 0.01 && Math.abs(a.y - b.y) > 0.01) segs.push({ key, h: false, c: a.x, lo: Math.min(a.y, b.y), hi: Math.max(a.y, b.y) });
    }
  }
  const out = new Set<string>();
  for (let i = 0; i < segs.length; i++) {
    for (let j = i + 1; j < segs.length; j++) {
      const p = segs[i];
      const q = segs[j];
      if (p.key === q.key || p.h !== q.h) continue;
      const gap = Math.abs(p.c - q.c);
      if (gap >= minGap) continue;
      const along = Math.min(p.hi, q.hi) - Math.max(p.lo, q.lo);
      // Edges that share a trunk are allowed, except where a dependency is one of them: its word and mark need clear air.
      if (gap < 0.5) {
        if ((deps.has(p.key) || deps.has(q.key)) && along > 20) {
          out.add(p.key);
          out.add(q.key);
        }
        continue;
      }
      if (along > minOverlap) {
        out.add(p.key);
        out.add(q.key);
      }
    }
  }
  return out;
}

/** The front card of a stack: the box without its back layers. */
export function frontBox(r: Rect, stacked: boolean): Rect {
  return stacked ? { x: r.x, y: r.y, w: r.w - STACK_OFFSET, h: r.h - STACK_OFFSET } : r;
}

/**
 * Ports for dependency edges. Two dependencies on one side of a node never share a port: they are 16 px apart (12 at least),
 * ordered by where their other ends lie. On a stack the port lies on the front card. Returns `key|s` or `key|t` to the point.
 * Only ends that need a change appear. Pure.
 */
export function assignPorts(vg: VisibleGraph, nodes: ReadonlyMap<string, Rect>, edges: ReadonlyMap<string, Pt[]>, stacks: ReadonlySet<string>): Map<string, Pt> {
  interface End {
    id: string;
    pt: Pt;
    other: Pt;
    dep: boolean;
  }
  const groups = new Map<string, { id: string; side: Dir; ends: End[] }>();
  for (const e of vg.edges) {
    const pts = edges.get(e.key);
    if (!pts || pts.length < 2) continue;
    const dep = e.kind === "control" && !!e.dependency;
    // The order of ports follows where the other end of the edge lies: its node, not the next bend.
    const centre = (id: string, fallback: Pt): Pt => {
      const r = nodes.get(id);
      return r ? { x: r.x + r.w / 2, y: r.y + r.h / 2 } : fallback;
    };
    const ends: [string, Pt, Pt, string][] = [
      [e.source, pts[0], centre(e.target, pts[1]), "s"],
      [e.target, pts[pts.length - 1], centre(e.source, pts[pts.length - 2]), "t"],
    ];
    for (const [id, pt, other, tag] of ends) {
      const box = nodes.get(id);
      if (!box) continue;
      const side = sideOf(pt, box);
      const g = groups.get(`${id}|${side}`) ?? { id, side, ends: [] };
      g.ends.push({ id: `${e.key}|${tag}`, pt, other, dep });
      groups.set(`${id}|${side}`, g);
    }
  }
  const out = new Map<string, Pt>();
  for (const g of groups.values()) {
    const box = nodes.get(g.id)!;
    const fb = box;
    const deps = g.ends.filter((x) => x.dep);
    const onFront = (pt: Pt) => (g.side === 0 ? Math.abs(pt.x - (fb.x + fb.w)) : g.side === 2 ? Math.abs(pt.x - fb.x) : g.side === 1 ? Math.abs(pt.y - (fb.y + fb.h)) : Math.abs(pt.y - fb.y)) < 0.5;
    const offFront = stacks.has(g.id) && deps.some((x) => !onFront(x.pt));
    if (deps.length < 2 && !offFront) continue;
    if (deps.length === 0) continue;
    const vertical = g.side === 0 || g.side === 2;
    const lo = (vertical ? fb.y : fb.x) + 10;
    const hi = (vertical ? fb.y + fb.h : fb.x + fb.w) - 10;
    const k = deps.length;
    // Ports on a horizontal side carry words that run across them: they are a word apart. On a vertical side 30 px is enough.
    const want = vertical ? 30 : 92;
    const gap = k > 1 ? Math.max(12, Math.min(want, (hi - lo) / (k - 1))) : 0;
    const at = (v: Pt) => (vertical ? v.y : v.x);
    const sorted = [...deps].sort((p, q) => at(p.other) - at(q.other));
    const mean = sorted.reduce((sum, x) => sum + at(x.pt), 0) / k;
    const start = Math.max(lo, Math.min(hi - (k - 1) * gap, mean - ((k - 1) * gap) / 2));
    sorted.forEach((x, i) => {
      const v = start + i * gap;
      const pt = g.side === 0 ? { x: fb.x + fb.w, y: v } : g.side === 2 ? { x: fb.x, y: v } : g.side === 1 ? { x: v, y: fb.y + fb.h } : { x: v, y: fb.y };
      if (Math.hypot(pt.x - x.pt.x, pt.y - x.pt.y) > 0.5) out.set(x.id, pt);
    });
  }
  return out;
}

/** Soft cost around a route, so later routes keep 10 px away. */
function markRoute(used: Set<number>, pts: Pt[], bounds: Rect) {
  const ox = Math.floor(bounds.x / STEP) * STEP;
  const oy = Math.floor(bounds.y / STEP) * STEP;
  const cols = Math.ceil(bounds.w / STEP) + 2;
  for (const p of samplePolyline(pts, 5, 0)) {
    for (let i = Math.floor((p.x - 9 - ox) / STEP); i <= Math.ceil((p.x + 9 - ox) / STEP); i++) {
      for (let j = Math.floor((p.y - 9 - oy) / STEP); j <= Math.ceil((p.y + 9 - oy) / STEP); j++) {
        if (Math.abs(ox + i * STEP - p.x) < 9.5 && Math.abs(oy + j * STEP - p.y) < 9.5) used.add(j * cols + i);
      }
    }
  }
}

/**
 * ELK leaves small steps (2 to 6 px) between two parallel runs. They read as a kink. The run after the step moves onto the line
 * before it. The ports at both ends stay where they are. Pure.
 */
export function cleanJogs(pts: Pt[], max = 6): Pt[] {
  const out = pts.map((q) => ({ ...q }));
  for (let i = 1; i + 3 < out.length; i++) {
    const a = out[i];
    const b = out[i + 1];
    const c = out[i + 2];
    const prev = out[i - 1];
    const jogY = Math.abs(a.x - b.x) < 0.01 && Math.abs(a.y - b.y) > 0.01 && Math.abs(a.y - b.y) <= max;
    const jogX = Math.abs(a.y - b.y) < 0.01 && Math.abs(a.x - b.x) > 0.01 && Math.abs(a.x - b.x) <= max;
    if (jogY && Math.abs(prev.y - a.y) < 0.01 && Math.abs(b.y - c.y) < 0.01) {
      b.y = a.y;
      c.y = a.y;
    } else if (jogX && Math.abs(prev.x - a.x) < 0.01 && Math.abs(b.x - c.x) < 0.01) {
      b.x = a.x;
      c.x = a.x;
    }
  }
  const dedup: Pt[] = [];
  for (const q of out) {
    const last = dedup[dedup.length - 1];
    if (last && Math.abs(last.x - q.x) < 0.01 && Math.abs(last.y - q.y) < 0.01) continue;
    dedup.push(q);
  }
  for (let i = dedup.length - 2; i > 0; i--) {
    const p0 = dedup[i - 1];
    const p1 = dedup[i];
    const p2 = dedup[i + 1];
    if ((Math.abs(p0.x - p1.x) < 0.01 && Math.abs(p1.x - p2.x) < 0.01) || (Math.abs(p0.y - p1.y) < 0.01 && Math.abs(p1.y - p2.y) < 0.01)) dedup.splice(i, 1);
  }
  return dedup;
}

/** Fixed ports of anchored nodes, by node id: where every edge enters and leaves the box (layout.ts, anchors). */
export type FixedPorts = Map<string, { in: Pt; out: Pt }>;

export interface RerouteOptions {
  /** Boxes that no other edge may enter: the word and the mark of a dependency, widened by 10 px. `key` is the edge they belong to. */
  blocks?: { key: string; rect: Rect }[];
  direction: Direction;
  /** Edges to route again whatever their state. */
  force?: ReadonlySet<string>;
  /** Ids of nodes drawn as an array stack. */
  stacks?: ReadonlySet<string>;
  /** Nodes whose edges meet one point on each side. A new route keeps that point. */
  fixed?: ReadonlyMap<string, { in: Pt; out: Pt }>;
  /** Distance from a box under which a cell costs more. 7 by default. A route that tracks may ride on needs more. */
  clear?: number;
  /** Search first in the region around both ends, this many px beyond them, then everywhere. */
  local?: number;
}

/** The region around two boxes, `pad` px beyond them, inside `bounds`. */
function regionAround(a: Rect, b: Rect, pad: number, bounds: Rect): Rect {
  const l = Math.max(bounds.x, Math.min(a.x, b.x) - pad);
  const t = Math.max(bounds.y, Math.min(a.y, b.y) - pad);
  const r = Math.min(bounds.x + bounds.w, Math.max(a.x + a.w, b.x + b.w) + pad);
  const bt = Math.min(bounds.y + bounds.h, Math.max(a.y + a.h, b.y + b.h) + pad);
  return { x: l, y: t, w: r - l, h: bt - t };
}

/**
 * Give every edge a clean route. An edge is routed again when it crosses a card or a header, runs along a group border,
 * detours, leaves or enters on the wrong side, runs close and parallel to another edge, or shares a port with another dependency.
 * Routing keeps the sides of the flow (see `auditSides`). A longer clean route beats a short one through a card.
 */
export function rerouteEdges(
  vg: VisibleGraph,
  abs: ReadonlyMap<string, Rect>,
  edges: ReadonlyMap<string, Pt[]>,
  headers: ReadonlyMap<string, Rect>,
  groups: ReadonlyMap<string, Rect>,
  opts: RerouteOptions = { direction: "LR" },
): Map<string, Pt[]> {
  const out = new Map([...edges].map(([k, v]) => [k, v.length > 3 ? cleanJogs(v) : v] as [string, Pt[]]));
  const stacks = opts.stacks ?? new Set<string>();
  const plain = nodeBoxes(vg, abs, stacks);
  const nodes = new Map(plain);
  (opts.blocks ?? []).forEach((bl, n) => nodes.set(`${bl.key}#lab${n}`, bl.rect));
  const all = [...abs.values()];
  if (all.length === 0) return out;
  const l = Math.min(...all.map((b) => b.x)) - 60;
  const t = Math.min(...all.map((b) => b.y)) - 60;
  const r = Math.max(...all.map((b) => b.x + b.w)) + 60;
  const b = Math.max(...all.map((x) => x.y + x.h)) + 60;
  const bounds = { x: l, y: t, w: r - l, h: b - t };
  const { exit, entry } = flowSides(opts.direction);
  const detour = (pts: Pt[]) => {
    const manh = Math.abs(pts[pts.length - 1].x - pts[0].x) + Math.abs(pts[pts.length - 1].y - pts[0].y);
    return routeLength(pts) > 1.6 * manh + 60 || doublesBack(pts);
  };
  for (let pass = 0; pass < 3; pass++) {
    const ports = assignPorts(vg, nodes, out, stacks);
    const close = parallelClose(out, 40, 10, new Set(vg.edges.filter((e) => e.kind === "control" && e.dependency).map((e) => e.key)));
    const why = new Map<string, string>();
    for (const e of vg.edges) {
      const pts = out.get(e.key);
      const from = nodes.get(e.source);
      const to = nodes.get(e.target);
      if (!pts || pts.length < 2 || !from || !to) continue;
      if (auditRoute(pts, nodes, headers, groups, [e.source, e.target, e.key]).length > 0) why.set(e.key, "crosses");
      else if (auditSides(pts, from, to, e.kind, opts.direction).length > 0) why.set(e.key, "sides");
      else if (close.has(e.key)) why.set(e.key, "parallel");
      else if (ports.has(`${e.key}|s`) || ports.has(`${e.key}|t`)) why.set(e.key, "ports");
      else if (pass === 0 && detour(pts)) why.set(e.key, "detour");
      else if (opts.force?.has(e.key) && pass === 0) why.set(e.key, "force");
    }
    if (why.size === 0) break;
    const used = new Set<number>();
    for (const e of vg.edges) if (!why.has(e.key) && out.get(e.key)) markRoute(used, out.get(e.key)!, bounds);
    const todo = vg.edges.filter((e) => why.has(e.key)).sort((x, y) => routeLength(out.get(y.key)!) - routeLength(out.get(x.key)!));
    for (const e of todo) {
      const pts = out.get(e.key)!;
      // The word and mark of this edge do not block it. Those of the others do.
      const world: RouteWorld = { nodes: new Map([...nodes].filter(([id]) => !id.startsWith(`${e.key}#lab`))), headers: new Map(headers), groups: new Map(groups) };
      const from = nodes.get(e.source)!;
      const to = nodes.get(e.target)!;
      const reason = why.get(e.key)!;
      const free = e.kind === "control" && sameRank(from, to, opts.direction);
      // An anchored end keeps its one port: an edge never ends in a caption.
      const fixedS = opts.fixed?.get(e.source)?.out;
      const fixedT = opts.fixed?.get(e.target)?.in;
      const s0 = fixedS ?? ports.get(`${e.key}|s`) ?? pts[0];
      const t0 = fixedT ?? ports.get(`${e.key}|t`) ?? pts[pts.length - 1];
      const fromF = from;
      const toF = to;
      const tries: [Pt, Dir, Pt, Dir][] = [];
      if (free && !fixedS && !fixedT) {
        tries.push([s0, sideOf(s0, from), t0, sideOf(t0, to)]);
      } else {
        const sp = fixedS ?? (sideOf(s0, from) === exit ? s0 : portOn(s0, fromF, exit));
        const tp = fixedT ?? (sideOf(t0, to) === entry ? t0 : portOn(t0, toF, entry));
        tries.push([sp, fixedS ? 0 : exit, tp, fixedT ? 2 : entry]);
        // Another port on the same side, when the first is closed by a header or a neighbour.
        if (!fixedT) for (const alt of sideSamples(toF, entry, tp)) tries.push([sp, exit, alt, entry]);
        if (!fixedS) for (const alt of sideSamples(fromF, exit, sp)) tries.push([alt, exit, tp, entry]);
      }
      // Fallbacks break rule 5. They are used only when no route on the flow sides is clean. An anchored target has none.
      const fallback: [Pt, Dir, Pt, Dir][] = [[s0, sideOf(s0, from), t0, sideOf(t0, to)]];
      if (!fixedT) for (const d of [1, 3, 0, 2] as Dir[]) if (d !== sideOf(t0, to)) fallback.push([s0, sideOf(s0, from), portOn(t0, to, d), d]);
      let route: Pt[] | null = null;
      // On a large canvas a search over everything can run out of steps. A search held to the region around both ends
      // comes first, then the whole canvas.
      const region = opts.local ? regionAround(from, to, opts.local, bounds) : undefined;
      // A route through a card is the worst fault. When the old route crosses one and no clean route exists, a route that
      // only runs along a group border is the better one.
      let borderOnly: Pt[] | null = null;
      for (const limit of region ? [region, undefined] : [undefined]) {
        for (const [sp, ss, tp, ts] of [...tries, ...fallback]) {
          const cand = routeClean(sp, from, tp, to, world, used, bounds, ss, ts, opts.clear, limit);
          const faults = cand ? auditRoute(cand, nodes, headers, groups, [e.source, e.target, e.key]) : null;
          if (cand && faults && faults.length === 0) {
            route = cand;
            break;
          }
          if (cand && faults && !borderOnly && faults.every((f) => f.rule === 2 && f.with.endsWith(" border"))) borderOnly = cand;
        }
        if (route) break;
      }
      if (!route && reason === "crosses" && borderOnly) route = borderOnly;
      if (route && reason === "detour" && routeLength(route) > 0.9 * routeLength(pts)) route = null;
      if (route) {
        const tidy = cleanJogs(route);
        if (auditRoute(tidy, nodes, headers, groups, [e.source, e.target, e.key]).length === 0) route = tidy;
      }
      if (route) out.set(e.key, route);
      markRoute(used, out.get(e.key)!, bounds);
    }
  }
  return out;
}
