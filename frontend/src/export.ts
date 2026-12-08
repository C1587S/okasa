/**
 * Export of the current view as one standalone SVG, and as PNG.
 *
 * The SVG is built with DOM calls from the model and the layout. Text stays text (no foreignObject).
 * Text positions and sizes come from the rendered page when it is available. In a page without layout
 * (a test) they come from a simple estimate. The result has no script, no external reference and no event handler.
 *
 * Differences from the page, by design: no caret buttons, no focus ring, no selection halo, no minimap,
 * and long labels are wrapped with canvas text metrics, which can differ by a pixel from HTML line breaks.
 */
import { arrowAt, labelPoint, roundedPath, straightRoute, WIRE_RADIUS, type Pt } from "./geometry";
import { edgeLabelText, placeEdgeDecor } from "./labels";
import type { VisibleGraph } from "./graph";
import type { LayoutResult } from "./layout";
import { drawnShape, outlineParts } from "./shapes";
import type { Art, Detail, DimView, EdgeLine, GroupView, NodeView, Status, ThemeName, ThemeTokens, ViewPayload } from "./payload";
import { sanitizeSvg } from "./sanitize";
import { FALLBACK_TOKENS as FALLBACK_LIGHT } from "./tokens";
import { artKey, kindTag } from "./parts";
import { modeWord } from "./rowfacts";
import { stageTag } from "./flow";
import type { BandBox } from "./bands";
import { diffLine } from "./nodes";
import { badgeHeight, badgeLines, BADGE_LINE, BADGE_GAP } from "./runbadge";

const NS = "http://www.w3.org/2000/svg";

export interface ExportInput {
  payload: ViewPayload;
  vg: VisibleGraph;
  layout: LayoutResult;
  themeName: ThemeName;
  /** The viewer root. Used to read text positions. Optional. */
  root?: HTMLElement | null;
  /** Emphasis of a traced dimension. Others are drawn faint. */
  emph?: { nodes: ReadonlySet<string>; edges: ReadonlySet<string> } | null;
  /** Draw the group frames and headers. Off for a free arrangement: each node then carries its stage tag (critic C4). */
  frames?: boolean;
  /** Layer bands, drawn under everything, as on screen. */
  bands?: readonly BandBox[] | null;
  /** A diff figure: the ids kept at full weight. Every other node and edge is dimmed with weight and muted text, never opacity. */
  diff?: { nodes: ReadonlySet<string>; edges: ReadonlySet<string> } | null;
  /** `minimal` hides the numbers of a run badge and keeps the fail and warn lines. */
  detail?: Detail;
}

export interface ExportResult {
  svg: string;
  width: number;
  height: number;
  /** Where the canvas origin of the layout sits in the document. A point of the layout plus this is a point of the file. */
  origin: { x: number; y: number };
}

type Attrs = Record<string, string | number | undefined>;

function el(tag: string, attrs: Attrs = {}, parent?: Element, text?: string): SVGElement {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== undefined && v !== "") e.setAttribute(k, String(v));
  if (text !== undefined) e.textContent = text;
  parent?.appendChild(e);
  return e as SVGElement;
}

const r2 = (n: number) => Math.round(n * 100) / 100;

/** Wrap text to a width with canvas metrics. Falls back to a character estimate. */
export function wrapText(text: string, maxWidth: number, size: number, weight: string, family: string): string[] {
  let measure: (s: string) => number = (s) => s.length * size * 0.56;
  try {
    // jsdom has no canvas. Use the estimate there.
    const ctx = /jsdom/i.test(navigator.userAgent) ? null : document.createElement("canvas").getContext("2d");
    if (ctx) {
      ctx.font = `${weight} ${size}px ${family}`;
      const probe = ctx.measureText("mmmm").width;
      if (probe > 0) measure = (s) => ctx.measureText(s).width;
    }
  } catch {
    /* use the estimate */
  }
  const lines: string[] = [];
  let line = "";
  for (const word of text.split(/\s+/)) {
    const next = line ? `${line} ${word}` : word;
    if (line && measure(next) > maxWidth) {
      lines.push(line);
      line = word;
    } else line = next;
  }
  if (line) lines.push(line);
  return lines.length ? lines : [""];
}

export interface Palette {
  c: Record<string, string>;
  status: Record<string, string>;
  sans: string;
  mono: string;
  serif: string;
  roles: ThemeTokens["roles"];
}

export function palette(t: ThemeTokens | undefined): Palette {
  const base = t ?? FALLBACK_LIGHT;
  return {
    c: { ...FALLBACK_LIGHT.colors, ...base.colors },
    status: { ...FALLBACK_LIGHT.status, ...base.status },
    sans: base.fonts?.sans ?? FALLBACK_LIGHT.fonts.sans,
    mono: base.fonts?.mono ?? FALLBACK_LIGHT.fonts.mono,
    serif: base.fonts?.math ?? base.fonts?.serif ?? FALLBACK_LIGHT.fonts.math,
    roles: base.roles ?? FALLBACK_LIGHT.roles,
  };
}

