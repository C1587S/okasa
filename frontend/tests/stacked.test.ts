/**
 * Canvas part C, item 1 (critic C3): a flow with stages stacks them top to bottom in spec order, each laid out left to
 * right inside, and the first view opens at 100 % on the first stage when a fit would be too small to read.
 * Item 2 (critic C1): the edges of a node meet its mark (pill, header, title rule, formula), never its caption.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { facingRoutes } from "../src/arrange";
import { initialCollapsed, initialFolds, visibleGraph, type VisibleGraph } from "../src/graph";
import { BAND_GAP, bandsOf, buildElkGraph, firstStageViewport, firstViewNotice, fitZoom, headerRects, layoutGraph, layoutStacked, opensFitted, stackIds, withStubs, type Anchor } from "../src/layout";
import type { ViewPayload } from "../src/payload";
import { auditRoute, auditSides, nodeBoxes, samplePolyline } from "../src/reroute";
import { linkWires } from "../src/links";
import { highlight } from "../src/tracks";

const dir = resolve(process.cwd(), "../tests/fixtures/view-0.3");
const load = (f: string) => JSON.parse(readFileSync(resolve(dir, f), "utf8")) as ViewPayload;
const schemaStyle = load("schema_style.payload.json");
/** The fixture with filler nodes so that it holds more than 30 nodes. The fillers join no group and no edge. */
const padded = (p: ViewPayload): ViewPayload => {
  const copy = JSON.parse(JSON.stringify(p)) as ViewPayload;
  const base = copy.nodes!.find((n) => n.id === "meta")!;
  for (let i = 0; i < 15; i++) copy.nodes!.push({ ...JSON.parse(JSON.stringify(base)), id: `filler${i}`, label: `Filler ${i}`, rows: [], dims: [] });
  return copy;
};
const plan = load("synthetic_plan.payload.json");
const specOrder = (p: ViewPayload) => new Map((p.groups ?? []).map((g, i) => [g.id, i]));
const sizesOf = (vg: VisibleGraph, w = 230, h = 150) => new Map([...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)].map((id) => [id, { w, h }]));

/** An operation 300 px wide with a 28 px pill of 140 px at its top: the caption below is wider than the pill. */
function opAnchors(p: ViewPayload, vg: VisibleGraph): Map<string, Anchor> {
  const out = new Map<string, Anchor>();
  for (const n of vg.nodes) out.set(n.id, n.kind === "op" ? { x: 0, y: 0, w: 140, h: 28 } : { x: 0, y: 0, w: 230, h: 28 });
  void p;
  return out;
}

describe("bands", () => {
  it("are the top-level stages in spec order, and null for a flow without stages", () => {
    const vg = visibleGraph(schemaStyle, []);
    const bands = bandsOf(vg, specOrder(schemaStyle))!;
    expect(bands.map((b) => b.stage?.tag)).toEqual(["a", "b", "c", "d"]);
    expect(bandsOf(visibleGraph(plan, []))).toBeNull();
  });
});

