/**
 * Inspector sections for the content of payload 0.3: the rows of a node with their change marks, the links of an edge
 * by kind, the tracks that pass a node, config records and the reader's edits of the view (mark, note, hide).
 * Every name that has a track opens it. Text from the payload is React text only.
 */
import { useEffect, useRef, useState } from "react";
import type { ConfigRefView, EdgeView, Mark, NodeView, RowView, ViewPayload } from "./payload";
import { markedSize, sizeSource, sourceSentence, useViewer } from "./parts";
import { FROM_MARK, MARK_WORDS, EXIT_MARK } from "./rowfacts";
import { roleInitial } from "./tokens";
import { trackTitle } from "./tracks";

/** A name that opens or closes its track when the payload has one, else plain text. */
export function TrackName({ id, children, className }: { id: string; children: React.ReactNode; className?: string }) {
  const { payload, tracks, toggleTrack } = useViewer();
  const known = (payload.tracks ?? []).some((t) => t.id === id);
  if (!known) return <span className={className}>{children}</span>;
  const open = tracks.includes(id);
  return (
    <button type="button" className={`dn-linkbtn ${className ?? ""}${open ? " dn-chip-active" : ""}`} aria-pressed={open} title={open ? `Stop tracking ${id}` : `Track ${id}`} onClick={() => toggleTrack(id)}>
      {children}
    </button>
  );
}

const CHANGE_WORD: Record<string, string> = {
  source: "declared here",
  pass: "passed on",
  introduce: "new here",
  rename: "renamed",
  contract: "receives a contraction",
  reduce: "reduced to length 1",
  select: "subset of labels",
  unknown: "change not stated",
};

