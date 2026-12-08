/**
 * What a row face (`table`, `tui`) prints for a node besides its rows: the change marks of each row, the header badge,
 * the text lines under an operation and the change line of a `tui` operation box. Pure functions of the payload.
 *
 * They read one hop only: the row's own change, the links of the edges at the node, and the deprecated `changes` of the
 * producing operation for the source note. They never walk lineage.
 */
import type { Art, ConfigRefView, Detail, Face, NodeView, RowChange, RowView, Status, ViewPayload } from "./payload";

/** Entry mark of a dimension row, by its change. `source` and `pass` get none. */
export const ENTRY_MARKS: Partial<Record<RowChange, string>> = {
  introduce: "+",
  contract: "Σ",
  rename: "↦",
  reduce: "↓",
  select: "⊂",
  unknown: "?",
};
export const EXIT_MARK = "−";
export const FROM_MARK = "←";
/** Key words of the change marks. */
export const MARK_WORDS: Record<string, string> = {
  "+": "new here",
  "Σ": "receives a contraction",
  "↦": "renamed",
  "←": "from",
  "↓": "reduced to length 1",
  "⊂": "subset of labels",
  "?": "change not stated",
  "−": "leaves after this node",
};

export interface RowMark {
  /** Entry mark, or null. */
  entry: string | null;
  /** Names of the rows a contraction or rename came from, for `← name`. */
  from: string | null;
  /** No link of the row reaches a row of its name after the node. */
  leaves: boolean;
}

const nameOf = (rowId: string) => rowId.slice(rowId.lastIndexOf("#") + 1);

/** The change marks of every dimension row of the payload, by row id. Rows without a mark are absent. */
export function rowMarks(payload: ViewPayload): Map<string, RowMark> {
  const nodes = new Map((payload.nodes ?? []).map((n) => [n.id, n]));
  const outLinks = new Map<string, { target: string | null }[]>();
  const dataIn = new Map<string, string[]>();
  const dataOut = new Map<string, number>();
  for (const e of payload.edges ?? []) {
    for (const k of e.links ?? []) outLinks.set(k.source, [...(outLinks.get(k.source) ?? []), { target: k.target ?? null }]);
    if ((e.kind ?? "data") !== "data") continue;
    if (!(dataIn.get(e.target) ?? []).includes(e.source)) dataIn.set(e.target, [...(dataIn.get(e.target) ?? []), e.source]);
    dataOut.set(e.source, (dataOut.get(e.source) ?? 0) + 1);
  }
  const sourceNames = (node: NodeView, name: string): string | null => {
    for (const src of dataIn.get(node.id) ?? []) {
      const producer = nodes.get(src);
      if (!producer || !(producer.rows ?? []).some((r) => r.name === name)) continue;
      if (producer.kind !== "op") return null;
      const change = (producer.changes ?? []).find((c) => c.dim === name);
      return change && (change.source ?? []).length > 0 ? change.source!.join(", ") : null;
    }
    return null;
  };
  const out = new Map<string, RowMark>();
  for (const node of payload.nodes ?? []) {
    for (const row of node.rows ?? []) {
      if (row.kind !== "dim") continue; // change marks apply to dimension rows only
      let entry = ENTRY_MARKS[row.change ?? "unknown"] ?? null;
      if (node.kind === "external" && entry === "↓") entry = null; // an external node never uses ↓
      const from = row.change === "contract" || row.change === "rename" ? sourceNames(node, row.name) : null;
      // A sink gets no exit mark. Else the row leaves when none of its links reaches a row of its name.
      const leaves = (dataOut.get(node.id) ?? 0) > 0 && !(outLinks.get(row.id) ?? []).some((k) => k.target !== null && nameOf(k.target) === row.name);
      if (entry || from || leaves) out.set(row.id, { entry, from, leaves });
    }
  }
  return out;
}

