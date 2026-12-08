/**
 * Trace motion: the order and the stops of one track, and the maths of a marker that travels along it.
 *
 * Python gives the stops (`track.motion`: the viewer looks up and never walks lineage). This module
 * only reads that list. Motion states ORDER, never time, duration or size: every step takes the same time.
 * Pure: no DOM, no timers.
 */
import type { LinkKind, LinkView, MotionStep, NodeView, TrackView, ViewPayload } from "./payload";
import type { Pt } from "./geometry";
import type { Wire } from "./links";

/** The fixed line of the player and of every exported frame. */
export const MOTION_LINE = "Motion shows the order of steps, not time.";

/** Added to the fixed line when a stage holds several stops or a `one_of` group. */
export const ORDER_LINE = "Stops shown together have no order between them.";

export type StopKind = "start" | "carried" | LinkKind;

/** One stop of a stage: a node, or the members of a `one_of` group that the track enters (one stop: a run takes one). */
export interface Stop {
  /** Payload node id where the marker stands. For a group: the chosen member, else the first. */
  node: string;
  kind: StopKind;
  /** How the stop is named in a line: the node title, or `one of: <titles>` with the chosen member first. */
  name: string;
  /** The text line of the stop. It holds every fact the stop shows. */
  text: string;
  /** Link ids the marker travels to reach this stop, in order. Empty for a start: the marker appears. */
  legs: string[];
  /** True at the last stop of a path: the dimension is removed or written out, or the track goes no further. */
  end: boolean;
  /** Payload group id when the stop stands for the members of a `one_of` group. */
  group?: string;
  /** Every node the stop marks: the members of a group, else the node itself. */
  marks: string[];
}

/** The stops reached at the same depth of the track. They are shown together and have no order between them. */
export interface Stage {
  /** Position in the stage list, from 0. */
  index: number;
  stops: Stop[];
  /** The line when the markers have arrived. It names every stop and its change. */
  text: string;
  /** The line while the markers travel: `Moving to <names>.` */
  travel: string;
  /** True when any stop travels along a link. A stage of sources only stands. */
  travels: boolean;
}

const CHANGE_WORD: Record<LinkKind, string> = {
  pass: "Carried unchanged.",
  rename: "Renamed.",
  contract: "Contracted.",
  reduce: "Reduced.",
  select: "Selected.",
  unknown: "The change is not stated.",
};

/** The last part of a row id: `<node>#<name>` gives `<name>`. A row of a variant keeps its own prefix before the node. */
function rowName(rowId: string, names: ReadonlyMap<string, string>): string {
  return names.get(rowId) ?? rowId.slice(rowId.lastIndexOf("#") + 1);
}

function titleOf(node: NodeView | undefined, id: string): string {
  return node?.label || id;
}

/** `one of: A (chosen), B, C`. The chosen member comes first and is named as chosen, in words. */
function groupName(step: MotionStep, title: (id: string) => string): string {
  const members = step.members ?? [];
  const chosen = step.chosen && members.includes(step.chosen) ? step.chosen : null;
  const ordered = chosen ? [chosen, ...members.filter((m) => m !== chosen)] : members;
  return `one of: ${ordered.map((m) => (m === chosen ? `${title(m)} (chosen)` : title(m))).join(", ")}`;
}

/**
 * The stages of a track, from `track.motion` (Python computed them: the viewer never orders or walks links). A stage
 * holds the stops reached at the same depth. They are shown together and the motion gives no order between them. The
 * text of a stage names every stop in the order Python gave, which is a reading order of text and not a claim.
 * `null` when the track holds no stages, so the player is not offered.
 */
