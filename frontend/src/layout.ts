import ELK from "elkjs/lib/elk.bundled.js";
import type { Direction, GroupView } from "./payload";
import { flattenTree, type TreeItem, type VisibleGraph } from "./graph";
import { labelWidth, WIRE_LANE, type Pt } from "./geometry";
import { edgeLabelText, isDependency, LABEL_HEIGHT, placeEdgeDecor, rectDistance } from "./labels";
import { rerouteEdges, type FixedPorts } from "./reroute";
import { drawnShape } from "./shapes";

export interface Size {
  w: number;
  h: number;
}
export interface Box extends Size {
  x: number;
  y: number;
}

/**
 * The mark of a node that its edges attach to, relative to the top left corner of the node: the pill of an operation,
 * the header of a table, the title rule of a tui box, the formula of the math face. A caption under it is not part of it.
 */
export type Anchor = Box;

export interface LayoutResult {
  /** Position relative to the parent group. React Flow wants this. */
  rel: Map<string, Box>;
  /** Position on the canvas. */
  abs: Map<string, Box>;
  /** Polyline of each visible edge, on the canvas, by edge key. */
  edges: Map<string, Pt[]>;
  width: number;
  height: number;
  /** The attach marks of the nodes that have one, by node id. Edges end on them, never in a caption. */
  anchors?: ReadonlyMap<string, Anchor>;
}

/** Suffixes of the ELK port ids of an anchored node. A node id never ends with them. */
const PORT_IN = "::\u0000in";
const PORT_OUT = "::\u0000out";

/** Anchors are used left to right. Top to bottom an edge enters at the top of the box and leaves at its bottom. */
const anchorsFor = (direction: Direction, anchors?: ReadonlyMap<string, Anchor>) => (direction === "TB" ? undefined : anchors);

/** Where the edges of an anchored node meet its box: on both sides, at the middle of the anchor. */
export function fixedPorts(vg: VisibleGraph, abs: ReadonlyMap<string, Box>, anchors: ReadonlyMap<string, Anchor> | undefined, stacks: ReadonlySet<string> = new Set()): FixedPorts {
  const out: FixedPorts = new Map();
  if (!anchors) return out;
  for (const n of vg.nodes) {
    const a = anchors.get(n.id);
    const b = abs.get(n.id);
    if (!a || !b) continue;
    const w = stacks.has(n.id) ? b.w - 12 : b.w;
    const y = b.y + a.y + a.h / 2;
    out.set(n.id, { in: { x: b.x, y }, out: { x: b.x + w, y } });
  }
  return out;
}

/**
 * The stub of an edge at an anchored node: the route leaves the right side of the anchor, not the right side of a
 * caption that is wider than it, and ends at the left side of the anchor. The stub runs beside the anchor, above the
 * caption. Pure.
 */
export function withStubs(vg: VisibleGraph, abs: ReadonlyMap<string, Box>, edges: ReadonlyMap<string, Pt[]>, anchors: ReadonlyMap<string, Anchor> | undefined): Map<string, Pt[]> {
  const out = new Map(edges);
  if (!anchors || anchors.size === 0) return out;
  for (const e of vg.edges) {
    const pts = out.get(e.key);
    if (!pts || pts.length < 2) continue;
    let next = pts;
    const sa = anchors.get(e.source);
    const sb = abs.get(e.source);
    if (sa && sb) {
      const p = next[0];
      const right = sb.x + sa.x + sa.w;
      const y = sb.y + sa.y + sa.h / 2;
      if (Math.abs(p.y - y) < 0.6 && p.x > right + 0.5 && p.x <= sb.x + sb.w + 0.6) next = [{ x: right, y }, ...next];
    }
    const ta = anchors.get(e.target);
    const tb = abs.get(e.target);
    if (ta && tb) {
      const q = next[next.length - 1];
      const left = tb.x + ta.x;
      const y = tb.y + ta.y + ta.h / 2;
      if (Math.abs(q.y - y) < 0.6 && q.x < left - 0.5 && q.x >= tb.x - 0.6) next = [...next.slice(0, -1), { x: left, y }];
    }
    if (next !== pts) out.set(e.key, next);
  }
  return out;
}

/** Room for the group header above the members. */
export const GROUP_PADDING = { top: 34, left: 10, bottom: 10, right: 10 };
/** Id of the ELK root. It cannot clash with a node id. */
export const ROOT_ID = "__okasa_root__";
export const DEFAULT_SIZE: Size = { w: 200, h: 72 };

interface ElkPort {
  id: string;
  x: number;
  y: number;
  width: number;
  height: number;
  layoutOptions?: Record<string, string>;
}
interface ElkNode {
  id: string;
  width?: number;
  height?: number;
  x?: number;
  y?: number;
  layoutOptions?: Record<string, string>;
  children?: ElkNode[];
  edges?: ElkEdge[];
  ports?: ElkPort[];
}
interface ElkEdge {
  id: string;
  sources: string[];
  targets: string[];
  sections?: { startPoint: Pt; endPoint: Pt; bendPoints?: Pt[] }[];
  labels?: { id: string; text: string; width: number; height: number; layoutOptions?: Record<string, string> }[];
  layoutOptions?: Record<string, string>;
}

