import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { act, cleanup, fireEvent, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { ARRANGE_ORDER, applyDrag, applyPins, facingRoutes, forceBase, layoutFromLeaves, membersOf, nextArrange, pinsFromDrag, radialBase, spanningTree } from "../src/arrange";
import { DEFAULT_FORCE } from "../src/force";
import { initialCollapsed, visibleGraph } from "../src/graph";
import { layoutGraph, type Box } from "../src/layout";
import { normalizePayload } from "../src/normalize";
import type { ViewPayload } from "../src/payload";
import { mount, type ViewerHandle } from "../src/index";
import { installDomMocks, nestedPayload, samplePayload } from "./helpers";

const SIZE = { w: 200, h: 80 };

async function nestedLayout() {
  const payload = normalizePayload(nestedPayload());
  const vg = visibleGraph(payload, initialCollapsed(payload, null));
  const sizes = new Map([...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)].map((id) => [id, SIZE]));
  const layout = await layoutGraph(vg, sizes, "LR", "flow", { w: 1500, h: 900 });
  return { vg, sizes, layout, payload };
}

const inside = (inner: Box, outer: Box) => inner.x >= outer.x - 0.01 && inner.y >= outer.y - 0.01 && inner.x + inner.w <= outer.x + outer.w + 0.01 && inner.y + inner.h <= outer.y + outer.h + 0.01;

describe("the arrangements", () => {
  it("cycle in a fixed order and wrap", () => {
    expect(ARRANGE_ORDER).toEqual(["layered", "force", "radial", "manual"]);
    expect(nextArrange("layered")).toBe("force");
    expect(nextArrange("manual")).toBe("layered");
  });
});

describe("pins on a layout", () => {
  it("return the base layout itself when nothing is pinned", async () => {
    const { vg, layout } = await nestedLayout();
    expect(applyPins(vg, layout, {})).toBe(layout);
    // A pin at the place the node already has moves nothing.
    const b = layout.abs.get("src")!;
    expect(applyPins(vg, layout, { src: [b.x, b.y] })).toBe(layout);
  });

  it("move a node, grow its frame, and give the edges at the node a new route", async () => {
    const { vg, layout } = await nestedLayout();
    const before = layout.abs.get("a1")!;
    const out = applyPins(vg, layout, { a1: [before.x + 400, before.y + 300] });
    const a1 = out.abs.get("a1")!;
    expect(a1.x).toBe(before.x + 400);
    expect(a1.y).toBe(before.y + 300);
    // Every group that holds a1 holds it still.
    expect(inside(a1, out.abs.get("inner")!)).toBe(true);
    expect(inside(out.abs.get("inner")!, out.abs.get("outer")!)).toBe(true);
    // Relative positions follow the parent.
    const inner = out.abs.get("inner")!;
    expect(out.rel.get("a1")!.x).toBeCloseTo(a1.x - inner.x);
    // The edges at a1 end on its box. The others keep their route.
    const onBox = (p: { x: number; y: number }, b: Box) => p.x >= b.x - 0.01 && p.x <= b.x + b.w + 0.01 && p.y >= b.y - 0.01 && p.y <= b.y + b.h + 0.01;
    const r = out.edges.get("src->a1")!;
    expect(onBox(r[r.length - 1], a1)).toBe(true);
    expect(out.edges.get("b1->sink")).toBe(layout.edges.get("b1->sink"));
    expect(out.edges.get("src->a1")).not.toBe(layout.edges.get("src->a1"));
  });

  it("ignore a pin for an id that is not a visible node", async () => {
    const { vg, layout } = await nestedLayout();
    expect(applyPins(vg, layout, { nobody: [1, 2], inner: [5, 5] })).toBe(layout);
  });

  it("pin collapsed groups too", async () => {
    const payload = normalizePayload(nestedPayload());
    const vg = visibleGraph(payload, ["inner"]);
    const sizes = new Map([...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)].map((id) => [id, SIZE]));
    const layout = await layoutGraph(vg, sizes, "LR", "flow", { w: 1500, h: 900 });
    const out = applyPins(vg, layout, { inner: [900, 700] });
    expect(out.abs.get("inner")!.x).toBe(900);
  });
});

