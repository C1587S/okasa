import type { Edge, Node } from "@xyflow/react";
import { flattenTree, type VisibleGraph } from "./graph";
import { straightRoute } from "./geometry";
import { placeEdgeDecor } from "./labels";
import type { LayoutResult } from "./layout";
import type { Wire } from "./links";
import type { LinkData, RouteData } from "./nodes";
import type { BandBox } from "./bands";
import type { Mark, ViewPayload } from "./payload";
import type { Highlight } from "./tracks";

/**
 * Stacking, from the bottom: frames, node faces, edges, group headers, edge labels.
 * Edges run above the faces so a short edge is never lost behind a card. The export draws the same order.
 */
export const Z_LEAF = 10;
export const Z_EDGE = 20;
export const Z_HEAD = 30;

/** What a diff figure keeps at full weight (section 8): the nodes with a change, and the edges that end at a node whose shape changed. A folded group stands for its members. */
export function diffKeep(payload: ViewPayload, vg: VisibleGraph): { nodes: Set<string>; edges: Set<string> } {
  const nodes = new Set<string>();
  const shaped = new Set<string>();
  for (const n of payload.nodes ?? []) {
    if (!n.diff || n.diff.length === 0) continue;
    const rep = vg.represent.get(n.id);
    if (!rep) continue;
    nodes.add(rep);
    if (n.diff.includes("shape")) shaped.add(rep);
  }
  const edges = new Set<string>();
  for (const e of vg.edges) if (shaped.has(e.source) || shaped.has(e.target)) edges.add(e.key);
  return { nodes, edges };
}

export interface FlowModel {
  nodes: Node[];
  edges: Edge[];
}

/** What the canvas adds to the plain model: open tracks and their wires, the reader's marks and notes. */
export interface FlowExtras {
  hl?: Highlight | null;
  /** Wires of tracked links (links.ts). Each replaces the quiet edge it rides on. */
  wires?: readonly Wire[];
  marks?: Readonly<Record<string, Mark>>;
  notes?: Readonly<Record<string, string>>;
  /** Animated flow on the quiet edges. Never under reduced motion: the caller decides. */
  animate?: boolean;
  /**
   * Draw the group frames. Off in the force and radial arrangements (critic C4): a node placed freely may rest inside a
   * frame it is not a member of. Then every node carries the tag of its stage instead, and no node has a parent.
   */
  frames?: boolean;
  /** Layer bands, drawn under everything. */
  bands?: readonly BandBox[];
  /** A diff figure: the visible ids that stay at full weight. Every other node and edge is dimmed. */
  diffKeep?: { nodes: ReadonlySet<string>; edges: ReadonlySet<string> } | null;
}

/** The tag of the top-level stage that holds an item: its letter, else its label. Null outside a stage. */
export function stageTag(vg: VisibleGraph, id: string): { tag: string; label: string } | null {
  const groups = new Map([...vg.expanded, ...vg.collapsed].map((g) => [g.id, g]));
  let top: string | null = null;
  for (let cur = vg.parentOf.get(id) ?? null, i = 0; cur && i < 100; cur = vg.parentOf.get(cur) ?? null, i++) top = cur;
  const g = top ? groups.get(top) : undefined;
  if (!g || g.kind !== "stage") return null;
  return { tag: g.tag || (g.label.length > 14 ? `${g.label.slice(0, 13)}\u2026` : g.label), label: g.label };
}

/** Visible ids that a track passes: the representatives of the track's nodes. Open frames are never dimmed. */
export function trackedVisible(vg: VisibleGraph, hl: Highlight): { nodes: Set<string>; edges: Set<string> } {
  const nodes = new Set<string>();
  for (const id of hl.nodes.keys()) {
    const rep = vg.represent.get(id);
    if (rep) nodes.add(rep);
  }
  const edges = new Set<string>();
  for (const ve of vg.edges) if (ve.keys.some((k) => hl.edges.has(k))) edges.add(ve.key);
  return { nodes, edges };
}