describe("the stacked arrangement", () => {
  for (const [name, p] of [["schema_style", schemaStyle]] as const) {
    it(`${name}: stacks the stages top to bottom at one left edge, each frame as wide as the widest, members inside`, async () => {
      const vg = visibleGraph(p, initialCollapsed(p, null));
      const r = (await layoutStacked(vg, sizesOf(vg), { canvas: { w: 1260, h: 880 }, specOrder: specOrder(p) }))!;
      const bands = bandsOf(vg, specOrder(p))!;
      const frames = bands.map((b) => r.abs.get(b.items[0].id)!);
      for (let i = 1; i < frames.length; i++) {
        expect(frames[i].y, `band ${i}`).toBeGreaterThanOrEqual(frames[i - 1].y + frames[i - 1].h + BAND_GAP - 0.5);
        expect(frames[i].x).toBeCloseTo(frames[0].x, 3);
        expect(frames[i].w).toBeCloseTo(frames[0].w, 3);
      }
      for (const n of vg.nodes) {
        const b = r.abs.get(n.id)!;
        let g = vg.parentOf.get(n.id) ?? null;
        while (g) {
          const f = r.abs.get(g)!;
          expect(b.x >= f.x && b.y >= f.y && b.x + b.w <= f.x + f.w + 0.5 && b.y + b.h <= f.y + f.h + 0.5, `${n.id} in ${g}`).toBe(true);
          g = vg.parentOf.get(g) ?? null;
        }
      }
      // Every edge has a route from its source to its target.
      for (const e of vg.edges) expect(r.edges.get(e.key)?.length ?? 0, e.key).toBeGreaterThanOrEqual(2);
    }, 120000);
  }

  it("schema_style: is no longer a strip: the layout is at most twice as wide as it is high", async () => {
    const vg = visibleGraph(schemaStyle, initialCollapsed(schemaStyle, null));
    const r = (await layoutStacked(vg, sizesOf(vg), { canvas: { w: 1260, h: 880 }, specOrder: specOrder(schemaStyle) }))!;
    expect(r.width / r.height).toBeLessThan(2);
  }, 120000);

  for (const [name, p] of [["schema_style", schemaStyle]] as const) it(`${name}: an edge between two bands crosses no node and no header`, async () => {
    const vg = visibleGraph(p, []);
    const r = (await layoutStacked(vg, sizesOf(vg), { canvas: { w: 1260, h: 880 }, specOrder: specOrder(p) }))!;
    const bands = bandsOf(vg, specOrder(p))!;
    const bandOf = new Map<string, number>();
    bands.forEach((b, i) => {
      const walk = (items: typeof b.items) => items.forEach((t) => (bandOf.set(t.id, i), walk(t.children)));
      walk(b.items);
    });
    const nodes = nodeBoxes(vg, r.abs, stackIds(vg));
    const heads = headerRects(vg, r.abs);
    const cross = vg.edges.filter((e) => bandOf.get(e.source) !== bandOf.get(e.target));
    expect(cross.length).toBeGreaterThan(0);
    for (const e of cross) expect(auditRoute(r.edges.get(e.key)!, nodes, heads, new Map(), [e.source, e.target]).filter((v) => v.rule === 1 || v.with.endsWith("header")), e.key).toEqual([]);
  }, 120000);
});

describe("the first view", () => {
  it("opens fitted only when the fitted body text is at least the smallest text of the theme", () => {
    expect(opensFitted(1)).toBe(true);
    expect(opensFitted(0.95)).toBe(true);
    expect(opensFitted(0.9)).toBe(false);
    expect(opensFitted(0.5)).toBe(false);
    expect(opensFitted(0.95, 12)).toBe(false);
  });

  it("a flow too large to fit at 1260 by 880: opens at 100 % with the top left of stage a in view, and says so", async () => {
    const vg = visibleGraph(schemaStyle, initialCollapsed(schemaStyle, null));
    const r = (await layoutStacked(vg, sizesOf(vg, 520, 360), { canvas: { w: 1260, h: 880 }, specOrder: specOrder(schemaStyle) }))!;
    expect(opensFitted(fitZoom(r, { w: 1260, h: 880 }))).toBe(false);
    const v = firstStageViewport(vg, r);
    const a = r.abs.get("inputs")!;
    expect(v.zoom).toBe(1);
    expect(a.x * v.zoom + v.x).toBeCloseTo(24, 3);
    expect(a.y * v.zoom + v.y).toBeCloseTo(24, 3);
    expect(firstViewNotice(vg, r)).toBe("stage a of 4 in view. f fits all");
  }, 120000);
});

describe("folded one_of groups (flows over 30 nodes)", () => {
  it("fold every one_of of a flow of more than 30 nodes, unless the opener fixed the collapsed set", () => {
    const big = padded(schemaStyle);
    expect(big.nodes!.length).toBeGreaterThan(30);
    expect(initialFolds(big, false)).toEqual(["kind"]);
    expect(initialFolds(big, true)).toEqual([]);
    expect(initialFolds(schemaStyle, false)).toEqual([]);
  });

  it("show the default member, else the first, and draw no edge to a folded member", () => {
    const big = padded(schemaStyle);
    const vg = visibleGraph(big, [], { folded: initialFolds(big, false) });
    expect(vg.folds?.get("kind")).toEqual({ shown: "aggregate_ext", of: 3 });
    const ids = new Set(vg.nodes.map((n) => n.id));
    expect(ids.has("aggregate_ext")).toBe(true);
    expect(ids.has("aggregate_int")).toBe(false);
    expect(vg.represent.get("aggregate_int")).toBe("kind");
    for (const e of vg.edges) {
      expect(ids.has(e.source) || vg.expanded.some((g) => g.id === e.source) || vg.collapsed.some((g) => g.id === e.source), e.key).toBe(true);
      expect(ids.has(e.target) || vg.expanded.some((g) => g.id === e.target) || vg.collapsed.some((g) => g.id === e.target), e.key).toBe(true);
    }
    // An input that the shown member also takes is drawn once, to the member, not again to the frame.
    const intoGroup = vg.edges.filter((e) => e.target === "kind");
    for (const e of intoGroup) expect(vg.edges.some((x) => x.source === e.source && x.target === "aggregate_ext"), e.key).toBe(false);
  });
});

