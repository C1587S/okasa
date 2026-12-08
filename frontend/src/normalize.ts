import type { EdgeView, GroupView, NodeView, ViewPayload } from "./payload";

/**
 * Defence at the edge. A payload is untrusted input, even when Python validates it.
 * This keeps the viewer alive when a reference is broken: it drops what points to nothing.
 * It does not translate old shapes. The version guard accepts only payload 0.3.
 */

const isObj = (v: unknown): v is Record<string, unknown> => v !== null && typeof v === "object" && !Array.isArray(v);
const arr = <T>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : []);

/** Return a payload with array defaults and valid references. The input is not changed. */
export function normalizePayload(raw: unknown): ViewPayload {
  const src = (isObj(raw) ? raw : {}) as Record<string, unknown>;
  const seen = new Set<string>();
  const nodes: NodeView[] = [];
  for (const n of arr<NodeView>(src.nodes)) {
    if (!isObj(n) || typeof n.id !== "string" || seen.has(n.id)) continue;
    seen.add(n.id);
    nodes.push({ ...n, label: typeof n.label === "string" ? n.label : n.id });
  }
  const rawGroups = arr<GroupView>(src.groups).filter((g) => isObj(g) && typeof g.id === "string" && !seen.has(g.id));
  const groupIds = new Set(rawGroups.map((g) => g.id));
  const all = new Set<string>([...seen, ...groupIds]);
  const groups: GroupView[] = [];
  const doneG = new Set<string>();
  for (const g of rawGroups) {
    if (doneG.has(g.id)) continue;
    doneG.add(g.id);
    groups.push({
      ...g,
      label: typeof g.label === "string" ? g.label : g.id,
      kind: typeof g.kind === "string" ? g.kind : "frame",
      members: arr<string>(g.members).filter((m) => typeof m === "string" && m !== g.id && all.has(m)),
      parent: g.parent && groupIds.has(g.parent) && g.parent !== g.id ? g.parent : null,
    });
  }
  const edges: EdgeView[] = [];
  const keys = new Set<string>();
  for (const e of arr<EdgeView>(src.edges)) {
    if (!isObj(e) || typeof e.key !== "string" || keys.has(e.key)) continue;
    if (!all.has(e.source) || !all.has(e.target)) continue;
    keys.add(e.key);
    edges.push(e);
  }
  return {
    ...(src as unknown as ViewPayload),
    id: typeof src.id === "string" ? src.id : "figure",
    title: typeof src.title === "string" ? src.title : "Figure",
    nodes,
    groups,
    edges,
    badges: arr(src.badges),
    figure: isObj(src.figure) ? (src.figure as unknown as ViewPayload["figure"]) : null,
    figure_layout: typeof src.figure_layout === "string" ? src.figure_layout : null,
    dims: arr(src.dims),
    checks: arr(src.checks),
    node_types: arr(src.node_types),
    sections: arr(src.sections),
    assets: isObj(src.assets) ? (src.assets as Record<string, string>) : {},
    themes: isObj(src.themes) ? (src.themes as ViewPayload["themes"]) : {},
    levels: arr(src.levels),
    diff: isObj(src.diff) ? (src.diff as unknown as ViewPayload["diff"]) : null,
    options: (isObj(src.options) ? src.options : {}) as ViewPayload["options"],
    state: (isObj(src.state) ? src.state : {}) as ViewPayload["state"],
  };
}
