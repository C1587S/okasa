/**
 * Types of the view payload 0.3 and the view state 0.3. They mirror `src/okasa/view/payload.py`.
 * `tests/schema.test.ts` checks them against `docs/schemas/view-payload.schema.json`.
 * A field with a default in Python is optional here. Python always writes it.
 * Every string in a payload is hostile. Render it as a React text node only.
 */

/**
 * The payload version this viewer reads. `scripts/postbuild.mjs` writes it into `manifest.json`, and Python
 * reads it there to decide which payload a page carries.
 */
export const PAYLOAD_VERSION = "0.3";

export type Shape =
  | "rect"
  | "card"
  | "pill"
  | "circle"
  | "diamond"
  | "hexagon"
  | "cylinder"
  | "stack"
  | "document"
  | "folder"
  | "chip"
  | "frame";

export const SHAPES: readonly Shape[] = [
  "rect",
  "card",
  "pill",
  "circle",
  "diamond",
  "hexagon",
  "cylinder",
  "stack",
  "document",
  "folder",
  "chip",
  "frame",
];

export type Status = "ok" | "warn" | "fail" | "unknown";
export type Tone = "neutral" | "info" | "ok" | "warn" | "fail" | "unknown";
export type Direction = "LR" | "TB";
/** How a node is drawn. `table` and `tui` are native, `notation` embeds art. `compact` and `block` are v0.2 viewer faces. */
export type Face = "card" | "table" | "notation" | "tui" | "compact" | "block";
export type Detail = "full" | "minimal";
export type EdgeLine = "solid" | "dashed" | "dotted" | "double";
export type DimOrigin = "declared" | "flow" | "bound" | "propagated" | "derived" | "unknown";
/** A key of `ViewPayload.themes`, for example `paper`, `schema` or `terminal-tui`. */
export type ThemeName = string;
/** Key of an art asset that suits every theme: the drawing paints with `currentColor`. */
export const ANY_THEME = "*";
export type Mark = "m1" | "m2" | "m3" | "m4";
export type RowChange = "source" | "pass" | "introduce" | "rename" | "contract" | "reduce" | "select" | "unknown";
export type LinkKind = "pass" | "rename" | "contract" | "reduce" | "select" | "unknown";
export type TrackKind = "dim" | "var" | "labels" | "config";
export type RowField = "name" | "label" | "symbol" | "size" | "dtype" | "role" | "change" | "origin" | "labels";
export type Family = "paper" | "schema" | "math" | "terminal";
export type Preset = "sans" | "mono" | "math";

export interface DimView {
  name: string;
  size?: number | null;
  role?: string;
  shade?: number;
  label?: string | null;
  symbol?: string | null;
  origin?: DimOrigin;
  chunks?: number | null;
  /** Where documentation states the size, for example `README.md:110`, while the size is that one. Else `null`. */
  size_source?: string | null;
  /** Names of the dimensions this one is ragged over. Empty when it is not ragged. */
  ragged_over?: string[];
}

/** Deprecated in 0.3: tracking reads `tracks`. Kept for the inspector. */
export interface ChangeView {
  dim: string;
  kind: string;
  into?: string | null;
  source?: string[];
  /** The dimension does not exist before the operation. */
  starts?: boolean;
  /** The dimension is gone after the operation. */
  ends?: boolean;
  /** For a contraction: one cell may fall into two targets, as overlapping windows do. */
  overlap?: boolean;
  /** For a select: the id of the array whose values decide the labels kept. `null` when the config names them. */
  decided_by?: string | null;
}

export interface CheckView {
  label: string;
  status?: Status;
  node?: string | null;
  detail?: string | null;
  /** The config key the check concerns. */
  key?: string | null;
}

/**
 * A drawing made by Python. `assets` maps a carried theme to a key of `ViewPayload.assets`.
 * Art that paints with `currentColor` has the one key `*` (`ANY_THEME`) and suits every theme.
 */
export interface Art {
  name: string;
  assets: Record<string, string>;
  width: number;
  height: number;
}

