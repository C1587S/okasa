import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { initialCollapsed, visibleGraph } from "../src/graph";
import { OPEN_ZOOM, contentBeyondBoxes, layoutBest, startViewport } from "../src/layout";
import { normalizePayload } from "../src/normalize";
import type { ViewPayload } from "../src/payload";
import { to03 } from "./helpers";

const load = (f: string) => normalizePayload(to03(JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view", f), "utf8")) as ViewPayload));

describe("the first view cuts no header at the top", () => {
  for (const f of ["slurm_stages.payload.json", "slurm_followup.payload.json", "towns.payload.json", "../view-0.3/orders.variants.schema.payload.json"]) {
    it(`${f}: every top-level item of the first screen starts at or below the 24 px margin, and no fade shows at the top`, async () => {
      const p = load(f);
      const vg = visibleGraph(p, initialCollapsed(p, null));
      const sizes = new Map([...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)].map((id) => [id, { w: 230, h: 150 }]));
      const canvas = { w: 1260, h: 910 };
      const best = await layoutBest(vg, sizes, { direction: "LR", forced: true, canvas });
      const v = startViewport({ vg, result: best.result, direction: "LR" }, canvas, OPEN_ZOOM)!;
      const first = best.result.abs.get(vg.tree[0].id)!;
      expect(first.x * v.zoom + v.x).toBeGreaterThanOrEqual(24 - 0.01);
      for (const t of vg.tree) {
        const b = best.result.abs.get(t.id)!;
        const onScreenX = b.x * v.zoom + v.x < canvas.w && (b.x + b.w) * v.zoom + v.x > 0;
        const topY = b.y * v.zoom + v.y;
        if (onScreenX && topY < canvas.h) expect(topY, t.id).toBeGreaterThanOrEqual(24 - 0.01);
      }
      const beyond = contentBeyondBoxes(best.result.abs.values(), v, canvas);
      expect(beyond.top, f).toBe(false);
    }, 60000);
  }
});
