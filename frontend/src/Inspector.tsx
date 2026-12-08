import type { ChangeView, CheckView, DimView, NodeView, Row, Section, ViewPayload } from "./payload";
import { ArtView, StatusMark, formatSize, kindTag, markedSize, sizeSource, sourceSentence, useViewer } from "./parts";
import { ConfigSection, EdgeFlowSection, RowsSection, TrackName, TracksSection, ViewEdits } from "./InspectorExtra";
import { CopyButton } from "./copybutton";
import { PreviewSection, RunSection } from "./runbadge";
import { roleColorVar, roleDashVar } from "./tokens";

export type Selection =
  | { type: "node"; id: string }
  | { type: "edge"; id: string }
  | { type: "group"; id: string }
  | null;

/** Find what an id names. Nodes first, then groups, then edge keys. A row id shows its node. */
export function resolveSelection(payload: ViewPayload, id: string | null | undefined): Selection {
  if (!id) return null;
  if ((payload.nodes ?? []).some((n) => n.id === id)) return { type: "node", id };
  if ((payload.groups ?? []).some((g) => g.id === id)) return { type: "group", id };
  if ((payload.edges ?? []).some((e) => e.key === id)) return { type: "edge", id };
  const owner = (payload.nodes ?? []).find((n) => (n.rows ?? []).some((r) => r.id === id));
  if (owner) return { type: "node", id: owner.id };
  return null;
}

/** Sections the inspector draws itself from 0.3 content. The payload's copies of them are left out. */
const NATIVE = new Set(["config", "flows"]);

/** Text of one change, for example `draw: reduce` or `hierid → gid_1: contract`. */
export function changeLine(c: ChangeView): string {
  const head = c.into ? `${c.dim} → ${c.into}` : c.dim;
  const from = c.source && c.source.length > 0 ? ` (from ${c.source.join(", ")})` : "";
  return `${head}: ${c.kind}${from}`;
}