export interface Row {
  key?: string | null;
  value: string;
  mono?: boolean;
  copyable?: boolean;
  tone?: Tone | null;
}

export interface Badge {
  text: string;
  tone?: Tone;
  title?: string | null;
}

export type SectionKind = "rows" | "dims" | "changes" | "checks" | "text" | "code" | "art";

export interface Section {
  id: string;
  title: string;
  kind?: SectionKind;
  rows?: Row[];
  dims?: DimView[];
  changes?: ChangeView[];
  checks?: CheckView[];
  text?: string | null;
  art?: Art | null;
}

/** One row of a node. Handles are `in:<id>` and `out:<id>`. */
export interface RowView {
  /** `<node id>#<name>`. In a variant set `<variant>/<node id>#<name>`. */
  id: string;
  /** Id of the node that holds the row. */
  node: string;
  name: string;
  kind: "dim" | "var";
  label?: string | null;
  symbol?: string | null;
  /** Dimensions only. `null` prints `?`. */
  size?: number | null;
  dtype?: string | null;
  role?: string | null;
  shade?: number;
  labels?: string[] | null;
  change?: RowChange;
  origin?: string;
  /** Dimensions only. Where documentation states the size, as `DimView.size_source`. */
  size_source?: string | null;
}

/** One row crossing one edge. The edge that lists it is its edge. */
export interface LinkView {
  id: string;
  kind: LinkKind;
  source: string;
  /** `null`: the row does not continue past the target. */
  target?: string | null;
}

/** A track. Every field holds ids. The viewer highlights exactly these ids and never walks lineage. */
export interface TrackView {
  id: string;
  kind: TrackKind;
  name: string;
  label: string;
  role?: string | null;
  rows?: string[];
  links?: string[];
  edges?: string[];
  nodes?: string[];
  starts?: string[];
  ends?: string[];
  summary?: string;
  /** Optional in 0.3. The stages of the trace motion. A stage holds the stops reached at the same depth: they have no order between them. The viewer plays a track from it and never walks links. */
  motion?: MotionStep[][];
}

/** One stop of a trace motion. `start`, or the kind of the link that arrives. */
export interface MotionStep {
  node: string;
  kind: "start" | LinkKind;
  /** The links the marker travels to reach the stop, in order. Empty for a start. */
  links?: string[];
  /** The path stops here. */
  end?: boolean;
  /** Id of the `one_of` group when the stop stands for its members: a run takes one of them. */
  group?: string | null;
  /** The members of the group that the track enters, in flow order. */
  members?: string[];
  /** The member that the document chose. `node` is then that member. */
  chosen?: string | null;
}

/** The icon of a node: carried pack id to asset key. Icons paint with `currentColor`. */
export interface IconView {
  ref: string;
  art?: Record<string, string>;
}

/** One config key that produced a node. An `argument` prints as `call: <key>`. */
export interface ConfigRefView {
  file: string;
  key: string;
  line?: number | null;
  value?: string | null;
  dim?: string | null;
  argument?: boolean;
}

/** One printed line. `art` is the typeset line when `text` is notation, else `null`. */
export interface LineView {
  text: string;
  art?: Art | null;
}

export interface PackView {
  id: string;
  name: string;
  license: string;
}

