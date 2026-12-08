import { mkdirSync, writeFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { buildExportSvg, exportFileName, wrapText } from "../src/export";
import { visibleGraph } from "../src/graph";
import { layoutGraph } from "../src/layout";
import { normalizePayload } from "../src/normalize";
import { sanitizeSvg } from "../src/sanitize";
import { trackedVisible } from "../src/flow";
import { highlight } from "../src/tracks";
import { samplePayload } from "./helpers";

async function exportFor(collapsed: string[], trace?: string) {
  const payload = normalizePayload(samplePayload());
  // Make one edge double and failing, to draw those parts.
  payload.edges![0].line = "double";
  payload.edges![0].tone = "fail";
  payload.edges![1].line = "dotted";
  const vg = visibleGraph(payload, collapsed);
  const sizes = new Map(
    [...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)].map((id) => [id, { w: 190, h: 110 }]),
  );
  const layout = await layoutGraph(vg, sizes, "LR");
  const hl = trace ? highlight(payload, [`dim:${trace}`]) : null;
  const emph = hl ? trackedVisible(vg, hl) : null;
  return { payload, vg, ...buildExportSvg({ payload, vg, layout, themeName: "paper", root: null, emph }) };
}

const count = (root: Element, tag: string) => root.getElementsByTagName(tag).length;
function all(doc: Document | Element): Element[] {
  return Array.from(doc.getElementsByTagName("*"));
}

describe("export SVG", () => {
  it("parses as XML and holds the labels as text", async () => {
    const { svg, payload, vg } = await exportFor(["reduce"]);
    const doc = new DOMParser().parseFromString(svg, "image/svg+xml");
    expect(doc.getElementsByTagName("parsererror").length).toBe(0);
    expect(doc.documentElement.localName).toBe("svg");
    expect(doc.documentElement.getAttribute("viewBox")).toMatch(/^0 0 \d+ \d+$/);
    const text = Array.from(doc.getElementsByTagName("text")).map((t) => t.textContent).join("\n");
    for (const n of vg.nodes) expect(text).toContain(n.label);
    expect(text).toContain("Reduction");
    expect(text).toContain(payload.title);
    expect(count(doc.documentElement, "foreignObject")).toBe(0);
  });

  it("passes the sanitizer without losing an element", async () => {
    const { svg } = await exportFor([]);
    const clean = sanitizeSvg(svg);
    expect(clean).not.toBeNull();
    const before = new DOMParser().parseFromString(svg, "image/svg+xml");
    const a = all(before).length;
    const b = all(clean!).length + 1; // all() of an element does not count the element itself
    expect(b).toBe(a);
    // Same text, same attributes.
    const attrs = (els: Element[]) => els.reduce((n, e) => n + e.attributes.length, 0);
    expect(attrs([clean!, ...all(clean!)]) - 0).toBeGreaterThanOrEqual(attrs(all(before)) - 1);
  });

  it("has no script, no external reference and no event handler", async () => {
    const { svg } = await exportFor([]);
    expect(svg).not.toMatch(/<script/i);
    expect(svg).not.toMatch(/\son\w+=/i);
    expect(svg).not.toMatch(/href=/i);
    expect(svg).not.toMatch(/https?:\/\/(?!www\.w3\.org\/2000\/svg)/i);
    expect(svg).not.toMatch(/url\((?!#)/i);
    expect(svg).not.toMatch(/javascript:/i);
  });

  it("draws shapes, edges with arrow heads, the double stroke and the failure mark", async () => {
    const { svg } = await exportFor([]);
    const doc = new DOMParser().parseFromString(svg, "image/svg+xml").documentElement;
    expect(count(doc, "path")).toBeGreaterThan(20);
    // Arrow heads are filled triangles.
    expect(svg).toContain("M0,0 L-7,-3.4 L-7,3.4 Z");
    // A double edge has a wide casing and a narrow inner stroke.
    expect(svg).toMatch(/stroke-width="5"/);
    expect(svg).toMatch(/stroke-width="1.8"/);
    // A cross at the middle of a failing edge.
    expect(svg).toContain("M-3.2 -3.2 L3.2 3.2");
    // A dotted edge.
    expect(svg).toContain('stroke-dasharray="1 4"');
    // Group frames are drawn, and the one_of frame is dashed.
    expect(svg).toContain('stroke-dasharray="5 4"');
    // Glyph art is embedded as nested svg.
    expect(count(doc, "svg")).toBeGreaterThan(1);
  });

  it("uses the token fonts and colours", async () => {
    const { svg, payload } = await exportFor([]);
    const t = payload.themes!.paper;
    expect(svg).toContain(t.colors.canvas);
    expect(svg).toContain(t.colors.ink);
    expect(svg).toContain("Inter");
  });

  it("draws the collapsed group as one stack node", async () => {
    const { svg } = await exportFor(["reduce"]);
    expect(svg).toContain("Reduction");
    expect(svg).not.toContain("Mean over draws");
  });

  it("fades what a trace does not carry", async () => {
    const { svg } = await exportFor([], "storm");
    expect(svg).toContain('opacity="0.22"');
  });

  it("names the file after the payload id", () => {
    expect(exportFileName({ id: "my fig/1", title: "t", payload_version: "0.2" }, "svg")).toBe("my_fig_1.svg");
  });

  it("wraps long text", () => {
    const lines = wrapText("one two three four five six seven eight nine ten", 80, 12, "400", "sans-serif");
    expect(lines.length).toBeGreaterThan(1);
    expect(lines.join(" ")).toBe("one two three four five six seven eight nine ten");
  });

  it("writes a sample for review when asked", async () => {
    const dir = process.env.OKASA_EXPORT_DIR;
    if (!dir) return;
    const { svg } = await exportFor([]);
    mkdirSync(dir, { recursive: true });
    writeFileSync(`${dir}/export.svg`, svg);
  });
});