/** The rows of a node: change mark, initial, name, size, dtype and how the row came to be. */
export function RowsSection({ node }: { node: NodeView }) {
  const { tokens, rowMarkOf, selected, payload } = useViewer();
  const rows = node.rows ?? [];
  if (rows.length === 0) return null;
  const sources = rows.map((r) => (r.kind === "dim" ? sizeSource(payload, r) : null));
  const stated = [...new Set(sources.filter((x): x is string => !!x))];
  return (
    <section className="dn-section" aria-labelledby={`dn-sec-rows-${node.id}`}>
      <h3 id={`dn-sec-rows-${node.id}`}>Rows</h3>
      <table className="dn-table dn-rows-table">
        <thead>
          <tr>
            <th scope="col">
              <span className="dn-visually-hidden">change mark</span>
            </th>
            <th scope="col">name</th>
            <th scope="col">size</th>
            <th scope="col">dtype</th>
            <th scope="col">change</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r: RowView, i) => {
            const m = rowMarkOf(r.id);
            return (
              <tr key={r.id} className={selected === r.id ? "dn-row-selected" : undefined}>
                <td className="dn-mono" title={m?.entry ? MARK_WORDS[m.entry] : undefined}>
                  {m?.entry ?? ""}
                </td>
                <th scope="row" className="dn-mono">
                  {r.kind === "dim" ? <span className="dn-insp-init">{roleInitial(tokens, r.role)}</span> : null}
                  <TrackName id={`${r.kind}:${r.name}`} className="dn-mono">
                    {r.name}
                  </TrackName>
                  {m?.from ? <span className="dn-muted">{` ${FROM_MARK} ${m.from}`}</span> : null}
                  {m?.leaves ? <span title={MARK_WORDS[EXIT_MARK]}>{` ${EXIT_MARK}`}</span> : null}
                  {(r.labels ?? []).length > 0 ? (
                    <span className="dn-muted">
                      {" "}
                      <TrackName id={`labels:${r.id}`}>{`${r.labels!.length} labels`}</TrackName>
                    </span>
                  ) : null}
                </th>
                <td className="dn-mono">{r.kind === "dim" ? markedSize(r.size, sources[i]) : "variable"}</td>
                <td className="dn-mono">{r.dtype ?? ""}</td>
                <td>{CHANGE_WORD[r.change ?? "unknown"] ?? r.change}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {stated.map((src) => (
        <p key={src} className="dn-muted dn-small dn-source-note">
          {sourceSentence(src)}
        </p>
      ))}
    </section>
  );
}

/** The tracks that pass a node: each opens or closes. */
export function TracksSection({ nodeId }: { nodeId: string }) {
  const { payload } = useViewer();
  const list = (payload.tracks ?? []).filter((t) => (t.nodes ?? []).includes(nodeId));
  if (list.length === 0) return null;
  return (
    <section className="dn-section" aria-labelledby={`dn-sec-tracks-${nodeId}`}>
      <h3 id={`dn-sec-tracks-${nodeId}`}>Tracks through this node</h3>
      <ul className="dn-plain dn-track-list">
        {list.map((t) => (
          <li key={t.id}>
            <TrackName id={t.id}>{trackTitle(t)}</TrackName>
            <span className="dn-muted">{` ${t.kind}`}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** One config record: file, key, line and value. A call argument prints `call:`. */
export function ConfigSection({ refs, owner }: { refs: readonly ConfigRefView[]; owner: string }) {
  if (refs.length === 0) return null;
  return (
    <section className="dn-section" aria-labelledby={`dn-sec-config-${owner}`}>
      <h3 id={`dn-sec-config-${owner}`}>Config</h3>
      <dl className="dn-kv">
        {refs.map((r, i) => (
          <div key={i} className="dn-kv-row">
            <dt>
              {r.argument ? "call: " : ""}
              <TrackName id={`config:${r.key}`} className="dn-mono">
                {r.key}
              </TrackName>
            </dt>
            <dd>
              <span className="dn-mono">{r.value ?? "?"}</span>
              <span className="dn-muted dn-block-text">{`${r.file}${r.line !== null && r.line !== undefined ? `, line ${r.line}` : ""}${r.argument ? ", an argument of the call, not a key of the file" : ""}${r.dim ? `, row ${r.dim}` : ""}`}</span>
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

const KIND_ORDER = ["contract", "rename", "reduce", "select", "pass", "unknown"];
const nameOf = (rowId: string) => rowId.slice(rowId.lastIndexOf("#") + 1);

/** What an edge carries: the rows before and after it, their dtypes, and its links by kind. */
export function EdgeFlowSection({ payload, edge }: { payload: ViewPayload; edge: EdgeView }) {
  const links = edge.links ?? [];
  if (links.length === 0) return null;
  const rowById = new Map((payload.nodes ?? []).flatMap((n) => (n.rows ?? []).map((r) => [r.id, r] as const)));
  const byKind = new Map<string, typeof links>();
  for (const k of links) byKind.set(k.kind, [...(byKind.get(k.kind) ?? []), k]);
  const kinds = [...byKind.keys()].sort((a, b) => KIND_ORDER.indexOf(a) - KIND_ORDER.indexOf(b));
  const rowName = (id: string) => {
    const r = rowById.get(id);
    return (
      <TrackName id={`${r?.kind ?? "dim"}:${nameOf(id)}`} className="dn-mono">
        {nameOf(id)}
      </TrackName>
    );
  };
  const dtype = (id: string | null | undefined) => (id ? rowById.get(id)?.dtype : null);
  return (
    <section className="dn-section" aria-labelledby={`dn-sec-links-${edge.key}`}>
      <h3 id={`dn-sec-links-${edge.key}`}>What flows</h3>
      <p className="dn-flow-line dn-mono">
        <span className="dn-muted">before </span>
        {[...new Set(links.map((k) => nameOf(k.source)))].join(" ")}
        <br />
        <span className="dn-muted">after </span>
        {[...new Set(links.filter((k) => k.target).map((k) => nameOf(k.target!)))].join(" ") || "nothing"}
      </p>
      {kinds.map((kind) => (
        <div key={kind} className="dn-links-kind">
          <h4 className="dn-sub">{`${kind} (${byKind.get(kind)!.length})`}</h4>
          <ul className="dn-plain dn-links">
            {byKind.get(kind)!.map((k) => (
              <li key={k.id} data-link={k.id}>
                {rowName(k.source)}
                {dtype(k.source) ? <span className="dn-muted">{` ${dtype(k.source)}`}</span> : null}
                <span aria-hidden="true">{" → "}</span>
                <span className="dn-visually-hidden"> to </span>
                {k.target ? rowName(k.target) : <span className="dn-muted">ends at the target</span>}
                {k.target && dtype(k.target) && dtype(k.target) !== dtype(k.source) ? <span className="dn-muted">{` ${dtype(k.target)}`}</span> : null}
              </li>
            ))}
          </ul>
        </div>
      ))}
      <p className="dn-muted dn-small">{`Rows from ${edge.source} to ${edge.target}. A link ends at the target when its row does not continue past it.`}</p>
    </section>
  );
}

const MARKS: readonly Mark[] = ["m1", "m2", "m3", "m4"];

/** Edits of the view, never of the science: a mark, a note, and hiding a node with what follows it. */
export function ViewEdits({ id, kind }: { id: string; kind: "node" | "group" | "edge" }) {
  const { marks, notes, edit } = useViewer();
  const [text, setText] = useState(notes[id] ?? "");
  const area = useRef<HTMLTextAreaElement>(null);
  useEffect(() => setText(notes[id] ?? ""), [id, notes]);
  if (!edit) return null;
  const current = marks[id] ?? null;
  return (
    <section className="dn-section dn-edits" aria-labelledby={`dn-sec-view-${id}`}>
      <h3 id={`dn-sec-view-${id}`}>This view</h3>
      <p className="dn-muted dn-small">Marks, notes and hidden nodes change the view, not the flow. They are kept in the address and in a downloaded page.</p>
      {kind === "node" ? (
        <div className="dn-mark-pick" role="radiogroup" aria-label="Mark (m)">
          <span className="dn-muted">Mark</span>
          <button type="button" role="radio" aria-checked={current === null} onClick={() => edit.mark(id, null)}>
            none
          </button>
          {MARKS.map((m) => (
            <button key={m} type="button" role="radio" aria-checked={current === m} className={`dn-mark-opt dn-mark-${m}`} onClick={() => edit.mark(id, m)} aria-label={`mark ${m.slice(1)}`}>
              <span className="dn-mark-sq">{m.slice(1)}</span>
            </button>
          ))}
        </div>
      ) : null}
      <label className="dn-note-label" htmlFor={`dn-note-${id}`}>
        Note <span className="dn-muted">{`(n, plain text, ${text.length} of 1,000)`}</span>
      </label>
      <textarea
        id={`dn-note-${id}`}
        ref={area}
        className="dn-note"
        data-note-for={id}
        maxLength={1000}
        rows={3}
        value={text}
        onChange={(e) => setText(e.target.value.slice(0, 1000))}
        onBlur={() => edit.note(id, text.trim() ? text : null)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) edit.note(id, text.trim() ? text : null);
        }}
      />
      {kind === "node" ? (
        <button type="button" className="dn-hide-btn" onClick={() => edit.hide(id)} title="Hide this node and every node downstream of it (h)">
          Hide this node and what follows it
        </button>
      ) : null}
    </section>
  );
}
