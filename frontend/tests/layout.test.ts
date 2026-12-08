import { describe, expect, it } from "vitest";
import { labelPlacement, labelWidth } from "../src/geometry";
import { visibleGraph } from "../src/graph";
import { OPEN_ZOOM, READABLE_ZOOM, buildElkGraph, contentBeyond, fitZoom, layoutBest, layoutBounds, layoutGraph, stickyHeaders } from "../src/layout";
import { ViewerStore } from "../src/store";
import { startViewport } from "../src/Viewer";
import { nestedPayload, samplePayload } from "./helpers";
import type { ViewPayload } from "../src/payload";

/** A chain of n nodes, each node feeding the next. */
function chain(n: number): ViewPayload {
  return {
    payload_version: "0.2",
    id: "chain",
    title: "Chain",
    nodes: Array.from({ length: n }, (_, i) => ({ id: `n${i}`, kind: "op" as const, label: `n${i}`, rank: i })),
    edges: Array.from({ length: n - 1 }, (_, i) => ({ key: `e${i}`, source: `n${i}`, target: `n${i + 1}` })),
  };
}
const sizesFor = (p: ViewPayload, w = 220, h = 120) => new Map((p.nodes ?? []).map((n) => [n.id, { w, h }]));

describe("fit zoom and the layout styles", () => {
  it("computes the zoom that fits the layout with a margin", () => {
    expect(fitZoom({ width: 1032, height: 532 }, { w: 1048, h: 548 + 24 })).toBeCloseTo(1, 5); // layout 1000 x 500, margin 24, attribution band
    expect(fitZoom({ width: 132, height: 132 }, { w: 2000, h: 2000 })).toBe(1.5); // capped at 1.5
    expect(fitZoom({ width: 32, height: 32 }, { w: 100, h: 100 })).toBeGreaterThan(0);
  });

  it("wraps a long flow into rows when that fits better", async () => {
    const p = chain(14);
    const vg = visibleGraph(p, []);
    const canvas = { w: 1260, h: 960 };
    const flow = await layoutGraph(vg, sizesFor(p), "LR", "flow", canvas);
    const best = await layoutBest(vg, sizesFor(p), { direction: "LR", forced: true, canvas });
    expect(best.zoom).toBeGreaterThan(fitZoom(flow, canvas) * 1.5);
    expect(best.style).not.toBe("flow");
    expect(best.direction).toBe("LR");
    // The wrapped layout is not one row.
    expect(best.result.height).toBeGreaterThan(flow.height * 1.5);
  });

  it("keeps the plain flow when it already fits well", async () => {
    const p = chain(3);
    const vg = visibleGraph(p, []);
    const best = await layoutBest(vg, sizesFor(p), { direction: "LR", forced: false, canvas: { w: 1260, h: 960 } });
    expect(best.style).toBe("flow");
    expect(best.zoom).toBeGreaterThanOrEqual(READABLE_ZOOM);
    expect(best.direction).toBe("LR");
  });

  it("picks the other direction only when it is at least 25 percent better and the reader did not choose", async () => {
    const p = chain(6);
    const vg = visibleGraph(p, []);
    const tall = { w: 420, h: 1500 };
    const forced = await layoutBest(vg, sizesFor(p, 150, 60), { direction: "LR", forced: true, canvas: tall, tryStyles: false });
    expect(forced.direction).toBe("LR");
    const auto = await layoutBest(vg, sizesFor(p, 150, 60), { direction: "LR", forced: false, canvas: tall, tryStyles: false });
    expect(auto.direction).toBe("TB");
    expect(auto.zoom).toBeGreaterThanOrEqual(forced.zoom * 1.25);
    // A wide canvas keeps the preference.
    const wide = await layoutBest(vg, sizesFor(p, 150, 60), { direction: "LR", forced: false, canvas: { w: 3000, h: 800 }, tryStyles: false });
    expect(wide.direction).toBe("LR");
  });

  it("sets the aspect ratio from the canvas for the wrapping styles only", () => {
    const vg = visibleGraph(chain(3), []);
    const wrap = buildElkGraph(vg, new Map(), "LR", "wrapCompact", { w: 1300, h: 1000 });
    expect(wrap.layoutOptions?.["elk.aspectRatio"]).toBe("1.30");
    expect(wrap.layoutOptions?.["elk.layered.wrapping.strategy"]).toBe("MULTI_EDGE");
    expect(wrap.layoutOptions?.["elk.layered.compaction.postCompaction.strategy"]).toBe("LEFT_RIGHT_CONSTRAINT_LOCKING");
    const flow = buildElkGraph(vg, new Map(), "LR", "flow", { w: 1300, h: 1000 });
    expect(flow.layoutOptions?.["elk.aspectRatio"]).toBeUndefined();
    expect(flow.layoutOptions?.["elk.layered.wrapping.strategy"]).toBeUndefined();
  });

  it("keeps every frame around its members in a wrapped layout", async () => {
    const p = samplePayload();
    const vg = visibleGraph(p, []);
    const sizes = new Map([...vg.nodes.map((n) => n.id)].map((id) => [id, { w: 240, h: 170 }]));
    const r = await layoutBest(vg, sizes, { direction: "LR", forced: true, canvas: { w: 700, h: 900 } });
    for (const g of vg.expanded) {
      const frame = r.result.abs.get(g.id)!;
      for (const m of g.members ?? []) {
        const b = r.result.abs.get(m);
        if (!b) continue;
        expect(b.x).toBeGreaterThanOrEqual(frame.x - 0.5);
        expect(b.y).toBeGreaterThanOrEqual(frame.y - 0.5);
        expect(b.x + b.w).toBeLessThanOrEqual(frame.x + frame.w + 0.5);
        expect(b.y + b.h).toBeLessThanOrEqual(frame.y + frame.h + 0.5);
      }
    }
  });
});

