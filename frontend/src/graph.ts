import type { EdgeLine, EdgeView, GroupView, NodeView, Tone, ViewPayload } from "./payload";

/** An edge after hidden ends moved to the nearest visible collapsed ancestor. */
export interface VisibleEdge {
  /** Original key when the edge is unchanged. A stable synthetic key when edges merged. */
  key: string;
  /** Keys of every original edge this one stands for. */
  keys: string[];
  source: string;
  target: string;
  kind: "data" | "control" | "reference";
  /** Plain text label of a scheduler condition. */
  dependency: string | null;
  line: EdgeLine;
  tone: Tone | null;
  label: string | null;
  port: string | null;
  dims: string[];
  rerouted: boolean;
}

export interface TreeItem {
  id: string;
  type: "node" | "group" | "collapsed";
  children: TreeItem[];
}

export interface VisibleGraph {
  /** Visible leaf nodes, in payload order. */
  nodes: NodeView[];
  /** Visible groups that are open. */
  expanded: GroupView[];
  /** Visible groups that are collapsed. Each is drawn as one node. */
  collapsed: GroupView[];
  edges: VisibleEdge[];
  /** Id of any node or group -> id of the visible item that stands for it. `null` when inside nothing visible is impossible. */
  represent: Map<string, string>;
  /** Visible item id -> id of its visible open parent group, or `null` at the top. */
  parentOf: Map<string, string | null>;
  /** Top level of the hierarchy. Open groups hold their visible members. */
  tree: TreeItem[];
  /** Folded `one_of` groups: the one member shown and the number of members. */
  folds?: Map<string, { shown: string; of: number }>;
}

/** Options of `visibleGraph`. */
export interface VisibleOptions {
  /** Open `one_of` groups that show only their chosen member, else their first (canvas part C). */
  folded?: Iterable<string>;
  /**
   * One wire per group, as the static figure (canvas part C, item 10): when every member of an open `one_of` takes the
   * same input, its edges become one edge to the group frame with one port label.
   */
  groupInputs?: boolean;
}

/** Edges of one source into every visible member of an open `one_of`, with one label, become one edge to the frame. */
function groupInputs(edges: VisibleEdge[], expanded: GroupView[], nodes: NodeView[], folds: ReadonlyMap<string, unknown>): VisibleEdge[] {
  const visible = new Set(nodes.map((n) => n.id));
  let out = edges;
  for (const g of expanded) {
    if (g.kind !== "one_of" || folds.has(g.id)) continue;
    const members = (g.members ?? []).filter((m) => visible.has(m));
    if (members.length < 2 || members.length !== (g.members ?? []).length) continue;
    const bySource = new Map<string, VisibleEdge[]>();
    for (const e of out) {
      if (e.kind !== "data" || !members.includes(e.target) || members.includes(e.source)) continue;
      const k = `${e.source}\u0000${e.label ?? e.port ?? ""}`;
      bySource.set(k, [...(bySource.get(k) ?? []), e]);
    }
    for (const list of bySource.values()) {
      const targets = new Set(list.map((e) => e.target));
      if (targets.size !== members.length || list.length !== members.length) continue;
      const first = list[0];
      const merged: VisibleEdge = {
        ...first,
        key: `group:${first.source}->${g.id}${first.label ?? first.port ? `:${first.label ?? first.port}` : ""}`,
        keys: list.flatMap((e) => e.keys),
        target: g.id,
        dims: [...new Set(list.flatMap((e) => e.dims))],
        tone: list.every((e) => e.tone === first.tone) ? first.tone : null,
        line: list.every((e) => e.line === first.line) ? first.line : "solid",
        rerouted: true,
      };
      const drop = new Set(list);
      out = [...out.filter((e) => !drop.has(e)), merged];
    }
  }
  return out;
}

/** The member a folded `one_of` group shows: its default when the spec names one, else its first member. */
export function shownMember(g: GroupView): string | null {
  const members = g.members ?? [];
  if (g.default && members.includes(g.default)) return g.default;
  return members[0] ?? null;
}