/**
 * Layout styles. ELK layered puts a long flow in one row. The wrapping styles cut it into rows,
 * so it fits a canvas that is not five times wider than high. Post compaction closes the gaps
 * that frames leave. The viewer tries the styles and keeps the one with the largest fit zoom.
 */
export type LayoutStyle = "flow" | "flowCompact" | "wrap" | "wrapCompact" | "wrapSingleCompact" | "stacked";
export const LAYOUT_STYLES: readonly LayoutStyle[] = ["flow", "flowCompact", "wrapCompact", "wrap", "wrapSingleCompact"];

/**
 * Styles tried for a direction. Top to bottom reads downward, so a wrapped layout would put groups side by side and send
 * edges down and back up to a higher target, some around a whole group. Only the plain flow styles are tried there.
 */
export function stylesFor(direction: Direction): readonly LayoutStyle[] {
  return direction === "TB" ? LAYOUT_STYLES.filter((s) => !s.startsWith("wrap")) : LAYOUT_STYLES;
}

const COMPACT = { "elk.layered.compaction.postCompaction.strategy": "LEFT_RIGHT_CONSTRAINT_LOCKING" };
const STYLE_OPTIONS: Record<LayoutStyle, Record<string, string>> = {
  flow: {},
  flowCompact: { ...COMPACT },
  wrap: { "elk.layered.wrapping.strategy": "MULTI_EDGE" },
  wrapCompact: { "elk.layered.wrapping.strategy": "MULTI_EDGE", ...COMPACT },
  wrapSingleCompact: { "elk.layered.wrapping.strategy": "SINGLE_EDGE", ...COMPACT },
  // Each band of the stacked arrangement is a plain flow.
  stacked: {},
};

export interface CanvasSize {
  w: number;
  h: number;
}