function RowsTable({ rows }: { rows: Row[] }) {
  return (
    <dl className="dn-kv">
      {rows.map((r, i) => (
        <div key={i} className={`dn-kv-row dn-tone-${r.tone ?? "none"}${r.key ? "" : " dn-kv-full"}`}>
          {r.key ? <dt>{r.key}</dt> : null}
          <dd>
            <span className={r.mono ? "dn-mono" : undefined}>{r.value}</span>
            {r.copyable ? <CopyButton text={r.value} label={r.key ?? "value"} /> : null}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** Where a size comes from, in words. */
export const ORIGIN_WORDS: Record<string, string> = {
  declared: "declared in the spec",
  flow: "set for the flow",
  bound: "read from the file",
  propagated: "from the input",
  derived: "from the change",
  unknown: "unknown",
};

function DimsTable({ dims }: { dims: DimView[] }) {
  const { tokens, tracks, toggleTrack, payload } = useViewer();
  const sources = dims.map((d) => sizeSource(payload, d));
  const stated = [...new Set(sources.filter((x): x is string => !!x))];
  return (
    <>
    <table className="dn-table">
      <thead>
        <tr>
          <th scope="col">name</th>
          <th scope="col">size</th>
          <th scope="col">role</th>
          <th scope="col">chunks</th>
          <th scope="col">size from</th>
        </tr>
      </thead>
      <tbody>
        {dims.map((d, i) => (
          <tr key={d.name}>
            <th scope="row" className="dn-mono">
              <svg className="dn-chip-bar" width="4" height="14" viewBox="0 0 4 14" aria-hidden="true" focusable="false" style={{ ["--c" as string]: roleColorVar(tokens, d.role, d.shade ?? 0) }}>
                <line x1="2" y1="0" x2="2" y2="14" style={{ strokeDasharray: roleDashVar(tokens, d.role) }} />
              </svg>
              <button
                type="button"
                className={`dn-linkbtn dn-mono${tracks.includes(`dim:${d.name}`) ? " dn-chip-active" : ""}`}
                aria-pressed={tracks.includes(`dim:${d.name}`)}
                title={tracks.includes(`dim:${d.name}`) ? "Stop tracking" : "Track this dimension"}
                onClick={() => toggleTrack(`dim:${d.name}`)}
              >
                {d.name}
              </button>
            </th>
            <td className="dn-mono">{markedSize(d.size, sources[i])}</td>
            <td>{d.role ?? "other"}</td>
            <td className="dn-mono">{d.chunks === null || d.chunks === undefined ? "none" : formatSize(d.chunks)}</td>
            <td>{sources[i] ? `stated in ${sources[i]}` : (ORIGIN_WORDS[d.origin ?? "unknown"] ?? d.origin)}</td>
          </tr>
        ))}
      </tbody>
    </table>
    {stated.map((src) => (
      <p key={src} className="dn-muted dn-small dn-source-note">
        {sourceSentence(src)}
      </p>
    ))}
    </>
  );
}

function CheckBody({ c }: { c: CheckView }) {
  return (
    <span className="dn-check-body">
      <span>{c.label}</span>
      {c.detail ? <span className="dn-muted">{c.detail}</span> : null}
      {c.key ? (
        <span className="dn-muted">
          {"key "}
          <TrackName id={`config:${c.key}`} className="dn-mono">
            {c.key}
          </TrackName>
        </span>
      ) : null}
    </span>
  );
}

const CHECK_ORDER: Record<string, number> = { fail: 0, warn: 1, unknown: 2 };

/**
 * Checks: failures, warnings and open checks first, each with its mark. Checks that pass follow under the plain heading
 * `Config checks that pass`, without a glyph: a tick would say "verified" where nothing was read (critic C2).
 */
export function ChecksList({ checks }: { checks: CheckView[] }) {
  const flagged = checks.filter((c) => c.status !== "ok").sort((a, b) => (CHECK_ORDER[a.status ?? "unknown"] ?? 2) - (CHECK_ORDER[b.status ?? "unknown"] ?? 2));
  const passed = checks.filter((c) => c.status === "ok");
  return (
    <>
      {flagged.length > 0 ? (
        <ul className="dn-checks">
          {flagged.map((c, i) => (
            <li key={i}>
              <StatusMark status={c.status ?? "unknown"} label={false} />
              <CheckBody c={c} />
            </li>
          ))}
        </ul>
      ) : null}
      {passed.length > 0 ? (
        <>
          <h4 className="dn-sub dn-pass-head">Config checks that pass</h4>
          <ul className="dn-plain dn-checks-pass">
            {passed.map((c, i) => (
              <li key={i}>
                <CheckBody c={c} />
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </>
  );
}

/** Render one section by its kind. */
export function SectionView({ section, idPrefix = "" }: { section: Section; idPrefix?: string }) {
  const kind = section.kind ?? "rows";
  let body: React.ReactNode = null;
  switch (kind) {
    case "rows":
      body = <RowsTable rows={section.rows ?? []} />;
      break;
    case "dims":
      body = (section.dims ?? []).length > 0 ? <DimsTable dims={section.dims ?? []} /> : <p className="dn-muted">No dimensions.</p>;
      break;
    case "changes":
      body = (
        <>
          {section.art ? <ArtView art={section.art} className="dn-strip" /> : null}
          <ul className="dn-changes">
            {(section.changes ?? []).map((c, i) => (
              <li key={i} className="dn-mono">
                {changeLine(c)}
              </li>
            ))}
          </ul>
        </>
      );
      break;
    case "checks":
      body = <ChecksList checks={section.checks ?? []} />;
      break;
    case "text":
      body = (
        <>
          {(section.text ?? "")
            .split(/\n{2,}/)
            .filter((p) => p.trim().length > 0)
            .map((p, i) => (
              <p key={i}>{p}</p>
            ))}
        </>
      );
      break;
    case "code":
      body = (
        <pre className="dn-code-pre">
          <code>{section.text ?? ""}</code>
        </pre>
      );
      break;
    case "art":
      body = (
        <figure className="dn-figure">
          <ArtView art={section.art} className="dn-strip" />
          {section.text ? <figcaption>{section.text}</figcaption> : null}
        </figure>
      );
      break;
  }
  return (
    <section className="dn-section" aria-labelledby={`dn-sec-${idPrefix}${section.id}`}>
      {kind === "code" ? (
        <div className="dn-code-title">
          <h3 id={`dn-sec-${idPrefix}${section.id}`}>{section.title}</h3>
          <CopyButton text={section.text ?? ""} label={section.title} />
        </div>
      ) : (
        <h3 id={`dn-sec-${idPrefix}${section.id}`}>{section.title}</h3>
      )}
      {body}
    </section>
  );
}

/** What an operation needs, as its `needs` lines: typeset when the payload carries the art. */
function NeedsSection({ node }: { node: NodeView }) {
  const needs = node.needs ?? [];
  if (needs.length === 0) return null;
  return (
    <section className="dn-section" aria-labelledby={`dn-sec-needs-${node.id}`}>
      <h3 id={`dn-sec-needs-${node.id}`}>Needs</h3>
      <ul className="dn-plain">
        {needs.map((l, i) => (
          <li key={i}>{l.art ? <ArtView art={l.art} className="dn-step-art" /> : <span className="dn-mono">{l.text}</span>}</li>
        ))}
      </ul>
    </section>
  );
}

/**
 * The provenance of the document, collapsed: the repository and the commit, then a count of the paths that opens on a
 * click to the paths and the other rows (critic C7).
 */
function ProvenanceSection({ section }: { section: Section }) {
  const rows = section.rows ?? [];
  const head = rows.filter((r) => r.key === "repository" || r.key === "commit");
  const rest = rows.filter((r) => !head.includes(r));
  const paths = rest.filter((r) => r.key === "path").length;
  const more = paths > 0 ? `${paths} ${paths === 1 ? "path" : "paths"}` : "more";
  return (
    <section className="dn-section dn-provenance" aria-labelledby="dn-sec-provenance">
      <h3 id="dn-sec-provenance">{section.title}</h3>
      {head.length > 0 ? <RowsTable rows={head} /> : null}
      {rest.length > 0 ? (
        <details className="dn-prov-more">
          <summary>{rest.length > paths ? `${more} and notes` : more}</summary>
          <RowsTable rows={rest} />
        </details>
      ) : null}
    </section>
  );
}

function checksSummary(checks: CheckView[]) {
  const c = { ok: 0, warn: 0, fail: 0, unknown: 0 };
  for (const x of checks) c[(x.status ?? "unknown") as keyof typeof c]++;
  return c;
}

/**
 * `mergedKeys` lists the edges that one drawn edge stands for (after a group collapsed).
 * With more than one key the panel shows one block per edge, with its label as a sub-heading.
 */
/** The overview gets a row `type` with the label of the node type, rendered from `node.type` and `node_types`. */
export function withTypeRow(sections: Section[], type: string | null | undefined, types: ViewPayload["node_types"]): Section[] {
  const label = type ? (types ?? []).find((t) => t.name === type)?.label : undefined;
  if (!label) return sections;
  return sections.map((s) => {
    if (s.id !== "overview" || (s.kind ?? "rows") !== "rows" || (s.rows ?? []).some((r) => r.key === "type")) return s;
    const rows = [...(s.rows ?? [])];
    const at = rows.findIndex((r) => r.key === "kind");
    rows.splice(at >= 0 ? at + 1 : 0, 0, { key: "type", value: label });
    return { ...s, rows };
  });
}

export function Inspector({ payload, selection, mergedKeys }: { payload: ViewPayload; selection: Selection; mergedKeys?: string[] }) {
  let title: string;
  let subtitle: React.ReactNode = null;
  let id: string | null = null;
  let sections: Section[];
  let extra: React.ReactNode = null;
  let after: React.ReactNode = null;

  let kindLine: string | null = null;
  if (selection?.type === "node") {
    const n = (payload.nodes ?? []).find((x) => x.id === selection.id)!;
    // A scientist's order (critic C7): the label, kind and id in muted text, caveats, what it needs, rows with their
    // change marks, config records, checks, notes. Then the other sections, then where it is implemented.
    title = n.label;
    id = n.id;
    kindLine = n.kind === "op" ? "operation" : n.kind;
    // Rows replace the dimension table: they carry the change marks of 0.3.
    const own = withTypeRow(n.sections ?? [], n.type, payload.node_types).filter((s) => !NATIVE.has(s.id) && !((n.rows ?? []).length > 0 && s.id === "dims"));
    const pick = (sid: string) => own.filter((s) => s.id === sid);
    const LATE = new Set(["checks", "notes", "code", "provenance"]);
    sections = [];
    extra = (
      <>
        {(n.caveats ?? []).length > 0 ? (
          <section className="dn-section" aria-labelledby={`dn-sec-caveats-${n.id}`}>
            <h3 id={`dn-sec-caveats-${n.id}`}>Caveats</h3>
            <ul className="dn-plain">
              {(n.caveats ?? []).map((c, i) => (
                <li key={i}>{c}</li>
              ))}
            </ul>
          </section>
        ) : null}
        <NeedsSection node={n} />
        <RowsSection node={n} />
        <ConfigSection refs={n.config ?? []} owner={n.id} />
        {[...pick("checks"), ...pick("notes")].map((s) => (
          <SectionView key={s.id} section={s} />
        ))}
        {own.filter((s) => !LATE.has(s.id)).map((s) => (
          <SectionView key={s.id} section={s} />
        ))}
        <TracksSection nodeId={n.id} />
        <RunSection node={n} />
        <PreviewSection node={n} />
        {[...pick("code"), ...pick("provenance")].map((s) => (
          <SectionView key={s.id} section={s} />
        ))}
      </>
    );
    after = <ViewEdits id={n.id} kind="node" />;
  } else if (selection?.type === "group") {
    const g = (payload.groups ?? []).find((x) => x.id === selection.id)!;
    title = g.label;
    id = g.id;
    subtitle = <span className="dn-kind-tag">{kindTag(g.kind)}</span>;
    sections = g.sections ?? [];
    after = <ViewEdits id={g.id} kind="group" />;
  } else if (selection?.type === "edge") {
    const e = (payload.edges ?? []).find((x) => x.key === selection.id)!;
    title = e.label ?? `${e.source} → ${e.target}`;
    id = e.key;
    subtitle = <span className="dn-kind-tag">{`${e.line ?? "solid"} ${e.kind ?? "data"} edge${e.dependency ? ` · ${e.dependency}` : ""}`}</span>;
    const own = (e.sections ?? []).filter((s) => !NATIVE.has(s.id));
    const at = own.findIndex((s) => s.id === "overview") + 1;
    sections = own.slice(at);
    extra = (
      <>
        {own.slice(0, at).map((s) => (
          <SectionView key={s.id} section={s} />
        ))}
        <EdgeFlowSection payload={payload} edge={e} />
      </>
    );
    after = <ViewEdits id={e.key} kind="edge" />;
    const keys = mergedKeys && mergedKeys.length > 1 ? mergedKeys : null;
    if (keys) {
      const list = keys.map((k) => (payload.edges ?? []).find((x) => x.key === k)).filter((x): x is NonNullable<typeof x> => !!x);
      title = `${e.source} → ${e.target}`;
      subtitle = <span className="dn-kind-tag">{`${list.length} edges merged into one`}</span>;
      id = null;
      sections = [];
      extra = (
        <>
          {list.map((le, i) => (
            <div key={le.key} className="dn-merged">
              <h3 className="dn-sub">{le.label ?? `${le.source} → ${le.target}`}</h3>
              <p className="dn-insp-id">
                <span className="dn-mono">{le.key}</span>
                <CopyButton text={le.key} label="edge key" />
              </p>
              {(le.sections ?? []).map((s2) => (
                <SectionView key={s2.id} section={s2} idPrefix={`m${i}-`} />
              ))}
            </div>
          ))}
        </>
      );
    }
  } else {
    title = payload.title;
    subtitle = payload.subtitle ? <span className="dn-muted">{payload.subtitle}</span> : null;
    // A scientist's order (critic C7): caveats, the description and the notes, checks, the other sections, and last the
    // provenance, collapsed to repository, commit and a count of paths. The checks print once, from `checks`.
    const all = payload.sections ?? [];
    const checks = payload.checks ?? [];
    const skip = new Set(["provenance", "notes", "description", ...(checks.length > 0 ? ["checks"] : [])]);
    sections = all.filter((s) => !skip.has(s.id));
    const sum = checksSummary(checks);
    const prov = all.find((s) => s.id === "provenance");
    after = prov ? <ProvenanceSection section={prov} /> : null;
    extra = (
      <>
        {(payload.caveats ?? []).length > 0 ? (
          <section className="dn-section" aria-labelledby="dn-sec-caveats">
            <h3 id="dn-sec-caveats">Caveats</h3>
            <ul className="dn-plain">
              {(payload.caveats ?? []).map((c, i) => (
                <li key={i}>{c}</li>
              ))}
            </ul>
          </section>
        ) : null}
        {all
          .filter((x) => x.id === "description" || x.id === "notes")
          .map((x) => (
            <SectionView key={x.id} section={x} />
          ))}
        {checks.length > 0 ? (
          <section className="dn-section" aria-labelledby="dn-sec-checks">
            <h3 id="dn-sec-checks">Checks</h3>
            <p className="dn-check-sum">
              {(["fail", "warn", "unknown"] as const)
                .filter((k) => sum[k] > 0)
                .map((k) => (
                  <span key={k} className="dn-check-count">
                    <StatusMark status={k} label={false} />
                    {`${sum[k]} ${k}`}
                  </span>
                ))}
              {sum.ok > 0 ? <span className="dn-check-count dn-muted">{`${sum.ok} pass`}</span> : null}
            </p>
            <ChecksList checks={checks} />
          </section>
        ) : null}
      </>
    );
  }

  return (
    <div className="dn-inspector-body" data-selection={selection?.type ?? "document"}>
      <header className="dn-insp-head">
        <h2>{title}</h2>
        {subtitle}
        {id ? (
          <p className="dn-insp-id">
            {kindLine ? <span className="dn-muted">{`${kindLine} \u00b7 `}</span> : null}
            <span className={`dn-mono${kindLine ? " dn-muted" : ""}`}>{id}</span>
            <CopyButton text={id} label="id" />
          </p>
        ) : null}
      </header>
      {extra}
      {sections.map((s) => (
        <SectionView key={s.id} section={s} />
      ))}
      {after}
    </div>
  );
}
