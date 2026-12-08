import type { Pt } from "./geometry";
import type { VisibleGraph } from "./graph";
import type { Box } from "./layout";

/** Keys of the edges that end higher than they start. Top to bottom, a flow edge must not climb back. Pure. */
export function climbingEdges(vg: VisibleGraph, edges: ReadonlyMap<string, Pt[]>): string[] {
  const out: string[] = [];
  for (const e of vg.edges) {
    const r = edges.get(e.key);
    if (!r || r.length < 2) continue;
    if (r[r.length - 1].y < r[0].y - 2) out.push(e.key);
  }
  return out;
}

/**
 * Keys of the edges whose route runs around a group that holds neither of its ends: the route has a stretch beside
 * the frame on both sides and one above or below it, a U or an inverted U. Pure.
 */
export function routesAroundGroups(vg: VisibleGraph, abs: ReadonlyMap<string, Box>, edges: ReadonlyMap<string, Pt[]>): string[] {
  const out = new Set<string>();
  const inside = (id: string, gid: string): boolean => {
    let cur: string | null | undefined = id;
    for (let i = 0; i < 100 && cur; i++) {
      if (cur === gid) return true;
      cur = vg.parentOf.get(cur) ?? null;
    }
    return false;
  };
  for (const e of vg.edges) {
    const r = edges.get(e.key);
    if (!r || r.length < 3) continue;
    for (const g of vg.expanded) {
      const b = abs.get(g.id);
      if (!b || inside(e.source, g.id) || inside(e.target, g.id)) continue;
      let left = false;
      let right = false;
      let above = false;
      let below = false;
      for (let i = 0; i < r.length - 1; i++) {
        const a = r[i];
        const c = r[i + 1];
        if (Math.abs(a.x - c.x) < 0.5) {
          const y0 = Math.min(a.y, c.y);
          const y1 = Math.max(a.y, c.y);
          if (y1 > b.y && y0 < b.y + b.h) {
            if (a.x < b.x) left = true;
            if (a.x > b.x + b.w) right = true;
          }
        } else if (Math.abs(a.y - c.y) < 0.5) {
          const x0 = Math.min(a.x, c.x);
          const x1 = Math.max(a.x, c.x);
          if (x0 <= b.x + 1 && x1 >= b.x + b.w - 1) {
            if (a.y < b.y) above = true;
            if (a.y > b.y + b.h) below = true;
          }
        }
      }
      if ((left || right) && (above || below)) out.add(e.key);
    }
  }
  return [...out];
}

/** Keys of the toned edges whose mark is missing, or covered by a node, a header or the edge's own word. Pure. */
export function markProblems(
  vg: VisibleGraph,
  marks: ReadonlyMap<string, { x: number; y: number; w: number; h: number }>,
  labels: ReadonlyMap<string, { x: number; y: number; w: number; h: number; hidden?: boolean }>,
  obstacles: readonly { x: number; y: number; w: number; h: number }[],
): string[] {
  const hit = (a: { x: number; y: number; w: number; h: number }, b: { x: number; y: number; w: number; h: number }) =>
    a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
  const out: string[] = [];
  for (const e of vg.edges) {
    if (!e.tone) continue;
    const m = marks.get(e.key);
    if (!m) {
      out.push(`${e.key}: no mark`);
      continue;
    }
    if (obstacles.some((o) => hit(m, o))) out.push(`${e.key}: mark covered by a node or header`);
    const l = labels.get(e.key);
    if (l && !l.hidden && hit(m, l)) out.push(`${e.key}: mark covered by its word`);
  }
  return out;
}
