import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { initialCollapsed, visibleGraph } from "../src/graph";
import { LAYOUT_STYLES, headerRects, layoutBest, layoutGraph, stackIds, stylesFor } from "../src/layout";
import { normalizePayload } from "../src/normalize";
import type { ViewPayload } from "../src/payload";
import { auditRoute, auditSides, doublesBack, nodeBoxes, parallelClose } from "../src/reroute";

const dir = resolve(process.cwd(), "../tests/fixtures/view");
const fixtures = readdirSync(dir).filter((f) => f.endsWith(".payload.json"));

async function audit(file: string, direction: "LR" | "TB", style: (typeof LAYOUT_STYLES)[number], collapseAll: boolean) {
  const payload = normalizePayload(JSON.parse(readFileSync(resolve(dir, file), "utf8")) as ViewPayload);
  const collapsed = collapseAll ? (payload.groups ?? []).map((g) => g.id) : initialCollapsed(payload, null);
  const vg = visibleGraph(payload, collapsed);
  const sizes = new Map([...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)].map((id) => [id, { w: 230, h: 150 }]));
  const layout = await layoutGraph(vg, sizes, direction, style, { w: 1260, h: 960 });
  const nodes = nodeBoxes(vg, layout.abs, stackIds(vg));
  const headers = headerRects(vg, layout.abs);
  const groups = new Map(vg.expanded.flatMap((g) => (layout.abs.has(g.id) ? [[g.id, layout.abs.get(g.id)!] as const] : [])));
  const bad: string[] = [];
  for (const e of vg.edges) {
    const pts = layout.edges.get(e.key);
    if (!pts) continue;
    const v = auditRoute(pts, nodes, headers, groups, [e.source, e.target]);
    if (doublesBack(pts)) bad.push(`${e.key}: runs back over itself`);
    const from = nodes.get(e.source);
    const to = nodes.get(e.target);
    if (from && to) for (const f of auditSides(pts, from, to, e.kind, direction)) bad.push(`${e.key}: rule 5, ${f}`);
    if (v.length) bad.push(`${e.key}: rule ${v[0].rule} ${v[0].with} at ${Math.round(v[0].at.x)},${Math.round(v[0].at.y)}`);
  }
  for (const k of parallelClose(layout.edges)) bad.push(`${k}: rule 7, runs parallel and closer than 10 px to another edge`);
  return bad;
}

describe("carriage return", () => {
  it("slurm_stages LR: surge->post leaves on its flow side and runs once through the gutter, not around a group", async () => {
    const payload = normalizePayload(JSON.parse(readFileSync(resolve(dir, "slurm_stages.payload.json"), "utf8")) as ViewPayload);
    const vg = visibleGraph(payload, initialCollapsed(payload, null));
    const sizes = new Map(vg.nodes.map((n) => [n.id, { w: 230, h: 170 }]));
    const best = await layoutBest(vg, sizes, { direction: "LR", forced: true, canvas: { w: 1260, h: 910 } });
    const r = best.result.edges.get("surge->post")!;
    const from = best.result.abs.get("surge")!;
    // The job array is a stack: its edges leave from the front card, 12 px inside the box.
    expect(Math.abs(r[0].x - (from.x + from.w - 12))).toBeLessThan(1);
    expect(r.length).toBeLessThanOrEqual(7);
  }, 60000);
});

/**
 * Known defects, pinned so that a change shows. Each entry names the exact findings of one fixture, direction and collapse
 * state. A style may report them or not, and nothing else. The plain flow style must report exactly them: a fix makes the
 * test fail, and then the entry goes.
 * None is known on the toy fixtures.
 */
const KNOWN_PARALLEL: Readonly<Record<string, readonly string[]>> = {};
/**
 * The findings the plain flow style must report exactly. Empty.
 */
const KNOWN_FLOW: Readonly<Record<string, readonly string[]>> = {};

describe("no edge crosses a node, a header or a group border", () => {
  it("slurm_stages LR, every style", async () => {
    for (const style of LAYOUT_STYLES) expect(await audit("slurm_stages.payload.json", "LR", style, false), `LR ${style}`).toEqual([]);
  }, 120000);
  for (const f of fixtures) {
    for (const direction of ["LR", "TB"] as const) {
      // Every style the viewer tries in this direction. Top to bottom never tries the wrapping styles.
      it(`${f} ${direction}, every style, expanded and collapsed`, async () => {
        for (const style of stylesFor(direction)) {
          for (const collapse of [false, true]) {
            const state = collapse ? "collapsed" : "expanded";
            const known = KNOWN_PARALLEL[`${f} ${direction} ${state}`] ?? [];
            const found = await audit(f, direction, style, collapse);
            expect(found.filter((x) => !known.includes(x)), `${style} ${state}`).toEqual([]);
            const flowKnown = KNOWN_FLOW[`${f} ${direction} ${state}`];
            if (style === "flow" && flowKnown) expect(found, `${style} ${state}: the pinned defect`).toEqual(flowKnown);
          }
        }
      }, 300000);
    }
  }
});
