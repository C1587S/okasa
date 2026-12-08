import { memo, useRef, useState } from "react";
import { BaseEdge, EdgeLabelRenderer, Handle, Position, type Edge, type EdgeProps, type Node, type NodeProps } from "@xyflow/react";
import type { EdgeLine, EdgeView, GroupView, NodeView, Tone, ViewPayload } from "./payload";
import { arrowAt, labelPoint, labelWidth, roundedPath, WIRE_RADIUS, type Pt } from "./geometry";
import { placeLabel, type Rect } from "./labels";
import { ArtView, BadgeView, DimChip, IconMark, StatusMark, artKey, kindTag, markedSize, sizeSource, useViewer } from "./parts";
import { MarkSquare, RowFace, TrackTags, isRowFace } from "./faces";
export { isRowFace };
import { canvasStatus, drawnRows } from "./rowfacts";
import { structureOf, trackRowOn, type ChannelNo } from "./tracks";
import type { BandBox } from "./bands";
import { RunBadge } from "./runbadge";
import { Outline, SHAPE_INSET, drawnShape, useBox, useShapePad } from "./shapes";

/** The stage of a node drawn without frames (force and radial arrangements). */
export interface StageTagData {
  tag: string;
  label: string;
}
export interface LeafData extends Record<string, unknown> {
  item: NodeView;
  stage?: StageTagData;
}
export interface GroupData extends Record<string, unknown> {
  group: GroupView;
  stage?: StageTagData;
}

/** design: open. The stage of a node when frames are not drawn: the stage letter in the look of the frame header tag. */
function StageTag({ stage }: { stage?: StageTagData }) {
  if (!stage) return null;
  return (
    <span className="dn-stage-tag" title={`Stage: ${stage.label}`} aria-label={`stage ${stage.label}`}>
      {stage.tag}
    </span>
  );
}
export type LeafNode = Node<LeafData, "leaf">;
export type FrameNode = Node<GroupData, "frame">;
export type CollapsedNode = Node<GroupData, "collapsed">;

/**
 * The node handles `in:<id>` and `out:<id>` on the box of a card face, a collapsed group or a frame.
 * The row faces put them on the mark of the node instead (faces.tsx, MarkHandles).
 */
function Handles({ id }: { id: string }) {
  const { vertical } = useViewer();
  return (
    <>
      <Handle type="target" id={`in:${id}`} position={vertical ? Position.Top : Position.Left} className="dn-handle" isConnectable={false} />
      <Handle type="source" id={`out:${id}`} position={vertical ? Position.Bottom : Position.Right} className="dn-handle" isConnectable={false} />
    </>
  );
}

/**
 * Track tags at a node whose face does not draw the track's row: an operation, the card and notation faces.
 * A start tag sits before the node, a branch tag after it.
 */
function NodeTags({ item }: { item: NodeView }) {
  const { hl, face, detail } = useViewer();
  if (!hl) return null;
  const drawn = new Set(drawnRows(face, item, detail).map((r) => r.id));
  const own = (n: ChannelNo) => {
    const row = trackRowOn(hl.channels[n - 1].track, item.id);
    return !row || !drawn.has(row);
  };
  const start = (hl.startTags.get(item.id) ?? []).filter(own);
  const far = (hl.branchTags.get(item.id) ?? []).filter(own);
  if (start.length === 0 && far.length === 0) return null;
  return (
    <div className="dn-node-tags">
      <TrackTags channels={start} side="start" />
      <TrackTags channels={far} side="far" />
    </div>
  );
}

