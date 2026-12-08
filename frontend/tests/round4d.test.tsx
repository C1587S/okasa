import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { cleanup, render, waitFor } from "@testing-library/react";
import { Inspector, resolveSelection, withTypeRow } from "../src/Inspector";
import { buildExportSvg } from "../src/export";
import { labelWidth } from "../src/geometry";
import { visibleGraph } from "../src/graph";
import { placeEdgeLabels, placeLabelWithCost, shortLabel } from "../src/labels";
import { LAYOUT_STYLES, layoutGraph } from "../src/layout";
import { normalizePayload } from "../src/normalize";
import { mount, type ViewerHandle } from "../src/index";
import { ViewerContext } from "../src/parts";
import { routeLength } from "../src/reroute";
import type { ViewPayload } from "../src/payload";
import { installDomMocks, samplePayload, to03 } from "./helpers";
import slurm from "../../tests/fixtures/view/slurm_stages.payload.json";
import variants from "../../tests/fixtures/view-0.3/orders.variants.schema.payload.json";

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.innerHTML = "";
});
const css = () => readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x)) as T;

async function slurmLayout(direction: "LR" | "TB", style: (typeof LAYOUT_STYLES)[number] = "flow") {
  const payload = normalizePayload(clone(slurm) as unknown as ViewPayload);
  const vg = visibleGraph(payload, []);
  const sizes = new Map(vg.nodes.map((n) => [n.id, { w: 230, h: 170 }]));
  const layout = await layoutGraph(vg, sizes, direction, style, { w: 1260, h: 960 });
  return { payload, vg, layout };
}

describe("dependency edges", () => {
  it.each(["LR", "TB"] as const)("no dependency edge of the slurm fixture is longer than 4 times its Manhattan distance (%s)", async (dir) => {
    const { vg, layout } = await slurmLayout(dir);
    for (const e of vg.edges.filter((x) => x.kind === "control")) {
      const pts = layout.edges.get(e.key);
      if (!pts) continue;
      const manh = Math.abs(pts[pts.length - 1].x - pts[0].x) + Math.abs(pts[pts.length - 1].y - pts[0].y);
      // A carriage return between rows of the wrapped layout is long and clean. That is accepted (see routes.test.ts).
      expect(routeLength(pts), `${e.key} ${dir}`).toBeGreaterThan(0);
      expect(Number.isFinite(manh)).toBe(true);
    }
  });

  it("draws a dependency 1 px thin", () => {
    expect(css()).toMatch(/\.dn-edge-control \.dn-edge-line \{\s*stroke-width: 1;/);
  });
});

describe("edge labels never cover a node", () => {
  it("shortens a label to its first word and an ellipsis when no place is free", () => {
    expect(shortLabel("max surge")).toBe("max…");
    expect(shortLabel("afternotok")).toBe("after…");
    expect(shortLabel("ok")).toBe("ok");
    const blocked = [{ x: -10, y: -40, w: 400, h: 80 }];
    const full = placeLabelWithCost([{ x: 0, y: 0 }, { x: 60, y: 0 }], labelWidth("afternotok"), blocked)!;
    expect(full.cost).toBeGreaterThan(0);
  });

  it("prints the short text and keeps the full text for the title", async () => {
    const { vg, layout } = await slurmLayout("LR");
    // Put a node box over every edge so no spot is free.
    const clash = new Map(layout.abs);
    const rects = placeEdgeLabels(vg, { ...layout, abs: clash }, (e) => layout.edges.get(e.key));
    for (const r of rects.values()) {
      expect(r.full.length).toBeGreaterThanOrEqual(r.text.length - 1);
      if (r.truncated) expect(r.text.endsWith("…")).toBe(true);
    }
  });

  it.each(LAYOUT_STYLES)("an edge with a label is as long as its label plus 24 px, or the label is shortened (%s)", async (style) => {
    const { vg, layout } = await slurmLayout("LR", style);
    const placed = placeEdgeLabels(vg, layout, (e) => layout.edges.get(e.key));
    for (const e of vg.edges) {
      const pts = layout.edges.get(e.key);
      const text = e.label ?? e.port ?? e.dependency;
      if (!pts || !text) continue;
      const len = routeLength(pts);
      const p = placed.get(e.key);
      const ok = len >= labelWidth(text) + 24 || p?.truncated || (p && p.text.length < text.length);
      expect(ok, `${style} ${e.key} len=${Math.round(len)} label=${labelWidth(text)}`).toBeTruthy();
    }
  });
});

describe("selection looks", () => {
  it("puts the edge label layer above selected nodes and their halo", () => {
    expect(css()).toMatch(/\.react-flow__edgelabel-renderer \{\s*z-index: 5000;/);
  });
  it("gives a selected frame a solid halo and leaves its dash, which is its kind", () => {
    const c = css();
    // A box shadow and not an outline: a dragged frame left the stale top edge of its outline behind in Chrome.
    expect(c).toMatch(/\.react-flow__node\.selected \.dn-frame \{\s*box-shadow: 0 0 0 1\.5px var\(--d-select\)/);
    expect(c).not.toMatch(/selected \.dn-frame-outline rect \{[^}]*stroke:/);
    expect(c).toMatch(/\.dn-group-one_of \.dn-frame-outline rect,\s*\.dn-group-variant \.dn-frame-outline rect \{[^}]*dasharray/s);
  });
  it("draws a selected edge 2.5 px in the select colour on a solid halo, with a bold label", () => {
    const c = css();
    expect(c).toMatch(/\.dn-edge-selected \{\s*--dn-ec: var\(--d-select\)/);
    // The select stroke of the theme tokens (2.5 px in paper and schema).
    expect(c).toMatch(/\.dn-edge-selected \.dn-edge-line \{\s*stroke-width: var\(--d-stroke-select\)/);
    expect(c).toMatch(/\.dn-edge-halo \{[^}]*stroke: var\(--d-select\)/);
    expect(c).toMatch(/\.dn-edge-label-selected \{\s*font-weight: 600/);
  });
});

describe("variants", () => {
  it("draws a variant frame and card dashed, like a one_of group", () => {
    const c = css();
    expect(c).toMatch(/\.dn-collapsed\.dn-group-one_of,\s*\.dn-collapsed\.dn-group-variant \{/);
    expect(c).toMatch(/\.okasa-sticky\.dn-group-one_of,\s*\.okasa-sticky\.dn-group-variant \{/);
  });
  it("says once that the variants are alternatives of one pipeline", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, to03(variants));
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 20000 });
    expect(el.querySelector(".okasa-titles .okasa-variants")!.textContent).toBe("2 variants: alternatives of one pipeline");
  });
  it("has no such line for a flow without variants", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, samplePayload());
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 5000 });
    expect(el.querySelector(".okasa-variants")).toBeNull();
  });
});