function statusMark(parent: Element, status: Status | string, x: number, y: number, size: number, p: Palette): void {
  const s = status in p.status ? status : "unknown";
  const col = p.status[s];
  const g = el("g", { transform: `translate(${r2(x)} ${r2(y)}) scale(${r2(size / 16)})`, fill: "none", stroke: col, "stroke-width": 1.5, "stroke-linecap": "round", "stroke-linejoin": "round" }, parent);
  if (s === "warn") {
    el("path", { d: "M8 1.6 L15 14 H1 Z", fill: p.c.card }, g);
    el("path", { d: "M8 6 V9.6 M8 11.4 V12" }, g);
  } else {
    el("circle", { cx: 8, cy: 8, r: 7, fill: p.c.card, "stroke-dasharray": s === "unknown" ? "2 2" : undefined }, g);
    if (s === "ok") el("path", { d: "M4.6 8.3 L7 10.6 L11.4 5.6" }, g);
    else if (s === "fail") el("path", { d: "M5.2 5.2 L10.8 10.8 M10.8 5.2 L5.2 10.8" }, g);
    else el("path", { d: "M6.2 6.4 Q6.2 4.6 8 4.6 Q9.8 4.6 9.8 6.3 Q9.8 7.4 8 8.2 V9.2 M8 11 V11.6" }, g);
  }
}

/**
 * Give one drawn copy of an asset ids of its own: every `id` gets the suffix, and so does every local reference to it
 * (the `href` of a `use`, `url(#id)` in fill, stroke and clip-path). An asset drawn twice in one exported file then
 * keeps unique ids, and each `use` still places the outline of its own copy. The tree is changed in
 * place. References to ids outside the copy are left as they are.
 */