export function stagesOf(payload: ViewPayload, track: TrackView): Stage[] | null {
  const raw = (track.motion ?? []).filter((st) => Array.isArray(st) && st.length > 0);
  if (raw.length === 0) return null;
  const nodes = new Map((payload.nodes ?? []).map((n) => [n.id, n]));
  const title = (id: string) => titleOf(nodes.get(id), id);
  const rowNames = new Map<string, string>();
  for (const n of payload.nodes ?? []) for (const r of n.rows ?? []) rowNames.set(r.id, r.name);
  const found = new Map<string, LinkView>();
  for (const e of payload.edges ?? []) for (const k of e.links ?? []) found.set(k.id, k);
  return raw.map((steps, index) => {
    const stops: Stop[] = steps.map((step) => {
      const grouped = (step.members ?? []).length > 1;
      const name = grouped ? groupName(step, title) : title(step.node);
      const marks = grouped ? [...step.members!] : [step.node];
      const group = grouped ? step.group ?? undefined : undefined;
      const legs = (step.links ?? []).filter((id) => found.has(id));
      if (step.kind === "start") return { node: step.node, kind: "start" as const, name, text: `${track.name} starts at ${name}.`, legs: [], end: false, group, marks };
      const last = found.get(legs[legs.length - 1] ?? "");
      const a = last ? rowName(last.source, rowNames) : track.name;
      const b = last?.target ? rowName(last.target, rowNames) : null;
      const head = b && b !== a ? `${a} → ${b} at ${name}.` : `${a} at ${name}.`;
      const kind = step.kind;
      return { node: step.node, kind: kind === "pass" ? ("carried" as const) : kind, name, text: `${head} ${CHANGE_WORD[kind]}${step.end ? " The track ends here." : ""}`, legs, end: !!step.end, group, marks };
    });
    const together = stops.length > 1 ? "At the same step: " : "";
    const text = stops.every((s) => s.kind === "start")
      ? `${together}${track.name} starts at ${stops.map((s) => s.name).join("; ")}.`
      : `${together}${stops.map((s) => s.text).join(" ")}`;
    return { index, stops, text, travel: `Moving to ${stops.map((s) => s.name).join("; ")}.`, travels: stops.some((s) => s.legs.length > 0) };
  });
}

/** The text of a stage at a position: the markers name where they are going while they travel and where they are on arrival. */
export function stageLine(stage: Stage | undefined, f: number): string {
  if (!stage) return "";
  return f >= 1 ? stage.text : stage.travel;
}

/** The fixed lines of a run. The order line is added when a stage holds more than one stop or a `one_of` group. */
export function motionLines(stages: readonly Stage[]): string[] {
  const unordered = stages.some((s) => s.stops.length > 1 || s.stops.some((p) => p.group));
  return unordered ? [MOTION_LINE, ORDER_LINE] : [MOTION_LINE];
}

/** Points of a wire, a cubic curve sampled to a polyline. */
export function wirePoints(wire: Pick<Wire, "points" | "cubic">, samples = 16): Pt[] {
  const p = wire.points;
  if (!wire.cubic || p.length !== 4) return p;
  const out: Pt[] = [];
  for (let i = 0; i <= samples; i++) {
    const t = i / samples;
    const u = 1 - t;
    out.push({
      x: u * u * u * p[0].x + 3 * u * u * t * p[1].x + 3 * u * t * t * p[2].x + t * t * t * p[3].x,
      y: u * u * u * p[0].y + 3 * u * u * t * p[1].y + 3 * u * t * t * p[2].y + t * t * t * p[3].y,
    });
  }
  return out;
}

/** The polyline a stop travels: the wires of its legs, joined in order. Empty when no leg has a wire. */
export function pathOf(stop: Pick<Stop, "legs">, wires: readonly Wire[]): Pt[] {
  const out: Pt[] = [];
  for (const id of stop.legs) {
    const w = wires.find((x) => x.links.includes(id));
    if (!w) continue;
    for (const pt of wirePoints(w)) {
      const last = out[out.length - 1];
      if (!last || last.x !== pt.x || last.y !== pt.y) out.push(pt);
    }
  }
  return out;
}

/** The point at fraction `f` (0 to 1) of the length of a polyline. Undefined for an empty one. */
export function pointAt(path: readonly Pt[], f: number): Pt | undefined {
  if (path.length === 0) return undefined;
  if (path.length === 1 || f <= 0) return path[0];
  if (f >= 1) return path[path.length - 1];
  let total = 0;
  for (let i = 1; i < path.length; i++) total += Math.hypot(path[i].x - path[i - 1].x, path[i].y - path[i - 1].y);
  if (total === 0) return path[0];
  let left = f * total;
  for (let i = 1; i < path.length; i++) {
    const seg = Math.hypot(path[i].x - path[i - 1].x, path[i].y - path[i - 1].y);
    if (left <= seg && seg > 0) {
      const t = left / seg;
      return { x: path[i - 1].x + (path[i].x - path[i - 1].x) * t, y: path[i - 1].y + (path[i].y - path[i - 1].y) * t };
    }
    left -= seg;
  }
  return path[path.length - 1];
}