describe("a drag", () => {
  it("shows the node at the pointer, keeps its frame until the drop and drags its edges", async () => {
    const { vg, layout } = await nestedLayout();
    const frame = layout.abs.get("inner")!;
    const b = layout.abs.get("a2")!;
    const out = applyDrag(vg, layout, { id: "a2", at: [b.x + 500, b.y + 100] });
    expect(out.abs.get("a2")!.x).toBe(b.x + 500);
    expect(out.abs.get("inner")).toEqual(frame);
    expect(out.edges.get("src->a2")).not.toBe(layout.edges.get("src->a2"));
    expect(out.edges.get("b1->sink")).toBe(layout.edges.get("b1->sink"));
  });

  it("moves a group frame with its members, nested frames and the edges between them", async () => {
    const { vg, layout } = await nestedLayout();
    const f = layout.abs.get("outer")!;
    const out = applyDrag(vg, layout, { id: "outer", at: [f.x + 50, f.y + 70] });
    for (const id of ["inner", "a1", "a2", "b1"]) {
      expect(out.abs.get(id)!.x).toBeCloseTo(layout.abs.get(id)!.x + 50);
      expect(out.abs.get(id)!.y).toBeCloseTo(layout.abs.get(id)!.y + 70);
    }
    // Members keep their place inside the frame.
    expect(out.rel.get("a1")).toEqual(layout.rel.get("a1"));
    const a = layout.edges.get("a1->b1")!;
    expect(out.edges.get("a1->b1")![0].x).toBeCloseTo(a[0].x + 50);
    // The nodes outside keep theirs.
    expect(out.abs.get("src")).toEqual(layout.abs.get("src"));
  });

  it("a finished drag of a node pins the node, and of a group pins every member", async () => {
    const { vg, layout } = await nestedLayout();
    const b = layout.abs.get("src")!;
    expect(pinsFromDrag(vg, layout, { id: "src", at: [b.x + 10.04, b.y] })).toEqual({ src: [Math.round((b.x + 10.04) * 10) / 10, Math.round(b.y * 10) / 10] });
    const f = layout.abs.get("outer")!;
    const pins = pinsFromDrag(vg, layout, { id: "outer", at: [f.x + 100, f.y] });
    expect(Object.keys(pins).sort()).toEqual(["a1", "a2", "b1"]);
    expect(pins.a1[0]).toBeCloseTo(layout.abs.get("a1")!.x + 100, 0);
    expect(membersOf(vg).get("outer")!.sort()).toEqual(["a1", "a2", "b1"]);
  });
});

describe("free arrangements", () => {
  it("route every edge between facing sides, spread along a shared side", async () => {
    const { vg, layout } = await nestedLayout();
    const routes = facingRoutes(vg, layout.abs);
    expect(routes.size).toBe(vg.edges.length);
    for (const e of vg.edges) {
      const r = routes.get(e.key)!;
      expect(r.length).toBeGreaterThanOrEqual(2);
      // Segments are orthogonal.
      for (let i = 0; i < r.length - 1; i++) expect(Math.abs(r[i].x - r[i + 1].x) < 0.5 || Math.abs(r[i].y - r[i + 1].y) < 0.5).toBe(true);
    }
    const starts = [routes.get("src->a1")![0], routes.get("src->a2")![0]];
    expect(starts[0]).not.toEqual(starts[1]);
  });

  it("force: one seed gives one layout, another seed another, and frames hold their members", async () => {
    const { vg, sizes } = await nestedLayout();
    const a = forceBase(vg, sizes, { ...DEFAULT_FORCE, seed: 4 }, "LR");
    const b = forceBase(vg, sizes, { ...DEFAULT_FORCE, seed: 4 }, "LR");
    const c = forceBase(vg, sizes, { ...DEFAULT_FORCE, seed: 5 }, "LR");
    expect([...a.abs]).toEqual([...b.abs]);
    expect([...a.abs]).not.toEqual([...c.abs]);
    expect(inside(a.abs.get("a1")!, a.abs.get("inner")!)).toBe(true);
    expect(inside(a.abs.get("inner")!, a.abs.get("outer")!)).toBe(true);
    expect(a.edges.size).toBe(vg.edges.length);
  });

  it("force: a pinned node is where the reader put it", async () => {
    const { vg, sizes } = await nestedLayout();
    const out = forceBase(vg, sizes, DEFAULT_FORCE, "LR", { sink: [1500, 400] });
    expect(out.abs.get("sink")!.x).toBeCloseTo(1500, 5);
    expect(out.abs.get("sink")!.y).toBeCloseTo(400, 5);
  });

  it("radial: every node gets a box and frames hold their members", async () => {
    const { vg, sizes } = await nestedLayout();
    const out = await radialBase(vg, sizes);
    for (const n of vg.nodes) {
      const b = out.abs.get(n.id)!;
      expect(Number.isFinite(b.x) && Number.isFinite(b.y)).toBe(true);
    }
    expect(inside(out.abs.get("a1")!, out.abs.get("inner")!)).toBe(true);
  });

  it("radial and force work on every fixture, expanded and collapsed", async () => {
    const dir = resolve(process.cwd(), "../tests/fixtures/view");
    for (const f of readdirSync(dir).filter((x) => x.endsWith(".payload.json"))) {
      const payload = normalizePayload(JSON.parse(readFileSync(resolve(dir, f), "utf8")) as ViewPayload);
      for (const collapsed of [initialCollapsed(payload, null), (payload.groups ?? []).map((g) => g.id)]) {
        const vg = visibleGraph(payload, collapsed);
        const sizes = new Map([...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)].map((id) => [id, { w: 230, h: 150 }]));
        for (const out of [await radialBase(vg, sizes), forceBase(vg, sizes, DEFAULT_FORCE, "TB")]) {
          for (const n of vg.nodes) expect(out.abs.has(n.id), `${f} ${n.id}`).toBe(true);
          for (const e of vg.edges) expect(out.edges.has(e.key), `${f} ${e.key}`).toBe(true);
          for (const b of out.abs.values()) expect(Number.isFinite(b.x + b.y + b.w + b.h)).toBe(true);
        }
      }
    }
  }, 120000);

  it("the spanning tree reaches every node once, and joins parts the root does not reach", () => {
    const ids = ["a", "b", "c", "d", "x", "y"];
    const tree = spanningTree(ids, [{ source: "a", target: "b" }, { source: "b", target: "c" }, { source: "a", target: "c" }, { source: "c", target: "d" }, { source: "x", target: "y" }], "a");
    expect(tree.length).toBe(ids.length - 1);
    expect(new Set(tree.map(([, c]) => c)).size).toBe(ids.length - 1);
    expect(tree.some(([p, c]) => p === "a" && c === "x")).toBe(true);
  });

  it("layoutFromLeaves frames every group", async () => {
    const { vg, layout } = await nestedLayout();
    const leaves = new Map([...layout.abs].filter(([id]) => !["outer", "inner"].includes(id)));
    const out = layoutFromLeaves(vg, leaves);
    expect(out.abs.has("outer")).toBe(true);
    expect(out.abs.has("inner")).toBe(true);
    expect(out.width).toBeGreaterThan(0);
  });
});