export interface NodeView {
  id: string;
  kind: "data" | "op" | "external";
  type?: string | null;
  concept?: string | null;
  label: string;
  short?: string | null;
  description?: string | null;
  shape?: Shape;
  glyph?: Art | null;
  block?: Art | null;
  icon?: IconView | null;
  /** The typeset object of a data node, or the operator symbol of an operation. */
  notation?: Art | null;
  symbol?: string | null;
  face?: Row[];
  badges?: Badge[];
  rows?: RowView[];
  dims?: DimView[] | null;
  /** Deprecated in 0.3. Kept for the inspector, not read for tracking. */
  input_dims?: DimView[] | null;
  /** Deprecated in 0.3. Kept for the inspector, not read for tracking. */
  changes?: ChangeView[];
  /** For an opaque operation: the dimensions it couples. Shown as text by the payload sections. */
  couples?: string[];
  /** For an operation: whether it commutes with a weighted sum. `null` when the spec declares nothing. */
  commutes?: "yes" | "no" | "when" | "unknown" | null;
  /** Ids of the conditions under which it commutes. */
  conditions?: string[];
  config?: ConfigRefView[];
  needs?: LineView[];
  caveats?: string[];
  checks?: CheckView[];
  /** The weights line, for example `per_source · Σ over GID_1 = 1 for each hierid`. */
  weights?: string | null;
  status?: Status | null;
  parent?: string | null;
  groups?: string[];
  rank?: number;
  variant?: string | null;
  sections?: Section[];
  /** Plan step number, for example `2.2`. */
  number?: string | null;
  /** Processing level of the node (layer bands). */
  level?: Level | null;
  /** The function group the node belongs to, for example `2.0`. */
  function?: string | null;
  /** In a diff figure: the kinds of change from run A (`config`, `shape`, `new`), else null. */
  diff?: string[] | null;
  /** The Slurm record and notes of the step: the badge under the card and the Run section. */
  run?: RunView | null;
  /** The data preview of the inspector. */
  preview?: PreviewView | null;
}

/** One line of the badge under a node card. Numbers lines (`status` false) are hidden at minimal detail. */
export interface RunLine {
  shape?: "fail" | "warn" | null;
  text: string;
  status?: boolean;
}

/** One label and value of the Run section. Python formats every string. */
export interface RunField {
  label: string;
  value: string;
  note?: string | null;
  unit?: string | null;
  shape?: "fail" | "warn" | null;
  copyable?: boolean;
  /** Memory used over requested, when both are known. */
  ratio?: number | null;
  /** The ratio as Python formats it, for example `6 %`. */
  percent?: string | null;
  /** True when the ratio is above 1. */
  over?: boolean;
}

export interface RunTask {
  count: number;
  state: string;
  ids?: string | null;
}

export interface RunNote {
  key: string;
  value: string;
}

/** The Slurm record and the notes of a step, as strings. */
export interface RunView {
  badge?: RunLine[];
  fields?: RunField[];
  tasks?: RunTask[];
  notes?: RunNote[];
  synthetic?: boolean;
  /** What the run did not keep. The last line of the Run section. */
  not_stored?: string | null;
  stored_on_request?: string | null;
}

export interface PreviewLine {
  values: (number | null)[];
  first: string;
  last: string;
  low: string;
  high: string;
  nan?: number;
  stride?: number;
  total?: number;
}

export interface PreviewTable {
  head?: string;
  corner?: string;
  columns: string[];
  rows: { label: string; cells: string[] }[];
}

/** The data preview of a node: a line, a head table, or a message. Inspect mode only. */
export interface PreviewView {
  title?: string;
  synthetic?: boolean;
  units?: string | null;
  line?: PreviewLine | null;
  table?: PreviewTable | null;
  message?: string | null;
}

export type Level = "D1" | "D2" | "D3";

export interface LevelView {
  id: Level;
  label: string;
}

export interface DiffView {
  a: string;
  b: string;
  /** The key line under the title. */
  key: string;
  only_in_a?: string[];
}

export interface EdgeView {
  key: string;
  source: string;
  target: string;
  kind?: "data" | "control" | "reference";
  port?: string | null;
  label?: string | null;
  dims?: string[];
  links?: LinkView[];
  /** The index signature of an edge out of an operation, typeset. */
  notation?: Art | null;
  /** Plain text label of a scheduler condition. It carries no style. */
  dependency?: string | null;
  /** How the line is drawn. */
  line?: EdgeLine;
  tone?: Tone | null;
  variant?: string | null;
  sections?: Section[];
}

export interface GroupSummary {
  nodes?: number;
  dims?: DimView[];
  status?: Status | null;
  /** Number of plan steps inside. A folded function group prints it as `4 steps`. */
  steps?: number;
}

