import { DimChip, kindTag, useViewer } from "./parts";
import { MARK_WORDS, rowMarks } from "./rowfacts";
import type { DimView, EdgeLine, NodeTypeView, ViewPayload } from "./payload";
import { Outline } from "./shapes";
import { roleColorVar, roleDashVar, roleInitial } from "./tokens";

export interface EdgeStyleEntry {
  kind: "data" | "control" | "reference";
  line: EdgeLine;
  tone: string | null;
  labels: string[];
}

export interface LegendData {
  /** Roles that occur, with their dimensions in order of first use. */
  roles: { role: string; dims: DimView[] }[];
  unknownSize: boolean;
  /** Edge styles that occur: one entry per kind, line and tone. */
  edges: EdgeStyleEntry[];
  groupKinds: { kind: string; count: number }[];
  nodeTypes: NodeTypeView[];
}

const KIND_ORDER = ["data", "control", "reference"];

/** What the legend shows. Built from payload data only. Pure. */
export function legendData(payload: ViewPayload): LegendData {
  const byName = new Map<string, DimView>();
  const all = [...(payload.dims ?? []), ...(payload.nodes ?? []).flatMap((n) => [...(n.dims ?? []), ...(n.input_dims ?? [])])];
  for (const g of payload.groups ?? []) all.push(...(g.summary?.dims ?? []));
  for (const d of all) if (!byName.has(d.name)) byName.set(d.name, d);
  const roles = new Map<string, DimView[]>();
  for (const d of byName.values()) {
    const r = d.role ?? "other";
    roles.set(r, [...(roles.get(r) ?? []), d]);
  }
  const styles = new Map<string, EdgeStyleEntry>();
  for (const e of payload.edges ?? []) {
    const kind = e.kind ?? "data";
    const line = e.line ?? "solid";
    const key = `${kind}|${line}|${e.tone ?? ""}`;
    const entry = styles.get(key) ?? { kind, line, tone: e.tone ?? null, labels: [] };
    const text = e.label ?? e.dependency ?? e.port;
    if (text && !entry.labels.includes(text)) entry.labels.push(text);
    styles.set(key, entry);
  }
  const kinds = new Map<string, number>();
  for (const g of payload.groups ?? []) kinds.set(g.kind, (kinds.get(g.kind) ?? 0) + 1);
  return {
    roles: [...roles].map(([role, dims]) => ({ role, dims })),
    unknownSize: [...byName.values()].some((d) => d.size === null || d.size === undefined),
    edges: [...styles.values()].sort((a, b) => KIND_ORDER.indexOf(a.kind) - KIND_ORDER.indexOf(b.kind)),
    groupKinds: [...kinds].map(([kind, count]) => ({ kind, count })),
    nodeTypes: payload.node_types ?? [],
  };
}

const LINE_DASH: Record<EdgeLine, string> = { solid: "none", dashed: "6 4", dotted: "1 4", double: "none" };
const KIND_WORD = { data: "data", control: "dependency", reference: "reference" } as const;

/** A sample of an edge style. It uses the same classes as the canvas, so it looks the same. */
function EdgeSample({ e }: { e: EdgeStyleEntry }) {
  return (
    <svg className={`dn-legend-line dn-edge dn-edge-${e.kind}${e.tone ? ` dn-etone-${e.tone}` : ""}`} width="48" height="16" viewBox="0 0 48 16" aria-hidden="true" focusable="false">
      {e.line === "double" ? <path d="M2 8 H36" className="dn-legend-casing" /> : null}
      <path d="M2 8 H36" className={`dn-legend-stroke${e.line === "double" ? " dn-legend-inner" : ""}`} strokeDasharray={LINE_DASH[e.line]} style={{ strokeWidth: e.kind === "data" ? 1.5 : 1.1 }} />
      {e.kind === "control" ? <path d="M46.5 8 L38 3.8 V12.2 Z" className="dn-legend-arrow dn-legend-arrow-open" /> : <path d="M46 8 L39 4.6 V11.4 Z" className="dn-legend-arrow" />}
    </svg>
  );
}

/** Change marks that the rows of this payload carry. */
function usedRowMarks(payload: ViewPayload): string[] {
  const seen = new Set<string>();
  for (const m of rowMarks(payload).values()) {
    if (m.entry) seen.add(m.entry);
    if (m.from) seen.add("\u2190");
    if (m.leaves) seen.add("\u2212");
  }
  return Object.keys(MARK_WORDS).filter((k) => seen.has(k));
}

