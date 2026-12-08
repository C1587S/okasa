import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type {
  DiffView,
  LevelView,
  Art,
  Badge,
  ChangeView,
  CheckView,
  Columns,
  ConfigRefView,
  DimView,
  EdgeView,
  ForceOptions,
  ForceState,
  GroupSummary,
  GroupView,
  IconView,
  LineView,
  LinkView,
  MotionStep,
  MarkTokens,
  NodeTypeView,
  NodeView,
  PackView,
  PlanView,
  PreviewLine,
  PreviewTable,
  PreviewView,
  RunField,
  RunLine,
  RunNote,
  RunTask,
  RunView,
  RadiusTokens,
  RoleTokens,
  Row,
  RowView,
  Section,
  SpaceTokens,
  StrokeTokens,
  ThemeTokens,
  TrackView,
  TypeTokens,
  UiState,
  ViewOptions,
  ViewPayload,
  ViewState,
  Viewport,
} from "../src/payload";

/**
 * The TypeScript types must mirror `payload.py` (payload 0.3, view state 0.3) field for field.
 * Each sample below is a `Required<T>`: the compiler fails when a field of the type is missing or
 * unknown. The test then compares the sample keys with the properties of the JSON Schemas that
 * Python exports. A contract change on either side fails here, not in a browser.
 */
type Schema = { $defs: Record<string, { properties: Record<string, unknown> }>; properties: Record<string, unknown> };
const read = (name: string) => JSON.parse(readFileSync(resolve(process.cwd(), `../docs/schemas/${name}`), "utf8")) as Schema;
const schema = read("view-payload.schema.json");
const stateSchema = read("view-state.schema.json");

const art = { name: "", assets: { "*": "" }, width: 0, height: 0 } satisfies Required<Art>;
const dim = { name: "", size: null, role: "", shade: 0, label: null, symbol: null, origin: "unknown", chunks: null, size_source: null, ragged_over: [] } satisfies Required<DimView>;
const change = { dim: "", kind: "", into: null, source: [], starts: false, ends: false, overlap: false, decided_by: null } satisfies Required<ChangeView>;
const check = { label: "", status: "ok", node: null, detail: null, key: null } satisfies Required<CheckView>;
const row = { key: null, value: "", mono: false, copyable: false, tone: null } satisfies Required<Row>;
const badge = { text: "", tone: "neutral", title: null } satisfies Required<Badge>;
const section = { id: "", title: "", kind: "rows", rows: [], dims: [], changes: [], checks: [], text: null, art: null } satisfies Required<Section>;
const force = { seed: 1, charge: -900, link: 120, collide: 1, frozen: false } satisfies Required<ForceOptions>;
const state = {
  version: "0.3", selected: null, collapsed: null, hidden: null, viewport: null, arrange: null, direction: null, force: null,
  positions: null, tracks: null, marks: null, notes: null, theme: null, icons: null, detail: null, face: null, layers: null, ui: null,
} satisfies Required<ViewState>;

