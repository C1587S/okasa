/**
 * Canvas part C, item 4 (critic C4): the force and radial arrangements place nodes freely, so a frame could hold a node
 * that is not its member. Frames are not drawn then. Each node carries the tag of its stage instead.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { cleanup, waitFor } from "@testing-library/react";
import { forceBase } from "../src/arrange";
import { buildExportSvg } from "../src/export";
import { DEFAULT_FORCE } from "../src/force";
import { buildFlow, stageTag } from "../src/flow";
import { visibleGraph } from "../src/graph";
import { mount, type ViewerHandle } from "../src/mount";
import type { ViewPayload } from "../src/payload";
import { installDomMocks } from "./helpers";

const stages = JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view-0.3/schema_style.payload.json"), "utf8")) as ViewPayload;

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.replaceChildren();
});

describe("a free arrangement draws no frame", () => {
  it("names the top-level stage of a node, through nested groups", () => {
    const vg = visibleGraph(stages, []);
    expect(stageTag(vg, "aggregate_ext")).toEqual({ tag: "b", label: "Aggregate" });
    expect(stageTag(vg, "lookup")?.tag).toBe("a");
  });

  it("buildFlow without frames: no frame and no header node, no parent, the canvas position, a stage tag on each node", () => {
    const vg = visibleGraph(stages, []);
    const sizes = new Map(vg.nodes.map((n) => [n.id, { w: 200, h: 80 }]));
    const layout = forceBase(vg, sizes, DEFAULT_FORCE, "LR");
    const flow = buildFlow(vg, layout, null, false, null, true, undefined, { frames: false });
    expect(flow.nodes.some((n) => n.type === "frame" || n.type === "head")).toBe(false);
    for (const n of flow.nodes) {
      expect(n.parentId, n.id).toBeUndefined();
      const b = layout.abs.get(n.id)!;
      expect(n.position).toEqual({ x: b.x, y: b.y });
      expect((n.data as { stage?: { tag: string } }).stage?.tag, n.id).toMatch(/^[abcd]$/);
    }
    // The export of the same view draws no frame either, and prints the stage tags.
    const svg = buildExportSvg({ payload: stages, vg, layout, themeName: "schema", frames: false }).svg;
    expect(svg).not.toContain('stroke-dasharray="5 4"');
    expect((svg.match(/>b<\/text>/g) ?? []).length).toBeGreaterThanOrEqual(6);
  });

  for (const arrange of ["force", "radial"] as const) {
    it(`${arrange}: the canvas shows stage tags and no frame, and layered brings the frames back`, async () => {
      const el = document.createElement("div");
      document.body.appendChild(el);
      handle = mount(el, stages, { state: { collapsed: [], arrange } });
      await waitFor(() => expect(el.querySelectorAll(".react-flow__node .dn-stage-tag").length).toBeGreaterThan(5), { timeout: 15000 });
      expect(el.querySelector(".react-flow__node .dn-frame")).toBeNull();
      handle.setState({ arrange: "layered" });
      await waitFor(() => expect(el.querySelector(".react-flow__node .dn-frame")).not.toBeNull(), { timeout: 15000 });
      expect(el.querySelector(".react-flow__node .dn-stage-tag")).toBeNull();
    }, 40000);
  }
});