export function Legend({ payload }: { payload: ViewPayload }) {
  const { tokens, marks, face } = useViewer();
  const data = legendData(payload);
  const usedMarks = (["m1", "m2", "m3", "m4"] as const).filter((m) => Object.values(marks).includes(m));
  const rowKey = face === "table" || face === "tui" ? usedRowMarks(payload) : [];
  return (
    <aside id="okasa-legend" className="okasa-legend" aria-label="Legend">
      <h2>Legend</h2>
      {data.roles.length > 0 ? (
        <section>
          <h3>Dimension roles</h3>
          <p className="dn-muted dn-small">Colour, dash pattern and initial name the role. Click a dimension to trace it.</p>
          <ul className="dn-legend-list">
            {data.roles.map(({ role, dims }) => (
              <li key={role}>
                <div className="dn-legend-role">
                  <svg width="30" height="10" viewBox="0 0 30 10" aria-hidden="true" focusable="false">
                    <line x1="0" y1="5" x2="30" y2="5" style={{ stroke: roleColorVar(tokens, role), strokeWidth: 3, strokeDasharray: roleDashVar(tokens, role) }} />
                  </svg>
                  <span className="dn-legend-initial">{roleInitial(tokens, role)}</span>
                  <span>{role}</span>
                </div>
                <div className="dn-chips">
                  {dims.map((d) => (
                    <DimChip key={d.name} dim={d} compact tabbable />
                  ))}
                </div>
              </li>
            ))}
          </ul>
          {data.unknownSize ? (
            <p className="dn-legend-unknown">
              <span className="dn-chip dn-chip-unknown dn-chip-static">
                <span className="dn-chip-name">name ?</span>
              </span>
              <span>A dashed chip means the size is unknown.</span>
            </p>
          ) : null}
        </section>
      ) : null}
      {rowKey.length > 0 ? (
        <section>
          <h3>Rows</h3>
          <ul className="dn-legend-list">
            {rowKey.map((k) => (
              <li key={k} className="dn-legend-row">
                <span className="dn-legend-mark dn-mono">{k}</span>
                <span>{MARK_WORDS[k]}</span>
              </li>
            ))}
          </ul>
          <p className="dn-muted dn-small">Rows under a rule are variables. Sizes are printed. ? is unknown.</p>
        </section>
      ) : null}
      {usedMarks.length > 0 ? (
        <section>
          <h3>Marks (view only)</h3>
          <p className="dn-muted dn-small">A reader put them here. They colour the node outline and carry the digit. They say nothing about the flow.</p>
          <ul className="dn-legend-list">
            {usedMarks.map((m) => (
              <li key={m} className="dn-legend-row">
                <span className={`dn-mark-sq dn-mark-${m}`}>{m.slice(1)}</span>
                <span>
                  {`mark ${m.slice(1)}`} <span className="dn-muted">{`(${Object.values(marks).filter((x) => x === m).length})`}</span>
                </span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {data.edges.length > 0 ? (
        <section>
          <h3>Edges</h3>
          <ul className="dn-legend-list">
            {data.edges.map((e) => (
              <li key={`${e.kind}${e.line}${e.tone}`} className="dn-legend-row">
                <EdgeSample e={e} />
                <span>
                  {KIND_WORD[e.kind]}, {e.line}
                  {e.tone ? `, ${e.tone}` : ""}
                  {e.labels.length > 0 ? <span className="dn-muted">{`: ${e.labels.slice(0, 4).join(", ")}`}</span> : null}
                </span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {data.groupKinds.length > 0 ? (
        <section>
          <h3>Groups</h3>
          <ul className="dn-legend-list">
            {data.groupKinds.map((g) => (
              <li key={g.kind} className="dn-legend-row">
                <svg width="30" height="16" viewBox="0 0 30 16" aria-hidden="true" focusable="false" className={`dn-legend-frame dn-group-${g.kind}`}>
                  <rect x="0.5" y="0.5" width="29" height="15" rx="3" />
                </svg>
                <span>
                  {kindTag(g.kind)} <span className="dn-muted">({g.count})</span>
                </span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {data.nodeTypes.length > 0 ? (
        <section>
          <h3>Node types</h3>
          <ul className="dn-legend-list">
            {data.nodeTypes.map((t) => (
              <li key={t.name} className="dn-legend-row">
                <span className="dn-legend-shape" aria-hidden="true">
                  <Outline shape={t.shape ?? "card"} w={34} h={22} />
                </span>
                <span>
                  {t.label} <span className="dn-muted">({t.shape ?? "card"})</span>
                  {t.description ? <span className="dn-muted dn-block-text">{t.description}</span> : null}
                </span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </aside>
  );
}
