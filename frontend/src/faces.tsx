/**
 * The native row faces of the canvas: `table` (schema style, also `terminal-scope`) and `tui`
 * (`terminal-tui`, the canvas face of `terminal-bricks`), and the `notation` face, which embeds the typeset art of the
 * payload. Text is React text, so it is selectable and never markup. Each drawn row has its own handles
 * `in:<row id>` and `out:<row id>`. The stylesheet takes its values from the theme tokens.
 */
import { Handle, Position } from "@xyflow/react";
import type { NodeView, RowField, RowView } from "./payload";
import { ArtView, IconMark, StatusMark, markedSize, sizeSource, sourceSentence, useViewer } from "./parts";
import { EXIT_MARK, FROM_MARK, canvasStatus, changeLine, drawnRows, hasDisc, headerBadge, stepLines, type StepLine } from "./rowfacts";
import { structureOf, trackIdsOfRow, type ChannelNo } from "./tracks";
import { roleColorVar, roleInitial } from "./tokens";

const STATUS_WORD: Record<string, string> = { ok: "ok", warn: "warn", fail: "fail", unknown: "unknown" };

/**
 * The node handles `in:<id>` and `out:<id>` on the mark of a node: the pill of an operation, the header of a table, the
 * title rule of a tui box, the formula of the math face. The element that holds them carries `data-port`: the viewer
 * measures it, and the layout attaches every quiet edge there, never to a caption (canvas part C, item 2).
 */
export function MarkHandles({ id }: { id: string }) {
  const { vertical } = useViewer();
  return (
    <>
      <Handle type="target" id={`in:${id}`} position={vertical ? Position.Top : Position.Left} className="dn-handle dn-mark-handle" isConnectable={false} />
      <Handle type="source" id={`out:${id}`} position={vertical ? Position.Bottom : Position.Right} className="dn-handle dn-mark-handle" isConnectable={false} />
    </>
  );
}

/** The digit square of a reader's mark, at the right end of the node header. */
export function MarkSquare({ nodeId }: { nodeId: string }) {
  const { marks, notes } = useViewer();
  const m = marks[nodeId];
  const note = notes[nodeId];
  if (!m && !note) return null;
  const digit = m?.slice(1);
  return (
    <>
      {/* design: open. The note mark is not designed. The plainest form: one muted word in the header, the text in its tooltip. */}
      {note ? (
        <span className="dn-note-mark" title={note}>
          note
        </span>
      ) : null}
      {m ? (
        <span className={`dn-mark-sq dn-mark-${m}`} role="img" aria-label={`mark ${digit}`} title={`Mark ${digit} (view only)`}>
          {digit}
        </span>
      ) : null}
    </>
  );
}

/** A track tag: the numbered square, or `[1]` in the tui face. Two tracks on one row share `[1 2]`. */
export function TrackTags({ channels, side }: { channels: readonly ChannelNo[]; side: "start" | "far" }) {
  const { face } = useViewer();
  if (channels.length === 0) return null;
  if (face === "tui") {
    return (
      <span className={`dn-tags dn-tags-${side}`} aria-label={`track ${channels.join(" and ")}`}>
        <span className="dn-tag-cell">{`[${channels.join(" ")}]`}</span>
      </span>
    );
  }
  return (
    <span className={`dn-tags dn-tags-${side}`} aria-label={`track ${channels.join(" and ")}`}>
      {channels.map((n) => (
        <span key={n} className="dn-tag-sq">
          {n}
        </span>
      ))}
    </span>
  );
}

/**
 * The status shape and its word, in this order. Only `warn` and `fail`, unless
 * files were read (rowfacts.ts, canvasStatus).
 */
function HeaderStatus({ status: raw }: { status: string | null | undefined }) {
  const { payload } = useViewer();
  const status = canvasStatus(payload, raw);
  if (!status) return null;
  return (
    <span className="dn-hstatus">
      <StatusMark status={status} size={12} label={false} />
      <span className="dn-hstatus-word">{STATUS_WORD[status] ?? "unknown"}</span>
    </span>
  );
}

