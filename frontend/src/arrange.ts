import ELK from "elkjs/lib/elk.bundled.js";
import { ForceSim, flowRanks } from "./force";
import type { Pt } from "./geometry";
import { flattenTree, type TreeItem, type VisibleGraph } from "./graph";
import { GROUP_PADDING, ROOT_ID, headerWidth, type Anchor, type Box, type LayoutResult, type Size } from "./layout";
import type { Arrange, Direction, ForceParams } from "./payload";

/** Arrangements in the order the key cycles through them. */
export const ARRANGE_ORDER: readonly Arrange[] = ["layered", "force", "radial", "manual"];

export const ARRANGE_LABEL: Record<Arrange, string> = {
  layered: "Layered",
  force: "Force",
  radial: "Radial",
  manual: "Manual",
};

export const ARRANGE_HINT: Record<Arrange, string> = {
  layered: "Rows of a flow, as ELK lays them out",
  force: "A spring simulation. One seed gives one layout",
  radial: "Rings around the first node",
  manual: "Nothing moves by itself",
};

/** The arrangement after `current` in the cycle. */
export function nextArrange(current: Arrange): Arrange {
  return ARRANGE_ORDER[(ARRANGE_ORDER.indexOf(current) + 1) % ARRANGE_ORDER.length];
}

type Pos = Record<string, [number, number]> | ReadonlyMap<string, [number, number]>;
const posEntries = (p: Pos): [string, [number, number]][] => (p instanceof Map ? [...p] : Object.entries(p));

/** Ids of the items that take a place of their own: visible leaves and collapsed groups. */
export function leafIds(vg: VisibleGraph): string[] {
  return [...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)];
}

/** Leaf ids below each open group, by group id. Nested groups count for every group around them. */
export function membersOf(vg: VisibleGraph): Map<string, string[]> {
  const out = new Map<string, string[]>();
  const walk = (it: TreeItem): string[] => {
    if (it.type !== "group") return [it.id];
    const all = it.children.flatMap(walk);
    out.set(it.id, all);
    return all;
  };
  vg.tree.forEach(walk);
  return out;
}

const overlapGap = (a: Box, b: Box) => ({
  gx: Math.max(b.x - (a.x + a.w), a.x - (b.x + b.w)),
  gy: Math.max(b.y - (a.y + a.h), a.y - (b.y + b.h)),
});

type Side = "l" | "r" | "t" | "b";

/**
 * Orthogonal routes for edges between boxes placed freely. Each edge leaves the side of its source that faces the target
 * and enters the facing side of the target. Edges that share a side are spread along it, in the order of their other ends.
 * `only` limits the edges. Pure.
 */
