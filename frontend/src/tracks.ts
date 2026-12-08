/**
 * Tracks in the viewer. A track is looked up by id in `payload.tracks`. The viewer highlights exactly
 * the rows, links, edges and nodes the track lists and never walks lineage. Track channels: track 1 single line, track 2 double line, tracks 3 and 4 repeat them and carry a tag at every node.
 * This replaces the dimension trace of 0.2 (`trace.ts`), which read `changes` and `input_dims`.
 */
import type { TrackView, ViewPayload } from "./payload";

export type ChannelNo = 1 | 2 | 3 | 4;

export interface Channel {
  n: ChannelNo;
  track: TrackView;
}

/** What the open tracks highlight. Every map holds ids from the payload, never computed paths. */
export interface Highlight {
  channels: Channel[];
  /** Row id to the channels that track it. */
  rows: Map<string, ChannelNo[]>;
  /** Link id to channels. */
  links: Map<string, ChannelNo[]>;
  /** Edge key to channels: the edges of the tracks' links. */
  edges: Map<string, ChannelNo[]>;
  /** Node id to channels. */
  nodes: Map<string, ChannelNo[]>;
  /** Node id to the channels whose tag sits at its start side (a path start). */
  startTags: Map<string, ChannelNo[]>;
  /** Node id to the channels whose tag sits at its far side (a branch point, or every node for tracks 3 and 4). */
  branchTags: Map<string, ChannelNo[]>;
}

const add = (m: Map<string, ChannelNo[]>, id: string, n: ChannelNo) => {
  const cur = m.get(id);
  if (!cur) m.set(id, [n]);
  else if (!cur.includes(n)) cur.push(n);
};

/** Single for tracks 1 and 3, double for 2 and 4. */
export function structureOf(n: ChannelNo): "single" | "double" {
  return n % 2 === 1 ? "single" : "double";
}

/** The track with this id, or undefined. */
export function trackById(payload: ViewPayload, id: string): TrackView | undefined {
  return (payload.tracks ?? []).find((t) => t.id === id);
}

/**
 * Branch points of one track: nodes where its path splits (two or more tracked out-edges) or joins (two or more tracked
 * in-edges). In-edges from the members of one `one_of` group into their shared output are alternatives, not a join.
 */
export function branchPoints(payload: ViewPayload, track: TrackView): string[] {
  const byKey = new Map((payload.edges ?? []).map((e) => [e.key, e]));
  const oneOf = new Map<string, string>();
  for (const g of payload.groups ?? []) if (g.kind === "one_of") for (const m of g.members ?? []) oneOf.set(m, g.id);
  const outs = new Map<string, Set<string>>();
  const ins = new Map<string, Set<string>>();
  for (const key of track.edges ?? []) {
    const e = byKey.get(key);
    if (!e) continue;
    outs.set(e.source, new Set([...(outs.get(e.source) ?? []), e.target]));
    // Sources that are alternatives of one group count once.
    ins.set(e.target, new Set([...(ins.get(e.target) ?? []), oneOf.get(e.source) ?? e.source]));
  }
  const out: string[] = [];
  for (const id of track.nodes ?? []) if ((outs.get(id)?.size ?? 0) >= 2 || (ins.get(id)?.size ?? 0) >= 2) out.push(id);
  return out;
}

/** Look the open tracks up. `null` when no known track is open. */
export function highlight(payload: ViewPayload, ids: readonly string[]): Highlight | null {
  const channels: Channel[] = [];
  for (const id of ids) {
    const t = trackById(payload, id);
    if (t && channels.length < 4) channels.push({ n: (channels.length + 1) as ChannelNo, track: t });
  }
  if (channels.length === 0) return null;
  const h: Highlight = { channels, rows: new Map(), links: new Map(), edges: new Map(), nodes: new Map(), startTags: new Map(), branchTags: new Map() };
  for (const { n, track } of channels) {
    for (const r of track.rows ?? []) add(h.rows, r, n);
    for (const k of track.links ?? []) add(h.links, k, n);
    for (const e of track.edges ?? []) add(h.edges, e, n);
    for (const id of track.nodes ?? []) add(h.nodes, id, n);
    const starts = new Set(track.starts ?? []);
    for (const id of starts) add(h.startTags, id, n);
    // Tracks 1 and 2 carry tags at starts and branch points. Tracks 3 and 4 at every node they pass.
    const far = n <= 2 ? branchPoints(payload, track) : (track.nodes ?? []).filter((id) => !starts.has(id));
    for (const id of far) add(h.branchTags, id, n);
  }
  return h;
}

/** The row of a track on a node: the first track row whose id starts with `<node id>#`. */
export function trackRowOn(track: TrackView, nodeId: string): string | null {
  return (track.rows ?? []).find((r) => r.startsWith(`${nodeId}#`)) ?? null;
}

/** One line for the track key: `name (role)`. */
export function trackTitle(track: TrackView): string {
  return track.role ? `${track.name} (${track.role})` : track.name;
}

/** Track ids a row can open: its dimension or variable, then the label set it fixes when the payload has that track. */
export function trackIdsOfRow(payload: ViewPayload, row: { id: string; name: string; kind: "dim" | "var" }): string[] {
  const ids = [`${row.kind}:${row.name}`, `labels:${row.id}`];
  const known = new Set((payload.tracks ?? []).map((t) => t.id));
  return ids.filter((id) => known.has(id));
}
