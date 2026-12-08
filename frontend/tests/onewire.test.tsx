/**
 * Canvas part C, item 10: the schema and terminal faces draw one wire per group, as the static figure. When every member
 * of a `one_of` takes the same input, one edge goes to the group frame with one port label, not one per member.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { cleanup, waitFor } from "@testing-library/react";
import { buildFlow } from "../src/flow";
import { visibleGraph } from "../src/graph";
import { layoutStacked } from "../src/layout";
import { linkWires } from "../src/links";
import { samplePolyline } from "../src/reroute";
import { highlight } from "../src/tracks";
import { mount, type ViewerHandle } from "../src/mount";
import type { ViewPayload } from "../src/payload";
import { installDomMocks } from "./helpers";

const schemaStyle = JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view-0.3/schema_style.payload.json"), "utf8")) as ViewPayload;

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.replaceChildren();
});

describe("one wire per group", () => {
  it("merges the edges of one source into every member of a one_of into one edge to the frame", () => {
    const vg = visibleGraph(schemaStyle, [], { groupInputs: true });
    const into = vg.edges.filter((e) => e.target === "kind");
    expect(into.map((e) => [e.source, e.label ?? e.port]).sort()).toEqual([
      ["reduced", "values"],
      ["weights", "weights"],
    ]);
    for (const e of into) expect(e.keys).toHaveLength(3);
    // No edge of these sources reaches a member any more.
    expect(vg.edges.some((e) => ["reduced", "weights"].includes(e.source) && ["aggregate_ext", "aggregate_int", "aggregate_ratio"].includes(e.target))).toBe(false);
    // Without the option, one edge per member, as before.
    expect(visibleGraph(schemaStyle, []).edges.filter((e) => e.source === "reduced").length).toBeGreaterThanOrEqual(3);
  });

  it("lays the merged edge out to the frame of the group", async () => {
    const vg = visibleGraph(schemaStyle, [], { groupInputs: true });
    const sizes = new Map(vg.nodes.map((n) => [n.id, { w: 200, h: 90 }]));
    const r = (await layoutStacked(vg, sizes, { specOrder: new Map((schemaStyle.groups ?? []).map((g, i) => [g.id, i])) }))!;
    const e = vg.edges.find((x) => x.target === "kind" && x.source === "reduced")!;
    const pts = r.edges.get(e.key)!;
    const frame = r.abs.get("kind")!;
    expect(pts[pts.length - 1].x).toBeCloseTo(frame.x, 0);
  }, 60000);

  it("the canvas draws the port label values once, on an edge whose handle is on the frame", async () => {
    const vg = visibleGraph(schemaStyle, [], { groupInputs: true });
    const sizes = new Map(vg.nodes.map((n) => [n.id, { w: 200, h: 90 }]));
    const r = (await layoutStacked(vg, sizes, { specOrder: new Map((schemaStyle.groups ?? []).map((g, i) => [g.id, i])) }))!;
    const flow = buildFlow(vg, r, null, false, null, true);
    const values = flow.edges.filter((e) => (e.data as { label?: string }).label === "values");
    expect(values).toHaveLength(1);
    expect(values[0].targetHandle).toBe("in:kind");
    expect(flow.nodes.some((n) => n.id === "kind" && n.type === "frame")).toBe(true);
  }, 60000);

  it("the schema canvas mounts with the merged edges", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, schemaStyle, { state: { collapsed: [] } });
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(5), { timeout: 15000 });
    expect(el.querySelector('.react-flow__node[data-id="kind"] .dn-frame')).not.toBeNull();
  }, 30000);

  it("a tracked wire through the frame to a member crosses no other member", async () => {
    const vg = visibleGraph(schemaStyle, [], { groupInputs: true });
    const widths: Record<string, number> = { aggregate_ext: 240, aggregate_int: 330, aggregate_ratio: 200 };
    const sizes = new Map(vg.nodes.map((n) => [n.id, { w: widths[n.id] ?? (n.kind === "op" ? 260 : 200), h: 90 }]));
    const anchors = new Map(vg.nodes.map((n) => [n.id, { x: 0, y: 0, w: n.kind === "op" ? 150 : 200, h: 28 }]));
    // Members of one_of placed at other left edges, as ELK does when their widths differ.
    const r = (await layoutStacked(vg, sizes, { anchors, specOrder: new Map((schemaStyle.groups ?? []).map((g, i) => [g.id, i])) }))!;
    for (const tracks of [["dim:admin"], ["dim:admin", "dim:region"]]) {
      const hl = highlight(schemaStyle, tracks)!;
      const wires = linkWires({ payload: schemaStyle, vg, layout: r, hl, face: "table", detail: "full", vertical: false });
      for (const w of wires.filter((x) => vg.edges.find((e) => e.key === x.edgeKey)?.target === "kind")) {
        for (const q of samplePolyline(w.points, 2, 4)) {
          for (const m of ["aggregate_ext", "aggregate_int", "aggregate_ratio"]) {
            if (m === w.target) continue;
            const b = r.abs.get(m)!;
            const inside = q.x > b.x && q.x < b.x + b.w && q.y > b.y && q.y < b.y + b.h;
            expect(inside, `${w.id} crosses ${m}`).toBe(false);
          }
        }
      }
    }
  }, 60000);
});