const samples: Record<string, object> = {
  Art: art,
  Badge: badge,
  ChangeView: change,
  CheckView: check,
  Columns: { full: ["name"], minimal: ["name"] } satisfies Required<Columns>,
  ConfigRefView: { file: "", key: "", line: null, value: null, dim: null, argument: false } satisfies Required<ConfigRefView>,
  DiffView: { a: "", b: "", key: "", only_in_a: [] } satisfies Required<DiffView>,
  DimView: dim,
  LevelView: { id: "D1", label: "" } satisfies Required<LevelView>,
  EdgeView: {
    key: "", source: "", target: "", kind: "data", port: null, label: null, dims: [], links: [], notation: null, dependency: null,
    line: "solid", tone: null, variant: null, sections: [],
  } satisfies Required<EdgeView>,
  ForceOptions: force,
  ForceState: force satisfies Required<ForceState>,
  GroupSummary: { nodes: 0, dims: [], status: null, steps: 0 } satisfies Required<GroupSummary>,
  GroupView: {
    id: "", kind: "", label: "", sublabel: null, tag: null, members: [], parent: null, default: null, collapsed: false,
    summary: {}, badges: [], sections: [], function: null, levels: [],
  } satisfies Required<GroupView>,
  IconView: { ref: "", art: {} } satisfies Required<IconView>,
  LineView: { text: "", art: null } satisfies Required<LineView>,
  LinkView: { id: "", kind: "pass", source: "", target: null } satisfies Required<LinkView>,
  MarkTokens: { m1: "", m2: "", m3: "", m4: "" } satisfies Required<MarkTokens>,
  NodeTypeView: { name: "", label: "", shape: "card", description: null } satisfies Required<NodeTypeView>,
  NodeView: {
    id: "", kind: "data", type: null, concept: null, label: "", short: null, description: null, shape: "card", glyph: null,
    block: null, icon: null, notation: null, symbol: null, face: [], badges: [], rows: [], dims: null, input_dims: null,
    changes: [], couples: [], commutes: null, conditions: [], config: [], needs: [], caveats: [], checks: [], weights: null, status: null, parent: null, groups: [], rank: 0,
    variant: null, sections: [], number: null, level: null, function: null, diff: null, run: null, preview: null,
  } satisfies Required<NodeView>,
  PreviewLine: { values: [], first: "", last: "", low: "", high: "", nan: 0, stride: 1, total: 0 } satisfies Required<PreviewLine>,
  PreviewRow: { label: "", cells: [] },
  PreviewTable: { head: "", corner: "", columns: [], rows: [] } satisfies Required<PreviewTable>,
  PreviewView: { title: "", synthetic: false, units: null, line: null, table: null, message: null } satisfies Required<PreviewView>,
  RunField: { label: "", value: "", note: null, unit: null, shape: null, copyable: false, ratio: null, percent: null, over: false } satisfies Required<RunField>,
  RunLine: { shape: null, text: "", status: false } satisfies Required<RunLine>,
  RunNote: { key: "", value: "" } satisfies Required<RunNote>,
  RunTask: { count: 0, state: "", ids: null } satisfies Required<RunTask>,
  RunView: { badge: [], fields: [], tasks: [], notes: [], synthetic: false, not_stored: null, stored_on_request: null } satisfies Required<RunView>,
  PackView: { id: "", name: "", license: "" } satisfies Required<PackView>,
  PlanView: { adapter: null, follows: null, entry: null, inspect: false } satisfies Required<PlanView>,
  RadiusTokens: { card: 0, chip: 0, panel: 0, group: 0 } satisfies Required<RadiusTokens>,
  RoleTokens: { color: "", shades: [], dash: "", initial: "" } satisfies Required<RoleTokens>,
  Row: row,
  RowView: {
    id: "", node: "", name: "", kind: "dim", label: null, symbol: null, size: null, dtype: null, role: null, shade: 0, labels: null,
    change: "pass", origin: "", size_source: null,
  } satisfies Required<RowView>,
  Section: section,
  SpaceTokens: { unit: 0, pad: 0, row: 0 } satisfies Required<SpaceTokens>,
  StrokeTokens: {
    hair: 0, outline: 0, edge: 0, op: 0, lane: 0, track: 0, track_bar: 0, select: 0, mark: 0,
  } satisfies Required<StrokeTokens>,
  ThemeTokens: {
    family: "paper", face: "card", description: "", role_hue: true, colors: {}, status: {}, marks: { m1: "", m2: "", m3: "", m4: "" },
    fonts: {}, type: {}, strokes: { hair: 0, outline: 0, edge: 0, op: 0, lane: 0, track: 0, track_bar: 0, select: 0, mark: 0 },
    radius: { card: 0, chip: 0, panel: 0, group: 0 }, space: { unit: 0, pad: 0, row: 0 }, roles: {}, min_size: 11,
  } satisfies Required<ThemeTokens>,
  MotionStep: { node: "", kind: "start", links: [], end: false, group: null, members: [], chosen: null } satisfies Required<MotionStep>,
  TrackView: {
    id: "", kind: "dim", name: "", label: "", role: null, rows: [], links: [], edges: [], nodes: [], starts: [], ends: [], summary: "", motion: [],
  } satisfies Required<TrackView>,
  TypeTokens: { title: "sans", label: "sans", name: "mono", number: "mono" } satisfies Required<TypeTokens>,
  UiState: { legend: null, inspector: null, view: null } satisfies Required<UiState>,
  ViewOptions: {
    direction: "LR", face: "card", theme: "paper", icons: null, detail: "full", arrange: "layered", force, columns: {},
    minimap: true, inspector: true, layers: false,
  } satisfies Required<ViewOptions>,
  ViewState: state,
  Viewport: { x: 0, y: 0, zoom: 1 } satisfies Required<Viewport>,
};

