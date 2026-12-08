import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
import { BadgeView, StatusMark } from "../src/parts";
import { initialCollapsed, visibleGraph } from "../src/graph";
import { LAYOUT_STYLES, layoutGraph } from "../src/layout";
import { placeEdgeLabels } from "../src/labels";
import { normalizePayload } from "../src/normalize";
import type { ViewPayload } from "../src/payload";
import { nodeBoxes } from "../src/reroute";

const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
const dir = resolve(process.cwd(), "../tests/fixtures/view");

describe("tone warn never shows a question mark", () => {
  it("renders the triangle for the badge, and no ? in the text", () => {
    const { container } = render(<BadgeView badge={{ text: "synthetic run records", tone: "warn" }} />);
    expect(container.textContent).not.toContain("?");
    expect(css).toMatch(/\.dn-badge\.dn-tone-warn::before,[^{]*\{\s*content: "\\25B2/);
  });
  it("draws the status mark as a triangle", () => {
    const { container } = render(<StatusMark status="warn" />);
    expect(container.querySelector("path")!.getAttribute("d")).toMatch(/^M8 1\.6 L15 14 H1 Z/);
    expect(container.textContent).not.toContain("?");
  });
  it("keeps the question mark for tone unknown only", () => {
    const m = css.match(/\.dn-badge\.dn-tone-([a-z]+)::before,[^{]*\{\s*content: "\?/);
    expect(m?.[1]).toBe("unknown");
  });
});

describe("no label sits on a node", () => {
  for (const f of readdirSync(dir).filter((x) => x.endsWith(".payload.json"))) {
    it(`${f}: a placed label box meets no node or card box, in every style`, async () => {
      const p = normalizePayload(JSON.parse(readFileSync(resolve(dir, f), "utf8")) as ViewPayload);
      const vg = visibleGraph(p, initialCollapsed(p, null));
      const sizes = new Map([...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)].map((id) => [id, { w: 230, h: 150 }]));
      for (const style of LAYOUT_STYLES) {
        const layout = await layoutGraph(vg, sizes, "LR", style, { w: 1260, h: 960 });
        const boxes = [...nodeBoxes(vg, layout.abs).values()];
        const placed = placeEdgeLabels(vg, layout, (e) => layout.edges.get(e.key));
        const bad: string[] = [];
        for (const [key, r] of placed) {
          if (r.hidden) continue;
          for (const b of boxes) if (r.x < b.x + b.w && r.x + r.w > b.x && r.y < b.y + b.h && r.y + r.h > b.y) bad.push(`${style} ${key}`);
        }
        expect(bad).toEqual([]);
      }
    }, 120000);
  }
});