/** Build the ELK input. Pure, so it can be tested without running ELK. */
export function buildElkGraph(
  vg: VisibleGraph,
  sizes: ReadonlyMap<string, Size>,
  direction: Direction,
  style: LayoutStyle = "flow",
  canvas?: CanvasSize,
  anchorMap?: ReadonlyMap<string, Anchor>,
): ElkNode {
  const anchors = anchorsFor(direction, anchorMap);
  const leafIds = new Set(vg.nodes.map((n) => n.id));
  const anchored = (id: string) => leafIds.has(id) && !!anchors?.get(id);
  // Room between layers. A dependency prints its word on the edge, so the layers it joins are at least the word plus 24 px apart
  // along the flow (left to right). Top to bottom the 40 px of the default already hold the word's height plus 16.
  // A toned dependency (afternotok) also carries a 18 px mark beside its word.
  const depWidest = Math.max(0, ...vg.edges.filter((e) => e.kind === "control" && e.dependency).map((e) => labelWidth(e.dependency!) + (e.tone ? 22 : 0)));
  const dataWidest = Math.max(0, ...vg.edges.map((e) => { const t = edgeLabelText(e); return t ? labelWidth(t) : 0; }));
  let layerGap = 40;
  if (style.startsWith("wrap") && dataWidest > 0 && direction !== "TB") layerGap = Math.min(100, Math.max(44, dataWidest + 24));
  if (direction !== "TB" && depWidest > 0) layerGap = Math.max(layerGap, Math.min(170, depWidest + 70));
  // Top to bottom, a toned dependency stacks its word (16 px) and its mark (18 px) on a vertical run. The layers need room for both.
  if (direction === "TB" && vg.edges.some((e) => isDependency(e) && e.tone)) layerGap = Math.max(layerGap, 72);
  const conv = (it: TreeItem): ElkNode => {
    if (it.type === "group" && it.children.length === 0) {
      // An empty group still needs room for its header.
      return { id: it.id, width: 180, height: GROUP_PADDING.top + GROUP_PADDING.bottom + 24 };
    }
    if (it.type === "group") {
      // Top to bottom, edges enter the first row of a group from above. The group gets room to pass beside the header
      // (a strip right of it) and to turn under it (a taller top band).
      const p = direction === "TB" ? { ...GROUP_PADDING, top: 56 } : GROUP_PADDING;
      const g = vg.expanded.find((x) => x.id === it.id);
      // A folded one_of carries its "1 of n" mark in the header.
      const minW = g ? headerWidth(g) + (direction === "TB" ? 28 : 0) + (vg.folds?.has(g.id) ? 52 : 0) : 0;
      return {
        id: it.id,
        layoutOptions: {
          "elk.padding": `[top=${p.top},left=${p.left},bottom=${p.bottom},right=${p.right}]`,
          // The header must fit. Its width sets a minimum for the frame.
          "elk.nodeSize.constraints": "MINIMUM_SIZE",
          "elk.nodeSize.minimum": `(${Math.ceil(minW)}, ${p.top + p.bottom + 20})`,
          "elk.layered.spacing.nodeNodeBetweenLayers": String(layerGap),
        },
        children: it.children.map(conv),
      };
    }
    const s = sizes.get(it.id) ?? DEFAULT_SIZE;
    const width = Math.max(1, Math.ceil(s.w));
    const height = Math.max(1, Math.ceil(s.h));
    const a = it.type === "node" && anchored(it.id) ? anchors!.get(it.id)! : null;
    if (!a) return { id: it.id, width, height };
    // The edges of an anchored node meet it at the middle of its anchor, on both sides.
    const y = Math.max(1, Math.min(height - 1, a.y + a.h / 2));
    const right = drawnShape(vg.nodes.find((n) => n.id === it.id)?.shape) === "stack" ? width - 12 : width;
    return {
      id: it.id,
      width,
      height,
      layoutOptions: { "elk.portConstraints": "FIXED_POS" },
      ports: [
        { id: `${it.id}${PORT_IN}`, x: 0, y, width: 0, height: 0, layoutOptions: { "elk.port.side": "WEST" } },
        { id: `${it.id}${PORT_OUT}`, x: right, y, width: 0, height: 0, layoutOptions: { "elk.port.side": "EAST" } },
      ],
    };
  };
  const options: Record<string, string> = {
    "elk.algorithm": "layered",
    "elk.hierarchyHandling": "INCLUDE_CHILDREN",
    "elk.direction": direction === "TB" ? "DOWN" : "RIGHT",
    "elk.edgeRouting": "ORTHOGONAL",
    "elk.json.edgeCoords": "ROOT",
    "elk.json.shapeCoords": "PARENT",
    "elk.padding": "[top=16,left=16,bottom=16,right=16]",
    // Rows and columns need a gutter where a dependency word can run: its height plus 24 px.
    "elk.spacing.nodeNode": String(depWidest > 0 ? 40 : 12),
    "elk.spacing.edgeNode": "10",
    "elk.spacing.edgeEdge": String(WIRE_LANE),
    "elk.layered.spacing.nodeNodeBetweenLayers": String(layerGap),
    "elk.layered.spacing.edgeNodeBetweenLayers": "10",
    "elk.layered.spacing.edgeEdgeBetweenLayers": String(WIRE_LANE),
    "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
    "elk.layered.crossingMinimization.strategy": "LAYER_SWEEP",
    "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
    "elk.layered.unnecessaryBendpoints": "true",
    ...STYLE_OPTIONS[style],
  };
  if (style.startsWith("wrap") && canvas && canvas.h > 0) options["elk.aspectRatio"] = String(Math.max(0.5, Math.min(4, canvas.w / canvas.h)).toFixed(2));
  return {
    id: ROOT_ID,
    layoutOptions: options,
    children: vg.tree.map(conv),
    edges: vg.edges.map((e, i) => {
      const id = `e${i}`;
      const text = edgeLabelText(e);
      // A label gets room: ELK reserves space for it between the layers.
      // ELK drops wrapping when edge labels are present, so the wrapping styles reserve room with the layer spacing instead.
      const labels = text && !style.startsWith("wrap") ? [{ id: `${id}_l`, text, width: labelWidth(text), height: LABEL_HEIGHT, layoutOptions: { "elk.edgeLabels.placement": "CENTER" } }] : undefined;
      // A dependency is short: ELK is asked to keep it so, and not to bend it around siblings.
      const layoutOptions = e.kind === "control" ? { "elk.layered.priority.shortness": "10", "elk.layered.priority.direction": "10" } : undefined;
      const source = anchored(e.source) ? `${e.source}${PORT_OUT}` : e.source;
      const target = anchored(e.target) ? `${e.target}${PORT_IN}` : e.target;
      return { id, sources: [source], targets: [target], labels, layoutOptions };
    }),
  };
}

/** Width the header of an open group needs: caret, tag, label, sublabel, kind word and badges. */
export function headerWidth(g: { label: string; sublabel?: string | null; tag?: string | null; kind: string; badges?: { text: string }[] }): number {
  let w = 20 + 26 + (g.tag ? 26 : 0) + g.label.length * 7.4 + 12;
  if (g.sublabel) w += g.sublabel.length * 6.2 + 8;
  if (g.kind !== "stage") w += g.kind.length * 6.2 + 14;
  for (const b of g.badges ?? []) w += b.text.length * 6.2 + 18;
  return w;
}

let elk: InstanceType<typeof ELK> | null = null;

/**
 * Run ELK on the main thread. No web worker, so it works from `file://`. With `anchors`, the edges of an anchored node
 * meet its anchor, not its caption (left to right only).
 */
export async function layoutGraph(
  vg: VisibleGraph,
  sizes: ReadonlyMap<string, Size>,
  direction: Direction,
  style: LayoutStyle = "flow",
  canvas?: CanvasSize,
  anchorMap?: ReadonlyMap<string, Anchor>,
): Promise<LayoutResult> {
  const anchors = anchorsFor(direction, anchorMap);
  const result = await layoutRaw(vg, sizes, direction, style, canvas, anchors);
  result.edges = withStubs(vg, result.abs, result.edges, anchors);
  if (anchors) result.anchors = anchors;
  return result;
}