export function facingRoutes(vg: VisibleGraph, abs: ReadonlyMap<string, Box>, only?: ReadonlySet<string>, anchors?: ReadonlyMap<string, Anchor>): Map<string, Pt[]> {
  const todo = vg.edges.filter((e) => (!only || only.has(e.key)) && abs.has(e.source) && abs.has(e.target) && e.source !== e.target);
  // An anchored node takes its edges on its left and right sides, at the middle of its anchor: never in its caption.
  const anchorAt = (id: string, side: Side): Pt | null => {
    const a = anchors?.get(id);
    const b = abs.get(id);
    if (!a || !b || (side !== "l" && side !== "r")) return null;
    return { x: side === "r" ? b.x + a.x + a.w : b.x + a.x, y: b.y + a.y + a.h / 2 };
  };
  const sides = new Map<string, [Side, Side]>();
  const ports = new Map<string, { key: string; at: "s" | "t"; other: number }[]>();
  const add = (id: string, side: Side, key: string, at: "s" | "t", other: number) => {
    const k = `${id}|${side}`;
    const list = ports.get(k) ?? [];
    list.push({ key, at, other });
    ports.set(k, list);
  };
  for (const e of todo) {
    const a = abs.get(e.source)!;
    const b = abs.get(e.target)!;
    const { gx, gy } = overlapGap(a, b);
    const acx = a.x + a.w / 2;
    const acy = a.y + a.h / 2;
    const bcx = b.x + b.w / 2;
    const bcy = b.y + b.h / 2;
    const either = !!anchors && (anchors.has(e.source) || anchors.has(e.target));
    const horizontal = either || (gx > 0 || gy > 0 ? gx >= gy : Math.abs(bcx - acx) >= Math.abs(bcy - acy));
    const s: [Side, Side] = horizontal ? (bcx >= acx ? ["r", "l"] : ["l", "r"]) : bcy >= acy ? ["b", "t"] : ["t", "b"];
    sides.set(e.key, s);
    add(e.source, s[0], e.key, "s", horizontal ? bcy : bcx);
    add(e.target, s[1], e.key, "t", horizontal ? acy : acx);
  }
  const at = new Map<string, Pt>();
  for (const [k, list] of ports) {
    const [id, side] = k.split("|") as [string, Side];
    const box = abs.get(id)!;
    list.sort((p, q) => p.other - q.other || (p.key < q.key ? -1 : 1));
    const fixed = anchorAt(id, side);
    list.forEach((p, i) => {
      const t = (i + 1) / (list.length + 1);
      const pt = fixed ?? (side === "l" || side === "r" ? { x: side === "r" ? box.x + box.w : box.x, y: box.y + t * box.h } : { x: box.x + t * box.w, y: side === "b" ? box.y + box.h : box.y });
      at.set(`${p.key}|${p.at}`, pt);
    });
  }
  const out = new Map<string, Pt[]>();
  for (const e of todo) {
    const s = at.get(`${e.key}|s`)!;
    const t = at.get(`${e.key}|t`)!;
    const [sa] = sides.get(e.key)!;
    if (sa === "l" || sa === "r") {
      if (Math.abs(s.y - t.y) < 1) out.set(e.key, [s, { x: t.x, y: s.y }]);
      else {
        const mx = (s.x + t.x) / 2;
        out.set(e.key, [s, { x: mx, y: s.y }, { x: mx, y: t.y }, t]);
      }
    } else if (Math.abs(s.x - t.x) < 1) out.set(e.key, [s, { x: s.x, y: t.y }]);
    else {
      const my = (s.y + t.y) / 2;
      out.set(e.key, [s, { x: s.x, y: my }, { x: t.x, y: my }, t]);
    }
  }
  return out;
}

export interface FinishOptions {
  /** Recompute every group frame from its members, not only the frames that hold a moved member. */
  allFrames?: boolean;
}

/** Frame of a group: its members and the padding around them, wide enough for the header. */
function frameOf(vg: VisibleGraph, id: string, members: readonly Box[]): Box | null {
  if (members.length === 0) return null;
  const l = Math.min(...members.map((b) => b.x));
  const t = Math.min(...members.map((b) => b.y));
  const r = Math.max(...members.map((b) => b.x + b.w));
  const b = Math.max(...members.map((m) => m.y + m.h));
  const g = vg.expanded.find((x) => x.id === id);
  const minW = g ? headerWidth(g) : 0;
  const w = Math.max(r - l + GROUP_PADDING.left + GROUP_PADDING.right, minW);
  return { x: l - GROUP_PADDING.left, y: t - GROUP_PADDING.top, w, h: b - t + GROUP_PADDING.top + GROUP_PADDING.bottom };
}

/** Sizes of the canvas a set of boxes needs. The ELK result has a margin of 16 around the boxes, so does this. */
function canvasOf(abs: ReadonlyMap<string, Box>): { width: number; height: number } {
  const all = [...abs.values()];
  if (all.length === 0) return { width: 0, height: 0 };
  const l = Math.min(0, ...all.map((b) => b.x - 16));
  const t = Math.min(0, ...all.map((b) => b.y - 16));
  return { width: Math.max(...all.map((b) => b.x + b.w)) + 16 - l, height: Math.max(...all.map((b) => b.y + b.h)) + 16 - t };
}

/**
 * Put pinned positions on a layout. Pure.
 * A pin is the top left corner of a node on the canvas. Groups that hold a moved node get a frame that fits its members.
 * An edge whose end moved gets a new route that faces the other end. Other edges keep the route of the base layout.
 * With no pin, no forced frames and a route for every edge, the base layout itself is returned.
 */
