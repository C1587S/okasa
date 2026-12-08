import { createContext, useContext, useLayoutEffect, useRef } from "react";
import { ANY_THEME, type Art, type Badge, type Detail, type DimView, type Face, type Mark, type Status, type ThemeName, type ThemeTokens, type ViewPayload } from "./payload";
import type { RowMark } from "./rowfacts";
import { sanitizedClone, sanitizedIcon } from "./sanitize";
import type { Highlight } from "./tracks";
import { roleColorVar, roleDashVar, roleInitial } from "./tokens";

export interface ViewerContextValue {
  payload: ViewPayload;
  themeName: ThemeName;
  tokens: ThemeTokens | undefined;
  /** The face of the canvas: the theme's, unless the state fixed one. */
  face: Face;
  detail: Detail;
  /** The active icon pack, or null. */
  icons: string | null;
  vertical: boolean;
  /** Open track ids, in channel order. */
  tracks: readonly string[];
  /** Open or close a track by id. */
  toggleTrack(id: string): void;
  marks: Readonly<Record<string, Mark>>;
  notes: Readonly<Record<string, string>>;
  /** What the open tracks highlight, or null. */
  hl: Highlight | null;
  /** The change marks of a row (rowfacts.ts). */
  rowMarkOf(rowId: string): RowMark | undefined;
  /** The selected id: a node, group, edge key or row id. */
  selected: string | null;
  /** A folded `one_of` group: the member it shows and its number of members. Undefined when it is not folded. */
  foldOf?(groupId: string): { shown: string; of: number } | undefined;
  /** Show every member of a folded group. */
  unfold?(groupId: string): void;
  /** Edits of the view: marks, notes and hidden nodes. Absent where the view cannot be edited. */
  edit?: ViewEdit;
  toggleGroup(id: string): void;
  select(id: string | null): void;
  /** Say something to screen readers (polite live region). */
  announce(message: string): void;
}

/** Edits of the view, never of the science. */
export interface ViewEdit {
  mark(id: string, mark: Mark | null): void;
  note(id: string, text: string | null): void;
  /** Hide a node and every node downstream of it. */
  hide(id: string): void;
}

export const ViewerContext = createContext<ViewerContextValue | null>(null);

export function useViewer(): ViewerContextValue {
  const v = useContext(ViewerContext);
  if (!v) throw new Error("ViewerContext is missing");
  return v;
}

/** Sizes print with comma grouping. Unknown prints as `?`. */
export function formatSize(size: number | null | undefined): string {
  if (size === null || size === undefined) return "?";
  return size.toLocaleString("en-US");
}

/** The mark of a size that comes from documentation, not from the data or the config. */
export const SOURCE_MARK = "*";

/**
 * Where a stated size comes from, for example `README.md:110`, or null. It is the `size_source` of the row or dimension
 * itself (payload 0.3). Python sets it only while the size is the documented one, so the viewer never guesses it. The
 * payload argument is not read. It stays so that the callers keep one signature.
 */
export function sizeSource(_payload: Pick<ViewPayload, "dims">, d: { size?: number | null; size_source?: string | null }): string | null {
  const own: unknown = d.size_source;
  if (d.size === null || d.size === undefined) return null;
  return typeof own === "string" && own.trim() ? own : null;
}

/** A size with its mark: `24,378 *` when it comes from documentation. */
export function markedSize(size: number | null | undefined, source: string | null): string {
  return source && size !== null && size !== undefined ? `${formatSize(size)} ${SOURCE_MARK}` : formatSize(size);
}

/** The sentence of the mark, once per panel: `* stated in README.md:110, not read from the data or the config.` */
export function sourceSentence(source: string): string {
  return `${SOURCE_MARK} stated in ${source}, not read from the data or the config.`;
}

