import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { initialCollapsed, visibleGraph } from "../src/graph";
import { LAYOUT_STYLES, layoutGraph } from "../src/layout";
import { isDependency, placeEdgeDecor, rectDistance } from "../src/labels";
import { normalizePayload } from "../src/normalize";
import type { ViewPayload } from "../src/payload";
import { nodeBoxes } from "../src/reroute";

const dir = resolve(process.cwd(), "../tests/fixtures/view");
const files = readdirSync(dir).filter((f) => f.endsWith(".payload.json"));

type SizeSet = "card" | "row" | "mixed";
const sizeOf = (set: SizeSet, id: string) => {
  if (set === "card") return { w: 230, h: 150 };
  if (set === "row") return { w: 200, h: 60 };
  let h = 0;
  for (const c of id) h = (h * 31 + c.charCodeAt(0)) % 97;
  return { w: 160 + (h % 4) * 30, h: 70 + (h % 5) * 24 };
};

async function check(file: string, direction: "LR" | "TB", style: (typeof LAYOUT_STYLES)[number], collapseAll: boolean, set: SizeSet) {
  const payload = normalizePayload(JSON.parse(readFileSync(resolve(dir, file), "utf8")) as ViewPayload);
  const collapsed = collapseAll ? (payload.groups ?? []).map((g) => g.id) : initialCollapsed(payload, null);
  const vg = visibleGraph(payload, collapsed);
  if (!vg.edges.some(isDependency)) return null;
  const sizes = new Map([...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)].map((id) => [id, sizeOf(set, id)]));
  const layout = await layoutGraph(vg, sizes, direction, style, { w: 1260, h: 960 });
  const nodes = [...nodeBoxes(vg, layout.abs).values()];
  const { labels, marks } = placeEdgeDecor(vg, layout, (e) => layout.edges.get(e.key));
  const bad: string[] = [];
  const deps = vg.edges.filter(isDependency);
  for (const e of deps) {
    const pts = layout.edges.get(e.key);
    const l = labels.get(e.key);
    if (!pts) continue;
    if (!l || l.hidden || l.truncated || l.text !== e.dependency) {
      bad.push(`${e.key}: label ${l ? `"${l.text}"` : "missing"} instead of "${e.dependency}"`);
      continue;
    }
    const hit = nodes.find((b) => l.x < b.x + b.w && l.x + l.w > b.x && l.y < b.y + b.h && l.y + l.h > b.y);
    if (hit) bad.push(`${e.key}: label ${[l.x, l.y, l.w, l.h].map(Math.round).join(",")} on a node ${[hit.x, hit.y, hit.w, hit.h].map(Math.round).join(",")}; route ${JSON.stringify(pts.map((q) => [Math.round(q.x), Math.round(q.y)]))}`);
    if (rectDistance(l, pts) > 6) bad.push(`${e.key}: label ${Math.round(rectDistance(l, pts))} px from its own edge`);
    const boxes = [l, ...(marks.get(e.key) ? [marks.get(e.key)!] : [])];
    for (const other of vg.edges) {
      if (other.key === e.key) continue;
      const op = layout.edges.get(other.key);
      if (!op) continue;
      for (const r of boxes) if (rectDistance(r, op) < 10) bad.push(`${e.key}: ${other.key} passes ${Math.round(rectDistance(r, op))} px from the ${r === l ? "word" : "mark"}`);
    }
  }
  // Two dependency edges never share a port.
  const ends: { key: string; id: string; x: number; y: number }[] = [];
  for (const e of deps) {
    const pts = layout.edges.get(e.key);
    if (!pts) continue;
    ends.push({ key: e.key, id: e.source, x: pts[0].x, y: pts[0].y }, { key: e.key, id: e.target, x: pts[pts.length - 1].x, y: pts[pts.length - 1].y });
  }
  for (let i = 0; i < ends.length; i++) {
    for (let j = i + 1; j < ends.length; j++) {
      if (ends[i].key !== ends[j].key && ends[i].id === ends[j].id && Math.hypot(ends[i].x - ends[j].x, ends[i].y - ends[j].y) < 12) bad.push(`${ends[i].key} and ${ends[j].key} share a port of ${ends[i].id}`);
    }
  }
  return bad;
}

describe("a dependency edge always prints its own word", () => {
  for (const f of files) {
    for (const direction of ["LR", "TB"] as const) {
      it(`${f} ${direction}: whole word, on its edge, off every card, no other edge within 10 px, no shared port`, async () => {
        for (const style of LAYOUT_STYLES) {
          for (const collapseAll of [false, true]) {
            for (const set of ["card", "row", "mixed"] as SizeSet[]) {
              const bad = await check(f, direction, style, collapseAll, set);
              if (bad === null) return;
              expect(bad, `${style} ${collapseAll ? "collapsed" : "expanded"} ${set}`).toEqual([]);
            }
          }
        }
      }, 600000);
    }
  }
});