function StepLines({ lines }: { lines: StepLine[] }) {
  if (lines.length === 0) return null;
  return (
    <div className="dn-steps">
      {lines.map((l, i) => (
        <div key={i} className={`dn-step dn-step-${l.kind}`}>
          {l.kind === "warn" ? <StatusMark status="warn" size={12} label={false} /> : null}
          {l.kind === "warn" ? <span className="dn-step-warnword">warn</span> : null}
          {l.art && l.kind === "needs" ? (
            <>
              <span>needs </span>
              <ArtView art={l.art} className="dn-step-art" />
            </>
          ) : (
            <span>{l.text}</span>
          )}
        </div>
      ))}
    </div>
  );
}

interface RowProps {
  row: RowView;
  handles: boolean;
  cols: ReadonlySet<RowField>;
  tui: boolean;
}

/** One row of a table or a tui box. Clicking it opens its track. */
function FaceRow({ row, handles, cols, tui }: RowProps) {
  const { payload, tokens, hl, rowMarkOf, toggleTrack, tracks, selected } = useViewer();
  const mark = rowMarkOf(row.id);
  const channels = hl?.rows.get(row.id) ?? [];
  const tracked = channels.length > 0;
  const dimmed = !!hl && !tracked;
  const ids = trackIdsOfRow(payload, row);
  const open = ids.some((id) => tracks.includes(id));
  const dim = row.kind === "dim";
  const nodeId = row.node;
  const startTags = channels.filter((n) => (hl?.startTags.get(nodeId) ?? []).includes(n) && hl?.channels[n - 1]?.track.rows?.find((r) => r.startsWith(`${nodeId}#`)) === row.id);
  const farTags = channels.filter((n) => (hl?.branchTags.get(nodeId) ?? []).includes(n) && hl?.channels[n - 1]?.track.rows?.find((r) => r.startsWith(`${nodeId}#`)) === row.id);
  const showChange = cols.has("change");
  const cls = [
    "dn-frow",
    `dn-row-${row.kind}`,
    tracked ? "dn-row-tracked" : "",
    tracked ? `dn-row-ch${channels[0]}` : "",
    dimmed ? "dn-row-dim" : "",
    selected === row.id ? "dn-row-selected" : "",
    ids.length > 0 ? "dn-row-trackable" : "",
  ]
    .filter(Boolean)
    .join(" ");
  const source = dim ? sizeSource(payload, row) : null;
  const size = row.change === "reduce" ? "1" : markedSize(row.size, source);
  const label = `${row.name}${row.label ? `, ${row.label}` : ""}${dim ? `, ${row.role ?? "other"}, size ${size}` : ", variable"}`;
  return (
    <div
      className={cls}
      data-row={row.id}
      role={ids.length > 0 ? "button" : undefined}
      aria-pressed={ids.length > 0 ? open : undefined}
      aria-label={ids.length > 0 ? `${label}. ${open ? "Stop tracking" : "Track"} ${row.name}` : label}
      title={ids.length > 0 ? `${open ? "Stop tracking" : "Track"} ${row.name}${row.label ? ` (${row.label})` : ""}` : undefined}
      onClick={
        ids.length > 0
          ? (e) => {
              e.stopPropagation();
              toggleTrack(ids[0]);
            }
          : undefined
      }
    >
      {handles ? <Handle type="target" position={Position.Left} id={`in:${row.id}`} className="dn-handle dn-row-handle" isConnectable={false} /> : null}
      {startTags.length > 0 ? <TrackTags channels={startTags} side="start" /> : null}
      {tui ? null : <span className="dn-cell dn-c-entry">{showChange && mark?.entry ? mark.entry : ""}</span>}
      <span className="dn-cell dn-c-init" style={dim && !dimmed && !tui ? { color: roleColorVar(tokens, row.role) } : undefined}>
        {dim ? roleInitial(tokens, row.role) : ""}
      </span>
      <span className="dn-cell dn-c-name">{row.name}</span>
      <span className="dn-cell dn-c-from">{showChange && mark?.from && !tui ? `${FROM_MARK} ${mark.from}` : ""}</span>
      <span className="dn-cell dn-c-fill" />
      <span className="dn-cell dn-c-size" title={source && cols.has("size") ? sourceSentence(source) : undefined}>
        {cols.has("size") && dim ? size : ""}
      </span>
      {tui ? null : <span className="dn-cell dn-c-dtype">{cols.has("dtype") && row.dtype ? row.dtype : ""}</span>}
      <span className="dn-cell dn-c-exit">{showChange && mark?.leaves ? EXIT_MARK : ""}</span>
      {farTags.length > 0 ? <TrackTags channels={farTags} side="far" /> : null}
      {handles ? <Handle type="source" position={Position.Right} id={`out:${row.id}`} className="dn-handle dn-row-handle" isConnectable={false} /> : null}
    </div>
  );
}