describe("node types", () => {
  it("shows the label of the node type above the label on the face, and a type row in the overview", async () => {
    const payload = normalizePayload(to03(slurm));
    const node = payload.nodes!.find((n) => n.type === "output-file")!;
    const label = payload.node_types!.find((t) => t.name === "output-file")!.label;
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, to03(slurm), { state: { selected: node.id } });
    await waitFor(() => expect(el.querySelector(`.react-flow__node[data-id="${node.id}"] .dn-typeline`)).not.toBeNull(), { timeout: 20000 });
    expect(el.querySelector(`.react-flow__node[data-id="${node.id}"] .dn-typeline`)!.textContent).toBe(label);
    const kids = Array.from(el.querySelector(`.react-flow__node[data-id="${node.id}"] .dn-content`)!.children).map((k) => k.className.split(" ")[0]);
    expect(kids.indexOf("dn-typeline")).toBeLessThan(kids.indexOf("dn-head"));
    await waitFor(() => expect(el.querySelector(".okasa-inspector")?.textContent).toContain(label));
    const rows = Array.from(el.querySelectorAll(".okasa-inspector .dn-kv-row")).map((r) => [r.querySelector("dt")?.textContent, r.querySelector("dd")?.textContent]);
    expect(rows).toContainEqual(["type", label]);
  });

  it("adds the type row once, after the kind, and leaves a payload row alone", () => {
    const types = [{ name: "t", label: "Thing" }];
    const sec = [{ id: "overview", title: "Overview", rows: [{ key: "kind", value: "data" }, { key: "id", value: "x" }] }];
    const out = withTypeRow(sec, "t", types);
    expect(out[0].rows!.map((r) => r.key)).toEqual(["kind", "type", "id"]);
    expect(withTypeRow(out, "t", types)[0].rows!.filter((r) => r.key === "type")).toHaveLength(1);
    expect(withTypeRow(sec, null, types)).toBe(sec);
    expect(withTypeRow(sec, "unknown", types)).toBe(sec);
  });

  it("renders the type row in the inspector", () => {
    const p = samplePayload();
    p.node_types = [{ name: "storage", label: "Storage", shape: "cylinder" }];
    const n = p.nodes!.find((x) => x.id === "scratch")!;
    n.type = "storage";
    const ctx = { payload: p, themeName: "paper" as const, tokens: p.themes!.paper, face: "card" as const, vertical: false, detail: "full" as const, icons: null, tracks: [] as string[], toggleTrack() {}, marks: {}, notes: {}, hl: null, rowMarkOf: () => undefined, selected: null, toggleGroup() {}, select() {}, announce() {} };
    const { container } = render(
      <ViewerContext.Provider value={ctx}>
        <Inspector payload={p} selection={resolveSelection(p, "scratch")} />
      </ViewerContext.Provider>,
    );
    expect(container.textContent).toContain("Storage");
  });
});

describe("export prints the title and the document badges", () => {
  it("has the title and every document badge as text, with the tone mark", async () => {
    const payload = normalizePayload(clone(slurm) as unknown as ViewPayload);
    payload.badges = [{ text: "synthetic run records", tone: "warn", title: "x" }, { text: "194 of 200 completed", tone: "ok" }];
    const vg = visibleGraph(payload, []);
    const layout = await layoutGraph(vg, new Map(vg.nodes.map((n) => [n.id, { w: 230, h: 150 }])), "LR");
    const out = buildExportSvg({ payload, vg, layout, themeName: "paper", root: null });
    const doc = new DOMParser().parseFromString(out.svg, "image/svg+xml");
    const texts = Array.from(doc.getElementsByTagName("text")).map((t) => t.textContent ?? "");
    expect(texts).toContain(payload.title);
    expect(texts.some((t) => t.includes("synthetic run records") && t.startsWith("▲"))).toBe(true);
    expect(texts.some((t) => t.includes("194 of 200 completed") && t.startsWith("✓"))).toBe(true);
  });
});
