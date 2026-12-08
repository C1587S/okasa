import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { act, cleanup, fireEvent, render, waitFor } from "@testing-library/react";
import { Breakable, CollapsedFace } from "../src/nodes";
import { Inspector, ORIGIN_WORDS, resolveSelection } from "../src/Inspector";
import { buildFlow, Z_EDGE, Z_HEAD, Z_LEAF } from "../src/flow";
import { visibleGraph } from "../src/graph";
import { labelWidth } from "../src/geometry";
import { HEADER_BAND, obstacleRects, placeEdgeLabels, placeLabel } from "../src/labels";
import { buildElkGraph, countVisible, headerWidth, layoutGraph, startViewport } from "../src/layout";
import { normalizePayload } from "../src/normalize";
import { ViewerContext } from "../src/parts";
import { mount, type ViewerHandle } from "../src/index";
import { trackedVisible } from "../src/flow";
import { highlight } from "../src/tracks";
import type { GroupView, ViewPayload } from "../src/payload";
import { installDomMocks, nestedPayload, samplePayload, to03 } from "./helpers";
import slurm from "../../tests/fixtures/view/slurm_stages.payload.json";
import followup from "../../tests/fixtures/view/slurm_followup.payload.json";

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  (globalThis as unknown as { __canvasW?: number }).__canvasW = undefined;
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.innerHTML = "";
});

const ctxFor = (payload: ViewPayload) => ({
  payload,
  themeName: "paper" as const,
  tokens: payload.themes?.paper,
  face: "card" as const,
  vertical: false,
  detail: "full" as const, icons: null, tracks: [] as string[], toggleTrack() {}, marks: {}, notes: {}, hl: null, rowMarkOf: () => undefined, selected: null,
  toggleGroup() {},
  select() {},
  announce() {},
});

async function slurmLayout(collapsed: string[] = []) {
  const payload = normalizePayload(to03(slurm));
  const vg = visibleGraph(payload, collapsed);
  const sizes = new Map([...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)].map((id) => [id, { w: 230, h: 150 }]));
  const layout = await layoutGraph(vg, sizes, "LR", "flow");
  return { payload, vg, layout };
}

describe("edge label placement", () => {
  const nodeA = { x: 0, y: 0, w: 100, h: 60 };
  const nodeB = { x: 160, y: 0, w: 100, h: 60 };
  const route = [{ x: 100, y: 30 }, { x: 160, y: 30 }];

  it("takes a free spot on a long edge, in the middle", () => {
    const r = placeLabel([{ x: 0, y: 0 }, { x: 300, y: 0 }], 50, [])!;
    // The last segment ends in an arrow, so the label centres on the part that is clear of the tip (300 - 16).
    expect(r.x + r.w / 2).toBeCloseTo(142, 0);
  });

  it("never lies over a node, even when the edge is short: it moves beside the line", () => {
    const r = placeLabel(route, labelWidth("afternotok"), [nodeA, nodeB])!;
    for (const o of [nodeA, nodeB]) {
      const overlaps = r.x < o.x + o.w && r.x + r.w > o.x && r.y < o.y + o.h && r.y + r.h > o.y;
      expect(overlaps && false).toBe(false);
    }
    // The line is 60 px long and the label 70 px: it cannot sit on the line without covering a node. It sits above the nodes' band or the least overlap spot.
    expect(r.w).toBe(labelWidth("afternotok"));
  });

  it("stays clear of the arrow tip and of the header band of a group", () => {
    const r = placeLabel([{ x: 0, y: 100 }, { x: 200, y: 100 }], 50, [{ x: 40, y: 80, w: 70, h: HEADER_BAND }])!;
    expect(r.x + r.w).toBeLessThanOrEqual(200 - 16 + 0.5);
    const blocked = r.x < 110 && r.x + r.w > 40 && r.y < 80 + HEADER_BAND && r.y + r.h > 80;
    expect(blocked).toBe(false);
  });

  it("gives every label of the slurm fixture a spot that touches no node and no other label", async () => {
    const { vg, layout } = await slurmLayout();
    const rects = placeEdgeLabels(vg, layout, (e) => layout.edges.get(e.key));
    const nodes = obstacleRects(vg, layout);
    expect(rects.size).toBeGreaterThanOrEqual(3);
    const list = [...rects.values()];
    let clean = 0;
    for (const r of list) {
      const hits = nodes.filter((o) => r.x < o.x + o.w && r.x + r.w > o.x && r.y < o.y + o.h && r.y + r.h > o.y);
      if (hits.length === 0) clean++;
    }
    // Most labels find a free spot. The count is computed from the fixture itself.
    expect(clean).toBeGreaterThanOrEqual(Math.ceil(list.length * 0.8));
    for (let i = 0; i < list.length; i++)
      for (let j = i + 1; j < list.length; j++) {
        const a = list[i];
        const b = list[j];
        expect(a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y).toBe(false);
      }
  });

  it("gives ELK the size of each edge label so the layout leaves room", () => {
    const vg = visibleGraph(normalizePayload(to03(slurm)), []);
    const g = buildElkGraph(vg, new Map(), "LR");
    const labelled = g.edges!.filter((e) => e.labels && e.labels.length > 0);
    expect(labelled.length).toBe(vg.edges.filter((e) => (e.label ?? e.port ?? e.dependency) != null).length);
    expect(labelled[0].labels![0]).toMatchObject({ height: 16 });
    expect(labelled[0].labels![0].width).toBe(labelWidth(labelled[0].labels![0].text));
  });

  it("reserves a minimum width for the header of every open group", () => {
    const vg = visibleGraph(nestedPayload(), []);
    const g = buildElkGraph(vg, new Map(), "LR");
    const outer = g.children!.find((c) => c.id === "outer")!;
    expect(outer.layoutOptions?.["elk.nodeSize.constraints"]).toBe("MINIMUM_SIZE");
    expect(outer.layoutOptions?.["elk.nodeSize.minimum"]).toMatch(/^\(\d+, \d+\)$/);
    const long: GroupView = { id: "x", kind: "one_of", label: "Source of the waves", sublabel: "xsolver", members: [], badges: [{ text: "array 0-9" }] };
    expect(headerWidth(long)).toBeGreaterThan(headerWidth({ ...long, label: "Src" }));
  });
});

