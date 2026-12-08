import { describe, expect, it } from "vitest";
import { flattenTree, initialCollapsed, toggleCollapsed, visibleGraph } from "../src/graph";
import { buildFlow } from "../src/flow";
import { buildElkGraph, readElkResult } from "../src/layout";
import { nestedPayload, samplePayload } from "./helpers";

const ids = (xs: { id: string }[]) => xs.map((x) => x.id).sort();

describe("initialCollapsed", () => {
  it("prefers state.collapsed, then group.collapsed", () => {
    const p = nestedPayload();
    p.groups![1].collapsed = true;
    expect(initialCollapsed(p)).toEqual(["inner"]);
    expect(initialCollapsed(p, { collapsed: ["outer"] })).toEqual(["outer"]);
    expect(initialCollapsed(p, { collapsed: [] })).toEqual([]);
  });
  it("reads payload.state and drops unknown ids", () => {
    const p = samplePayload();
    expect(initialCollapsed(p)).toEqual(["reduce"]);
    expect(initialCollapsed(p, { collapsed: ["nope", "prepare"] })).toEqual(["prepare"]);
  });
});

describe("visibleGraph", () => {
  it("shows everything when nothing is collapsed", () => {
    const vg = visibleGraph(nestedPayload(), []);
    expect(ids(vg.nodes)).toEqual(["a1", "a2", "b1", "sink", "src"]);
    expect(ids(vg.expanded)).toEqual(["inner", "outer"]);
    expect(vg.collapsed).toHaveLength(0);
    expect(vg.edges).toHaveLength(6);
    expect(vg.edges.every((e) => !e.rerouted)).toBe(true);
  });

  it("hides the members of a collapsed group and draws it as one node", () => {
    const vg = visibleGraph(nestedPayload(), ["inner"]);
    expect(ids(vg.nodes)).toEqual(["b1", "sink", "src"]);
    expect(ids(vg.collapsed)).toEqual(["inner"]);
    expect(ids(vg.expanded)).toEqual(["outer"]);
    expect(vg.represent.get("a1")).toBe("inner");
    expect(vg.represent.get("inner")).toBe("inner");
  });

  it("re-attaches edges to the collapsed group and removes duplicates", () => {
    const vg = visibleGraph(nestedPayload(), ["inner"]);
    const pairs = vg.edges.map((e) => `${e.source}>${e.target}:${e.kind}`).sort();
    // src->a1 and src->a2 merge. a1->b1 and a2->b1 merge. a1->a2 is inside the group and disappears.
    expect(pairs).toEqual(["b1>sink:data", "inner>b1:data", "src>inner:data"]);
    const merged = vg.edges.find((e) => e.source === "src")!;
    expect(merged.rerouted).toBe(true);
    expect(merged.keys.sort()).toEqual(["src->a1", "src->a2"]);
    expect(merged.key.startsWith("merged:")).toBe(true);
    const plain = vg.edges.find((e) => e.source === "b1")!;
    expect(plain.rerouted).toBe(false);
    expect(plain.key).toBe("b1->sink");
  });

  it("keeps edges of different kinds apart", () => {
    const p = nestedPayload();
    p.edges!.push({ key: "src->a1:ctl", source: "src", target: "a1", kind: "control" });
    const vg = visibleGraph(p, ["inner"]);
    const kinds = vg.edges.filter((e) => e.source === "src" && e.target === "inner").map((e) => e.kind).sort();
    expect(kinds).toEqual(["control", "data"]);
  });

  it("goes to the outermost collapsed ancestor for nested groups", () => {
    const vg = visibleGraph(nestedPayload(), ["inner", "outer"]);
    expect(ids(vg.nodes)).toEqual(["sink", "src"]);
    expect(ids(vg.collapsed)).toEqual(["outer"]);
    expect(vg.expanded).toHaveLength(0);
    expect(vg.represent.get("inner")).toBe("outer");
    expect(vg.represent.get("a1")).toBe("outer");
    const pairs = vg.edges.map((e) => `${e.source}>${e.target}`).sort();
    expect(pairs).toEqual(["outer>sink", "src>outer"]);
  });

  it("collapsing an outer group alone hides the inner group too", () => {
    const vg = visibleGraph(nestedPayload(), ["outer"]);
    expect(ids(vg.collapsed)).toEqual(["outer"]);
    expect(vg.expanded).toHaveLength(0);
    expect(vg.parentOf.get("outer")).toBeNull();
  });

  it("drops edges that point to nothing", () => {
    const p = nestedPayload();
    p.edges!.push({ key: "x", source: "src", target: "ghost" });
    expect(visibleGraph(p, []).edges.map((e) => e.key)).not.toContain("x");
  });

  it("builds a tree with members in group order", () => {
    const vg = visibleGraph(nestedPayload(), []);
    const flat = flattenTree(vg.tree).map((t) => t.id);
    expect(flat.indexOf("outer")).toBeLessThan(flat.indexOf("inner"));
    expect(flat.indexOf("inner")).toBeLessThan(flat.indexOf("a1"));
    const outer = vg.tree.find((t) => t.id === "outer")!;
    expect(outer.children.map((c) => c.id)).toEqual(["inner", "b1"]);
  });

  it("survives a cycle in the group parents", () => {
    const p = nestedPayload();
    p.groups![0].parent = "inner";
    expect(() => visibleGraph(p, [])).not.toThrow();
  });

  it("handles the sample fixture", () => {
    const p = samplePayload();
    const closed = visibleGraph(p, ["reduce"]);
    expect(ids(closed.collapsed)).toEqual(["reduce"]);
    expect(closed.nodes.map((n) => n.id)).not.toContain("mean");
    const open = visibleGraph(p, []);
    expect(open.nodes.map((n) => n.id)).toContain("mean");
    expect(open.edges).toHaveLength(p.edges!.length);
  });
});