/** A drawing made by Python. The sanitized DOM nodes are inserted, never a string. */
export function ArtView({ art, className, scale = 1 }: { art: Art | null | undefined; className?: string; scale?: number }) {
  const { payload, themeName } = useViewer();
  const host = useRef<HTMLSpanElement>(null);
  const key = artKey(art, themeName);
  const text = key ? payload.assets?.[key] : undefined;
  useLayoutEffect(() => {
    const el = host.current;
    if (!el) return;
    const svg = sanitizedClone(text);
    if (!svg) {
      el.replaceChildren();
      return;
    }
    svg.setAttribute("width", String((art?.width ?? Number(svg.getAttribute("width"))) * scale));
    svg.setAttribute("height", String((art?.height ?? Number(svg.getAttribute("height"))) * scale));
    svg.setAttribute("focusable", "false");
    svg.setAttribute("aria-hidden", "true");
    el.replaceChildren(svg);
  }, [text, art?.width, art?.height, scale]);
  if (!art || !text) return null;
  return <span ref={host} className={`dn-art ${className ?? ""}`} style={{ width: art.width * scale, height: art.height * scale }} />;
}

/** Key of the asset to draw for the active theme: the theme's own drawing, else the one that suits every theme. */
export function artKey(art: Art | null | undefined, themeName: ThemeName): string | undefined {
  if (!art || !art.assets || typeof art.assets !== "object") return undefined;
  return art.assets[themeName] ?? art.assets[ANY_THEME];
}

/**
 * The icon of a node in the active pack. The asset is sanitized again with the strict icon profile before
 * it is embedded. Icons paint with `currentColor`, so they take the ink of the theme.
 */
export function IconMark({ item, size = 16 }: { item: { icon?: { ref: string; art?: Record<string, string> } | null; label: string }; size?: number }) {
  const { payload, icons } = useViewer();
  const host = useRef<HTMLSpanElement>(null);
  const key = icons && item.icon?.art ? item.icon.art[icons] : undefined;
  const text = key ? payload.assets?.[key] : undefined;
  useLayoutEffect(() => {
    const el = host.current;
    if (!el) return;
    const svg = sanitizedIcon(text);
    if (!svg) {
      el.replaceChildren();
      return;
    }
    svg.setAttribute("width", String(size));
    svg.setAttribute("height", String(size));
    svg.setAttribute("focusable", "false");
    svg.setAttribute("aria-hidden", "true");
    el.replaceChildren(svg);
  }, [text, size]);
  if (!text) return null;
  return <span ref={host} className="dn-icon" style={{ width: size, height: size }} title={item.icon?.ref} />;
}

const STATUS_WORD: Record<string, string> = { ok: "ok", warn: "warning", fail: "failed", unknown: "unknown" };

/** Status mark. Shape first (check, triangle, cross, question mark), colour second. */
export function StatusMark({ status, size = 16, label = true }: { status: Status | string | null | undefined; size?: number; label?: boolean }) {
  if (!status) return null;
  const s = status in STATUS_WORD ? status : "unknown";
  const word = STATUS_WORD[s];
  let glyph: React.ReactNode;
  if (s === "ok") {
    glyph = (
      <>
        <circle cx="8" cy="8" r="7" className="dn-mark-ring" />
        <path d="M4.6 8.3 L7 10.6 L11.4 5.6" className="dn-mark-stroke" />
      </>
    );
  } else if (s === "warn") {
    glyph = (
      <>
        <path d="M8 1.6 L15 14 H1 Z" className="dn-mark-ring" />
        <path d="M8 6 V9.6 M8 11.4 V12" className="dn-mark-stroke" />
      </>
    );
  } else if (s === "fail") {
    glyph = (
      <>
        <circle cx="8" cy="8" r="7" className="dn-mark-ring" />
        <path d="M5.2 5.2 L10.8 10.8 M10.8 5.2 L5.2 10.8" className="dn-mark-stroke" />
      </>
    );
  } else {
    glyph = (
      <>
        <circle cx="8" cy="8" r="7" className="dn-mark-ring dn-dashed" />
        <path d="M6.2 6.4 Q6.2 4.6 8 4.6 Q9.8 4.6 9.8 6.3 Q9.8 7.4 8 8.2 V9.2 M8 11 V11.6" className="dn-mark-stroke" />
      </>
    );
  }
  return (
    <span className={`dn-status dn-status-${s}`} role="img" aria-label={`status: ${word}`} title={`status: ${word}`}>
      <svg width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" focusable="false">
        {glyph}
      </svg>
      {label ? <span className="dn-status-word">{word}</span> : null}
    </span>
  );
}