/** Smooth step, so the marker eases in and out. Equal time per step is kept: only the speed inside a step varies. */
export const ease = (f: number): number => (f <= 0 ? 0 : f >= 1 ? 1 : f * f * (3 - 2 * f));

export interface Speed {
  id: "slow" | "normal" | "fast";
  label: string;
  /** Milliseconds for each step, the same for every step. */
  ms: number;
}

export const SPEEDS: readonly Speed[] = [
  { id: "slow", label: "Slow", ms: 2400 },
  { id: "normal", label: "Normal", ms: 1400 },
  { id: "fast", label: "Fast", ms: 700 },
];

/** Where the markers are at a position of the player: the stage they travel to and how far along it is. */
export interface Position {
  stage: number;
  /** 0 to 1. At 1 the markers stand on the stops. */
  f: number;
}

export interface Placed {
  x: number;
  y: number;
  /** The node the marker stands on or travels to, as payload id. */
  node: string;
}

/**
 * The markers for a position: one for each stop of the stage, all at the same fraction of their own way. `anchor` is
 * where a marker stands at a node when no wire arrives (a start, a branch or a leg without a wire). A stop whose node
 * has no place on the canvas has no marker.
 */
export function place(stages: readonly Stage[], pos: Position, wires: readonly Wire[], anchor: (node: string) => Pt | undefined): Placed[] {
  const stage = stages[pos.stage];
  if (!stage) return [];
  const out: Placed[] = [];
  for (const stop of stage.stops) {
    const path = pathOf(stop, wires);
    const end = anchor(stop.node);
    if (path.length < 2) {
      if (end) out.push({ ...end, node: stop.node });
      continue;
    }
    const p = pointAt(path, ease(pos.f));
    if (p) out.push({ x: p.x, y: p.y, node: stop.node });
  }
  return out;
}

/** Every node a stage marks: its stops, and all members of a group. */
export function marked(stage: Stage | undefined): string[] {
  return stage ? [...new Set(stage.stops.flatMap((s) => s.marks))] : [];
}

/** Share of a step that the markers spend travelling. The rest they stand on the stops. A stage without a leg only stands. */
export const TRAVEL = 0.6;

/** One frame of an exported run: where the markers are and how long the frame stays. */
export interface Timed {
  pos: Position;
  ms: number;
}

/**
 * The frames of one run. Every stage takes `stepMs`, whatever its length on the canvas: motion states order, not time.
 * A stage with a leg has `tween` frames of travel and one frame of rest. Without a tween (reduced motion) each stage is
 * one frame.
 */
export function schedule(stages: readonly Stage[], tween: number, stepMs: number): Timed[] {
  const out: Timed[] = [];
  for (let s = 0; s < stages.length; s++) {
    if (!(tween > 0 && stages[s].travels)) {
      out.push({ pos: { stage: s, f: 1 }, ms: stepMs });
      continue;
    }
    for (let k = 0; k < tween; k++) out.push({ pos: { stage: s, f: k / tween }, ms: (stepMs * TRAVEL) / tween });
    out.push({ pos: { stage: s, f: 1 }, ms: stepMs * (1 - TRAVEL) });
  }
  return out;
}

/** The position at `t` ms from the start of a run of equal steps, or `null` after the last stage. */
export function positionAt(stages: readonly Stage[], t: number, stepMs: number): Position | null {
  if (t < 0 || stages.length === 0) return stages.length ? { stage: 0, f: 1 } : null;
  const s = Math.floor(t / stepMs);
  if (s >= stages.length) return null;
  const u = (t - s * stepMs) / stepMs;
  return { stage: s, f: stages[s].travels ? Math.min(1, u / TRAVEL) : 1 };
}