/**
 * The `one_of` groups that fold at open: every `one_of` of a flow of more than 30 nodes, unless the opener fixed the
 * collapsed set. Pure.
 */
export function initialFolds(payload: ViewPayload, explicitCollapsed: boolean): string[] {
  if (explicitCollapsed || (payload.nodes ?? []).length <= 30) return [];
  return (payload.groups ?? []).filter((g) => g.kind === "one_of" && (g.members ?? []).length > 1).map((g) => g.id);
}

/** Collapsed set at open: `state.collapsed`, else every group with `collapsed: true`. Unknown ids are dropped. */
export function initialCollapsed(payload: ViewPayload, state?: { collapsed?: string[] | null } | null): string[] {
  const groups = payload.groups ?? [];
  const known = new Set(groups.map((g) => g.id));
  const fromState = state?.collapsed ?? payload.state?.collapsed;
  const ids = fromState ?? groups.filter((g) => g.collapsed).map((g) => g.id);
  return ids.filter((id) => known.has(id));
}

/** Map of every node and group id to the id of its direct parent group. */
export function parentMap(payload: ViewPayload): Map<string, string | null> {
  const parent = new Map<string, string | null>();
  for (const n of payload.nodes ?? []) parent.set(n.id, n.parent ?? null);
  for (const g of payload.groups ?? []) parent.set(g.id, g.parent ?? null);
  // Members are authoritative.
  for (const g of payload.groups ?? []) {
    for (const m of g.members ?? []) parent.set(m, g.id);
  }
  // Guard against cycles and dangling parents.
  const ids = new Set(parent.keys());
  for (const [id, p] of parent) {
    if (p !== null && !ids.has(p)) parent.set(id, null);
    let cur: string | null = p;
    let steps = 0;
    while (cur !== null && steps++ < 1000) {
      if (cur === id) {
        parent.set(id, null);
        break;
      }
      cur = parent.get(cur) ?? null;
    }
  }
  return parent;
}

/** Ids of the groups around an item, innermost first. */
export function ancestorsOf(id: string, parent: Map<string, string | null>): string[] {
  const out: string[] = [];
  let cur = parent.get(id) ?? null;
  while (cur !== null && out.length < 1000) {
    out.push(cur);
    cur = parent.get(cur) ?? null;
  }
  return out;
}

/**
 * Pure function. From the payload and the set of collapsed groups it returns what the canvas draws.
 * - Members of a collapsed group are hidden.
 * - An edge end that is hidden moves to the outermost collapsed ancestor.
 * - Edges inside one collapsed group disappear.
 * - Edges that become equal are merged.
 */