// ---- in the viewer ----

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.innerHTML = "";
  (window as unknown as { matchMedia?: unknown }).matchMedia = undefined;
});
function host(): HTMLElement {
  const el = document.createElement("div");
  document.body.appendChild(el);
  return el;
}
const nodes = (el: HTMLElement) => el.querySelectorAll(".react-flow__node");
const press = (target: Element | Document, k: string, init: KeyboardEventInit = {}) =>
  act(() => {
    fireEvent.keyDown(target, { key: k, ...init });
  });
const reduce = (on: boolean) => {
  (window as unknown as { matchMedia: unknown }).matchMedia = (q: string) => ({ matches: on && q.includes("reduce"), media: q, addEventListener() {}, removeEventListener() {} });
};
const transforms = (el: HTMLElement) =>
  [...nodes(el)]
    .map((n) => `${(n as HTMLElement).dataset.id}:${(n as HTMLElement).style.transform}`)
    .sort()
    .join("|");

describe("switching the arrangement in the viewer", () => {
  it("keeps the selection, the trace, the collapsed groups, the marks and the notes", async () => {
    const el = host();
    const p = samplePayload();
    const id = p.nodes![0].id;
    handle = mount(el, p, { state: { collapsed: [], selected: id, tracks: ["dim:region"], marks: { [id]: "m3" }, notes: { [id]: "a note" } } });
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 8000 });
    const root = el.querySelector(".okasa-root")!;
    expect(root.getAttribute("data-arrange")).toBe("layered");
    const seen: string[] = [];
    for (let i = 0; i < 4; i++) {
      press(root, "a");
      seen.push(handle.getState().arrange!);
      await waitFor(() => expect(root.getAttribute("data-arrange")).toBe(seen[i]));
      await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 8000 });
      const s = handle.getState();
      expect(s.selected).toBe(id);
      expect(s.tracks).toEqual(["dim:region"]);
      expect(s.collapsed).toEqual([]);
      expect(s.marks).toEqual({ [id]: "m3" });
      expect(s.notes).toEqual({ [id]: "a note" });
      expect(el.querySelector(".okasa-error")).toBeNull();
    }
    expect(seen).toEqual(["force", "radial", "manual", "layered"]);
  }, 60000);

  it("the menu lists the four arrangements and marks the current one", async () => {
    const el = host();
    handle = mount(el, samplePayload());
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 8000 });
    act(() => {
      fireEvent.click([...el.querySelectorAll("button")].find((b) => b.textContent?.startsWith("Arrange"))!);
    });
    const items = [...el.querySelectorAll('[role="menuitemradio"]')];
    expect(items.map((i) => i.querySelectorAll("span")[1].textContent)).toEqual(["Layered", "Force", "Radial", "Manual"]);
    expect(items.map((i) => i.getAttribute("aria-checked"))).toEqual(["true", "false", "false", "false"]);
    act(() => {
      fireEvent.click(items[1]);
    });
    await waitFor(() => expect(handle!.getState().arrange).toBe("force"));
  }, 30000);

  it("a position set from outside pins the node in every arrangement, and U releases it", async () => {
    const el = host();
    const p = samplePayload();
    const id = p.nodes![0].id;
    handle = mount(el, p, { state: { collapsed: [] } });
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 8000 });
    handle.setState({ positions: { [id]: [321, 123] } });
    const root = el.querySelector(".okasa-root")!;
    const at = () => el.querySelector<HTMLElement>(`.react-flow__node[data-id="${id}"]`)!.style.transform;
    const has = (t: string) => t.includes("321px") && t.includes("123px");
    await waitFor(() => expect(has(at())).toBe(true));
    for (const a of ["force", "radial", "manual", "layered"] as const) {
      handle.setState({ arrange: a });
      await waitFor(() => expect(root.getAttribute("data-arrange")).toBe(a));
      await waitFor(() => expect(has(at()), a).toBe(true), { timeout: 8000 });
      expect(handle.getState().positions).toEqual({ [id]: [321, 123] });
    }
    press(root, "U", { shiftKey: true });
    await waitFor(() => expect(handle!.getState().positions).toBeUndefined());
    await waitFor(() => expect(has(at())).toBe(false));
  }, 60000);

  it("u releases the selected node only", async () => {
    const el = host();
    const p = samplePayload();
    const [a, b] = [p.nodes![0].id, p.nodes![1].id];
    handle = mount(el, p, { state: { collapsed: [], selected: a, positions: { [a]: [50, 60], [b]: [70, 80] } } });
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 8000 });
    press(el.querySelector(".okasa-root")!, "u");
    await waitFor(() => expect(handle!.getState().positions).toEqual({ [b]: [70, 80] }));
  }, 30000);

  it("Alt and an arrow key move the focused node by 10 units and pin it", async () => {
    const el = host();
    const p = samplePayload();
    const id = p.nodes![0].id;
    handle = mount(el, p, { state: { collapsed: [], positions: { [id]: [100, 100] } } });
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 8000 });
    const node = el.querySelector<HTMLElement>(`.react-flow__node[data-id="${id}"]`)!;
    press(node, "ArrowRight", { altKey: true });
    await waitFor(() => expect(handle!.getState().positions).toEqual({ [id]: [110, 100] }));
    press(node, "ArrowDown", { altKey: true, shiftKey: true });
    await waitFor(() => expect(handle!.getState().positions).toEqual({ [id]: [110, 140] }));
  }, 30000);

  it("with reduced motion the force layout is at rest at the first paint and equals the animated one", async () => {
    reduce(true);
    const el = host();
    const p = samplePayload();
    handle = mount(el, p, { state: { collapsed: [], arrange: "force" } });
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 8000 });
    // The very first frame that shows nodes already shows the rest layout: it does not change later.
    const first = transforms(el);
    await new Promise((r) => setTimeout(r, 400));
    expect(transforms(el)).toBe(first);
    expect(el.querySelector(".okasa-reduced")).not.toBeNull();
    handle.destroy();
    cleanup();
    document.body.innerHTML = "";
    reduce(false);
    const el2 = host();
    handle = mount(el2, samplePayload(), { state: { collapsed: [], arrange: "force" } });
    await waitFor(() => expect(transforms(el2)).toBe(first), { timeout: 15000 });
  }, 60000);

  it("a frozen simulation keeps its layout when pins change", async () => {
    reduce(true);
    const el = host();
    const p = samplePayload();
    const [a, b] = [p.nodes![0].id, p.nodes![1].id];
    handle = mount(el, p, { state: { collapsed: [], arrange: "force", force: { frozen: true } } });
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 8000 });
    const pos = (id: string) => el.querySelector<HTMLElement>(`.react-flow__node[data-id="${id}"]`)!.style.transform;
    const before = pos(b);
    handle.setState({ positions: { [a]: [900, 900] } });
    await waitFor(() => expect(pos(a)).toContain("900px"));
    expect(pos(b)).toBe(before);
  }, 30000);
});
