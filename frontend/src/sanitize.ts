/**
 * SVG sanitizer. Python already sanitizes assets. The viewer does it again.
 * It parses the text as XML and builds a new tree from an allowlist.
 * Nothing from the input tree is moved into the output tree.
 * The one reference it keeps is a `use` that places a `path` of the same asset's `defs`.
 */

const SVG_NS = "http://www.w3.org/2000/svg";

export const ALLOWED_ELEMENTS: ReadonlySet<string> = new Set([
  "svg",
  "g",
  "path",
  "rect",
  "circle",
  "ellipse",
  "line",
  "polyline",
  "polygon",
  "text",
  "tspan",
  "title",
  "desc",
  "defs",
  "use",
  "clipPath",
  "linearGradient",
  "stop",
]);

export const ALLOWED_ATTRIBUTES: ReadonlySet<string> = new Set([
  // geometry
  "x",
  "y",
  "x1",
  "y1",
  "x2",
  "y2",
  "cx",
  "cy",
  "r",
  "rx",
  "ry",
  "width",
  "height",
  "d",
  "points",
  "dx",
  "dy",
  "viewBox",
  "preserveAspectRatio",
  "transform",
  // presentation
  "fill",
  "color",
  "fill-opacity",
  "fill-rule",
  "clip-rule",
  "stroke",
  "stroke-width",
  "stroke-linecap",
  "stroke-linejoin",
  "stroke-dasharray",
  "stroke-dashoffset",
  "stroke-opacity",
  "stroke-miterlimit",
  "opacity",
  "font-family",
  "font-size",
  "font-weight",
  "font-style",
  "text-anchor",
  "dominant-baseline",
  "letter-spacing",
  "vector-effect",
  "textLength",
  "lengthAdjust",
  // structure
  "id",
  "clip-path",
  "clipPathUnits",
  // gradients
  "offset",
  "stop-color",
  "stop-opacity",
  "gradientUnits",
  "gradientTransform",
  "x1",
  "x2",
]);

/** `data-*` attributes carry ids and roles. They are plain text, never markup or a URL. */
export function isDataAttribute(name: string): boolean {
  return /^data-[a-z][a-z0-9-]*$/.test(name);
}

