import type { Face, Family, ThemeTokens, ViewPayload } from "./payload";

/**
 * Theme tokens become CSS custom properties on `.okasa-root`. The stylesheet reads only these, so a theme
 * changes every colour, font, stroke, radius and space of the canvas. Values from the payload are checked:
 * anything that is not a plain colour, font stack or number is dropped.
 */

/** Only values that are plain colours or font stacks reach the style. Anything else is dropped. */
const SAFE_VALUE = /^[A-Za-z0-9#%.,'"()\s_-]+$/;

function safe(v: unknown, fallback: string): string {
  return typeof v === "string" && v.length < 300 && SAFE_VALUE.test(v) ? v : fallback;
}

function px(v: unknown, fallback: number, max = 64): string {
  const n = Number(v);
  return `${Number.isFinite(n) && n >= 0 && n <= max ? n : fallback}px`;
}

function slug(s: string): string {
  return s.replace(/[^A-Za-z0-9_-]/g, "_");
}

/**
 * Tokens used when the payload carries no theme, which a valid payload never does. They keep a broken payload
 * readable. Same values as `paper.yaml`.
 */
export const FALLBACK_TOKENS: ThemeTokens = {
  family: "paper",
  face: "card",
  colors: {
    canvas: "#F7F5F0",
    card: "#FFFFFF",
    ink: "#1F2D3D",
    muted: "#55636F",
    hair: "#D3D8DE",
    faint: "#EEF0F2",
    grid: "#C9D2DB",
    edge: "#7C8894",
    select: "#1F2D3D",
    code_bg: "#1F2D3D",
    code_ink: "#FFFFFF",
    chip_ink: "#FFFFFF",
    track: "#7B3FF2",
  },
  status: { ok: "#008030", warn: "#D47448", fail: "#980028", unknown: "#55636F" },
  marks: { m1: "#0078D2", m2: "#6C3054", m3: "#787800", m4: "#4E4206" },
  fonts: {
    sans: "Inter, 'Helvetica Neue', Helvetica, Arial, sans-serif",
    mono: "'JetBrains Mono', Menlo, Consolas, 'DejaVu Sans Mono', monospace",
    math: "'STIX Two Text', 'Times New Roman', serif",
  },
  type: { title: "sans", label: "sans", name: "mono", number: "mono" },
  strokes: { hair: 0.75, outline: 1, edge: 1.25, op: 1.25, lane: 3, track: 2.5, track_bar: 3, select: 2.5, mark: 2 },
  radius: { card: 4, chip: 2, panel: 4, group: 6 },
  space: { unit: 4, pad: 8, row: 22 },
  min_size: 11,
  roles: {
    other: { color: "#707062", shades: ["#707062", "#8D8D81", "#B2B2A9"], dash: "6 3", initial: "o" },
  },
};

/** @deprecated The 0.2 name of `FALLBACK_TOKENS`. */
export const FALLBACK_LIGHT = FALLBACK_TOKENS;

const PRESETS = new Set(["sans", "mono", "math"]);

/** Turn the tokens of one theme into CSS custom properties. */
export function tokensToCssVars(theme: ThemeTokens | undefined): Record<string, string> {
  const t = theme ?? FALLBACK_TOKENS;
  const vars: Record<string, string> = {};
  for (const [k, v] of Object.entries(t.colors ?? {})) vars[`--d-${slug(k)}`] = safe(v, "#888888");
  // A theme of 0.2 has no track or chip_ink. The accent falls back to ink, never to a role hue.
  vars["--d-track"] ??= vars["--d-ink"] ?? "#888888";
  vars["--d-chip_ink"] ??= vars["--d-card"] ?? "#FFFFFF";
  for (const [k, v] of Object.entries(t.status ?? {})) vars[`--d-status-${slug(k)}`] = safe(v, "#888888");
  for (const [k, v] of Object.entries(t.marks ?? {})) vars[`--d-mark-${slug(k)}`] = safe(v, vars["--d-ink"] ?? "#888888");
  for (const [k, v] of Object.entries(t.fonts ?? {})) vars[`--d-font-${slug(k)}`] = safe(v, "sans-serif");
  vars["--d-font-math"] ??= vars["--d-font-serif"] ?? "serif";
  for (const cls of ["title", "label", "name", "number"] as const) {
    const preset = t.type?.[cls];
    vars[`--d-type-${cls}`] = `var(--d-font-${preset && PRESETS.has(preset) ? preset : cls === "name" || cls === "number" ? "mono" : "sans"})`;
  }
  const strokes = { ...FALLBACK_TOKENS.strokes, ...(t.strokes ?? {}) };
  for (const [k, v] of Object.entries(strokes)) vars[`--d-stroke-${slug(k)}`] = px(v, 1, 12);
  const radius = { ...FALLBACK_TOKENS.radius, ...(t.radius ?? {}) };
  for (const [k, v] of Object.entries(radius)) vars[`--d-radius-${slug(k)}`] = px(v, 4, 32);
  const space = { ...FALLBACK_TOKENS.space, ...(t.space ?? {}) };
  for (const [k, v] of Object.entries(space)) vars[`--d-space-${slug(k)}`] = px(v, 4, 64);
  const min = Number(t.min_size);
  vars["--d-font-min"] = `${Number.isFinite(min) && min >= 11 ? min : 11}px`;
  for (const [name, role] of Object.entries(t.roles ?? {})) {
    const r = slug(name);
    vars[`--d-role-${r}`] = safe(role.color, vars["--d-ink"] ?? "#716C65");
    (role.shades ?? []).forEach((s, i) => {
      vars[`--d-role-${r}-${i}`] = safe(s, role.color);
    });
    vars[`--d-dash-${r}`] = safe(role.dash || "none", "none") || "none";
    vars[`--d-initial-${r}`] = JSON.stringify(String(role.initial ?? "").slice(0, 2));
  }
  return vars;
}

/** Names of the carried themes, in payload order. */
export function themeNames(payload: ViewPayload): string[] {
  return Object.keys(payload.themes ?? {});
}

/** The theme the canvas shows: the state's when carried, else the opening theme, else the first carried one. */
export function activeTheme(payload: ViewPayload, wanted: string | null | undefined): string {
  const names = themeNames(payload);
  if (wanted && names.includes(wanted)) return wanted;
  const open = payload.options?.theme;
  if (open && names.includes(open)) return open;
  return names[0] ?? "paper";
}

/** Tokens of a carried theme, else the fallback. */
export function tokensOf(payload: ViewPayload, name: string): ThemeTokens {
  return payload.themes?.[name] ?? FALLBACK_TOKENS;
}

/** The family of a theme. `paper` when the tokens do not say. */
export function familyOf(tokens: ThemeTokens | undefined): Family {
  return tokens?.family ?? "paper";
}

/** The face of the canvas: a face the reader or the opener fixed, else the face of the theme. */
export function faceOf(tokens: ThemeTokens | undefined, fixed: Face | null | undefined): Face {
  return fixed ?? tokens?.face ?? "card";
}

/** CSS variable reference for a role colour. Unknown roles use `other`. */
export function roleColorVar(theme: ThemeTokens | undefined, role: string | null | undefined, shade = 0): string {
  const roles = theme?.roles ?? FALLBACK_TOKENS.roles;
  const name = role && role in roles ? slug(role) : "other";
  const count = roles[name]?.shades?.length ?? 0;
  if (shade > 0 && shade < count) return `var(--d-role-${name}-${shade})`;
  return `var(--d-role-${name})`;
}

export function roleDashVar(theme: ThemeTokens | undefined, role: string | null | undefined): string {
  const roles = theme?.roles ?? FALLBACK_TOKENS.roles;
  const name = role && role in roles ? slug(role) : "other";
  return `var(--d-dash-${name})`;
}

export function roleInitial(theme: ThemeTokens | undefined, role: string | null | undefined): string {
  const roles = theme?.roles ?? FALLBACK_TOKENS.roles;
  const name = role && role in roles ? role : "other";
  return roles[name]?.initial || name.slice(0, 1);
}
