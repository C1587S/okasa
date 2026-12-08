import { describe, expect, it } from "vitest";
import { to03 } from "./helpers";
import { buildExportSvg } from "../src/export";
import { visibleGraph } from "../src/graph";
import { edgeLabelText } from "../src/labels";
import { layoutGraph } from "../src/layout";
import { normalizePayload } from "../src/normalize";
import { sanitizeSvg } from "../src/sanitize";
import slurm from "../../tests/fixtures/view/slurm_stages.payload.json";

/** The export must match the screen. These tests use the slurm_stages fixture. */
async function slurmExport(collapsed: string[] = []) {
  const payload = normalizePayload(to03(slurm));
  const vg = visibleGraph(payload, collapsed);
  const sizes = new Map([...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)].map((id) => [id, { w: 230, h: 150 }]));
  const layout = await layoutGraph(vg, sizes, "LR", "flow");
  const out = buildExportSvg({ payload, vg, layout, themeName: "paper", root: null });
  const doc = new DOMParser().parseFromString(out.svg, "image/svg+xml");
  return { payload, vg, layout, out, doc };
}

describe("export matches the screen (slurm_stages fixture)", () => {
  it("holds one path group per visible edge, with its arrow head", async () => {
    const { vg, doc } = await slurmExport();
    const groups = Array.from(doc.querySelectorAll("g[id^='edge-']"));
    expect(groups).toHaveLength(vg.edges.length);
    for (const g of groups) expect(g.querySelectorAll("path").length).toBeGreaterThanOrEqual(2); // line and arrow head
    // The failing, doubled dependency is not lost.
    expect(doc.querySelectorAll("g[id^='edge-'] path[stroke-width='5']").length).toBeGreaterThan(0);
  });

  it("holds every edge label as text", async () => {
    const { vg, doc } = await slurmExport();
    const texts = Array.from(doc.getElementsByTagName("text")).map((t) => t.textContent);
    for (const e of vg.edges) {
      const label = edgeLabelText(e);
      if (label) expect(texts).toContain(label);
    }
    expect(texts).toContain("afternotok");
  });

  it("draws edges above the nodes, and the labels above the edges", async () => {
    const { doc } = await slurmExport();
    const world = Array.from(doc.documentElement.children).find((g) => g.tagName === "g")!;
    const kids = Array.from(world.children);
    const edgeLayer = kids.findIndex((k) => !!k.querySelector("g[id^='edge-']"));
    expect(edgeLayer).toBeGreaterThan(0);
    // Everything before the edge layer is a frame or a node face.
    for (const k of kids.slice(0, edgeLayer)) expect(k.querySelector("g[id^='edge-']")).toBeNull();
    // Labels (a canvas-coloured backing and a text) come after the edge layer.
    const labels = kids.slice(edgeLayer + 1).filter((k) => k.children.length === 2 && k.children[0].tagName === "rect" && k.children[1].tagName === "text");
    expect(labels.length).toBeGreaterThan(0);
  });

  it("draws a dependency in ink with an open head and a data edge in the edge colour with a filled head", async () => {
    const { payload, vg, doc } = await slurmExport();
    const light = payload.themes!.paper.colors;
    const idxOf = (kind: string) => vg.edges.findIndex((e) => e.kind === kind && !e.tone);
    const dep = doc.querySelector(`g[id='edge-${idxOf("control")}']`)!;
    const data = doc.querySelector(`g[id='edge-${idxOf("data")}']`)!;
    expect(dep.querySelector("path[stroke]")!.getAttribute("stroke")).toBe(light.ink);
    expect(dep.querySelector("path[d^='M0.5,0']")!.getAttribute("fill")).toBe(light.canvas);
    expect(data.querySelector("path[stroke]")!.getAttribute("stroke")).toBe(light.edge);
    expect(data.querySelector("path[d^='M0,0']")!.getAttribute("fill")).toBe(light.edge);
  });

  it("keeps a gap between a chip name and its size, and forces the measured widths", async () => {
    const { vg, doc } = await slurmExport();
    const texts = Array.from(doc.getElementsByTagName("text"));
    let pairs = 0;
    for (const n of vg.nodes) {
      for (const d of n.dims ?? []) {
        const size = d.size == null ? "?" : d.size.toLocaleString("en-US");
        const i = texts.findIndex((t, k) => t.textContent === d.name && texts[k + 1]?.textContent === size);
        expect(i, `${n.id} ${d.name} ${size}`).toBeGreaterThanOrEqual(0);
        const a = texts[i];
        const b = texts[i + 1];
        const end = Number(a.getAttribute("x")) + Number(a.getAttribute("textLength"));
        // The size starts right of the end of the name, with a gap.
        expect(Number(b.getAttribute("x"))).toBeGreaterThanOrEqual(end + 2);
        expect(a.getAttribute("textLength")).not.toBeNull();
        expect(b.getAttribute("textLength")).not.toBeNull();
        pairs++;
      }
    }
    expect(pairs).toBeGreaterThan(5);
  });

  it("prints the role initial of every chip", async () => {
    const { doc, payload } = await slurmExport();
    const initials = new Set(Object.values(payload.themes!.paper.roles).map((r) => r.initial));
    const texts = Array.from(doc.getElementsByTagName("text")).map((t) => t.textContent ?? "");
    expect(texts.some((t) => initials.has(t))).toBe(true);
  });

  it("draws a collapsed group as one card with a heavy top bar", async () => {
    const { doc, vg, payload } = await slurmExport(["simulate"]);
    expect(vg.collapsed.map((g) => g.id)).toEqual(["simulate"]);
    const text = Array.from(doc.getElementsByTagName("text")).map((t) => t.textContent);
    expect(text).toContain("Simulate");
    const ink = payload.themes!.paper.colors.ink;
    expect(Array.from(doc.getElementsByTagName("rect")).some((r) => r.getAttribute("fill") === ink && r.getAttribute("height") === "5")).toBe(true);
  });

  it("passes the sanitizer without losing a text", async () => {
    const { out, doc } = await slurmExport();
    const clean = sanitizeSvg(out.svg);
    expect(clean).not.toBeNull();
    expect(clean!.getElementsByTagName("text").length).toBe(doc.getElementsByTagName("text").length);
    expect(out.svg).not.toMatch(/<foreignObject|<script|xlink/i);
    // The one reference: a use that places a stored outline of the exported document.
    const refs = [...out.svg.matchAll(/<(\w+)\b[^>]*\shref="([^"]*)"/g)];
    expect(refs.length).toBe((out.svg.match(/href=/g) ?? []).length);
    for (const [, tag, href] of refs) {
      expect(tag).toBe("use");
      expect(doc.getElementById(href.replace(/^#/, ""))?.localName).toBe("path");
    }
  });
});