export function visibleGraph(payload: ViewPayload, collapsedIds: Iterable<string>, opts: VisibleOptions = {}): VisibleGraph {
  // A group with no members is listed elsewhere (legend, search) and not drawn.
  const groups = (payload.groups ?? []).filter((g) => (g.members ?? []).length > 0);
  const groupById = new Map(groups.map((g) => [g.id, g]));
  const collapsedSet = new Set([...collapsedIds].filter((id) => groupById.has(id)));
  const parent = parentMap(payload);
  // A folded one_of shows one member. The others stand behind its frame: their edges end at the frame.
  const folds = new Map<string, { shown: string; of: number }>();
  const foldedBy = new Map<string, string>();
  for (const id of opts.folded ?? []) {
    const g = groupById.get(id);
    const shown = g && g.kind === "one_of" && !collapsedSet.has(id) ? shownMember(g) : null;
    if (!g || !shown || (g.members ?? []).length < 2) continue;
    folds.set(id, { shown, of: (g.members ?? []).length });
    for (const m of g.members ?? []) if (m !== shown) foldedBy.set(m, id);
  }

  /** Outermost collapsed ancestor of an id (not the id itself), or null. A folded member stands behind its group. */
  const hiddenBy = (id: string): string | null => {
    let found: string | null = null;
    for (const a of ancestorsOf(id, parent)) if (collapsedSet.has(a)) found = a;
    if (found) return found;
    for (const a of [id, ...ancestorsOf(id, parent)]) if (foldedBy.has(a)) return foldedBy.get(a)!;
    return null;
  };

  const represent = new Map<string, string>();
  const nodes: NodeView[] = [];
  const expanded: GroupView[] = [];
  const collapsed: GroupView[] = [];

  for (const n of payload.nodes ?? []) {
    const by = hiddenBy(n.id);
    if (by === null) {
      nodes.push(n);
      represent.set(n.id, n.id);
    } else {
      represent.set(n.id, by);
    }
  }
  for (const g of groups) {
    const by = hiddenBy(g.id);
    if (by !== null) {
      represent.set(g.id, by);
    } else if (collapsedSet.has(g.id)) {
      collapsed.push(g);
      represent.set(g.id, g.id);
    } else {
      expanded.push(g);
      represent.set(g.id, g.id);
    }
  }

  const parentOf = new Map<string, string | null>();
  for (const n of nodes) parentOf.set(n.id, parent.get(n.id) ?? null);
  for (const g of [...expanded, ...collapsed]) parentOf.set(g.id, parent.get(g.id) ?? null);

  // Edges
  const plain: VisibleEdge[] = [];
  const merged = new Map<string, VisibleEdge>();
  const plainTuples = new Set<string>();
  const tuple = (e: { source: string; target: string; kind: string; dependency: string | null; line: string; tone: string | null }) =>
    `${e.source}\u0000${e.target}\u0000${e.kind}\u0000${e.dependency ?? ""}\u0000${e.line}\u0000${e.tone ?? ""}`;

  const toVisible = (e: EdgeView, source: string, target: string, rerouted: boolean): VisibleEdge => ({
    key: e.key,
    keys: [e.key],
    source,
    target,
    kind: e.kind ?? "data",
    dependency: e.dependency ?? null,
    line: e.line ?? "solid",
    tone: e.tone ?? null,
    label: e.label ?? null,
    port: e.port ?? null,
    dims: [...(e.dims ?? [])],
    rerouted,
  });

  for (const e of payload.edges ?? []) {
    const s = represent.get(e.source);
    const t = represent.get(e.target);
    if (s === undefined || t === undefined) continue; // dangling edge
    if (s === t) continue;
    if (s === e.source && t === e.target) {
      const v = toVisible(e, s, t, false);
      plain.push(v);
      plainTuples.add(tuple(v));
    }
  }
  // A folded member's edge that the shown member also has (same other end) is not drawn again at the frame.
  const pairs = new Set(plain.map((v) => `${v.source}\u0000${v.target}`));
  for (const e of payload.edges ?? []) {
    const s = represent.get(e.source);
    const t = represent.get(e.target);
    if (s === undefined || t === undefined || s === t) continue;
    if (s === e.source && t === e.target) continue;
    if (folds.has(t) && pairs.has(`${s}\u0000${folds.get(t)!.shown}`)) continue;
    if (folds.has(s) && pairs.has(`${folds.get(s)!.shown}\u0000${t}`)) continue;
    const v = toVisible(e, s, t, true);
    const k = tuple(v);
    if (plainTuples.has(k)) continue;
    const prev = merged.get(k);
    if (!prev) {
      merged.set(k, v);
    } else {
      prev.keys.push(e.key);
      for (const d of v.dims) if (!prev.dims.includes(d)) prev.dims.push(d);
      if (prev.label !== v.label) prev.label = null;
    }
  }
  const mergedList = [...merged.values()].map((v) =>
    v.keys.length > 1 ? { ...v, key: `merged:${v.source}->${v.target}:${v.kind}${v.dependency ? ":" + v.dependency : ""}` } : v,
  );
  const edges = opts.groupInputs ? groupInputs([...plain, ...mergedList], expanded, nodes, folds) : [...plain, ...mergedList];

  // Hierarchy of visible items
  const treeById = new Map<string, TreeItem>();
  for (const n of nodes) treeById.set(n.id, { id: n.id, type: "node", children: [] });
  for (const g of expanded) treeById.set(g.id, { id: g.id, type: "group", children: [] });
  for (const g of collapsed) treeById.set(g.id, { id: g.id, type: "collapsed", children: [] });
  const tree: TreeItem[] = [];
  const order = [
    ...groups.filter((g) => treeById.has(g.id)).map((g) => g.id),
    ...nodes.map((n) => n.id),
  ];
  // Keep the member order of the payload inside each group when it is known.
  const placed = new Set<string>();
  const place = (id: string) => {
    if (placed.has(id)) return;
    placed.add(id);
    const item = treeById.get(id);
    if (!item) return;
    const p = parentOf.get(id) ?? null;
    if (p !== null && treeById.has(p)) {
      treeById.get(p)!.children.push(item);
    } else {
      tree.push(item);
    }
  };
  // Top-down so that parents are known before children are attached.
  const depthOf = (id: string) => ancestorsOf(id, parent).length;
  for (const id of order.sort((a, b) => depthOf(a) - depthOf(b))) place(id);
  // Order children by group member order.
  for (const g of expanded) {
    const item = treeById.get(g.id)!;
    const rank = new Map((g.members ?? []).map((m, i) => [m, i]));
    item.children.sort((a, b) => (rank.get(a.id) ?? 1e9) - (rank.get(b.id) ?? 1e9));
  }

  // Top level: flow order (rank, then payload order). Inside an open group: `members` order.
  const flowKey = new Map<string, number>();
  (payload.nodes ?? []).forEach((n, i) => {
    const k = (n.rank ?? 0) * 100000 + i;
    for (const id of [n.id, ...ancestorsOf(n.id, parent)]) {
      const prev = flowKey.get(id);
      if (prev === undefined || k < prev) flowKey.set(id, k);
    }
  });
  tree.sort((a, b) => (flowKey.get(a.id) ?? 1e12) - (flowKey.get(b.id) ?? 1e12));

  const out: VisibleGraph = { nodes, expanded, collapsed, edges, represent, parentOf, tree };
  if (folds.size > 0) out.folds = folds;
  return out;
}