/** The face of a leaf in the face of the theme. Handles only inside React Flow, not in the measuring host. */
export function LeafFace({ item, handles = false }: { item: NodeView; handles?: boolean }) {
  const { face, payload } = useViewer();
  const inner = isRowFace(face) ? <RowFace item={item} handles={handles} /> : <NodeFace item={item} />;
  const line = payload.diff ? diffLine(item.diff) : null;
  // A changed step keeps full weight: a 1.5 px ink outline round the face and its last line.
  const face_ = line ? (
    <div className="dn-diffwrap">
      {inner}
      <span className="dn-diff-line">{line}</span>
    </div>
  ) : (
    inner
  );
  // The run badge sits under the card, outside its outline.
  const badge = <RunBadge item={item} />;
  if (!item.run || (item.run.badge ?? []).length === 0) return face_;
  return (
    <div className="dn-leafrun">
      {face_}
      {badge}
    </div>
  );
}

/** The last line of a changed step: `Δ config, shape`, or `Δ new in B`. Null for an unchanged step. */
export function diffLine(diff: readonly string[] | null | undefined): string | null {
  if (!diff || diff.length === 0) return null;
  return diff.includes("new") ? "\u0394 new in B" : `\u0394 ${diff.join(", ")}`;
}

/** Face of a data, operation or external node. */
export function NodeFace({ item }: { item: NodeView }) {
  const { face, payload, themeName } = useViewer();
  const typeLabel = item.type ? ((payload.node_types ?? []).find((t) => t.name === item.type)?.label ?? null) : null;
  const ref = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const box = useBox(ref);
  const shape = drawnShape(item.shape);
  const pad = useShapePad(shape, content);
  const dims = item.dims ?? [];
  const art = face === "block" ? (item.block ?? item.glyph) : item.glyph;
  const showArt = face !== "compact" && !!art && !!payload.assets?.[artKey(art, themeName) ?? ""];
  // A glyph disc already carries the symbol. Print the symbol only when there is no drawing.
  const showSymbol = !!item.symbol && !showArt;
  const isFrame = shape === "frame";
  // Only warn and fail, unless files were read: no tick where nothing was checked against data (critic C2).
  const shownStatus = canvasStatus(payload, item.status);
  const status = shownStatus ? (
    <span className="dn-head-status">
      <StatusMark status={shownStatus} label={false} />
    </span>
  ) : null;
  const symbol = showSymbol ? (
    <span className="dn-symbol" aria-hidden="true">
      {item.symbol}
    </span>
  ) : null;
  const blockWithArt = face === "block" && showArt;
  const head = (
    <div className={`dn-head${blockWithArt ? " dn-head-block" : ""}`}>
      {symbol}
      {item.kind !== "op" ? <IconMark item={item} /> : null}
      <span className="dn-label">{item.label}</span>
      {status}
      <MarkSquare nodeId={item.id} />
    </div>
  );
  const rows = face === "card" ? (item.face ?? []) : [];
  const badges = face === "compact" ? [] : (item.badges ?? []);
  return (
    <div ref={ref} className={`dn-node dn-kind-${item.kind} dn-shape-${shape} dn-face-${face}`} data-status={item.status ?? undefined}>
      <Outline shape={shape} w={box.w} h={box.h} />
      {isFrame ? (
        <span className="dn-legend-label">
          {symbol}
          <span className="dn-label">{item.label}</span>
          {status}
        </span>
      ) : null}
      <div className="dn-body" style={{ padding: pad ?? SHAPE_INSET[shape] }}>
        <div ref={content} className="dn-content">
          {typeLabel ? <span className="dn-typeline">{typeLabel}</span> : null}
          {item.kind === "external" ? <span className="dn-tag">external</span> : null}
          {face === "compact" ? (
            <div className="dn-head dn-compact">
              {symbol}
              {isFrame ? null : <span className="dn-label">{item.label}</span>}
              {dims.length > 0 ? <span className="dn-compact-dims">{dims.map((d) => `${d.name} ${markedSize(d.size, sizeSource(payload, d))}`).join("  ")}</span> : null}
              {isFrame ? null : status}
            </div>
          ) : (
            <>
              {!blockWithArt && !isFrame ? head : null}
              {showArt ? <ArtView art={art} className={blockWithArt ? "dn-glyph dn-block" : "dn-glyph"} scale={blockWithArt ? 1.5 : 1} /> : null}
              {blockWithArt && !isFrame ? head : null}
              {(face === "card" || face === "block") && dims.length > 0 ? (
                <div className="dn-chips">
                  {dims.map((d) => (
                    <DimChip key={d.name} dim={d} />
                  ))}
                </div>
              ) : null}
              {rows.length > 0 ? (
                <dl className="dn-rows">
                  {rows.map((r, i) => (
                    <div key={i} className={`dn-row dn-tone-${r.tone ?? "none"}`}>
                      {r.key ? <dt>{r.key}</dt> : null}
                      <dd className={r.mono ? "dn-mono" : undefined}>
                        <Breakable text={r.value} />
                      </dd>
                    </div>
                  ))}
                </dl>
              ) : null}
            </>
          )}
          {badges.length > 0 ? (
            <div className="dn-badges">
              {badges.map((b, i) => (
                <BadgeView key={i} badge={b} />
              ))}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function LeafNodeView({ data }: NodeProps<LeafNode>) {
  const { face } = useViewer();
  // A row face puts the node handles on its mark (MarkHandles). The card faces keep them on the box.
  return (
    <>
      {isRowFace(face) ? null : <Handles id={data.item.id} />}
      <StageTag stage={data.stage} />
      <LeafFace item={data.item} handles />
      <NodeTags item={data.item} />
    </>
  );
}

/** Text that may break after `/` and `_` only, so a path never breaks inside an extension. */
export function Breakable({ text }: { text: string }) {
  const parts = text.split(/([/_])/);
  return (
    <>
      {parts.map((p, i) => (p === "/" || p === "_" ? (
        <span key={i}>
          {p}
          <wbr />
        </span>
      ) : (
        p
      )))}
    </>
  );
}

/**
 * Face of a collapsed group. It is ONE card with a heavy top bar and a tinted body, a look that no node shape uses.
 * It shows a caret, the kind word, the label, the sublabel, a count badge, the summary chips with sizes, the worst status and the badges.
 */
/** `D1\u2013D2` for a group whose steps span levels, else null. */
export function levelSpan(levels: readonly string[] | undefined): string | null {
  const l = levels ?? [];
  return l.length >= 2 && l[0] !== l[l.length - 1] ? `${l[0]}\u2013${l[l.length - 1]}` : null;
}

/** `4 steps`, `1 step`. */
export const stepsText = (n: number) => (n === 1 ? "1 step" : `${n} steps`);

/**
 * The folded function group: the number at the left, the count of steps at the right, the
 * title, the levels it spans and its outputs. No count pill and no stacked outline.
 */
export function FoldedFunction({ group }: { group: GroupView }) {
  const { toggleGroup } = useViewer();
  const summary = group.summary ?? {};
  const span = levelSpan(group.levels);
  return (
    <div className={`dn-node dn-collapsed dn-folded dn-group-${group.kind}`} data-collapsed="true">
      <div className="dn-content">
        <div className="dn-fold-head">
          <button
            type="button"
            className="dn-disc24 nodrag nopan"
            aria-expanded={false}
            aria-label={`Expand ${group.function} ${group.label}`}
            tabIndex={-1}
            onClick={(e) => {
              e.stopPropagation();
              toggleGroup(group.id);
            }}
          >
            <span aria-hidden="true">{"\u25B8"}</span>
          </button>
          <span className="dn-fn-num">{group.function}</span>
          <span className="dn-fn-steps">{stepsText(summary.steps ?? 0)}</span>
        </div>
        <span className="dn-label dn-coll-label">{group.label}</span>
        {span ? <span className="dn-fn-levels">{span}</span> : null}
        {(summary.dims ?? []).length > 0 ? (
          <div className="dn-chips">
            {(summary.dims ?? []).map((d) => (
              <DimChip key={d.name} dim={d} />
            ))}
          </div>
        ) : null}
      </div>
    </div>
  );
}

export function CollapsedFace({ group }: { group: GroupView }) {
  if (group.function) return <FoldedFunction group={group} />;
  return <CollapsedFaceBasic group={group} />;
}

function CollapsedFaceBasic({ group }: { group: GroupView }) {
  const { toggleGroup, payload } = useViewer();
  const summary = group.summary ?? {};
  const shownStatus = canvasStatus(payload, summary.status);
  const members = (group.members ?? []).length;
  const count = summary.nodes ?? members;
  const counts: string[] = [count === 1 ? "1 node" : `${count} nodes`];
  if (group.kind === "one_of") counts.unshift(`${members} ${members === 1 ? "alternative" : "alternatives"}`);
  else if (group.kind === "each_of") counts.unshift(`${members} ${members === 1 ? "branch" : "branches"}`);
  return (
    <div className={`dn-node dn-collapsed dn-group-${group.kind}`} data-collapsed="true">
      <div className="dn-content">
        <div className="dn-head">
          <button
            type="button"
            className="dn-caret nodrag nopan"
            aria-expanded={false}
            aria-label={`Expand ${group.label}`}
            tabIndex={-1}
            onClick={(e) => {
              e.stopPropagation();
              toggleGroup(group.id);
            }}
          >
            <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" focusable="false">
              <path d="M4 2 L8.5 6 L4 10" />
            </svg>
          </button>
          {group.tag ? <span className="dn-group-tag">{group.tag}</span> : null}
          <span className="dn-kind-word">{kindTag(group.kind)}</span>
          {shownStatus ? (
            <span className="dn-head-status">
              <StatusMark status={shownStatus} label={false} />
            </span>
          ) : null}
        </div>
        <span className="dn-label dn-coll-label">{group.label}</span>
        {group.sublabel ? <span className="dn-coll-sub">{group.sublabel}</span> : null}
        <div className="dn-badges">
          {counts.map((c) => (
            <span key={c} className="dn-badge dn-count-badge">
              {c}
            </span>
          ))}
          {(group.badges ?? []).map((b, i) => (
            <BadgeView key={i} badge={b} />
          ))}
        </div>
        {(summary.dims ?? []).length > 0 ? (
          <div className="dn-chips">
            {(summary.dims ?? []).map((d) => (
              <DimChip key={d.name} dim={d} />
            ))}
          </div>
        ) : null}
      </div>
    </div>
  );
}

function CollapsedNodeView({ data }: NodeProps<CollapsedNode>) {
  return (
    <>
      <Handles id={data.group.id} />
      <StageTag stage={data.stage} />
      <CollapsedFace group={data.group} />
    </>
  );
}

/** Frame of an open group: the outline only. The header is a separate node above the edges. */
function FrameNodeView({ data, width, height }: NodeProps<FrameNode>) {
  const g = data.group;
  return (
    <>
      <Handles id={g.id} />
      <div className={`dn-frame dn-group-${g.kind}`}>
        {width && height ? (
          <svg className="dn-frame-outline" width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true" focusable="false">
            <rect x="0.5" y="0.5" width={width - 1} height={height - 1} rx="6" />
          </svg>
        ) : null}
      </div>
    </>
  );
}

/**
 * Header of an open group. It is a node of its own with a higher stacking than the edges,
 * so an edge never runs across its text: it passes behind the header.
 */
export function GroupHeader({ group }: { group: GroupView }) {
  const { toggleGroup, foldOf, unfold, payload, notes } = useViewer();
  const g = group;
  const note = notes[g.id];
  const summary = g.summary ?? {};
  const fold = foldOf?.(g.id);
  const shownStatus = canvasStatus(payload, summary.status);
  return (
    <div
      className={`dn-frame-head dn-group-${g.kind}`}
      onClick={(e) => {
        e.stopPropagation();
        toggleGroup(g.id);
      }}
    >
      <div className="dn-head-pill">
        {g.function ? (
          <button
            type="button"
            className="dn-disc24 nodrag nopan"
            aria-expanded={true}
            aria-label={`Collapse ${g.function} ${g.label}`}
            tabIndex={-1}
            onClick={(e) => {
              e.stopPropagation();
              toggleGroup(g.id);
            }}
          >
            <span aria-hidden="true">{"\u25BE"}</span>
          </button>
        ) : (
          <button
            type="button"
            className="dn-caret nodrag nopan"
            aria-expanded={true}
            aria-label={`Collapse ${g.label}`}
            tabIndex={-1}
            onClick={(e) => {
              e.stopPropagation();
              toggleGroup(g.id);
            }}
          >
            <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" focusable="false">
              <path d="M2 4 L6 8.5 L10 4" />
            </svg>
          </button>
        )}
        {g.function ? <span className="dn-fn-num dn-fn-num-open">{g.function}</span> : g.tag ? <span className="dn-group-tag">{g.tag}</span> : null}
        <span className="dn-frame-label">{g.label}</span>
        {g.sublabel ? <span className="dn-frame-sub">{g.sublabel}</span> : null}
        {g.kind !== "stage" ? <span className="dn-kind-tag">{kindTag(g.kind)}</span> : null}
        {fold ? (
          // design: open. The "1 of n" mark of a folded one_of: a small outlined word in the header that shows every member.
          <button
            type="button"
            className="dn-fold nodrag nopan"
            title={`${fold.of - 1} other ${fold.of === 2 ? "member is" : "members are"} folded. Show all ${fold.of}`}
            aria-label={`1 of ${fold.of} members shown. Show all ${fold.of}`}
            onClick={(e) => {
              e.stopPropagation();
              unfold?.(g.id);
            }}
          >
            {`1 of ${fold.of}`}
          </button>
        ) : null}
        {(g.badges ?? []).map((b, i) => (
          <BadgeView key={i} badge={b} />
        ))}
        {shownStatus ? <StatusMark status={shownStatus} label={false} /> : null}
        {note ? (
          <span className="dn-note-mark" title={note}>
            note
          </span>
        ) : null}
      </div>
    </div>
  );
}

export interface HeadData extends Record<string, unknown> {
  group: GroupView;
}
export type HeadNode = Node<HeadData, "head">;

function HeadNodeView({ data }: NodeProps<HeadNode>) {
  return <GroupHeader group={data.group} />;
}

export interface BandData extends Record<string, unknown> {
  band: BandBox;
  vertical: boolean;
}
export type BandNode = Node<BandData, "band">;

/** One layer band: a faint strip with its level and the words of the level. */
function BandNodeView({ data }: NodeProps<BandNode>) {
  const { band, vertical } = data;
  return (
    <div className={`dn-band dn-band-${vertical ? "row" : "col"}`} data-level={band.id} role="group" aria-label={`Level ${band.id}, ${band.words}`}>
      <div className="dn-band-label">
        <span className="dn-band-id">{band.id}</span>
        <span className="dn-band-words">{band.words}</span>
      </div>
    </div>
  );
}

export const nodeTypes = {
  band: memo(BandNodeView),
  leaf: memo(LeafNodeView),
  collapsed: memo(CollapsedNodeView),
  frame: memo(FrameNodeView),
  head: memo(HeadNodeView),
};

// ---- edges ----

export interface RouteData extends Record<string, unknown> {
  points: Pt[];
  kind: "data" | "control" | "reference";
  line: EdgeLine;
  tone: Tone | null;
  label: string | null;
  /** Free spot for the label. It sits on top of the nodes, on a canvas-coloured backing. */
  labelRect?: Rect | null;
  /** Place of the tone mark, chosen with the word so that no other edge passes within 10 px. */
  markRect?: Rect | null;
  dims: string[];
  dim?: boolean;
  /** Keys of the payload edges this drawn edge stands for. */
  keys?: string[];
  /** Animated flow, off by default and never under reduced motion. */
  animate?: boolean;
}
export type RouteEdge = Edge<RouteData, "route">;

/** Names of the rows an edge carries before and after it: the sources and the targets of its links. */
export function edgeFlow(edge: EdgeView | undefined): { before: string[]; after: string[] } {
  const name = (id: string) => id.slice(id.lastIndexOf("#") + 1);
  const before: string[] = [];
  const after: string[] = [];
  for (const k of edge?.links ?? []) {
    if (!before.includes(name(k.source))) before.push(name(k.source));
    if (k.target && !after.includes(name(k.target))) after.push(name(k.target));
  }
  return { before, after };
}

/** The short hover label of an edge: the dimensions before and after it. Empty when it carries no links. */
export function edgeHoverText(payload: ViewPayload, keys: readonly string[]): string {
  const edges = keys.map((k) => (payload.edges ?? []).find((e) => e.key === k)).filter((e): e is EdgeView => !!e);
  const before: string[] = [];
  const after: string[] = [];
  for (const e of edges) {
    const f = edgeFlow(e);
    for (const n of f.before) if (!before.includes(n)) before.push(n);
    for (const n of f.after) if (!after.includes(n)) after.push(n);
  }
  if (before.length === 0 && after.length === 0) return "";
  const same = before.length === after.length && before.every((n, i) => n === after[i]);
  return same ? before.join(" ") : `${before.join(" ")} \u2192 ${after.join(" ") || "\u2205"}`;
}

/** A tracked link: from row to row, single or double by channel. */
export interface LinkData extends Record<string, unknown> {
  points: Pt[];
  cubic: boolean;
  channel: ChannelNo;
  fromRow: boolean;
  toRow: boolean;
  links: string[];
  /** The payload edge the link crosses. Selecting the wire selects it. */
  edgeKey: string;
}
export type LinkEdge = Edge<LinkData, "link">;

function LinkEdgeView({ id, data, selected }: EdgeProps<LinkEdge>) {
  if (!data || data.points.length < 2) return null;
  const p = data.points;
  const path = roundedPath(p, WIRE_RADIUS, 5);
  const structure = structureOf(data.channel);
  const first = p[0];
  const last = p[p.length - 1];
  return (
    <g className={`dn-link dn-ch${data.channel} dn-${structure}${selected ? " dn-link-selected" : ""}`}>
      {structure === "double" ? <path className="dn-link-casing" d={path} fill="none" /> : null}
      <BaseEdge id={id} path={path} className="dn-link-line" interactionWidth={10} />
      {data.fromRow ? <circle className="dn-port-dot" cx={first.x} cy={first.y} r={3} /> : null}
      {data.toRow ? <circle className="dn-port-dot" cx={last.x} cy={last.y} r={3} /> : null}
    </g>
  );
}

/** Small mark at the middle of an edge with a tone. Shape first, colour second. */
function ToneMark({ tone, at }: { tone: Tone; at: Pt }) {
  let glyph: React.ReactNode = null;
  if (tone === "fail") glyph = <path d="M-3.2 -3.2 L3.2 3.2 M3.2 -3.2 L-3.2 3.2" />;
  else if (tone === "warn") glyph = <path d="M0 -4 L4.2 3.2 H-4.2 Z" />;
  else if (tone === "ok") glyph = <path d="M-3.4 0.2 L-1 2.8 L3.6 -2.8" />;
  else return null;
  return (
    <g className={`dn-tone-mark dn-tone-mark-${tone}`} transform={`translate(${at.x} ${at.y})`}>
      <circle r="7" />
      {glyph}
    </g>
  );
}

function RouteEdgeView({ id, data, selected, interactionWidth }: EdgeProps<RouteEdge>) {
  const { payload, face, themeName, notes } = useViewer();
  const [hover, setHover] = useState(false);
  const d = data;
  if (!d || d.points.length < 2) return null;
  // Hover shows a short label: the dimensions before and after, or the index signature in the math theme.
  const keys = d.keys ?? [id];
  const first = (payload.edges ?? []).find((e) => e.key === keys[0]);
  // A note on the edge shows the note mark beside its middle, the text in its tooltip (part B's list, item 9).
  const note = keys.map((k) => notes[k]).find((x) => !!x);
  const noteAt = note ? labelPoint(d.points) : null;
  const signature = face === "notation" && first?.notation && artKey(first.notation, themeName) ? first.notation : null;
  const hoverText = hover && !signature ? edgeHoverText(payload, keys) : "";
  const hoverAt = hover ? labelPoint(d.points) : null;
  const arrow = arrowAt(d.points);
  const path = roundedPath(d.points, WIRE_RADIUS, 5);
  const label = d.label;
  // A dependency (control edge) always shows its label. Other edges show it when they have one.
  const placed = d.labelRect as (Rect & { text?: string; full?: string; truncated?: boolean; hidden?: boolean }) | null | undefined;
  const spot = label && !placed?.hidden ? (placed ?? placeLabel(d.points, labelWidth(label), [])) : null;
  const shownLabel = placed?.text ?? label;
  const cls = [
    "dn-edge",
    `dn-edge-${d.kind}`,
    `dn-line-${d.line}`,
    d.tone ? `dn-etone-${d.tone}` : "",
    selected ? "dn-edge-selected" : "",
    d.dim ? "dn-dim" : "",
    d.animate ? "dn-flowing" : "",
  ].join(" ");
  const mark = d.tone ? (d.markRect ? { x: d.markRect.x + d.markRect.w / 2, y: d.markRect.y + d.markRect.h / 2 } : labelPoint(d.points)) : null;
  return (
    <g className={cls} onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}>
      {selected ? <path className="dn-edge-halo" d={path} fill="none" /> : null}
      {d.line === "double" ? <path className="dn-edge-casing" d={path} fill="none" /> : null}
      <BaseEdge id={id} path={path} className="dn-edge-line" interactionWidth={interactionWidth ?? 12} />
      {arrow ? (
        <path
          className={`dn-arrow${d.kind === "control" ? " dn-arrow-open" : ""}`}
          d={d.kind === "control" ? "M0.5,0 L-8,-4.2 L-8,4.2 Z" : "M0,0 L-7,-3.4 L-7,3.4 Z"}
          transform={`translate(${arrow.x} ${arrow.y}) rotate(${arrow.angle})`}
        />
      ) : null}
      {d.tone && mark ? <ToneMark tone={d.tone} at={mark} /> : null}
      {d.animate ? <path className="dn-flow-dots" d={path} fill="none" aria-hidden="true" /> : null}
      {hover && hoverAt && (hoverText || signature) ? (
        <EdgeLabelRenderer>
          <div className="dn-edge-hover" role="tooltip" style={{ transform: `translate(-50%, -120%) translate(${hoverAt.x}px, ${hoverAt.y}px)` }}>
            {signature ? <ArtView art={signature} className="dn-edge-sig" /> : hoverText}
          </div>
        </EdgeLabelRenderer>
      ) : null}
      {note && noteAt ? (
        <EdgeLabelRenderer>
          <div className="dn-edge-note dn-note-mark" title={note} style={{ transform: `translate(6px, 4px) translate(${noteAt.x}px, ${noteAt.y}px)` }}>
            note
          </div>
        </EdgeLabelRenderer>
      ) : null}
      {label && spot ? (
        <EdgeLabelRenderer>
          <div
            className={`dn-edge-label dn-edge-label-${d.kind}${d.dim ? " dn-dim" : ""}${selected ? " dn-edge-label-selected" : ""}`}
            title={placed?.truncated ? placed.full : undefined}
            style={{ transform: `translate(-50%, -50%) translate(${spot.x + spot.w / 2}px, ${spot.y + spot.h / 2}px)` }}
          >
            {shownLabel}
          </div>
        </EdgeLabelRenderer>
      ) : null}
    </g>
  );
}

export const edgeTypes = { route: memo(RouteEdgeView), link: memo(LinkEdgeView) };