const root: Required<ViewPayload> = {
  payload_version: "0.3", generator: "", kind: "flow", id: "", title: "", subtitle: null, mode: "concept", plan: null, schematic: true,
  caveats: [], badges: [], figure: null, figure_layout: null, watch: false, dims: [], nodes: [], edges: [], groups: [], tracks: [], checks: [],
  node_types: [], sections: [], assets: {}, themes: {}, packs: [], levels: [], diff: null, options: {}, state: {},
};

const keys = (o: object) => Object.keys(o).sort();

describe("the types mirror the JSON Schema of payload.py", () => {
  const defs = Object.keys(schema.$defs).sort();

  it("has a sample for every definition and no extra one", () => {
    expect(Object.keys(samples).sort()).toEqual(defs);
  });

  it.each(defs)("%s has the same fields as the schema", (name) => {
    expect(keys(samples[name])).toEqual(keys(schema.$defs[name].properties));
  });

  it("ViewPayload has the same fields as the schema", () => {
    expect(keys(root)).toEqual(keys(schema.properties));
  });

  it("ViewState has the same fields as the view state schema", () => {
    expect(keys(state)).toEqual(keys(stateSchema.properties));
  });

  it("every property of every 0.3 fixture is a property of the schema", () => {
    const fixtures = import.meta.glob("../../tests/fixtures/view-0.3/*.payload.json", { eager: true, import: "default" }) as Record<string, ViewPayload>;
    expect(Object.keys(fixtures).length).toBeGreaterThan(0);
    const extra = (o: object, def: string) => Object.keys(o).filter((k) => !(k in schema.$defs[def].properties));
    for (const p of Object.values(fixtures)) {
      expect(p.payload_version).toBe("0.3");
      expect(Object.keys(p).filter((k) => !(k in schema.properties))).toEqual([]);
      if (p.plan) expect(extra(p.plan, "PlanView")).toEqual([]);
      for (const d of p.dims ?? []) expect(extra(d, "DimView")).toEqual([]);
      for (const n of p.nodes ?? []) {
        expect(extra(n, "NodeView")).toEqual([]);
        for (const r of n.rows ?? []) expect(extra(r, "RowView")).toEqual([]);
      }
      for (const e of p.edges ?? []) {
        expect(extra(e, "EdgeView")).toEqual([]);
        for (const k of e.links ?? []) expect(extra(k, "LinkView")).toEqual([]);
      }
      for (const g of p.groups ?? []) expect(extra(g, "GroupView")).toEqual([]);
      for (const t of p.tracks ?? []) expect(extra(t, "TrackView")).toEqual([]);
      for (const t of Object.values(p.themes ?? {})) expect(extra(t, "ThemeTokens")).toEqual([]);
      expect(extra(p.options ?? {}, "ViewOptions")).toEqual([]);
      expect(extra(p.state ?? {}, "ViewState")).toEqual([]);
    }
  });
});