/** ELK and the clean routes, without the stubs at anchored nodes. */
async function layoutRaw(
  vg: VisibleGraph,
  sizes: ReadonlyMap<string, Size>,
  direction: Direction,
  style: LayoutStyle,
  canvas: CanvasSize | undefined,
  anchors: ReadonlyMap<string, Anchor> | undefined,
): Promise<LayoutResult> {
  elk ??= new ELK();
  const input = buildElkGraph(vg, sizes, direction, style, canvas, anchors);
  const out = (await elk.layout(input as never)) as unknown as ElkNode;
  const result = readElkResult(out, vg);
  // An edge that crosses a card, a header or runs along a group border gets a clean route.
  const groups = new Map(vg.expanded.flatMap((g) => (result.abs.has(g.id) ? [[g.id, result.abs.get(g.id)!] as const] : [])));
  const stacks = stackIds(vg);
  const heads = headerRects(vg, result.abs);
  const fixed = fixedPorts(vg, result.abs, anchors, stacks);
  result.edges = rerouteEdges(vg, result.abs, result.edges, heads, groups, { direction, stacks, fixed });
  // No other edge may pass within 10 px of a dependency word or of its mark. Edges that do are routed again around them.
  for (let round = 0; round < 3; round++) {
    const decor = placeEdgeDecor(vg, result, (e) => result.edges.get(e.key));
    const blocks: { key: string; rect: { x: number; y: number; w: number; h: number } }[] = [];
    const force = new Set<string>();
    for (const e of vg.edges) {
      if (!isDependency(e)) continue;
      for (const r of [decor.labels.get(e.key), decor.marks.get(e.key)]) {
        if (!r || (r as { hidden?: boolean }).hidden) continue;
        blocks.push({ key: e.key, rect: { x: r.x - 10, y: r.y - 10, w: r.w + 20, h: r.h + 20 } });
        for (const o of vg.edges) {
          const op = result.edges.get(o.key);
          if (o.key !== e.key && op && rectDistance(r, op) < 10) force.add(o.key);
        }
      }
    }
    if (force.size === 0) break;
    result.edges = rerouteEdges(vg, result.abs, result.edges, heads, groups, { direction, stacks, blocks, force, fixed });
  }
  return result;
}

/** One band of the stacked arrangement: a top-level stage, or a run of top-level items outside every stage. */
export interface Band {
  items: TreeItem[];
  /** The stage of the band, or null for a run of loose items. */
  stage: GroupView | null;
}

/** Gap between two bands, before the room for the edges that cross it. */
export const BAND_GAP = 36;

/**
 * The bands of a visible graph: each top-level stage, in spec order, and the runs of top-level items outside a stage,
 * at their place in the flow. `null` when no top-level item is a stage: the plain layout applies then. Pure.
 */
export function bandsOf(vg: VisibleGraph, specOrder?: ReadonlyMap<string, number>): Band[] | null {
  const groups = new Map([...vg.expanded, ...vg.collapsed].map((g) => [g.id, g]));
  const stageOf = (it: TreeItem) => (it.type !== "node" && groups.get(it.id)?.kind === "stage" ? groups.get(it.id)! : null);
  const slots = vg.tree.map((it) => ({ it, stage: stageOf(it) }));
  if (!slots.some((s) => s.stage)) return null;
  // Stages take the places of stages in the flow, in spec order. Loose items keep their places.
  const order = specOrder ?? new Map([...vg.expanded, ...vg.collapsed].map((g, i) => [g.id, i]));
  const stages = slots.filter((s) => s.stage).sort((a, b) => (order.get(a.it.id) ?? 1e9) - (order.get(b.it.id) ?? 1e9));
  let k = 0;
  const seq = slots.map((s) => (s.stage ? stages[k++] : s));
  const bands: Band[] = [];
  for (const s of seq) {
    const last = bands[bands.length - 1];
    if (!s.stage && last && !last.stage) last.items.push(s.it);
    else bands.push({ items: [s.it], stage: s.stage });
  }
  return bands;
}

/** The part of a visible graph below some top-level items: their nodes, groups and the edges inside them. */
export function subGraph(vg: VisibleGraph, items: TreeItem[]): VisibleGraph {
  const ids = new Set(flattenTree(items).map((i) => i.id));
  return {
    nodes: vg.nodes.filter((n) => ids.has(n.id)),
    expanded: vg.expanded.filter((g) => ids.has(g.id)),
    collapsed: vg.collapsed.filter((g) => ids.has(g.id)),
    edges: vg.edges.filter((e) => ids.has(e.source) && ids.has(e.target)),
    represent: vg.represent,
    parentOf: vg.parentOf,
    tree: items,
  };
}

export interface StackOptions {
  canvas?: CanvasSize;
  anchors?: ReadonlyMap<string, Anchor>;
  /** Spec order of the group ids. */
  specOrder?: ReadonlyMap<string, number>;
}

/**
 * The stacked arrangement (canvas part C, as the static `tables` layout): the top-level stages one under the other in
 * spec order, each laid out left to right inside, all at one left edge and as wide as the widest. An edge between two
 * bands gets a clean route through the gaps. `null` when the graph has no top-level stage.
 */