export function isPlainText(value: string): boolean {
  return value.length <= 200 && /^[\p{L}\p{N} _.,:;/+\-@#%()\[\]|*·→–]*$/u.test(value) && !/javascript:|data:|url\(|:\/\/|<|>|&#/i.test(value);
}

/** Attributes whose value can hold `url(...)`. */
const URL_ATTRIBUTES: ReadonlySet<string> = new Set(["fill", "stroke", "clip-path"]);

/** Reject any value that could load or run something. */
export function isSafeValue(name: string, value: string): boolean {
  const v = value.replace(/[\u0000- ]+/g, "").toLowerCase();
  if (v.includes("javascript:") || v.includes("data:") || v.includes("expression(")) return false;
  if (v.includes("@import") || v.includes("&#") || v.includes("<")) return false;
  if (v.includes("url(")) {
    if (!URL_ATTRIBUTES.has(name)) return false;
    // Only local references: url(#id), with optional quotes.
    const re = /url\((['"]?)#[A-Za-z0-9_.:-]+\1\)/g;
    const rest = v.replace(re, "");
    if (rest.includes("url(")) return false;
  }
  return true;
}

/** The only reference a `use` may hold: `#` and an id. No URL, no `data:`, no other document. */
const LOCAL_REF = /^#[A-Za-z_][A-Za-z0-9_.-]*$/;

function insideDefs(el: Element, root: Element): boolean {
  for (let p = el.parentElement; p && p !== root; p = p.parentElement) if (p.localName === "defs") return true;
  return false;
}

/**
 * A `use` places one outline of the asset's own `defs`. It is kept only when its `href` names exactly
 * one element of the same sanitized asset, that element is a `path` inside a `defs`, and no `use` sits in that path.
 * A `use` inside a `defs` is dropped. Anything else is dropped with the element. The check runs on the new tree.
 */
function keepLocalUses(root: Element): void {
  const ids = new Map<string, Element[]>();
  for (const el of [root, ...Array.from(root.querySelectorAll("[id]"))]) {
    if (!el.hasAttribute("id")) continue;
    const id = el.getAttribute("id") ?? "";
    ids.set(id, [...(ids.get(id) ?? []), el]);
  }
  const refused: Element[] = [];
  for (const use of Array.from(root.getElementsByTagNameNS(SVG_NS, "use"))) {
    const found = ids.get((use.getAttribute("href") ?? "").slice(1)) ?? [];
    const target = found.length === 1 ? found[0] : null;
    const ok =
      target !== null &&
      target.localName === "path" &&
      insideDefs(target, root) &&
      !insideDefs(use, root) &&
      target.getElementsByTagNameNS(SVG_NS, "use").length === 0;
    if (!ok) refused.push(use);
  }
  for (const use of refused) use.remove();
}

function copyNode(src: Element, doc: Document): Element | null {
  if (src.namespaceURI !== SVG_NS) return null;
  const name = src.localName;
  if (!ALLOWED_ELEMENTS.has(name)) return null;
  const out = doc.createElementNS(SVG_NS, name);
  for (const attr of Array.from(src.attributes)) {
    if (name === "use" && attr.localName === "href" && attr.namespaceURI) return null; // xlink:href
    if (attr.namespaceURI) continue; // drops xlink:href, xml:*, xmlns:*
    const an = attr.localName;
    if (name === "use" && an === "href") {
      if (LOCAL_REF.test(attr.value)) out.setAttribute("href", attr.value);
      continue;
    }
    if (isDataAttribute(an)) {
      // data-node, data-role and the like: plain text only.
      if (!isPlainText(attr.value)) continue;
      out.setAttribute(an, attr.value);
      continue;
    }
    if (!ALLOWED_ATTRIBUTES.has(an)) continue;
    if (!isSafeValue(an, attr.value)) continue;
    out.setAttribute(an, attr.value);
  }
  if (name === "use") return out.hasAttribute("href") ? out : null; // a use keeps no children
  for (const child of Array.from(src.childNodes)) {
    if (child.nodeType === 1) {
      const c = copyNode(child as Element, doc);
      if (c) out.appendChild(c);
    } else if (child.nodeType === 3 || child.nodeType === 4) {
      if (name === "text" || name === "tspan" || name === "title" || name === "desc") {
        out.appendChild(doc.createTextNode(child.nodeValue ?? ""));
      }
    }
  }
  return out;
}

/**
 * Parse and sanitize one SVG document. Returns a detached `svg` element or `null`.
 * The input is never inserted into the page.
 */
export function sanitizeSvg(text: string, doc: Document = document): SVGSVGElement | null {
  if (typeof text !== "string" || text.length === 0 || text.length > 2_000_000) return null;
  let parsed: Document;
  try {
    parsed = new DOMParser().parseFromString(text, "image/svg+xml");
  } catch {
    return null;
  }
  const root = parsed.documentElement;
  if (!root || root.localName !== "svg" || parsed.getElementsByTagName("parsererror").length > 0) {
    return null;
  }
  const clean = copyNode(root, doc);
  if (!clean || clean.localName !== "svg") return null;
  keepLocalUses(clean);
  return clean as SVGSVGElement;
}

/** Elements of the strict icon profile. No text, no definitions, no references. */
export const ICON_ELEMENTS: ReadonlySet<string> = new Set(["svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon"]);
/** Attributes of the strict icon profile. Colours are checked apart. */
export const ICON_ATTRIBUTES: ReadonlySet<string> = new Set([
  "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "width", "height", "d", "points", "viewBox",
  "fill", "fill-rule", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-dasharray",
  "opacity", "fill-opacity", "stroke-opacity", "transform",
]);
const ICON_COLOUR = /^(none|currentColor)$/;

function copyIcon(src: Element, doc: Document, depth: number, budget: { n: number }): Element | null {
  if (src.namespaceURI !== SVG_NS || !ICON_ELEMENTS.has(src.localName) || depth > 8 || ++budget.n > 200) return null;
  const out = doc.createElementNS(SVG_NS, src.localName);
  for (const attr of Array.from(src.attributes)) {
    if (attr.namespaceURI) continue;
    const an = attr.localName;
    if (!ICON_ATTRIBUTES.has(an)) continue;
    const v = attr.value;
    if (!isSafeValue(an, v) || /url\(|data:/i.test(v)) continue;
    if ((an === "fill" || an === "stroke") && !ICON_COLOUR.test(v.trim())) continue;
    if (an === "transform" && !/^\s*translate\(\s*-?[\d.]+(?:[\s,]+-?[\d.]+)?\s*\)\s*$/.test(v)) continue;
    out.setAttribute(an, v);
  }
  for (const child of Array.from(src.children)) {
    const c = copyIcon(child, doc, depth + 1, budget);
    if (c) out.appendChild(c);
  }
  return out;
}

/**
 * Sanitize an icon with the strict profile: the nine drawing elements, geometry and stroke attributes,
 * colours `none` and `currentColor` only, `translate` as the only transform. Anything else is dropped. Python sanitized
 * the pack already. The viewer does it again before it embeds an icon.
 */
export function sanitizeIcon(text: string, doc: Document = document): SVGSVGElement | null {
  if (typeof text !== "string" || text.length === 0 || text.length > 32_768 || /<!DOCTYPE|<!ENTITY|<\?/i.test(text)) return null;
  let parsed: Document;
  try {
    parsed = new DOMParser().parseFromString(text, "image/svg+xml");
  } catch {
    return null;
  }
  const root = parsed.documentElement;
  if (!root || root.localName !== "svg" || parsed.getElementsByTagName("parsererror").length > 0) return null;
  const clean = copyIcon(root, doc, 0, { n: 0 });
  return clean && clean.localName === "svg" ? (clean as SVGSVGElement) : null;
}

const iconCache = new Map<string, SVGSVGElement | null>();

/** Sanitize an icon once per asset text. Returns a fresh clone each call. */
export function sanitizedIcon(text: string | undefined): SVGSVGElement | null {
  if (!text) return null;
  let hit = iconCache.get(text);
  if (hit === undefined) {
    hit = sanitizeIcon(text);
    if (iconCache.size > 2000) iconCache.clear();
    iconCache.set(text, hit);
  }
  return hit ? (hit.cloneNode(true) as SVGSVGElement) : null;
}

const cache = new Map<string, SVGSVGElement | null>();

/** Sanitize once per asset text. Returns a fresh clone each call. */
export function sanitizedClone(text: string | undefined): SVGSVGElement | null {
  if (!text) return null;
  let hit = cache.get(text);
  if (hit === undefined) {
    hit = sanitizeSvg(text);
    if (cache.size > 2000) cache.clear();
    cache.set(text, hit);
  }
  return hit ? (hit.cloneNode(true) as SVGSVGElement) : null;
}
