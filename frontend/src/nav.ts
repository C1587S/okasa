import type { VisibleGraph } from "./graph";
import type { Direction } from "./payload";

export type Arrow = "left" | "right" | "up" | "down";

interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

const center = (r: Rect) => ({ x: r.x + r.w / 2, y: r.y + r.h / 2 });

/**
 * The neighbour to focus when an arrow key is pressed on a node. Pure.
 *
 * The flow axis follows the edges: in `LR`, right goes to a successor and left to a predecessor.
 * In `TB`, down goes to a successor and up to a predecessor.
 * The other two keys pick the nearest neighbour above or below (or left or right) among all neighbours.
 * When the edges give nothing, the nearest visible item in that direction takes over.
 */
export function neighbour(
  vg: VisibleGraph,
  boxes: ReadonlyMap<string, Rect>,
  from: string,
  arrow: Arrow,
  direction: Direction,
): string | null {
  const here = boxes.get(from);
  if (!here) return null;
  // An open frame has no edges of its own. The key along the flow goes to its first member.
  if (vg.expanded.some((g) => g.id === from)) {
    const forward = direction === "TB" ? "down" : "right";
    if (arrow !== forward) return null;
    const find = (items: VisibleGraph["tree"]): string | null => {
      for (const t of items) {
        if (t.id === from) {
          let cur = t;
          while (cur.type === "group" && cur.children.length > 0) cur = cur.children[0];
          return cur.id === from ? null : cur.id;
        }
        const inner = find(t.children);
        if (inner) return inner;
      }
      return null;
    };
    return find(vg.tree);
  }
  const succ = new Set<string>();
  const pred = new Set<string>();
  for (const e of vg.edges) {
    if (e.source === from) succ.add(e.target);
    if (e.target === from) pred.add(e.source);
  }
  const forward = direction === "TB" ? "down" : "right";
  const backward = direction === "TB" ? "up" : "left";
  let pool: Set<string>;
  if (arrow === forward) pool = succ;
  else if (arrow === backward) pool = pred;
  else pool = new Set([...succ, ...pred]);

  const c0 = center(here);
  const dirOk = (id: string): boolean => {
    const b = boxes.get(id);
    if (!b) return false;
    const c = center(b);
    if (arrow === "right") return c.x > c0.x;
    if (arrow === "left") return c.x < c0.x;
    if (arrow === "down") return c.y > c0.y;
    return c.y < c0.y;
  };
  const cost = (id: string): number => {
    const c = center(boxes.get(id)!);
    const along = arrow === "left" || arrow === "right" ? Math.abs(c.x - c0.x) : Math.abs(c.y - c0.y);
    const across = arrow === "left" || arrow === "right" ? Math.abs(c.y - c0.y) : Math.abs(c.x - c0.x);
    return across * 2 + along;
  };
  const pick = (ids: Iterable<string>): string | null => {
    let best: string | null = null;
    let bestCost = Infinity;
    for (const id of ids) {
      if (id === from || !dirOk(id)) continue;
      const k = cost(id);
      if (k < bestCost) {
        best = id;
        bestCost = k;
      }
    }
    return best;
  };
  const viaEdges = pick(pool);
  if (viaEdges) return viaEdges;
  // Fall back to geometry for the keys across the flow, so that siblings stay reachable.
  if (arrow !== forward && arrow !== backward) {
    const items = [...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)];
    return pick(items);
  }
  return null;
}