export async function layoutStacked(vg: VisibleGraph, sizes: ReadonlyMap<string, Size>, o: StackOptions = {}): Promise<LayoutResult | null> {
  const bands = bandsOf(vg, o.specOrder);
  if (!bands) return null;
  const anchors = o.anchors;
  const laid: { sub: VisibleGraph; r: LayoutResult; top: TreeItem[] }[] = [];
  for (const band of bands) {
    const sub = subGraph(vg, band.items);
    laid.push({ sub, r: await layoutRaw(sub, sizes, "LR", "flow", o.canvas, anchors), top: band.items });
  }
  // Which band holds each visible item, and the edges between bands.
  const bandOf = new Map<string, number>();
  laid.forEach((l, i) => flattenTree(l.top).forEach((t) => bandOf.set(t.id, i)));
  const cross = vg.edges.filter((e) => bandOf.has(e.source) && bandOf.has(e.target) && bandOf.get(e.source) !== bandOf.get(e.target));
  // A gap holds its edges 12 px apart.
  const through = bands.map(() => 0);
  for (const e of cross) {
    const a = bandOf.get(e.source)!;
    const b = bandOf.get(e.target)!;
    for (let i = Math.min(a, b); i < Math.max(a, b); i++) through[i]++;
  }
  const margin = 16;
  const abs = new Map<string, Box>();
  const rel = new Map<string, Box>();
  const edges = new Map<string, Pt[]>();
  let y = margin;
  laid.forEach(({ sub, r, top }, i) => {
    const boxes = top.map((t) => r.abs.get(t.id)).filter((b): b is Box => !!b);
    if (boxes.length === 0) return;
    const left = Math.min(...boxes.map((b) => b.x));
    const upper = Math.min(...boxes.map((b) => b.y));
    const lower = Math.max(...boxes.map((b) => b.y + b.h));
    const dx = margin - left;
    const dy = y - upper;
    for (const [id, b] of r.abs) abs.set(id, { ...b, x: b.x + dx, y: b.y + dy });
    for (const [id, b] of r.rel) rel.set(id, vg.parentOf.get(id) ? b : { ...b, x: b.x + dx, y: b.y + dy });
    for (const ed of sub.edges) {
      const pts = r.edges.get(ed.key);
      if (pts) edges.set(ed.key, pts.map((p) => ({ x: p.x + dx, y: p.y + dy })));
    }
    y += lower - upper + BAND_GAP + Math.min(160, 12 * through[i]);
  });
  // Every stage frame of a band of its own is as wide as the widest band, as the bands of the static figure.
  const right = Math.max(...[...abs.values()].map((b) => b.x + b.w));
  bands.forEach((band, i) => {
    if (!band.stage || band.items.length !== 1 || band.items[0].type !== "group") return;
    const id = band.items[0].id;
    const b = abs.get(id);
    if (!b || !laid[i]) return;
    abs.set(id, { ...b, w: right - b.x });
    rel.set(id, { ...rel.get(id)!, w: right - b.x });
  });
  // Edges between bands: a first route from port to port, then a clean route through the gaps.
  const stacks = stackIds(vg);
  const fixed = fixedPorts(vg, abs, anchors, stacks);
  const groups = new Map(vg.expanded.flatMap((g) => (abs.has(g.id) ? [[g.id, abs.get(g.id)!] as const] : [])));
  const heads = headerRects(vg, abs);
  // The first route, kept only when no clean one is found: out of the source, down the right of the widest band, along
  // the gap above the target's band, down left of the target and into it. It never enters its own ends from behind.
  const bandTop = laid.map(({ top }) => Math.min(...top.map((t) => abs.get(t.id)?.y ?? Infinity)));
  cross.forEach((e, k) => {
    const s = abs.get(e.source)!;
    const t = abs.get(e.target)!;
    const from = fixed.get(e.source)?.out ?? { x: s.x + s.w, y: s.y + Math.min(s.h / 2, 14) };
    const to = fixed.get(e.target)?.in ?? { x: t.x, y: t.y + Math.min(t.h / 2, 14) };
    const lane = right + 16 + 12 * k;
    const gapY = bandTop[bandOf.get(e.target)!] - BAND_GAP / 2;
    const x0 = Math.max(margin / 2, t.x - 12);
    edges.set(e.key, [from, { x: lane, y: from.y }, { x: lane, y: gapY }, { x: x0, y: gapY }, { x: x0, y: to.y }, to]);
  });
  const routed = cross.length > 0 ? rerouteEdges(vg, abs, edges, heads, groups, { direction: "LR", stacks, fixed, force: new Set(cross.map((e) => e.key)), clear: 12, local: 400 }) : edges;
  const all = [...abs.values()];
  const width = Math.max(...all.map((b) => b.x + b.w)) + margin;
  const height = Math.max(...all.map((b) => b.y + b.h)) + margin;
  const result: LayoutResult = { rel, abs, edges: withStubs(vg, abs, routed, anchors), width, height };
  if (anchors) result.anchors = anchors;
  return result;
}

/** True when the stacked arrangement applies: left to right and at least one top-level stage. */
export function stacks(vg: VisibleGraph, direction: Direction): boolean {
  return direction === "LR" && bandsOf(vg) !== null;
}

/** Size in px of the body text of a face at zoom 1: the rows of a table, the lines of a tui box. */
export const BODY_TEXT = 12;

/** Does the first view open fitted? Only when the fitted body text is at least the smallest text of the theme. */
export function opensFitted(fit: number, minText: number | undefined = 11): boolean {
  return fit * BODY_TEXT >= (minText ?? 11) - 0.01;
}