export interface GroupView {
  id: string;
  kind: string;
  label: string;
  sublabel?: string | null;
  tag?: string | null;
  members?: string[];
  parent?: string | null;
  default?: string | null;
  collapsed?: boolean;
  summary?: GroupSummary;
  badges?: Badge[];
  sections?: Section[];
  /** The function number the group stands for, for example `2.0`. */
  function?: string | null;
  /** Levels of the nodes inside, in order. */
  levels?: Level[];
}

export interface NodeTypeView {
  name: string;
  label: string;
  shape?: Shape;
  description?: string | null;
}

export interface RoleTokens {
  color: string;
  shades?: string[];
  dash?: string;
  initial?: string;
}

export interface MarkTokens {
  m1: string;
  m2: string;
  m3: string;
  m4: string;
}

export interface TypeTokens {
  title?: Preset;
  label?: Preset;
  name?: Preset;
  number?: Preset;
}

export interface StrokeTokens {
  hair: number;
  outline: number;
  edge: number;
  op: number;
  lane: number;
  track: number;
  track_bar: number;
  select: number;
  mark: number;
}

export interface RadiusTokens {
  card: number;
  chip: number;
  panel: number;
  group: number;
}

export interface SpaceTokens {
  unit: number;
  pad: number;
  row: number;
}

export interface ThemeTokens {
  family?: Family;
  /** The face the theme draws nodes with. */
  face?: Face;
  description?: string;
  role_hue?: boolean;
  colors: Record<string, string>;
  status: Record<string, string>;
  marks: MarkTokens;
  /** `sans`, `mono` and `math`. */
  fonts: Record<string, string>;
  type?: TypeTokens;
  strokes: StrokeTokens;
  radius: RadiusTokens;
  space: SpaceTokens;
  roles: Record<string, RoleTokens>;
  /** Smallest text size in px. Default 11. */
  min_size?: number;
}

export interface Viewport {
  x: number;
  y: number;
  zoom: number;
}

/** Live arrangement of the canvas. */
export type Arrange = "layered" | "force" | "radial" | "manual";

/** Parameters of the force arrangement, as `ViewOptions.force`. The seed feeds the random source of the simulation. */
export interface ForceOptions {
  seed?: number;
  /** Many-body strength. Negative repels. */
  charge?: number;
  /** Link distance in canvas units. */
  link?: number;
  /** Collision radius as a multiple of the half size of a node. 0 switches it off. */
  collide?: number;
  /** A frozen simulation does not run again after the first rest. */
  frozen?: boolean;
}

/** Complete force parameters, as the simulation uses them. */
export type ForceParams = Required<ForceOptions>;

/** Force parameters a reader changed. The viewer writes numbers only. */
export type ForceState = Partial<ForceParams>;

/** Row fields a native face prints, per detail level. */
export interface Columns {
  full?: RowField[];
  minimal?: RowField[];
}

/** Panel state, as in the 0.2 hash. */
export interface UiState {
  legend?: boolean | null;
  inspector?: boolean | null;
  view?: "graph" | "figure" | null;
}

/** View state 0.3. Every key is optional. `null` clears a key when it is applied. */
export interface ViewState {
  /** `"0.3"`. A state without it is 0.2 and is migrated. */
  version?: "0.3" | null;
  /** A node id, group id, edge key or row id. */
  selected?: string | null;
  collapsed?: string[] | null;
  /** Hidden nodes. Each hides every node downstream of it. */
  hidden?: string[] | null;
  viewport?: Viewport | null;
  arrange?: Arrange | null;
  direction?: Direction | null;
  force?: ForceState | null;
  /** Node id to `[x, y]`: the top left corner in canvas units at zoom 1. A collapsed group may be pinned under its id. */
  positions?: Record<string, [number, number]> | null;
  /** Up to four track ids in channel order. A dimension track is `dim:<name>`. */
  tracks?: string[] | null;
  marks?: Record<string, Mark> | null;
  /** At most 500 notes of 1,000 characters. */
  notes?: Record<string, string> | null;
  /** A carried theme. `light` is read as `paper`. */
  theme?: ThemeName | null;
  icons?: string | null;
  detail?: Detail | null;
  face?: Face | null;
  /** Draw layer bands by processing level. */
  layers?: boolean | null;
  ui?: UiState | null;
}