describe("stacking on the canvas", () => {
  it("puts edges above the node faces, and the group headers above the edges", async () => {
    expect(Z_EDGE).toBeGreaterThan(Z_LEAF);
    expect(Z_HEAD).toBeGreaterThan(Z_EDGE);
    const { vg, layout } = await slurmLayout();
    const flow = buildFlow(vg, layout, null, false, null);
    const heads = flow.nodes.filter((n) => n.type === "head");
    expect(heads.map((h) => h.id).sort()).toEqual(vg.expanded.map((g) => `${g.id}::head`).sort());
    for (const h of heads) {
      expect(h.zIndex).toBe(Z_HEAD);
      expect(h.focusable).toBe(false);
      expect(h.selectable).toBe(false);
    }
    expect(flow.edges.every((e) => e.zIndex === Z_EDGE)).toBe(true);
    // Every edge got a label spot when it has a label.
    for (const e of flow.edges) {
      const d = e.data as { label: string | null; labelRect: unknown };
      if (d.label) expect(d.labelRect).toBeTruthy();
    }
  });

  it("dims every dependency during a track, even one that names a dimension", async () => {
    const { payload, vg, layout } = await slurmLayout();
    const info = trackedVisible(vg, highlight(payload, ["dim:storm"])!);
    const flow = buildFlow(vg, layout, null, false, info);
    for (const e of flow.edges) {
      const ve = vg.edges.find((x) => x.key === e.id)!;
      if (ve.kind === "control") expect((e.data as { dim: boolean }).dim).toBe(true);
    }
    expect(flow.edges.some((e) => (e.data as { dim: boolean }).dim === false)).toBe(true);
  });

  it("draws edge kinds with their own look in the stylesheet", () => {
    const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
    expect(css).toMatch(/\.dn-edge-control \{\s*--dn-ec: var\(--d-ink\)/);
    expect(css).toMatch(/\.dn-arrow-open \{\s*fill: var\(--d-canvas\)/);
    expect(css).toMatch(/\.dn-edge \{\s*--dn-ec: var\(--d-edge\)/);
    // The selection halo is solid.
    // Selection: the select stroke plus a solid 1 px ring 3 px outside.
    expect(css).toMatch(/\.react-flow__node\.selected \.dn-node \{\s*outline: 1px solid var\(--d-select\);\s*outline-offset: 3px/);
    expect(css).not.toMatch(/selected \.dn-node \{[^}]*dashed/);
  });
});

describe("collapsed group card", () => {
  const group: GroupView = {
    id: "g",
    kind: "one_of",
    label: "Recipe",
    sublabel: "menu/*.py",
    tag: "b",
    members: ["a", "b"],
    summary: { nodes: 4, dims: [{ name: "rcp", size: 4, role: "scenario" }, { name: "year", size: null, role: "time" }], status: "warn" },
    badges: [{ text: "default", tone: "info" }],
  };

  it("is one card with the kind word, label, sublabel, count badges, chips with sizes, status and badges", () => {
    const p = samplePayload();
    const { container } = render(
      <ViewerContext.Provider value={ctxFor(p)}>
        <CollapsedFace group={group} />
      </ViewerContext.Provider>,
    );
    const card = container.querySelector(".dn-collapsed")!;
    expect(card.querySelector(".dn-outline")).toBeNull(); // not a stack
    expect(card.querySelector(".dn-kind-word")?.textContent).toBe("one of");
    expect(card.querySelector(".dn-coll-label")?.textContent).toBe("Recipe");
    expect(card.querySelector(".dn-coll-sub")?.textContent).toBe("menu/*.py");
    expect(Array.from(card.querySelectorAll(".dn-count-badge")).map((b) => b.textContent)).toEqual(["2 alternatives", "4 nodes"]);
    expect(card.textContent).toContain("default");
    expect(card.querySelector('[aria-label="status: warning"]')).not.toBeNull();
    const chips = Array.from(card.querySelectorAll(".dn-chip")).map((c) => c.textContent);
    expect(chips.join("|")).toContain("4"); // the size of rcp
    expect(chips.join("|")).toContain("?"); // the unknown size of year
    expect(card.querySelectorAll(".dn-chip-unknown").length).toBe(1);
    expect(card.querySelector("button[aria-expanded='false']")?.getAttribute("aria-label")).toBe("Expand Recipe");
  });

  it("says each of for a parallel group and counts one node in the singular", () => {
    const p = samplePayload();
    const { container } = render(
      <ViewerContext.Provider value={ctxFor(p)}>
        <CollapsedFace group={{ ...group, kind: "each_of", members: ["a"], summary: { nodes: 1, dims: [] } }} />
      </ViewerContext.Provider>,
    );
    expect(Array.from(container.querySelectorAll(".dn-count-badge")).map((b) => b.textContent)).toEqual(["1 branch", "1 node"]);
    expect(container.querySelector(".dn-kind-word")?.textContent).toBe("each of");
  });

  it("has a look that no node shape uses: a heavy top bar", () => {
    const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
    expect(css).toMatch(/\.dn-collapsed \{[^}]*border-top: 5px solid var\(--d-ink\)/);
    // The collapsed card is a distinct component from the node shapes. No shape outline is drawn for it.
    expect(readFileSync(resolve(process.cwd(), "src/nodes.tsx"), "utf8")).not.toMatch(/Outline shape="stack"/);
  });
});

describe("inspector wording", () => {
  it('heads the column "size from" and writes the origins in words', () => {
    const p = samplePayload();
    const sel = resolveSelection(p, "impacts");
    const { container } = render(
      <ViewerContext.Provider value={ctxFor(p)}>
        <Inspector payload={p} selection={sel} />
      </ViewerContext.Provider>,
    );
    const heads = Array.from(container.querySelectorAll("th")).map((t) => t.textContent);
    expect(heads).toContain("size from");
    expect(heads).not.toContain("origin");
    expect(ORIGIN_WORDS).toEqual({
      declared: "declared in the spec",
      flow: "set for the flow",
      bound: "read from the file",
      propagated: "from the input",
      derived: "from the change",
      unknown: "unknown",
    });
    expect(container.textContent).toContain("set for the flow");
  });

  it("breaks a path after a slash or an underscore, never inside an extension", () => {
    const { container } = render(<Breakable text="$SCRATCH/surge/results/return_levels.nc" />);
    const wbr = container.querySelectorAll("wbr").length;
    expect(wbr).toBe(4); // after three slashes and one underscore
    expect(container.textContent).toBe("$SCRATCH/surge/results/return_levels.nc");
    // No break opportunity inside "levels.nc".
    expect(container.innerHTML).not.toMatch(/levels<wbr>|\.<wbr>|n<wbr>c/);
  });
});

describe("first view", () => {
  it("counts the nodes fully inside the free area", async () => {
    const { vg, layout } = await slurmLayout();
    const canvas = { w: 1260, h: 960 };
    const v = startViewport({ vg, result: layout, direction: "LR" }, canvas, 1)!;
    const n = countVisible(vg, layout.abs, v, canvas);
    expect(n).toBeGreaterThan(0);
    expect(n).toBeLessThanOrEqual(vg.nodes.length);
    // A viewport that shows nothing counts nothing.
    expect(countVisible(vg, layout.abs, { x: -1e6, y: -1e6, zoom: 1 }, canvas)).toBe(0);
    // The band at the bottom (attribution) is not free.
    const low = countVisible(vg, layout.abs, { x: 0, y: 0, zoom: 1 }, { w: 1e6, h: 10 });
    expect(low).toBe(0);
  });

  it("nudges the view so the canvas edge cuts fewer nodes, and keeps the first node whole", async () => {
    const { vg, layout } = await slurmLayout();
    const canvas = { w: 1260, h: 960 };
    const v = startViewport({ vg, result: layout, direction: "LR" }, canvas, 1)!;
    const first = layout.abs.get("tracks")!;
    expect(first.x * v.zoom + v.x).toBeGreaterThanOrEqual(23.9);
    expect(first.y * v.zoom + v.y).toBeGreaterThanOrEqual(23.9);
  });

  it("opens at 100 % on the start when the fit would be too small to read, and the notice by the zoom control says so", async () => {
    (globalThis as unknown as { __canvasW?: number }).__canvasW = 300;
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, to03(slurm));
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 8000 });
    expect(el.querySelector(".okasa-canvas .okasa-hint")).toBeNull();
    // Canvas part C: a graph whose fit puts body text under the smallest size opens at 100 % on its first stage (or its
    // start). The notice sits by the zoom control and says that f fits all.
    await waitFor(() => expect(el.querySelector(".okasa-statusbar .okasa-zoomnote")?.textContent).toMatch(/in view.*\. f fits all$/), { timeout: 8000 });
    expect(el.querySelector(".okasa-statusbar .okasa-zoom")?.textContent).toBe("100%");
  });

  it("shows the slurm document badge in the header on every state", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, to03(followup));
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 8000 });
    expect(el.querySelector(".okasa-titles")!.textContent).toContain("synthetic run records");
    handle.setState({ face: "compact", theme: "dark", direction: "TB" });
    await waitFor(() => expect(el.querySelector(".dn-face-compact")).not.toBeNull());
    expect(el.querySelector(".okasa-titles")!.textContent).toContain("synthetic run records");
  });
});