/**
 * One dimension. Role colour and role dash pattern on a bar. A size of `null` is a dashed outline.
 * Clicking it traces the dimension. A traced chip is bold and underlined.
 */
export function DimChip({ dim, compact = false, tabbable = false }: { dim: DimView; compact?: boolean; tabbable?: boolean }) {
  const { tokens, tracks, toggleTrack, payload } = useViewer();
  const source = sizeSource(payload, dim);
  const sizeText = markedSize(dim.size, source);
  const unknown = dim.size === null || dim.size === undefined;
  const role = dim.role ?? "other";
  // The shade colours the bar and the outline. The text uses the role colour, which has the contrast for text.
  const color = roleColorVar(tokens, role, dim.shade ?? 0);
  const textColor = roleColorVar(tokens, role, 0);
  const dash = roleDashVar(tokens, role);
  const initial = roleInitial(tokens, role);
  const trackId = `dim:${dim.name}`;
  const active = tracks.includes(trackId);
  const title = [dim.label ? `${dim.name}: ${dim.label}` : dim.name, `role ${role}`, `size ${sizeText}${source ? ` (${sourceSentence(source)})` : ""}`, active ? "click to stop tracking" : "click to track"].join(", ");
  return (
    <button
      type="button"
      className={`dn-chip nodrag nopan${unknown ? " dn-chip-unknown" : ""}${active ? " dn-chip-active" : ""}`}
      style={{ ["--c" as string]: color, ["--ct" as string]: textColor }}
      title={title}
      aria-pressed={active}
      aria-label={`${dim.name}, ${role}, size ${sizeText}. ${active ? "Stop tracking" : "Track"} this dimension`}
      tabIndex={tabbable ? 0 : -1}
      data-dim={dim.name}
      onClick={(e) => {
        e.stopPropagation();
        toggleTrack(trackId);
      }}
    >
      <svg className="dn-chip-bar" width="4" height="16" viewBox="0 0 4 16" aria-hidden="true" focusable="false">
        <line x1="2" y1="0" x2="2" y2="16" style={{ strokeDasharray: dash }} />
      </svg>
      <span className="dn-chip-init" aria-hidden="true">
        {initial}
      </span>
      <span className="dn-chip-name">{dim.name}</span>
      {compact ? null : <span className="dn-chip-size">{sizeText}</span>}
    </button>
  );
}

const TONE_WORD: Record<string, string> = { ok: "ok", warn: "warning", fail: "failed", unknown: "unknown", info: "note" };

/** A badge. A tone adds a mark and a word for screen readers, so colour is never the only channel. */
export function BadgeView({ badge }: { badge: Badge }) {
  const tone = badge.tone ?? "neutral";
  return (
    <span className={`dn-badge dn-tone-${tone}`} title={badge.title ?? undefined}>
      {TONE_WORD[tone] ? <span className="dn-visually-hidden">{`${TONE_WORD[tone]}: `}</span> : null}
      {badge.text}
    </span>
  );
}

/** Copy text to the clipboard. Falls back to a hidden textarea. */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* fall through */
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  } catch {
    return false;
  }
}

const KIND_TAG: Record<string, string> = {
  stage: "stage",
  one_of: "one of",
  each_of: "each of",
  variant: "variant",
};

export function kindTag(kind: string): string {
  return KIND_TAG[kind] ?? kind.replace(/_/g, " ");
}