/** Columns of the current detail level, from `options.columns`. */
function useColumns(): ReadonlySet<RowField> {
  const { payload, detail } = useViewer();
  const cols = payload.options?.columns?.[detail] ?? (detail === "full" ? ["name", "size", "dtype", "change"] : ["name", "size"]);
  return new Set(cols);
}

function Rows({ item, handles, tui }: { item: NodeView; handles: boolean; tui: boolean }) {
  const { face, detail } = useViewer();
  const cols = useColumns();
  const rows = drawnRows(face, item, detail);
  if (rows.length === 0) return null;
  const firstVar = rows.findIndex((r) => r.kind === "var");
  return (
    <div className="dn-rows-grid">
      {rows.map((r, i) => (
        <FaceRowWithRule key={r.id} rule={i === firstVar && i > 0}>
          <FaceRow row={r} handles={handles} cols={cols} tui={tui} />
        </FaceRowWithRule>
      ))}
    </div>
  );
}

function FaceRowWithRule({ rule, children }: { rule: boolean; children: React.ReactNode }) {
  return (
    <>
      {rule ? <div className="dn-var-rule" role="separator" aria-label="variables" /> : null}
      {children}
    </>
  );
}

/** Node name of a row face: the short label, else the label. */
const nameOf = (n: NodeView) => n.short || n.label;

/** The header icon of the active pack, at full detail, when a pack was chosen. */
function HeaderIcon({ item }: { item: NodeView }) {
  const { icons, detail } = useViewer();
  if (!icons || detail !== "full" || item.kind === "op") return null;
  return <IconMark item={item} />;
}