describe("toggleCollapsed", () => {
  it("adds and removes", () => {
    expect(toggleCollapsed([], "a")).toEqual(["a"]);
    expect(toggleCollapsed(["a", "b"], "a")).toEqual(["b"]);
  });
});

describe("layout input and output", () => {
  it("builds a hierarchical ELK graph", () => {
    const vg = visibleGraph(nestedPayload(), []);
    const g = buildElkGraph(vg, new Map([["src", { w: 100, h: 50 }]]), "LR");
    expect(g.layoutOptions?.["elk.algorithm"]).toBe("layered");
    expect(g.layoutOptions?.["elk.hierarchyHandling"]).toBe("INCLUDE_CHILDREN");
    expect(g.layoutOptions?.["elk.direction"]).toBe("RIGHT");
    expect(buildElkGraph(vg, new Map(), "TB").layoutOptions?.["elk.direction"]).toBe("DOWN");
    const outer = g.children!.find((c) => c.id === "outer")!;
    expect(outer.children!.map((c) => c.id)).toEqual(["inner", "b1"]);
    expect(outer.layoutOptions?.["elk.padding"]).toContain("top=");
    expect(g.children!.find((c) => c.id === "src")).toMatchObject({ width: 100, height: 50 });
    expect(g.edges).toHaveLength(6);
  });

  it("reads positions as relative and absolute boxes", () => {
    const vg = visibleGraph(nestedPayload(), []);
    const out = readElkResult(
      {
        id: "root",
        width: 500,
        height: 300,
        children: [{ id: "outer", x: 10, y: 20, width: 200, height: 100, children: [{ id: "b1", x: 5, y: 6, width: 50, height: 40 }] }],
        edges: [{ id: "e4", sources: ["b1"], targets: ["sink"], sections: [{ startPoint: { x: 1, y: 2 }, endPoint: { x: 9, y: 2 }, bendPoints: [{ x: 5, y: 2 }] }] }],
      },
      vg,
    );
    expect(out.rel.get("b1")).toMatchObject({ x: 5, y: 6 });
    expect(out.abs.get("b1")).toMatchObject({ x: 15, y: 26, w: 50, h: 40 });
    expect(out.edges.get("b1->sink")).toHaveLength(3);
  });

  it("turns a layout into React Flow nodes, parents first, with relative positions", () => {
    const vg = visibleGraph(nestedPayload(), ["inner"]);
    const rel = new Map(
      [
        ["outer", { x: 0, y: 0, w: 300, h: 200 }],
        ["inner", { x: 16, y: 40, w: 150, h: 80 }],
        ["b1", { x: 180, y: 40, w: 100, h: 50 }],
        ["src", { x: 0, y: 0, w: 100, h: 50 }],
        ["sink", { x: 400, y: 0, w: 100, h: 50 }],
      ].map(([k, v]) => [k as string, v as { x: number; y: number; w: number; h: number }]),
    );
    const flow = buildFlow(vg, { rel, abs: rel, edges: new Map(), width: 500, height: 200 }, "a1", false);
    const order = flow.nodes.map((n) => n.id);
    expect(order.indexOf("outer")).toBeLessThan(order.indexOf("inner"));
    const inner = flow.nodes.find((n) => n.id === "inner")!;
    expect(inner.type).toBe("collapsed");
    expect(inner.parentId).toBe("outer");
    expect(inner.selected).toBe(true); // a1 is hidden inside the collapsed group
    expect(flow.nodes.find((n) => n.id === "outer")!.type).toBe("frame");
    expect(flow.edges.length).toBe(3);
  });
});