export function applyPins(vg: VisibleGraph, base: LayoutResult, pins: Pos, opts: FinishOptions = {}): LayoutResult {
  const leaves = new Set(leafIds(vg));
  const abs = new Map(base.abs);
  const moved = new Set<string>();
  for (const [id, [x, y]] of posEntries(pins)) {
    const b = abs.get(id);
    if (!b || !leaves.has(id)) continue;
    if (Math.abs(b.x - x) < 0.01 && Math.abs(b.y - y) < 0.01) continue;
    abs.set(id, { ...b, x, y });
    moved.add(id);
  }
  const complete = vg.edges.every((e) => base.edges.has(e.key));
  if (moved.size === 0 && !opts.allFrames && complete) return base;
  const members = membersOf(vg);
  const reframed = new Set<string>();
  const walk = (it: TreeItem) => {
    if (it.type !== "group") return;
    it.children.forEach(walk);
    const own = members.get(it.id) ?? [];
    if (!opts.allFrames && !own.some((m) => moved.has(m))) return;
    const f = frameOf(vg, it.id, it.children.flatMap((c) => (abs.has(c.id) ? [abs.get(c.id)!] : [])));
    if (f) {
      abs.set(it.id, f);
      reframed.add(it.id);
    }
  };
  vg.tree.forEach(walk);
  const rel = new Map<string, Box>();
  for (const it of flattenTree(vg.tree)) {
    const b = abs.get(it.id);
    if (!b) continue;
    const parent = vg.parentOf.get(it.id);
    const pb = parent ? abs.get(parent) : undefined;
    rel.set(it.id, pb ? { ...b, x: b.x - pb.x, y: b.y - pb.y } : { ...b });
  }
  const need = new Set<string>();
  for (const e of vg.edges) if (!base.edges.has(e.key) || moved.has(e.source) || moved.has(e.target)) need.add(e.key);
  const fresh = need.size > 0 ? facingRoutes(vg, abs, need, base.anchors) : new Map<string, Pt[]>();
  const edges = new Map<string, Pt[]>();
  for (const e of vg.edges) {
    const r = need.has(e.key) ? fresh.get(e.key) : base.edges.get(e.key);
    if (r) edges.set(e.key, r);
  }
  const size = canvasOf(abs);
  const out: LayoutResult = { rel, abs, edges, width: Math.max(size.width, 1), height: Math.max(size.height, 1) };
  if (base.anchors) out.anchors = base.anchors;
  return out;
}

/** Build a layout from the boxes of the leaves alone: frames fit their members and every edge gets a facing route. Pure. */
export function layoutFromLeaves(vg: VisibleGraph, leaves: ReadonlyMap<string, Box>, anchors?: ReadonlyMap<string, Anchor>): LayoutResult {
  const base: LayoutResult = { rel: new Map(), abs: new Map(leaves), edges: new Map(), width: 0, height: 0 };
  if (anchors) base.anchors = anchors;
  return applyPins(vg, base, {}, { allFrames: true });
}

/** Input of the force arrangement made from a visible graph. */
export function forceInput(vg: VisibleGraph, sizes: ReadonlyMap<string, Size>, params: ForceParams, direction: Direction) {
  const ids = leafIds(vg);
  const nodes = ids.map((id) => {
    const s = sizes.get(id) ?? { w: 200, h: 72 };
    return { id, w: s.w, h: s.h };
  });
  const links = vg.edges.filter((e) => e.source !== e.target).map((e) => ({ source: e.source, target: e.target }));
  const clusters = [...membersOf(vg).values()];
  const n = Math.max(1, ids.length);
  const across = params.link * Math.sqrt(n);
  const origin = direction === "TB" ? { x: 100 + across / 2, y: 60 } : { x: 120, y: 60 + across / 2 };
  return { nodes, links, params, direction, origin, clusters };
}

/** Pins as centres, for the force simulation. A pin is a top left corner. */
export function pinCenters(vg: VisibleGraph, sizes: ReadonlyMap<string, Size>, pins: Pos): Map<string, { x: number; y: number }> {
  const leaves = new Set(leafIds(vg));
  const out = new Map<string, { x: number; y: number }>();
  for (const [id, [x, y]] of posEntries(pins)) {
    if (!leaves.has(id)) continue;
    const s = sizes.get(id) ?? { w: 200, h: 72 };
    out.set(id, { x: x + s.w / 2, y: y + s.h / 2 });
  }
  return out;
}