/** Flatten the tree parents first. React Flow needs a parent before its children. */
export function flattenTree(tree: TreeItem[]): TreeItem[] {
  const out: TreeItem[] = [];
  const walk = (items: TreeItem[]) => {
    for (const it of items) {
      out.push(it);
      walk(it.children);
    }
  };
  walk(tree);
  return out;
}

/** Toggle one id in a collapsed list. */
export function toggleCollapsed(collapsed: readonly string[], id: string): string[] {
  return collapsed.includes(id) ? collapsed.filter((c) => c !== id) : [...collapsed, id];
}

/** Ids of every group (at any depth) inside a group. */
export function descendantGroups(payload: ViewPayload, id: string): string[] {
  const parent = parentMap(payload);
  return (payload.groups ?? []).filter((g) => ancestorsOf(g.id, parent).includes(id)).map((g) => g.id);
}

/**
 * Nodes a hidden list hides: each listed node and every node downstream of it, along every edge.
 * Graph reachability only. It reads no lineage.
 */
export function hiddenClosure(payload: ViewPayload, hidden: readonly string[]): Set<string> {
  const out = new Set<string>();
  if (hidden.length === 0) return out;
  const next = new Map<string, string[]>();
  for (const e of payload.edges ?? []) next.set(e.source, [...(next.get(e.source) ?? []), e.target]);
  const queue = hidden.filter((id) => (payload.nodes ?? []).some((n) => n.id === id));
  while (queue.length > 0) {
    const id = queue.pop()!;
    if (out.has(id)) continue;
    out.add(id);
    for (const t of next.get(id) ?? []) if (!out.has(t)) queue.push(t);
  }
  return out;
}

/** The payload without hidden nodes and the edges that touch them. Groups keep their other members. */
export function withoutHidden(payload: ViewPayload, hidden: ReadonlySet<string>): ViewPayload {
  if (hidden.size === 0) return payload;
  return {
    ...payload,
    nodes: (payload.nodes ?? []).filter((n) => !hidden.has(n.id)),
    edges: (payload.edges ?? []).filter((e) => !hidden.has(e.source) && !hidden.has(e.target)),
    groups: (payload.groups ?? []).map((g) => ({ ...g, members: (g.members ?? []).filter((m) => !hidden.has(m)) })),
  };
}