/** Does this face draw rows for this node? Operations never draw rows. */
export function drawsRows(face: Face, node: Pick<NodeView, "kind">): boolean {
  return (face === "table" || face === "tui") && node.kind !== "op";
}

/** The rows a face draws, in spec order: dimensions, then variables at full detail. */
export function drawnRows(face: Face, node: NodeView, detail: Detail): RowView[] {
  if (!drawsRows(face, node)) return [];
  const rows = node.rows ?? [];
  return detail === "full" ? rows : rows.filter((r) => r.kind === "dim");
}

/** A value of the overview section of a node, for example `format`, `system` or `op`. */
export function overviewValue(node: NodeView, key: string): string | null {
  for (const s of node.sections ?? []) {
    if (s.id !== "overview") continue;
    const r = (s.rows ?? []).find((x) => x.key === key);
    if (r) return r.value;
  }
  return null;
}

/** Text of the header badge: the format, or `external` and its system. Minimal keeps only `external`. */
export function headerBadge(node: NodeView, detail: Detail): string | null {
  if (node.kind === "external") {
    const system = overviewValue(node, "system");
    return detail === "full" && system ? `external · ${system}` : "external";
  }
  if (node.kind === "data" && detail === "full") return overviewValue(node, "format");
  return null;
}

export type LineKind = "op" | "needs" | "warn" | "warn_more" | "caveat" | "record";
export interface StepLine {
  kind: LineKind;
  text: string;
  /** Typeset art of a `needs` line written in notation. */
  art?: Art | null;
}

/** A config record as a figure prints it. A call argument prints `call: <key> = <value>`. */
export function recordText(ref: ConfigRefView): string {
  const value = ref.value !== null && ref.value !== undefined ? ` = ${ref.value}` : "";
  if (ref.argument) return `call: ${ref.key}${value}`;
  if (ref.file.endsWith(".toml") && ref.key.includes(".")) {
    const at = ref.key.lastIndexOf(".");
    return `[${ref.key.slice(0, at)}] ${ref.key.slice(at + 1)}${value}`;
  }
  return `${ref.key}${value}`;
}

/** Records that select a node: a call argument, or a value on a member of a `one_of` group. */
export function selectingRecords(payload: ViewPayload, node: NodeView): ConfigRefView[] {
  const member = (payload.groups ?? []).some((g) => g.kind === "one_of" && (g.members ?? []).includes(node.id));
  return (node.config ?? []).filter((r) => r.argument || (member && r.value !== null && r.value !== undefined));
}

/**
 * Lines under an operation, in print order: `op` (full), `needs`, the warn line broken after its
 * colon, caveats with the short message of other warn and fail checks, and the selecting records (full).
 * For a data node: its caveats, then its selecting records at full detail.
 */
export function stepLines(payload: ViewPayload, node: NodeView, detail: Detail): StepLine[] {
  const full = detail === "full";
  const lines: StepLine[] = [];
  const records = full ? selectingRecords(payload, node).map((r) => ({ kind: "record" as const, text: recordText(r) })) : [];
  if (node.kind !== "op") {
    return [...(node.caveats ?? []).map((c) => ({ kind: "caveat" as const, text: c })), ...records];
  }
  const op = overviewValue(node, "op") ?? (node.face ?? []).find((r) => r.key === "op")?.value ?? null;
  if (full && op) lines.push({ kind: "op", text: op });
  for (const n of node.needs ?? []) lines.push({ kind: "needs", text: `needs ${n.text}`, art: n.art ?? null });
  const warned = (node.checks ?? []).filter((c) => c.status === "warn").map((c) => c.label);
  for (const label of warned) {
    const at = label.indexOf(": ");
    if (at < 0) lines.push({ kind: "warn", text: label });
    else {
      lines.push({ kind: "warn", text: label.slice(0, at + 1) });
      lines.push({ kind: "warn_more", text: label.slice(at + 2) });
    }
  }
  const caveats = [...(node.caveats ?? [])];
  for (const c of node.checks ?? []) if (c.status === "fail" && !caveats.includes(c.label)) caveats.push(c.label);
  for (const c of caveats) lines.push({ kind: "caveat", text: c });
  return [...lines, ...records];
}