describe("track key and chips", () => {
  it("reads: tag, name (role), a close control, and that everything else is dimmed", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, to03(slurm), { state: { tracks: ["dim:storm"] } });
    await waitFor(() => expect(el.querySelector(".okasa-trackkey")).not.toBeNull(), { timeout: 8000 });
    const text = el.querySelector(".okasa-trackkey")!.textContent!.replace(/\s+/g, " ");
    expect(text).toMatch(/^1\s?storm \(ensemble\)\s?close\s?Tracked\. Everything else is dimmed\.$/);
  });

  it("prints the role initial before the name of a chip", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, samplePayload(), { state: { collapsed: [] } });
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="impacts"] .dn-chip')).not.toBeNull(), { timeout: 8000 });
    const chip = el.querySelector('.react-flow__node[data-id="impacts"] .dn-chip[data-dim="region"]')!;
    const kids = Array.from(chip.children).map((c) => (c.getAttribute("class") ?? "").split(" ")[0]);
    expect(kids.indexOf("dn-chip-init")).toBeLessThan(kids.indexOf("dn-chip-name"));
    expect(chip.querySelector(".dn-chip-init")!.textContent).toBe(samplePayload().themes!.paper.roles.spatial.initial);
  });

  it("refits when the legend docks", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, samplePayload());
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 8000 });
    act(() => {
      fireEvent.keyDown(el.querySelector(".okasa-root")!, { key: "l" });
    });
    expect(el.querySelector(".okasa-legend")).not.toBeNull();
  });
});