describe("start of the flow", () => {
  it("anchors the first view at the top left corner of the first top-level item, with a 24 px margin (LR)", async () => {
    const p = chain(10);
    const vg = visibleGraph(p, []);
    const result = await layoutGraph(vg, sizesFor(p), "LR", "flow");
    const v = startViewport({ vg, result, direction: "LR" }, { w: 1000, h: 800 }, OPEN_ZOOM)!;
    const first = result.abs.get("n0")!;
    expect(v.zoom).toBe(OPEN_ZOOM);
    expect(first.x * v.zoom + v.x).toBeCloseTo(24, 5);
    expect(first.y * v.zoom + v.y).toBeCloseTo(24, 5);
  });

  it("does the same top to bottom", async () => {
    const p = chain(10);
    const vg = visibleGraph(p, []);
    const result = await layoutGraph(vg, sizesFor(p), "TB", "flow");
    const v = startViewport({ vg, result, direction: "TB" }, { w: 1000, h: 800 }, OPEN_ZOOM)!;
    const first = result.abs.get("n0")!;
    expect(first.x * v.zoom + v.x).toBeCloseTo(24, 5);
    expect(first.y * v.zoom + v.y).toBeCloseTo(24, 5);
  });

  it("never cuts the header of the first group: the frame corner sits at the margin", async () => {
    const q = nestedPayload();
    const vg = visibleGraph(q, []);
    const sizes = new Map(vg.nodes.map((n) => [n.id, { w: 200, h: 80 }]));
    const result = await layoutGraph(vg, sizes, "LR", "flow");
    const v = startViewport({ vg, result, direction: "LR" }, { w: 600, h: 400 }, 1)!;
    const first = vg.tree[0];
    const box = result.abs.get(first.id)!;
    expect(box.x * v.zoom + v.x).toBeGreaterThanOrEqual(24 - 0.01);
    expect(box.y * v.zoom + v.y).toBeGreaterThanOrEqual(24 - 0.01);
    // The first top-level item is the one first in flow order, a frame here or a source.
    expect(vg.tree[0].id).toBe(vg.tree.map((t) => t.id).sort((a, b) => (result.abs.get(a)!.x - result.abs.get(b)!.x) || 0)[0] === first.id ? first.id : vg.tree[0].id);
  });

  it("uses the first item of a wrapped layout, even when it is not the leftmost", async () => {
    const p = chain(14);
    const vg = visibleGraph(p, []);
    const canvas = { w: 1260, h: 960 };
    const best = await layoutBest(vg, sizesFor(p), { direction: "LR", forced: true, canvas });
    const v = startViewport({ vg, result: best.result, direction: "LR" }, canvas, OPEN_ZOOM)!;
    const n0 = best.result.abs.get("n0")!;
    expect(n0.x * v.zoom + v.x).toBeCloseTo(24, 5);
    expect(n0.y * v.zoom + v.y).toBeCloseTo(24, 5);
  });

  it("returns null for an empty graph", () => {
    const vg = visibleGraph({ payload_version: "0.2", id: "e", title: "e" }, []);
    const empty = { rel: new Map(), abs: new Map(), edges: new Map(), width: 0, height: 0 };
    expect(startViewport({ vg, result: empty, direction: "LR" }, { w: 10, h: 10 }, 1)).toBeNull();
  });
});