/** A data or external node in the `table` face. */
function TableNode({ item, handles }: { item: NodeView; handles: boolean }) {
  const { payload, detail, hl } = useViewer();
  const badge = headerBadge(item, detail);
  const lines = stepLines(payload, item, detail);
  const tracked = !!hl && (hl.nodes.get(item.id)?.length ?? 0) > 0;
  return (
    <div className={`dn-node dn-tface dn-kind-${item.kind}${tracked ? " dn-on-track" : ""}`} data-status={item.status ?? undefined}>
      <div className="dn-thead" data-port="">
        {handles ? <MarkHandles id={item.id} /> : null}
        <HeaderIcon item={item} />
        <span className="dn-label dn-tname">{nameOf(item)}</span>
        <span className="dn-thead-right">
          {badge ? <span className="dn-tbadge">{badge}</span> : null}
          <HeaderStatus status={item.status} />
          <MarkSquare nodeId={item.id} />
        </span>
      </div>
      <Rows item={item} handles={handles} tui={false} />
      {item.weights || lines.length > 0 ? (
        <div className="dn-tfoot">
          {item.weights ? <div className="dn-step dn-step-weights">{item.weights}</div> : null}
          {lines.map((l, i) => (
            <div key={i} className={`dn-step dn-step-${l.kind}`}>
              {l.text}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}

/** An operation in the `table` face: a pill with its typeset symbol and short label, then its text lines. */
function PillNode({ item, handles }: { item: NodeView; handles: boolean }) {
  const { payload, detail, hl } = useViewer();
  const lines = stepLines(payload, item, detail);
  const tracked = !!hl && (hl.nodes.get(item.id)?.length ?? 0) > 0;
  return (
    <div className={`dn-node dn-pillnode dn-kind-op${tracked ? " dn-on-track" : ""}`} data-status={item.status ?? undefined}>
      <div className="dn-pill" data-port="">
        {handles ? <MarkHandles id={item.id} /> : null}
        {hasDisc(payload, item) ? <span className="dn-disc" role="img" aria-label="default member" title="The default member of its group" /> : null}
        <OpSymbol item={item} />
        <span className="dn-label dn-plabel">{nameOf(item)}</span>
        <MarkSquare nodeId={item.id} />
      </div>
      <StepLines lines={lines} />
    </div>
  );
}

/** The operator symbol of an operation, as the typeset art of the payload. Plain text when no art is carried. */
export function OpSymbol({ item }: { item: NodeView }) {
  if (item.notation) return <ArtView art={item.notation} className="dn-opsym" />;
  return item.symbol ? (
    <span className="dn-symbol" aria-hidden="true">
      {item.symbol}
    </span>
  ) : null;
}

/** A data or external node in the `tui` face: a box with the title in its top rule. */
function TuiBox({ item, handles }: { item: NodeView; handles: boolean }) {
  const { payload, detail } = useViewer();
  const badge = headerBadge(item, detail);
  const lines = stepLines(payload, item, detail);
  return (
    <div className={`dn-node dn-tui dn-kind-${item.kind}`} data-status={item.status ?? undefined}>
      <div className="dn-tui-top" data-port="">
        {handles ? <MarkHandles id={item.id} /> : null}
        <span className="dn-tui-sel" aria-hidden="true">
          {"▶ "}
        </span>
        <span className="dn-label dn-tui-title">{nameOf(item)}</span>
        <span className="dn-tui-rule" />
        {badge ? <span className="dn-tui-badge">{badge}</span> : null}
        <HeaderStatus status={item.status} />
        <MarkSquare nodeId={item.id} />
      </div>
      <Rows item={item} handles={handles} tui />
      {item.weights || lines.length > 0 ? (
        <div className="dn-tui-lines">
          {item.weights ? <div className="dn-step dn-step-weights">{item.weights}</div> : null}
          {lines.map((l, i) => (
            <div key={i} className={`dn-step dn-step-${l.kind}`}>
              {l.text}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}

/** An operation in the `tui` face: title `symbol label`, the change line, then the text lines. */
function TuiOp({ item, handles }: { item: NodeView; handles: boolean }) {
  const { payload, detail } = useViewer();
  const lines = stepLines(payload, item, detail);
  const change = changeLine(payload, item);
  return (
    <div className={`dn-node dn-tui dn-tui-op dn-kind-op`} data-status={item.status ?? undefined}>
      <div className="dn-tui-top" data-port="">
        {handles ? <MarkHandles id={item.id} /> : null}
        <span className="dn-tui-sel" aria-hidden="true">
          {"▶ "}
        </span>
        {hasDisc(payload, item) ? <span className="dn-tui-disc" aria-label="default member">{"● "}</span> : null}
        <OpSymbol item={item} />
        <span className="dn-label dn-tui-title">{nameOf(item)}</span>
        <span className="dn-tui-rule" />
        <MarkSquare nodeId={item.id} />
      </div>
      <div className="dn-tui-lines">
        {change ? <div className="dn-step dn-step-change">{change}</div> : null}
        <StepLines lines={lines} />
      </div>
    </div>
  );
}

/** The `notation` face: the typeset object of a data node or the formula of an operation, from the payload. */
export function NotationNode({ item, handles = false }: { item: NodeView; handles?: boolean }) {
  const { hl } = useViewer();
  const tracked = !!hl && (hl.nodes.get(item.id)?.length ?? 0) > 0;
  return (
    <div className={`dn-node dn-notation dn-kind-${item.kind}${tracked ? " dn-on-track" : ""}`} data-status={item.status ?? undefined}>
      <div className="dn-nhead" data-port="">
        {handles ? <MarkHandles id={item.id} /> : null}
        {item.notation ? <ArtView art={item.notation} className="dn-nart" /> : <span className="dn-symbol">{item.symbol ?? item.label}</span>}
        <MarkSquare nodeId={item.id} />
      </div>
      {/* design: open. The label under the math, in muted caption, so a reader can find the node by name. */}
      <span className="dn-nlabel">{nameOf(item)}</span>
    </div>
  );
}

/** A node in the face of the theme: `table`, `tui` or `notation`. */
export function RowFace({ item, handles }: { item: NodeView; handles: boolean }) {
  const { face } = useViewer();
  if (face === "notation") return <NotationNode item={item} handles={handles} />;
  if (face === "tui") return item.kind === "op" ? <TuiOp item={item} handles={handles} /> : <TuiBox item={item} handles={handles} />;
  return item.kind === "op" ? <PillNode item={item} handles={handles} /> : <TableNode item={item} handles={handles} />;
}

/** True for the faces this module draws. */
export function isRowFace(face: string): boolean {
  return face === "table" || face === "tui" || face === "notation";
}

/** The line structure of a channel, for the CSS of a link. */
export const channelClass = (n: ChannelNo) => `dn-ch${n} dn-${structureOf(n)}`;