/** Boxes of the leaves from the centres of a simulation. */
export function boxesFromCenters(vg: VisibleGraph, sizes: ReadonlyMap<string, Size>, centers: ReadonlyMap<string, { x: number; y: number }>): Map<string, Box> {
  const out = new Map<string, Box>();
  for (const id of leafIds(vg)) {
    const c = centers.get(id);
    if (!c) continue;
    const s = sizes.get(id) ?? { w: 200, h: 72 };
    out.set(id, { x: c.x - s.w / 2, y: c.y - s.h / 2, w: s.w, h: s.h });
  }
  return out;
}

/** The force layout at rest, as a layout. Pins are fixed. Pure for equal input. */
export function forceBase(vg: VisibleGraph, sizes: ReadonlyMap<string, Size>, params: ForceParams, direction: Direction, pins: Pos = {}, start?: ReadonlyMap<string, { x: number; y: number }>): LayoutResult {
  const sim = new ForceSim({ ...forceInput(vg, sizes, params, direction), pins: pinCenters(vg, sizes, pins), start });
  sim.settle();
  return layoutFromLeaves(vg, boxesFromCenters(vg, sizes, sim.centers()));
}

let elk: InstanceType<typeof ELK> | null = null;

/**
 * A spanning tree of the leaves, as parent and child pairs, grown from `root` over the edges in both directions.
 * ELK radial lays out a tree. A graph with several paths between two nodes made it run for ever, so only tree edges go in.
 * A part that the root does not reach hangs from the root by an extra pair, so the result is one tree. Pure.
 */
export function spanningTree(ids: readonly string[], edges: readonly { source: string; target: string }[], root: string): [string, string][] {
  const adj = new Map<string, string[]>(ids.map((id) => [id, []]));
  for (const e of edges) {
    if (e.source === e.target || !adj.has(e.source) || !adj.has(e.target)) continue;
    adj.get(e.source)!.push(e.target);
    adj.get(e.target)!.push(e.source);
  }
  const seen = new Set<string>();
  const out: [string, string][] = [];
  const grow = (start: string) => {
    seen.add(start);
    const queue = [start];
    for (let i = 0; i < queue.length; i++) {
      for (const next of adj.get(queue[i]) ?? []) {
        if (seen.has(next)) continue;
        seen.add(next);
        out.push([queue[i], next]);
        queue.push(next);
      }
    }
  };
  grow(root);
  for (const id of ids) {
    if (seen.has(id)) continue;
    out.push([root, id]);
    grow(id);
  }
  return out;
}

/**
 * The radial layout of ELK on the leaves alone. Groups do not take part: their frames fit their members afterwards.
 * The root of the rings is the first node in flow order. ELK gets a spanning tree. The routes are drawn here.
 */
export async function radialBase(vg: VisibleGraph, sizes: ReadonlyMap<string, Size>, anchors?: ReadonlyMap<string, Anchor>): Promise<LayoutResult> {
  elk ??= new ELK();
  const ids = leafIds(vg);
  const links = vg.edges.map((e) => ({ source: e.source, target: e.target }));
  const ranks = flowRanks(ids, links);
  const root = ids.find((id) => (ranks.get(id) ?? 0) === 0) ?? ids[0];
  if (!root) return layoutFromLeaves(vg, new Map(), anchors);
  const input = {
    id: ROOT_ID,
    layoutOptions: {
      "elk.algorithm": "org.eclipse.elk.radial",
      "elk.padding": "[top=16,left=16,bottom=16,right=16]",
      "elk.spacing.nodeNode": "48",
      "elk.radial.radius": "260",
      "elk.radial.centerOnRoot": "true",
    },
    children: ids.map((id) => {
      const s = sizes.get(id) ?? { w: 200, h: 72 };
      return { id, width: Math.ceil(s.w), height: Math.ceil(s.h) };
    }),
    edges: spanningTree(ids, links, root).map(([a, b], i) => ({ id: `e${i}`, sources: [a], targets: [b] })),
  };
  const out = (await elk.layout(input as never)) as unknown as { children?: { id: string; x?: number; y?: number; width?: number; height?: number }[] };
  const leaves = new Map<string, Box>();
  for (const c of out.children ?? []) leaves.set(c.id, { x: c.x ?? 0, y: c.y ?? 0, w: c.width ?? 0, h: c.height ?? 0 });
  return layoutFromLeaves(vg, leaves, anchors);
}

