import type { Arrange, Detail, Direction, Face, ForceParams, Mark, ViewState, Viewport } from "./payload";

/** Remove `null` and `undefined` so the encoded state stays short. */
export function compactState(state: ViewState): ViewState {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(state)) {
    if (v === null || v === undefined) continue;
    out[k] = v;
  }
  return out as ViewState;
}

function toBase64Url(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function fromBase64Url(text: string): string {
  const b64 = text.replace(/-/g, "+").replace(/_/g, "/");
  const padded = b64 + "=".repeat((4 - (b64.length % 4)) % 4);
  const bin = atob(padded);
  const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
  return new TextDecoder().decode(bytes);
}

const HASH_PREFIX = "#okasa=";

/** Encode a view state as a URL hash. */
export function encodeState(state: ViewState): string {
  const compact = compactState(state);
  if (Object.keys(compact).length === 0) return "";
  return HASH_PREFIX + toBase64Url(JSON.stringify({ version: VIEW_STATE_VERSION, ...compact }));
}

function isStringArray(v: unknown): v is string[] {
  return Array.isArray(v) && v.every((x) => typeof x === "string");
}

function cleanViewport(v: unknown): Viewport | null {
  if (!v || typeof v !== "object") return null;
  const { x, y, zoom } = v as Record<string, unknown>;
  if (![x, y, zoom].every((n) => typeof n === "number" && Number.isFinite(n))) return null;
  const z = zoom as number;
  if (z <= 0 || z > 100) return null;
  return { x: x as number, y: y as number, zoom: z };
}

/** Interface state that lives beside the view state. Python does not validate it. */
export interface UiState {
  legend: boolean;
  inspector: boolean;
  /** Which view is open when the payload carries a figure. */
  view: "graph" | "figure";
}

/** Longest URL hash the viewer writes. Above it the hash holds no positions and no notes. */
export const HASH_LIMIT = 16 * 1024;
/** Version written into every state the viewer emits. */
export const VIEW_STATE_VERSION = "0.3";

export interface EncodedHash {
  hash: string;
  /** Positions and notes did not fit in `HASH_LIMIT` and were left out. The page says so. */
  trimmed: boolean;
}

/** Encode the view state and the interface state in one hash, and say whether the 16 KB cap dropped positions and notes. */
export function encodeHashLimited(state: ViewState, ui: UiState): EncodedHash {
  const uiKey = { l: ui.legend ? 1 : 0, i: ui.inspector ? 1 : 0, v: ui.view === "figure" ? "f" : "g" };
  const build = (s: ViewState) => HASH_PREFIX + toBase64Url(JSON.stringify({ version: VIEW_STATE_VERSION, ...compactState(s), ui: uiKey }));
  const full = build(state);
  if (full.length <= HASH_LIMIT) return { hash: full, trimmed: false };
  const { positions: _p, notes: _n, ...rest } = state;
  void _p;
  void _n;
  return { hash: build(rest), trimmed: _p !== undefined || _n !== undefined };
}

/** Encode the view state and the interface state in one hash. The interface state sits under the key `ui`. */
export function encodeHash(state: ViewState, ui: UiState): string {
  return encodeHashLimited(state, ui).hash;
}

/** Decode a hash into the view state and the (partial) interface state. */
export function decodeHash(hash: string): { state: ViewState; ui: Partial<UiState> } | null {
  if (!hash.startsWith(HASH_PREFIX)) return null;
  try {
    const raw = JSON.parse(fromBase64Url(hash.slice(HASH_PREFIX.length))) as Record<string, unknown>;
    const ui: Partial<UiState> = {};
    const u = raw && typeof raw === "object" ? (raw.ui as Record<string, unknown> | undefined) : undefined;
    if (u && typeof u === "object") {
      if (u.l === 0 || u.l === 1) ui.legend = u.l === 1;
      if (u.i === 0 || u.i === 1) ui.inspector = u.i === 1;
      if (u.v === "f" || u.v === "g") ui.view = u.v === "f" ? "figure" : "graph";
    }
    return { state: sanitizeState(raw), ui };
  } catch {
    return null;
  }
}

const MAX_POSITIONS = 5000;
const MAX_NOTES = 500;
const MAX_NOTE = 1000;
const MAX_TRACKS = 4;
const MAX_ID = 300;
const UNSAFE_KEYS = new Set(["__proto__", "constructor", "prototype"]);
export const ARRANGES: readonly Arrange[] = ["layered", "force", "radial", "manual"];
/** Faces a state may name. `table`, `tui` and `notation` are the 0.3 faces. `compact` and `block` stay from 0.2. */
export const FACES: readonly Face[] = ["card", "table", "notation", "tui", "compact", "block"];
export const DETAILS: readonly Detail[] = ["full", "minimal"];
const MARKS: readonly Mark[] = ["m1", "m2", "m3", "m4"];

const goodId = (k: string) => k.length > 0 && k.length <= MAX_ID && !UNSAFE_KEYS.has(k);
const round1 = (n: number) => Math.round(n * 10) / 10;

function cleanPositions(v: unknown): Record<string, [number, number]> | null {
  if (!v || typeof v !== "object" || Array.isArray(v)) return null;
  const out: Record<string, [number, number]> = {};
  let n = 0;
  for (const [k, p] of Object.entries(v as Record<string, unknown>)) {
    if (!goodId(k) || !Array.isArray(p) || p.length !== 2) continue;
    const [x, y] = p as unknown[];
    if (typeof x !== "number" || typeof y !== "number" || !Number.isFinite(x) || !Number.isFinite(y) || Math.abs(x) > 1e6 || Math.abs(y) > 1e6) continue;
    out[k] = [round1(x), round1(y)];
    if (++n >= MAX_POSITIONS) break;
  }
  return n > 0 ? out : null;
}

function cleanForce(v: unknown): Partial<ForceParams> | null {
  if (!v || typeof v !== "object" || Array.isArray(v)) return null;
  const r = v as Record<string, unknown>;
  const out: Partial<ForceParams> = {};
  const num = (x: unknown, lo: number, hi: number) => (typeof x === "number" && Number.isFinite(x) && x >= lo && x <= hi ? x : undefined);
  const seed = num(r.seed, 0, 2 ** 31 - 1);
  if (seed !== undefined) out.seed = Math.floor(seed);
  const charge = num(r.charge, -20000, 0);
  if (charge !== undefined) out.charge = charge;
  const link = num(r.link, 1, 5000);
  if (link !== undefined) out.link = link;
  const collide = num(r.collide, 0, 10);
  if (collide !== undefined) out.collide = collide;
  if (typeof r.frozen === "boolean") out.frozen = r.frozen;
  return Object.keys(out).length > 0 ? out : null;
}

function cleanTexts(v: unknown, limit: number, max: number, allow?: (value: string) => boolean): Record<string, string> | null {
  if (!v || typeof v !== "object" || Array.isArray(v)) return null;
  const out: Record<string, string> = {};
  let n = 0;
  for (const [k, t] of Object.entries(v as Record<string, unknown>)) {
    if (!goodId(k) || typeof t !== "string" || t.length === 0 || t.length > limit || (allow && !allow(t))) continue;
    out[k] = t;
    if (++n >= max) break;
  }
  return n > 0 ? out : null;
}

const simpleName = (v: unknown): v is string => typeof v === "string" && /^[A-Za-z0-9_.-]{1,40}$/.test(v);

/**
 * Validate untrusted state and bring a 0.2 state to 0.3. Unknown keys and wrong types are dropped.
 * Migration: `trace` becomes `tracks: ["dim:<trace>"]`, `light` becomes `paper`, `face_style` becomes `face`.
 */
export function sanitizeState(raw: unknown): ViewState {
  const out: ViewState = {};
  if (!raw || typeof raw !== "object") return out;
  const r = raw as Record<string, unknown>;
  if (isStringArray(r.collapsed)) out.collapsed = r.collapsed.slice(0, 5000);
  if (isStringArray(r.hidden)) out.hidden = r.hidden.filter(goodId).slice(0, 5000);
  if (typeof r.selected === "string") out.selected = r.selected;
  const vp = cleanViewport(r.viewport);
  if (vp) out.viewport = vp;
  if (typeof r.arrange === "string" && (ARRANGES as readonly string[]).includes(r.arrange)) out.arrange = r.arrange as Arrange;
  if (r.direction === "LR" || r.direction === "TB") out.direction = r.direction as Direction;
  const force = cleanForce(r.force);
  if (force) out.force = force;
  const positions = cleanPositions(r.positions);
  if (positions) out.positions = positions;
  const face = r.face ?? r.face_style;
  if (typeof face === "string" && (FACES as readonly string[]).includes(face)) out.face = face as Face;
  // A theme is any carried theme. The viewer checks it against the payload. `light` is the 0.2 name of `paper`.
  if (r.theme === "light") out.theme = "paper";
  else if (simpleName(r.theme)) out.theme = r.theme;
  if (isStringArray(r.tracks)) {
    const tracks = r.tracks.filter(goodId).slice(0, MAX_TRACKS);
    if (tracks.length > 0) out.tracks = tracks;
  } else if (typeof r.trace === "string" && r.trace.length > 0 && r.trace.length <= MAX_ID) {
    out.tracks = [`dim:${r.trace}`];
  }
  const marks = cleanTexts(r.marks, 2, 5000, (t) => (MARKS as readonly string[]).includes(t));
  if (marks) out.marks = marks as Record<string, Mark>;
  const notes = cleanTexts(r.notes, MAX_NOTE, MAX_NOTES);
  if (notes) out.notes = notes;
  if (simpleName(r.icons)) out.icons = r.icons;
  if (typeof r.layers === "boolean") out.layers = r.layers;
  if (typeof r.detail === "string" && (DETAILS as readonly string[]).includes(r.detail)) out.detail = r.detail as Detail;
  return out;
}

/** Decode a URL hash. Returns `null` when the hash holds no okasa state. */
export function decodeState(hash: string): ViewState | null {
  if (!hash.startsWith(HASH_PREFIX)) return null;
  try {
    const json = fromBase64Url(hash.slice(HASH_PREFIX.length));
    return sanitizeState(JSON.parse(json));
  } catch {
    return null;
  }
}

/** Merge a partial state over a base. A key with `undefined` is ignored. `null` clears. */
export function mergeState(base: ViewState, patch: Partial<ViewState>): ViewState {
  const out: ViewState = { ...base };
  for (const [k, v] of Object.entries(patch)) {
    if (v === undefined) continue;
    (out as Record<string, unknown>)[k] = v;
  }
  return out;
}

export function statesEqual(a: ViewState, b: ViewState): boolean {
  return JSON.stringify(compactState(a)) === JSON.stringify(compactState(b));
}

/** Trailing-edge debounce with a cancel. */
export function debounce<A extends unknown[]>(fn: (...args: A) => void, ms: number) {
  let t: ReturnType<typeof setTimeout> | undefined;
  const wrapped = (...args: A) => {
    if (t !== undefined) clearTimeout(t);
    t = setTimeout(() => {
      t = undefined;
      fn(...args);
    }, ms);
  };
  wrapped.cancel = () => {
    if (t !== undefined) clearTimeout(t);
    t = undefined;
  };
  wrapped.flush = (...args: A) => {
    wrapped.cancel();
    fn(...args);
  };
  return wrapped;
}