/** @deprecated The 0.2 viewer source imports this name. Use `ViewState`. */
export type ViewState03 = ViewState;

export interface ViewOptions {
  direction?: Direction;
  /** By default the face of the opening theme. */
  face?: Face;
  /** A key of `ViewPayload.themes`. */
  theme?: ThemeName;
  /** A carried pack id, or `null` when no pack is carried. */
  icons?: string | null;
  detail?: Detail;
  arrange?: Arrange;
  force?: ForceOptions;
  columns?: Columns;
  minimap?: boolean;
  inspector?: boolean;
  /** Open with layer bands. Needs `ViewPayload.levels`. */
  layers?: boolean;
}

/** @deprecated The 0.2 viewer source imports this name. Use `ViewOptions`. */
export type ViewOptions03 = ViewOptions;

/** The document is the plan of a config file, read by an adapter. Nothing was run. */
export interface PlanView {
  /** Name of the adapter, for example `cil_regionalization`. */
  adapter?: string | null;
  /** The upstream schema the adapter follows, as `repo@sha`. */
  follows?: string | null;
  /** The function that takes the call arguments, or `null`. */
  entry?: string | null;
  /** True when the adapter read file metadata (`--inspect`). */
  inspect?: boolean;
}

export interface ViewPayload {
  payload_version: string;
  generator?: string;
  kind?: "flow" | "variants";
  id: string;
  title: string;
  subtitle?: string | null;
  mode?: "concept" | "inspect";
  /** The plan an adapter made from a config, or `null` for any other document. */
  plan?: PlanView | null;
  schematic?: boolean;
  caveats?: string[];
  /** Badges of the document, shown in the header before the mode badges. */
  badges?: Badge[];
  /** The static figure of one okasa layout, in every carried theme. Its art keys point into `assets`. */
  figure?: Art | null;
  /** Name of the layout of `figure`, for example `hpc-plan`. */
  figure_layout?: string | null;
  /** True when `okasa ... --watch` writes the page: it polls `<page>.watch.js` and reloads. */
  watch?: boolean;
  dims?: DimView[];
  nodes?: NodeView[];
  edges?: EdgeView[];
  groups?: GroupView[];
  tracks?: TrackView[];
  checks?: CheckView[];
  node_types?: NodeTypeView[];
  sections?: Section[];
  assets?: Record<string, string>;
  themes?: Record<string, ThemeTokens>;
  packs?: PackView[];
  /** Processing levels the nodes use, for layer bands. Empty or absent: no bands. */
  levels?: LevelView[];
  /** Set in a diff figure. */
  diff?: DiffView | null;
  options?: ViewOptions;
  state?: ViewState;
}

export type VersionCheck = { ok: true } | { ok: false; message: string };

function majorMinor(v: unknown): string | null {
  if (typeof v !== "string") return null;
  const m = /^(\d+)\.(\d+)(?:\.|$)/.exec(v.trim());
  return m ? `${m[1]}.${m[2]}` : null;
}

/** The viewer reads only payloads with the same major.minor as `PAYLOAD_VERSION`. */
export function checkPayloadVersion(payload: unknown): VersionCheck {
  if (payload === null || typeof payload !== "object" || Array.isArray(payload)) {
    return { ok: false, message: "The view payload is not an object." };
  }
  const raw = (payload as { payload_version?: unknown }).payload_version;
  const mm = majorMinor(raw);
  if (mm === null) {
    return {
      ok: false,
      message: `The view payload has no valid payload_version. This viewer reads version ${PAYLOAD_VERSION}.`,
    };
  }
  if (mm !== PAYLOAD_VERSION) {
    return {
      ok: false,
      message: `This viewer reads payload version ${PAYLOAD_VERSION}. The payload has version ${String(raw)}. Update okasa or the viewer.`,
    };
  }
  return { ok: true };
}