/** The top-level items in reading order: top to bottom, then left to right. */
function readingOrder(vg: VisibleGraph, abs: ReadonlyMap<string, Box>): { id: string; box: Box }[] {
  return vg.tree
    .map((t) => ({ id: t.id, box: abs.get(t.id) }))
    .filter((t): t is { id: string; box: Box } => !!t.box)
    .sort((a, b) => a.box.y - b.box.y || a.box.x - b.box.x);
}

/**
 * The viewport of a first view that does not fit: zoom 1, the top left corner of the first stage (the top-level item
 * that reads first) 24 px from the corner of the canvas. Pure.
 */
export function firstStageViewport(vg: VisibleGraph, result: Pick<LayoutResult, "abs">): { x: number; y: number; zoom: number } {
  const first = readingOrder(vg, result.abs)[0]?.box;
  return first ? { x: 24 - first.x * OPEN_ZOOM, y: 24 - first.y * OPEN_ZOOM, zoom: OPEN_ZOOM } : { x: 0, y: 0, zoom: OPEN_ZOOM };
}

/** What a first view at 100 % shows, by the zoom control: `stage a of 5 in view. f fits all`. Pure. */
export function firstViewNotice(vg: VisibleGraph, result: Pick<LayoutResult, "abs">): string {
  const groups = new Map([...vg.expanded, ...vg.collapsed].map((g) => [g.id, g]));
  const tops = readingOrder(vg, result.abs);
  const stages = tops.map((t) => groups.get(t.id)).filter((g): g is GroupView => g?.kind === "stage");
  const first = groups.get(tops[0]?.id ?? "");
  if (first?.kind === "stage") return `stage ${first.tag || first.label} of ${stages.length} in view. f fits all`;
  return "the start of the flow in view at 100 %. f fits all";
}

/** Band at the bottom of the canvas that the attribution link may cover. Nothing counts as visible there. */
export const FREE_BOTTOM = 24;

/** Zoom at which the whole layout fits the canvas, with a margin in px. Capped at 1.5. Pure. */
export function fitZoom(result: Pick<LayoutResult, "width" | "height">, canvas: CanvasSize, margin = 24): number {
  const w = Math.max(1, result.width - 32);
  const h = Math.max(1, result.height - FREE_BOTTOM - 32);
  return Math.min(MAX_FIT_ZOOM, (canvas.w - 2 * margin) / w, (canvas.h - FREE_BOTTOM - 2 * margin) / h);
}

/**
 * A graph that fits at 0.75 or more is fitted (at most 1.5). Text at 0.75 is small, but an overview may use it.
 * A first view that cannot fit opens at zoom 1 on the start of the flow.
 */
export const READABLE_ZOOM = 0.75;
export const OPEN_ZOOM = 1;
export const MAX_FIT_ZOOM = 1.5;

export interface BestLayout {
  result: LayoutResult;
  direction: Direction;
  style: LayoutStyle;
  /** Zoom at which the whole layout fits. */
  zoom: number;
  /** Nodes fully inside the free area at the first view. */
  visible: number;
}

export interface BestOptions {
  /** Direction the reader or the payload prefers. */
  direction: Direction;
  /** The reader chose the direction. It is not overridden. */
  forced: boolean;
  canvas: CanvasSize;
  /** Try the wrapping styles. Off for very large graphs. */
  tryStyles?: boolean;
  /** Payload order of the node ids. It picks the first source. */
  order?: ReadonlyMap<string, number>;
  /** The attach marks of the nodes (left to right only). */
  anchors?: ReadonlyMap<string, Anchor>;
}

/** The viewport of the first view of a layout that cannot fit at 1: zoom 1 on the start of the flow. */
function openingViewport(vg: VisibleGraph, result: LayoutResult, direction: Direction, canvas: CanvasSize, order?: ReadonlyMap<string, number>) {
  return startViewport({ vg, result, direction }, canvas, OPEN_ZOOM, order ?? new Map());
}

/** Count the nodes that lie fully inside the free area for a viewport. Pure. */
export function countVisible(vg: VisibleGraph, abs: ReadonlyMap<string, Box>, v: { x: number; y: number; zoom: number }, canvas: CanvasSize): number {
  let n = 0;
  for (const id of [...vg.nodes.map((x) => x.id), ...vg.collapsed.map((g) => g.id)]) {
    const b = abs.get(id);
    if (!b) continue;
    const x0 = b.x * v.zoom + v.x;
    const y0 = b.y * v.zoom + v.y;
    if (x0 >= 0 && y0 >= 0 && x0 + b.w * v.zoom <= canvas.w && y0 + b.h * v.zoom <= canvas.h - FREE_BOTTOM) n++;
  }
  return n;
}

function scoreLayout(vg: VisibleGraph, result: LayoutResult, direction: Direction, style: LayoutStyle, o: BestOptions): BestLayout {
  const zoom = fitZoom(result, o.canvas);
  let visible = 0;
  if (zoom >= READABLE_ZOOM) {
    visible = vg.nodes.length + vg.collapsed.length;
  } else {
    const v = openingViewport(vg, result, direction, o.canvas, o.order);
    visible = v ? countVisible(vg, result.abs, v, o.canvas) : 0;
  }
  return { result, direction, style, zoom, visible };
}

