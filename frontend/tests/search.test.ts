import { describe, expect, it } from "vitest";
import { visibleGraph } from "../src/graph";
import { neighbour } from "../src/nav";
import { normalizePayload } from "../src/normalize";
import { revealCollapsed, searchPayload } from "../src/search";
import { nestedPayload, samplePayload } from "./helpers";

describe("search", () => {
  const p = normalizePayload(samplePayload());

  it("matches labels case-insensitively by substring", () => {
    const hits = searchPayload(p, "MEDIAN");
    expect(hits[0]).toMatchObject({ type: "node", id: "median" });
    expect(searchPayload(p, "over dr").map((h) => h.id)).toContain("median");
  });

  it("matches ids and short names", () => {
    expect(searchPayload(p, "impacts").some((h) => h.id === "impacts" && h.type === "node")).toBe(true);
    const q = JSON.parse(JSON.stringify(p));
    q.nodes[1].short = "avg-op";
    expect(searchPayload(q, "avg-op")[0]).toMatchObject({ id: "mean", detail: "short name avg-op" });
  });

  it("matches group labels, dimension names and node type names", () => {
    expect(searchPayload(p, "reduction").some((h) => h.type === "group" && h.id === "reduce")).toBe(true);
    const dims = searchPayload(p, "regi");
    expect(dims.some((h) => h.type === "dim" && h.id === "region")).toBe(true);
    expect(dims.some((h) => h.type === "node")).toBe(true);
    const q = JSON.parse(JSON.stringify(p));
    q.nodes[4].type = "slurm-array";
    const types = searchPayload(q, "slurm array");
    expect(types.some((h) => h.id === "run" && h.detail.startsWith("type"))).toBe(true);
  });

  it("returns nothing for an empty query or no match", () => {
    expect(searchPayload(p, "")).toEqual([]);
    expect(searchPayload(p, "   ")).toEqual([]);
    expect(searchPayload(p, "zzzzzz")).toEqual([]);
  });

  it("ranks a label start before a later match", () => {
    const q = nestedPayload();
    q.nodes![0].label = "alpha beta";
    q.nodes![1].label = "beta alpha";
    const ids = searchPayload(q, "alpha").map((h) => h.id);
    expect(ids.indexOf("src")).toBeLessThan(ids.indexOf("a1"));
  });

  it("reveals the groups that hide a hit", () => {
    const q = nestedPayload();
    expect(revealCollapsed(q, ["inner", "outer"], "a1")).toEqual([]);
    expect(revealCollapsed(q, ["inner", "outer"], "src")).toEqual(["inner", "outer"]);
    expect(revealCollapsed(q, ["inner", "outer"], "inner")).toEqual(["inner"]);
    expect(revealCollapsed(q, ["inner"], "b1")).toEqual(["inner"]);
  });
});

describe("neighbour navigation", () => {
  const q = nestedPayload();
  const vg = visibleGraph(q, []);
  const boxes = new Map([
    ["src", { x: 0, y: 100, w: 60, h: 40 }],
    ["a1", { x: 100, y: 0, w: 60, h: 40 }],
    ["a2", { x: 100, y: 200, w: 60, h: 40 }],
    ["b1", { x: 200, y: 100, w: 60, h: 40 }],
    ["sink", { x: 300, y: 100, w: 60, h: 40 }],
  ]);

  it("goes right to a successor and left to a predecessor in LR", () => {
    expect(neighbour(vg, boxes, "src", "right", "LR")).toBe("a1");
    expect(neighbour(vg, boxes, "b1", "left", "LR")).toMatch(/^a[12]$/);
    expect(neighbour(vg, boxes, "b1", "right", "LR")).toBe("sink");
    expect(neighbour(vg, boxes, "sink", "right", "LR")).toBeNull();
    expect(neighbour(vg, boxes, "src", "left", "LR")).toBeNull();
  });

  it("goes down to successors and up to predecessors in TB", () => {
    const tb = new Map([...boxes].map(([k, b]) => [k, { x: b.y, y: b.x, w: b.h, h: b.w }]));
    expect(neighbour(vg, tb, "src", "down", "TB")).toBe("a1");
    expect(neighbour(vg, tb, "sink", "up", "TB")).toBe("b1");
  });

  it("moves across the flow to the nearest neighbour above or below", () => {
    // a1 and a2 are linked by an edge. a2 is below a1.
    expect(neighbour(vg, boxes, "a1", "down", "LR")).toBe("a2");
    expect(neighbour(vg, boxes, "a2", "up", "LR")).toBe("a1");
  });

  it("falls back to the nearest item in that direction when edges give none", () => {
    expect(neighbour(vg, boxes, "sink", "up", "LR")).toBe("a1");
  });

  it("goes from an open frame to its first member along the flow", () => {
    const withFrames = new Map([...boxes, ["outer", { x: 90, y: -20, w: 200, h: 280 }], ["inner", { x: 95, y: -10, w: 80, h: 260 }]]);
    expect(neighbour(vg, withFrames, "outer", "right", "LR")).toBe("a1");
    expect(neighbour(vg, withFrames, "outer", "left", "LR")).toBeNull();
    expect(neighbour(vg, withFrames, "inner", "right", "LR")).toBe("a1");
  });

  it("returns null for an unknown node", () => {
    expect(neighbour(vg, boxes, "zzz", "right", "LR")).toBeNull();
  });
});
