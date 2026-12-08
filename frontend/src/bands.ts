import { layoutFromLeaves } from "./arrange";
import type { VisibleGraph } from "./graph";
import type { Anchor, Box, LayoutResult } from "./layout";
import type { LevelView, ViewPayload } from "./payload";

/**
 * Layer bands. A band is the strip of one processing level.
 * Top-to-bottom flow: bands are rows with a label column at the left. Left-to-right flow: bands are columns with a label strip on top.
 * The band of a node comes from the payload alone. The post-layout pass then moves each node along the band axis only.
 */

/** The band of a node with no level that is not an input. */
export const UNKNOWN_BAND = "?";
/** Gap between two bands. */
export const BAND_GAP = 4;
/** Room a node keeps from the edge of its band, on the band axis. */
export const BAND_PAD = 16;
/** Width of the label column of a row band. */
export const LABEL_COL = 112;
/** Height of the label strip of a column band. */
export const LABEL_STRIP = 28;
/** Least thickness of a band: a row holds its label, a column holds its words on one line. */
const MIN_ROW = 64;
const MIN_COL = 232;

export interface BandBox {
  /** `D1`, `D2`, `D3` or `?`. */
  id: string;
  /** The words under the id: the label of the payload, or "level not stated". */
  words: string;
  x: number;
  y: number;
  w: number;
  h: number;
  /** True for a row band (top-to-bottom flow, label column at the left). False for a column band (label strip on top). */
  vertical?: boolean;
}

/** Levels of the payload that nodes use, plus `?` when a node has no band. Same order as `payload.levels`. */
function wordsOf(levels: readonly LevelView[], id: string): string {
  if (id === UNKNOWN_BAND) return "level not stated";
  return levels.find((l) => l.id === id)?.label ?? "";
}

/**
 * The level id of every payload node. Pure.
 * 1. A node that declares a level keeps it.
 * 2. An operation without one takes the level of its first output that has one.
 * 3. An input (a node with no incoming edge) without one takes the level of its first consumer.
 * 4. Any other node goes to `?`.
 */
export function assignLevels(payload: ViewPayload): Map<string, string> {
  const nodes = payload.nodes ?? [];
  const known = new Set((payload.levels ?? []).map((l) => l.id as string));
  const out = new Map<string, string>();
  for (const n of nodes) if (n.level && known.has(n.level)) out.set(n.id, n.level);
  const order = new Map(nodes.map((n, i) => [n.id, i]));
  const outs = new Map<string, string[]>();
  const ins = new Set<string>();
  for (const e of payload.edges ?? []) {
    if (e.source === e.target) continue;
    outs.set(e.source, [...(outs.get(e.source) ?? []), e.target]);
    ins.add(e.target);
  }
  for (const [k, v] of outs) outs.set(k, [...v].sort((a, b) => (order.get(a) ?? 1e9) - (order.get(b) ?? 1e9)));
  for (const n of nodes) {
    if (out.has(n.id) || n.kind !== "op") continue;
    const to = (outs.get(n.id) ?? []).find((t) => out.has(t));
    if (to) out.set(n.id, out.get(to)!);
  }
  // An input takes the band of its first consumer. A consumer that waits for its own band is read on the next pass.
  for (let pass = 0; pass < 3; pass++) {
    for (const n of nodes) {
      if (out.has(n.id) || ins.has(n.id)) continue;
      const to = (outs.get(n.id) ?? []).find((t) => out.has(t));
      if (to) out.set(n.id, out.get(to)!);
    }
    for (const n of nodes) {
      if (out.has(n.id) || n.kind !== "op") continue;
      const to = (outs.get(n.id) ?? []).find((t) => out.has(t));
      if (to) out.set(n.id, out.get(to)!);
    }
  }
  for (const n of nodes) if (!out.has(n.id)) out.set(n.id, UNKNOWN_BAND);
  return out;
}

/**
 * The band of every visible leaf: a node by its level, a folded group by the last level inside it, else by its last member.
 * A node keeps its band when a group folds or unfolds, because the band depends on the node alone. Pure.
 */
