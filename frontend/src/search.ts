import { ancestorsOf, parentMap } from "./graph";
import type { ViewPayload } from "./payload";

export interface Hit {
  type: "node" | "group" | "dim";
  /** Node id, group id or dimension name. */
  id: string;
  label: string;
  /** Why it matched. */
  detail: string;
}

const norm = (s: string | null | undefined) => (s ?? "").toLowerCase();

/**
 * Case-insensitive substring search over node labels, ids and short names,
 * group labels and ids, dimension names and node type names. Pure.
 */
export function searchPayload(payload: ViewPayload, query: string, limit = 40): Hit[] {
  const q = norm(query).trim();
  if (q === "") return [];
  const types = new Map((payload.node_types ?? []).map((t) => [t.name, t]));
  const scored: { hit: Hit; score: number; order: number }[] = [];
  let order = 0;
  const add = (hit: Hit, score: number) => scored.push({ hit, score, order: order++ });

  for (const n of payload.nodes ?? []) {
    const label = norm(n.label);
    let score = -1;
    let detail = "";
    if (label.startsWith(q)) {
      score = 0;
    } else if (label.includes(q)) {
      score = 1;
    } else if (norm(n.id).includes(q)) {
      score = 2;
      detail = `id ${n.id}`;
    } else if (norm(n.short).includes(q)) {
      score = 2;
      detail = `short name ${n.short}`;
    } else {
      const t = n.type ? types.get(n.type) : undefined;
      if (n.type && (norm(n.type).includes(q) || norm(t?.label).includes(q))) {
        score = 3;
        detail = `type ${t?.label ?? n.type}`;
      } else {
        const d = [...(n.dims ?? []), ...(n.input_dims ?? [])].find((x) => norm(x.name).includes(q));
        if (d) {
          score = 4;
          detail = `dimension ${d.name}`;
        }
      }
    }
    if (score >= 0) add({ type: "node", id: n.id, label: n.label, detail }, score);
  }
  for (const g of payload.groups ?? []) {
    if (norm(g.label).includes(q)) add({ type: "group", id: g.id, label: g.label, detail: g.kind.replace(/_/g, " ") }, 1);
    else if (norm(g.id).includes(q)) add({ type: "group", id: g.id, label: g.label, detail: `id ${g.id}` }, 2);
  }
  const dimSeen = new Set<string>();
  const dims = [...(payload.dims ?? []), ...(payload.nodes ?? []).flatMap((n) => [...(n.dims ?? []), ...(n.input_dims ?? [])])];
  for (const d of dims) {
    if (dimSeen.has(d.name) || !norm(d.name).includes(q)) continue;
    dimSeen.add(d.name);
    add({ type: "dim", id: d.name, label: d.name, detail: `dimension, ${d.role ?? "other"}. Trace it` }, 3);
  }
  scored.sort((a, b) => a.score - b.score || a.order - b.order);
  return scored.slice(0, limit).map((s) => s.hit);
}

/** Collapsed set after revealing an id: the groups that hide it are expanded. */
export function revealCollapsed(payload: ViewPayload, collapsed: readonly string[], id: string): string[] {
  const parent = parentMap(payload);
  const hiding = new Set(ancestorsOf(id, parent));
  return collapsed.filter((c) => !hiding.has(c));
}
