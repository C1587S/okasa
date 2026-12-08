import { DEFAULT_FORCE } from "./force";
import { initialCollapsed } from "./graph";
import type { Arrange, Detail, Face, ForceParams, Mark, ViewOptions, ViewPayload, ViewState } from "./payload";
import { VIEW_STATE_VERSION, compactState, mergeState, sanitizeState, statesEqual, type UiState } from "./state";
import { activeTheme } from "./tokens";

/** Fully resolved state. Every field has a value except `selected` and `viewport`. */
export interface ResolvedState extends ViewState {
  collapsed: string[];
  hidden: string[];
  selected: string | null;
  viewport: { x: number; y: number; zoom: number } | null;
  arrange: Arrange;
  direction: "LR" | "TB";
  force: ForceParams;
  positions: Record<string, [number, number]>;
  /** Open tracks in channel order, at most four. Only ids of `payload.tracks`. */
  tracks: string[];
  marks: Record<string, Mark>;
  notes: Record<string, string>;
  /** A face the reader or the opener fixed, or null: then the theme decides the face. */
  face: Face | null;
  /** A carried theme. */
  theme: string;
  /** A detail level the reader or the opener fixed, or null: then `options.detail`. */
  detail: Detail | null;
  /** Layer bands are on. */
  layers: boolean;
  /** A carried pack the reader or the opener chose, or null: then `options.icons`. */
  icons: string | null;
  /** Interface state. Not part of `ViewState`. */
  ui: UiState;
  /** The reader or the opener fixed the direction. The viewer then never picks one by itself. Not part of `ViewState`. */
  directionChosen: boolean;
  /** A line the page shows to say that something was left out, for example positions that did not fit in the URL. Not part of `ViewState`. */
  notice: string | null;
}

const DIM = "dim:";
/** The dimension name of the first `dim:` track. */
export function traceOf(tracks: readonly string[]): string | null {
  const t = tracks.find((x) => x.startsWith(DIM));
  return t ? t.slice(DIM.length) : null;
}

/** Track ids the payload carries. A state may only open these. */
function knownTracks(payload: ViewPayload, ids: readonly string[] | null | undefined): string[] {
  // A diff figure shows no track.
  if (payload.diff) return [];
  const known = new Set((payload.tracks ?? []).map((t) => t.id));
  const out: string[] = [];
  for (const id of ids ?? []) if (known.has(id) && !out.includes(id)) out.push(id);
  return out.slice(0, 4);
}

/** Marks on ids the payload knows. */
function knownMarks(payload: ViewPayload, marks: Record<string, Mark> | null | undefined): Record<string, Mark> {
  const known = new Set((payload.nodes ?? []).map((n) => n.id));
  const out: Record<string, Mark> = {};
  for (const [k, v] of Object.entries(marks ?? {})) if (known.has(k)) out[k] = v;
  return out;
}

/** Notes on nodes, groups and edges the payload knows. */
function knownNotes(payload: ViewPayload, notes: Record<string, string> | null | undefined): Record<string, string> {
  const known = new Set([...(payload.nodes ?? []).map((n) => n.id), ...(payload.groups ?? []).map((g) => g.id), ...(payload.edges ?? []).map((e) => e.key)]);
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(notes ?? {})) if (known.has(k)) out[k] = v;
  return out;
}

/** Hidden nodes the payload knows. */
function knownHidden(payload: ViewPayload, hidden: readonly string[] | null | undefined): string[] {
  const known = new Set((payload.nodes ?? []).map((n) => n.id));
  return [...new Set((hidden ?? []).filter((h) => known.has(h)))];
}

/** A carried pack id, or null. */
function knownPack(payload: ViewPayload, id: string | null | undefined): string | null {
  return id && (payload.packs ?? []).some((p) => p.id === id) ? id : null;
}

/** State of the viewer outside React. React reads it with `useSyncExternalStore`. */
export class ViewerStore {
  payload: ViewPayload;
  private state: ResolvedState;
  private listeners = new Set<() => void>();
  /** Called after a change that came from inside the viewer or from `setState`. */
  onChange: ((s: ResolvedState, prev: ResolvedState) => void) | null = null;

  /** True when the opener fixed the collapsed set (`state.collapsed` or a group with `collapsed: true`). */
  explicitCollapsed = false;
  /** The URL hash carried interface state. The viewer then keeps it as it is. */
  uiFromHash = false;

  constructor(payload: ViewPayload, override?: ViewState | null, ui?: Partial<UiState>) {
    this.payload = payload;
    this.state = ViewerStore.resolve(payload, override ?? null, ui);
    this.explicitCollapsed = ViewerStore.isExplicit(payload, override ?? null);
    this.uiFromHash = !!ui && Object.keys(ui).length > 0;
  }