/** A drag in progress. `at` is the top left corner of the dragged item on the canvas. */
export interface Drag {
  id: string;
  at: [number, number];
}

/** Is `ancestor` a group around `id`? */
function below(vg: VisibleGraph, id: string, ancestor: string): boolean {
  let cur: string | null | undefined = id;
  for (let i = 0; i < 100 && cur; i++) {
    cur = vg.parentOf.get(cur) ?? null;
    if (cur === ancestor) return true;
  }
  return false;
}

/**
 * Show a drag in progress on a layout. Pure.
 * A node moves alone and its frame stays until the drop. A group frame moves with its members and nested frames.
 * Edges with one end in the moved set get a route that faces the other end. Edges with both ends in it move along.
 */
export function applyDrag(vg: VisibleGraph, layout: LayoutResult, drag: Drag): LayoutResult {
  const box = layout.abs.get(drag.id);
  if (!box) return layout;
  const dx = drag.at[0] - box.x;
  const dy = drag.at[1] - box.y;
  if (Math.abs(dx) < 0.01 && Math.abs(dy) < 0.01) return layout;
  const abs = new Map(layout.abs);
  const rel = new Map(layout.rel);
  const moved = new Set<string>();
  const shift = (id: string) => {
    const b = abs.get(id);
    if (b) abs.set(id, { ...b, x: b.x + dx, y: b.y + dy });
  };
  const members = membersOf(vg);
  shift(drag.id);
  if (members.has(drag.id)) {
    for (const m of members.get(drag.id)!) {
      shift(m);
      moved.add(m);
    }
    for (const g of vg.expanded) if (g.id !== drag.id && below(vg, g.id, drag.id)) shift(g.id);
  } else {
    moved.add(drag.id);
  }
  const parent = vg.parentOf.get(drag.id);
  const pb = parent ? abs.get(parent) : undefined;
  const nb = abs.get(drag.id)!;
  rel.set(drag.id, pb ? { ...nb, x: nb.x - pb.x, y: nb.y - pb.y } : { ...nb });
  const edges = new Map<string, Pt[]>();
  const fresh = new Set<string>();
  for (const e of vg.edges) {
    const a = moved.has(e.source);
    const b = moved.has(e.target);
    if (a && b) edges.set(e.key, (layout.edges.get(e.key) ?? []).map((p) => ({ x: p.x + dx, y: p.y + dy })));
    else if (a || b || !layout.edges.has(e.key)) fresh.add(e.key);
    else edges.set(e.key, layout.edges.get(e.key)!);
  }
  if (fresh.size > 0) for (const [k, v] of facingRoutes(vg, abs, fresh, layout.anchors)) edges.set(k, v);
  const out: LayoutResult = { rel, abs, edges, width: layout.width, height: layout.height };
  if (layout.anchors) out.anchors = layout.anchors;
  return out;
}

/** Pins that a finished drag of `drag.id` adds. A node pins itself. A group frame pins every member, shifted by the drag. Pure. */
export function pinsFromDrag(vg: VisibleGraph, layout: LayoutResult, drag: Drag): Record<string, [number, number]> {
  const box = layout.abs.get(drag.id);
  if (!box) return {};
  const members = membersOf(vg).get(drag.id);
  if (!members) return { [drag.id]: [Math.round(drag.at[0] * 10) / 10, Math.round(drag.at[1] * 10) / 10] };
  const dx = drag.at[0] - box.x;
  const dy = drag.at[1] - box.y;
  const out: Record<string, [number, number]> = {};
  for (const m of members) {
    const b = layout.abs.get(m);
    if (b) out[m] = [Math.round((b.x + dx) * 10) / 10, Math.round((b.y + dy) * 10) / 10];
  }
  return out;
}