export function bandOfVisible(payload: ViewPayload, vg: VisibleGraph): Map<string, string> {
  const level = assignLevels(payload);
  const groupById = new Map((payload.groups ?? []).map((g) => [g.id, g]));
  const memberNodes = (id: string, seen = new Set<string>()): string[] => {
    if (seen.has(id)) return [];
    seen.add(id);
    const g = groupById.get(id);
    if (!g) return level.has(id) ? [id] : [];
    return (g.members ?? []).flatMap((m) => memberNodes(m, seen));
  };
  const out = new Map<string, string>();
  for (const n of vg.nodes) out.set(n.id, level.get(n.id) ?? UNKNOWN_BAND);
  for (const g of vg.collapsed) {
    const lv = (g.levels ?? []).filter((l) => (payload.levels ?? []).some((x) => x.id === l));
    const last = lv[lv.length - 1];
    if (last) {
      out.set(g.id, last);
      continue;
    }
    const mem = memberNodes(g.id);
    out.set(g.id, mem.length > 0 ? (level.get(mem[mem.length - 1]) ?? UNKNOWN_BAND) : UNKNOWN_BAND);
  }
  return out;
}

export interface BandedLayout {
  result: LayoutResult;
  bands: BandBox[];
}

/**
 * Post-layout pass. Each leaf keeps its place along the flow and its place relative to the others of its band. Its
 * coordinate on the band axis moves into the range of its band. Group frames and edge routes are made again. Pure.
 * Empty bands are not drawn. `vertical` is top-to-bottom flow.
 */
export function applyBands(
  payload: ViewPayload,
  vg: VisibleGraph,
  base: LayoutResult,
  vertical: boolean,
  anchors?: ReadonlyMap<string, Anchor>,
): BandedLayout {
  const bandOf = bandOfVisible(payload, vg);
  const levels = payload.levels ?? [];
  const ids = [...levels.map((l) => l.id as string), UNKNOWN_BAND].filter((id) => [...bandOf.values()].includes(id));
  const leaves = new Map<string, Box>();
  for (const id of bandOf.keys()) {
    const b = base.abs.get(id);
    if (b) leaves.set(id, b);
  }
  if (leaves.size === 0 || ids.length === 0) return { result: base, bands: [] };
  const lo = (b: Box) => (vertical ? b.y : b.x);
  const size = (b: Box) => (vertical ? b.h : b.w);
  const moved = new Map<string, Box>();
  const spans: { id: string; from: number; thick: number }[] = [];
  let cursor = 16;
  for (const id of ids) {
    const inBand = [...leaves].filter(([k]) => bandOf.get(k) === id);
    const start = Math.min(...inBand.map(([, b]) => lo(b)));
    const end = Math.max(...inBand.map(([, b]) => lo(b) + size(b)));
    const thick = Math.max(end - start + 2 * BAND_PAD, vertical ? MIN_ROW : MIN_COL);
    for (const [k, b] of inBand) {
      const at = cursor + BAND_PAD + (lo(b) - start);
      moved.set(k, vertical ? { ...b, x: b.x + LABEL_COL, y: at } : { ...b, x: at, y: b.y + LABEL_STRIP });
    }
    spans.push({ id, from: cursor, thick });
    cursor += thick + BAND_GAP;
  }
  const result = layoutFromLeaves(vg, moved, anchors ?? base.anchors);
  const extent = vertical
    ? Math.max(...[...moved.values()].map((b) => b.x + b.w)) + BAND_PAD
    : Math.max(...[...moved.values()].map((b) => b.y + b.h)) + BAND_PAD;
  const bands: BandBox[] = spans.map((s) => ({
    id: s.id,
    words: wordsOf(levels, s.id),
    vertical,
    x: vertical ? 16 : s.from,
    y: vertical ? s.from : 16,
    w: vertical ? extent - 16 : s.thick,
    h: vertical ? s.thick : extent - 16,
  }));
  // The canvas takes in the bands.
  const w = Math.max(result.width, ...bands.map((b) => b.x + b.w + 16));
  const h = Math.max(result.height, ...bands.map((b) => b.y + b.h + 16));
  return { result: { ...result, width: w, height: h }, bands };
}