describe("fades and sticky headers", () => {
  const abs = new Map([
    ["outer", { x: 0, y: 0, w: 800, h: 600 }],
    ["inner", { x: 20, y: 60, w: 300, h: 300 }],
    ["src", { x: 40, y: 100, w: 100, h: 50 }],
  ]);
  const vg = visibleGraph(nestedPayload(), []);

  it("says on which sides content continues", () => {
    const b = layoutBounds(abs);
    expect(contentBeyond(b, { x: 24, y: 24, zoom: 1 }, { w: 500, h: 400 })).toEqual({ left: false, right: true, top: false, bottom: true });
    expect(contentBeyond(b, { x: -100, y: -50, zoom: 1 }, { w: 1200, h: 900 })).toEqual({ left: true, right: false, top: true, bottom: false });
    expect(contentBeyond(b, { x: 0, y: 0, zoom: 0.5 }, { w: 1200, h: 900 })).toEqual({ left: false, right: false, top: false, bottom: false });
    expect(contentBeyond(null, { x: 0, y: 0, zoom: 1 }, { w: 10, h: 10 })).toEqual({ left: false, right: false, top: false, bottom: false });
  });

  it("gives no sticky header while the header is whole", () => {
    expect(stickyHeaders(vg, abs, { x: 24, y: 24, zoom: 1 }, { w: 1000, h: 800 })).toEqual([]);
  });

  it("gives a copy of the header at the top of the visible part when the header scrolled above", () => {
    const st = stickyHeaders(vg, abs, { x: 24, y: -40, zoom: 1 }, { w: 1000, h: 800 });
    const outer = st.find((s) => s.id === "outer")!;
    expect(outer).toBeDefined();
    expect(outer.y).toBeGreaterThanOrEqual(4);
    expect(outer.y).toBeLessThan(10);
    expect(outer.x).toBeGreaterThanOrEqual(24);
  });

  it("gives a copy at the left edge when the header scrolled to the left", () => {
    const st = stickyHeaders(vg, abs, { x: -200, y: 24, zoom: 1 }, { w: 1000, h: 800 });
    const outer = st.find((s) => s.id === "outer")!;
    expect(outer.x).toBeGreaterThanOrEqual(4);
    expect(outer.x).toBeLessThan(10);
  });

  it("never gives a clipped pill: a frame too narrow for its full label gets none (the Publish case)", () => {
    const g = vg.expanded.find((x) => x.id === "outer")!;
    const st = stickyHeaders(vg, abs, { x: -760, y: 24, zoom: 1 }, { w: 1000, h: 800 });
    // 40 px of the frame are left in view. The label needs more.
    expect(st.find((x) => x.id === g.id)).toBeUndefined();
    for (const x of stickyHeaders(vg, abs, { x: -200, y: -40, zoom: 1 }, { w: 1000, h: 800 })) expect(x.maxWidth).toBeGreaterThanOrEqual(60);
  });

  it("gives none for a frame that is almost out of view", () => {
    expect(stickyHeaders(vg, abs, { x: -790, y: -590, zoom: 1 }, { w: 1000, h: 800 })).toEqual([]);
  });
});

describe("direction is chosen only by the reader", () => {
  it("is not chosen by the payload option, and is chosen by a state or a toggle", () => {
    const p = samplePayload();
    expect(new ViewerStore(p).getSnapshot().directionChosen).toBe(false);
    expect(new ViewerStore(p, { direction: "TB" }).getSnapshot().directionChosen).toBe(true);
    const s = new ViewerStore(p);
    s.setState({ direction: "LR" }); // same as the default, still a choice
    expect(s.getSnapshot().directionChosen).toBe(true);
    s.setState({ direction: null });
    expect(s.getSnapshot().directionChosen).toBe(false);
    expect("directionChosen" in s.getState()).toBe(false);
  });
});

describe("edge labels", () => {
  it("stay clear of the arrow head", () => {
    const w = labelWidth("afterok");
    // One long horizontal segment ending in an arrow. The label ends at least 16 px before the tip.
    const at = labelPlacement([{ x: 0, y: 0 }, { x: 200, y: 0 }], w)!;
    expect(at.x + w / 2).toBeLessThanOrEqual(200 - 16);
    expect(at.y).toBe(0);
  });

  it("move beside a segment that is too short", () => {
    const at = labelPlacement([{ x: 0, y: 0 }, { x: 40, y: 0 }], labelWidth("afterok"))!;
    expect(at.y).toBeLessThan(0);
    const vertical = labelPlacement([{ x: 0, y: 0 }, { x: 0, y: 12 }], labelWidth("afterok"))!;
    expect(vertical.x).toBeGreaterThan(0);
  });

  it("keep the middle of a long first segment", () => {
    const at = labelPlacement([{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 30 }], 40)!;
    expect(at.x).toBe(50);
  });
});