/**
 * The change line of a `tui` operation box: the entry marks of its rows (`Σ GID_1 ← hierid`, `+window +statistic`),
 * then `−name` for each dimension on an input that is not on the output.
 */
export function changeLine(payload: ViewPayload, node: NodeView): string {
  if (node.kind !== "op") return "";
  const parts: string[] = [];
  const intoRow = new Map<string, Set<string>>();
  const inputs = new Set<string>();
  const kindOf = new Map((payload.nodes ?? []).flatMap((n) => (n.rows ?? []).map((r) => [r.id, r.kind] as const)));
  for (const e of payload.edges ?? []) {
    if (e.target !== node.id || (e.kind ?? "data") !== "data") continue;
    for (const k of e.links ?? []) {
      // Only dimensions are removed by a step. A variable is not a dimension.
      if (kindOf.get(k.source) !== "dim") continue;
      inputs.add(nameOf(k.source));
      if (k.target && (k.kind === "contract" || k.kind === "rename") && nameOf(k.source) !== nameOf(k.target)) {
        intoRow.set(k.target, new Set([...(intoRow.get(k.target) ?? []), nameOf(k.source)]));
      }
    }
  }
  const added: string[] = [];
  for (const row of node.rows ?? []) {
    if (row.kind !== "dim") continue;
    const mark = ENTRY_MARKS[row.change ?? "unknown"];
    if (!mark) continue;
    if (row.change === "introduce") {
      added.push(`+${row.name}`);
      continue;
    }
    const from = [...(intoRow.get(row.id) ?? [])];
    parts.push(from.length > 0 ? `${mark} ${row.name} ${FROM_MARK} ${from.join(", ")}` : `${mark} ${row.name}`);
  }
  const names = new Set((node.rows ?? []).map((r) => r.name));
  const removed = [...inputs].filter((n) => !names.has(n) && ![...intoRow.values()].some((s) => s.has(n))).map((n) => `${EXIT_MARK}${n}`);
  return [...parts, added.join(" "), removed.join(" ")].filter((x) => x.length > 0).join("  ");
}

/** Is this view a plan (a config read by an adapter)? The payload says so in `plan`. */
export function isPlan(payload: ViewPayload): boolean {
  return payload.plan !== null && payload.plan !== undefined;
}

/**
 * Were files read for this view? For a plan: the adapter read file metadata (`plan.inspect`). For any other view:
 * inspect mode and at least one node with a bound file (its `file` section).
 */
export function filesRead(payload: ViewPayload): boolean {
  if (payload.plan) return payload.plan.inspect === true;
  return payload.mode === "inspect" && (payload.nodes ?? []).some((n) => (n.sections ?? []).some((s) => s.id === "file"));
}

/** The word of the mode chip in the header and the export: `concept`, `plan` or `inspect`. */
export function modeWord(payload: ViewPayload): "concept" | "plan" | "inspect" {
  if (isPlan(payload)) return "plan";
  return payload.mode === "inspect" ? "inspect" : "concept";
}

/**
 * The status a node or group shows on the canvas. The static rule: a mark only for `warn` and `fail`. `ok` and `unknown`
 * show only when files were read: a tick where nothing was read would say "checked" (critic C2).
 */
export function canvasStatus(payload: ViewPayload, status: Status | string | null | undefined): Status | null {
  if (status === "warn" || status === "fail") return status;
  if ((status === "ok" || status === "unknown") && filesRead(payload)) return status;
  return null;
}

/** True when the node is the marked member of a `one_of` group: it carries the disc. */
export function hasDisc(payload: ViewPayload, node: NodeView): boolean {
  return (payload.groups ?? []).some((g) => g.kind === "one_of" && g.default === node.id);
}