/**
 * Better layout: the one with the larger fit zoom, by at least 8 percent. The canvas opens fitted (canvas part B), so the
 * fit zoom is the size of the text at the first view. On a tie, the one that shows more nodes at zoom 1.
 */
function better(a: BestLayout, b: BestLayout): boolean {
  if (a.zoom > b.zoom * 1.08) return true;
  if (b.zoom > a.zoom * 1.08) return false;
  return a.visible > b.visible;
}

/**
 * Try the layout styles for one direction. The plain flow wins when it already fits at 1 or more.
 * Else a layout must fit reasonably as a whole (at least 60 percent of the best fit zoom), so that Fit
 * and the export stay readable. Among those, the one that shows most nodes at zoom 1 wins.
 */
async function bestStyle(vg: VisibleGraph, sizes: ReadonlyMap<string, Size>, direction: Direction, o: BestOptions): Promise<BestLayout> {
  const flow = await layoutGraph(vg, sizes, direction, "flow", o.canvas, o.anchors);
  const first = scoreLayout(vg, flow, direction, "flow", o);
  if (first.zoom >= READABLE_ZOOM || o.tryStyles === false) return first;
  const all = [first];
  for (const style of stylesFor(direction).slice(1)) {
    const r = await layoutGraph(vg, sizes, direction, style, o.canvas, o.anchors);
    all.push(scoreLayout(vg, r, direction, style, o));
  }
  const maxFit = Math.max(...all.map((c) => c.zoom));
  const pool = all.filter((c) => c.zoom >= READABLE_ZOOM || c.zoom >= 0.6 * maxFit);
  let best = pool[0];
  for (const cand of pool.slice(1)) if (better(cand, best)) best = cand;
  return best;
}

/**
 * The layout the viewer shows. It tries the layout styles. When the reader did not choose a direction
 * and the preferred one cannot fit at zoom 1, it also tries the other direction and takes it
 * when it shows at least 25 percent more nodes at zoom 1 (or fits at 1 or more).
 */
export async function layoutBest(vg: VisibleGraph, sizes: ReadonlyMap<string, Size>, o: BestOptions): Promise<BestLayout> {
  const pref = await bestStyle(vg, sizes, o.direction, o);
  if (o.forced || pref.zoom >= READABLE_ZOOM) return pref;
  const otherDir: Direction = o.direction === "LR" ? "TB" : "LR";
  const other = await bestStyle(vg, sizes, otherDir, o);
  if (other.zoom >= READABLE_ZOOM) return other;
  return other.visible >= pref.visible * 1.25 && other.visible > pref.visible ? other : pref;
}

/**
 * Viewport of the first view of a layout that does not fit. Pure.
 * It is anchored at the top left corner of the FIRST top-level group or node in flow order, with a 24 px margin,
 * so the first header is whole. The rest of the layout continues to the right and below.
 */
export function startViewport(
  laid: { vg: VisibleGraph; result: Pick<LayoutResult, "abs">; direction: Direction },
  _canvas: CanvasSize,
  zoom: number,
  _order: ReadonlyMap<string, number> = new Map(),
) {
  void _order;
  const boxes = laid.vg.tree.map((t) => laid.result.abs.get(t.id)).filter((b): b is Box => !!b);
  const first = boxes[0];
  if (!first) return null;
  const margin = 24;
  // The left edge is the first item in flow order. The top is the highest top-level item that starts in the first screen,
  // so that no group header is cut by the top edge.
  const span = _canvas.w / zoom;
  const bottom = first.y + _canvas.h / zoom;
  // Items that start left of the first one and fall in the same screen move the left edge with them.
  let left = first.x;
  for (const b of boxes) if (b.x > first.x - span && b.y < bottom) left = Math.min(left, b.x);
  let top = first.y;
  for (const b of boxes) if (b.x < left + span && b.x + b.w > left && b.y < bottom) top = Math.min(top, b.y);
  return { x: margin - left * zoom, y: margin - top * zoom, zoom };
}

export interface Bounds {
  l: number;
  t: number;
  r: number;
  b: number;
}

/** Bounds of every box of a layout. */
export function layoutBounds(abs: ReadonlyMap<string, Box>): Bounds | null {
  const all = [...abs.values()];
  if (all.length === 0) return null;
  return { l: Math.min(...all.map((b) => b.x)), t: Math.min(...all.map((b) => b.y)), r: Math.max(...all.map((b) => b.x + b.w)), b: Math.max(...all.map((b) => b.y + b.h)) };
}

/** On which sides of the canvas does content continue? Pure. Used for the soft fades. */
export function contentBeyond(bounds: Bounds | null, v: { x: number; y: number; zoom: number }, canvas: CanvasSize): { left: boolean; right: boolean; top: boolean; bottom: boolean } {
  if (!bounds) return { left: false, right: false, top: false, bottom: false };
  return {
    left: bounds.l * v.zoom + v.x < -2,
    right: bounds.r * v.zoom + v.x > canvas.w + 2,
    top: bounds.t * v.zoom + v.y < -2,
    bottom: bounds.b * v.zoom + v.y > canvas.h - FREE_BOTTOM + 2,
  };
}