  static isExplicit(payload: ViewPayload, override: ViewState | null): boolean {
    return (
      (override?.collapsed ?? payload.state?.collapsed) != null || (payload.groups ?? []).some((g) => g.collapsed === true)
    );
  }

  private static ids(payload: ViewPayload): Set<string> {
    const rows = (payload.nodes ?? []).flatMap((n) => (n.rows ?? []).map((r) => r.id));
    return new Set([...(payload.nodes ?? []).map((n) => n.id), ...(payload.groups ?? []).map((g) => g.id), ...(payload.edges ?? []).map((e) => e.key), ...rows]);
  }

  /** Positions of ids the payload knows. */
  private static knownPositions(payload: ViewPayload, positions: Record<string, [number, number]> | null | undefined): Record<string, [number, number]> {
    const known = new Set([...(payload.nodes ?? []).map((n) => n.id), ...(payload.groups ?? []).map((g) => g.id)]);
    const out: Record<string, [number, number]> = {};
    for (const [k, v] of Object.entries(positions ?? {})) if (known.has(k)) out[k] = v;
    return out;
  }

  static resolve(payload: ViewPayload, override: ViewState | null, ui?: Partial<UiState>): ResolvedState {
    const o: ViewOptions = payload.options ?? {};
    const base: ViewState = sanitizeState(payload.state ?? {});
    const merged = mergeState(base, override ? compactState(sanitizeState(override)) : {});
    const ids = ViewerStore.ids(payload);
    const selected = merged.selected && ids.has(merged.selected) ? merged.selected : null;
    const force: ForceParams = { ...DEFAULT_FORCE, ...sanitizeState({ force: o.force }).force, ...merged.force };
    const tracks = knownTracks(payload, merged.tracks);
    return {
      collapsed: initialCollapsed(payload, merged),
      hidden: knownHidden(payload, merged.hidden),
      selected,
      viewport: merged.viewport ?? null,
      arrange: merged.arrange ?? o.arrange ?? "layered",
      direction: merged.direction ?? o.direction ?? "LR",
      force,
      positions: ViewerStore.knownPositions(payload, merged.positions),
      tracks,
      marks: knownMarks(payload, merged.marks),
      notes: knownNotes(payload, merged.notes),
      icons: knownPack(payload, merged.icons),
      detail: merged.detail ?? null,
      layers: (merged.layers ?? o.layers ?? false) && (payload.levels ?? []).length > 0,
      face: merged.face ?? null,
      theme: activeTheme(payload, merged.theme),
      ui: { legend: ui?.legend ?? false, inspector: ui?.inspector ?? o.inspector !== false, view: ui?.view ?? "graph" },
      directionChosen: merged.direction != null,
      notice: null,
    };
  }

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };

  getSnapshot = (): ResolvedState => this.state;

  /**
   * The view state 0.3. The interface state is not in it. It is what the widget sends to Python.
   * Keys that hold their default are left out, except `version`, `selected`, `viewport`, `arrange`, `direction`, `collapsed` and `theme`.
   */
  getState(): ViewState {
    const s = this.state;
    const out: ViewState = {
      version: VIEW_STATE_VERSION,
      collapsed: [...s.collapsed],
      arrange: s.arrange,
      direction: s.direction,
      theme: s.theme,
    };
    if (s.face) out.face = s.face;
    out.selected = s.selected;
    out.viewport = s.viewport;
    if (s.hidden.length > 0) out.hidden = [...s.hidden];
    if (JSON.stringify(s.force) !== JSON.stringify(this.defaultForce())) out.force = { ...s.force };
    if (Object.keys(s.positions).length > 0) out.positions = { ...s.positions };
    if (s.tracks.length > 0) out.tracks = [...s.tracks];
    if (Object.keys(s.marks).length > 0) out.marks = { ...s.marks };
    if (Object.keys(s.notes).length > 0) out.notes = { ...s.notes };
    if (s.icons) out.icons = s.icons;
    if (s.detail) out.detail = s.detail;
    if (s.layers) out.layers = true;
    return out;
  }

  private defaultForce(): ForceParams {
    return { ...DEFAULT_FORCE, ...sanitizeState({ force: this.payload.options?.force }).force };
  }

  /** Open or close the legend and the inspector. */
  setUi(patch: Partial<UiState>): void {
    const next = { ...this.state.ui, ...patch };
    if (next.legend === this.state.ui.legend && next.inspector === this.state.ui.inspector && next.view === this.state.ui.view) return;
    const prev = this.state;
    this.state = { ...this.state, ui: next };
    for (const l of [...this.listeners]) l();
    this.onChange?.(this.state, prev);
  }

  /** Show or clear a line that says something was left out. It is not state: nothing is reported and nothing is stored. */
  setNotice(text: string | null): void {
    if (this.state.notice === text) return;
    this.state = { ...this.state, notice: text };
    for (const l of [...this.listeners]) l();
  }

  /** Apply a partial state. `null` resets a field to the payload default. Returns true when something changed. */
  setState(patch: Partial<ViewState>, silent = false): boolean {
    const clean = sanitizeState({ ...patch });
    const defaults = ViewerStore.resolve(this.payload, null);
    const next: ResolvedState = { ...this.state };
    const raw = patch as Record<string, unknown>;
    const own = (k: string) => Object.prototype.hasOwnProperty.call(raw, k) && raw[k] !== undefined;
    const has = (k: keyof ViewState) => own(k);
    // 0.2 keys of an old widget or hash: `trace` names one dimension, `face_style` is `face`.
    if (own("trace") && !own("tracks")) {
      const rest = this.state.tracks.filter((t) => !t.startsWith(DIM));
      next.tracks = raw.trace === null || !clean.tracks ? rest : knownTracks(this.payload, [...clean.tracks, ...rest]);
    }
    if (own("face_style") && !own("face")) next.face = raw.face_style === null ? null : (clean.face ?? this.state.face);
    if (has("collapsed")) next.collapsed = patch.collapsed === null ? defaults.collapsed : initialCollapsed(this.payload, { collapsed: clean.collapsed ?? [] });
    if (has("hidden")) next.hidden = patch.hidden === null ? [] : knownHidden(this.payload, clean.hidden);
    if (has("selected")) {
      const ids = ViewerStore.ids(this.payload);
      next.selected = patch.selected && ids.has(patch.selected) ? patch.selected : null;
    }
    if (has("viewport")) next.viewport = patch.viewport === null ? null : (clean.viewport ?? this.state.viewport);
    if (has("arrange")) next.arrange = patch.arrange === null ? defaults.arrange : (clean.arrange ?? this.state.arrange);
    if (has("direction")) {
      next.direction = patch.direction === null ? defaults.direction : (clean.direction ?? this.state.direction);
      next.directionChosen = patch.direction !== null && clean.direction !== undefined;
    }
    if (has("force")) next.force = patch.force === null ? defaults.force : { ...this.state.force, ...clean.force };
    if (has("positions")) next.positions = patch.positions === null ? {} : ViewerStore.knownPositions(this.payload, clean.positions);
    if (has("face")) next.face = patch.face === null ? null : (clean.face ?? this.state.face);
    if (has("theme")) next.theme = patch.theme === null ? defaults.theme : clean.theme ? activeTheme(this.payload, clean.theme) : this.state.theme;
    if (has("tracks")) next.tracks = patch.tracks === null ? [] : knownTracks(this.payload, clean.tracks);
    if (has("marks")) next.marks = patch.marks === null ? {} : knownMarks(this.payload, clean.marks);
    if (has("notes")) next.notes = patch.notes === null ? {} : knownNotes(this.payload, clean.notes);
    if (has("icons")) next.icons = patch.icons === null ? null : (knownPack(this.payload, clean.icons) ?? this.state.icons);
    if (has("layers")) next.layers = patch.layers === null ? defaults.layers : !!clean.layers && (this.payload.levels ?? []).length > 0;
    if (has("detail")) next.detail = patch.detail === null ? null : (clean.detail ?? this.state.detail);
    if (statesEqual(stripUi(next), stripUi(this.state)) && next.directionChosen === this.state.directionChosen) return false;
    const prev = this.state;
    this.state = next;
    for (const l of [...this.listeners]) l();
    if (!silent) this.onChange?.(next, prev);
    return true;
  }

  /** Open a track, or close it when it is open. At most four. Returns false when a fifth was refused or the id is unknown. */
  toggleTrack(id: string): boolean {
    if (this.payload.diff) return false;
    const cur = this.state.tracks;
    if (cur.includes(id)) {
      this.setState({ tracks: cur.filter((t) => t !== id) });
      return true;
    }
    if (cur.length >= 4 || !(this.payload.tracks ?? []).some((t) => t.id === id)) return false;
    this.setState({ tracks: [...cur, id] });
    return true;
  }

  /** Swap the payload. State stays when the id is the same, else it resets. */
  setPayload(payload: ViewPayload): void {
    const same = payload.id === this.payload.id;
    const keep = same ? this.getState() : null;
    this.payload = payload;
    const chosen = this.state.directionChosen;
    this.state = { ...ViewerStore.resolve(payload, keep, this.state.ui), directionChosen: same ? chosen : false };
    this.explicitCollapsed = ViewerStore.isExplicit(payload, keep);
    for (const l of [...this.listeners]) l();
    this.onChange?.(this.state, this.state);
  }
}

function stripUi(s: ResolvedState): ViewState {
  const { ui: _ui, directionChosen: _dc, notice: _n, ...rest } = s;
  void _ui;
  void _dc;
  void _n;
  return rest;
}