/**
 * Turn a visible graph and its layout into React Flow nodes and edges. Pure.
 * `selectedId` is the id that the inspector shows. A hidden id selects the collapsed group that holds it.
 * `pinned` holds the ids the reader moved. They carry the class `dn-pinned`.
 * With `draggable`, nodes, collapsed groups and group frames can be moved. Headers never are.
 */
export function buildFlow(
  vg: VisibleGraph,
  layout: LayoutResult,
  selectedId: string | null,
  vertical: boolean,
  emph?: { nodes: ReadonlySet<string>; edges: ReadonlySet<string> } | null,
  draggable = false,
  pinned?: ReadonlySet<string>,
  extra: FlowExtras = {},
): FlowModel {
  if (extra.hl) emph = trackedVisible(vg, extra.hl);
  else if (extra.diffKeep) emph = extra.diffKeep;
  const marks = extra.marks ?? {};
  const notes = extra.notes ?? {};
  // A mark is a data attribute the stylesheet reads. A note is plain text in the title: never markup.
  const markAttr = (id: string) => {
    const a: Record<string, string> = {};
    if (marks[id]) a["data-mark"] = marks[id];
    if (notes[id]) a.title = `Note: ${notes[id]}`;
    return Object.keys(a).length > 0 ? a : undefined;
  };
  const noted = (id: string) => (notes[id] ? "dn-noted" : "");
  const groupById = new Map([...vg.expanded, ...vg.collapsed].map((g) => [g.id, g]));
  const nodeById = new Map(vg.nodes.map((n) => [n.id, n]));
  const selectedVisible = selectedId ? (vg.represent.get(selectedId) ?? selectedId) : null;
  const frames = extra.frames !== false;
  const nodes: Node[] = [];
  for (const b of extra.bands ?? []) {
    nodes.push({
      id: `band:${b.id}`,
      type: "band",
      position: { x: b.x, y: b.y },
      data: { band: b, vertical },
      width: b.w,
      height: b.h,
      style: { width: b.w, height: b.h, pointerEvents: "none" },
      zIndex: -1,
      draggable: false,
      selectable: false,
      connectable: false,
      focusable: false,
      deletable: false,
      className: "dn-band-node",
    });
  }
  for (const it of flattenTree(vg.tree)) {
    if (!frames && it.type === "group") continue;
    const box = frames ? layout.rel.get(it.id) : layout.abs.get(it.id);
    if (!box) continue;
    const parent = frames ? (vg.parentOf.get(it.id) ?? undefined) : undefined;
    const stage = frames ? null : stageTag(vg, it.id);
    const base = {
      id: it.id,
      position: { x: box.x, y: box.y },
      parentId: parent ?? undefined,
      draggable,
      connectable: false,
      selected: it.id === selectedVisible,
      focusable: true,
    };
    if (it.type === "node") {
      const item = nodeById.get(it.id)!;
      nodes.push({
        ...base,
        type: "leaf",
        data: stage ? { item, stage } : { item },
        zIndex: Z_LEAF,
        measured: { width: box.w, height: box.h },
        ariaLabel: `${item.label}${marks[it.id] ? `, mark ${marks[it.id].slice(1)}` : ""}${notes[it.id] ? ", has a note" : ""}`,
        className: [emph && !emph.nodes.has(it.id) ? "dn-dim" : "", pinned?.has(it.id) ? "dn-pinned" : "", noted(it.id)].filter(Boolean).join(" ") || undefined,
        domAttributes: markAttr(it.id),
      });
    } else if (it.type === "collapsed") {
      const group = groupById.get(it.id)!;
      nodes.push({
        ...base,
        type: "collapsed",
        data: stage ? { group, stage } : { group },
        zIndex: Z_LEAF,
        measured: { width: box.w, height: box.h },
        ariaLabel: `${group.label}, collapsed group`,
        className: [emph && !emph.nodes.has(it.id) ? "dn-dim" : "", pinned?.has(it.id) ? "dn-pinned" : "", noted(it.id)].filter(Boolean).join(" ") || undefined,
        domAttributes: markAttr(it.id),
      });
    } else {
      const group = groupById.get(it.id)!;
      nodes.push({
        ...base,
        type: "frame",
        data: { group },
        width: box.w,
        height: box.h,
        style: { width: box.w, height: box.h },
        ariaLabel: `${group.label}, group`,
      });
    }
  }
  // Headers of open groups are nodes of their own, above the edges.
  for (const g of frames ? vg.expanded : []) {
    const box = layout.abs.get(g.id);
    if (!box) continue;
    nodes.push({
      id: `${g.id}::head`,
      type: "head",
      position: { x: box.x, y: box.y },
      data: { group: g },
      width: box.w,
      height: 32,
      style: { width: box.w, height: 32, pointerEvents: "none" },
      zIndex: Z_HEAD,
      draggable: false,
      selectable: false,
      connectable: false,
      focusable: false,
      deletable: false,
      className: "dn-head-node",
    });
  }
  const edges: Edge[] = [];
  const routeOf = (ve: (typeof vg.edges)[number]) => {
    const pts = layout.edges.get(ve.key);
    if (pts) return pts;
    const a = layout.abs.get(ve.source);
    const b = layout.abs.get(ve.target);
    return a && b ? straightRoute(a, b, !vertical) : undefined;
  };
  const decor = placeEdgeDecor(vg, layout, routeOf);
  const labelRects = decor.labels;
  const wires = extra.wires ?? [];
  const replaced = new Set(wires.map((w) => w.edgeKey));
  for (const ve of vg.edges) {
    const points = routeOf(ve);
    if (!points) continue;
    // A tracked link replaces the quiet edge it rides on.
    if (replaced.has(ve.key)) continue;
    const data: RouteData = {
      points,
      kind: ve.kind,
      line: ve.line,
      tone: ve.tone,
      label: ve.label ?? ve.port ?? ve.dependency,
      dims: ve.dims,
      labelRect: labelRects.get(ve.key) ?? null,
      markRect: decor.marks.get(ve.key) ?? null,
      // A dependency carries no dimension, so a track always dims it.
      dim: emph ? ve.kind === "control" || !emph.edges.has(ve.key) : false,
      keys: ve.keys,
      animate: !!extra.animate && ve.kind === "data" && !emph,
    };
    edges.push({
      id: ve.key,
      type: "route",
      source: ve.source,
      target: ve.target,
      // A quiet edge joins the node handles. Row handles carry the links of a track.
      sourceHandle: `out:${ve.source}`,
      targetHandle: `in:${ve.target}`,
      data,
      zIndex: Z_EDGE,
      selected: selectedId !== null && ve.keys.includes(selectedId),
      focusable: true,
      ariaLabel: `${ve.kind} edge from ${ve.source} to ${ve.target}${notes[ve.keys[0]] ? ", has a note" : ""}`,
      interactionWidth: 12,
      className: noted(ve.keys[0]) || undefined,
    });
  }
  for (const w of wires) {
    const data: LinkData = { points: w.points, cubic: w.cubic, channel: w.channel, fromRow: w.fromRow, toRow: w.toRow, links: w.links, edgeKey: w.payloadEdge };
    edges.push({
      id: w.id,
      type: "link",
      source: w.source,
      target: w.target,
      sourceHandle: w.sourceHandle,
      targetHandle: w.targetHandle,
      data,
      zIndex: Z_EDGE + 1,
      selected: selectedId !== null && selectedId === w.payloadEdge,
      focusable: true,
      ariaLabel: `track ${w.channel}: ${w.links.join(", ")}`,
      interactionWidth: 10,
      // A drawn line that carries several links lists their ids separated by spaces.
      domAttributes: { "data-link": w.links.join(" "), "data-edge": w.payloadEdge } as Record<string, string>,
    });
  }
  return { nodes, edges };
}