/**
 * Sides on which content continues, from the boxes that cross the view. A side shows a fade only when a box that is
 * in view along the other axis reaches past it. Pure.
 */
export function contentBeyondBoxes(boxes: Iterable<Box>, v: { x: number; y: number; zoom: number }, canvas: CanvasSize): { left: boolean; right: boolean; top: boolean; bottom: boolean } {
  const out = { left: false, right: false, top: false, bottom: false };
  const fh = canvas.h - FREE_BOTTOM;
  for (const b of boxes) {
    const x0 = b.x * v.zoom + v.x;
    const y0 = b.y * v.zoom + v.y;
    const x1 = x0 + b.w * v.zoom;
    const y1 = y0 + b.h * v.zoom;
    const inX = x1 > 0 && x0 < canvas.w;
    const inY = y1 > 0 && y0 < fh;
    if (inX && y0 < -2) out.top = true;
    if (inX && y1 > fh + 2) out.bottom = true;
    if (inY && x0 < -2) out.left = true;
    if (inY && x1 > canvas.w + 2) out.right = true;
  }
  return out;
}

export interface StickyHeader {
  id: string;
  x: number;
  y: number;
  maxWidth: number;
}

/**
 * A group whose header has scrolled out of the canvas while part of its frame is in view gets a copy of its header
 * at the top or left edge of the visible part of the frame. Positions are canvas pixels. Pure.
 */
export function stickyHeaders(
  vg: VisibleGraph,
  abs: ReadonlyMap<string, Box>,
  v: { x: number; y: number; zoom: number },
  canvas: CanvasSize,
): StickyHeader[] {
  const out: StickyHeader[] = [];
  const free = { w: canvas.w, h: canvas.h - FREE_BOTTOM };
  for (const g of vg.expanded) {
    const b = abs.get(g.id);
    if (!b) continue;
    const x0 = b.x * v.zoom + v.x;
    const y0 = b.y * v.zoom + v.y;
    const x1 = x0 + b.w * v.zoom;
    const y1 = y0 + b.h * v.zoom;
    const hw = Math.min(headerWidth(g) * 1, Math.max(0, b.w * v.zoom - 8));
    const hx = x0 + 4;
    const hy = y0 + 3;
    // The start of the header (pill and first letters) is what the reader needs. If it is in view, no copy.
    const whole = hx >= 0 && hy >= 0 && hx + Math.min(hw, 60) <= free.w && hy + 26 <= free.h;
    if (whole) continue;
    const ix0 = Math.max(x0, 0);
    const iy0 = Math.max(y0, 0);
    const ix1 = Math.min(x1, free.w);
    const iy1 = Math.min(y1, free.h);
    if (ix1 - ix0 < 60 || iy1 - iy0 < 44) continue;
    // The pill shows its full label or it is not shown: caret, kind word and label at the width they need.
    const need = 14 + 18 + (g.kind !== "stage" ? g.kind.length * 6.5 + 8 : 0) + g.label.length * 7.4;
    if (ix1 - ix0 - 8 < need) continue;
    const maxWidth = need;
    out.push({ id: g.id, x: Math.max(ix0 + 4, Math.min(hx, ix1 - maxWidth - 4)), y: Math.max(iy0 + 4, hy), maxWidth });
  }
  return out;
}

/** Read an ELK result into maps. Pure. */
export function readElkResult(out: ElkNode, vg: VisibleGraph): LayoutResult {
  const rel = new Map<string, Box>();
  const abs = new Map<string, Box>();
  const walk = (n: ElkNode, ox: number, oy: number) => {
    for (const c of n.children ?? []) {
      const x = c.x ?? 0;
      const y = c.y ?? 0;
      const w = c.width ?? 0;
      const h = c.height ?? 0;
      rel.set(c.id, { x, y, w, h });
      abs.set(c.id, { x: ox + x, y: oy + y, w, h });
      walk(c, ox + x, oy + y);
    }
  };
  walk(out, 0, 0);
  const edges = new Map<string, Pt[]>();
  (out.edges ?? []).forEach((e) => {
    const key = vg.edges[Number(e.id.slice(1))]?.key;
    const sec = e.sections?.[0];
    if (!key || !sec) return;
    edges.set(key, [sec.startPoint, ...(sec.bendPoints ?? []), sec.endPoint]);
  });
  return { rel, abs, edges, width: out.width ?? 0, height: out.height ?? 0 };
}

/** Ids of the nodes drawn as an array stack. */
export function stackIds(vg: VisibleGraph): Set<string> {
  return new Set(vg.nodes.filter((n) => drawnShape(n.shape) === "stack").map((n) => n.id));
}

/** Group header rectangles, by group id: the pill at the top left of each open group. */
export function headerRects(vg: VisibleGraph, abs: ReadonlyMap<string, Box>): Map<string, Box> {
  const out = new Map<string, Box>();
  for (const g of vg.expanded) {
    const b = abs.get(g.id);
    if (b) out.set(g.id, { x: b.x, y: b.y, w: Math.min(b.w, headerWidth(g)), h: 30 });
  }
  return out;
}