export function suffixIds(root: Element, suffix: string): void {
  const all = [root, ...Array.from(root.querySelectorAll("*"))];
  const ids = new Set<string>();
  for (const el of all) {
    const id = el.getAttribute("id");
    if (id) ids.add(id);
  }
  if (ids.size === 0) return;
  for (const el of all) {
    const id = el.getAttribute("id");
    if (id) el.setAttribute("id", `${id}${suffix}`);
    const href = el.getAttribute("href");
    if (href && href.startsWith("#") && ids.has(href.slice(1))) el.setAttribute("href", `${href}${suffix}`);
    for (const name of ["fill", "stroke", "clip-path"]) {
      const v = el.getAttribute(name);
      if (v && v.includes("url(")) el.setAttribute(name, v.replace(/url\((['"]?)#([A-Za-z0-9_.:-]+)\1\)/g, (m, q: string, ref: string) => (ids.has(ref) ? `url(${q}#${ref}${suffix}${q})` : m)));
    }
  }
}

function drawArt(parent: Element, art: Art | null | undefined, payload: ViewPayload, themeName: ThemeName, x: number, y: number, w: number, h: number, suffix = ""): boolean {
  if (!art) return false;
  const key = artKey(art, themeName);
  const text = key ? payload.assets?.[key] : undefined;
  const svg = text ? sanitizeSvg(text) : null;
  if (!svg) return false;
  if (suffix) suffixIds(svg, suffix);
  svg.setAttribute("x", String(r2(x)));
  svg.setAttribute("y", String(r2(y)));
  svg.setAttribute("width", String(r2(w)));
  svg.setAttribute("height", String(r2(h)));
  parent.appendChild(svg);
  return true;
}

/** Text with a font and colour, wrapped to a width. Returns the height used. */
function drawText(parent: Element, text: string, x: number, y: number, o: { size: number; weight?: string; family: string; fill: string; width?: number; anchor?: string; lineHeight?: number; length?: number }): number {
  const weight = o.weight ?? "400";
  const lines = o.width ? wrapText(text, o.width, o.size, weight, o.family) : [text];
  const lh = o.lineHeight ?? Math.round(o.size * 1.3);
  const t = el("text", { x: r2(x), y: r2(y + o.size * 0.85), "font-size": o.size, "font-weight": weight === "400" ? undefined : weight, "font-family": o.family, fill: o.fill, "text-anchor": o.anchor }, parent);
  // The measured width is forced on single-line text. A renderer with other fonts then cannot make two texts overprint.
  if (o.length && o.length > 0 && lines.length === 1) {
    t.setAttribute("textLength", String(r2(o.length)));
    t.setAttribute("lengthAdjust", "spacingAndGlyphs");
  }
  lines.forEach((ln, i) => {
    if (lines.length === 1) t.textContent = ln;
    else el("tspan", { x: r2(x), dy: i === 0 ? 0 : lh }, t, ln);
  });
  return lines.length * lh;
}

/** Draw the inside of a node from the rendered page. Returns false when the page has no layout for it. */
function drawFromDom(g: Element, dom: HTMLElement, p: Palette, payload: ViewPayload, themeName: ThemeName, nextSuffix: () => string = () => ""): boolean {
  const w = dom.offsetWidth;
  if (!w) return false;
  const base = dom.getBoundingClientRect();
  const k = base.width / w || 1;
  const rel = (r: DOMRect) => ({ x: (r.left - base.left) / k, y: (r.top - base.top) / k, w: r.width / k, h: r.height / k });
  const cs = (e: Element) => getComputedStyle(e);
  const family = (e: Element) => cs(e).fontFamily || p.sans;
  const texts = (sel: string, o: { mono?: boolean; natural?: boolean } = {}) => {
    dom.querySelectorAll<HTMLElement>(sel).forEach((e) => {
      if (e.closest("[hidden]")) return;
      const r = rel(e.getBoundingClientRect());
      if (r.w <= 0) return;
      const s = cs(e);
      const size = Math.max(parseFloat(s.fontSize) || 12, 11);
      const raw = (e.textContent ?? "").trim();
      const txt = s.textTransform === "uppercase" ? raw.toUpperCase() : raw;
      if (!txt) return;
      drawText(g, txt, r.x, r.y + (r.h - size * 1.2) / 2, { size, weight: s.fontWeight, family: o.mono ? p.mono : family(e), fill: s.color, width: r.w + 2, length: o.natural ? measureText(txt, size, s.fontWeight, o.mono ? p.mono : family(e)) * (txt === txt.toUpperCase() ? 1.08 : 1) : r.h < size * 1.9 ? r.w : undefined });
    });
  };
  // Art
  dom.querySelectorAll<HTMLElement>(".dn-art").forEach((a) => {
    const svg = a.querySelector("svg");
    if (!svg) return;
    const r = rel(a.getBoundingClientRect());
    const c = svg.cloneNode(true) as SVGElement;
    // Each copy of an asset gets ids of its own: the page may hold the same drawing many times.
    suffixIds(c, nextSuffix());
    c.setAttribute("x", String(r2(r.x)));
    c.setAttribute("y", String(r2(r.y)));
    c.setAttribute("width", String(r2(r.w)));
    c.setAttribute("height", String(r2(r.h)));
    c.removeAttribute("focusable");
    c.removeAttribute("aria-hidden");
    g.appendChild(c);
  });
  void payload;
  void themeName;
  // Chips
  dom.querySelectorAll<HTMLElement>(".dn-chip").forEach((chip) => {
    const r = rel(chip.getBoundingClientRect());
    const s = cs(chip);
    const col = s.borderTopColor;
    el("rect", { x: r2(r.x + 0.5), y: r2(r.y + 0.5), width: r2(r.w - 1), height: r2(r.h - 1), rx: 3, fill: p.c.card, stroke: col, "stroke-width": 1, "stroke-dasharray": chip.classList.contains("dn-chip-unknown") ? "2 2" : undefined }, g);
    const line = chip.querySelector("line");
    if (line) {
      const ls = cs(line);
      el("line", { x1: r2(r.x + 3), y1: r2(r.y + 1), x2: r2(r.x + 3), y2: r2(r.y + r.h - 1), stroke: col, "stroke-width": 4, "stroke-dasharray": ls.strokeDasharray && ls.strokeDasharray !== "none" ? ls.strokeDasharray.replace(/px/g, "").replace(/,/g, " ") : undefined }, g);
    }
    chip.querySelectorAll<HTMLElement>(".dn-chip-init, .dn-chip-name, .dn-chip-size").forEach((t) => {
      const tr = rel(t.getBoundingClientRect());
      const ts = cs(t);
      drawText(g, (t.textContent ?? "").trim(), tr.x, tr.y + (tr.h - 13) / 2, { size: Math.max(parseFloat(ts.fontSize) || 11, 11), weight: ts.fontWeight, family: p.mono, fill: ts.color, length: tr.w });
    });
  });
  // Badges
  dom.querySelectorAll<HTMLElement>(".dn-badge").forEach((b) => {
    const r = rel(b.getBoundingClientRect());
    const s = cs(b);
    el("rect", { x: r2(r.x + 0.5), y: r2(r.y + 0.5), width: r2(r.w - 1), height: r2(r.h - 1), rx: 3, fill: p.c.faint, stroke: p.c.hair, "stroke-width": 1 }, g);
    // The mark of the tone (check, triangle, cross) is part of the badge: status must not be colour only.
    const tone = /dn-tone-(\w+)/.exec(b.className)?.[1] ?? "";
    const mark = tone === "ok" ? "\u2713 " : tone === "warn" ? "\u25B2 " : tone === "fail" ? "\u2715 " : tone === "unknown" ? "? " : "";
    const txt = mark + Array.from(b.childNodes).filter((n) => n.nodeType === 3).map((n) => n.nodeValue).join("").trim();
    drawText(g, txt, r.x + 5, r.y + (r.h - 13) / 2, { size: Math.max(parseFloat(s.fontSize) || 11, 11), family: family(b), fill: s.color });
  });
  // The type line is a block as wide as the card: it keeps the natural width of its text.
  texts(".dn-typeline", { natural: true });
  texts(".dn-label:not(.dn-coll-label)");
  texts(".dn-symbol");
  texts(".dn-tag");
  texts(".dn-kind-tag");
  texts(".dn-count");
  texts(".dn-kind-word");
  texts(".dn-coll-label");
  texts(".dn-coll-sub");
  texts(".dn-group-tag");
  texts(".dn-compact-dims", { mono: true });
  texts(".dn-row dt");
  texts(".dn-row dd");
  dom.querySelectorAll<HTMLElement>(".dn-status").forEach((s) => {
    const r = rel(s.getBoundingClientRect());
    const status = /dn-status-(\w+)/.exec(s.className)?.[1] ?? "unknown";
    statusMark(g, status, r.x, r.y, 16, p);
  });
  return true;
}

/** Width of a text in px. Canvas metrics with the font stack, else an estimate. */
export function measureText(text: string, size: number, weight: string, family: string): number {
  try {
    const ctx = /jsdom/i.test(navigator.userAgent) ? null : document.createElement("canvas").getContext("2d");
    if (ctx) {
      ctx.font = `${weight} ${size}px ${family}`;
      const w = ctx.measureText(text).width;
      if (w > 0) return w;
    }
  } catch {
    /* use the estimate */
  }
  return text.length * size * 0.62;
}

/** Draw one chip: bar, outline, role initial, name and size, with the measured widths and a gap between name and size. */
function drawChip(g: Element, x: number, y: number, d: DimView, p: Palette): number {
  const role = p.roles[d.role ?? "other"] ?? p.roles.other ?? FALLBACK_LIGHT.roles.other;
  const col = role.shades?.[d.shade ?? 0] ?? role.color;
  const unknown = d.size === null || d.size === undefined;
  const size = unknown ? "?" : d.size!.toLocaleString("en-US");
  const font = 11;
  const iw = measureText(role.initial || "o", font, "600", p.mono);
  const nw = measureText(d.name, font, "600", p.mono);
  const sw = measureText(size, font, "400", p.mono);
  const h = 20;
  const pad = 6;
  let cx = x + 1 + 4 + 1 + 4;
  const total = 1 + 4 + 1 + 4 + iw + 2 + 1 + 4 + nw + 5 + sw + pad + 1;
  el("rect", { x: r2(x + 0.5), y: r2(y + 0.5), width: r2(total - 1), height: h - 1, rx: 3, fill: p.c.card, stroke: col, "stroke-width": 1, "stroke-dasharray": unknown ? "2 2" : undefined }, g);
  el("line", { x1: r2(x + 3), y1: r2(y + 1), x2: r2(x + 3), y2: r2(y + h - 1), stroke: col, "stroke-width": 4, "stroke-dasharray": role.dash && role.dash !== "none" ? role.dash : undefined }, g);
  drawText(g, role.initial || "o", cx, y + 3, { size: font, weight: "600", family: p.mono, fill: role.color, length: iw });
  cx += iw + 2 + 1 + 4;
  drawText(g, d.name, cx, y + 3, { size: font, weight: "600", family: p.mono, fill: role.color, length: nw });
  cx += nw + 5;
  drawText(g, size, cx, y + 3, { size: font, family: p.mono, fill: p.c.muted, length: sw });
  return total;
}

/** Content of a node when the page has no layout (a test). A plain stack: label, then chips in rows. */
function drawEstimate(g: Element, item: NodeView | GroupView, size: { w: number; h: number }, p: Palette, quiet = false): void {
  let y = 10;
  const label = "label" in item ? item.label : "";
  y += drawText(g, label, 10, y, { size: 12, weight: "600", family: p.sans, fill: quiet ? p.c.muted : p.c.ink, width: size.w - 20 });
  const dims = "summary" in item ? (item.summary?.dims ?? []) : ((item as NodeView).dims ?? []);
  let x = 10;
  for (const d of dims) {
    const probe = measureText(d.name, 11, "600", p.mono) + measureText(String(d.size ?? "?"), 11, "400", p.mono) + 30;
    if (x + probe > size.w - 10 && x > 10) {
      x = 10;
      y += 24;
    }
    x += drawChip(g, x, y + 4, d, p) + 4;
  }
}


/** A status shape of a run badge: the `fail` square with a cross or the `warn` triangle with a bar, as the static badge draws them. */
function runShape(parent: Element, shape: "fail" | "warn", cx: number, cy: number, p: Palette): void {
  const r = 5;
  const k = r * 0.45;
  const g = el("g", { transform: `translate(${r2(cx)} ${r2(cy)})` }, parent);
  if (shape === "fail") {
    el("rect", { x: -r, y: -r, width: 2 * r, height: 2 * r, rx: 1.5, fill: p.status.fail }, g);
    el("path", { d: `M${-k} ${-k} L${k} ${k} M${-k} ${k} L${k} ${-k}`, fill: "none", stroke: p.c.card, "stroke-width": 1.6, "stroke-linecap": "round" }, g);
  } else {
    el("path", { d: `M0 ${-r} L${r * 1.05} ${r * 0.8} L${-r * 1.05} ${r * 0.8} Z`, fill: p.status.warn }, g);
    el("path", { d: `M0 ${-r * 0.35} V${r * 0.2}`, fill: "none", stroke: p.c.card, "stroke-width": 1.6, "stroke-linecap": "round" }, g);
    el("circle", { cx: 0, cy: r * 0.5, r: 0.9, fill: p.c.card }, g);
  }
}

/**
 * The lines of a run badge under a card, from the payload: muted mono caption, status lines in ink
 * with their shape. No frame, no fill. Returns the height the badge takes under the card.
 */
function drawRunBadge(g: Element, item: NodeView | GroupView, top: number, w: number, detail: Detail, p: Palette): number {
  const lines = "run" in item ? badgeLines(item.run, detail) : [];
  let n = 0;
  for (const l of lines) {
    const x0 = l.shape ? 14 : 0;
    const pieces = l.status ? [l.text] : wrapText(l.text, Math.max(w - x0, 40), 11, "400", p.mono);
    for (const piece of pieces) {
      const y = top + BADGE_GAP + BADGE_LINE * n;
      if (l.shape && piece === pieces[0]) runShape(g, l.shape, 5, y + 7, p);
      drawText(g, piece, x0, y, { size: 11, family: p.mono, fill: l.status ? p.c.ink : p.c.muted, lineHeight: BADGE_LINE });
      n++;
    }
  }
  return badgeHeight(n);
}

/** Height of the badge of a node as the export reserves it. Uses the estimate of the lines, the same text the page draws. */
function runBadgeHeight(item: NodeView | GroupView, detail: Detail, w: number, p: Palette): number {
  const lines = "run" in item ? badgeLines(item.run, detail) : [];
  let n = 0;
  for (const l of lines) n += l.status ? 1 : wrapText(l.text, Math.max(w - (l.shape ? 14 : 0), 40), 11, "400", p.mono).length;
  return badgeHeight(n);
}

/** Layer bands under everything: a faint strip with the level and its words. The math face draws a hair rule and no fill. */
function drawBands(parent: Element, bands: readonly BandBox[], p: Palette, family: string | undefined): void {
  for (const b of bands) {
    // A row band has a label column at the left. A column band has a label strip on top.
    const row = b.vertical !== false;
    const g = el("g", { transform: `translate(${r2(b.x)} ${r2(b.y)})`, "data-level": b.id }, parent);
    if (family === "math") {
      if (row) el("path", { d: `M0 0.4 H${r2(b.w)}`, fill: "none", stroke: p.c.hair, "stroke-width": 0.75 }, g);
      else el("path", { d: `M0.4 0 V${r2(b.h)}`, fill: "none", stroke: p.c.hair, "stroke-width": 0.75 }, g);
    } else {
      el("rect", { x: 0, y: 0, width: r2(b.w), height: r2(b.h), rx: 3, fill: p.c.faint }, g);
    }
    if (row) {
      const idH = drawText(g, b.id, 8, 8, { size: 13, weight: "600", family: p.sans, fill: p.c.ink });
      drawText(g, b.words, 8, 8 + idH + 2, { size: 11, family: p.sans, fill: p.c.muted, width: 96 - 8 });
    } else {
      const idW = measureText(b.id, 13, "600", p.sans);
      drawText(g, b.id, 8, 6, { size: 13, weight: "600", family: p.sans, fill: p.c.ink, length: idW });
      drawText(g, b.words, 8 + idW + 8, 8, { size: 11, family: p.sans, fill: p.c.muted });
    }
  }
}

const LINE_DASH: Record<EdgeLine, string | undefined> = { solid: undefined, dashed: "6 4", dotted: "1 4", double: undefined };

/** Build the standalone SVG document for the visible graph. */
export function buildExportSvg(input: ExportInput): ExportResult {
  const { payload, vg, layout, themeName, root, emph } = input;
  const frames = input.frames !== false;
  // Every drawn copy of an asset gets its own id suffix (`-a1`, `-a2`, ...), so the file has unique ids.
  let copies = 0;
  const nextSuffix = () => `-a${++copies}`;
  const p = palette(payload.themes?.[themeName]);
  const margin = 24;
  // The mode chips of the page header (CONCEPT, SCHEMATIC) are printed with the document badges.
  const docBadges: { text: string; tone?: string | null }[] = [
    ...(payload.badges ?? []),
    { text: modeWord(payload).toUpperCase(), tone: "mode" },
    ...(payload.schematic ? [{ text: "SCHEMATIC", tone: "mode" }] : []),
  ];
  const diff = input.diff ?? null;
  const detail: Detail = input.detail ?? payload.options?.detail ?? "full";
  // A diff figure prints its key line under the title, as the page does.
  const keyH = payload.diff ? 20 : 0;
  const titleH = (docBadges.length > 0 ? 72 : 44) + keyH;
  const width = Math.max(320, Math.ceil(layout.width) + 2 * margin - 32);
  const height = Math.ceil(layout.height) + 2 * margin + titleH - 32;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("width", String(width));
  svg.setAttribute("height", String(height));
  svg.setAttribute("font-family", p.sans);
  // Art that paints with currentColor (icons, notation) takes the ink of the theme.
  svg.setAttribute("color", p.c.ink);
  el("title", {}, svg, payload.title);
  el("desc", {}, svg, `${vg.nodes.length + vg.collapsed.length} nodes, ${vg.edges.length} edges. Exported from the okasa viewer.`);
  el("rect", { x: 0, y: 0, width, height, fill: p.c.canvas }, svg);
  drawText(svg, payload.title, margin, 14, { size: 18, weight: "600", family: p.sans, fill: p.c.ink, width: width - 2 * margin });
  // Document badges under the title, with their tone mark and word.
  let bx = margin;
  for (const b of docBadges) {
    const tone = b.tone ?? "neutral";
    const mark = tone === "ok" ? "\u2713 " : tone === "warn" ? "\u25B2 " : tone === "fail" ? "\u2715 " : tone === "unknown" ? "? " : "";
    const text = `${mark}${b.text}`;
    const tw = measureText(text, 11, "400", p.sans);
    const col = p.status[tone as keyof typeof p.status] ?? (tone === "mode" ? p.c.muted : p.c.ink);
    el("rect", { x: r2(bx), y: 36, width: r2(tw + 12), height: 18, rx: 3, fill: p.c.faint, stroke: p.c.hair, "stroke-width": 1 }, svg);
    el("text", { x: r2(bx + 6), y: 49, "font-size": 11, fill: col, "font-family": p.sans, textLength: r2(tw), lengthAdjust: "spacingAndGlyphs" }, svg, text);
    bx += tw + 20;
  }
  if (payload.diff) {
    const keyTop = docBadges.length > 0 ? 58 : 36;
    drawText(svg, payload.diff.key, margin, keyTop, { size: 11, family: p.sans, fill: p.c.ink, width: width - 2 * margin });
    const only = (payload.diff.only_in_a ?? []).length > 0 ? `Not in B: ${(payload.diff.only_in_a ?? []).join(", ")}` : "";
    if (only) drawText(svg, only, margin, keyTop + 14, { size: 11, family: p.sans, fill: p.c.muted, width: width - 2 * margin });
  }
  const world = el("g", { transform: `translate(${margin - 16} ${margin + titleH - 16})` }, svg);
  // Layer bands lie under the groups, nodes and edges.
  if ((input.bands ?? []).length > 0) drawBands(world, input.bands ?? [], p, payload.themes?.[themeName]?.family);

  const dim = (id: string) => (emph && !emph.nodes.has(id) ? 0.22 : undefined);

  // Open groups, outer first.
  for (const it of frames ? flattenOpen(vg) : []) {
    const box = layout.abs.get(it.id);
    if (!box) continue;
    const g = vg.expanded.find((x) => x.id === it.id)!;
    const gg = el("g", { transform: `translate(${r2(box.x)} ${r2(box.y)})` }, world);
    el(
      "rect",
      {
        x: 0.5,
        y: 0.5,
        width: r2(box.w - 1),
        height: r2(box.h - 1),
        rx: 6,
        fill: g.kind === "stage" ? p.c.faint : "none",
        stroke: g.kind === "each_of" ? p.c.edge : g.kind === "one_of" || g.kind === "variant" ? p.c.muted : p.c.hair,
        "stroke-width": 1,
        "stroke-dasharray": g.kind === "one_of" || g.kind === "variant" ? "5 4" : undefined,
      },
      gg,
    );
  }

  // Nodes and collapsed groups
  const items: { id: string; item: NodeView | GroupView; shape: ReturnType<typeof drawnShape>; dash?: string; collapsed?: boolean }[] = [
    ...vg.nodes.map((n) => ({ id: n.id, item: n as NodeView | GroupView, shape: drawnShape(n.shape) })),
    ...vg.collapsed.map((g) => ({ id: g.id, item: g as NodeView | GroupView, shape: "card" as const, collapsed: true, dash: g.kind === "one_of" || g.kind === "variant" ? "5 4" : undefined })),
  ];
  for (const it of items) {
    const box = layout.abs.get(it.id);
    if (!box) continue;
    const w = Math.round(box.w);
    const fullH = Math.round(box.h);
    const g = el("g", { transform: `translate(${r2(box.x)} ${r2(box.y)})`, opacity: dim(it.id) }, world);
    // The run badge sits under the card. The card outline stops above it.
    const badgeH = it.collapsed ? 0 : runBadgeHeight(it.item, detail, w, p);
    const h = fullH - badgeH;
    // A diff figure: a changed step keeps full weight and an ink outline, every other step is dimmed. No opacity.
    const changed = !!diff && diff.nodes.has(it.id);
    const quiet = !!diff && !changed;
    const isOp = "kind" in it.item && it.item.kind === "op";
    const isExt = "kind" in it.item && it.item.kind === "external";
    if (it.collapsed) {
      // One card with a heavy top bar. The same look as on screen.
      el("rect", { x: 0.5, y: 0.5, width: w - 1, height: h - 1, rx: 6, fill: p.c.faint, stroke: it.dash ? p.c.muted : p.c.edge, "stroke-width": 1, "stroke-dasharray": it.dash }, g);
      el("path", { d: `M0.5,6 Q0.5,0.5 6,0.5 H${w - 6} Q${w - 0.5},0.5 ${w - 0.5},6 V5.5 H0.5 Z`, fill: p.c.ink }, g);
      el("rect", { x: 0.5, y: 0.5, width: w - 1, height: 5, fill: p.c.ink, rx: 2 }, g);
    }
    for (const part of it.collapsed ? [] : outlineParts(it.shape, w, h)) {
      if (part.role === "line") el("path", { d: part.d, fill: "none", stroke: p.c.edge, "stroke-width": quiet ? 0.75 : 1 }, g);
      else if (part.role === "layer") el("path", { d: part.d, fill: p.c.card, stroke: p.c.edge, "stroke-width": quiet ? 0.75 : 1 }, g);
      else
        el(
          "path",
          {
            d: part.d,
            fill: it.shape === "frame" ? "none" : isExt ? p.c.canvas : p.c.card,
            stroke: changed ? p.c.ink : quiet ? p.c.edge : isOp ? p.c.ink : isExt ? p.c.muted : p.c.edge,
            "stroke-width": changed ? 1.5 : quiet ? 0.75 : isOp ? 1.5 : 1,
            "stroke-dasharray": it.dash,
          },
          g,
        );
    }
    const dom = root?.querySelector<HTMLElement>(`.react-flow__node[data-id="${typeof CSS !== "undefined" && CSS.escape ? CSS.escape(it.id) : it.id}"] .dn-node`);
    const drawn = dom ? drawFromDom(g, dom, p, payload, themeName, nextSuffix) : false;
    if (!drawn) {
      drawEstimate(g, it.item, { w, h }, p, quiet);
      const glyph = "glyph" in it.item ? it.item.glyph : null;
      if (glyph) drawArt(g, glyph, payload, themeName, 10, h - 10 - glyph.height, glyph.width, glyph.height, nextSuffix());
    }
    // The change line, last inside a changed step: `Δ config, shape`.
    const dl = payload.diff && "diff" in it.item ? diffLine(it.item.diff) : null;
    if (dl) drawText(g, dl, 8, h - 17, { size: 11, family: p.mono, fill: p.c.ink });
    if (badgeH > 0) drawRunBadge(g, it.item, h, w, detail, p);
  }
  // Edges run above the node faces, as on screen, so a short edge is never lost behind a card.
  const routes = new Map<string, Pt[]>();
  for (const ve of vg.edges) {
    let pts: Pt[] | undefined = layout.edges.get(ve.key);
    if (!pts) {
      const a = layout.abs.get(ve.source);
      const b = layout.abs.get(ve.target);
      if (!a || !b) continue;
      pts = straightRoute(a, b, true);
    }
    routes.set(ve.key, pts);
  }
  const decor = placeEdgeDecor(vg, layout, (e) => routes.get(e.key));
  const labelRects = decor.labels;
  let edgeIndex = 0;
  const edgeLayer = el("g", {}, world);
  for (const ve of vg.edges) {
    const pts = routes.get(ve.key);
    if (!pts) continue;
    const tone = ve.tone && p.status[ve.tone] ? p.status[ve.tone] : ve.tone === "info" ? p.c.ink : null;
    // A dependency is ink with an open head. A data edge is the edge colour with a filled head.
    // A diff dims every edge but those at a shape change: 0.75 px edge colour, never opacity.
    const diffDim = !!diff && (ve.kind === "control" || !diff.edges.has(ve.key));
    const color = diffDim ? p.c.edge : (tone ?? (ve.kind === "control" ? p.c.ink : p.c.edge));
    const sw = diffDim ? 0.75 : ve.kind === "data" ? 1.5 : ve.kind === "control" ? 1 : 1.1;
    const opacity = emph && (ve.kind === "control" || !emph.edges.has(ve.key)) ? 0.22 : ve.kind === "reference" ? 0.75 : undefined;
    const g = el("g", { id: `edge-${edgeIndex++}`, opacity }, edgeLayer);
    const d = roundedPath(pts, WIRE_RADIUS, 5);
    if (ve.line === "double") {
      el("path", { d, fill: "none", stroke: color, "stroke-width": 5 }, g);
      el("path", { d, fill: "none", stroke: p.c.canvas, "stroke-width": 1.8 }, g);
    } else {
      el("path", { d, fill: "none", stroke: color, "stroke-width": sw, "stroke-linecap": ve.line === "dotted" ? "round" : "butt", "stroke-linejoin": "round", "stroke-dasharray": LINE_DASH[ve.line] }, g);
    }
    const a = arrowAt(pts);
    if (a) {
      const tf = `translate(${r2(a.x)} ${r2(a.y)}) rotate(${r2(a.angle)})`;
      if (ve.kind === "control") el("path", { d: "M0.5,0 L-8,-4.2 L-8,4.2 Z", fill: p.c.canvas, stroke: color, "stroke-width": 1.3, "stroke-linejoin": "round", transform: tf }, g);
      else el("path", { d: "M0,0 L-7,-3.4 L-7,3.4 Z", fill: color, transform: tf }, g);
    }
    const mr = decor.marks.get(ve.key);
    const mid = mr ? { x: mr.x + mr.w / 2, y: mr.y + mr.h / 2 } : labelPoint(pts);
    if (mid && ve.tone) {
      const m = el("g", { transform: `translate(${r2(mid.x)} ${r2(mid.y)})` }, g);
      el("circle", { r: 7, fill: p.c.card, stroke: color, "stroke-width": 1.2 }, m);
      const glyph = ve.tone === "fail" ? "M-3.2 -3.2 L3.2 3.2 M3.2 -3.2 L-3.2 3.2" : ve.tone === "warn" ? "M0 -4 L4.2 3.2 H-4.2 Z" : ve.tone === "ok" ? "M-3.4 0.2 L-1 2.8 L3.6 -2.8" : "";
      if (glyph) el("path", { d: glyph, fill: "none", stroke: color, "stroke-width": 1.5, "stroke-linecap": "round", "stroke-linejoin": "round" }, m);
    }
  }

  // Without frames, the stage tag of each node above its top left corner, as on screen.
  if (!frames) {
    for (const it of items) {
      const box = layout.abs.get(it.id);
      const st = box ? stageTag(vg, it.id) : null;
      if (!box || !st) continue;
      const tw = measureText(st.tag, 11, "600", p.sans);
      const tg = el("g", { transform: `translate(${r2(box.x - 6)} ${r2(box.y - 9)})` }, world);
      el("rect", { x: 0, y: 0, width: r2(Math.max(18, tw + 8)), height: 18, rx: 3, fill: p.c.ink }, tg);
      el("text", { x: r2(Math.max(18, tw + 8) / 2), y: 13, "font-size": 11, "font-weight": "600", "text-anchor": "middle", fill: p.c.canvas, "font-family": p.sans }, tg, st.tag);
    }
  }
  // Headers of open groups, above the edges. The pill hides what runs behind the text.
  for (const it of frames ? flattenOpen(vg) : []) {
    const box = layout.abs.get(it.id);
    const g = vg.expanded.find((x) => x.id === it.id);
    if (!box || !g) continue;
    const gg = el("g", { transform: `translate(${r2(box.x + 4)} ${r2(box.y + 3)})` }, world);
    const tag = g.tag ? 26 : 0;
    const kind = g.kind !== "stage" ? kindTag(g.kind) : "";
    const labelW = measureText(g.label, 13, "600", p.sans);
    const subW = g.sublabel ? measureText(g.sublabel, 11, "400", p.sans) : 0;
    const kindW = kind ? measureText(kind, 11, "400", p.sans) : 0;
    const pillW = 8 + tag + labelW + (subW ? 8 + subW : 0) + (kindW ? 8 + kindW : 0) + 8;
    el("rect", { x: 0, y: 0, width: r2(Math.min(pillW, box.w - 8)), height: 26, rx: 5, fill: g.kind === "stage" ? p.c.faint : p.c.canvas }, gg);
    let x = 8;
    if (g.tag) {
      el("rect", { x, y: 4, width: 18, height: 18, rx: 3, fill: p.c.ink }, gg);
      el("text", { x: x + 9, y: 17, "font-size": 11, "font-weight": "600", "text-anchor": "middle", fill: p.c.canvas, "font-family": p.sans }, gg, g.tag.slice(0, 2));
      x += 26;
    }
    drawText(gg, g.label, x, 5, { size: 13, weight: "600", family: p.sans, fill: p.c.ink, length: labelW });
    x += labelW + 8;
    if (g.sublabel) {
      drawText(gg, g.sublabel, x, 7, { size: 11, family: p.sans, fill: p.c.muted, length: subW });
      x += subW + 8;
    }
    if (kind) drawText(gg, kind, x, 7, { size: 11, family: p.sans, fill: p.c.muted, length: kindW });
  }

  // Edge labels, on top of everything, each on its free spot with a canvas-coloured backing.
  for (const ve of vg.edges) {
    const label = edgeLabelText(ve);
    const at = labelRects.get(ve.key);
    if (!label || !at || at.hidden) continue;
    const g = el("g", { opacity: emph && (ve.kind === "control" || !emph.edges.has(ve.key)) ? 0.6 : undefined }, world);
    el("rect", { x: r2(at.x), y: r2(at.y), width: r2(at.w), height: r2(at.h), rx: 3, fill: p.c.canvas }, g);
    const shown = at.text ?? label;
    const tw = measureText(shown, 11, "400", p.sans);
    el("text", { x: r2(at.x + at.w / 2 - tw / 2), y: r2(at.y + 12), "font-size": 11, fill: diff ? (diff.edges.has(ve.key) && ve.kind !== "control" ? p.c.ink : p.c.muted) : ve.kind === "control" ? p.c.ink : p.c.muted, "font-family": p.sans, textLength: r2(tw), lengthAdjust: "spacingAndGlyphs" }, g, shown);
  }
  const text = new XMLSerializer().serializeToString(svg);
  return { svg: `<?xml version="1.0" encoding="UTF-8"?>\n${text}\n`, width, height, origin: { x: margin - 16, y: margin + titleH - 16 } };
}

function flattenOpen(vg: VisibleGraph): { id: string }[] {
  const out: { id: string }[] = [];
  const walk = (items: VisibleGraph["tree"]) => {
    for (const t of items) {
      if (t.type === "group") out.push({ id: t.id });
      walk(t.children);
    }
  };
  walk(vg.tree);
  return out;
}

/** Draw an SVG text onto a canvas at a scale. The image comes from a blob URL, which the page policy allows (`img-src blob:`). Needs a browser. */
export function svgToCanvas(svg: string, width: number, height: number, scale = 2): Promise<HTMLCanvasElement> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml;charset=utf-8" }));
    const img = new Image();
    img.onload = () => {
      try {
        // Browsers refuse very large canvases. Lower the scale for a very large figure.
        const k = Math.min(scale, 16000 / width, 16000 / height, Math.sqrt(120_000_000 / (width * height)));
        const canvas = document.createElement("canvas");
        canvas.width = Math.max(1, Math.floor(width * k));
        canvas.height = Math.max(1, Math.floor(height * k));
        const ctx = canvas.getContext("2d");
        if (!ctx) throw new Error("no canvas");
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
        URL.revokeObjectURL(url);
        resolve(canvas);
      } catch (e) {
        URL.revokeObjectURL(url);
        reject(e);
      }
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("The browser could not read the SVG"));
    };
    img.src = url;
  });
}

/** Draw an SVG text onto a canvas at a scale and return a PNG blob. Needs a browser. */
export async function svgToPng(svg: string, width: number, height: number, scale = 2): Promise<Blob> {
  const canvas = await svgToCanvas(svg, width, height, scale);
  return new Promise((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("PNG export failed"))), "image/png"));
}

/** Download a blob with an anchor. No script element, no network. */
export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.rel = "noopener";
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export function exportFileName(payload: ViewPayload, ext: string): string {
  const base = payload.id.replace(/[^A-Za-z0-9._-]+/g, "_").slice(0, 60) || "okasa";
  return `${base}.${ext}`;
}