describe("edges meet the mark of a node, not its caption", () => {
  it("gives an anchored node two fixed ports at the middle of its anchor", () => {
    const vg = visibleGraph(schemaStyle, []);
    const anchors = opAnchors(schemaStyle, vg);
    const g = buildElkGraph(vg, sizesOf(vg, 300, 90), "LR", "flow", undefined, anchors);
    const find = (items: typeof g.children, id: string): NonNullable<typeof g.children>[number] | undefined => {
      for (const c of items ?? []) {
        if (c.id === id) return c;
        const f = find(c.children, id);
        if (f) return f;
      }
      return undefined;
    };
    const op = find(g.children, "aggregate_ext")!;
    expect(op.layoutOptions?.["elk.portConstraints"]).toBe("FIXED_POS");
    expect(op.ports?.map((p) => [p.x, p.y])).toEqual([
      [0, 14],
      [300, 14],
    ]);
    const into = g.edges!.find((e) => e.targets[0].startsWith("aggregate_ext"))!;
    expect(into.targets[0]).not.toBe("aggregate_ext");
    // Top to bottom keeps the box ports.
    const tb = buildElkGraph(vg, sizesOf(vg, 300, 90), "TB", "flow", undefined, anchors);
    expect(find(tb.children, "aggregate_ext")!.ports).toBeUndefined();
  });

  it("schema_style: every edge of an operation starts at the right end of its pill and ends at the left end, at the pill's middle", async () => {
    const vg = visibleGraph(schemaStyle, []);
    const anchors = opAnchors(schemaStyle, vg);
    const r = await layoutGraph(vg, sizesOf(vg, 300, 90), "LR", "flow", undefined, anchors);
    const ops = new Set(vg.nodes.filter((n) => n.kind === "op").map((n) => n.id));
    let checked = 0;
    for (const e of vg.edges) {
      const pts = r.edges.get(e.key)!;
      if (ops.has(e.source)) {
        const b = r.abs.get(e.source)!;
        expect(pts[0], `${e.key} start`).toEqual({ x: b.x + 140, y: b.y + 14 });
        checked++;
      }
      if (ops.has(e.target)) {
        const b = r.abs.get(e.target)!;
        expect(pts[pts.length - 1], `${e.key} end`).toEqual({ x: b.x, y: b.y + 14 });
        checked++;
      }
    }
    expect(checked).toBeGreaterThan(5);
  }, 60000);

  it("the stacked arrangement keeps the ports too", async () => {
    const vg = visibleGraph(schemaStyle, []);
    const anchors = opAnchors(schemaStyle, vg);
    const r = (await layoutStacked(vg, sizesOf(vg, 300, 90), { anchors, specOrder: specOrder(schemaStyle) }))!;
    for (const e of vg.edges) {
      const pts = r.edges.get(e.key)!;
      const t = r.abs.get(e.target)!;
      if (vg.nodes.some((n) => n.id === e.target)) expect(pts[pts.length - 1].y, e.key).toBeCloseTo(t.y + 14, 3);
      const s = r.abs.get(e.source)!;
      if (vg.nodes.some((n) => n.id === e.source)) expect(pts[0].y, e.key).toBeCloseTo(s.y + 14, 3);
    }
  }, 120000);

  it("a stub runs from the anchor to the side of the box, and a free arrangement routes to the anchor", () => {
    const vg = visibleGraph(plan, []);
    const abs = new Map([
      ["x", { x: 0, y: 0, w: 100, h: 60 }],
      ["agg", { x: 200, y: 0, w: 300, h: 90 }],
    ]);
    const anchors = new Map([["agg", { x: 0, y: 0, w: 120, h: 28 }]]);
    const one = { ...vg, edges: vg.edges.filter((e) => e.source === "agg" || e.target === "agg").slice(0, 1) };
    const key = one.edges[0].key;
    const routes = new Map([[key, [{ x: 500, y: 14 }, { x: 560, y: 14 }]]]);
    const stubbed = withStubs({ ...one, edges: one.edges.map((e) => ({ ...e, source: "agg", target: "x" })) }, abs, routes, anchors);
    expect(stubbed.get(key)![0]).toEqual({ x: 320, y: 14 });
    const facing = facingRoutes({ ...one, edges: [{ ...one.edges[0], source: "x", target: "agg" }] }, abs, undefined, anchors);
    const pts = facing.get(key)!;
    expect(pts[pts.length - 1]).toEqual({ x: 200, y: 14 });
  });

  it("a tracked wire through an operation leaves the right end of the pill, not the end of the caption", async () => {
    const vg = visibleGraph(schemaStyle, []);
    const anchors = opAnchors(schemaStyle, vg);
    const layout = await layoutGraph(vg, sizesOf(vg, 300, 90), "LR", "flow", undefined, anchors);
    const hl = highlight(schemaStyle, ["dim:admin"])!;
    const wires = linkWires({ payload: schemaStyle, vg, layout, hl, face: "table", detail: "full", vertical: false });
    const out = wires.find((w) => w.links.includes("aggregate_ext->aggregated#admin"))!;
    const b = layout.abs.get("aggregate_ext")!;
    expect(out.points[0]).toEqual({ x: b.x + 140, y: b.y + 14 });
    const into = wires.find((w) => w.links.includes("weights->aggregate_ext:weights#admin"))!;
    expect(into.points[into.points.length - 1]).toEqual({ x: b.x, y: b.y + 14 });
  }, 60000);
});

