import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { climbingEdges, markProblems, routesAroundGroups } from "../src/audit";
import { initialCollapsed, visibleGraph } from "../src/graph";
import { LAYOUT_STYLES, layoutBest, layoutGraph, stylesFor } from "../src/layout";
import { obstacleRects, placeEdgeDecor } from "../src/labels";
import { normalizePayload } from "../src/normalize";
import type { ViewPayload } from "../src/payload";
import { to03 } from "./helpers";

const dir = resolve(process.cwd(), "../tests/fixtures/view");
const fixtures = readdirSync(dir).filter((f) => f.endsWith(".payload.json"));
const load = (f: string) => normalizePayload(to03(JSON.parse(readFileSync(resolve(dir, f), "utf8")) as ViewPayload));

/**
 * Known defect, left for canvas part B, which reworks edges. None is known on the toy fixtures. An entry names the exact route and goes when a fix removes it.
 */
const KNOWN_AROUND: Readonly<Record<string, readonly string[]>> = {};

describe("top to bottom keeps groups in a column", () => {
  it("wrapping styles are for left to right only", () => {
    expect(stylesFor("TB").some((s) => s.startsWith("wrap"))).toBe(false);
    expect(stylesFor("LR")).toEqual(LAYOUT_STYLES);
  });
  for (const f of fixtures) {
    it(`${f}: no edge climbs back and no route runs around a group`, async () => {
      const payload = load(f);
      const states = [initialCollapsed(payload, null), (payload.groups ?? []).map((g) => g.id)];
      for (const [i, collapsed] of states.entries()) {
        const vg = visibleGraph(payload, collapsed);
        const sizes = new Map([...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)].map((id) => [id, { w: 230, h: 150 }]));
        // A small canvas forces the style search.
        const best = await layoutBest(vg, sizes, { direction: "TB", forced: true, canvas: { w: 700, h: 500 } });
        expect(best.direction).toBe("TB");
        expect(climbingEdges(vg, best.result.edges), "climb").toEqual([]);
        const known = i === 0 ? (KNOWN_AROUND[f] ?? []) : [];
        expect(routesAroundGroups(vg, best.result.abs, best.result.edges), "around").toEqual(known);
      }
    }, 120000);
  }
});

describe("every dependency edge keeps its mark", () => {
  for (const f of fixtures) {
    for (const direction of ["LR", "TB"] as const) {
      it(`${f} ${direction}, every style: the mark exists and nothing covers it`, async () => {
        const payload = load(f);
        for (const collapsed of [initialCollapsed(payload, null), (payload.groups ?? []).map((g) => g.id)]) {
          const vg = visibleGraph(payload, collapsed);
          const sizes = new Map([...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)].map((id) => [id, { w: 230, h: 150 }]));
          for (const style of LAYOUT_STYLES) {
            const layout = await layoutGraph(vg, sizes, direction, style, { w: 1260, h: 960 });
            const decor = placeEdgeDecor(vg, layout, (e) => layout.edges.get(e.key));
            expect(markProblems(vg, decor.marks, decor.labels, obstacleRects(vg, layout)), style).toEqual([]);
          }
        }
      }, 120000);
    }
  }
  it("slurm_stages: the afternotok edge has a cross mark in both directions", async () => {
    const payload = load("slurm_stages.payload.json");
    const vg = visibleGraph(payload, initialCollapsed(payload, null));
    expect(vg.edges.some((e) => e.dependency === "afternotok" && e.tone === "fail")).toBe(true);
    const sizes = new Map(vg.nodes.map((n) => [n.id, { w: 230, h: 150 }]));
    for (const direction of ["LR", "TB"] as const) {
      const layout = await layoutGraph(vg, sizes, direction, "flow", { w: 1260, h: 960 });
      const decor = placeEdgeDecor(vg, layout, (e) => layout.edges.get(e.key));
      expect(decor.marks.get("surge->triage"), direction).toBeTruthy();
    }
  });
});