describe("a track touches only what carries it (critic C5)", () => {
  for (const [p, sets] of [
    [schemaStyle, [["dim:admin"], ["dim:admin", "dim:region"], ["dim:batch", "dim:year"]]],
  ] as [ViewPayload, string[][]][]) {
    it(`${p.id}: every wire keeps 8 px from every node that is not on its track`, async () => {
      const vg = visibleGraph(p, []);
      const sizes = new Map(vg.nodes.map((n) => [n.id, { w: 230, h: n.kind === "op" ? 90 : 150 }]));
      const anchors = new Map(vg.nodes.map((n) => [n.id, { x: 0, y: 0, w: n.kind === "op" ? 140 : 230, h: 28 }]));
      const layout = (await layoutStacked(vg, sizes, { anchors, specOrder: specOrder(p) }))!;
      for (const tracks of sets) {
        const hl = highlight(p, tracks)!;
        const wires = linkWires({ payload: p, vg, layout, hl, face: "table", detail: "full", vertical: false });
        expect(wires.length).toBeGreaterThan(0);
        for (const w of wires) {
          const own = new Set(hl.channels[w.channel - 1].track.nodes ?? []);
          for (const q of samplePolyline(w.points, 2, 3)) {
            for (const n of vg.nodes) {
              if (own.has(n.id) || n.id === w.source || n.id === w.target) continue;
              const b = layout.abs.get(n.id)!;
              const d = Math.hypot(Math.max(0, b.x - q.x, q.x - (b.x + b.w)), Math.max(0, b.y - q.y, q.y - (b.y + b.h)));
              expect(d, `${w.id} near ${n.id}`).toBeGreaterThanOrEqual(8);
            }
          }
        }
      }
    }, 120000);
  }
});

describe("with anchors, every route of the stacked arrangement is clean", () => {
  for (const p of [schemaStyle]) {
    it(`${p.id}: no edge crosses a node, and each leaves and enters on its flow side`, async () => {
      const vg = visibleGraph(p, []);
      const sizes = new Map(vg.nodes.map((n) => [n.id, { w: 230, h: n.kind === "op" ? 90 : 150 }]));
      const anchors = new Map(vg.nodes.map((n) => [n.id, { x: 0, y: 0, w: n.kind === "op" ? 140 : 230, h: 28 }]));
      const r = (await layoutStacked(vg, sizes, { anchors, specOrder: specOrder(p) }))!;
      const nodes = nodeBoxes(vg, r.abs, stackIds(vg));
      const bad: string[] = [];
      for (const e of vg.edges) {
        const pts = r.edges.get(e.key)!;
        // The stub at an anchored end runs inside its own box, beside the pill: audit the route from the box side.
        const s = r.abs.get(e.source)!;
        const t = r.abs.get(e.target)!;
        const core = pts.filter((q, i) => !(i === 0 && q.x < s.x + s.w - 0.5) && !(i === pts.length - 1 && q.x > t.x + 0.5));
        const from = nodes.get(e.source);
        const to = nodes.get(e.target);
        if (from && to) for (const f of auditSides(core, from, to, e.kind, "LR")) bad.push(`${e.key}: ${f}`);
        for (const v of auditRoute(core, nodes, new Map(), new Map(), [e.source, e.target])) if (v.rule === 1) bad.push(`${e.key}: crosses ${v.with}`);
      }
      expect([...new Set(bad)]).toEqual([]);
    }, 120000);
  }
});

